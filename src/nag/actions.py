"""What the person and the agent do to a nag: answer, reply and reply back."""

import secrets

from .answers import (
    clean_message,
    conversation,
    state_words,
    unreplied,
    validate_answer,
)
from .config import OWNER, PERSON
from .notify import notify_reply
from .store import update
from .util import now_iso
from .wake import record_wake, wake


def answer(nag_id, outcome, reply):
    """Answer a nag ("done" or "declined") and wake the agent. Returns (wake result, error)."""
    def change(item):
        if item["status"] != "open":
            return f"nag #{nag_id} is {state_words(item)}"
        stored, error = validate_answer(item, outcome, reply)
        if error:
            return error
        item.update(status="answered", outcome=outcome, reply=stored, answered_at=now_iso())
        return None
    item, error = update(nag_id, change)
    if error:
        return None, error
    result = wake(item)
    record_wake(nag_id, result)
    return result, None


def not_open_error(item, nag_id):
    return (f"nag #{nag_id} is {state_words(item)}, so there is nothing to reply to. "
            f"Replies are only for a nag still waiting on {OWNER}")


def record_message_wake(nag_id, index, result):
    def change(item):
        messages = conversation(item)
        if index < len(messages):
            messages[index]["wake"] = {"attempted_at": now_iso(), "result": result}
    update(nag_id, change)


def ask(nag_id, words):
    """The person replies on an open nag (a question or a problem). It stays open and is never an answer.
    Returns (wake result, error)."""
    text, error = clean_message(words, f'nag ask {nag_id} "which branch do you mean?"')
    if error:
        return None, error

    def change(item):
        if item["status"] != "open":
            return not_open_error(item, nag_id)
        item.setdefault("conversation", []).append(
            {"by": PERSON, "text": text, "at": now_iso(), "msg_id": f"msg_nag{secrets.token_hex(8)}",
             "wake": {"attempted_at": None, "result": None}})
        return None
    item, error = update(nag_id, change)
    if error:
        return None, error
    index = len(item["conversation"]) - 1
    result = wake(item, item["conversation"][index])
    record_message_wake(nag_id, index, result)
    return result, None


def reply(nag_id, words):
    """The agent replies to the person's reply; the nag waits on them again. Returns error or None."""
    text, error = clean_message(words, f'nag reply {nag_id} "the staging one"')
    if error:
        return error

    def change(item):
        if item["status"] != "open":
            return not_open_error(item, nag_id)
        if not unreplied(item):
            return (f"nag #{nag_id} has nothing from {OWNER} waiting for a reply. "
                    "To ask something else, say it in the chat or replace the nag (--replaces)")
        item["conversation"].append({"by": "agent", "text": text, "at": now_iso()})
        return None
    item, error = update(nag_id, change)
    if error:
        return error
    notify_reply(item)
    return None
