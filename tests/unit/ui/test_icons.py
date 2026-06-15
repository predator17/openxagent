"""Unit tests for the agent-icon asset set (Doc #5 §4.3).

Verifies that every required SVG icon ships in ``frontend/icons/agents/``
at the correct sizes, that each file is well-formed XML with the expected
``<svg>`` root, ``viewBox`` attribute, and agent-appropriate accent colour,
and that no stray files pollute the directory.

These tests constitute the ``assets-coverage`` CI gate referenced in
Doc #5 §4.3 and Doc #9 §12 -- a missing or malformed icon asset MUST fail
the build.

References:
    - Doc #5 §4.3 (Iconography -- agent monogram manifest)
    - Doc #5 §5.1 (colour tokens: cyan accent #3CE0FF, text.muted #6675A8)
    - Doc #5 §18.1 (frontend/ holds static assets only)
    - Doc #9 §12 (assets-coverage gate)
    - TASK-026 Phase C
"""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

# The icon directory lives at <repo-root>/frontend/icons/agents/.
# From this test file (tests/unit/ui/test_icons.py) the repo root is three
# parents up.
ICONS_DIR = Path(__file__).resolve().parents[3] / "frontend" / "icons" / "agents"

# Front-of-house agents -- rendered in the agent strip; each needs a 24 px
# and a 16 px variant (Doc #5 §4.3).
FRONT_OF_HOUSE_AGENTS = [
    "supervisor",
    "scout",
    "topic_selector",
    "researcher",
    "writer",
    "visual",
    "editor",
    "critic",
    "safety",
    "publisher",
    "analyst",
]

# Back-of-house agents -- rendered on demand in AgentDrawer; 24 px only.
BACK_OF_HOUSE_AGENTS = ["memory", "guardrails"]

# Accent colours (Doc #5 §5.1).
CYAN_ACCENT = "#3CE0FF"
TEXT_MUTED = "#6675A8"


def _expected_filenames() -> list[str]:
    """Return the canonical list of 24 expected SVG filenames."""
    names: list[str] = []
    for agent in FRONT_OF_HOUSE_AGENTS:
        names.append(f"{agent}_24.svg")
        names.append(f"{agent}_16.svg")
    names.extend(f"{agent}_24.svg" for agent in BACK_OF_HOUSE_AGENTS)
    return names


def _all_svgs() -> list[Path]:
    """Return every ``*.svg`` path inside the icon directory (sorted)."""
    if not ICONS_DIR.is_dir():
        return []
    return sorted(ICONS_DIR.glob("*.svg"))


def _read(path: Path) -> str:
    """Read an SVG file's full text content as UTF-8."""
    return path.read_text(encoding="utf-8")


def _parse(path: Path) -> ET.Element:
    """Parse a trusted local SVG asset into an Element.

    The SVG files are first-party project assets committed to the repo,
    so ``defusedxml`` is not required here.
    """
    return ET.fromstring(_read(path))  # noqa: S314 -- trusted local SVG assets


def _local_name(tag: str) -> str:
    """Strip an XML namespace from an ElementTree tag.

    ``{http://www.w3.org/2000/svg}svg`` -> ``svg``.
    """
    return tag.split("}", 1)[-1] if "}" in tag else tag


# ---------------------------------------------------------------------------
# 1-3. Existence of the manifest subsets
# ---------------------------------------------------------------------------


class TestIconExistence:
    """Every icon named in the Doc #5 §4.3 manifest must be present."""

    def test_all_front_of_house_24px_exist(self) -> None:
        """All 11 front-of-house agents must have a ``_24.svg`` file."""
        missing = [
            f"{a}_24.svg"
            for a in FRONT_OF_HOUSE_AGENTS
            if not (ICONS_DIR / f"{a}_24.svg").is_file()
        ]
        assert not missing, f"Missing 24 px icons: {missing}"

    def test_all_front_of_house_16px_exist(self) -> None:
        """All 11 front-of-house agents must have a ``_16.svg`` file."""
        missing = [
            f"{a}_16.svg"
            for a in FRONT_OF_HOUSE_AGENTS
            if not (ICONS_DIR / f"{a}_16.svg").is_file()
        ]
        assert not missing, f"Missing 16 px icons: {missing}"

    def test_all_back_of_house_24px_exist(self) -> None:
        """Memory and Guardrails must each have a ``_24.svg`` file."""
        missing = [
            f"{a}_24.svg" for a in BACK_OF_HOUSE_AGENTS if not (ICONS_DIR / f"{a}_24.svg").is_file()
        ]
        assert not missing, f"Missing back-of-house icons: {missing}"


# ---------------------------------------------------------------------------
# 4. Total count + 12. no stray files
# ---------------------------------------------------------------------------


class TestDirectoryContents:
    """The directory must contain exactly the 24 expected SVGs."""

    def test_total_icon_count(self) -> None:
        """Exactly 24 SVG files must exist in the directory."""
        svgs = _all_svgs()
        count = len(svgs)
        names = [p.name for p in svgs]
        assert count == 24, f"Expected 24 SVG files, found {count}: {names}"

    def test_no_unexpected_files(self) -> None:
        """Only the 24 canonical filenames are permitted -- no stray files.

        This catches ``.DS_Store``, ``.txt``, README droppings, or
        mis-named variants.
        """
        if not ICONS_DIR.is_dir():
            pytest.fail(f"Icon directory does not exist: {ICONS_DIR}")
        expected = set(_expected_filenames())
        actual = {p.name for p in ICONS_DIR.iterdir() if p.is_file()}
        unexpected = actual - expected
        assert not unexpected, f"Unexpected files in {ICONS_DIR}: {sorted(unexpected)}"


# ---------------------------------------------------------------------------
# 5-7. Structural XML well-formedness
# ---------------------------------------------------------------------------


class TestSvgWellFormedness:
    """Every SVG must parse as XML, have an ``<svg>`` root and a viewBox."""

    @pytest.fixture
    def all_svgs(self) -> list[Path]:
        svgs = _all_svgs()
        assert svgs, "No SVG files found -- existence tests should fail first"
        return svgs

    def test_all_svgs_valid_xml(self, all_svgs: list[Path]) -> None:
        """Every file must parse without an XML error."""
        errors: list[str] = []
        for path in all_svgs:
            try:
                _parse(path)
            except ET.ParseError as exc:
                errors.append(f"{path.name}: {exc}")
        assert not errors, f"Invalid XML files: {errors}"

    def test_all_svgs_have_svg_root(self, all_svgs: list[Path]) -> None:
        """The root element of every file must be ``<svg>``."""
        bad: list[str] = []
        for path in all_svgs:
            root = _parse(path)
            if _local_name(root.tag) != "svg":
                bad.append(f"{path.name}: root is <{_local_name(root.tag)}>")
        assert not bad, f"Files without <svg> root: {bad}"

    def test_all_svgs_have_viewbox(self, all_svgs: list[Path]) -> None:
        """Every ``<svg>`` root must carry a ``viewBox`` attribute."""
        missing: list[str] = []
        for path in all_svgs:
            root = _parse(path)
            if root.get("viewBox") is None:
                missing.append(path.name)
        assert not missing, f"SVGs missing viewBox: {missing}"


# ---------------------------------------------------------------------------
# 8-9. Dimensional correctness
# ---------------------------------------------------------------------------


class TestViewBoxDimensions:
    """viewBox must match the declared pixel size of each variant."""

    def test_24px_svgs_have_correct_dimensions(self) -> None:
        """Every ``_24.svg`` must declare ``viewBox="0 0 24 24"``."""
        svgs = [p for p in _all_svgs() if p.name.endswith("_24.svg")]
        assert svgs, "No 24 px SVGs found"
        bad: list[str] = []
        for path in svgs:
            viewbox = _parse(path).get("viewBox", "")
            if "0 0 24 24" not in viewbox:
                bad.append(f"{path.name}: viewBox={viewbox!r}")
        assert not bad, f"24 px SVGs with wrong viewBox: {bad}"

    def test_16px_svgs_have_correct_dimensions(self) -> None:
        """Every ``_16.svg`` must declare ``viewBox="0 0 16 16"``."""
        svgs = [p for p in _all_svgs() if p.name.endswith("_16.svg")]
        assert svgs, "No 16 px SVGs found"
        bad: list[str] = []
        for path in svgs:
            viewbox = _parse(path).get("viewBox", "")
            if "0 0 16 16" not in viewbox:
                bad.append(f"{path.name}: viewBox={viewbox!r}")
        assert not bad, f"16 px SVGs with wrong viewBox: {bad}"


# ---------------------------------------------------------------------------
# 10. Accent colour + 11. non-empty
# ---------------------------------------------------------------------------


class TestIconContent:
    """Front-of-house icons use cyan; all icons carry drawing primitives."""

    def test_svgs_use_cyan_color(self) -> None:
        """Every front-of-house SVG must reference the cyan accent #3CE0FF.

        Back-of-house icons intentionally use the muted colour and are
        excluded from this assertion.
        """
        front_names: list[str] = []
        for agent in FRONT_OF_HOUSE_AGENTS:
            front_names.extend([f"{agent}_24.svg", f"{agent}_16.svg"])
        missing_cyan: list[str] = []
        for name in front_names:
            path = ICONS_DIR / name
            if not path.is_file():
                # Existence tests cover this; skip here.
                continue
            if CYAN_ACCENT.lower() not in _read(path).lower():
                missing_cyan.append(name)
        assert not missing_cyan, f"Front-of-house SVGs missing cyan {CYAN_ACCENT}: {missing_cyan}"

    def test_svgs_not_empty(self) -> None:
        """Every ``<svg>`` must contain at least one child drawing element."""
        empty: list[str] = []
        for path in _all_svgs():
            root = _parse(path)
            if len(root) == 0:
                empty.append(path.name)
        assert not empty, f"Empty SVGs (no child elements): {empty}"
