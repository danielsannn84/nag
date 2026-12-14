<h1 align="center"><img src="docs/assets/logo.svg" alt="nag" width="420"></h1>

<p align="center">Things your coding agents are waiting on you for.</p>

When you run several AI coding agents at once (Claude Code, Codex, OpenCode), each one
sooner or later needs you: to sign in somewhere, make a decision, look at a screen, or
give a go-ahead before something risky. Usually it writes that in its own chat and
stops, and you find out when you happen to look.

With nag, the agent runs `nag add` instead. You get one board of everything waiting on
you, across every chat. When you answer, the chat that asked is told, whether it is
busy or idle, and it carries on.

<p align="center"><img src="docs/assets/board.png" alt="The nag board: three cards waiting on you, from Claude Code, OpenCode and Codex, each with Approve or Done, Reply, Decline and Details buttons" width="820"></p>

And from the terminal: an agent asks, you answer, the agent reads your answer.

<p align="center"><img src="docs/assets/terminal.png" alt="A terminal session: an agent adds an approve nag, the person approves it by typing the phrase, and the agent reads the answer with nag inbox" width="820"></p>

## Features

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
- **Asks are not lost in the chat.** If a Claude Code or Codex agent asks you for
  something in its message but adds no nag, the hook reminds it once before its turn
  ends. Nothing extra is shown to you. OpenCode has no end-of-turn hook, so there the
  written rule is all there is.
- **Works in any terminal.** Answer on the board (`nag board`) or with a command such as
  `nag done 12`. `nag status` puts the waiting count in any status bar, such as tmux's.
  If you use [Herdr](https://herdr.dev), nag adds pop-ups, a key for the board and the
  count in Herdr's tab bar; none of that is needed.
- **No server.** Every command runs and exits. Nags are small JSON files on your
  machine.

## Quick start

On macOS or Linux with [Homebrew](https://brew.sh):

```sh
brew install danielsannn84/tap/nag
```

Or with [uv](https://docs.astral.sh/uv/) (Python 3.11 or newer):

```sh
uv tool install "nag[board] @ git+https://github.com/danielsannn84/nag"
```

Then:

```sh
nag setup             # your name, then connects Claude Code, Codex and OpenCode
```

It asks your name, finds the agent tools on your computer, shows each change and asks
before making it, and backs up every file first. The nag instructions go in each tool's
own instructions file, which it reads in every project. If you use Herdr, it also offers
a key that opens the board (Ctrl+B then A) and the waiting count in Herdr's tab bar.
`nag setup --undo` takes it all out again; `nag setup --project` sets up only the folder
you are in.
For an unusual setup, `nag setup-prompt` prints a prompt that has your AI agent do
it instead. By hand: [docs/setup.md](docs/setup.md).

Answer from the board, or from any terminal:

```sh
nag board             # one card per nag: Enter answers, R replies, X declines
nag done 12           # or answer by number
nag done 13 deploy release 2.4
```

## Documentation

- [Setup](docs/setup.md): install, your name, Claude Code, Codex, OpenCode, status bars,
  phone notifications, and Herdr (optional).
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
