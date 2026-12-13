"""Small helpers: time, one-line text and running other programs."""

import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime


def now_iso():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds_since(iso):
    then = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds()


def age(iso):
    try:
        secs = int(seconds_since(iso))
    except (TypeError, ValueError):
        return "?"
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if secs >= size:
            return f"{secs // size}{unit}"
    return f"{secs}s"


def one_line(text, limit):
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().strip("\"'.!").lower()


def available(binary):
    return bool(shutil.which(binary)) or (os.path.isabs(binary) and os.access(binary, os.X_OK))


def run(cmd, timeout):
    """Run a command; never raises. Returns (rc, stdout, stderr)."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              check=False)
        return done.returncode, done.stdout, done.stderr
    except FileNotFoundError:
        return 127, "", f"{cmd[0]} not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as exc:
        return 126, "", str(exc)


def run_json(cmd, timeout=5):
    rc, out, err = run(cmd, timeout)
    try:
        data = json.loads(out or err or "null")
    except json.JSONDecodeError:
        data = None
    return rc, data if isinstance(data, dict) else {}
