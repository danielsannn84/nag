<h1 align="center"><img src="docs/assets/logo.svg" alt="nag" width="420"></h1>

<p align="center">Things your coding agents are waiting on you for.</p>

When you run several AI coding agents at once (Claude Code, Codex, OpenCode), each one
sooner or later needs you: to sign in somewhere, make a decision, look at a screen, or
give a go-ahead before something risky. Usually it writes that in its own chat and
stops, and you find out when you happen to look.

With nag, the agent runs `nag add` instead. You get one board of everything waiting on
you, across every chat. When you answer, the chat that asked is told, whether it is
busy or idle, and it carries on.

```
nag — 2 waiting on you
  #13   [approve] Deploy release 2.4  (codex · web · 1m ago)
  #12   Sign in to the cloud console  (claude · api · 4m ago)
```

## What makes it different

- **Answers go back to the chat that asked.** Nothing is typed into a terminal. Each
  tool is told through its own route: a hook inside the chat's turn (Claude Code and
  Codex), its message queue (OpenCode), or a pointer that wakes an idle chat.
- **Three kinds of question, so one answer is enough.** `do` (you did something),
  `check` (you looked: "looks right" or what is wrong) and `approve` (a go-ahead you
  give by typing an exact phrase, so a stray key press can never approve a release).
- **Reply instead of answering.** Not ready? Reply on the nag with a question or a
  problem. The nag stays open, and the agent is told in words that can never be
  mistaken for an answer.
- **The agent says what it understood** before acting on your answer.
- **No server.** Every command runs and exits. Nags are small JSON files on your
  machine.

## Quick start

Needs Python 3.11 or newer, on Linux or macOS. With [uv](https://docs.astral.sh/uv/):

```sh
uv tool install "nag[board] @ git+https://github.com/danielsannn84/nag"
nag name "Sam"        # the name agents use for you
nag setup-prompt      # paste what this prints into your AI agent
```

The agent you paste it into adds the nag instructions to your `AGENTS.md` or
`CLAUDE.md`, connects Claude Code, Codex or OpenCode, shows you each change before
saving it, and ends with a test nag for you to answer. To do it by hand instead:
[docs/setup.md](docs/setup.md).

Answer from the board, or from any terminal:

```sh
nag board             # one card per nag: Enter answers, R replies, X declines
nag done 12           # or answer by number
nag done 13 deploy release 2.4
```

## Documentation

- [Setup](docs/setup.md): install, your name, Claude Code, Codex, OpenCode, Herdr, phone
  notifications.
- [For agents](docs/agents.md): the instructions to give your agents.
- [How it works](docs/how-it-works.md): which chat asked, how each tool is told, and what
  is guaranteed.
- [Contributing](CONTRIBUTING.md): tests, lint and the live probes.

## Safety

Nags are stored as plain text on your machine and may be sent to your phone, so never
put passwords, tokens or one-time codes in a nag or a reply. nag never asks you to type
one.

## Licence

MIT. See [LICENSE](LICENSE).
