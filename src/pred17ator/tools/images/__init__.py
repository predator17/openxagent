"""Image generation and visual consistency tools package."""

from pred17ator.tools.images.clip_similarity import (
    ClipSimilarityStub,
    ClipSimilarityTool,
    StyleConsistencyGate,
    assert_no_generator_self_eval,
)
from pred17ator.tools.images.llm_image_gen import LLMImageAdapter, sanitize_svg
from pred17ator.tools.images.openrouter_image import (
    DEFAULT_IMAGE_MODEL,
    OpenRouterImageAdapter,
)

__all__ = [
    "DEFAULT_IMAGE_MODEL",
    "ClipSimilarityStub",
    "ClipSimilarityTool",
    "LLMImageAdapter",
    "OpenRouterImageAdapter",
    "StyleConsistencyGate",
    "assert_no_generator_self_eval",
    "sanitize_svg",
]
