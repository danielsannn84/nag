# Changelog

## Unreleased

- Steps are easier to read. A step can have several lines: the first is shown as its
  heading and the rest as a list under it. Steps that are long, or have lines under
  them, get a blank line between them. `nag guide` tells agents how to write them.
- A blank line in `--why` or `--detail` is kept, so text can have paragraphs.

## 0.6.2

- The end-of-turn reminder no longer fires on a report that says the opposite of a
  request, such as "nothing is waiting on you" or "it isn't waiting on you".

## 0.6.1

- In Claude Code the end-of-turn reminder shows as one line starting "Stop hook says:",
  not as "Stop hook reported a problem". Same moments, same text, and the agent still
  reads it and carries on. This needs Claude Code 2.1.163 or later. Codex, and news at
  Stop (your answers and replies) in both tools, are unchanged.
- Board: the up and down arrows move between nags again (they only scrolled the list).

## 0.6.0

- `nag setup` also sets up Herdr, asking first: a key that opens the board as a pop-up
  (your Herdr prefix then A), the waiting count at the right of Herdr's tab bar, and
  `board_hint`, so pop-ups and the count say which key opens the board. Herdr checks
  the changed file, and it is put back as it was if Herdr reports a new problem; a
  running Herdr then reloads it. A Herdr config that already mentions nag, a key in use
  and an existing `tab_bar_right` list are left alone. `nag setup --undo` takes it out.
- `nag status` adds a board hint you set after the count: `nag: 2 waiting · Ctrl+B then
  A to open`. Without one, it is unchanged.
- Saving your name keeps every other setting in nag's config file. Before, it dropped
  settings that are not text, such as `stop_reminder = false`.

## 0.5.0

- The end-of-turn reminder also catches requests that are not questions: wording such
  as "say if", "let me know" or "please check" anywhere in the agent's last message.
  Code, links and quoted text do not count.
- An older open nag no longer hides a new ask. The reminder stays quiet only when the
  chat added a nag in that turn, or its message names one of the chat's open nags.
- Instructions block and `nag guide`: a nag is owed whenever the agent asks you to do,
  look at, decide or approve something, whether or not its work waits on it. Run
  `nag setup` again to update the block.
- Board: the keys also work as capitals (R, X, V, A, Q), as the help shows them. The
  details of a nag that is no longer open do not offer Answer, Decline or Reply keys,
  which did nothing there.

## 0.4.1

- `nag --version`.

## 0.4.0

- Each nag says who asked: the agent, and in Herdr the tab it runs in (when you named
  the tab) and the chat's own title. Shown on the board, in `nag list`, in the details
  and on Herdr and phone pop-ups.

## 0.3.0

- The hook reminds an agent that ends its turn with a question, and has no open nag, to
  add one: once per turn, never in a loop. Turn it off with `stop_reminder = false`.
- Stronger instructions block: ending your turn with a question counts as waiting, and
  so do times when the person is in the chat.
- `nag setup` updates a block it added earlier to the current wording.

## 0.2.1

- `nag setup` no longer backs up a settings file it has just created.

## 0.2.0

- `nag setup`: asks your name, then connects Claude Code, Codex and OpenCode, asking
  before each change and backing up each file. `--project` for one folder, `--undo` to
  take it out again.
- The Herdr plugin's version now follows nag's.

## 0.1.2

- `nag status`: one line for a status bar, such as Herdr's tab bar (`nag: 2 waiting`, or
  nothing when nothing is waiting).
- The README's "What makes it different" section is now "Features".

## 0.1.1

- Setting your name is part of setup: `nag setup-prompt` has the agent ask for it, and
  `nag` and the board suggest `nag name` until one is set.

## 0.1.0

First public release.

- Install with Homebrew (`brew install danielsannn84/tap/nag`) or uv. Tested on Linux and
  macOS.
- nag's look in one place, `src/nag/brand.py`: the shell-prompt logo `~ $ nag█` and its
  colours. The terminal banner, the board's default `nag` theme and the logo files all
  use it. The `nag` theme sits on your terminal's own background, so the board matches
  your terminal.
- A logo, an icon and a social preview image in `docs/assets/`, drawn by
  `docs/assets/make_logo.py`, and README screenshots taken from made-up nags by
  `docs/assets/make_screenshots.py`.
- `nag add`, `list`, `show`, `done`, `decline`, `ask`, `reply`, `settle`, `cancel`,
  `inbox`, `pending`, `board`, `guide`, `name` and `setup-prompt`.
- `nag setup-prompt`: a prompt to paste into your AI agent, which adds the nag
  instructions to your `AGENTS.md` or `CLAUDE.md` and connects Claude Code, Codex or
  OpenCode.
- Three kinds of nag: `do`, `check` and `approve` (an exact phrase).
- Replies before answering, kept as a conversation on the nag.
- Answers sent back to the asking chat: Claude Code and Codex through `nag-hook` and a
  wake-up pointer, OpenCode through its message queue.
- The board (Textual), Herdr pop-ups and phone notifications through `moshi-hook`.
- A Herdr plugin that opens the board.
- The person's name as a setting (`nag name`).
