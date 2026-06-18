"""Shared E2E fixtures for Phase-1 smoke tests (TASK-028 AC refactor).

Builds the full Phase-1 ``build_graph()`` with all 9 real agents wired
to mocked LLM gateways (the ``LLMGateway.complete`` external-boundary
seam), a real ``InjectionGuard``, the real ``human_checkpoint()`` node
bound to a counting ``ChannelRegistry``, and a ``MemorySaver``
checkpointer.

Mock policy (Doc #9 §7.5): mocks ONLY at external boundaries —
``LLMGateway.complete`` (LLM provider), ``ChannelRegistry`` (publishing/
notification), ``MediumPublisher`` (publishing API). Real agents, real
graph topology, real interrupt/resume, real HMAC verification.

References:
    - PRD §Implementation Phases (Phase 1 node set)
    - HLD §5.2/§5.3 (hub-and-spoke + happy path)
    - Doc #9 §5.2 (fixtures), §12.1 (E2E), §6.4 (no time.sleep)
    - TASK-027 (build_graph, verify_hmac_token, human_checkpoint)
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import MemorySaver
import pytest

from pred17ator.agents import (
    Critic,
    Editor,
    Publisher,
    Researcher,
    Scout,
    Supervisor,
    TopicSelector,
    Writer,
)
from pred17ator.graph.builder import build_graph
from pred17ator.graph.interrupts import make_idempotency_key
from pred17ator.llm._gateway_types import LLMResponse
from pred17ator.models.base import CostBreakdown
from pred17ator.models.critic import CriticOutput, RubricScore
from pred17ator.models.research import ResearchBrief, ResearchClaim
from pred17ator.models.scout import ScoutOutput, TopicProposal, TrendSignal
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)
from pred17ator.safety.injection_guard import InjectionGuard
from pred17ator.tools.notifications import ChannelRegistry
from pred17ator.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from collections.abc import Callable

    from pred17ator.graph.state import GraphState

# ---------------------------------------------------------------------------
# Canned model instances (built once per fixture invocation)
# ---------------------------------------------------------------------------

_RUN_UUID = UUID("00000000-0000-0000-0000-0000000000e2")


def _trace(node: str) -> Any:
    """Build a valid TraceMetadata (cost + latency_ms required)."""
    from pred17ator.models.base import CostBreakdown, TraceMetadata

    return TraceMetadata(
        run_id=_RUN_UUID,
        node_name=node,
        iteration=0,
        cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
        latency_ms=10,
    )


def _citation(i: int = 0) -> Any:
    from pred17ator.models.base import Citation

    return Citation(
        url=f"https://example.com/c{i}",
        title=f"Source {i}",
        accessed_at=datetime.now(UTC),
        snippet="snippet",
        source_type="web",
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
        title="AI Agents for Content Creators",
        angle="How autonomous agents reshape content workflows on Medium",
        target_platform="medium",
        rationale="Strong trend signal + platform fit.",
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
        summary="Brief on AI agents for content.",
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
        medium=MediumAdaptation(title="AI Agents", subtitle="A deep dive", tags=["ai"]),
        wechat=WeChatAdaptation(
            title="AI Agents",
            summary="Summary",
            wechat_friendly_hooks=["hook"],
            censorship_safe=True,
        ),
        x_thread=XThreadAdaptation(thread_posts=["thread post"]),
        confidence_score=0.9,
        sources=["https://example.com/c0"],
    )


def _critic_output(score: float = 90.0) -> CriticOutput:
    rubric = [
        RubricScore(
            dimension=d,  # type: ignore[arg-type]
            weight=w,
            score=score,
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
    return CriticOutput(
        iteration=0,
        overall_score=score,
        rubric=rubric,
        weighted_average=sum(r.weight * r.score for r in rubric),
        factual_accuracy_pct=100.0,
        quality_band="green",
        trace=_trace("critic"),
    )


# ---------------------------------------------------------------------------
# Mock gateway factory
# ---------------------------------------------------------------------------


def _llm_response(content: Any) -> LLMResponse:
    return LLMResponse(
        content=content,
        model_used="test-frozen",
        cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
        finish_reason="stop",
        fallback_chain_used=[],
    )


def _mock_gateway(canned_content: Any) -> AsyncMock:
    """Return a mock LLMGateway whose ``complete`` yields ``canned_content``.

    ``canned_content`` may be a value (dict/str) or a callable(state)->value
    for agents whose output varies across iterations (e.g. Editor).
    """
    gw = AsyncMock()

    async def _complete(*_args: Any, **_kwargs: Any) -> LLMResponse:
        value = canned_content() if callable(canned_content) else canned_content
        return _llm_response(value)

    gw.complete = _complete
    return gw


# ---------------------------------------------------------------------------
# Heavy-dep mocks (ToolRegistry, MemoryStore, PromptLoader, MediumPublisher)
# ---------------------------------------------------------------------------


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


def _mock_medium_publisher() -> AsyncMock:
    """Mock MediumPublisher adapter. The Publisher calls
    ``await adapter(tool_input, idempotency_key=...)`` (the adapter is
    callable), so the mock itself must be an AsyncMock. The Publisher
    reads ``envelope.ok`` and ``envelope.value.receipt`` — a plain
    SimpleNamespace suffices (the Publisher types the envelope as Any).
    """
    from types import SimpleNamespace

    from pred17ator.models.publisher import PublishReceipt

    receipt = PublishReceipt(
        platform="medium",
        external_id="med-001",
        url="https://medium.com/p/test",
        status="published",
        cost_usd=0.0,
        latency_ms=10,
        idempotency_key="test",
        trace=_trace("publisher"),
    )
    envelope = SimpleNamespace(ok=True, value=SimpleNamespace(receipt=receipt))

    return AsyncMock(return_value=envelope)


# ---------------------------------------------------------------------------
# Counting ChannelRegistry (notification boundary)
# ---------------------------------------------------------------------------


class _CountingNotifier:
    """Notifier that counts dispatches without making external calls.

    Matches the :class:`Notifier` protocol: ``send(payload, **kwargs) ->
    ToolEnvelope``. Does NOT subclass Notifier (it's a Protocol) but is
    structurally compatible.
    """

    adapter_name = "counting-test"

    def __init__(self) -> None:
        self.count = 0

    async def send(self, payload: Any, **kwargs: Any) -> Any:
        self.count += 1
        from pred17ator.models.tools import ToolEnvelope

        return ToolEnvelope(
            ok=True,
            idempotency_key=kwargs.get("idempotency_key", ""),
            cost=0.0,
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


# ---------------------------------------------------------------------------
# Pytest fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def counting_channel_registry() -> CountingChannelRegistry:
    return CountingChannelRegistry()


@pytest.fixture
def mock_gateway_factory() -> Callable[[Any], AsyncMock]:
    """Factory: build a mock LLMGateway returning canned content."""
    return _mock_gateway


@pytest.fixture
def valid_hmac_token() -> Callable[..., str]:
    """Factory: compute a valid HMAC token for a given state's idempotency key.

    Returns a callable ``token_for(state)`` because the iteration_count at
    the Human Checkpoint is only known at runtime (researcher + editor_critic
    iterations accumulate before the human node). The key derivation in
    ``human_checkpoint`` uses ``make_idempotency_key(user_demand[:50],
    "human", sum(iteration_count values))``.
    """

    def _token_for(state: dict[str, Any] | None = None) -> str:
        from pred17ator.tools.notifications import generate_hmac_token

        if state is None:
            # Default: demand "Write about AI agents for Medium", all-zero iters.
            demand = "Write about AI agents for Medium"
            iteration = 0
        else:
            demand = (state.get("user_demand") or "unknown")[:50]
            ic = state.get("iteration_count") or {}
            iteration = sum(v for v in ic.values()) if ic else 0
        key = make_idempotency_key(demand, "human", iteration)
        return generate_hmac_token(key)

    return _token_for


@pytest.fixture
def phase1_state() -> Callable[..., dict[str, Any]]:
    """Factory: build a valid initial GraphState with overrides."""

    def _factory(**overrides: Any) -> dict[str, Any]:
        from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState

        state: GraphState = GraphState(  # type: ignore[typeddict-item]
            messages=[],
            iteration_count=dict(DEFAULT_ITERATION_COUNT),
        )
        state.update(overrides)
        return state

    return _factory


@pytest.fixture
def phase1_graph(
    counting_channel_registry: CountingChannelRegistry,
) -> Any:
    """Build the full Phase-1 ``build_graph()`` with frozen LLM.

    All 9 real agents are constructed with mocked gateways returning
    canned outputs (built from real Pydantic instances via model_dump).
    The human node is the real ``human_checkpoint()`` bound to the
    counting registry; a MemorySaver checkpointer enables interrupt/
    resume.
    """
    from langgraph.types import interrupt as _real_interrupt  # noqa: F401

    from pred17ator.graph.interrupts import human_checkpoint

    loader = _mock_prompt_loader()
    guard = InjectionGuard()
    tools = _mock_tool_registry()
    memory = _mock_memory_store()

    # Agents with canned-gateway outputs.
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
        gateway=_mock_gateway(_writer_output().model_dump()),
        prompt_loader=loader,
        injection_guard=guard,
    )
    critic = Critic(
        gateway=_mock_gateway(_critic_output(92.0).model_dump()),
        prompt_loader=loader,
    )
    publisher = Publisher(
        medium_adapter=_mock_medium_publisher(),
        prompt_loader=loader,
    )

    # Real Supervisor with the production routing rules.
    from pred17ator.agents._rule_engine import _RuleEngine

    # Walk up from this conftest to the repo root (matches the pattern in
    # tests/integration/test_editor_critic_loop.py).
    routing_yaml = Path(__file__).resolve().parents[2] / "config" / "routing-v1.0.yaml"
    rule_engine = _RuleEngine(routing_yaml)
    supervisor = Supervisor(rule_engine=rule_engine, gateway=None)

    # Real human_checkpoint bound to the counting registry.
    async def _human_node(state: Any) -> dict[str, Any]:
        return await human_checkpoint(
            state,
            channel_registry=counting_channel_registry,
            platform="medium",
        )

    return build_graph(
        supervisor=supervisor,
        scout=scout,
        topic_selector=topic,
        researcher=researcher,
        writer=writer,
        editor=editor,
        critic=critic,
        publisher=publisher,
        guard=guard,
        human_checkpoint_fn=_human_node,
        checkpointer=MemorySaver(),
    )
