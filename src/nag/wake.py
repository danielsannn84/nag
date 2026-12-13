"""Waking the asking chat when the person answers or replies."""

import json
import socket

from .answers import REPLY_MEANING, meaning
from .config import CODEX, OPENCODE, OWNER, OWNER_START, REPLY_MAX
from .source import in_turn, own_socket
from .store import update
from .util import now_iso, one_line, run

WAKE_WORDS = {
    "woken": "the agent has been told",
    "no_route": "the agent will see it next time it checks",
    "chat_closed": "that chat is not running; it will see this next time it checks",
    "queued": "queued in its chat; it is told when that chat next runs",
    "session_gone": "that chat no longer exists",
    "error": "could not reach the agent; it will see this next time it checks",
}
# A Claude or Codex chat with no wake-up route is still told by its nag hook.
IN_TURN_WORDS = "the agent is told inside its turn, or with its next message if it is idle"


def wake_words(result, item=None):
    if result == "no_route" and in_turn((item or {}).get("source")):
        return IN_TURN_WORDS
    return WAKE_WORDS["error"] if str(result).startswith("error") else WAKE_WORDS.get(result, result)


def chat_label(item):
    """The short line the person sees in the OpenCode chat for their answer."""
    reply = one_line(item.get("reply"), REPLY_MAX)
    if item.get("outcome") == "declined":
        said = f'declined: "{reply}"' if reply else "declined"
    else:
        said = f'answered: "{reply}"' if reply else "marked it done"
    return f"Nag #{item['id']} · you {said} · {one_line(item['title'], 60)}"


def wake_text(item):
    return (f"[nag #{item['id']} answered] \"{one_line(item['title'], 120)}\". {meaning(item)} "
            "Before doing anything else, say in one line what you understood the answer to mean. "
            f"Full answer: `nag inbox --id {item['id']}`.")


def question_text(item, message):
    """What an OpenCode agent reads for the person's reply: never mistakable for an answer."""
    return (f"[nag #{item['id']}: {OWNER_START} replied, NOT an answer] \"{one_line(item['title'], 120)}\". "
            f"The reply: \"{one_line(message['text'], REPLY_MAX)}\". {REPLY_MEANING.format(id=item['id'])} "
            f"If {OWNER} is talking to you in this chat, say your reply there too. "
            f"Whole conversation: `nag inbox --id {item['id']}`.")


def question_label(item, message):
    return (f"Nag #{item['id']} · you replied (not an answer): \"{one_line(message['text'], 200)}\" · "
            f"{one_line(item['title'], 60)}")


def wake_opencode(item, session, message=None):
    if message:
        msg_id, text, label = message["msg_id"], question_text(item, message), question_label(item, message)
    else:
        msg_id, text, label = item["wake_msg_id"], wake_text(item), chat_label(item)
    body = json.dumps({"id": msg_id, "text": text, "description": label, "delivery": "queue"})
    rc, out, err = run([OPENCODE, "api", "post", f"/api/session/{session}/synthetic", "--data", body], 20)
    if rc == 0:
        return "woken"
    return "session_gone" if "NotFound" in (out + err) else f"error: {one_line(err or out, 120)}"


LOOK = "This wake-up only tells you to look; what counts is what nag inbox shows."


def pointer(item, question):
    """The fixed text of a wake-up (Claude inbox socket, Codex queue). Neither marks it as the person's
    own words, so it never carries their answer or reply, only where to read them."""
    if question:
        return (f"[nag #{item['id']}: {OWNER_START} replied, NOT an answer] Run: nag inbox --id {item['id']} "
                f"then reply with nag reply {item['id']}. {LOOK}")
    return f"[nag #{item['id']} answered] Run: nag inbox --id {item['id']}. {LOOK}"


def wake_claude(item, path, question=False):
    """Post the pointer to the chat's own inbox socket: read between tool calls when busy, a new turn
    when idle. Line format from Claude Code's built-in help (2.1.346); the socket itself is documented."""
    if not own_socket(path):
        return "chat_closed"
    line = json.dumps({"type": "user", "message": {"role": "user", "content": pointer(item, question)}}) + "\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(3)
            conn.connect(path)
            conn.sendall(line.encode())
    except (FileNotFoundError, ConnectionRefusedError):
        return "chat_closed"
    except OSError as exc:
        return f"error: {one_line(exc, 120)}"
    return "woken"


def wake_codex(item, thread, question=False):
    """Queue the pointer on the chat's own thread through the Codex app server; --resume starts a turn
    when it is idle (proved live on Codex 0.177.4). Codex shows it as a user message,
    so it carries a pointer only."""
    rc, out, err = run([CODEX, "queue", "--thread", thread, "--message", pointer(item, question), "--resume"], 20)
    if rc != 0:
        return f"error: {one_line(err or out, 120)}"
    # `codex queue --help`: "A failed resume produces a warning and the command still succeeds".
    return "queued" if "warn" in (out + err).lower() else "woken"


def wake(item, message=None):
    """Tell the asking agent of the person's answer, or of their reply on the nag when message is given.
    Returns a short result code (see WAKE_WORDS)."""
    source = item.get("source", {})
    if source.get("opencode_session"):
        return wake_opencode(item, source["opencode_session"], message)
    if source.get("claude_socket"):
        return wake_claude(item, source["claude_socket"], question=message is not None)
    if str(source.get("session_key") or "").startswith("codex:"):
        return wake_codex(item, source["session_key"].split(":", 1)[1], question=message is not None)
    return "no_route"


def record_wake(nag_id, result):
    def change(item):
        item["wake"] = {"attempted_at": now_iso(), "result": result}
        # OpenCode receives the full answer in the message, so it needs no inbox read.
        if result == "woken" and item["source"].get("opencode_session") and item["status"] == "answered":
            item.update(status="closed", closed_at=now_iso())
    update(nag_id, change)
