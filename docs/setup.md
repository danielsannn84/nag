# Setup

## Install

nag runs on Linux and macOS. With [Homebrew](https://brew.sh):

```sh
brew install danielsannn84/tap/nag
```

To update: `brew upgrade nag`.

Or with [uv](https://docs.astral.sh/uv/) (or `pipx`), which needs Python 3.11 or newer:

```sh
uv tool install "nag[board] @ git+https://github.com/danielsannn84/nag"
```

To update: `uv tool upgrade nag`. The `[board]` part adds
[Textual](https://textual.textualize.io/) for `nag board`. Leave it out if you only want
the command line (Homebrew always includes it).

Either way you get two commands: `nag`, and `nag-hook` (used by the Claude Code and
Codex hooks below).

## Your name

Agents read things like "Sam replied on this nag", so tell nag your name once:

```sh
nag name "Sam"
```

It is saved in `~/.config/nag/config.toml`. Without a name, agents read "the user".

## The quick way: let your agent do it

```sh
nag setup-prompt
```

Paste what it prints into any AI coding agent (Claude Code, Codex, OpenCode). It
adds the instructions below to your agents' instructions file, makes the Claude Code
and Codex changes described in the rest of this page, backs up each file and shows
you the change before saving it, then sends you a test nag. The rest of this page is
the same setup by hand.

## Tell your agents about nag

Agents only use nag if their instructions say so. Add this to the file your agents
always read: your global `~/.claude/CLAUDE.md` (Claude Code), `~/.codex/AGENTS.md`
(Codex) or `~/.config/opencode/AGENTS.md` (OpenCode), or a project's `AGENTS.md`:

```markdown
## Asking me for things (nag)

When you are stuck waiting on me to do, check, decide or approve something, add a
nag with the `nag` command, and say it in the chat too. Read `nag guide` once
before your first one and follow it. Never put passwords, keys or codes in a nag.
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

## Notifications (optional)

- **Herdr.** When nag runs inside the [Herdr](https://herdr.dev) terminal workspace, a
  new nag shows a Herdr pop-up. Pop-ups cannot be clicked, so they say how to open the
  board: `open it with: nag board`. If you bind the board to a key, say so instead, in
  `~/.config/nag/config.toml`:

  ```toml
  board_hint = "Ctrl+B then A to open"
  ```

  To open the board from a Herdr key, either install the Herdr plugin from this
  repository and bind its action:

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

  Herdr's pop-ups may run without your shell's `PATH`; if so, use the full path from
  `command -v nag`. The plugin looks in `~/.local/bin` first for this reason. The
  plugin only opens the board: install nag itself as above.

  To see how many nags are waiting at all times, add `nag status` to the status area at
  the right of Herdr's tab bar. It shows `nag: 2 waiting`, and disappears when nothing
  is waiting:

  ```toml
  [ui]
  tab_bar_right = [
    { type = "command", command = "nag status", interval_seconds = 5, timeout_seconds = 2 },
  ]
  ```

  If you already have a `tab_bar_right` list, add the entry to it. As with pop-ups, use
  the full path from `command -v nag` if Herdr does not find it.
- **Phone.** If `moshi-hook` (from the Moshi terminal app) is installed, each new nag is
  also sent to your phone. Set `NAG_MOSHI_BIN` to use another program with the same
  arguments.

## Settings

| Setting | Variable | Config file key | Default |
| --- | --- | --- | --- |
| Your name | `NAG_OWNER` | `owner` | `the user` |
| Board hint on pop-ups | `NAG_BOARD_HINT` | `board_hint` | `open it with: nag board` |
| Where nags are kept | `NAG_HOME` | | `~/.local/state/nag` |
| Config file | `NAG_CONFIG` | | `~/.config/nag/config.toml` |
| Programs | `NAG_CODEX_BIN`, `NAG_OPENCODE_BIN`, `NAG_HERDR_BIN`, `NAG_MOSHI_BIN` | | found automatically |
| Notification time limit (seconds) | `NAG_NOTIFY_TIMEOUT` | | `5` |
