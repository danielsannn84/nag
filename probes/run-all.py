#!/usr/bin/env python3
"""Run every nag probe, each in throwaway state, and record which tool versions passed.

Each probe proves part of how nag reaches each tool's chats (which chat asked, a busy chat, an idle
chat) against the installed tool, with real `claude -p`, `codex exec` or a private `opencode serve`.
Run this after any Claude Code, Codex or OpenCode upgrade. The Claude and Codex probes start real
model sessions on your account; the OpenCode probe uses a local stub model. The record below lets a
version check warn when a tool's installed version differs from the one its probes last passed on.

Safety: every probe runs with its own scratch folder (PROBE_SCRATCH), a scratch NAG_HOME and
NAG_CONFIG, notifications to /bin/true and herdr to /bin/false, so your real nag data, phone
notifications and terminal panes are never touched. Probes run one at a time. Probe exit codes:
0 pass, 1 fail, 2 inconclusive (rerun once).

Usage (from the repo root): python3 probes/run-all.py [--tool claude|codex|opencode ...] [--keep]
State: ~/.local/state/nag-probes/last-pass.json ({tool: {version, passed_at, probes}}).
Logs:  ~/.local/state/nag-probes/last-run/ (replaced each run; kept so a failure can be read).
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

HOME = Path(os.environ.get("HOME_DIR") or Path.home())
PROBES_DIR = Path(os.environ.get("NAG_PROBES_DIR") or Path(__file__).resolve().parent)
STATE_DIR = HOME / ".local/state/nag-probes"
BINS = {"claude": HOME / ".local/bin/claude", "codex": HOME / ".local/bin/codex",
        "opencode": HOME / ".opencode/bin/opencode"}
# Which probes prove each tool's row. Order: identity and busy first, then idle.
MANIFEST = {
    "claude": ["claude-pending-hook-probe.sh", "claude-stop-hook-probe.py", "claude-stop-reminder-probe.py",
               "claude-inbox-wake-probe.py"],
    "codex": ["codex-pending-hook-probe.sh", "codex-stop-hook-probe.py", "codex-queue-wake-probe.py"],
    "opencode": ["opencode-nag-probe.py"],
}
if os.environ.get("NAG_PROBES_MANIFEST"):  # tests only
    MANIFEST = json.loads(os.environ["NAG_PROBES_MANIFEST"])
PROBE_LIMIT = 600


def version_of(tool):
    """The first line of `<tool> --version`, exactly as a version check reads it."""
    try:
        out = subprocess.run([str(BINS[tool]), "--version"], capture_output=True, text=True, timeout=30,
                             check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.splitlines()[0].strip() if out.strip() else None


def run_probe(path, scratch, log):
    scratch.mkdir(parents=True)
    env = {**os.environ, "PROBE_SCRATCH": str(scratch), "NAG_HOME": str(scratch / "nag-home-safety-net"),
           "NAG_CONFIG": str(scratch / "nag-config-safety-net.toml"),
           "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false", "NAG_CODEX_BIN": "/bin/false"}
    command = ["bash", str(path)] if path.suffix == ".sh" else [sys.executable, str(path)]
    with open(log, "w") as out:
        try:
            return subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, env=env, cwd=scratch,
                                  stdin=subprocess.DEVNULL, timeout=PROBE_LIMIT, check=False).returncode
        except subprocess.TimeoutExpired:
            out.write(f"\nrun-all: timed out after {PROBE_LIMIT}s\n")
            return 1


def load_state():
    try:
        state = json.loads((STATE_DIR / "last-pass.json").read_text())
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_DIR / ".last-pass.json.tmp"
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    tmp.replace(STATE_DIR / "last-pass.json")


def main():
    sys.stdout.reconfigure(line_buffering=True)  # each line as it happens, even into a log
    parser = argparse.ArgumentParser(description="Run the nag probes and record passing tool versions.")
    parser.add_argument("--tool", action="append", choices=sorted(MANIFEST))
    parser.add_argument("--keep", action="store_true", help="keep each probe's scratch folder")
    args = parser.parse_args()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    logs = STATE_DIR / "last-run"
    shutil.rmtree(logs, ignore_errors=True)
    logs.mkdir()
    scratch_root = Path(tempfile.mkdtemp(prefix="nag-probes-"))
    state, all_ok = load_state(), True
    try:
        for tool in args.tool or list(MANIFEST):
            if not BINS[tool].exists():
                print(f"{tool}: not installed, skipped")
                continue
            version = version_of(tool)
            failed = []
            for name in MANIFEST[tool]:
                for attempt in (1, 2):
                    code = run_probe(PROBES_DIR / name, scratch_root / tool / f"{name}.{attempt}",
                                     logs / f"{tool}-{name}.{attempt}.log")
                    if code != 2:
                        break
                print(f"  {tool} {name}: " + {0: "passed", 2: "inconclusive twice"}.get(code, f"failed ({code})")
                      + (" (on the rerun)" if attempt == 2 and code == 0 else ""))
                if code != 0:
                    failed.append(name)
            if failed or not version:
                all_ok = False
                why = ", ".join(failed) if failed else "could not read its version"
                print(f"{tool}: FAILED ({why}); logs in {logs}. Its last passing record is unchanged.")
                continue
            state[tool] = {"version": version, "passed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "probes": MANIFEST[tool]}
            save_state(state)
            print(f"{tool}: all probes passed on {version}")
    finally:
        if args.keep:
            print(f"scratch kept: {scratch_root}")
        else:
            shutil.rmtree(scratch_root, ignore_errors=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
