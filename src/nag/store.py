"""Storage: one JSON file per nag, changed only under one lock."""

import contextlib
import fcntl
import json
import os

from .config import HOME, NAGS


@contextlib.contextmanager
def locked():
    HOME.mkdir(parents=True, exist_ok=True)
    with open(HOME / ".lock", "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            NAGS.mkdir(exist_ok=True)
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def save(item):
    tmp = NAGS / f".{item['id']}.{os.getpid()}.tmp"
    with open(tmp, "w") as handle:
        json.dump(item, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, NAGS / f"{item['id']}.json")


def load(nag_id):
    try:
        return json.loads((NAGS / f"{int(nag_id)}.json").read_text())
    except (OSError, ValueError):
        return None


def all_nags():
    found = []
    for path in NAGS.glob("*.json"):
        with contextlib.suppress(OSError, ValueError):
            found.append(json.loads(path.read_text()))
    return sorted(found, key=lambda item: item.get("id", 0))


def waiting_count():
    return sum(1 for item in all_nags() if item["status"] == "open")


def next_id():
    """Call under the lock."""
    counter = HOME / "next-id"
    try:
        number = int(counter.read_text().strip())
    except (OSError, ValueError):
        number = max([item.get("id", 0) for item in all_nags()] + [0]) + 1
    counter.write_text(str(number + 1))
    return number


def update(nag_id, change):
    """Apply change(item) under the lock. change returns an error string or None."""
    with locked():
        item = load(nag_id)
        if item is None:
            return None, f"there is no nag #{nag_id}"
        error = change(item)
        if error:
            return item, error
        save(item)
        return item, None
