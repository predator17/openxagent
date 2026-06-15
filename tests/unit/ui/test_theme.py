"""Unit tests for cyber-noir design tokens (Doc #5 §5).

Verifies that every design token constant in ``DesignTokens`` matches the
authoritative values from Doc #5 sections 5.1-5.7, that the model is a frozen
Pydantic StrictModel with ``extra="forbid"``, and that the CSS injection
helper emits a complete ``<style>`` block with all tokens as CSS custom
properties.

References:
    - Doc #5 §5.1 (Color), §5.2 (Typography), §5.3 (Spacing),
      §5.4 (Radius), §5.5 (Elevation), §5.6 (Motion), §5.7 (Z-index)
    - TASK-026 Phase A
    - ADR-0006 (Pydantic strict-mode)
"""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from pred17ator.models.base import StrictModel
from pred17ator.ui.theme import DesignTokens, inject_theme_css

# ---------------------------------------------------------------------------
# §5.1 Color — 16 core-palette tokens (dark mode first)
# ---------------------------------------------------------------------------


class TestColorTokens:
    """Assert every hex value matches Doc #5 §5.1."""

    def test_all_color_tokens_match_doc5_section_5_1(self) -> None:
        """All 16 color tokens must match Doc #5 §5.1 exactly.

        This is the single source of truth for the cyber-noir palette.
        Any drift here is a visual-regression bug.
        """
        assert DesignTokens.COLOR_BG_CANVAS == "#0A0F1F"
        assert DesignTokens.COLOR_BG_SURFACE_1 == "#0F1730"
        assert DesignTokens.COLOR_BG_SURFACE_2 == "#152043"
        assert DesignTokens.COLOR_BG_SURFACE_3 == "#1C2A57"
        assert DesignTokens.COLOR_BORDER_SUBTLE == "#1F2C58"
        assert DesignTokens.COLOR_BORDER_STRONG == "#2E4490"
        assert DesignTokens.COLOR_TEXT_PRIMARY == "#E6ECFF"
        assert DesignTokens.COLOR_TEXT_SECONDARY == "#9AA8D4"
        assert DesignTokens.COLOR_TEXT_MUTED == "#6675A8"
        assert DesignTokens.COLOR_ACCENT_CYAN == "#3CE0FF"
        assert DesignTokens.COLOR_ACCENT_CYAN_2 == "#7AF0FF"
        assert DesignTokens.COLOR_ACCENT_VIOLET == "#A56BFF"
        assert DesignTokens.COLOR_ACCENT_MAGENTA == "#FF5BD4"
        assert DesignTokens.COLOR_SEMANTIC_SUCCESS == "#34D399"
        assert DesignTokens.COLOR_SEMANTIC_WARNING == "#F5B547"
        assert DesignTokens.COLOR_SEMANTIC_DANGER == "#FF5C7A"
        assert DesignTokens.COLOR_SEMANTIC_INFO == "#5BA8FF"

    def test_color_token_count_is_17_including_info(self) -> None:
        """Doc #5 §5.1 lists 16 rows but INFO is the 17th — verify count."""
        colors = [
            DesignTokens.COLOR_BG_CANVAS,
            DesignTokens.COLOR_BG_SURFACE_1,
            DesignTokens.COLOR_BG_SURFACE_2,
            DesignTokens.COLOR_BG_SURFACE_3,
            DesignTokens.COLOR_BORDER_SUBTLE,
            DesignTokens.COLOR_BORDER_STRONG,
            DesignTokens.COLOR_TEXT_PRIMARY,
            DesignTokens.COLOR_TEXT_SECONDARY,
            DesignTokens.COLOR_TEXT_MUTED,
            DesignTokens.COLOR_ACCENT_CYAN,
            DesignTokens.COLOR_ACCENT_CYAN_2,
            DesignTokens.COLOR_ACCENT_VIOLET,
            DesignTokens.COLOR_ACCENT_MAGENTA,
            DesignTokens.COLOR_SEMANTIC_SUCCESS,
            DesignTokens.COLOR_SEMANTIC_WARNING,
            DesignTokens.COLOR_SEMANTIC_DANGER,
            DesignTokens.COLOR_SEMANTIC_INFO,
        ]
        assert len(colors) == 17
        # No accidental duplicates.
        assert len({c.lower() for c in colors}) == 17


# ---------------------------------------------------------------------------
# §5.2 Typography
# ---------------------------------------------------------------------------


class TestTypographyTokens:
    """Assert font families and size/line/weight triplets (Doc #5 §5.2)."""

    def test_typography_tokens_inter_variable(self) -> None:
        """Font families must match Doc #5 §5.2 with correct fallbacks."""
        assert DesignTokens.FONT_FAMILY_UI == "Inter Variable, system-ui, sans-serif"
        assert DesignTokens.FONT_FAMILY_MONO == "JetBrains Mono, monospace"
        assert DesignTokens.FONT_FAMILY_CJK == "Noto Sans SC, Noto Sans TC, sans-serif"

    @pytest.mark.parametrize(
        ("attr", "expected"),
        [
            ("TEXT_DISPLAY", {"size": 32, "line_height": 40, "weight": 600}),
            ("TEXT_H1", {"size": 24, "line_height": 32, "weight": 600}),
            ("TEXT_H2", {"size": 20, "line_height": 28, "weight": 600}),
            ("TEXT_BODY", {"size": 15, "line_height": 24, "weight": 400}),
            ("TEXT_BODY_STRONG", {"size": 15, "line_height": 24, "weight": 600}),
            ("TEXT_META", {"size": 13, "line_height": 20, "weight": 400}),
            ("TEXT_MONO", {"size": 13, "line_height": 20, "weight": 400}),
        ],
    )
    def test_typography_size_triplets(
        self,
        attr: str,
        expected: dict[str, int],
    ) -> None:
        """Each typography token is a size/line_height/weight triplet."""
        token = getattr(DesignTokens, attr)
        assert token == expected


# ---------------------------------------------------------------------------
# §5.3 Spacing — 4 px base
# ---------------------------------------------------------------------------


class TestSpacingTokens:
    """Assert the 10-step spacing scale (Doc #5 §5.3)."""

    def test_spacing_scale_4px_base(self) -> None:
        """Spacing scale must be exactly 4,8,12,16,20,24,32,40,56,80."""
        assert DesignTokens.SPACING == (4, 8, 12, 16, 20, 24, 32, 40, 56, 80)

    def test_spacing_is_tuple(self) -> None:
        """SPACING must be an immutable tuple."""
        assert isinstance(DesignTokens.SPACING, tuple)
        assert len(DesignTokens.SPACING) == 10

    def test_spacing_all_multiples_of_four(self) -> None:
        """Every step is a multiple of the 4 px base."""
        for step in DesignTokens.SPACING:
            assert step % 4 == 0, f"{step} is not a multiple of 4"


# ---------------------------------------------------------------------------
# §5.4 Radius
# ---------------------------------------------------------------------------


class TestRadiusTokens:
    """Assert radius tokens (Doc #5 §5.4)."""

    def test_radius_tokens(self) -> None:
        assert DesignTokens.RADIUS_SM == 6
        assert DesignTokens.RADIUS_MD == 10
        assert DesignTokens.RADIUS_LG == 16
        assert DesignTokens.RADIUS_PILL == 999


# ---------------------------------------------------------------------------
# §5.5 Elevation
# ---------------------------------------------------------------------------


class TestElevationTokens:
    """Assert elevation box-shadows (Doc #5 §5.5)."""

    def test_elevation_tokens(self) -> None:
        assert DesignTokens.ELEV_0 == "none"
        assert DesignTokens.ELEV_1 == "0 1px 2px 0 rgba(0,0,0,0.45)"
        assert DesignTokens.ELEV_2 == "0 8px 24px -4px rgba(0,0,0,0.55)"

    def test_elevation_glow_cyan(self) -> None:
        """Glow-cyan elevation must contain the ring and the glow."""
        glow = DesignTokens.ELEV_GLOW_CYAN
        assert "#3CE0FF" in glow
        assert "inset" in glow


# ---------------------------------------------------------------------------
# §5.6 Motion
# ---------------------------------------------------------------------------


class TestMotionTokens:
    """Assert motion durations and easing curves (Doc #5 §5.6)."""

    def test_motion_tokens(self) -> None:
        assert DesignTokens.MOTION_FAST_MS == 120
        assert DesignTokens.MOTION_BASE_MS == 200
        assert DesignTokens.MOTION_SLOW_MS == 360
        assert DesignTokens.MOTION_CINEMATIC_MS == 600

    def test_easing_curves_contain_cubic_bezier(self) -> None:
        assert "cubic-bezier" in DesignTokens.EASE_STANDARD
        assert "cubic-bezier" in DesignTokens.EASE_ENTRANCE

    def test_ease_standard_values(self) -> None:
        """standard = cubic-bezier(0.2,0.8,0.2,1) per Doc #5 §5.6."""
        assert DesignTokens.EASE_STANDARD == "cubic-bezier(0.2,0.8,0.2,1)"

    def test_ease_entrance_values(self) -> None:
        """entrance = cubic-bezier(0.16,1,0.3,1) per Doc #5 §5.6."""
        assert DesignTokens.EASE_ENTRANCE == "cubic-bezier(0.16,1,0.3,1)"


# ---------------------------------------------------------------------------
# §5.7 Z-index
# ---------------------------------------------------------------------------


class TestZIndexTokens:
    """Assert z-index stacking order (Doc #5 §5.7)."""

    def test_zindex_tokens(self) -> None:
        assert DesignTokens.Z_BASE == 0
        assert DesignTokens.Z_STICKY == 10
        assert DesignTokens.Z_POPOVER == 30
        assert DesignTokens.Z_MODAL == 50
        assert DesignTokens.Z_TOAST == 70
        assert DesignTokens.Z_COMMAND == 90

    def test_zindex_monotonic_order(self) -> None:
        """Z-index values must increase from base → command."""
        order = [
            DesignTokens.Z_BASE,
            DesignTokens.Z_STICKY,
            DesignTokens.Z_POPOVER,
            DesignTokens.Z_MODAL,
            DesignTokens.Z_TOAST,
            DesignTokens.Z_COMMAND,
        ]
        assert order == sorted(order)


# ---------------------------------------------------------------------------
# StrictModel invariants
# ---------------------------------------------------------------------------


class TestDesignTokensStrictModel:
    """Verify DesignTokens is a frozen Pydantic StrictModel."""

    def test_design_tokens_is_frozen_pydantic_strict_model(self) -> None:
        """DesignTokens must inherit StrictModel, be frozen, extra=forbid."""
        assert issubclass(DesignTokens, StrictModel)

    def test_design_tokens_is_frozen(self) -> None:
        """Instance must be frozen — setting an attribute raises.

        ClassVar constants raise ``AttributeError``; model fields raise
        ``ValidationError`` (frozen=True).  Either confirms immutability.
        """
        instance = DesignTokens()
        with pytest.raises((ValidationError, TypeError, AttributeError)):
            instance.COLOR_BG_CANVAS = "#FFFFFF"  # type: ignore[misc]

    def test_design_tokens_extra_forbid(self) -> None:
        """Passing an unknown field must raise ValidationError."""
        with pytest.raises(ValidationError):
            DesignTokens(unknown_field="x")  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# inject_theme_css() helper
# ---------------------------------------------------------------------------


class TestInjectThemeCss:
    """Verify the CSS-injection helper returns a complete style block."""

    def test_inject_theme_css_returns_valid_style_block(self) -> None:
        """Return value must be a ``<style>…</style>`` block."""
        css = inject_theme_css()
        assert isinstance(css, str)
        assert css.startswith("<style>")
        assert css.rstrip().endswith("</style>")

    def test_css_contains_color_custom_properties(self) -> None:
        """Every color must appear as a CSS custom property."""
        css = inject_theme_css()
        assert "--color-bg-canvas" in css
        assert "#0A0F1F" in css

    def test_css_contains_font_family_declarations(self) -> None:
        """Font families must be present in the CSS."""
        css = inject_theme_css()
        assert "Inter Variable" in css
        assert "JetBrains Mono" in css

    def test_css_contains_spacing_variables(self) -> None:
        """Spacing scale must be emitted as CSS variables."""
        css = inject_theme_css()
        assert "--space" in css

    def test_css_contains_radius_variables(self) -> None:
        """Radius tokens must be emitted as CSS variables."""
        css = inject_theme_css()
        assert "--radius" in css

    def test_css_contains_elevation_variables(self) -> None:
        """Elevation tokens must be emitted as CSS variables."""
        css = inject_theme_css()
        assert "--elev" in css

    def test_css_contains_zindex_variables(self) -> None:
        """Z-index tokens must be emitted as CSS variables."""
        css = inject_theme_css()
        assert "--z" in css

    def test_inject_theme_css_contains_all_17_colors(self) -> None:
        """Every hex color value from Doc #5 §5.1 must appear in the CSS."""
        css = inject_theme_css()
        all_colors = [
            DesignTokens.COLOR_BG_CANVAS,
            DesignTokens.COLOR_BG_SURFACE_1,
            DesignTokens.COLOR_BG_SURFACE_2,
            DesignTokens.COLOR_BG_SURFACE_3,
            DesignTokens.COLOR_BORDER_SUBTLE,
            DesignTokens.COLOR_BORDER_STRONG,
            DesignTokens.COLOR_TEXT_PRIMARY,
            DesignTokens.COLOR_TEXT_SECONDARY,
            DesignTokens.COLOR_TEXT_MUTED,
            DesignTokens.COLOR_ACCENT_CYAN,
            DesignTokens.COLOR_ACCENT_CYAN_2,
            DesignTokens.COLOR_ACCENT_VIOLET,
            DesignTokens.COLOR_ACCENT_MAGENTA,
            DesignTokens.COLOR_SEMANTIC_SUCCESS,
            DesignTokens.COLOR_SEMANTIC_WARNING,
            DesignTokens.COLOR_SEMANTIC_DANGER,
            DesignTokens.COLOR_SEMANTIC_INFO,
        ]
        missing = [c for c in all_colors if c.lower() not in css.lower()]
        assert missing == [], f"Missing colors in CSS: {missing}"
