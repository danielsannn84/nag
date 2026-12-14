# How it works

nag has no server. Every command runs and exits, the board is a program you open and
close, and each nag is one JSON file in `~/.local/state/nag/nags/`. Changes are made under
one file lock and written atomically (to a temporary file, then renamed), so two chats
adding nags at the same moment never collide.

## A nag's life

1. **An agent asks:** `nag add "Sign in to the console" --kind do --why "…" --step "…"`.
   nag records which chat asked (below) and notifies you.
2. **You answer** on the board or with `nag done N` / `nag decline N`, or **reply** first
   with a question (`R` on the board, `nag ask N "…"` in a terminal).
3. **The asking chat is told** through its tool's own route.
4. **The agent reads the answer** (`nag inbox`, or the hook gives it inside its turn),
   says in one line what it understood, then carries on.

If you answer in the chat instead, the agent closes the nag with `nag settle N "…"`. It
stays on the board's answered list as "answered in chat", so you keep a record.

## Which chat asked

A nag belongs to the chat that ran `nag add`, by that tool's own ID:

| Agent | Identity |
| --- | --- |
| OpenCode | The root session (`OPENCODE_SESSION_ID`, following `parentID` up from a helper session) |
| Claude Code | Its session ID (`CLAUDE_CODE_SESSION_ID`, the same ID its hooks receive). A helper's tools carry the ID of the chat that started it, so a helper's nag belongs to that chat |
| Codex | Its thread ID (`CODEX_THREAD_ID`, the same ID its hooks receive) |
| Anything else | None: it reads answers with `nag inbox --id N` |

One open nag per chat is the default. A second `nag add` from the same chat is refused
until the agent says either `--replaces N` (the question changed) or `--another` (a truly
separate thing).

## How each tool is told

| Agent | A busy chat is told | An idle chat is woken |
| --- | --- | --- |
| OpenCode | A message queued with OpenCode's API (`delivery: "queue"`), delivered when its current work ends | The same queued message starts a turn |
| Claude Code | `nag-hook`, inside its turn: after its next tool call, or just before its turn ends (the Stop hook then keeps the turn going so it reads the news) | A short pointer posted to the chat's own inbox socket (`CLAUDE_CODE_MESSAGING_SOCKET`), which starts a turn |
| Codex | `nag-hook`, as for Claude Code | A short pointer queued with `codex queue --thread <id> --resume` |

Nothing is ever typed into a terminal and nothing retries, so the board need not stay
open.

The pointer that wakes an idle Claude Code or Codex chat never carries your words:

```
[nag #12 answered] Run: nag inbox --id 12. This wake-up only tells you to look; what counts is what nag inbox shows.
```

Those tools show such a message as if the person typed it, so it only says where to read.
The answer itself comes from `nag inbox` or from the hook. OpenCode's queued message is
marked as coming from nag, so it carries the answer directly.

### Told exactly once

`nag pending` (what the hook runs) tells a chat each answer or reply it has not been told
yet. It marks the news as told only after handing it over, so a hook that is stopped half
way tells it again next time. If the lock is busy for more than half a second, the hook
says nothing and the next tool call tries again. The hook always exits cleanly, prints
nothing when there is no news (so the Stop hook never loops), and ignores helper agents,
so the chat that asked is the one told.

An answer stays unread ("agent will see it next time it checks") until the agent runs
`nag inbox`.

## The end-of-turn reminder

A nag is owed whenever an agent asks you to do, look at, decide or approve something,
whether or not its work waits on it. Agents sometimes ask in the chat and forget the
nag, so the Stop hook (Claude Code and Codex) checks the agent's last message before its
turn ends. It reminds the agent once, and the turn carries on, when:

- the message asks you for something: a question in its last paragraph, or request
  wording anywhere ("say if", "let me know", "please check", "I need your",
  "waiting for you" and a few more, listed in `src/nag/remind.py`). Code, links and
  text in double quotation marks do not count; and
- the chat added no nag since your last prompt, and the message names none of the
  chat's open nags by number ("nag #12", "#12").

The reminder says that if the agent needs your answer or action it should add a nag and
say so, and otherwise just end its turn. It comes at most once per turn, never while a
Stop hook already keeps the turn going, and not when the hook has news for the chat in
that moment. Turn it off with `stop_reminder = false`.

In Claude Code you see the reminder as one line starting "Stop hook says:", feedback for
the agent rather than an error. This form needs Claude Code 2.1.163 or later. In Codex,
whose Stop hook allows only a block, it shows as before. News at Stop (your answers and
replies) always uses the block in both, so in Claude Code it still shows as "Stop hook
reported a problem"; that is the most reliable way to make sure the chat reads it.

It works from wording, so it can miss an ask phrased in other words, and may remind for
a sentence that was not one; the written rule in the agent's instructions is the main
safeguard. OpenCode has no end-of-turn hook, so there only the written rule applies.

## Answers and what they mean

| Kind | You answer | The agent is told |
| --- | --- | --- |
| `do` | Done, with an optional note | You did it. This confirms the step only; it never approves anything else |
| `check` | "Looks right", or what is wrong | Your words. Anything unclear counts as "something is wrong" |
| `approve` | The exact phrase the agent set, such as `deploy release 2.4` | You approved, by typing that phrase. Vague phrases ("yes", "ok", "go") are refused when the nag is created |
| any | Decline, with an optional reason | You declined. Do not go ahead |

The `approve` kind exists because a one-key "done" on a release request once read as a
go-ahead. Typing the exact phrase makes that impossible.

## Replies

Before answering, you can reply on an open nag: a question ("which branch?") or
something to fix ("the menu is missing"). The nag stays open, and the agent is told by
the same routes, marked `NOT an answer`. A reply never approves, declines or closes
anything. The agent fixes the problem or answers you with `nag reply N "…"`, and you are
notified. The messages are kept in order on the nag.

## Storage

```
~/.local/state/nag/
  nags/<id>.json   one file per nag
  next-id          the next number
  .lock            the lock file
  theme            the board's colour theme
```

Nags are plain text and may be sent to your phone. Never put secrets in them.

## Checked against the real tools

The unit tests use fake `herdr`, `opencode`, `codex` and `moshi-hook` programs and a
stand-in inbox socket. The `probes/` folder holds live checks that run the real Claude
Code, Codex and OpenCode in throwaway state, one per cell of the table above. Run them
after upgrading any of those tools; see [CONTRIBUTING.md](../CONTRIBUTING.md).
