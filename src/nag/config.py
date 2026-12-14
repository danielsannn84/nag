"""Settings: where nag keeps its files, which programs it calls, who the person is, and size limits.

Every setting can be given as an environment variable. The person's name can also live in
~/.config/nag/config.toml (`owner = "Sam"`), because hooks and terminal pop-ups do not always
see the variables of your shell.
"""

import os
import shutil
import tomllib
from pathlib import Path

HOME = Path(os.environ.get("NAG_HOME", Path.home() / ".local/state/nag"))
NAGS = HOME / "nags"
CONFIG_FILE = Path(os.environ.get("NAG_CONFIG", Path.home() / ".config/nag/config.toml"))
HERDR = os.environ.get("NAG_HERDR_BIN") or os.environ.get("HERDR_BIN_PATH") or "herdr"
MOSHI = os.environ.get("NAG_MOSHI_BIN", "moshi-hook")


def _program(variable, name, *usual_places):
    """A program's path: the variable, then its usual install places, then PATH.

    Terminal pop-ups (such as Herdr's) often run without your shell's PATH, so the usual
    places come before PATH. Only real files count: a shell function or alias of the same
    name, which some setups use to wrap the program, is never picked.
    """
    if os.environ.get(variable):
        return os.environ[variable]
    for place in usual_places:
        if os.access(place, os.X_OK):
            return str(place)
    return shutil.which(name) or name


OPENCODE = _program("NAG_OPENCODE_BIN", "opencode", Path.home() / ".opencode/bin/opencode")
CODEX = _program("NAG_CODEX_BIN", "codex", Path.home() / ".local/bin/codex")
NOTIFY_TIMEOUT = float(os.environ.get("NAG_NOTIFY_TIMEOUT", "5"))
TITLE_MAX = 160
REPLY_MAX = 1000
MESSAGE_MAX = 2000
KINDS = ("do", "check", "approve")


def read_config():
    """The config file as a dict; empty when it is missing or unreadable."""
    try:
        data = tomllib.loads(CONFIG_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _setting(key, variable, default, limit):
    """A short text setting: the environment variable, then the config file, then the default."""
    value = os.environ.get(variable) or read_config().get(key)
    value = " ".join(str(value or "").split())[:limit]
    return value or default


# The person's name as agents read it ("Sam replied"). Set it with `nag name "Sam"`.
OWNER = _setting("owner", "NAG_OWNER", "the user", 40)
# No name set yet: `nag` and the board suggest setting one.
NAME_UNSET = not " ".join(str(os.environ.get("NAG_OWNER") or read_config().get("owner") or "").split())
# How to open the board, shown on pop-up notifications, which cannot be clicked (for example
# board_hint = "Ctrl+B then A to open" for a terminal key that opens it). A hint you set also
# follows the waiting count of `nag status`.
DEFAULT_BOARD_HINT = "open it with: nag board"
BOARD_HINT = _setting("board_hint", "NAG_BOARD_HINT", DEFAULT_BOARD_HINT, 60)
# The same at the start of a sentence: "Sam replied", "The user replied".
OWNER_START = OWNER[:1].upper() + OWNER[1:]
# The hook reminds an agent whose last message asks the person for something, and that added no
# nag in that turn, to add one (once per turn). Turn it off with stop_reminder = false, or
# NAG_STOP_REMINDER=0.
STOP_REMINDER = str(os.environ.get("NAG_STOP_REMINDER") or read_config().get("stop_reminder", "true")).lower() \
    not in ("0", "false", "no", "off")
# Who wrote a message on a nag: the person, or the agent.
PERSON = "person"
