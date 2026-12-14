"""Claude Code and Codex hook: tell the chat, inside its own turn, of the person's answers and replies.

Runs on PostToolUse (a busy chat sees the news after its next tool call), Stop (news that came
after the last tool call: the chat carries on and reads it instead of ending its turn) and
UserPromptSubmit (an idle chat sees it with its next prompt, including turns started by a helper
reporting back). Nothing is typed into a busy chat, so this is the only way a busy chat is told.
Codex's session_id is its thread ID (CODEX_THREAD_ID).

Rules: adds nothing when there is no news, so Stop never loops; always exits 0 with nothing on
stderr; prints only the nag text, as hookSpecificOutput.additionalContext, or for Stop as
{"decision": "block", "reason": ...} (the shape both Claude Code and Codex accept; Codex's Stop
output allows no other fields). A hook fired inside a helper shows and marks nothing, so the chat
that asked is the one told: the input carries agent_id, or (Codex) its transcript is the helper
thread's own file, not one named after the session.

Safety net (remind.py): when nothing else is told at Stop, an agent whose last message asks the
person for something, with no nag added in that turn, is reminded once per turn to add one. In
Claude Code only, the reminder is hookSpecificOutput.additionalContext (shown as "Stop hook says",
not as a problem; Claude Code 2.1.163 or later). Claude Code is told apart from Codex by both
CLAUDE_PROJECT_DIR (Claude Code sets it for every command hook; Codex never sets it) and the
absence of turn_id (Codex always sends it at Stop). Anything else gets the block form.
"""

import json
import os
import select
import sys
from pathlib import Path

EVENTS = ("PostToolUse", "UserPromptSubmit", "Stop")


def read_input():
    if not select.select([sys.stdin], [], [], 1.0)[0]:
        return {}
    data = json.loads(sys.stdin.read() or "null")
    return data if isinstance(data, dict) else {}


def run():
    data = read_input()
    event = data.get("hook_event_name")
    session = data.get("session_id")
    if event not in EVENTS or data.get("agent_id") or not isinstance(session, str) or not session:
        return
    transcript = data.get("transcript_path")
    if isinstance(transcript, str) and transcript and session not in Path(transcript).name:
        return
    from .pending import pending  # only when there may be news, so a quiet hook stays fast

    def emit(text, gentle=False):
        if event == "Stop" and not gentle:
            out = {"decision": "block", "reason": text}
        else:
            out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    told = []

    def tell(text):
        told.append(text)
        emit(text)

    pending(session, tell)
    from .remind import remind
    reminder = remind(event, data, session)
    if reminder and not told:
        emit(reminder, gentle=bool(os.environ.get("CLAUDE_PROJECT_DIR")) and "turn_id" not in data)


def main():
    try:
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115 - silenced for the whole run, never closed
        run()
    except BaseException:  # a hook must never fail or block a tool call
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
