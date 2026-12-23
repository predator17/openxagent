"""Pydantic models for the prompt loader.

Defines VariableSpec, MessageSpec, PromptFile, and RenderedPrompt
models used by the prompt loading and rendering pipeline.

References:
    - Doc #8 section 4 (canonical schema)
    - Doc #8 section 6 (rendered output)
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003
from typing import Any, Literal

from openxagent.models.base import StrictModel


class VariableSpec(StrictModel):
    """A variable declared in a prompt YAML file.

    Attributes:
        name: Variable name (must match Jinja2 template reference).
        type: Expected Python type name.
        required: Whether the variable must be provided at render time.
        default: Default value when ``required`` is ``False``.
        sanitize: Plus-delimited sanitiser chain (e.g. ``strip_control+length_cap``).
    """

    name: str
    type: str
    required: bool
    default: Any = None
    sanitize: str | None = None


class MessageSpec(StrictModel):
    """A single message in the prompt's message list.

    Attributes:
        role: One of ``system``, ``developer``, ``user``.
        content: Jinja2 template string for this message.
    """

    role: Literal["system", "developer", "user"]
    content: str


class PromptFile(StrictModel):
    """Complete prompt definition loaded from a YAML file.

    Follows the canonical schema in Doc #8 section 4.
    """

    id: str
    version: str
    title: str
    agent: str
    purpose: str
    prd_refs: list[str]
    feature_refs: list[str]
    pipeline_stage: str
    output_schema: str | None = None
    mode: Literal["json", "text", "tool_call"]
    language: Literal["en", "zh"]
    model_route: str
    fallback_chain: list[str]
    temperature: float = 0.7
    top_p: float = 0.95
    max_output_tokens: int = 4096
    input_token_budget: int = 8000
    variables: list[VariableSpec]
    few_shot_examples: list[str] = []  # noqa: RUF012
    allowed_tools: list[str] = []  # noqa: RUF012
    messages: list[MessageSpec]
    metadata: dict[str, Any] = {}  # noqa: RUF012


class RenderedPrompt(StrictModel):
    """A fully-rendered prompt ready for LLM invocation.

    Attributes:
        prompt_id: The original prompt ID.
        version: The prompt version that was rendered.
        messages: Rendered message list with variables interpolated.
        bound_model: The Pydantic model class for structured output (None for text mode).
        rendered_at: UTC timestamp of when rendering occurred.
        allowed_tools: Tools whitelisted for this prompt (empty means no restriction).
    """

    prompt_id: str
    version: str
    messages: list[MessageSpec]
    bound_model: type[StrictModel] | None
    rendered_at: datetime
    allowed_tools: list[str] = []  # noqa: RUF012
