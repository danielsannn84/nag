"""Text: one markup for every view.

"# Heading" lines, "%colour line" for a coloured line, and `command` spans."""

import os
import re
import sys

from .answers import (
    REPLY_MEANING,
    answer_word,
    conversation,
    meaning,
    sender,
    speaker,
    status_colour,
    turn_words,
    unreplied,
)
from .config import OWNER
from .guide import ART
from .util import age

NOT_READY = ("Not ready to answer, or something to fix or ask? Reply to the agent (the nag stays waiting).\n"
             "Or in a terminal: `nag ask {id} your reply`")
HOW_TO_ANSWER = {
    "do": "Do it, then mark it done (a note is optional).\nOr in a terminal: `nag done {id}`",
    "check": 'Look, then answer "Looks right", or Reply to tell the agent what is wrong.\n'
             "Or in a terminal: `nag done {id} ok` or `nag done {id} wrong: what you saw`",
    "approve": "To approve, type exactly: `{phrase}`   (or decline it)\nOr in a terminal: `nag done {id} {phrase}`",
}
EMPTY_HINT = "New nags appear here. Press A to see answered ones."
LONG_STEP = 80  # characters: a longer step wraps on a small screen, so the steps need space between them
NAME_HINT = "Tip: set your name and connect your agents with: nag setup"


def plain(text):
    """Agent text must not open a `command` span."""
    return str(text or "").replace("`", "'")


def split_numbered(text):
    """Put each inline "1. … 2. …" item on its own line."""
    return re.sub(r"\s+(?=(?:[1-9]\d?[.)]|•|- )\s)", "\n", text)


def section(lines, heading, body, colour=None):
    """A headed block. A blank line between paragraphs is kept, as one blank line."""
    lines += ["", f"# {heading}"]
    for line in body.strip().splitlines():
        if line.strip():
            line = re.sub(r"^(\d+[.)])(?=\s)", r"`\1`", line.strip())
            lines.append((f"%{colour} " if colour else "") + "  " + line)
        elif lines[-1]:
            lines.append("")


def steps_section(lines, steps):
    """Numbered steps. In a step of several lines the first is its heading and the rest sit under it.

    Steps get a blank line between them when any of them is long or has lines under it."""
    lines += ["", "# Steps"]
    spaced = any("\n" in step or len(step) > LONG_STEP for step in steps)
    for number, step in enumerate(steps, 1):
        if spaced and number > 1:
            lines.append("")
        first, *rest = [line.strip() for line in plain(step).splitlines() if line.strip()]
        lines.append(f"%text   {number}. {first}" if rest else f"  `{number}.` {first}")
        lines += ["     " + re.sub(r"^[-*•]\s+", "• ", line) for line in rest]


def describe(item, for_agent=False):
    """Full details of a nag as markup. The agent's view says what the answer means."""
    kind = item.get("kind", "do")
    waiting = turn_words(item, for_agent) or (f"waiting on {OWNER}" if for_agent else "waiting on you")
    status = waiting if item["status"] == "open" else (
        "withdrawn" if item["status"] == "cancelled" else answer_word(item))
    lines = [f"%{status_colour(item)} Nag #{item['id']} · {kind} · {item['project']} · {status}"]
    section(lines, "What you need to do", plain(item["title"]))
    if item.get("why"):
        section(lines, "Why", plain(item["why"]))
    if item.get("steps"):
        steps_section(lines, item["steps"])
    if item.get("detail"):
        section(lines, "More detail", split_numbered(plain(item["detail"])))
    if conversation(item):
        lines += ["", "# Conversation"]
        for message in conversation(item):
            colour = "%command " if message.get("by") == "agent" else ""
            lines.append(f"{colour}  {speaker(message, for_agent)} ({age(message.get('at'))} ago): "
                         f"{plain(message.get('text'))}")
    if item["status"] == "open" and for_agent:
        section(lines, "What this means", REPLY_MEANING.format(id=item["id"]) if unreplied(item)
                else f"Still waiting on {OWNER}.", "amber")
    elif item["status"] == "open":
        section(lines, "How to answer",
                HOW_TO_ANSWER[kind].format(phrase=plain(item.get("approve_phrase")), id=item["id"]) + "\n"
                + NOT_READY.format(id=item["id"]), "amber")
    elif item["status"] != "cancelled":
        text = meaning(item) if for_agent else item.get("reply") or answer_word(item)
        section(lines, "Answer" if for_agent else "Your answer", plain(text), status_colour(item))
    who = sender(item)
    who = f" from {who}" if who else ""
    lines += ["", f"Asked {age(item['created_at'])} ago{who}" + (f" in {item['cwd']}" if for_agent else "")]
    return "\n".join(lines)


# 256-colour codes closest to brand.py: amber 214 (#FFAF00), green 83 (#5FFF5F), cream 230.
ANSI = {"amber": "38;5;214", "green": "38;5;83", "red": "31", "command": "38;5;83", "heading": "1;38;5;214",
        "prompt": "1;38;5;83", "text": "1;38;5;230", "muted": "2"}


def paint(text, colour):
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{ANSI[colour]}m{text}\033[0m"


def parse_line(line):
    """One markup line as [(text, style)], style being "" or a key of ANSI."""
    coloured = re.match(r"%(\w+) ", line)
    if line.startswith("# "):
        return [(line[2:], "heading")]
    if coloured:
        return [(line[coloured.end():].replace("`", ""), coloured.group(1))]
    return [(part, "command" if index % 2 else "") for index, part in enumerate(line.split("`")) if part]


def render(markup, logo=False):
    """Markup to terminal text, with colour only when printing to a terminal."""
    lines = []
    if logo and sys.stdout.isatty():
        lines += ["".join(paint(text, style) if style else text for text, style in line) for line in ART] + [""]
    for line in markup.splitlines():
        lines.append("".join(paint(text, style) if style else text for text, style in parse_line(line)))
    return "\n".join(lines) + "\n"
