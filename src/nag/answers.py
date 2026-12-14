"""Answers: what each kind of nag needs, and what an answer means."""

import re

from .config import MESSAGE_MAX, OWNER, OWNER_START, PERSON, REPLY_MAX
from .util import norm, one_line

WEAK_PHRASES = {"yes", "y", "ok", "okay", "done", "go", "approve", "approved", "looks right", "fine"}
YES_WORDS = ("looks right", "looks good", "looks fine", "all good", "good", "fine", "ok", "okay",
             "yes", "correct", "right", "lgtm")


def sender(item, brief=False):
    """Who asked: the agent, the Herdr tab it runs in and its chat's title, as far as known.
    brief: the tab, or else a short chat title (for one-line lists)."""
    source = item.get("source") or {}
    agent = source.get("agent") if source.get("agent") not in (None, "", "unknown") else None
    tab = f"tab {source['tab']}" if source.get("tab") else None
    title = source.get("chat_title")
    title = f'"{one_line(title, 30 if brief else 80)}"' if title and not (brief and tab) else None
    return " · ".join(part for part in (agent, tab, title) if part)


def check_ok(reply):
    """Is a check answer a pass? Anything unclear counts as "something's wrong"."""
    text = norm(reply)
    if re.match(r"(something'?s wrong|wrong|no|not)\b", text):
        return False
    return any(re.match(re.escape(word) + r"\b", text) for word in YES_WORDS)


def validate_answer(item, outcome, reply):
    """Return (reply to store, error)."""
    reply = (reply or "").strip()
    if outcome == "declined":
        return reply or None, None
    kind = item.get("kind", "do")
    if kind == "check" and not reply:
        return None, 'this is a check: answer "looks right" or say what is wrong'
    if kind == "approve" and norm(reply) != norm(item.get("approve_phrase")):
        return None, f"nothing approved. To approve, type exactly: {item.get('approve_phrase')}"
    return reply or None, None


def answer_word(item):
    if item.get("outcome") == "declined":
        return "declined"
    if item.get("outcome") == "in_chat":
        # The agent closed it because the person answered in the chat: never shown as their own "done".
        return "answered in chat"
    kind = item.get("kind", "do")
    if kind == "approve":
        return "approved"
    if kind == "check":
        return "looks right" if check_ok(item.get("reply")) else "something's wrong"
    return "done"


def answer_status(item):
    """How an answered nag reads everywhere."""
    if item.get("outcome") == "in_chat":
        return f"{answer_word(item)} · closed by the agent"
    seen = "agent has your answer" if item["status"] == "closed" else "agent will see it next time it checks"
    return f"{answer_word(item)} · {seen}"


def state_words(item):
    return {"open": f"still waiting on {OWNER}", "answered": "already answered", "closed": "already answered",
            "cancelled": "withdrawn by the agent"}.get(item["status"], item["status"])


def status_colour(item):
    if item["status"] == "open":
        return "amber"
    return "red" if item.get("outcome") == "declined" else "green"


def headline(waiting):
    return f"nag — {waiting} waiting on you" if waiting else "nag — nothing waiting on you"


def conversation(item):
    return item.get("conversation") or []


def unreplied(item):
    """The person's messages since the agent last replied: what it still owes a reply to."""
    waiting = []
    for message in reversed(conversation(item)):
        if message.get("by") != PERSON:
            break
        waiting.insert(0, message)
    return waiting


def turn_words(item, for_agent=False):
    """Whose turn it is in the conversation, or None when there is none."""
    messages = conversation(item)
    if not messages:
        return None
    if messages[-1].get("by") == PERSON:
        return f"{OWNER_START} replied · waiting for your reply" if for_agent else "you replied · waiting for the agent"
    return f"you replied · waiting on {OWNER}" if for_agent else "agent replied · your turn"


def speaker(message, for_agent=False):
    if message.get("by") == PERSON:
        return OWNER_START if for_agent else "You"
    return "You" if for_agent else "Agent"


REPLY_MEANING = (f"{OWNER_START} replied on this nag and has NOT answered it. It may be a question or something "
                 'that is wrong. Fix it or answer, then: nag reply {id} "...". '
                 "Do not go ahead with what the nag asked for.")


def clean_message(words, example):
    """A message (the person's reply or the agent's) as one tidy line. Returns (text, error)."""
    text = one_line(words, 1_000_000)
    if not text:
        return None, f"write something first, for example: {example}"
    if len(text) > MESSAGE_MAX:
        return None, f"keep it under {MESSAGE_MAX} characters"
    return text, None


def meaning(item):
    """What the person's answer means, said plainly for the agent."""
    reply = one_line(item.get("reply"), REPLY_MAX)
    if item.get("outcome") == "declined":
        return f"{OWNER_START} declined" + (f': "{reply}"' if reply else " (no reason given)") + ". Do not go ahead."
    kind = item.get("kind", "do")
    if kind == "approve":
        return f'{OWNER_START} approved by typing "{item.get("approve_phrase")}".'
    if kind == "check":
        if check_ok(reply):
            return f'{OWNER_START} checked it and says: "{reply}".'
        return f'{OWNER_START} checked it and says something is wrong: "{reply}". Do not go ahead.'
    note = f'. Note: "{reply}"' if reply else " (no note)"
    return f"{OWNER_START} says this is done{note}. This only confirms the step; it is not approval of anything else."
