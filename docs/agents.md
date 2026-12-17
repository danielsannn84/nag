# For agents

The rules agents follow live in nag itself, so they stay in step with the version you
have installed:

```sh
nag guide
```

It covers when to add a nag (and when not to), picking the kind, writing a nag the
person can act on without asking, what an answer means, replies, and never putting
secrets in a nag. It uses the name you set with `nag name`.

## What to add to your agent instructions

Agents only use nag if their instructions say so. Put this in the file your agents
always read (`AGENTS.md`, `CLAUDE.md`, or your tool's equivalent), or run
`nag setup-prompt` and paste what it prints into your agent to have it done for you:

```markdown
## Asking me for things (nag)

Whenever you ask me to do, look at, decide or approve something, add a nag with
the `nag` command and say it in the chat too, whether or not your work waits on
it, and also when I am in the chat with you. Progress updates and FYIs need none.
Read `nag guide` once before your first one and follow it. Never put passwords,
keys or codes in a nag.
```

With the Claude Code or Codex hook, an agent whose last message asks you for something,
and that added no nag in that turn, is reminded once to add one. The hook goes by the
message's wording: a question, or a request such as "let me know" or "please check".
OpenCode has no end-of-turn hook, so there only the block above applies.

## Commands agents use

| Command | What it does |
| --- | --- |
| `nag guide` | The rules. Read once, before the first nag |
| `nag add "title" --why "…" --step "…"` | Ask for something. `--kind do` (default), `check` or `approve` with `--approve-phrase "…"` |
| `nag add … --replaces N` | Replace this chat's open nag when the question changed |
| `nag add … --another` | A second open nag, for a truly separate thing |
| `nag inbox` | Read answers and replies for this chat (`--id N` for one nag) |
| `nag reply N "…"` | Answer the person's reply on a nag |
| `nag settle N "their words"` | Close a nag the person answered in the chat |
| `nag cancel N` | Withdraw a nag that is no longer needed |

## A good nag

```sh
nag add "Approve the database migration on staging" --kind approve \
    --approve-phrase "migrate staging" \
    --why "It adds a column to the orders table; it can be rolled back with the down migration." \
    --step "Read the plan in docs/migrations/0042.md." \
    --step "Type the phrase to approve, or decline with a reason."
```

The title says what to do in one line, `--why` gives the reason in one or two
sentences, and the steps are short enough to follow without asking.

When a step has several parts, give it a heading and put each part on its own line. nag
shows the heading with the parts as a list under it, and a blank line between steps:

```sh
    --step "Make the channel
- Press the plus sign beside Channels.
- Name it alerts and make it private."
```
