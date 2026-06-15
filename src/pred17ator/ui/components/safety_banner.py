"""SafetyBanner molecule — Content-Safety verdict banner.

Renders the Content Safety Agent verdict (Doc #5 §6.2).  The banner
colour and label follow ``recommended_action``:

    - ``"block"``   → red    full-width banner (``COLOR_SEMANTIC_DANGER``)
    - ``"revise"``  → amber  banner          (``COLOR_SEMANTIC_WARNING``)
    - ``"approve"`` → green  pass chip       (``COLOR_SEMANTIC_SUCCESS``)

When ``flags`` is supplied each flag is listed, and when
``wechat_safe`` is ``False`` an amber WeChat-policy warning indicator is
appended regardless of the action.

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.2 (SafetyBanner)
    - Doc #5 §5.1 (colours), §6.1 (review screen safety states)
    - TASK-026 Phase B
"""

from __future__ import annotations

import structlog

from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# recommended_action → (semantic colour, human label).
_ACTION_STYLE: dict[str, tuple[str, str]] = {
    "block": (DesignTokens.COLOR_SEMANTIC_DANGER, "block"),
    "revise": (DesignTokens.COLOR_SEMANTIC_WARNING, "revise"),
    "approve": (DesignTokens.COLOR_SEMANTIC_SUCCESS, "pass"),
}


def render_safety_banner(
    action: str | None,
    passed: bool | None = None,
    wechat_safe: bool | None = None,
    flags: list[str] | None = None,
) -> None:
    """Render the Content Safety verdict banner.

    Args:
        action: The safety ``recommended_action`` — ``"block"``,
            ``"revise"``, ``"approve"``, or ``None`` for a neutral state.
        passed: Whether the safety gate passed overall (rendered as a
            short tag when not ``None``).
        wechat_safe: WeChat policy safety flag.  When ``False`` an amber
            WeChat-policy warning indicator is appended.
        flags: Optional list of safety-flag identifiers to display.

    Raises:
        ValueError: If ``action`` is not a recognised value.

    References:
        Doc #5 §6.2 (SafetyBanner), §5.1 (colours).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    if action is not None and action not in _ACTION_STYLE:
        msg = f"Unknown safety action: {action!r}"
        raise ValueError(msg)

    _log.debug(
        "render_safety_banner",
        action=action,
        passed=passed,
        wechat_safe=wechat_safe,
        flag_count=len(flags) if flags else 0,
    )

    if action is None:
        color = DesignTokens.COLOR_TEXT_MUTED
        verdict = "pending"
    else:
        color, verdict = _ACTION_STYLE[action]

    parts: list[str] = [
        f'<div class="safety-banner" style="display:flex;flex-wrap:wrap;'
        f"align-items:center;gap:8px;padding:8px 12px;border-radius:"
        f"{DesignTokens.RADIUS_MD}px;border:1px solid {color};"
        f'background:{DesignTokens.COLOR_BG_SURFACE_2};">'
        f'<span class="safety-banner__verdict" '
        f'style="color:{color};font-weight:600;">Safety: {verdict}</span>'
    ]

    if passed is not None:
        tag = "passed" if passed else "failed"
        parts.append(
            f'<span class="safety-banner__passed" '
            f'style="color:{DesignTokens.COLOR_TEXT_MUTED};font-size:13px;">'
            f"{tag}</span>"
        )

    parts.extend(
        f'<span class="safety-banner__flag" '
        f'style="color:{DesignTokens.COLOR_TEXT_SECONDARY};font-size:13px;">'
        f"{flag}</span>"
        for flag in flags or []
    )

    if wechat_safe is False:
        parts.append(
            f'<span class="safety-banner__wechat" '
            f'style="color:{DesignTokens.COLOR_SEMANTIC_WARNING};'
            f'font-size:13px;">WeChat: unsafe</span>'
        )
    elif wechat_safe is True:
        parts.append(
            f'<span class="safety-banner__wechat" '
            f'style="color:{DesignTokens.COLOR_SEMANTIC_SUCCESS};'
            f'font-size:13px;">WeChat: safe</span>'
        )

    parts.append("</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)
