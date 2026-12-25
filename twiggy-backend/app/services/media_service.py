"""Deterministic SVG placeholder images for restaurants and dishes.

The dataset has no image URLs, so the backend serves generated local artwork.
The frontend renders these URLs directly with <img>, so no external image host
is needed.
"""
from __future__ import annotations

import hashlib
import html

PALETTES = [
    ("#FFF1EB", "#FF6B35", "#7C2D12"),
    ("#EEF6F1", "#16A34A", "#14532D"),
    ("#F3F0EA", "#171717", "#525252"),
    ("#FEF3C7", "#D97706", "#78350F"),
    ("#EEF2FF", "#4F46E5", "#312E81"),
    ("#FCE7F3", "#DB2777", "#831843"),
    ("#ECFEFF", "#0891B2", "#164E63"),
]


def _palette(key: str):
    idx = int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % len(PALETTES)
    return PALETTES[idx]


def _glyph_title(text: str, existing: set[str]) -> str:
    for word in text.split():
        ch = word[0].upper()
        if ch.isalnum() and ch not in existing:
            return ch
    for word in text.split():
        ch = word[0].upper()
        if ch.isalnum():
            return ch
    return "T"


def restaurant_svg(restaurant_id: str, name: str, cuisine: str) -> str:
    bg, accent, ink = _palette(restaurant_id + name)
    letter = _glyph_title(name, set())
    title = html.escape(name[:30])
    sub = html.escape(cuisine[:24])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500" viewBox="0 0 800 500">
<rect width="800" height="500" fill="{bg}"/>
<circle cx="660" cy="90" r="150" fill="{accent}" opacity="0.12"/>
<circle cx="90" cy="430" r="110" fill="{accent}" opacity="0.10"/>
<rect x="48" y="56" width="92" height="92" rx="24" fill="{accent}"/>
<text x="94" y="120" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="50" font-weight="700" fill="#fff" text-anchor="middle">{html.escape(letter)}</text>
<text x="48" y="330" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="44" font-weight="700" fill="{ink}">{title}</text>
<text x="48" y="380" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="24" font-weight="500" fill="{ink}" opacity="0.7">{sub}</text>
</svg>"""


def dish_svg(dish_id: str, name: str, veg: bool) -> str:
    bg, accent, ink = _palette(dish_id + name)
    if not veg:
        accent = "#DC2626"
    letter = _glyph_title(name, set())
    title = html.escape(name[:26])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="480" height="480" viewBox="0 0 480 480">
<rect width="480" height="480" fill="{bg}"/>
<circle cx="240" cy="200" r="150" fill="{accent}" opacity="0.14"/>
<circle cx="240" cy="200" r="104" fill="{accent}" opacity="0.22"/>
<text x="240" y="232" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="112" font-weight="700" fill="{ink}" text-anchor="middle">{html.escape(letter)}</text>
<rect x="196" y="392" width="88" height="28" rx="8" fill="#fff" stroke="{accent}" stroke-width="3"/>
<circle cx="240" cy="406" r="7" fill="{accent}"/>
<text x="240" y="452" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="20" font-weight="600" fill="{ink}" text-anchor="middle" opacity="0.75">{title}</text>
</svg>"""
