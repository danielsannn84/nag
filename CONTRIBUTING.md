# Contributing

Issues and pull requests are welcome. Please keep changes small and focused, and
explain the problem a change solves.

## Set up

```sh
git clone https://github.com/danielsannn84/nag
cd nag
uv venv && uv pip install -e ".[board]" ruff
```

## Checks

Run these before opening a pull request; CI runs the same:

```sh
.venv/bin/ruff check .
.venv/bin/python -m unittest discover -s tests -t .
```

The tests use fake `herdr`, `opencode`, `codex` and `moshi-hook` programs, a stand-in
Claude Code inbox socket, and a temporary `NAG_HOME`, so they never touch your real nags
or your agents.

## Layout

| Path | What it holds |
| --- | --- |
| `src/nag/config.py` | Settings: paths, programs, the person's name |
| `src/nag/store.py` | One JSON file per nag, the lock, atomic writes |
| `src/nag/source.py` | Which chat is asking |
| `src/nag/answers.py` | The kinds of nag and what an answer means |
| `src/nag/actions.py` | Answering, replying and replying back |
| `src/nag/wake.py` | Telling the asking chat (OpenCode queue, Claude Code inbox, `codex queue`) |
| `src/nag/notify.py` | Notifying the person (Herdr pop-up, phone) |
| `src/nag/pending.py` | News told inside a chat's turn, exactly once |
| `src/nag/hook.py` | The Claude Code and Codex hook (`nag-hook`) |
| `src/nag/text.py`, `guide.py` | Screen text, help and the agent guide |
| `src/nag/cli.py` | The command line |
| `src/nag/board.py` | The board (Textual) |
| `src/nag/brand.py` | nag's look: the logo and its colours |
| `src/nag/setup.py` | `nag setup`: connects the agent tools, asking before each change |
| `tests/` | Unit tests |
| `probes/` | Live checks against the real agent tools |
| `herdr-plugin.toml`, `herdr/` | The optional Herdr plugin (opens the board) |
| `docs/assets/` | Logo, icon, social preview and screenshots, and the scripts that draw them |

## Live probes

`probes/` checks every route in [how it works](docs/how-it-works.md) against the real
Claude Code, Codex and OpenCode, each in throwaway state. They start real model sessions,
so they use your plan or API credit. Run them after upgrading one of those tools:

```sh
python3 probes/run-all.py                  # all tools
python3 probes/run-all.py --tool codex     # one tool
```

The Claude probes sign in with your Claude config folder (`CLAUDE_CONFIG_DIR`, default
`~/.claude`); set it to choose another account. Results are recorded in
`~/.local/state/nag-probes/last-pass.json`.

## Wording

nag's text is read by people and by agents. Keep it plain and short, and keep the rule
that a reply can never read like an answer.

## Look and screenshots

nag's colours and its logo live in `src/nag/brand.py`. Change them there: the terminal
banner, the board's `nag` theme and the logo files all follow. After a change, redraw
the files in `docs/assets/`:

```sh
python3 docs/assets/make_logo.py docs/assets
uv run --extra board python docs/assets/make_screenshots.py docs/assets
```

The screenshots use made-up nags in a throwaway folder; your own nags are never shown.
The PNGs in `docs/assets/` are the SVGs rendered at twice the size (any browser can do
it), since GitHub cannot load the fonts inside an SVG.

## Releasing

1. Set the new version in `pyproject.toml`, `src/nag/__init__.py` and
   `herdr-plugin.toml` (a test checks they match), and add it to `CHANGELOG.md`.
2. Push, wait for CI, then tag `vX.Y.Z` and make a GitHub release.
3. In the Homebrew tap, point the formula at the new tag's tarball and its sha256
   (and update its resources if the dependencies changed).
