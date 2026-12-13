"""Take the README screenshots from a made-up set of nags.

Run: python3 docs/assets/make_screenshots.py docs/assets   (needs the board extra: textual)

Everything happens in a throwaway folder: your own nags, settings and agents are never
touched, and no notifications are sent. It writes board.svg and terminal.svg; the PNGs
in docs/assets are renders of those at twice the size.
"""

import asyncio
import io
import os
import pty
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(0, str(SRC))
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
WORK = Path(tempfile.mkdtemp(prefix="nag-screens-"))

# A clean environment: a fresh nag home, the name "Sam", and no real agent, Herdr or phone.
KEEP = ("PATH", "LANG", "LC_ALL", "TERM")
ENV = {key: os.environ[key] for key in KEEP if key in os.environ}
ENV.update(NAG_HOME=str(WORK / "state"), NAG_CONFIG=str(WORK / "config.toml"), NAG_OWNER="Sam",
           NAG_MOSHI_BIN=str(WORK / "none"), NAG_HERDR_BIN=str(WORK / "none"), NAG_CODEX_BIN="true",
           NAG_OPENCODE_BIN="true", PYTHONPATH=str(SRC), HOME=str(WORK), COLUMNS="96", LINES="40")
os.environ.clear()
os.environ.update(ENV)

AGENTS = {
    "claude": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "demo-claude"},
    "codex": {"CODEX_THREAD_ID": "demo-codex"},
    "opencode": {"OPENCODE_SESSION_ID": "ses_demo"},
}


def nag(*args, agent=None, project="shop-api"):
    folder = WORK / "projects" / project
    folder.mkdir(parents=True, exist_ok=True)
    env = {**ENV, **AGENTS.get(agent, {})}
    return subprocess.run([sys.executable, "-m", "nag", *args], cwd=folder, env=env,
                          capture_output=True, text=True, check=True).stdout


def in_terminal(args, agent=None, project="shop-api"):
    """Run nag as if in a terminal, so it prints its colours. It has its own nags, apart from the board's."""
    folder = WORK / "projects" / project
    folder.mkdir(parents=True, exist_ok=True)
    main, side = pty.openpty()
    process = subprocess.Popen([sys.executable, "-m", "nag", *args], cwd=folder, stdout=side, stderr=side,
                               env={**ENV, "NAG_HOME": str(WORK / "terminal-state"), **AGENTS.get(agent, {})})
    os.close(side)
    output = b""
    while True:
        try:
            chunk = os.read(main, 4096)
        except OSError:  # the program finished
            break
        if not chunk:
            break
        output += chunk
    process.wait()
    os.close(main)
    return output.decode().replace("\r\n", "\n").replace(str(WORK / "projects"), "~/code")


def make_nags():
    nag("add", "Sign in to the cloud console so I can read the error logs", "--why",
        "The deploy failed with a 502 and the logs need your account.",
        "--step", "Open the console and sign in.", "--step", "Mark this done.", agent="codex", project="shop-api")
    nag("add", "Add the payment test key to the CI secrets", "--why", "The checkout tests need it to run.",
        "--step", "Add STRIPE_TEST_KEY in the repository settings.", agent="claude", project="shop-api")
    nag("done", "2")
    nag("add", "Check the new pricing page on your phone", "--kind", "check", "--why",
        "The table is wide and may not fit a small screen.", "--step", "Open the preview link.",
        "--step", "Answer Looks right, or Reply with what is wrong.", agent="opencode", project="website")
    nag("add", "Approve the database migration on staging", "--kind", "approve", "--approve-phrase",
        "migrate staging", "--why", "It adds a column to the orders table. It can be rolled back.",
        "--step", "Read the plan in docs/migrations/0042.md.", "--step", "Type the phrase to approve.",
        agent="claude", project="shop-api")


async def board_svg():
    from nag import board  # after the environment is set, so it reads the demo nags

    app = board.NagBoard()
    async with app.run_test(size=(96, 30)) as pilot:
        await pilot.pause(0.5)
        # The nag theme follows the terminal's own background, which a picture does not have:
        # show it on the brand screen colour instead.
        from dataclasses import replace

        from nag.brand import SCREEN
        app.register_theme(replace(app.get_theme("nag"), name="nag-picture", background=SCREEN, surface=SCREEN))
        app.theme = "nag-picture"
        await pilot.pause()
        return app.export_screenshot(title="nag board")


def brand_terminal():
    """A terminal in nag's colours, for pictures of what a real terminal would show."""
    from rich.terminal_theme import TerminalTheme

    from nag.brand import AMBER, GREEN, RED, SCREEN, TEXT

    def rgb(colour):
        return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))

    normal = [rgb(SCREEN), rgb(RED), rgb(GREEN), rgb(AMBER), (90, 140, 255), (200, 120, 255), rgb(GREEN), rgb(TEXT)]
    return TerminalTheme(rgb(SCREEN), rgb(TEXT), normal, normal)


def terminal_svg():
    from rich.console import Console
    from rich.text import Text

    theme = brand_terminal()
    console = Console(record=True, width=96, file=io.StringIO(), force_terminal=True, color_system="256")
    prompt = "\x1b[1;38;5;83m~\x1b[0m \x1b[38;5;214m$\x1b[0m "
    session = [
        in_terminal(["guide"]).split("\n")[:4],
        ["", "\x1b[2m# an agent asks, and carries on with other work\x1b[0m"],
        [prompt + 'nag add "Approve the database migration on staging" --kind approve \\',
         '      --approve-phrase "migrate staging" --why "It adds a column to the orders table."'],
        in_terminal(["add", "Approve the database migration on staging", "--kind", "approve", "--approve-phrase",
                     "migrate staging", "--why", "It adds a column to the orders table."],
                    agent="claude", project="shop-api").rstrip("\n").split("\n"),
        ["", "\x1b[2m# you answer, on the board or in any terminal\x1b[0m", prompt + "nag done 1 migrate staging"],
        in_terminal(["done", "1", "migrate", "staging"]).rstrip("\n").split("\n"),
        ["", "\x1b[2m# the agent is told, and reads the answer\x1b[0m", prompt + "nag inbox"],
        in_terminal(["inbox"], agent="claude", project="shop-api").rstrip("\n").split("\n"),
    ]
    for block in session:
        for line in block:
            console.print(Text.from_ansi(line))
    return console.export_svg(title="nag", theme=theme)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    make_nags()
    (OUT / "board.svg").write_text(asyncio.run(board_svg()))
    (OUT / "terminal.svg").write_text(terminal_svg())
    shutil.rmtree(WORK, ignore_errors=True)
    print("written board.svg and terminal.svg in", OUT)


if __name__ == "__main__":
    main()
