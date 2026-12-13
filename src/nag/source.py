"""Who is asking: the chat that ran `nag add`, by its own tool's ID."""

import os
import stat
from pathlib import Path

from .config import OPENCODE
from .util import run, run_json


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
