"""Topic Selector agent -- 3 ranked TopicProposals with virality scores.

Consumes ScoutOutput from messages, renders P-05 prompt via LLMGateway,
produces 3 ranked TopicProposals. Top proposal written to
``GraphState.topic_proposal``; all 3 returned via AIMessage
``additional_kwargs["alternatives"]`` (Doc #7 ss13 note).

References:
    - PRD US-01
    - Doc #4 F-01 ss5 (AC-01.1..01.5)
    - Doc #7 ss8 (I/O matrix), ss13 (TopicProposal contract)
    - Doc #8 P-05 YAML
    - ATs: AT-001..AT-010
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.config.models import (
    ModelRoutingEntry,
    ModelsConfig,
    TopicSelectorThresholdsConfig,
)
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.base import Citation, CostBreakdown, TraceMetadata
from pred17ator.models.scout import ScoutOutput, TopicProposal

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader

logger = structlog.get_logger(__name__)

_PROMPT_ID = "P-05.topic.select"

# Defaults used when no config is provided (matches
# config/thresholds.yaml).
_DEFAULT_THRESHOLDS = TopicSelectorThresholdsConfig(
    weight_virality=0.5,
    weight_mood_alignment=0.3,
    weight_novelty=0.2,
    default_novelty=0.5,
    num_proposals=3,
)
# TODO(TASK-043): Wire memory_query tool for novelty scoring.
# Currently defaults to 0.5 (neutral). Full integration requires
# Chroma cosine similarity check against recent topics
# (Doc #4 FR-01.4, EC-01d).
# TODO(TASK-043): Read feedback_history from GraphState for proposal
# ranking -- Doc #7 ss8 lists it as a Topic Selector input.
_ZERO_COST = CostBreakdown(llm_usd=0.0, total_usd=0.0)

# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.5,
    max_tokens=2048,
    timeout_seconds=30,
)


class TopicSelector:
    """Topic Selector agent -- 3 ranked topic proposals from ScoutOutput.

    Args:
        gateway: LLMGateway for structured output generation.
        prompt_loader: PromptLoader for P-05 prompt.
        thresholds: Ranking weights from config/thresholds.yaml.
            Defaults to _DEFAULT_THRESHOLDS if not provided.
        models_config: Optional ModelsConfig for per-agent routing.
    """

    def __init__(
        self,
        gateway: LLMGateway,
        prompt_loader: PromptLoader,
        thresholds: TopicSelectorThresholdsConfig | None = None,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise TopicSelector with gateway, prompt, and config."""
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._thresholds = thresholds or _DEFAULT_THRESHOLDS
        self._agent_config = self._resolve_agent_config(
            models_config,
        )

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "topic_selector" in models_config.agents:
            return models_config.agents["topic_selector"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Topic Selector pipeline.

        Returns dict with ``topic_proposal`` (top-ranked) and
        ``messages`` (AIMessage containing all 3 alternatives in
        additional_kwargs).
        """
        run_uuid = uuid4()

        scout_output = self._extract_scout_output(state)
        if scout_output is None:
            logger.warning("topic_selector_no_scout_output")
            return self._error_result(run_uuid)

        if not scout_output.sanitized:
            logger.warning("topic_selector_unsanitized_input")
            return self._error_result(run_uuid)

        proposals = await self._generate_proposals(
            scout_output,
            run_uuid,
        )
        if not proposals:
            logger.warning("topic_selector_no_proposals")
            return self._error_result(run_uuid)

        ranked = self._rank_proposals(proposals)
        top = ranked[0]

        logger.debug(
            "topic_selector_complete",
            count=len(ranked),
            top_title=top.title,
            correlation_id=str(run_uuid),
        )
        return {
            "topic_proposal": top,
            "messages": [
                AIMessage(
                    content=top.model_dump_json(),
                    additional_kwargs={
                        "alternatives": [p.model_dump_json() for p in ranked],
                    },
                ),
            ],
        }

    # ------------------------------------------------------------------
    # Step 1: Extract ScoutOutput from messages
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_scout_output(
        state: GraphState,
    ) -> ScoutOutput | None:
        """Parse last AIMessage containing valid ScoutOutput JSON."""
        messages = state.get("messages", [])
        for msg in reversed(messages):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            try:
                return ScoutOutput.model_validate_json(content)
            except Exception:
                logger.debug("message_not_scout_output")
                continue
        return None

    # ------------------------------------------------------------------
    # Step 2: Generate 3 proposals via LLM
    # ------------------------------------------------------------------

    async def _generate_proposals(
        self,
        scout_output: ScoutOutput,
        run_uuid: UUID,
    ) -> list[TopicProposal]:
        """Call LLMGateway N times with P-05, return validated proposals."""
        base_messages = self._build_messages(scout_output)
        proposals: list[TopicProposal] = []
        num_proposals = self._thresholds.num_proposals

        for i in range(num_proposals):
            iteration_msg = {
                "role": "user",
                "content": (
                    f"Generate proposal {i + 1} of "
                    f"{num_proposals}."
                    f" {'Explore a different angle.' if i > 0 else ''}"
                ),
            }
            messages = [*base_messages, iteration_msg]
            proposal = await self._call_llm(
                messages,
                run_uuid,
                i,
            )
            if proposal is not None:
                proposals.append(proposal)

        if not proposals:
            proposals.append(
                self._make_fallback_proposal(
                    scout_output,
                    run_uuid,
                ),
            )

        return proposals

    def _build_messages(
        self,
        scout_output: ScoutOutput,
    ) -> list[dict[str, str]]:
        """Build LLM message list using P-05 prompt."""
        try:
            rendered = self._prompt_loader.render(
                _PROMPT_ID,
                scout_signals=scout_output.model_dump_json(),
            )
        except Exception:
            logger.warning(
                "prompt_render_failed",
                prompt_id=_PROMPT_ID,
            )
            raise
        return [{"role": m.role, "content": m.content} for m in rendered.messages]

    async def _call_llm(
        self,
        messages: list[dict[str, str]],
        run_uuid: UUID,
        iteration: int,
    ) -> TopicProposal | None:
        """Call LLMGateway with structured output validation."""
        try:
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["topic_selector", "topic_select"],
                response_schema_name="TopicProposal",
            )
            response = await self._gateway.complete(
                request,
                response_schema=TopicProposal,
            )
            content = response.content
            if isinstance(content, dict):
                return TopicProposal.model_validate(content)
            return TopicProposal.model_validate_json(content)
        except Exception:
            logger.warning(
                "topic_selector_llm_failure",
                iteration=iteration,
                correlation_id=str(run_uuid),
            )
        return None

    # ------------------------------------------------------------------
    # Step 3: Rank proposals by composite score
    # ------------------------------------------------------------------

    def _rank_proposals(
        self,
        proposals: list[TopicProposal],
    ) -> list[TopicProposal]:
        """Sort by composite score desc; tie-break by title asc."""
        return sorted(
            proposals,
            key=lambda p: (
                -self._composite_score(p),
                p.title,
            ),
        )

    def _composite_score(self, proposal: TopicProposal) -> float:
        """Compute composite score per Doc #4 FR-01.4.

        formula: w_v*virality + w_m*mood_norm + w_n*novelty
        mood normalised from [-1,1] to [0,1] for scoring.
        novelty defaults to config value until memory_query wired.
        Weights read from self._thresholds
        (config/thresholds.yaml).
        """
        mood_norm = (proposal.mood_alignment + 1.0) / 2.0
        # TODO(TASK-043): Replace default_novelty with memory score.
        novelty = self._thresholds.default_novelty
        return (
            self._thresholds.weight_virality * proposal.virality_score
            + self._thresholds.weight_mood_alignment * mood_norm
            + self._thresholds.weight_novelty * novelty
        )

    # ------------------------------------------------------------------
    # Fallback proposal (when LLM produces fewer than 3)
    # ------------------------------------------------------------------

    @staticmethod
    def _make_fallback_proposal(
        scout_output: ScoutOutput,
        run_uuid: UUID,
    ) -> TopicProposal:
        """Build a minimal TopicProposal from first Scout signal."""
        trace = TraceMetadata(
            run_id=run_uuid,
            node_name="topic_selector",
            iteration=0,
            cost=_ZERO_COST,
            latency_ms=0,
        )
        signal = scout_output.signals[0]
        citation = Citation(
            url=f"https://x.com/search?q={signal.keyword}",
            title=signal.keyword,
            accessed_at=datetime.now(UTC),
            snippet=(signal.sample_posts[0] if signal.sample_posts else ""),
            source_type="x",
        )
        return TopicProposal(
            title=f"Trending: {signal.keyword}",
            angle=(f"Explore the trend around {signal.keyword}"),
            target_platform="medium",
            rationale="Generated from trend signal fallback",
            virality_score=signal.virality_score,
            mood_alignment=signal.sentiment_score,
            projected_engagement=signal.virality_score * 100,
            citations=[citation],
            trace=trace,
        )

    # ------------------------------------------------------------------
    # Error result
    # ------------------------------------------------------------------

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:
        """Return empty result dict on failure (no crash)."""
        logger.debug(
            "topic_selector_error_result",
            run_id=str(run_uuid),
        )
        return {
            "topic_proposal": None,
            "messages": [],
        }
