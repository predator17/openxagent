"""Editor message builders and post-processors -- P-08/P-08b helpers.

Builds LLM message lists for Editor refine (P-08) and feedback-driven
section edit (P-08b). Contains post-processor functions for section
diff verification and citation preservation.

Extracted from editor.py to keep file sizes within Doc #6 limits.

References:
    - Doc #8 P-08, P-08b
    - PRD US-02, BR-17
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from openxagent.llm.prompts import PromptLoader
    from openxagent.models.critic import CriticOutput
    from openxagent.models.writer import WriterOutput

logger = structlog.get_logger(__name__)

_P08_PROMPT_ID = "P-08.editor.refine"
_P08B_PROMPT_ID = "P-08b.editor.apply_feedback"

# Section heading pattern for markdown splitting.
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


# ------------------------------------------------------------------
# Message builders
# ------------------------------------------------------------------


def build_p08_messages(
    prompt_loader: PromptLoader,
    draft: WriterOutput,
    critic: CriticOutput | None,
    user_demand: str,
) -> list[dict[str, str]]:
    """Build P-08 LLM message list for Critic-driven refine.

    Args:
        prompt_loader: PromptLoader for rendering P-08 prompt.
        draft: Current WriterOutput draft to refine.
        critic: Optional CriticOutput with suggestions.
        user_demand: Original user demand text.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    try:
        rendered = prompt_loader.render(
            _P08_PROMPT_ID,
            current_draft=draft.model_dump_json(),
            critic_suggestions=json.dumps(
                critic.revise_suggestions if critic else [],
            ),
            rubric_failures=json.dumps(
                critic.rubric_failures if critic else [],
            ),
            user_demand=user_demand,
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P08_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


def build_p08b_messages(  # noqa: PLR0917
    prompt_loader: PromptLoader,
    draft: WriterOutput,
    sanitized_feedback: str,
    section_targets: list[str],
    section_manifest: dict[str, str],
    critic: CriticOutput | None,
    user_demand: str,
) -> list[dict[str, str]]:
    """Build P-08b LLM message list for feedback-driven section edit.

    Args:
        prompt_loader: PromptLoader for rendering P-08b prompt.
        draft: Current WriterOutput draft to edit.
        sanitized_feedback: Sanitized user feedback text (post-EC-05a).
        section_targets: List of section headings to target.
        section_manifest: Dict mapping headings to content hashes.
        critic: Optional CriticOutput with additional suggestions.
        user_demand: Original user demand text.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    try:
        rendered = prompt_loader.render(
            _P08B_PROMPT_ID,
            current_draft=draft.model_dump_json(),
            user_feedback=sanitized_feedback,
            section_targets=json.dumps(section_targets),
            section_manifest=json.dumps(section_manifest),
            critic_suggestions=json.dumps(
                critic.revise_suggestions if critic else [],
            ),
            user_demand=user_demand,
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P08B_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


# ------------------------------------------------------------------
# Post-processors
# ------------------------------------------------------------------


def _split_sections(markdown: str) -> dict[str, str]:
    """Split markdown into sections by heading boundaries.

    Uses ``## Heading`` as section boundaries. Returns dict mapping
    heading text to section content (including heading line).
    """
    lines = markdown.split("\n")
    sections: dict[str, str] = {}
    current_heading: str | None = None
    current_lines: list[str] = []

    for line in lines:
        match = _HEADING_RE.match(line)
        if match:
            # Save previous section
            if current_heading is not None:
                sections[current_heading] = "\n".join(current_lines)
            current_heading = match.group(2).strip()
            if current_heading in sections:
                logger.warning("duplicate_heading", heading=current_heading)
            current_lines = [line]
        else:
            current_lines.append(line)

    # Save last section
    if current_heading is not None:
        sections[current_heading] = "\n".join(current_lines)
    elif current_lines:
        # No headings at all -- entire content is one section
        sections[""] = "\n".join(current_lines)

    return sections


def _content_hash(text: str) -> str:
    """Compute SHA-256 hash of normalized text content.

    Normalizes whitespace for stable comparison.
    """
    normalized = re.sub(r"\s+", " ", text.strip())
    return hashlib.sha256(normalized.encode()).hexdigest()


def build_section_manifest(markdown: str) -> dict[str, str]:
    """Build section manifest: heading -> content hash.

    Args:
        markdown: The draft markdown to build manifest from.

    Returns:
        Dict mapping section headings to their SHA-256 content hashes.
    """
    sections = _split_sections(markdown)
    return {heading: _content_hash(content) for heading, content in sections.items()}


def check_section_diff(
    original_md: str,
    revised_md: str,
    section_targets: list[str],
) -> dict[str, dict[str, Any]]:
    """Verify only targeted sections changed between original and revised.

    Args:
        original_md: Original draft markdown.
        revised_md: Revised draft markdown.
        section_targets: List of section headings that were targeted.

    Returns:
        Dict mapping section headings to diff info with keys:
        changed (bool), content_hash_original, content_hash_revised.
    """
    original_sections = _split_sections(original_md)
    revised_sections = _split_sections(revised_md)

    result: dict[str, dict[str, Any]] = {}
    target_set = set(section_targets) if section_targets else set()

    all_headings = set(original_sections.keys()) | set(
        revised_sections.keys(),
    )

    for heading in all_headings:
        orig_content = original_sections.get(heading, "")
        rev_content = revised_sections.get(heading, "")
        orig_hash = _content_hash(orig_content)
        rev_hash = _content_hash(rev_content)

        if not target_set:
            # No targets specified: all changes permitted
            result[heading] = {
                "changed": orig_hash != rev_hash,
                "content_hash_original": orig_hash,
                "content_hash_revised": rev_hash,
            }
        elif heading in target_set:
            result[heading] = {
                "changed": orig_hash != rev_hash,
                "content_hash_original": orig_hash,
                "content_hash_revised": rev_hash,
            }
        else:
            result[heading] = {
                "changed": orig_hash != rev_hash,
                "content_hash_original": orig_hash,
                "content_hash_revised": rev_hash,
            }
            if orig_hash != rev_hash:
                logger.info(
                    "section_leakage",
                    section=heading,
                    detail="untouched_section_modified",
                )

    return result


def merge_citations(
    original: WriterOutput,
    revised: WriterOutput,
) -> WriterOutput:
    """Merge citations and sources from original into revised if needed.

    Post-processor defense-in-depth: if the LLM drops citations or
    sources present in the original, merge them back. This ensures
    Editor never loses Researcher-introduced citations (BR-17).
    """
    # Merge sources
    orig_sources = set(original.sources)
    rev_sources = set(revised.sources)
    missing_sources = orig_sources - rev_sources

    merged_sources = list(revised.sources) + sorted(missing_sources)

    # Merge citations by URL
    orig_citation_urls = {c.url for c in original.citations if c.url}
    rev_citation_urls = {c.url for c in revised.citations if c.url}
    missing_urls = orig_citation_urls - rev_citation_urls
    missing_citations = [c for c in original.citations if c.url in missing_urls]

    merged_citations = list(revised.citations) + missing_citations

    if missing_sources or missing_citations:
        logger.debug(
            "citation_merge",
            merged_sources=len(missing_sources),
            merged_citations=len(missing_citations),
        )

    return revised.model_copy(
        update={
            "sources": merged_sources,
            "citations": merged_citations,
        }
    )


# ------------------------------------------------------------------
# P-12 dispatch helpers
# ------------------------------------------------------------------

_P12_PROMPT_ID = "P-12.writer.partial_regen"

# Pattern to detect unfixable sections in rubric failures.
_UNFIXABLE_PATTERNS: frozenset[str] = frozenset(
    {"section_unfixable", "section-unfixable", "unfixable"},
)


def detect_unfixable_section(
    critic_output: CriticOutput | None,
) -> str | None:
    """Detect if Critic flagged a section as unfixable.

    Scans ``rubric_failures`` for entries matching the unfixable
    pattern.  Returns the section identifier (the part after the
    colon, or the full string) when found, ``None`` otherwise.

    Args:
        critic_output: Last CriticOutput from state.

    Returns:
        Section name if an unfixable entry was found, else ``None``.
    """
    if critic_output is None:
        return None

    for entry in critic_output.rubric_failures:
        entry_lower = entry.lower()
        for pattern in _UNFIXABLE_PATTERNS:
            if pattern in entry_lower:
                # Extract section name after colon if present.
                if ":" in entry:
                    return entry.split(":", 1)[1].strip()
                return entry

    # Also check revise_suggestions for unfixable markers.
    for suggestion in critic_output.revise_suggestions:
        suggestion_lower = suggestion.lower()
        for pattern in _UNFIXABLE_PATTERNS:
            if pattern in suggestion_lower:
                if ":" in suggestion:
                    return suggestion.split(":", 1)[1].strip()
                return suggestion

    return None
