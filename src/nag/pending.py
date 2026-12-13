"""News told inside the chat's own turn (`nag pending` and the hook).

Nothing is typed into a busy chat, so their hook asks here after each tool call, before the
turn ends (Stop) and at each prompt. Read-only apart from one mark per item, so each is told
once; the mark is never read by the board, `nag list` or `nag inbox`, and an answer stays
unread for `nag inbox`."""

import contextlib
import fcntl
import json
import time

from .answers import unreplied
from .config import HOME, NAGS
from .store import load, save
from .util import now_iso
from .wake import question_text, wake_text

PENDING_MAX = 9000  # Claude Code caps hook context at 10,000 characters
PENDING_LOCK_WAIT = 0.5


def is_chat(source, session):
    """Is this nag from the chat with this session ID? Claude: its session ID; Codex: its thread ID."""
    return bool(session) and isinstance(source, dict) and source.get("session_key") in (
        f"claude:{session}", f"codex:{session}")


def pending_news(item, session):
    """[(text, message or None)] this chat has not been told yet. Raises on a malformed nag."""
    if not is_chat(item.get("source"), session):
        return []
    if item.get("status") == "answered" and not item.get("pending_shown_at"):
        return [(wake_text(item), None)]
    if item.get("status") == "open":
        return [(question_text(item, message), message) for message in unreplied(item)
                if not message.get("pending_shown_at")]
    return []


def pending(session, emit, lock_wait=PENDING_LOCK_WAIT):
    """Tell this chat, through emit(text), each answer or reply of the person's it has not been told.
    Marks them told only after emit returns, so a hook killed mid-way tells it again next time.
    Never raises; no network, herdr or opencode."""
    with contextlib.suppress(Exception):
        if not session or not NAGS.is_dir():
            return
        candidates = []
        for path in NAGS.glob("*.json"):
            with contextlib.suppress(Exception):
                item = json.loads(path.read_text())
                if pending_news(item, session):
                    candidates.append(int(item["id"]))
        if not candidates:
            return
        with contextlib.ExitStack() as stack:
            handle = stack.enter_context(open(HOME / ".lock", "a+"))
            deadline = time.monotonic() + lock_wait
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        return  # someone is writing; the next tool call tries again
                    time.sleep(0.02)
            stack.callback(fcntl.flock, handle, fcntl.LOCK_UN)
            told, texts = [], []
            for nag_id in sorted(candidates):
                with contextlib.suppress(Exception):
                    item = load(nag_id)
                    news = pending_news(item, session)
                    if news:
                        texts += [text for text, _ in news]
                        told.append((item, [message for _, message in news]))
            if not texts:
                return
            text = "\n".join(texts)
            if len(text) > PENDING_MAX:
                ids = ", ".join(str(item["id"]) for item, _ in told)
                text = (text[: PENDING_MAX - 200].rsplit("\n", 1)[0]
                        + f"\n[nag: more news was cut short. Read it all with nag inbox --id N for nag {ids}]")
            emit(text)
            for item, messages in told:
                with contextlib.suppress(Exception):
                    stamp = now_iso()
                    if messages == [None]:
                        item["pending_shown_at"] = stamp
                    for message in messages:
                        if message is not None:
                            message["pending_shown_at"] = stamp
                    save(item)
