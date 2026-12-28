"""Decorative artwork for the page header: a glowing orb with ribbon waves and an LED equalizer.

Everything here is decoration (aria-hidden) built from inline SVG and CSS, so it needs no image files and
nothing is fetched. Shapes are generated from fixed seeds, so the page looks the same on every load.
"""

from __future__ import annotations

import math
import random


def _ribbon(width: int = 560, height: int = 300, lines: int = 22) -> str:
    """Thin sine lines with drifting phase: a twisted ribbon like a sound wave seen in 3D."""
    paths = []
    for i in range(lines):
        t = i / (lines - 1)
        pts = []
        for x in range(0, width + 1, 8):
            u = x / width
            env = math.sin(math.pi * u) ** 1.4                     # taper to points at both ends
            y = height / 2 + env * (70 * math.sin(2 * math.pi * (1.3 * u + .45 * t))
                                    + 26 * math.sin(2 * math.pi * (3.1 * u - .3 * t)))
            pts.append(f"{x},{y:.1f}")
        paths.append(f'<polyline points="{" ".join(pts)}" style="opacity:{.25 + .75 * math.sin(math.pi * t):.2f}"/>')
    return (f'<svg class="ribbon" viewBox="0 0 {width} {height}" preserveAspectRatio="none" focusable="false">'
            '<defs><linearGradient id="rib" x1="0" x2="1"><stop offset="0" stop-color="#2ee6ff"/>'
            '<stop offset=".5" stop-color="#a98bff"/><stop offset="1" stop-color="#ff4fd8"/></linearGradient></defs>'
            f'<g fill="none" stroke="url(#rib)" stroke-width="1.2">{"".join(paths)}</g></svg>')


def _equalizer(columns: int = 40, seed: int = 4) -> str:
    """LED columns. Each column's lit height bounces between two levels; colour runs cyan to pink by level."""
    rng = random.Random(seed)
    cols = []
    for i in range(columns):
        base = .25 + .55 * math.sin(math.pi * (i + .5) / columns) ** .8
        a, b = (min(1, max(.12, base + rng.uniform(-.25, .2))) for _ in range(2))
        cols.append(f'<span style="--a:{a:.2f};--b:{b:.2f};--d:{rng.uniform(.7, 1.6):.2f}s;'
                    f'--o:-{rng.uniform(0, 1.5):.2f}s"></span>')
    return f'<div class="eq">{"".join(cols)}</div>'


def hero(kicker: str, title_html: str, intro: str) -> str:
    return (
        '<header class="hero">'
        '<div class="hero-copy">'
        f'<div class="kicker">{kicker}</div><h1>{title_html}</h1><p>{intro}</p>'
        '</div>'
        '<div class="hero-art" aria-hidden="true"><div class="orb"><i></i><i></i><i></i></div>'
        f'{_ribbon()}</div>'
        f'<div class="hero-eq" aria-hidden="true">{_equalizer()}</div>'
        '</header>')
