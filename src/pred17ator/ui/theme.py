"""Cyber-noir dark-mode theme tokens for the Streamlit UI (Doc #5 §5).

All design tokens are compile-time ``ClassVar`` constants on the frozen
``DesignTokens`` Pydantic StrictModel.  ``inject_theme_css()`` emits a
complete ``<style>`` block with every token as a CSS custom property so
that Streamlit components and custom HTML can reference them.

References:
    - Doc #5 §5.1 (Color), §5.2 (Typography), §5.3 (Spacing),
      §5.4 (Radius), §5.5 (Elevation), §5.6 (Motion), §5.7 (Z-index)
    - Doc #5 §18.3 (.streamlit/config.toml)
    - ADR-0006 (Pydantic strict-mode), ADR-0015 (Streamlit)
    - TASK-026 Phase A
"""

from __future__ import annotations

from typing import ClassVar

import structlog

from pred17ator.models.base import StrictModel

_log = structlog.get_logger(__name__)


class DesignTokens(StrictModel):
    """Cyber-noir design tokens (Doc #5 §5).

    All tokens are ``ClassVar`` constants — Pydantic does not treat them as
    model fields, so no validation runs on them.  The class itself is a
    frozen StrictModel with ``extra="forbid"`` (inherited), satisfying the
    contract that tokens live on an immutable, strict container.
    """

    # --- §5.1 Color (17 tokens) ---
    COLOR_BG_CANVAS: ClassVar[str] = "#0A0F1F"
    COLOR_BG_SURFACE_1: ClassVar[str] = "#0F1730"
    COLOR_BG_SURFACE_2: ClassVar[str] = "#152043"
    COLOR_BG_SURFACE_3: ClassVar[str] = "#1C2A57"
    COLOR_BORDER_SUBTLE: ClassVar[str] = "#1F2C58"
    COLOR_BORDER_STRONG: ClassVar[str] = "#2E4490"
    COLOR_TEXT_PRIMARY: ClassVar[str] = "#E6ECFF"
    COLOR_TEXT_SECONDARY: ClassVar[str] = "#9AA8D4"
    COLOR_TEXT_MUTED: ClassVar[str] = "#6675A8"
    COLOR_ACCENT_CYAN: ClassVar[str] = "#3CE0FF"
    COLOR_ACCENT_CYAN_2: ClassVar[str] = "#7AF0FF"
    COLOR_ACCENT_VIOLET: ClassVar[str] = "#A56BFF"
    COLOR_ACCENT_MAGENTA: ClassVar[str] = "#FF5BD4"
    COLOR_SEMANTIC_SUCCESS: ClassVar[str] = "#34D399"
    COLOR_SEMANTIC_WARNING: ClassVar[str] = "#F5B547"
    COLOR_SEMANTIC_DANGER: ClassVar[str] = "#FF5C7A"
    COLOR_SEMANTIC_INFO: ClassVar[str] = "#5BA8FF"

    # --- §5.2 Typography ---
    FONT_FAMILY_UI: ClassVar[str] = "Inter Variable, system-ui, sans-serif"
    FONT_FAMILY_MONO: ClassVar[str] = "JetBrains Mono, monospace"
    FONT_FAMILY_CJK: ClassVar[str] = "Noto Sans SC, Noto Sans TC, sans-serif"

    TEXT_DISPLAY: ClassVar[dict[str, int]] = {
        "size": 32,
        "line_height": 40,
        "weight": 600,
    }
    TEXT_H1: ClassVar[dict[str, int]] = {"size": 24, "line_height": 32, "weight": 600}
    TEXT_H2: ClassVar[dict[str, int]] = {"size": 20, "line_height": 28, "weight": 600}
    TEXT_BODY: ClassVar[dict[str, int]] = {"size": 15, "line_height": 24, "weight": 400}
    TEXT_BODY_STRONG: ClassVar[dict[str, int]] = {
        "size": 15,
        "line_height": 24,
        "weight": 600,
    }
    TEXT_META: ClassVar[dict[str, int]] = {
        "size": 13,
        "line_height": 20,
        "weight": 400,
    }
    TEXT_MONO: ClassVar[dict[str, int]] = {
        "size": 13,
        "line_height": 20,
        "weight": 400,
    }

    # --- §5.3 Spacing (4 px base, 10 steps) ---
    SPACING: ClassVar[tuple[int, ...]] = (4, 8, 12, 16, 20, 24, 32, 40, 56, 80)

    # --- §5.4 Radius ---
    RADIUS_SM: ClassVar[int] = 6
    RADIUS_MD: ClassVar[int] = 10
    RADIUS_LG: ClassVar[int] = 16
    RADIUS_PILL: ClassVar[int] = 999

    # --- §5.5 Elevation ---
    ELEV_0: ClassVar[str] = "none"
    ELEV_1: ClassVar[str] = "0 1px 2px 0 rgba(0,0,0,0.45)"
    ELEV_2: ClassVar[str] = "0 8px 24px -4px rgba(0,0,0,0.55)"
    ELEV_GLOW_CYAN: ClassVar[str] = "0 0 0 1px #3CE0FF inset, 0 0 24px 0 rgba(60,224,255,0.25)"

    # --- §5.6 Motion ---
    MOTION_FAST_MS: ClassVar[int] = 120
    MOTION_BASE_MS: ClassVar[int] = 200
    MOTION_SLOW_MS: ClassVar[int] = 360
    MOTION_CINEMATIC_MS: ClassVar[int] = 600
    EASE_STANDARD: ClassVar[str] = "cubic-bezier(0.2,0.8,0.2,1)"
    EASE_ENTRANCE: ClassVar[str] = "cubic-bezier(0.16,1,0.3,1)"

    # --- §5.7 Z-index ---
    Z_BASE: ClassVar[int] = 0
    Z_STICKY: ClassVar[int] = 10
    Z_POPOVER: ClassVar[int] = 30
    Z_MODAL: ClassVar[int] = 50
    Z_TOAST: ClassVar[int] = 70
    Z_COMMAND: ClassVar[int] = 90


def inject_theme_css() -> str:
    """Return a ``<style>`` block with all design tokens as CSS variables.

    The returned string is intended for ``st.markdown(..., unsafe_allow_html=True)``
    so that every Streamlit component and custom HTML fragment can reference
    the cyber-noir palette via ``var(--color-bg-canvas)`` etc.

    Returns:
        A CSS string wrapped in ``<style>…</style>`` containing custom
        properties for every token in :class:`DesignTokens`.

    References:
        Doc #5 §5, §18.3.
    """
    t = DesignTokens
    lines: list[str] = ["<style>", ":root {"]

    # §5.1 Color
    lines.append(f"  --color-bg-canvas: {t.COLOR_BG_CANVAS};")
    lines.append(f"  --color-bg-surface-1: {t.COLOR_BG_SURFACE_1};")
    lines.append(f"  --color-bg-surface-2: {t.COLOR_BG_SURFACE_2};")
    lines.append(f"  --color-bg-surface-3: {t.COLOR_BG_SURFACE_3};")
    lines.append(f"  --color-border-subtle: {t.COLOR_BORDER_SUBTLE};")
    lines.append(f"  --color-border-strong: {t.COLOR_BORDER_STRONG};")
    lines.append(f"  --color-text-primary: {t.COLOR_TEXT_PRIMARY};")
    lines.append(f"  --color-text-secondary: {t.COLOR_TEXT_SECONDARY};")
    lines.append(f"  --color-text-muted: {t.COLOR_TEXT_MUTED};")
    lines.append(f"  --color-accent-cyan: {t.COLOR_ACCENT_CYAN};")
    lines.append(f"  --color-accent-cyan-2: {t.COLOR_ACCENT_CYAN_2};")
    lines.append(f"  --color-accent-violet: {t.COLOR_ACCENT_VIOLET};")
    lines.append(f"  --color-accent-magenta: {t.COLOR_ACCENT_MAGENTA};")
    lines.append(f"  --color-semantic-success: {t.COLOR_SEMANTIC_SUCCESS};")
    lines.append(f"  --color-semantic-warning: {t.COLOR_SEMANTIC_WARNING};")
    lines.append(f"  --color-semantic-danger: {t.COLOR_SEMANTIC_DANGER};")
    lines.append(f"  --color-semantic-info: {t.COLOR_SEMANTIC_INFO};")

    # §5.2 Typography
    lines.append(f"  --font-ui: {t.FONT_FAMILY_UI};")
    lines.append(f"  --font-mono: {t.FONT_FAMILY_MONO};")
    lines.append(f"  --font-cjk: {t.FONT_FAMILY_CJK};")
    for name, tok in [
        ("display", t.TEXT_DISPLAY),
        ("h1", t.TEXT_H1),
        ("h2", t.TEXT_H2),
        ("body", t.TEXT_BODY),
        ("body-strong", t.TEXT_BODY_STRONG),
        ("meta", t.TEXT_META),
        ("mono", t.TEXT_MONO),
    ]:
        lines.append(f"  --text-{name}: {tok['size']}px/{tok['line_height']}px {tok['weight']};")

    # §5.3 Spacing
    for i, step in enumerate(t.SPACING, start=1):
        lines.append(f"  --space-{i}: {step}px;")

    # §5.4 Radius
    lines.append(f"  --radius-sm: {t.RADIUS_SM}px;")
    lines.append(f"  --radius-md: {t.RADIUS_MD}px;")
    lines.append(f"  --radius-lg: {t.RADIUS_LG}px;")
    lines.append(f"  --radius-pill: {t.RADIUS_PILL}px;")

    # §5.5 Elevation
    lines.append(f"  --elev-0: {t.ELEV_0};")
    lines.append(f"  --elev-1: {t.ELEV_1};")
    lines.append(f"  --elev-2: {t.ELEV_2};")
    lines.append(f"  --elev-glow-cyan: {t.ELEV_GLOW_CYAN};")

    # §5.6 Motion
    lines.append(f"  --motion-fast: {t.MOTION_FAST_MS}ms;")
    lines.append(f"  --motion-base: {t.MOTION_BASE_MS}ms;")
    lines.append(f"  --motion-slow: {t.MOTION_SLOW_MS}ms;")
    lines.append(f"  --motion-cinematic: {t.MOTION_CINEMATIC_MS}ms;")
    lines.append(f"  --ease-standard: {t.EASE_STANDARD};")
    lines.append(f"  --ease-entrance: {t.EASE_ENTRANCE};")

    # §5.7 Z-index
    lines.append(f"  --z-base: {t.Z_BASE};")
    lines.append(f"  --z-sticky: {t.Z_STICKY};")
    lines.append(f"  --z-popover: {t.Z_POPOVER};")
    lines.append(f"  --z-modal: {t.Z_MODAL};")
    lines.append(f"  --z-toast: {t.Z_TOAST};")
    lines.append(f"  --z-command: {t.Z_COMMAND};")

    lines.append("}")
    lines.append("</style>")

    css = "\n".join(lines)
    _log.debug("theme_css_injected", char_count=len(css))
    return css
