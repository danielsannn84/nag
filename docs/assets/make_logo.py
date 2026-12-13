"""Draw nag's shell-prompt logo as pixel SVGs (no fonts needed).

Run: python3 docs/assets/make_logo.py docs/assets
The PNG social preview is a render of social-preview.svg at 1280 x 640.
"""
import sys
from pathlib import Path

GLYPHS = {  # 5 wide, rows 0-7 (baseline row 6, row 7 descender)
    "~": {3: ".XX.X", 4: "X.XX."},
    "$": {0: "..X..", 1: ".XXXX", 2: "X.X..", 3: ".XXX.", 4: "..X.X", 5: "XXXX.", 6: "..X.."},
    "n": {2: "XXXX.", 3: "X...X", 4: "X...X", 5: "X...X", 6: "X...X"},
    "a": {2: ".XXX.", 3: "....X", 4: ".XXXX", 5: "X...X", 6: ".XXXX"},
    "g": {2: ".XXXX", 3: "X...X", 4: "X...X", 5: ".XXXX", 6: "....X", 7: ".XXX."},
}
GREEN, AMBER, TEXT, SCREEN = "#33FF66", "#FFB000", "#EDE4CF", "#0B0A08"


def rects(glyph, ox, oy, s):
    out = []
    for row, line in GLYPHS[glyph].items():
        for col, ch in enumerate(line):
            if ch == "X":
                out.append(f'<rect x="{ox + col * s}" y="{oy + row * s}" width="{s}" height="{s}"/>')
    return "".join(out)


def wordmark(ox, oy, s):
    """'~ $ nag' plus a block cursor. 42 x 8 cells."""
    parts = [
        (GREEN, rects("~", ox, oy, s)),
        (AMBER, rects("$", ox + 9 * s, oy, s)),
        (TEXT, rects("n", ox + 18 * s, oy, s) + rects("a", ox + 24 * s, oy, s) + rects("g", ox + 30 * s, oy, s)),
        (AMBER, f'<rect x="{ox + 37 * s}" y="{oy}" width="{5 * s}" height="{7 * s}"/>'),
    ]
    return "".join(f'<g fill="{c}">{r}</g>' for c, r in parts)


GLOW = ('<defs><filter id="glow" x="-10%" y="-30%" width="120%" height="160%">'
        '<feGaussianBlur stdDeviation="{b}" result="b"/><feMerge><feMergeNode in="b"/>'
        '<feMergeNode in="SourceGraphic"/></feMerge></filter>'
        '<pattern id="scan" width="4" height="{p}" patternUnits="userSpaceOnUse">'
        '<rect width="4" height="{h}" fill="#000" opacity="0.35"/></pattern></defs>')


def logo():
    s, pad = 10, 40
    w, h = 42 * s + 2 * pad, 8 * s + 2 * pad
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'role="img" aria-label="nag">{GLOW.format(b=4, p=4, h=1)}'
            f'<rect width="{w}" height="{h}" rx="18" fill="{SCREEN}"/>'
            f'<g filter="url(#glow)" shape-rendering="crispEdges">{wordmark(pad, pad, s)}</g>'
            f'<rect width="{w}" height="{h}" rx="18" fill="url(#scan)"/></svg>\n')


def icon():
    # 16-grid: a green > prompt and an amber block cursor, as in the wordmark on a dark rounded square
    prompt = '<path d="M2 3h2v2H2zM4 5h2v2H4zM6 7h2v2H6zM4 9h2v2H4zM2 11h2v2H2z" fill="#33FF66"/>'
    cursor = '<path d="M10 3h4v10h-4z" fill="#FFB000"/>'
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="256" height="256" '
            'shape-rendering="crispEdges" role="img" aria-label="nag">'
            f'<rect width="16" height="16" rx="3" fill="{SCREEN}"/>{prompt}{cursor}</svg>\n')


def social():
    # GitHub social preview, 1280 x 640
    s = 18
    ww = 42 * s
    ox, oy = (1280 - ww) // 2, 200
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 640" width="1280" height="640" '
            f'role="img" aria-label="nag">{GLOW.format(b=7, p=6, h=2)}'
            f'<rect width="1280" height="640" fill="{SCREEN}"/>'
            f'<g filter="url(#glow)" shape-rendering="crispEdges">{wordmark(ox, oy, s)}</g>'
            f'<text x="640" y="470" text-anchor="middle" fill="{TEXT}" opacity="0.75" '
            'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="34">'
            'things your coding agents are waiting on you for</text>'
            '<rect width="1280" height="640" fill="url(#scan)"/></svg>\n')


out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
(out / "logo.svg").write_text(logo())
(out / "icon.svg").write_text(icon())
(out / "social-preview.svg").write_text(social())
print("written", sorted(p.name for p in out.iterdir()))
