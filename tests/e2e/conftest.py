"""Shared E2E fixtures for X-only pipeline smoke tests.

Builds ``build_graph()`` with real agents wired to mocked LLM gateways at the
external boundary, a real ``InjectionGuard``, the real ``human_checkpoint()``
node bound to a counting ``ChannelRegistry``, and a ``MemorySaver``
checkpointer.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import MemorySaver
import pytest

from openxagent.agents import (
    Critic,
    Editor,
    Publisher,
    Researcher,
    SafetyAgent,
    Scout,
    Supervisor,
    TopicSelector,
    Writer,
)
from openxagent.agents._rule_engine import _RuleEngine
from openxagent.graph.builder import build_graph
from openxagent.graph.interrupts import human_checkpoint
from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from openxagent.llm._gateway_types import LLMResponse
from openxagent.models.base import Citation, CostBreakdown, TraceMetadata
from openxagent.models.critic import CriticOutput, RubricScore
from openxagent.models.publisher import PublishReceipt
from openxagent.models.research import ResearchBrief, ResearchClaim
from openxagent.models.scout import ScoutOutput, TopicProposal, TrendSignal
from openxagent.models.tools import ToolEnvelope, make_idempotency_key
from openxagent.models.writer import WriterOutput, XThreadAdaptation
from openxagent.safety.injection_guard import InjectionGuard
from openxagent.tools.notifications import (
    ChannelRegistry,
    NotificationReceipt,
    generate_hmac_token,
)
from openxagent.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from collections.abc import Callable

_RUN_UUID = UUID("00000000-0000-0000-0000-0000000000e2")


def _trace(node: str) -> TraceMetadata:
    return TraceMetadata(
        run_id=_RUN_UUID,
        node_name=node,
        iteration=0,
        cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
        latency_ms=10,
    )


def _citation(i: int = 0) -> Citation:
    return Citation(
        url=f"https://x.com/i/web/status/1000{i}",
        title=f"X Source {i}",
        accessed_at=datetime.now(UTC),
        snippet="snippet",
        source_type="x",
    )


def _scout_output() -> ScoutOutput:
    return ScoutOutput(
        created_at=datetime.now(UTC),
        correlation_id=uuid4(),
        signals=[
            TrendSignal(
                keyword="ai-agents",
                platform="x",
                virality_score=0.8,
                sentiment_score=0.7,
                sample_posts=["post one", "post two"],
                captured_at=datetime.now(UTC),
            )
        ],
        trace=_trace("scout"),
    )


def _topic_proposal() -> TopicProposal:
    return TopicProposal(
        created_at=datetime.now(UTC),
        correlation_id=uuid4(),
        title="AI Agents for X Creators",
        angle="How autonomous agents reshape X thread workflows",
        target_platform="x",
        rationale="Strong trend signal + X audience fit.",
        virality_score=0.72,
        mood_alignment=0.6,
        projected_engagement=850.0,
        citations=[_citation(0)],
        trace=_trace("topic"),
    )


def _research_brief() -> ResearchBrief:
    return ResearchBrief(
        created_at=datetime.now(UTC),
        correlation_id=uuid4(),
        topic_id=uuid4(),
        summary="Brief on AI agents for X threads.",
        key_facts=[
            ResearchClaim(claim=f"Fact {i}.", citations=[_citation(i)], confidence=0.9)
            for i in range(3)
        ],
        trace=_trace("researcher"),
    )


def _writer_output(markdown: str | None = None) -> WriterOutput:
    return WriterOutput(
        draft_markdown=markdown
        or "# AI Agents\n\n## Intro\n\nBody.\n\n## Deep Dive\n\nMore.\n\n## Conclusion\n\nEnd.",
        x_thread=XThreadAdaptation(
            thread_posts=[
                "1/ AI agents are transforming how creators draft threads on X.",
                "2/ Every claim stays grounded in cited sources and passes safety checks.",
            ],
            hashtags=["#AI", "#X"],
            mode="thread",
        ),
        confidence_score=0.9,
        sources=["https://x.com/i/web/status/10000"],
    )


def _critic_output(score: float = 90.0) -> CriticOutput:
    rubric = [
        RubricScore(
            dimension=d,
            weight=w,
            score=100.0 if d == "factual_accuracy" else score,
            rationale="within target band.",
        )
        for d, w in [
            ("engagement_potential", 0.25),
            ("clarity_readability", 0.20),
            ("emotional_resonance", 0.20),
            ("trend_mood_alignment", 0.15),
            ("factual_accuracy", 0.10),
            ("platform_optimization", 0.05),
            ("visual_synergy", 0.05),
        ]
    ]
    weighted = sum(r.weight * r.score for r in rubric)
    return CriticOutput(
        iteration=0,
        overall_score=weighted,
        rubric=rubric,
        weighted_average=weighted,
        factual_accuracy_pct=100.0,
        quality_band="green",
        trace=_trace("critic"),
    )


def _llm_response(content: Any) -> LLMResponse:
    return LLMResponse(
        content=content,
        model_used="google/gemini-4-neon",
        cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
        finish_reason="stop",
        fallback_chain_used=[],
    )


def _mock_gateway(canned_content: Any) -> AsyncMock:
    gw = AsyncMock()

    async def _complete(*_args: Any, **_kwargs: Any) -> LLMResponse:
        value = canned_content() if callable(canned_content) else canned_content
        return _llm_response(value)

    gw.complete = _complete
    return gw


def _mock_tool_registry() -> ToolRegistry:
    return ToolRegistry()


def _mock_memory_store() -> MagicMock:
    store = MagicMock()
    store.retrieve_context = AsyncMock(return_value=[])
    store.add_documents = AsyncMock(return_value=None)
    return store


def _mock_prompt_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="System prompt."),
        MagicMock(role="user", content="User prompt."),
    ]
    loader.render = MagicMock(return_value=rendered)
    return loader


def _mock_x_publisher() -> AsyncMock:
    receipt = PublishReceipt(
        platform="x",
        external_id="x-001",
        url="https://x.com/i/web/status/x-001",
        status="dry_run_ok",
        cost_usd=0.0,
        latency_ms=10,
        idempotency_key="test:publisher.x:1",
        trace=_trace("publisher"),
    )
    envelope = SimpleNamespace(ok=True, value=SimpleNamespace(receipt=receipt))
    return AsyncMock(return_value=envelope)


class _CountingNotifier:
    """Notifier that counts dispatches without making external calls."""

    adapter_name = "counting-test"

    def __init__(self) -> None:
        self.count = 0

    async def send(self, payload: Any, **kwargs: Any) -> ToolEnvelope[NotificationReceipt]:
        _ = payload
        self.count += 1
        return ToolEnvelope[NotificationReceipt](
            ok=True,
            value=NotificationReceipt(channel="telegram"),
            idempotency_key=str(kwargs.get("idempotency_key", "")),
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=1,
            tool_name="notification",
            tool_version="test",
        )


class CountingChannelRegistry(ChannelRegistry):
    """ChannelRegistry subclass exposing ``dispatch_count``."""

    def __init__(self) -> None:
        self._counter = _CountingNotifier()
        super().__init__(channels=[("telegram", self._counter)])

    @property
    def dispatch_count(self) -> int:
        return self._counter.count


@pytest.fixture
def counting_channel_registry() -> CountingChannelRegistry:
    return CountingChannelRegistry()


@pytest.fixture
def mock_gateway_factory() -> Callable[[Any], AsyncMock]:
    return _mock_gateway


@pytest.fixture
def valid_hmac_token() -> Callable[..., str]:
    """Compute a valid HMAC token matching ``human_checkpoint``'s key derivation."""

    def _token_for(state: dict[str, Any] | None = None) -> str:
        if state is None:
            demand = "Write an X thread about AI agents"
            iteration = 0
        else:
            tid = state.get("thread_id")
            demand = str(tid) if tid else str(state.get("user_demand") or "unknown")[:50]
            ic = state.get("iteration_count") or {}
            iteration = sum(v for v in ic.values()) if ic else 0
        key = make_idempotency_key(demand, "human", iteration)
        return generate_hmac_token(key, thread_id=demand, decision="approve")

    return _token_for


@pytest.fixture
def phase1_state() -> Callable[..., GraphState]:
    """Build a valid initial GraphState with overrides."""

    def _factory(**overrides: Any) -> GraphState:
        state: GraphState = {
            "messages": [],
            "safety_agent_enabled": True,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        state.update(overrides)  # type: ignore[typeddict-item]
        return state

    return _factory


def _build_e2e_graph(
    counting_channel_registry: CountingChannelRegistry,
    *,
    editor_gateway: Any | None = None,
    prompt_loader: MagicMock | None = None,
) -> Any:
    """Build the full X-only ``build_graph()`` with optional Editor/loader overrides."""
    loader = prompt_loader if prompt_loader is not None else _mock_prompt_loader()
    guard = InjectionGuard()
    tools = _mock_tool_registry()
    memory = _mock_memory_store()

    scout = Scout(
        gateway=_mock_gateway(_scout_output().model_dump()),
        injection_guard=guard,
        tool_registry=tools,
        prompt_loader=loader,
    )
    topic = TopicSelector(
        gateway=_mock_gateway(_topic_proposal().model_dump()),
        prompt_loader=loader,
    )
    researcher = Researcher(
        gateway=_mock_gateway(_research_brief().model_dump()),
        memory_store=memory,
        tool_registry=tools,
        prompt_loader=loader,
        injection_guard=guard,
    )
    writer = Writer(
        gateway=_mock_gateway(_writer_output().model_dump()),
        memory_store=memory,
        prompt_loader=loader,
        injection_guard=guard,
    )
    editor = Editor(
        gateway=(
            editor_gateway
            if editor_gateway is not None
            else _mock_gateway(_writer_output().model_dump())
        ),
        prompt_loader=loader,
        injection_guard=guard,
    )
    critic = Critic(
        gateway=_mock_gateway(_critic_output(92.0).model_dump()),
        prompt_loader=loader,
    )
    safety = SafetyAgent(
        gateway=_mock_gateway(
            {"passed": True, "risk_score": 0.05, "recommended_action": "approve"}
        ),
        prompt_loader=loader,
        injection_guard=guard,
    )
    publisher = Publisher(
        x_adapter=_mock_x_publisher(),
        prompt_loader=loader,
    )

    routing_yaml = Path(__file__).resolve().parents[2] / "config" / "routing-v1.0.yaml"
    rule_engine = _RuleEngine(routing_yaml)
    supervisor = Supervisor(
        rule_engine=rule_engine,
        gateway=None,
        safety_agent_enabled=True,
    )

    async def _human_node(state: GraphState) -> dict[str, Any]:
        return await human_checkpoint(
            state,
            channel_registry=counting_channel_registry,
            platform="x",
        )

    return build_graph(
        supervisor=supervisor,
        scout=scout,
        topic_selector=topic,
        researcher=researcher,
        writer=writer,
        editor=editor,
        critic=critic,
        safety=safety,
        publisher=publisher,
        guard=guard,
        human_checkpoint_fn=_human_node,
        checkpointer=MemorySaver(),
    )


@pytest.fixture
def phase1_graph(
    counting_channel_registry: CountingChannelRegistry,
) -> Any:
    """Build the full X-only ``build_graph()`` with frozen LLM mocks."""
    return _build_e2e_graph(counting_channel_registry)


@pytest.fixture
def e2e_graph_factory(
    counting_channel_registry: CountingChannelRegistry,
) -> Callable[..., Any]:
    """Factory for building ``build_graph()`` with custom Editor gateway or PromptLoader."""

    def _factory(
        *,
        editor_gateway: Any | None = None,
        prompt_loader: MagicMock | None = None,
    ) -> Any:
        return _build_e2e_graph(
            counting_channel_registry,
            editor_gateway=editor_gateway,
            prompt_loader=prompt_loader,
        )

    return _factory
