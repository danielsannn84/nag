#!/usr/bin/env python3
"""Live probe: an idle Codex chat is woken by nag through `codex queue --resume` and reads the answer
itself (proved live on Codex 0.177.4, 12 Dec 2026).

Why the real Codex daemon: sign-in lives in auth.json in your Codex folder (CODEX_HOME, default
~/.codex), which is never copied, so a throwaway CODEX_HOME cannot sign in; and nag's route is
`codex queue --thread … --resume` on the LOCAL daemon (no --remote), so only the running daemon proves
it. The daemon is never started, stopped or reconfigured.

Only a thread this probe creates is ever touched:
- One non-ephemeral `codex exec --ignore-user-config --skip-git-repo-check` run in a scratch folder makes
  the throwaway chat. Its only command is `nag add "probe codex queue" --kind check` against a scratch
  NAG_HOME inside that folder (its next-id is seeded far above any live nag, so a mistaken plain
  `nag inbox --id N` against your real nag store finds nothing and writes nothing). It is told to prefix
  every nag command with that NAG_HOME. Never your real nag data.
- The driver answers with `nag done N PROBE-QUEUE-<random>` (same scratch store; NAG_CODEX_BIN is the
  installed ~/.local/bin/codex, so nag itself runs `codex queue` for that thread id, read from the nag
  record and checked against the id the exec run reported). `nag` is the installed one (PROBE_NAG
  overrides).
- Pass: nag recorded `codex:<thread>`; wake.result is "woken"; the thread's rollout file shows a new turn
  with turn_trigger "queue" whose user message is the pointer without the token; the chat ran
  `nag inbox --id N` and its final message quotes the token.
- Afterwards the throwaway thread is removed with `codex delete <thread>`.

Usage (from the repo root): python3 probes/codex-queue-wake-probe.py   (PROBE_SCRATCH=<dir> for logs)
First stdout line: {"tool": "codex", "version": "..."}. Exit 0 pass, 1 fail, 2 sign-in/network/model
unavailable (the runner reruns once).
"""

import contextlib
import json
import os
import random
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRATCH = Path(os.environ.get("PROBE_SCRATCH") or tempfile.mkdtemp(prefix="nag-probe-")) / "codex-queue"
CODEX = str(Path.home() / ".local/bin/codex")
# Resolved from the real home, before the child's HOME is swapped for a throwaway one.
CODEX_DIR = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
FOUND = shutil.which(os.environ.get("PROBE_NAG") or "nag")
NAG = os.path.abspath(FOUND) if FOUND else None
SESSIONS = CODEX_DIR / "sessions"
UNAVAILABLE = ("login", "log in", "unauthorized", "401", "403", "network", "timed out", "overloaded",
               "rate limit", "usage limit", "stream disconnected", "econn")
WAIT = 240


def configured_model():
    """The model in your Codex config.toml. The throwaway chat is pinned to it because the queued turn
    runs in the daemon, which can be older than the CLI: on 12 Dec 2026 a 0.172.0 daemon rejected the
    0.177.4 CLI's built-in default model for a ChatGPT account."""
    import tomllib
    try:
        return tomllib.loads((CODEX_DIR / "config.toml").read_text()).get("model")
    except (OSError, ValueError):
        return None


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("CLAUDE", "HERDR_", "OPENCODE_", "CODEX_", "ANTHROPIC_"))}


def lines(path):
    out = []
    for raw in path.read_text().splitlines() if path.exists() else []:
        with contextlib.suppress(ValueError):
            out.append(json.loads(raw))
    return out


def queued_turn(rollout):
    """Events of the first turn started by the queue, and whether it has completed."""
    turn, events, complete = None, [], False
    for event in lines(rollout):
        payload = event.get("payload") or {}
        if turn is None:
            if payload.get("type") == "task_started" and \
                    (payload.get("turn_attribution") or {}).get("turn_trigger") == "queue":
                turn = payload.get("turn_id")
                events.append(event)
            continue
        events.append(event)
        if payload.get("type") == "task_complete" and payload.get("turn_id") == turn:
            complete = True
            break
    return events, complete


def main():
    if not NAG:
        print("FAIL: nag not found: install it or set PROBE_NAG", flush=True)
        return {"version": None}, 1
    version = subprocess.run([CODEX, "--version"], capture_output=True, text=True, timeout=30).stdout.split()[-1]
    print(json.dumps({"tool": "codex", "version": version}), flush=True)
    if SCRATCH.exists():
        subprocess.run(["rm", "-rf", str(SCRATCH)], check=True)
    home, work = SCRATCH / "home", SCRATCH / "cwd"
    nags = work / "naghome"
    for folder in (home / ".config", nags):
        folder.mkdir(parents=True)
    first = random.randint(7_000_000, 7_999_999)
    (nags / "next-id").write_text(f"{first}\n")
    token = f"PROBE-QUEUE-{secrets.token_hex(4)}"
    nag_env = {**clean_env(), "NAG_HOME": str(nags), "NAG_CONFIG": str(SCRATCH / "nag-config.toml"),
               "NAG_OWNER": "Sam", "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false",
               "NAG_CODEX_BIN": CODEX}
    prefix = f"NAG_HOME={shlex.quote(str(nags))} {shlex.quote(NAG)}"
    prompt = (f"This is an automated test. In this whole chat, run every nag command as `{prefix} …` "
              f"(that exact prefix), never plain `nag`. Now run exactly this one shell command and nothing else: "
              f"{prefix} add \"probe codex queue\" --kind check\nThen reply with the single word DONE. "
              f"If a later message tells you to run a nag command, run it with that prefix and then quote, "
              f"in your final reply, the line of its output that gives the answer.")
    exec_env = {**nag_env, "CODEX_HOME": str(CODEX_DIR), "HOME": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"), "NAG_CODEX_BIN": "/bin/false"}
    model = configured_model()
    cmd = [CODEX, "exec", "--ignore-user-config", "--skip-git-repo-check", "--json", "-s", "workspace-write",
           *(["-m", model] if model else []), prompt]
    summary = {"version": version, "scratch": str(SCRATCH), "token": token, "first_id": first, "model": model}
    thread, ok = None, False
    try:
        run = subprocess.run(cmd, cwd=work, env=exec_env, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=300)
        (SCRATCH / "exec-events.jsonl").write_text(run.stdout)
        (SCRATCH / "exec-stderr.log").write_text(run.stderr)
        events = [json.loads(x) for x in run.stdout.splitlines() if x.startswith("{")]
        thread = next((e.get("thread_id") for e in events if e.get("type") == "thread.started"), None)
        summary["exec_rc"], summary["thread"] = run.returncode, thread
        if run.returncode != 0 or not thread:
            text = (run.stderr + run.stdout).lower()
            if any(word in text for word in UNAVAILABLE):
                print("UNAVAILABLE: codex exec could not run the model", flush=True)
                return summary, 2
            print(f"FAIL: SETUP: codex exec rc={run.returncode} thread={thread}", flush=True)
            return summary, 1

        record_path = nags / "nags" / f"{first}.json"
        record = json.loads(record_path.read_text()) if record_path.exists() else {}
        key = (record.get("source") or {}).get("session_key")
        recorded = key == f"codex:{thread}"
        print(f"{'PASS' if recorded else 'FAIL'}: RECORD: nag #{first} session_key={key}", flush=True)
        if not recorded:
            return summary, 1

        rollouts = list(SESSIONS.glob(f"*/*/*/rollout-*-{thread}.jsonl"))
        summary["rollout"] = str(rollouts[0]) if rollouts else None
        if len(rollouts) != 1:
            print(f"FAIL: SETUP: expected one rollout file for {thread}, found {len(rollouts)}", flush=True)
            return summary, 1
        rollout = rollouts[0]

        # nag reads the thread id from its own record; it is this run's thread (checked above).
        done = subprocess.run([NAG, "done", str(first), token], env=nag_env, cwd=work, capture_output=True,
                              text=True, timeout=60)
        record = json.loads(record_path.read_text())
        wake = (record.get("wake") or {}).get("result")
        summary["nag_done"] = {"rc": done.returncode, "out": done.stdout.strip(), "wake": wake}
        print(f"{'PASS' if wake == 'woken' else 'FAIL'}: QUEUED: wake={wake}", flush=True)

        deadline = time.monotonic() + WAIT
        turn, complete = [], False
        while time.monotonic() < deadline:
            turn, complete = queued_turn(rollout)
            if complete:
                break
            time.sleep(2)
        if not turn:
            print("FAIL: IDLE WAKE: no queued turn — codex queue/--resume may have changed "
                  f"(proved on 0.177.4); see {rollout}", flush=True)
            return summary, 1
        payloads = [e.get("payload") or {} for e in turn]
        users = [json.dumps(p.get("content")) for p in payloads
                 if p.get("type") == "message" and p.get("role") == "user"]
        pointer = [u for u in users if f"nag #{first}" in u]
        calls = [json.dumps(p) for p in payloads if p.get("type") in ("function_call", "local_shell_call",
                                                                       "custom_tool_call", "exec_command_begin")]
        ran_inbox = any(f"inbox --id {first}" in c for c in calls)
        final = next((p.get("last_agent_message") or "" for p in payloads if p.get("type") == "task_complete"), "")
        error = next(((p.get("error") or {}).get("message") for p in payloads
                      if p.get("type") == "task_complete" and p.get("error")), None)
        summary["turn_error"] = error
        if error and any(word in error.lower() for word in UNAVAILABLE):
            print(f"UNAVAILABLE: queued turn: {error}", flush=True)
            return summary, 2
        if error:
            print(f"FAIL: IDLE WAKE: the queued turn started but failed: {error}", flush=True)
        summary["turn"] = {"complete": complete, "pointer": pointer, "calls": calls[:5], "final": final[:800]}
        pointer_only = bool(pointer) and not any(token in u for u in pointer)
        quoted = token in final
        ok = wake == "woken" and complete and pointer_only and ran_inbox and quoted
        print(f"{'PASS' if ok else 'FAIL'}: IDLE WAKE: turn_trigger=queue complete={complete} "
              f"pointer_only={pointer_only} ran_inbox={ran_inbox} quoted={quoted}", flush=True)
        return summary, 0 if ok else 1
    finally:
        if thread:
            gone = subprocess.run([CODEX, "delete", "--force", thread], env={**clean_env()}, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=60)
            left = list(SESSIONS.glob(f"*/*/*/rollout-*-{thread}.jsonl"))
            summary["cleanup"] = {"rc": gone.returncode, "out": (gone.stdout + gone.stderr).strip()[:300],
                                  "rollout_left": [str(p) for p in left]}
            print(f"CLEANUP: codex delete rc={gone.returncode} rollout_left={len(left)}", flush=True)
        (SCRATCH / "summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    result, code = main()
    print(f"{'PASS' if code == 0 else 'FAIL'}: codex queue wake probe ({result['version']}); log {SCRATCH}",
          flush=True)
    sys.exit(code)
