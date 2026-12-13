"""Draw nag's shell-prompt logo as pixel SVGs (no fonts needed).

Run: python3 docs/assets/make_logo.py docs/assets
The PNG social preview is a render of social-preview.svg at 1280 x 640.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from nag.brand import AMBER, COLOURS, COLUMNS, GREEN, ROWS, SCREEN, TEXT, pixels


def wordmark(ox, oy, s):
    """The logo's pixels from nag.brand, as SVG squares of size s."""
    groups = {}
    for (column, row), style in sorted(pixels().items(), key=lambda p: (p[0][1], p[0][0])):
        groups.setdefault(COLOURS[style], []).append(
            f'<rect x="{ox + column * s}" y="{oy + row * s}" width="{s}" height="{s}"/>')
    return "".join(f'<g fill="{colour}">{"".join(squares)}</g>' for colour, squares in groups.items())


GLOW = ('<defs><filter id="glow" x="-10%" y="-30%" width="120%" height="160%">'
        '<feGaussianBlur stdDeviation="{b}" result="b"/><feMerge><feMergeNode in="b"/>'
        '<feMergeNode in="SourceGraphic"/></feMerge></filter>'
        '<pattern id="scan" width="4" height="{p}" patternUnits="userSpaceOnUse">'
        '<rect width="4" height="{h}" fill="#000" opacity="0.35"/></pattern></defs>')


def logo():
    s, pad = 10, 40
    w, h = COLUMNS * s + 2 * pad, ROWS * s + 2 * pad
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'role="img" aria-label="nag">{GLOW.format(b=4, p=4, h=1)}'
            f'<rect width="{w}" height="{h}" rx="18" fill="{SCREEN}"/>'
            f'<g filter="url(#glow)" shape-rendering="crispEdges">{wordmark(pad, pad, s)}</g>'
            f'<rect width="{w}" height="{h}" rx="18" fill="url(#scan)"/></svg>\n')


def icon():
    # 16-grid: a green > prompt and an amber block cursor, as in the wordmark on a dark rounded square
    prompt = f'<path d="M2 3h2v2H2zM4 5h2v2H4zM6 7h2v2H6zM4 9h2v2H4zM2 11h2v2H2z" fill="{GREEN}"/>'
    cursor = f'<path d="M10 3h4v10h-4z" fill="{AMBER}"/>'
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="256" height="256" '
            'shape-rendering="crispEdges" role="img" aria-label="nag">'
            f'<rect width="16" height="16" rx="3" fill="{SCREEN}"/>{prompt}{cursor}</svg>\n')


def social():
    # GitHub social preview, 1280 x 640
    s = 18
    ww = COLUMNS * s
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
