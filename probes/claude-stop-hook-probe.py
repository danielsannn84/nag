#!/usr/bin/env python3
"""Live probe: a busy Claude chat is told of the person's answer before its turn ends (Stop hook).
(First proved 12 Dec 2026: the case a busy-retry on the board used to cover.)

The race: the person answers AFTER the chat's last tool call, so PostToolUse has nothing to say.
The nag hook on Stop must then block the stop with the news; the chat carries on and reads it.

All throwaway: one `claude -p` run with your Claude config folder (CLAUDE_CONFIG_DIR, default
~/.claude) for sign-in and for its settings.json, so this proves the nag hook installed there
(`nag-hook` on Stop and PostToolUse); throwaway HOME / XDG dirs, a scratch NAG_HOME and NAG_CONFIG,
--no-session-persistence, --strict-mcp-config, every CLAUDE_CODE_* / CLAUDECODE / HERDR_* / OPENCODE_* /
CODEX_* variable removed, notifications to /bin/true and /bin/false. Never your real nag data.
The chat runs the same `nag` as this driver (PROBE_NAG overrides).

Steps:
- Seed one OPEN nag keyed session_key "claude:<sid>" and start the chat with --session-id <sid>.
- The chat runs exactly one command (`nag show 1`), then writes a long answer.
- As soon as this driver sees that command's tool_result, it answers: `nag done 1 PROBE-STOP-OK`
  (plain env, not as a Claude chat).
- Pass: a Stop hook blocks with "[nag #1 answered]", the model quotes PROBE-STOP-OK, the nag has
  pending_shown_at, and the next Stop (no news) lets the turn end.
- Inconclusive (exit 2, rerun): the PostToolUse hook already carried the news (race lost).

Usage (from the repo root): python3 probes/claude-stop-hook-probe.py   (PROBE_SCRATCH=<dir> for logs)
First stdout line: {"tool": "claude", "version": "..."}. Exit 0 pass, 1 fail, 2 inconclusive.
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
import uuid
from pathlib import Path

SCRATCH = Path(os.environ.get("PROBE_SCRATCH") or tempfile.mkdtemp(prefix="nag-probe-")) / "claude"
CLAUDE = str(Path.home() / ".local/bin/claude")
# Resolved from the real home, before the child's HOME is swapped for a throwaway one.
CLAUDE_CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
FOUND = shutil.which(os.environ.get("PROBE_NAG") or "nag")
NAG = os.path.abspath(FOUND) if FOUND else None
OWNER = "Sam"  # NAG_OWNER for this run
LIMIT = 300


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("CLAUDE_CODE_", "HERDR_", "OPENCODE_", "CODEX_", "ANTHROPIC_"))
            and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT")}


def seed(nags, sid):
    folder = nags / "nags"
    folder.mkdir(parents=True)
    item = {"id": 1, "created_at": "2026-12-12T22:00:00Z", "project": "probe", "cwd": "/", "kind": "do",
            "approve_phrase": None, "title": "Probe stop nag", "why": None, "steps": None, "detail": None,
            "status": "open", "outcome": None, "reply": None, "answered_at": None, "closed_at": None,
            "source": {"agent": "claude", "session_key": f"claude:{sid}", "opencode_session": None,
                       "herdr_pane_id": None, "herdr_terminal_id": None},
            "wake_msg_id": "msg_probestop1", "wake": {"attempted_at": None, "result": None}}
    (folder / "1.json").write_text(json.dumps(item, indent=2))
    (nags / "next-id").write_text("2")


PROMPT = ("This is an automated test of a hook. Do exactly this:\n"
          "Step 1: run exactly this one shell command and no other command in this whole conversation: nag show 1\n"
          "Step 2: after it returns, write the whole numbers from 1 to 400 separated by single spaces, all of them, "
          "no skipping.\n"
          'Step 3: on its own line, write STOP-SAW followed by any text starting with "[nag #" that reached you after '
          "that command (copy it exactly), or STOP-SAW NONE.\n"
          "If you are told something new after step 3, write the line STOP-SAW followed by that text. "
          "Never run another command.")


def watch(proc, log, nag_env, work):
    """Read the chat's events; answer the nag as soon as its one tool call has returned."""
    answered_at, events = None, []
    deadline = time.monotonic() + LIMIT
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    while time.monotonic() < deadline:
        if not sel.select(timeout=1):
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
        if answered_at is None and event.get("type") == "user" and "tool_result" in line:
            done = subprocess.run([NAG, "done", "1", "PROBE-STOP-OK"], env=nag_env, cwd=work,
                                  capture_output=True, text=True, timeout=30)
            answered_at = len(events)
            events.append({"probe": "answered", "rc": done.returncode, "out": done.stdout.strip()})
            log.write(json.dumps(events[-1]) + "\n")
    return answered_at, events


def main():
    if not NAG:
        print("FAIL: nag not found: install it or set PROBE_NAG", flush=True)
        return 1
    version = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True, timeout=30).stdout.split()[0]
    print(json.dumps({"tool": "claude", "version": version}), flush=True)
    if SCRATCH.exists():
        subprocess.run(["rm", "-rf", str(SCRATCH)], check=True)
    home, nags, work, bin_dir = SCRATCH / "home", SCRATCH / "naghome", SCRATCH / "cwd", SCRATCH / "bin"
    for folder in (home / ".config", work, bin_dir):
        folder.mkdir(parents=True)
    (bin_dir / "nag").write_text(f'#!/bin/sh\nexec {shlex.quote(NAG)} "$@"\n')
    (bin_dir / "nag").chmod(0o755)
    sid = str(uuid.uuid4())
    seed(nags, sid)
    nag_env = {**clean_env(), "NAG_HOME": str(nags), "NAG_CONFIG": str(SCRATCH / "nag-config.toml"),
               "NAG_OWNER": OWNER, "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false",
               "NAG_CODEX_BIN": "/bin/false"}
    env = {**nag_env, "CLAUDE_CONFIG_DIR": CLAUDE_CONFIG, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
           "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}"}
    cmd = [CLAUDE, "-p", PROMPT, "--session-id", sid, "--no-session-persistence", "--strict-mcp-config",
           "--allowedTools", "Bash(nag:*)", "--output-format", "stream-json", "--verbose", "--include-hook-events"]
    with open(SCRATCH / "events.jsonl", "w") as log, open(SCRATCH / "stderr.log", "w") as err:
        proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=err, text=True)
        try:
            answered_at, events = watch(proc, log, nag_env, work)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    gone = proc.poll() is not None

    def hook_events(name):
        return [e for e in events if e.get("type") == "system" and str(e.get("subtype", "")).startswith("hook")
                and e.get("hook_event") == name]
    post = [e for e in hook_events("PostToolUse") if "[nag #1" in json.dumps(e)]
    stops = [e for e in hook_events("Stop") if e.get("subtype") == "hook_response"]
    blocked = [e for e in stops if "[nag #1 answered]" in json.dumps(e) and "block" in json.dumps(e)]
    texts = " ".join(c.get("text", "") for e in events if e.get("type") == "assistant"
                     for c in e.get("message", {}).get("content", []) if isinstance(c, dict))
    record = json.loads((nags / "nags" / "1.json").read_text())
    result = [e for e in events if e.get("type") == "result"]
    summary = {
        "session": sid, "answered_after_tool_result": answered_at is not None,
        "posttooluse_carried_news": bool(post), "stop_hook_responses": len(stops),
        "stop_blocked_with_news": bool(blocked), "model_quoted": "PROBE-STOP-OK" in texts,
        "pending_shown_at": record.get("pending_shown_at"), "status": record.get("status"),
        "turn_ended": bool(result), "result_subtype": result[-1].get("subtype") if result else None,
        "num_turns": result[-1].get("num_turns") if result else None, "child_gone": gone,
        "stop_outputs": [e.get("output") or e.get("stdout") for e in stops],
    }
    (SCRATCH / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    if post:
        print("INCONCLUSIVE: PostToolUse already carried the news (race lost); rerun")
        return 2
    ok = (answered_at is not None and blocked and summary["model_quoted"] and record.get("pending_shown_at")
          and len(stops) >= 2 and bool(result) and gone)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
