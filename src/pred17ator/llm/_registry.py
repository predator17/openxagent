"""Output-model registry, path resolver, and supporting infrastructure.

Houses the prompt-to-Pydantic-model registry, Jinja2 sandboxed environment
(with ``autoescape=False`` so LLM prompts preserve raw quotes/JSON),
prompt-ID-to-path resolver, and the ``PromptNotPinnedError`` exception used
by the prompt loading pipeline.

References:
    - Doc #8 sections 3-7, 11
    - ADR-0016
"""

from __future__ import annotations

from pathlib import Path  # noqa: TC003

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from pred17ator.llm._sanitizers import PromptValidationError
from pred17ator.models.base import StrictModel  # noqa: TC001

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MIN_PROMPT_ID_PARTS = 3

# ---------------------------------------------------------------------------
# Output-model registry
# ---------------------------------------------------------------------------

_REGISTRY: dict[str, type[StrictModel]] = {}
_SCHEMA_BY_NAME: dict[str, type[StrictModel]] = {}


def _build_registry() -> dict[str, type[StrictModel]]:
    """Build the prompt-ID-to-output-model registry from domain models.

    Deferred imports avoid circular dependencies at module import time.
    """
    if _REGISTRY:
        return _REGISTRY
    from pred17ator.models.analyst import AnalyticsReport
    from pred17ator.models.critic import CriticOutput
    from pred17ator.models.guardrails import InjectionVerdict
    from pred17ator.models.publisher import PublisherOutput, PublishReceipt
    from pred17ator.models.research import ResearchBrief
    from pred17ator.models.routing import RoutingDecision
    from pred17ator.models.safety import SafetyOutput
    from pred17ator.models.scout import ScoutOutput, TopicProposal
    from pred17ator.models.visual import VisualAsset, VisualOutput
    from pred17ator.models.writer import WriterOutput, XThreadAdaptation

    _REGISTRY.update(
        {
            "P-01.scout.signal_extract": ScoutOutput,
            "P-03.supervisor.route": RoutingDecision,
            "P-05.topic.select": TopicProposal,
            "P-06.researcher.brief_compose": ResearchBrief,
            "P-07.researcher.citation_fix": ResearchBrief,
            "P-08.editor.refine": WriterOutput,
            "P-08b.editor.apply_feedback": WriterOutput,
            "P-09.writer.draft_x": WriterOutput,
            "P-12.writer.partial_regen": WriterOutput,
            "P-14.critic.rubric_eval": CriticOutput,
            "P-21.safety.safety_eval": SafetyOutput,
            "P-30.guardrails.injection_check": InjectionVerdict,
        }
    )
    _SCHEMA_BY_NAME.update(
        {
            cls.__name__: cls
            for cls in (
                AnalyticsReport,
                CriticOutput,
                InjectionVerdict,
                PublishReceipt,
                PublisherOutput,
                ResearchBrief,
                RoutingDecision,
                SafetyOutput,
                ScoutOutput,
                TopicProposal,
                VisualAsset,
                VisualOutput,
                WriterOutput,
                XThreadAdaptation,
            )
        }
    )
    return _REGISTRY


def _build_schema_map() -> dict[str, type[StrictModel]]:
    """Return mapping of schema class name -> Pydantic StrictModel subclass."""
    if not _SCHEMA_BY_NAME:
        _build_registry()
    return _SCHEMA_BY_NAME


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class PromptNotPinnedError(Exception):
    """Raised when a prompt is loaded that is not in the lockfile.

    Fail-closed design per Doc #8 section 6: every prompt loaded must
    appear in ``config/prompts.lock.yaml`` with a matching version.
    """

    def __init__(self, prompt_id: str, reason: str = "") -> None:
        """Initialise with prompt ID and optional reason string."""
        self.prompt_id = prompt_id
        msg = f"Prompt not pinned in lockfile: {prompt_id}"
        if reason:
            msg += f" ({reason})"
        super().__init__(msg)


# ---------------------------------------------------------------------------
# Jinja2 environment
# ---------------------------------------------------------------------------

# autoescape=False: prompts are sent to LLMs (Markdown/JSON/plain text), NOT
# rendered into HTML browsers. autoescape=True corrupted quotes, ampersands,
# and JSON payloads into HTML entities (&quot;, &#39;, &amp;).
_JINJA_ENV = SandboxedEnvironment(
    autoescape=False,
    undefined=StrictUndefined,
)


# ---------------------------------------------------------------------------
# Prompt ID to path resolver
# ---------------------------------------------------------------------------


def _resolve_prompt_path(prompt_id: str, root: Path) -> Path:
    """Resolve a prompt ID to its YAML file path.

    Format: ``<prefix>.<agent>.<purpose>`` -> ``root/<agent>/<purpose>.yaml``

    Args:
        prompt_id: Dot-delimited prompt identifier.
        root: Root prompts directory (``prompts/v1.0/``).

    Returns:
        Resolved Path to the YAML file.

    Raises:
        PromptValidationError: If the prompt ID format is invalid.
    """
    parts = prompt_id.split(".")
    if len(parts) < _MIN_PROMPT_ID_PARTS:
        raise PromptValidationError(
            prompt_id,
            f"Expected format <prefix>.<agent>.<purpose>, got {prompt_id!r}",
        )
    agent = parts[-2]
    purpose = parts[-1]
    return root / agent / f"{purpose}.yaml"
