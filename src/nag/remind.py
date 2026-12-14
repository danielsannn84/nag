"""The hook's safety net: an agent that ends its turn with a question for the person, while its
chat has no open nag, is reminded once to add one.

Agents often finish with "Shall I go ahead?" and stop, without thinking of that as waiting on
the person, so no nag is added and the question is missed among other chats. The reminder comes
at most once per turn: it is not repeated until the person's next prompt, never when the turn
already carries on because of a Stop hook, and never when the chat has an open nag already.
"""

import contextlib
import json
import re

from .config import HOME, NAGS, OWNER, STOP_REMINDER
from .pending import is_chat

REMINDED = HOME / "reminded"
CODE_BLOCK = re.compile(r"```.*?(```|$)", re.S)
NOT_PROSE = re.compile(r"`[^`\n]*`|https?://\S+")


def ends_with_question(text):
    """Does the message's last paragraph ask something? Code and links do not count."""
    prose = NOT_PROSE.sub("", CODE_BLOCK.sub("", str(text or ""))).strip()
    if not prose:
        return False
    last = re.split(r"\n\s*\n", prose)[-1]
    return "?" in last


def has_open_nag(session):
    for path in NAGS.glob("*.json") if NAGS.is_dir() else []:
        with contextlib.suppress(Exception):
            item = json.loads(path.read_text())
            if item.get("status") == "open" and is_chat(item.get("source"), session):
                return True
    return False


def _marker(session):
    return REMINDED / re.sub(r"[^A-Za-z0-9_.-]", "_", session)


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


REMINDER = (f"[nag] You ended your turn with a question for {OWNER}. If you need {OWNER}'s "
            f"answer before you can go on, add a nag for it now (`nag guide` says how) and say "
            f"so in the chat. If not, just end your turn. This reminder comes once.")


def remind(event, data, session):
    """The reminder text for this Stop, or None. Also clears the once-per-turn mark at each prompt."""
    with contextlib.suppress(Exception):
        if event == "UserPromptSubmit":
            _marker(session).unlink(missing_ok=True)
            return None
        if event != "Stop" or not STOP_REMINDER or data.get("stop_hook_active"):
            return None
        if _marker(session).exists() or not ends_with_question(last_message(data)) or has_open_nag(session):
            return None
        REMINDED.mkdir(parents=True, exist_ok=True)
        _marker(session).touch()
        return REMINDER
    return None
