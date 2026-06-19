"""Publish Confirmation page (Doc #5 S-08).

Shows platform tiles (Medium / WeChat / X) with per-platform publish
status, a Publish button (enabled when human-approved but not yet
published), a Rollback button visible within the 5-minute rollback
window after publishing, and confirmation details (URLs, timestamps).

When there is no approved draft or publish data, an empty-state message
is shown.

Streamlit is imported lazily inside ``render()`` per TASK-026 KD-10.

References:
    - Doc #5 §7 S-08 (Publish Confirmation)
    - BR-01 (no auto-publish; human approval mandatory)
    - TASK-026 Phase C-2
"""

from __future__ import annotations

import time
from typing import Any

import structlog

_log = structlog.get_logger(__name__)

# Rollback window in seconds (5 minutes).
_ROLLBACK_WINDOW_SECONDS: int = 300

# Session-state keys.
_APPROVED_KEY: str = "human_approved"
_PUBLISHED_KEY: str = "published"
_RESULTS_KEY: str = "publish_results"
_TIMESTAMP_KEY: str = "publish_timestamp"
_PUBLISH_ACTION_KEY: str = "publish_action"
_DRAFT_KEY: str = "current_draft"

# Platform display order.
_PLATFORMS: list[str] = ["medium", "wechat", "x"]

# UI text constants.
_EMPTY_MSG: str = "Nothing to publish yet"
_PUBLISH_LABEL: str = "Publish"
_ROLLBACK_LABEL: str = "Rollback"
_NO_URL_MSG: str = "N/A"


def render() -> None:
    """Render the Publish Confirmation page.

    Reads ``human_approved``, ``published``, and ``publish_results``
    from ``st.session_state``.  Renders platform tiles, publish /
    rollback buttons, and confirmation details.  Shows an empty-state
    message when no approved draft or publish data exists.
    """
    import streamlit as st

    approved: bool = st.session_state.get(_APPROVED_KEY, False)
    published: bool = st.session_state.get(_PUBLISHED_KEY, False)
    results: list[dict[str, Any]] = st.session_state.get(
        _RESULTS_KEY,
        [],
    )

    _log.debug(
        "publish_render",
        approved=approved,
        published=published,
        result_count=len(results),
    )

    # --- Empty state ---
    if not approved and not results:
        st.info(_EMPTY_MSG)
        return

    # --- Platform tiles ---
    cols = st.columns(len(_PLATFORMS))
    for col, platform in zip(cols, _PLATFORMS, strict=False):
        with col:
            _render_platform_tile(platform, results)

    # --- Publish button (approved but not published) ---
    if approved and not published and st.button(_PUBLISH_LABEL, type="primary"):
        # Export the draft to a local Markdown file (TASK-050 local export).
        from datetime import UTC, datetime
        import os
        from pathlib import Path

        drafts_dir = Path(os.environ.get("PRED17_PUBLISHER_DRAFTS_DIR", "./drafts"))
        drafts_dir.mkdir(parents=True, exist_ok=True)

        draft = st.session_state.get(_DRAFT_KEY)
        markdown_content = ""
        title = "untitled"
        if draft:
            if hasattr(draft, "draft_markdown"):
                markdown_content = draft.draft_markdown
                title = getattr(getattr(draft, "medium", None), "title", "untitled")
            elif isinstance(draft, dict):
                markdown_content = draft.get("draft_markdown", "")
                title = draft.get("medium", {}).get("title", "untitled")

        date_tag = datetime.now(UTC).strftime("%Y-%m-%d")
        safe_title = "".join(c if c.isalnum() or c in "-_" else "-" for c in title)[:50]
        filename = f"{date_tag}_{safe_title}.md"
        filepath = drafts_dir / filename

        filepath.write_text(
            f"# {title}\n\n{markdown_content}\n",
            encoding="utf-8",
        )

        st.session_state["published"] = True
        st.session_state["publish_timestamp"] = datetime.now(UTC).isoformat()
        st.session_state["publish_results"] = [
            {
                "platform": "markdown-export",
                "status": "published",
                "url": f"file://{filepath.absolute()}",
            }
        ]
        st.success(f"✅ Article exported to: {filepath.absolute()}")
        st.balloons()
        _log.info("markdown_exported", path=str(filepath))

    # --- Rollback button (published → un-publish) ---
    if published and st.button("↩️ Rollback", type="secondary"):
        st.session_state["published"] = False
        st.session_state["publish_results"] = []
        st.session_state.pop("publish_timestamp", None)
        st.warning("Publication rolled back. Draft is unpublished.")
        _log.info("publication_rolled_back")

    # --- Confirmation details ---
    _render_confirmation(results)


def _render_platform_tile(
    platform: str,
    results: list[dict[str, Any]],
) -> None:
    """Render a single platform tile with name, status, and URL.

    Args:
        platform: Platform key (``"medium"``, ``"wechat"``, ``"x"``).
        results: List of publish-result dicts from session_state.

    References:
        Doc #5 S-08 (platform tiles).
    """
    import streamlit as st

    result = next(
        (r for r in results if r.get("platform") == platform),
        None,
    )
    status = str(result.get("status", "pending")) if result else "pending"
    url = result.get("url") if result else None

    st.markdown(f"**{platform.title()}**")
    st.markdown(f"Status: {status}")
    if url:
        st.markdown(f"URL: {url}")


def _maybe_render_rollback() -> None:
    """Render a Rollback button if within the 5-minute window.

    Reads ``publish_timestamp`` from ``st.session_state`` and renders
    the button only when ``time.time() - timestamp < 300``.

    References:
        Doc #5 S-08 (rollback window).
    """
    import streamlit as st

    publish_ts = st.session_state.get(_TIMESTAMP_KEY)
    if publish_ts is None:
        return
    elapsed = time.time() - float(publish_ts)
    if elapsed < _ROLLBACK_WINDOW_SECONDS and st.button(
        _ROLLBACK_LABEL,
    ):
        st.session_state[_PUBLISH_ACTION_KEY] = "rollback"
        _log.info("rollback_requested", elapsed=elapsed)


def _render_confirmation(
    results: list[dict[str, Any]],
) -> None:
    """Render publish confirmation details (URLs, timestamps).

    Args:
        results: List of publish-result dicts.

    References:
        Doc #5 S-08 (confirmation details).
    """
    import streamlit as st

    for result in results:
        if result.get("status") != "published":
            continue
        platform = str(result.get("platform", "unknown"))
        url = str(result.get("url", _NO_URL_MSG))
        timestamp = str(result.get("timestamp", _NO_URL_MSG))
        st.markdown(f"**Published** \u00b7 {platform.title()} \u00b7 {url} \u00b7 {timestamp}")


if __name__ == "__main__":
    render()
