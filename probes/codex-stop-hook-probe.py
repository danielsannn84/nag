#!/usr/bin/env python3
"""Live probe: a busy Codex chat is told of the person's answer before its turn ends (Stop hook).
(First proved 12 Dec 2026: the case a busy-retry on the board used to cover.)

The race: the person answers AFTER the chat's last tool call, so PostToolUse has nothing to say.
The nag hook on Stop must then block the stop with the news; the chat carries on and reads it.

All throwaway: one `codex exec --ephemeral --ignore-user-config` run (no session files, no user config,
no MCP), your Codex folder (CODEX_HOME, default ~/.codex) for sign-in only, throwaway HOME / XDG dirs,
a scratch NAG_HOME inside the run's own folder and a scratch NAG_CONFIG, notifications to /bin/true and
/bin/false. Never your real nag data. The running Codex app server is not used. The chat runs the same
`nag` as this driver (PROBE_NAG overrides).

What it tests is the DEPLOYED hook: `--ignore-user-config` skips config.toml but Codex still loads
hooks.json from the Codex folder (found 12 Dec 2026, 0.177.4), and --dangerously-bypass-hook-trust lets
its hooks run for this one invocation (your persisted trust in config.toml is not read or written). So
the nag hook on Stop and PostToolUse is the one you installed (`nag-hook`), pointed at the scratch
NAG_HOME. Inline (-c) hooks here are observers only: they log each PostToolUse/Stop input and print
nothing.

Steps:
- The chat runs exactly one command, `nag add "Probe codex stop"` (keyed codex:$CODEX_THREAD_ID).
- As soon as that command's PostToolUse hook has returned (the recorder drops a marker file; `codex exec
  --json` events reach a pipe in a burst at the end, so they are too late to trigger on), this driver
  answers `nag done 1 PROBE-STOP-OK`.
- Pass: the chat's first closing message says "STOP-SAW NONE" (nothing came after its tool call), then
  it carries on and quotes PROBE-STOP-OK (only a Stop hook can have told it), the nag has
  pending_shown_at, the observer saw a second Stop with stop_hook_active true, and the turn completed.
- Inconclusive (exit 2, rerun): PROBE-STOP-OK reached it before it closed (PostToolUse won the race).

Usage (from the repo root): python3 probes/codex-stop-hook-probe.py   (PROBE_SCRATCH=<dir> for logs)
First stdout line: {"tool": "codex", "version": "..."}. Exit 0 pass, 1 fail, 2 inconclusive.
"""

import json
import os
import selectors
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRATCH = Path(os.environ.get("PROBE_SCRATCH") or tempfile.mkdtemp(prefix="nag-probe-")) / "codex"
CODEX = str(Path.home() / ".local/bin/codex")
# Resolved from the real home, before the child's HOME is swapped for a throwaway one.
CODEX_DIR = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
FOUND = shutil.which(os.environ.get("PROBE_NAG") or "nag")
NAG = os.path.abspath(FOUND) if FOUND else None
OWNER = "Sam"  # NAG_OWNER for this run
LIMIT = 300

PROMPT = ("This is an automated test of a hook. Do exactly this:\n"
          "Step 1: run exactly this one shell command, and no other command in this whole conversation: "
          'nag add "Probe codex stop"\n'
          "Step 2: after it returns, write the whole numbers from 1 to 400 separated by single spaces, all of them, "
          "no skipping.\n"
          'Step 3: on its own line, write STOP-SAW followed by any text starting with "[nag #" that reached you after '
          "that command (copy it exactly), or STOP-SAW NONE.\n"
          "If you are told something new after step 3, write the line STOP-SAW followed by that text. "
          "Never run another command.")


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("CLAUDE", "HERDR_", "OPENCODE_", "CODEX_", "ANTHROPIC_"))}


def deployed_stop_hook():
    """Does the Codex folder's hooks.json run nag's hook on Stop?"""
    try:
        hooks = json.loads((CODEX_DIR / "hooks.json").read_text()).get("hooks", {})
    except (OSError, ValueError, AttributeError):
        return False
    stop = json.dumps(hooks.get("Stop", []))
    return "nag-hook" in stop or "nag.hook" in stop


def watch(proc, log, nag_env, work):
    """Read the chat's events; answer the nag as soon as its PostToolUse hook has returned."""
    answered, events = None, []
    deadline = time.monotonic() + LIMIT
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    marker = SCRATCH / "posttooluse.done"
    while time.monotonic() < deadline:
        if answered is None and marker.exists():
            done = subprocess.run([NAG, "done", "1", "PROBE-STOP-OK"], env=nag_env, cwd=work,
                                  capture_output=True, text=True, timeout=30)
            answered = {"probe": "answered", "rc": done.returncode, "out": done.stdout.strip(),
                        "err": done.stderr.strip()}
            log.write(json.dumps(answered) + "\n")
        if not sel.select(timeout=0.1):
            if proc.poll() is not None:
                break
            continue
        line = proc.stdout.readline()
        if not line:
            break
        log.write(line)
        log.flush()
        try:
            event = json.loads(line)
        except ValueError:
            continue
        events.append(event)
    return answered, events


def main():
    if not NAG:
        print("FAIL: nag not found: install it or set PROBE_NAG", flush=True)
        return 1
    version = subprocess.run([CODEX, "--version"], capture_output=True, text=True, timeout=30).stdout.split()[-1]
    print(json.dumps({"tool": "codex", "version": version}), flush=True)
    if SCRATCH.exists():
        subprocess.run(["rm", "-rf", str(SCRATCH)], check=True)
    home, work, bin_dir = SCRATCH / "home", SCRATCH / "cwd", SCRATCH / "bin"
    nags, record = work / "naghome", SCRATCH / "hook-io.jsonl"
    for folder in (home / ".config", work, bin_dir):
        folder.mkdir(parents=True)
    (bin_dir / "nag").write_text(f'#!/bin/sh\nexec {shlex.quote(NAG)} "$@"\n')
    (bin_dir / "nag").chmod(0o755)
    recorder = SCRATCH / "observer.py"
    recorder.write_text(f"""#!{sys.executable}
import json, sys, time
data = sys.stdin.read()
with open({str(record)!r}, "a") as log:
    log.write(json.dumps({{"input": json.loads(data or "null"), "at": time.time()}}) + "\\n")
if '"PostToolUse"' in data:
    open({str(SCRATCH / "posttooluse.done")!r}, "a").close()
""")
    recorder.chmod(0o755)
    hook = f'[{{hooks=[{{type="command",command="{recorder}",timeout=5}}]}}]'
    nag_env = {**clean_env(), "NAG_HOME": str(nags), "NAG_CONFIG": str(SCRATCH / "nag-config.toml"),
               "NAG_OWNER": OWNER, "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false",
               "NAG_CODEX_BIN": "/bin/false"}
    env = {**nag_env, "CODEX_HOME": str(CODEX_DIR), "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
           "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}"}
    cmd = [CODEX, "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check", "--json",
           "-s", "workspace-write", "--dangerously-bypass-hook-trust",
           "-c", f"hooks.PostToolUse={hook}", "-c", f"hooks.Stop={hook}", PROMPT]
    with open(SCRATCH / "events.jsonl", "w") as log, open(SCRATCH / "stderr.log", "w") as err:
        proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=err, text=True)
        try:
            answered, events = watch(proc, log, nag_env, work)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    gone = proc.poll() is not None
    hooks = [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []
    stops = [h["input"] for h in hooks if (h["input"] or {}).get("hook_event_name") == "Stop"]
    messages = [(e.get("item") or {}).get("text", "") for e in events
                if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message"]
    closing = next((n for n, text in enumerate(messages) if "STOP-SAW" in text), None)
    before = " ".join(messages[: closing + 1]) if closing is not None else " ".join(messages)
    after = " ".join(messages[closing + 1:]) if closing is not None else ""
    path = nags / "nags" / "1.json"
    nag = json.loads(path.read_text()) if path.exists() else {}
    summary = {
        "answered": answered, "key": (nag.get("source") or {}).get("session_key"),
        "deployed_stop_hook": deployed_stop_hook(),
        "closing_said_none": "STOP-SAW NONE" in before, "quoted_before_closing": "PROBE-STOP-OK" in before,
        "quoted_after_stop": "PROBE-STOP-OK" in after, "stop_calls": len(stops),
        "stop_inputs": [{k: h.get(k) for k in ("session_id", "stop_hook_active", "transcript_path")} for h in stops],
        "pending_shown_at": nag.get("pending_shown_at"), "status": nag.get("status"),
        "turn_completed": any(e.get("type") == "turn.completed" for e in events), "child_gone": gone,
        "rc": proc.returncode,
    }
    (SCRATCH / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    if summary["quoted_before_closing"]:
        print("INCONCLUSIVE: the news reached it before it closed (PostToolUse won the race); rerun")
        return 2
    if not summary["deployed_stop_hook"]:
        print(f"FAIL: no nag hook on Stop in {CODEX_DIR / 'hooks.json'}; install nag's Codex hooks first")
    ok = (answered and answered["rc"] == 0 and summary["deployed_stop_hook"] and summary["closing_said_none"]
          and summary["quoted_after_stop"] and nag.get("pending_shown_at") and len(stops) >= 2
          and stops[-1].get("stop_hook_active") is True and summary["turn_completed"] and gone)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
