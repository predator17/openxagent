"""openxagent.llm -- LLM gateway, JSON repair, and prompt loading.

Re-exports public names from sub-modules per Doc #6.
"""

from openxagent.llm._fallback import FallbackChain, FallbackConfig
from openxagent.llm._json_fixer import extract_and_fix_json, parse_llm_json
from openxagent.llm._sanitizers import (
    PromptValidationError,
    UnknownSanitiserError,
    sanitise_pipeline,
)
from openxagent.llm.gateway import LLMGateway, LLMRequest, LLMResponse
from openxagent.llm.prompts import (
    MessageSpec,
    PromptFile,
    PromptLoader,
    PromptNotPinnedError,
    RenderedPrompt,
    VariableSpec,
)

__all__ = [
    "FallbackChain",
    "FallbackConfig",
    "LLMGateway",
    "LLMRequest",
    "LLMResponse",
    "MessageSpec",
    "PromptFile",
    "PromptLoader",
    "PromptNotPinnedError",
    "PromptValidationError",
    "RenderedPrompt",
    "UnknownSanitiserError",
    "VariableSpec",
    "extract_and_fix_json",
    "parse_llm_json",
    "sanitise_pipeline",
]
