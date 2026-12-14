"""Notifications for the person: a new nag, or an agent's reply on one.

Two optional routes, each used only when it is there: Moshi (`moshi-hook`, phone notifications
for terminal sessions) and Herdr (a pop-up inside the Herdr terminal workspace, when nag runs in
one). Without either, the person sees nags with `nag` or `nag board`.
"""

import os

from .config import BOARD_HINT, HERDR, MOSHI, NOTIFY_TIMEOUT
from .util import available, one_line, run


def _tell(title, body):
    if available(MOSHI):
        run([MOSHI, "notify", "--source", "nag", "--title", title, body], NOTIFY_TIMEOUT)
    if available(HERDR) and (os.environ.get("HERDR_ENV") == "1" or os.environ.get("HERDR_SOCKET_PATH")):
        # Herdr pop-ups cannot be clicked, so the text says how to open the board.
        run([HERDR, "notification", "show", title, "--body", f"{body}  ({BOARD_HINT})", "--sound", "request"],
            NOTIFY_TIMEOUT)


def _heading(item):
    tab = (item.get("source") or {}).get("tab")
    return f"Nag #{item['id']} · {item['project']}" + (f" · tab {tab}" if tab else "")


def notify_new(item):
    _tell(_heading(item), one_line(item["title"], 170))


def notify_reply(item):
    """Fixed text only: the reply itself is read on the board."""
    _tell(_heading(item), f"nag #{item['id']}: the agent replied")
