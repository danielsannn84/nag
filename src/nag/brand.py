"""nag's look in one place: the shell-prompt logo `~ $ nag█` and its colours.

The terminal banner, the board's theme and the files in docs/assets (drawn by
docs/assets/make_logo.py) all come from here, so they always match.
"""

AMBER = "#FFB000"  # waiting on you: the $ and the cursor
GREEN = "#33FF66"  # the prompt, and done
RED = "#FF5F56"  # declined
TEXT = "#EDE4CF"  # the word nag, and body text
SCREEN = "#0B0A08"  # the terminal screen behind it all
SURFACE = "#14120F"
PANEL = "#1C1915"

# The logo is drawn on a grid of square pixels, 42 wide and 8 high. Each letter is
# 5 wide; rows 0-6 sit on the baseline and row 7 is the tail of the g.
GLYPHS = {
    "~": {3: ".XX.X", 4: "X.XX."},
    "$": {0: "..X..", 1: ".XXXX", 2: "X.X..", 3: ".XXX.", 4: "..X.X", 5: "XXXX.", 6: "..X.."},
    "n": {2: "XXXX.", 3: "X...X", 4: "X...X", 5: "X...X", 6: "X...X"},
    "a": {2: ".XXX.", 3: "....X", 4: ".XXXX", 5: "X...X", 6: ".XXXX"},
    "g": {2: ".XXXX", 3: "X...X", 4: "X...X", 5: ".XXXX", 6: "....X", 7: ".XXX."},
}
WORDMARK = (("~", 0, "prompt"), ("$", 9, "amber"), ("n", 18, "text"), ("a", 24, "text"), ("g", 30, "text"))
CURSOR = (37, 5, 7)  # column, width, height
COLUMNS, ROWS = 42, 8
COLOURS = {"prompt": GREEN, "amber": AMBER, "text": TEXT}


def pixels():
    """Every lit pixel of the logo as {(column, row): style}."""
    lit = {}
    for glyph, left, style in WORDMARK:
        for row, line in GLYPHS[glyph].items():
            for column, mark in enumerate(line):
                if mark == "X":
                    lit[left + column, row] = style
    column, width, height = CURSOR
    for x in range(column, column + width):
        for y in range(height):
            lit[x, y] = "amber"
    return lit


def banner(speech=""):
    """The logo in half-block characters, four lines of [(text, style)], style "" for gaps.

    `speech` is written beside the second line, dimmed: nag's "psst..." to the person.
    """
    lit = pixels()
    lines = []
    for line in range(ROWS // 2):
        cells = []
        for column in range(COLUMNS):
            top, bottom = lit.get((column, 2 * line)), lit.get((column, 2 * line + 1))
            char = "█" if top and bottom else "▀" if top else "▄" if bottom else " "
            cells.append((char, top or bottom or ""))
        segments = []
        for char, style in cells:
            if segments and segments[-1][1] == style:
                segments[-1] = (segments[-1][0] + char, style)
            else:
                segments.append((char, style))
        if line == 1 and speech:
            segments.append(("   " + speech, "muted"))
        lines.append([(text, style) for text, style in segments if text.strip() or style == ""])
    return lines


def banner_text(speech=""):
    """The banner as plain text, for places without colour."""
    return "\n".join("".join(text for text, _ in line).rstrip() for line in banner(speech))
