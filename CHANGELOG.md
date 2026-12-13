# Changelog

## 0.1.0

First public release.

- A logo, an icon and a social preview image in `docs/assets/`, drawn by
  `docs/assets/make_logo.py`.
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
