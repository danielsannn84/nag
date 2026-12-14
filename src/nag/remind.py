"""The hook's safety net: an agent whose last message asks the person for something, with no nag
added for it in this turn, is reminded once to add one.

Agents often finish with "Shall I go ahead?" or "Say if you want anything different" and stop,
without thinking of that as waiting on the person, so no nag is added and the ask is missed among
other chats. An ask is a question in the last paragraph, or request wording (REQUESTS) anywhere
in the message; code, links and text in double quotation marks do not count.

The reminder stays quiet when this chat added a nag during this turn, or when the message names
one of this chat's open nags by number (it is restating something already on the board). It comes
at most once per turn: not again until the person's next prompt, and never when the turn already
carries on because of a Stop hook.
"""

import contextlib
import json
import re

from .config import HOME, NAGS, OWNER, STOP_REMINDER
from .pending import is_chat
from .util import now_iso

REMINDED = HOME / "reminded"
CODE_BLOCK = re.compile(r"```.*?(```|$)", re.S)
NOT_PROSE = re.compile(r"`[^`\n]*`|https?://\S+")
QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')

# Wording that asks the person to do, look at, decide or approve something. Kept short: a needless
# reminder is cheap ("If not, just end your turn"), a missed nag is not. Left out on purpose: a bare
# "needs you" and "your yes", which reports use all the time ("Nothing here needs you", "the release
# still needs your yes on the day") without asking for anything now.
REQUESTS = [
    r"say (if|whether|which|what)",
    r"let me know",
    r"tell me (if|when|whether|what|which)",
    r"please (look|check|confirm|review|run|download|open|approve|decide|choose)",
    r"(can|could) you",
    r"I need your",
    r"waiting (for|on) your?",
    r"needs? you to",
    r"(once|when) you('ve| have) (looked|checked)",
]
REQUEST = re.compile(r"\b(" + "|".join(REQUESTS) + r")\b", re.I)
# Reports say the opposite all the time ("nothing is waiting on you", "no longer waiting on you",
# "nobody needs you to ..."): that wording, with its "not" close before it in the sentence, asks nothing.
NOT_ASKING = re.compile(r"(\b(nothing|none|nobody|no one|no longer|not|never)\b|n't\b)[^.!?:;,]{0,20}?"
                        r"\b(waiting (for|on) your?|needs? you to)\b", re.I)
NAG_NUMBER = re.compile(r"\bnag\s+#?(\d+)\b|#(\d+)\b", re.I)


def prose(text):
    """The message without code blocks, inline code and links."""
    return NOT_PROSE.sub("", CODE_BLOCK.sub("", str(text or "")))


def ends_with_question(text):
    """Does the message's last paragraph ask something? Code and links do not count."""
    words = prose(text).strip()
    return bool(words) and "?" in re.split(r"\n\s*\n", words)[-1]


def makes_request(text):
    """Does the message ask the person for something in words, anywhere? Quoted text does not count."""
    words = " ".join(QUOTED.sub("", prose(text)).replace("\u2019", "'").split())
    return bool(REQUEST.search(NOT_ASKING.sub("", words)))


def chat_nags(session):
    found = []
    for path in NAGS.glob("*.json") if NAGS.is_dir() else []:
        with contextlib.suppress(Exception):
            item = json.loads(path.read_text())
            if is_chat(item.get("source"), session):
                found.append(item)
    return found


def _marker(session):
    return REMINDED / re.sub(r"[^A-Za-z0-9_.-]", "_", session)


def _turn_start(session):
    """Holds when this chat's current turn started (the time of the person's last prompt)."""
    return REMINDED / (_marker(session).name + ".turn")


def on_the_board(text, session):
    """Is the ask already on the board? Yes when this chat added a nag in this turn, or the message
    names one of this chat's open nags by number. With no turn start noted (no prompt seen yet), no
    nag counts as this turn's: a needless reminder is better than a missed nag."""
    nags = chat_nags(session)
    with contextlib.suppress(OSError):
        started = _turn_start(session).read_text().strip()
        if started and any(str(item.get("created_at") or "") >= started for item in nags):
            return True
    named = {int(a or b) for a, b in NAG_NUMBER.findall(prose(text))}
    return any(item.get("status") == "open" and item.get("id") in named for item in nags)


def last_message(data):
    """The agent's last message: given to Stop hooks by Claude Code and Codex, or else read from
    the end of a Claude Code transcript."""
    text = data.get("last_assistant_message")
    if isinstance(text, str):
        return text
    path = data.get("transcript_path")
    if not isinstance(path, str) or not path:
        return ""
    with contextlib.suppress(Exception), open(path, "rb") as handle:
        handle.seek(0, 2)
        handle.seek(max(0, handle.tell() - 200_000))
        for line in reversed(handle.read().decode(errors="replace").splitlines()):
            with contextlib.suppress(ValueError):
                entry = json.loads(line)
                if entry.get("type") == "assistant":
                    parts = entry.get("message", {}).get("content", [])
                    texts = [part.get("text", "") for part in parts if isinstance(part, dict)
                             and part.get("type") == "text"]
                    if texts:
                        return "\n".join(texts)
                elif entry.get("type") == "user" and not entry.get("toolUseResult"):
                    return ""
    return ""


REMINDER = (f"[nag] Your last message seems to ask {OWNER} for something (an answer, or something to do, "
            f"look at, decide or approve), and this chat has added no nag in this turn. If you need "
            f"{OWNER}'s answer or action, add a nag now (`nag guide` says how) and say so in the chat. "
            f"If not, just end your turn. This reminder comes once.")


def remind(event, data, session):
    """The reminder text for this Stop, or None. At each prompt, clears the once-per-turn mark and
    notes when the turn started."""
    with contextlib.suppress(Exception):
        if event == "UserPromptSubmit":
            _marker(session).unlink(missing_ok=True)
            REMINDED.mkdir(parents=True, exist_ok=True)
            _turn_start(session).write_text(now_iso() + "\n")
            return None
        if event != "Stop" or not STOP_REMINDER or data.get("stop_hook_active") or _marker(session).exists():
            return None
        text = last_message(data)
        if not (ends_with_question(text) or makes_request(text)) or on_the_board(text, session):
            return None
        REMINDED.mkdir(parents=True, exist_ok=True)
        _marker(session).touch()
        return REMINDER
    return None
