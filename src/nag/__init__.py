"""nag: things your coding agents are waiting on you for.

Agents run `nag add` when they need the person to do, check or approve something.
The person answers on the board (`nag board`) or with `nag done`. A nag belongs to
the chat that asked, by that tool's own ID (OpenCode root session, Claude Code
session, Codex thread), and that chat is told of the answer:

- OpenCode through its own message queue, busy or idle;
- Claude Code and Codex inside their turn, by the nag hook (after a tool call,
  before the turn ends, or with the next prompt), plus a short pointer through
  the tool's own route (Claude Code: its inbox socket; Codex: `codex queue`),
  which wakes an idle chat.

Nothing is ever typed into a terminal. Anything else reads the answer with
`nag inbox`.

Before answering, the person can reply on a nag: a question, or something that
is wrong. The nag stays open, the agent is told with wording that cannot be
taken for an answer, and it answers back on the nag (`nag reply`).

Never put secrets in a nag or a reply.
"""

__version__ = "0.6.0"
