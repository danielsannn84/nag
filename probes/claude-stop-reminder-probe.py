#!/usr/bin/env python3
"""Live probe: in Claude Code the nag reminder carries the turn on without reading as a problem.
(First proved 14 Dec 2026 on Claude Code 2.1.346.)

The reminder (remind.py) answers Claude Code's Stop with hookSpecificOutput.additionalContext, which
Claude Code shows as "Stop hook says: ..." rather than "Stop hook reported a problem". This checks
that the turn really continues, that the agent reads the reminder, and that it comes only once.

All throwaway: one `claude -p` run with your Claude config folder (CLAUDE_CONFIG_DIR, default
~/.claude) for sign-in only: --setting-sources project from an empty folder, so your settings.json
and its hooks are not loaded, and --settings gives this run's own hooks. Throwaway HOME / XDG dirs,
a scratch NAG_HOME and NAG_CONFIG, --no-session-persistence, --strict-mcp-config, no tools, every
CLAUDE_CODE_* / CLAUDECODE / HERDR_* / OPENCODE_* / CODEX_* variable removed. Never your real nag data.
The hook is `nag-hook` (PROBE_NAG_HOOK overrides), run through a recorder that logs each input and
the names (not values) of the hook's CLAUDE* / CODEX* environment variables.

Steps:
- The chat's first reply asks Sam a question, so the reminder is due at its Stop.
- Pass: the first Stop's output is the additionalContext form (no decision), the chat carries on and
  copies the reminder's opening words after REMINDER-SAW, the next Stop has stop_hook_active true and
  says nothing, there are exactly two Stops, and the turn ends.

Usage (from the repo root): python3 probes/claude-stop-reminder-probe.py   (PROBE_SCRATCH=<dir> for logs)
First stdout line: {"tool": "claude", "version": "..."}. Exit 0 pass, 1 fail.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRATCH = Path(os.environ.get("PROBE_SCRATCH") or tempfile.mkdtemp(prefix="nag-probe-")) / "claude-reminder"
CLAUDE = str(Path.home() / ".local/bin/claude")
# Resolved from the real home, before the child's HOME is swapped for a throwaway one.
CLAUDE_CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
FOUND = shutil.which(os.environ.get("PROBE_NAG_HOOK") or "nag-hook")
HOOK = os.path.abspath(FOUND) if FOUND else None
OPENING = "[nag] Your last message seems to ask Sam"
LIMIT = 300

PROMPT = ("This is an automated test of a hook. Do exactly this:\n"
          "Step 1: reply with exactly this one line and nothing else: Shall I deploy it?\n"
          'Step 2: only if, after that, you are given any text starting with "[nag]", reply with one line: '
          "REMINDER-SAW followed by the first eight words of that text, copied exactly. "
          "Do not run any command and do not add anything else.")


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("CLAUDE_CODE_", "HERDR_", "OPENCODE_", "CODEX_", "ANTHROPIC_", "NAG_"))
            and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_PROJECT_DIR")}


def main():
    if not HOOK:
        print("FAIL: nag-hook not found: install nag or set PROBE_NAG_HOOK", flush=True)
        return 1
    version = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True, timeout=30).stdout.split()[0]
    print(json.dumps({"tool": "claude", "version": version}), flush=True)
    if SCRATCH.exists():
        shutil.rmtree(SCRATCH)
    home, nags, work = SCRATCH / "home", SCRATCH / "naghome", SCRATCH / "cwd"
    for folder in (home / ".config", nags, work):
        folder.mkdir(parents=True)
    record = SCRATCH / "hook-io.jsonl"
    recorder = SCRATCH / "recorder.py"
    recorder.write_text(f"""#!{sys.executable}
import json, os, subprocess, sys
data = sys.stdin.read()
out = subprocess.run([{HOOK!r}], input=data, capture_output=True, text=True).stdout
names = sorted(k for k in os.environ if k.startswith(("CLAUDE", "CODEX")))
with open({str(record)!r}, "a") as log:
    log.write(json.dumps({{"input": json.loads(data or "null"), "env_names": names, "output": out}}) + "\\n")
sys.stdout.write(out)
""")
    recorder.chmod(0o755)
    group = [{"hooks": [{"type": "command", "command": str(recorder), "timeout": 10}]}]
    settings = SCRATCH / "settings.json"
    settings.write_text(json.dumps({"hooks": {"UserPromptSubmit": group, "Stop": group}}))
    env = {**clean_env(), "NAG_HOME": str(nags), "NAG_CONFIG": str(SCRATCH / "nag-config.toml"),
           "NAG_OWNER": "Sam", "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false",
           "NAG_CODEX_BIN": "/bin/false", "CLAUDE_CONFIG_DIR": CLAUDE_CONFIG, "HOME": str(home),
           "XDG_CONFIG_HOME": str(home / ".config")}
    cmd = [CLAUDE, "-p", PROMPT, "--no-session-persistence", "--strict-mcp-config", "--tools", "",
           "--setting-sources", "project", "--settings", str(settings),
           "--output-format", "stream-json", "--verbose", "--include-hook-events"]
    with open(SCRATCH / "events.jsonl", "w") as log, open(SCRATCH / "stderr.log", "w") as err:
        try:
            subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=err,
                           timeout=LIMIT, check=False)
        except subprocess.TimeoutExpired:
            print("FAIL: timed out")
            return 1
    events = []
    for line in (SCRATCH / "events.jsonl").read_text().splitlines():
        with contextlib.suppress(ValueError):
            events.append(json.loads(line))
    calls = [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []
    stops = [c for c in calls if (c["input"] or {}).get("hook_event_name") == "Stop"]
    first = json.loads(stops[0]["output"]) if stops and stops[0]["output"].strip() else {}
    texts = [c.get("text", "") for e in events if e.get("type") == "assistant"
             for c in e.get("message", {}).get("content", []) if isinstance(c, dict) and c.get("type") == "text"]
    result = [e for e in events if e.get("type") == "result"]
    # Every line Claude Code streamed about the Stop hook, to see what it calls it.
    stop_lines = [e for e in events if "Stop" in json.dumps(e) and e.get("type") not in ("assistant", "user")]
    summary = {
        "stop_calls": len(stops),
        "first_stop_output": first,
        "first_stop_input_keys": sorted(stops[0]["input"] or {}) if stops else None,
        "hook_env_names": stops[0]["env_names"] if stops else None,
        "second_stop_active": stops[1]["input"].get("stop_hook_active") if len(stops) > 1 else None,
        "second_stop_output": stops[1]["output"] if len(stops) > 1 else None,
        "assistant_texts": texts,
        "turn_ended": bool(result), "result_subtype": result[-1].get("subtype") if result else None,
        "num_turns": result[-1].get("num_turns") if result else None,
        "stop_stream_lines": stop_lines,
    }
    (SCRATCH / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    gentle = first.get("hookSpecificOutput", {})
    ok = (len(stops) == 2 and "decision" not in first and gentle.get("hookEventName") == "Stop"
          and OPENING in gentle.get("additionalContext", "")
          and any("REMINDER-SAW" in t and OPENING in t for t in texts)
          and summary["second_stop_active"] is True and not summary["second_stop_output"].strip()
          and bool(result))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
