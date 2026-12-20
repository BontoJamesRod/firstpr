"""Guard the web page's text colors against WCAG AA (4.5:1 for normal text), in both themes.

An axe-core audit found the faint "text-3" gray failing (3.4:1); this keeps a future redesign
from quietly bringing it back. Offline: it only parses the CSS custom properties.
"""

import re
from pathlib import Path

import pytest

PAGE = (Path(__file__).resolve().parents[1] / "firstpr" / "static" / "index.html").read_text(
    encoding="utf-8"
)


def _tokens(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", block))


def _themes() -> dict[str, dict[str, str]]:
    root = PAGE[PAGE.index(":root") :]
    light_block = root[: root.index("}")]
    dark_start = PAGE.index("@media (prefers-color-scheme: dark)")  # not the <meta> tag
    dark_block = PAGE[dark_start : PAGE.index("}", dark_start)]
    return {"light": _tokens(light_block), "dark": _tokens(dark_block)}


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("text", ["text", "text-2", "text-3", "accent", "amber", "err"])
@pytest.mark.parametrize("background", ["bg", "surface", "sunken"])
def test_text_colors_meet_wcag_aa(theme, text, background):
    t = _themes()[theme]
    ratio = contrast(t[text], t[background])
    assert ratio >= 4.5, f"{theme}: --{text} on --{background} is {ratio:.2f}:1 (needs 4.5)"


def test_button_text_on_ink_meets_wcag_aa():
    for theme, t in _themes().items():
        assert contrast(t["on-ink"], t["ink"]) >= 4.5, theme
