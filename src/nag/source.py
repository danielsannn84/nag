"""Who is asking: the chat that ran `nag add`, by its own tool's ID."""

import os
import stat
from pathlib import Path

from .config import HERDR, OPENCODE
from .util import available, one_line, run, run_json

# Tab names Herdr gives a tab nobody named: the program running in it.
UNNAMED_TABS = {"", "claude", "codex", "opencode", "shell", "sh", "bash", "zsh", "fish"}


def project_of(cwd):
    rc, out, _ = run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"], 5)
    if rc == 0 and out.strip():
        common = Path(out.strip())
        return (common.parent if common.name == ".git" else common).name
    return Path(cwd).name or cwd


def opencode_root(session_id):
    """Helper agents run in child sessions; answers go to the chat that started them."""
    current = session_id
    for _ in range(8):
        rc, data = run_json([OPENCODE, "api", "get", f"/api/session/{current}"], 10)
        parent = data.get("data", {}).get("parentID") if rc == 0 else None
        if not parent:
            break
        current = parent
    return current


def herdr_place():
    """Where in Herdr the asking chat is, so the person knows who is asking: the tab's name when
    they named it, and the chat's own title (agents such as Claude Code keep the terminal title
    to a summary of the chat). Empty outside Herdr."""
    place = {}
    pane = os.environ.get("HERDR_PANE_ID")
    in_herdr = os.environ.get("HERDR_ENV") == "1" or os.environ.get("HERDR_SOCKET_PATH")
    if not pane or not in_herdr or not available(HERDR):
        return place
    # Its own pane only ("pane current"): nag never looks up another pane, and never types into one.
    rc, data = run_json([HERDR, "pane", "current"], 3)
    info = data.get("result", {}).get("pane", {}) if rc == 0 else {}
    info = info if isinstance(info, dict) else {}
    title = one_line(info.get("terminal_title_stripped"), 80)
    if title:
        place["chat_title"] = title
    tab_id = os.environ.get("HERDR_TAB_ID") or info.get("tab_id")
    if tab_id:
        rc, data = run_json([HERDR, "tab", "get", str(tab_id)], 3)
        tab = data.get("result", {}).get("tab", {}) if rc == 0 else {}
        label = one_line(tab.get("label") if isinstance(tab, dict) else "", 40)
        if not label.isdigit() and label.lower() not in UNNAMED_TABS:
            place["tab"] = label
    return place


def own_socket(path):
    """Is path a Unix socket owned by this user (never through a symlink)?"""
    try:
        info = os.lstat(path)
    except (OSError, TypeError, ValueError):
        return False
    return os.path.isabs(path) and stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid()


def detect_source():
    """Identify the asking chat by its tool's own ID: OpenCode root session, Claude session, Codex thread."""
    source = {"agent": "unknown", "session_key": None, "opencode_session": None, "claude_socket": None}
    session = os.environ.get("OPENCODE_SESSION_ID")
    if session:
        root = opencode_root(session)
        source.update(agent="opencode", session_key=f"opencode:{root}", opencode_session=root)
        return source
    claude = os.environ.get("CLAUDE_CODE_SESSION_ID") if os.environ.get("CLAUDECODE") == "1" else None
    if claude:
        # The same ID its hooks get as session_id. A helper's tools carry the ID of the chat that
        # started it, so a helper's nag belongs to that chat. Its inbox socket (Claude Code's
        # cross-session messaging) carries the wake-up; it is never an identity.
        inbox = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET")
        source.update(agent="claude", session_key=f"claude:{claude}",
                      claude_socket=inbox if own_socket(inbox) else None)
        return source
    thread = os.environ.get("CODEX_THREAD_ID")
    if thread:
        source.update(agent="codex", session_key=f"codex:{thread}")
    elif os.environ.get("CLAUDECODE") == "1":
        source["agent"] = "claude"
    return source


def in_turn(source):
    """Is the chat told inside its own turn by the nag hook (Claude and Codex)?"""
    return str((source or {}).get("session_key") or "").startswith(("claude:", "codex:"))
