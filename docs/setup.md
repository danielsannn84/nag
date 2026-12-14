# Setup

## Install

nag runs on Linux and macOS. With [Homebrew](https://brew.sh):

```sh
brew install danielsannn84/tap/nag
```

To update: `brew update && brew upgrade nag`. To see which version you have: `nag --version`
(the newest is on the [releases page](https://github.com/danielsannn84/nag/releases)).

Or with [uv](https://docs.astral.sh/uv/) (or `pipx`), which needs Python 3.11 or newer:

```sh
uv tool install "nag[board] @ git+https://github.com/danielsannn84/nag"
```

To update: `uv tool upgrade nag`. The `[board]` part adds
[Textual](https://textual.textualize.io/) for `nag board`. Leave it out if you only want
the command line (Homebrew always includes it).

Either way you get two commands: `nag`, and `nag-hook` (used by the Claude Code and
Codex hooks below).

## The quick way: nag setup

```sh
nag setup
```

It asks your name, then finds Claude Code, Codex, OpenCode and Herdr on your computer
and, for each one, lists the changes described on the rest of this page and asks before
making them (Enter means yes):

- the nag instructions, added to the tool's own instructions file
  (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md`), which
  it reads in every project, so every project gets nag, including new ones;
- Claude Code: permission to run `nag`, and `nag-hook` on three events;
- Codex: `nag-hook` on three events. Then open `/hooks` in Codex and trust them;
- OpenCode: permission to run `nag`, only if its settings ask before every command;
- [Herdr](#herdr-optional): a key that opens the board (Ctrl+B then A), and the waiting
  count in the tab bar. Pop-ups and the count then say which key opens the board.

Each file is backed up next to itself first (`settings.json.nag-backup-…`). A file that
already mentions nag is left alone, so running it again, or over a setup you made by
hand, changes nothing. Existing hooks keep their places.

- `nag setup --project`: put the instructions in the current folder's `AGENTS.md` (or
  its `CLAUDE.md`, for Claude Code) instead, for one project only.
- `nag setup --undo`: take out everything it added.
- `nag setup --yes --name "Sam"`: no questions, for scripts.

To test it, ask any agent to "send me a test nag" and answer it.

### Or let your agent do it

```sh
nag setup-prompt
```

Paste what it prints into any AI coding agent. It makes the same changes, showing you
each one first, and suits setups `nag setup` cannot handle, such as settings files with
comments in them.

## Your name

Agents read things like "Sam replied on this nag". `nag setup` asks for it; to change
it later:

```sh
nag name "Sam"
```

It is saved in `~/.config/nag/config.toml`. Without a name, agents read "the user".

## Tell your agents about nag

Agents only use nag if their instructions say so. Add this to the file your agents
always read: your global `~/.claude/CLAUDE.md` (Claude Code), `~/.codex/AGENTS.md`
(Codex) or `~/.config/opencode/AGENTS.md` (OpenCode), or a project's `AGENTS.md`:

```markdown
## Asking me for things (nag)

Whenever you ask me to do, look at, decide or approve something, add a nag with
the `nag` command and say it in the chat too, whether or not your work waits on
it, and also when I am in the chat with you. Progress updates and FYIs need none.
Read `nag guide` once before your first one and follow it. Never put passwords,
keys or codes in a nag.
```

`nag guide` holds the full rules for agents, so this short block is enough. See
[agents.md](agents.md) for more.

## Claude Code

1. **Let Claude run `nag` without asking.** In `~/.claude/settings.json`, under
   `permissions.allow`, add `"Bash(nag:*)"`.
2. **Add the hook**, so a chat is told of your answer inside its own turn. In the same
   file, under `hooks`, add `nag-hook` on three events:

   ```json
   {
     "hooks": {
       "PostToolUse": [{ "hooks": [{ "type": "command", "command": "nag-hook", "timeout": 2 }] }],
       "Stop": [{ "hooks": [{ "type": "command", "command": "nag-hook", "timeout": 2 }] }],
       "UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "nag-hook", "timeout": 2 }] }]
     }
   }
   ```

   If you already have hooks on these events, add a new group beside them. If Claude
   Code cannot find `nag-hook`, use its full path (`command -v nag-hook`).

An idle Claude chat is also woken through Claude Code's own inbox socket, if your
version has one. Nothing needs setting up for that.

**The reminder.** Agents often end with "Shall I go ahead?" or "Say if you want anything
different" and stop, without adding a nag. When a chat's last message asks you for
something (a question, or request wording such as "let me know" or "please check") and
the chat added no nag in that turn, the hook reminds it once to add one (Codex too). A
message that names one of the chat's open nags by number ("nag #12") counts as on the
board already. It never repeats within a turn, and nothing is shown to you. To turn it
off: `stop_reminder = false` in `~/.config/nag/config.toml`. OpenCode has no end-of-turn
hook, so OpenCode agents have only the written rule.

## Codex

1. **Add the hook** in `~/.codex/hooks.json`, on the same three events:

   ```json
   {
     "hooks": {
       "PostToolUse": [{ "hooks": [{ "type": "command", "command": "nag-hook", "timeout": 2 }] }],
       "Stop": [{ "hooks": [{ "type": "command", "command": "nag-hook", "timeout": 2 }] }],
       "UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "nag-hook", "timeout": 2 }] }]
     }
   }
   ```

2. **Trust it.** Codex skips a new hook until you trust it: open `/hooks` in Codex and
   trust each `nag-hook` entry.

An idle Codex chat is woken with `codex queue`. nag looks for the Codex program in
`~/.local/bin/codex`, then on your `PATH`. Set `NAG_CODEX_BIN` if yours is elsewhere.

## OpenCode

Nothing to install: nag recognises an OpenCode chat by its session, and tells it through
OpenCode's own message queue, busy or idle. Make sure the agent may run `nag` (OpenCode's
`permission.bash` settings), and that `opencode` is in `~/.opencode/bin` or on your
`PATH` (or set `NAG_OPENCODE_BIN`).

## Any other agent

Any agent that can run a shell command can use nag. It will not be told of your answer
by itself, so it reads it with `nag inbox --id N`.

## Seeing new nags (optional)

nag needs none of this: it works in any terminal, and you can always look with `nag` or
`nag board`. These are extra ways to notice a new nag.

- **A waiting count in a status bar.** `nag status` prints one line, `nag: 2 waiting`,
  and nothing at all when nothing is waiting, so a status bar can show it and hide it.
  In tmux, for example (`~/.tmux.conf`):

  ```sh
  set -g status-interval 5
  set -g status-right '#(nag status) %H:%M'
  ```

  For Herdr's tab bar, see [Herdr](#herdr-optional) below.
- **Phone.** If `moshi-hook` (from the Moshi terminal app) is installed, each new nag is
  also sent to your phone. Set `NAG_MOSHI_BIN` to use another program with the same
  arguments.

## Herdr (optional)

[Herdr](https://herdr.dev) is a terminal workspace for running coding agents. nag works
without it; inside it, nag adds a few extras.

**Set it up with `nag setup`.** If Herdr is on your computer, `nag setup` offers, in
one question:

- a key for the board: your Herdr prefix then A (Ctrl+B then A unless you changed the
  prefix) opens it as a pop-up;
- the waiting count at the right of Herdr's tab bar;
- `board_hint` in nag's config, so pop-ups and the count say which key opens the board.

It adds them to Herdr's `config.toml` (`~/.config/herdr/config.toml`, or
`HERDR_CONFIG_PATH`) between `# nag:start` and `# nag:end` lines, has Herdr check the
file (`herdr config check`) and puts it back as it was if Herdr reports a new problem.
Then it asks a running Herdr to reload its settings, so the key works straight away.
It leaves alone a Herdr config that already mentions nag, a key you already use for
something else, and a `tab_bar_right` list you already have; for those, add the parts
you want by hand as below. `nag setup --undo` takes out what it added.

**Pop-ups.** When nag runs inside Herdr, a new nag shows a Herdr pop-up. Pop-ups cannot
be clicked, so they say how to open the board: `open it with: nag board`. If you bind
the board to a key, say so instead, in `~/.config/nag/config.toml`. The waiting count
(`nag status`) shows it too, as in `nag: 2 waiting · Ctrl+B then A to open`:

```toml
board_hint = "Ctrl+B then A to open"
```

**Who asked.** A nag added inside Herdr records the tab it came from, when you have named
the tab, and the chat's own title (Claude Code keeps it to a summary of the chat). The
board, `nag list` and the pop-ups show them, so you know which chat is asking.

**A key for the board, by hand.** Either install the Herdr plugin from this repository
and bind its action:

```sh
herdr plugin install danielsannn84/nag
```

```toml
[[keys.command]]
key = "prefix+a"
type = "plugin_action"
command = "danielsannn84.nag.open-board"
description = "nag board"
```

or, without the plugin, run the board as a pop-up command:

```toml
[[keys.command]]
key = "prefix+a"
type = "popup"
command = "nag board"
description = "nag board"
width = "90%"
height = "90%"
```

The plugin only opens the board: install nag itself as above.

**The waiting count in the tab bar, by hand.** Add `nag status` to the status area at
the right of Herdr's tab bar. It shows `nag: 2 waiting`, and disappears when nothing is
waiting:

```toml
[ui]
tab_bar_right = [
  { type = "command", command = "nag status", interval_seconds = 5, timeout_seconds = 2 },
]
```

If you already have a `tab_bar_right` list, add the entry to it. After changing Herdr's
config by hand, run `herdr server reload-config` (or choose reload config in Herdr's
menu) so a running Herdr picks it up.

Herdr may run these commands without your shell's `PATH`. If it does not find `nag`, use
the full path from `command -v nag`. The plugin looks in `~/.local/bin` first for this
reason.

## Settings

| Setting | Variable | Config file key | Default |
| --- | --- | --- | --- |
| Your name | `NAG_OWNER` | `owner` | `the user` |
| Board hint on pop-ups and after the `nag status` count | `NAG_BOARD_HINT` | `board_hint` | `open it with: nag board` (not shown by `nag status`) |
| Remind an agent that asks you for something without a nag | `NAG_STOP_REMINDER` | `stop_reminder` | `true` |
| Where nags are kept | `NAG_HOME` | | `~/.local/state/nag` |
| Config file | `NAG_CONFIG` | | `~/.config/nag/config.toml` |
| Programs | `NAG_CODEX_BIN`, `NAG_OPENCODE_BIN`, `NAG_HERDR_BIN`, `NAG_MOSHI_BIN` | | found automatically |
| Notification time limit (seconds) | `NAG_NOTIFY_TIMEOUT` | | `5` |
