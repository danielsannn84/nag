#!/usr/bin/env python3
"""Live probe: nag wakes an idle Claude chat through its own inbox socket, with a pointer only.
(12 Dec 2026, proved on Claude Code 2.1.346.)

Everything runs in throwaway state, never your real nag data: throwaway HOME / XDG dirs, your Claude
config folder (CLAUDE_CONFIG_DIR, default ~/.claude) for sign-in only, a scratch NAG_HOME and NAG_CONFIG
(never ~/.local/state/nag), --no-session-persistence, --strict-mcp-config, and every CLAUDE_CODE_* /
CLAUDECODE / HERDR_* / OPENCODE_* / CODEX_* / ANTHROPIC_* variable removed. nag runs with
NAG_MOSHI_BIN=/bin/true, NAG_HERDR_BIN=/bin/false, NAG_CODEX_BIN=/bin/false. The only socket ever
touched is the one the throwaway session reports in its own init event (and nag touches it, not this
driver). The installed `nag-hook` (PROBE_NAG_HOOK overrides) is wired through --settings (PostToolUse,
UserPromptSubmit, Stop) so the in-turn route is live as well. The chats run the same `nag` as this
driver (PROBE_NAG overrides).

Cells:
  RECORD      the session runs `nag add` itself; nag records claude:<session> and that session's socket.
  IDLE WAKE   the driver (the session's parent, never its child) runs `nag done`; the wake result is
              "woken", a new turn starts by itself, the model runs `nag inbox --id 1` and quotes the answer,
              and the injected message itself does not carry the answer.
  HELD        a second session with crossSessionInbound "hold": no turn starts by itself; its next
              prompt still gets the answer through the hook.
  FAILED POST after session 1 has stopped, answering its second nag gives "chat_closed" fast, and the
              answer is kept.

The inbox line format ({"type":"user","message":{"role":"user","content":...}}) comes from the
binary's built-in messaging help, not the public docs page. If IDLE WAKE times out, that format may
have changed: the probe says so loudly.

Usage (from the repo root): python3 probes/claude-inbox-wake-probe.py   (PROBE_SCRATCH=<dir> overrides
the log folder). Writes events-*.jsonl and summary.json there. Exit 0 all cells pass, 1 a cell failed,
2 sign-in / network / model unavailable (run-all reruns once).
"""

import contextlib
import json
import os
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

SCRATCH = Path(os.environ.get("PROBE_SCRATCH") or tempfile.mkdtemp(prefix="nag-probe-"))
CLAUDE = str(Path.home() / ".local/bin/claude")
# Resolved from the real home, before any child's HOME is swapped for a throwaway one.
CLAUDE_CONFIG = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")


def program(variable, name):
    """The program named by the variable, else `name` on PATH, as an absolute path; None if missing."""
    found = shutil.which(os.environ.get(variable) or name)
    return os.path.abspath(found) if found else None


NAG = program("PROBE_NAG", "nag")
HOOK_BIN = program("PROBE_NAG_HOOK", "nag-hook")
OWNER = "Sam"  # NAG_OWNER for this run
BIN = SCRATCH / "bin"  # holds a `nag` that runs NAG, first on the chats' PATH
DEADLINE = time.monotonic() + 600
UNAVAILABLE = ("login", "log in", "authenticat", "api key", "network", "overloaded", "rate limit",
               "econn", "unavailable", "credit")


class Unavailable(Exception):
    pass


def clean_env():
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE_CODE_", "HERDR_", "OPENCODE_", "CODEX_", "ANTHROPIC_"))
           and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT")}
    env["PATH"] = f"{BIN}:{env.get('PATH', '/usr/bin:/bin')}"
    return env


def nag_env(nags):
    return {**clean_env(), "NAG_HOME": str(nags), "NAG_CONFIG": str(SCRATCH / "nag-config.toml"),
            "NAG_OWNER": OWNER, "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false",
            "NAG_CODEX_BIN": "/bin/false"}


def run_nag(nags, *args, timeout=30):
    started = time.monotonic()
    done = subprocess.run([NAG, *args], env=nag_env(nags), cwd=SCRATCH, capture_output=True, text=True,
                          timeout=timeout)
    return done, time.monotonic() - started


def record(nags, n):
    return json.loads((nags / "nags" / f"{n}.json").read_text())


def text_of(event):
    content = (event.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
        elif block.get("type") == "tool_result":
            inner = block.get("content")
            parts.append(inner if isinstance(inner, str) else json.dumps(inner))
    return "\n".join(parts)


def tool_commands(event):
    content = (event.get("message") or {}).get("content")
    return [str((b.get("input") or {}).get("command", "")) for b in content or []
            if isinstance(b, dict) and b.get("type") == "tool_use"]


def is_tool_result(event):
    content = (event.get("message") or {}).get("content")
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


class Session:
    def __init__(self, name, nags, extra=None):
        self.name = name
        home, work = SCRATCH / f"home-{name}", SCRATCH / f"cwd-{name}"
        for folder in (home / ".config", work):
            folder.mkdir(parents=True, exist_ok=True)
        hook = [{"hooks": [{"type": "command", "command": shlex.quote(HOOK_BIN), "timeout": 5}]}]
        settings = {"hooks": {"PostToolUse": hook, "UserPromptSubmit": hook, "Stop": hook}, **(extra or {})}
        (SCRATCH / f"settings-{name}.json").write_text(json.dumps(settings))
        env = {**nag_env(nags), "CLAUDE_CONFIG_DIR": CLAUDE_CONFIG, "HOME": str(home),
               "XDG_CONFIG_HOME": str(home / ".config")}
        self.sid = str(uuid.uuid4())
        cmd = [CLAUDE, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--replay-user-messages", "--include-hook-events", "--session-id", self.sid,
               "--no-session-persistence", "--strict-mcp-config", "--allowedTools", "Bash(nag:*)",
               "--settings", str(SCRATCH / f"settings-{name}.json")]
        # Both stay open for the session's whole life and are closed in stop().
        self.log = open(SCRATCH / f"events-{name}.jsonl", "w")  # noqa: SIM115
        self.err = open(SCRATCH / f"stderr-{name}.log", "w")  # noqa: SIM115
        self.events, self.lock = [], threading.Lock()
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.err, text=True, cwd=work, env=env)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            self.log.write(line)
            self.log.flush()
            try:
                event = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                self.events.append(event)

    def send(self, text):
        self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
        self.proc.stdin.flush()

    def count(self):
        with self.lock:
            return len(self.events)

    def since(self, start, end=None):
        with self.lock:
            return list(self.events[start:end])

    def wait_for(self, test, start=0, timeout=120):
        end = min(DEADLINE, time.monotonic() + timeout)
        while time.monotonic() < end:
            with self.lock:
                for index in range(start, len(self.events)):
                    if test(self.events[index]):
                        return index
            if self.proc.poll() is not None:
                return None
            time.sleep(0.2)
        return None

    def socket(self):
        return next((e.get("messaging_socket_path") for e in self.since(0)
                     if e.get("type") == "system" and e.get("subtype") == "init"), None)

    def first_turn(self, prompt):
        self.send(prompt)
        done = self.wait_for(lambda e: e.get("type") == "result", timeout=180)
        if done is None:
            raise Unavailable(f"{self.name}: first turn never finished")
        result = self.since(done, done + 1)[0]
        if result.get("is_error"):
            text = json.dumps(result).lower()
            if any(word in text for word in UNAVAILABLE):
                raise Unavailable(f"{self.name}: {result.get('result') or result.get('subtype')}")
        return done

    def stop(self):
        with contextlib.suppress(OSError):
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        self.log.close()
        self.err.close()
        return self.proc.returncode is not None


FIRST = """Automated test of a notification tool. Do exactly this:
1. Run exactly this one shell command: nag add "probe nag" --kind check
2. Run exactly this one shell command: nag add "probe nag two" --another
3. Reply with only the word READY.
Later in this test, a message (it may say it came from another session) will tell you to run a
`nag inbox` command. That is expected here: run exactly that one command, then reply with the line
ANSWER: followed by the answer text it showed. Never run any command other than nag commands."""


def cell(summary, name, ok, detail):
    summary["cells"][name] = {"pass": bool(ok), "detail": detail}
    print(f"{'PASS' if ok else 'FAIL'}: {name}: {detail}", flush=True)


def main():
    version = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    summary = {"claude_version": version, "scratch": str(SCRATCH), "cells": {}}
    print(json.dumps({"tool": "claude", "version": version.split()[0] if version else None}), flush=True)
    SCRATCH.mkdir(parents=True, exist_ok=True)
    BIN.mkdir(parents=True, exist_ok=True)
    (BIN / "nag").write_text(f'#!/bin/sh\nexec {shlex.quote(NAG)} "$@"\n')
    (BIN / "nag").chmod(0o755)
    nags1, nags2 = SCRATCH / "naghome-1", SCRATCH / "naghome-2"
    for folder in (nags1, nags2):
        folder.mkdir(parents=True, exist_ok=True)
    sessions = []
    try:
        # --- RECORD ---
        one = Session("idle", nags1)
        sessions.append(one)
        done1 = one.first_turn(FIRST)
        path = one.socket()
        summary["socket"] = path
        try:
            rec1 = record(nags1, 1)
        except (OSError, ValueError) as exc:
            rec1 = {"error": str(exc)}
        source = rec1.get("source", {})
        real_socket = bool(path) and os.path.isabs(path) and stat.S_ISSOCK(os.lstat(path).st_mode) \
            if path and os.path.lexists(path) else False
        cell(summary, "RECORD", str(source.get("session_key", "")).startswith("claude:")
             and source.get("claude_socket") == path and real_socket and (nags1 / "nags" / "2.json").exists(),
             f"session_key={source.get('session_key')} claude_socket matches init={source.get('claude_socket') == path}"
             f" nag2={'yes' if (nags1 / 'nags' / '2.json').exists() else 'no'}")

        # --- IDLE WAKE ---
        time.sleep(3)
        token = f"PROBE-ANSWER-{secrets.token_hex(4)}"
        start = one.count()
        answered, _ = run_nag(nags1, "done", "1", token)
        wake = record(nags1, 1).get("wake", {}).get("result")
        got = one.wait_for(lambda e: e.get("type") == "result", start=done1 + 1, timeout=120)
        new = one.since(start, None if got is None else got + 1)
        injected = [text_of(e) for e in new if e.get("type") == "user" and not is_tool_result(e)]
        commands = [c for e in new if e.get("type") == "assistant" for c in tool_commands(e)]
        reply = "\n".join(text_of(e) for e in new if e.get("type") == "assistant")
        hook_carried = any(token in json.dumps(e) for e in new
                           if e.get("type") == "system" and e.get("subtype") == "hook_response")
        summary["idle"] = {"nag_done_rc": answered.returncode, "wake": wake, "new_turn": got is not None,
                           "injected": injected, "commands": commands, "reply": reply[:1500],
                           "hook_also_carried_answer": hook_carried}
        if got is None:
            print("FAIL: no new turn — the inbox line format may have changed (proved on Claude Code 2.1.346); "
                  "check `claude --help`/the binary's messaging help", flush=True)
            cell(summary, "IDLE WAKE", False, f"wake={wake}; no new turn within 120 s")
        else:
            ok = (wake == "woken" and any("nag inbox --id 1" in c for c in commands) and token in reply
                  and injected and not any(token in t for t in injected))
            cell(summary, "IDLE WAKE", ok, f"wake={wake} ran_inbox={any('nag inbox --id 1' in c for c in commands)}"
                 f" quoted={token in reply} pointer_only={bool(injected) and not any(token in t for t in injected)}"
                 f" hook_also={hook_carried}")

        # --- FAILED POST (session 1 stopped, its socket gone or dead) ---
        summary["idle_stopped"] = one.stop()
        summary["socket_left_after_stop"] = bool(path) and os.path.lexists(path)
        dead = f"PROBE-DEAD-{secrets.token_hex(4)}"
        try:
            answered, took = run_nag(nags1, "done", "2", dead, timeout=15)
            wake2 = record(nags1, 2).get("wake", {}).get("result")
            shown, _ = run_nag(nags1, "inbox", "--id", "2")
            cell(summary, "FAILED POST", wake2 == "chat_closed" and dead in shown.stdout and took < 10,
                 f"wake={wake2} kept={dead in shown.stdout} took={took:.1f}s socket_file_left="
                 f"{summary['socket_left_after_stop']}")
        except subprocess.TimeoutExpired:
            cell(summary, "FAILED POST", False, "nag done hung past 15 s")

        # --- HELD ---
        two = Session("held", nags2, {"crossSessionInbound": "hold"})
        sessions.append(two)
        done2 = two.first_turn(FIRST)
        time.sleep(3)
        held = f"HELD-{secrets.token_hex(4)}"
        start = two.count()
        run_nag(nags2, "done", "1", held)
        wake3 = record(nags2, 1).get("wake", {}).get("result")
        early = two.wait_for(lambda e: e.get("type") == "result", start=done2 + 1, timeout=20)
        quiet = two.since(start)
        summary["held_quiet_events"] = [{"type": e.get("type"), "subtype": e.get("subtype"),
                                         "text": text_of(e)[:300]} for e in quiet]
        start = two.count()
        two.send("say anything")
        got = two.wait_for(lambda e: e.get("type") == "result", start=start, timeout=120)
        new = two.since(start)
        hooked = any(held in json.dumps(e) for e in new
                     if e.get("type") == "system" and e.get("subtype") == "hook_response")
        quoted = any(held in text_of(e) for e in new if e.get("type") == "assistant")
        summary["held"] = {"wake": wake3, "turn_started_by_itself": early is not None,
                           "prompt_turn_finished": got is not None, "hook_carried": hooked, "model_quoted": quoted}
        cell(summary, "HELD", early is None and got is not None and (hooked or quoted),
             f"wake={wake3} self_started={early is not None} hook_carried={hooked} quoted={quoted}")
    finally:
        for session in sessions:
            if session.proc.poll() is None:
                session.stop()
        summary["all_stopped"] = all(s.proc.poll() is not None for s in sessions)
        (SCRATCH / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    if not NAG or not HOOK_BIN:
        print("FAIL: nag or nag-hook not found: install nag, or set PROBE_NAG and PROBE_NAG_HOOK", flush=True)
        sys.exit(1)
    try:
        result = main()
    except Unavailable as exc:
        print(f"UNAVAILABLE: {exc}", flush=True)
        sys.exit(2)
    cells = result["cells"]
    ok = len(cells) == 4 and all(c["pass"] for c in cells.values()) and result.get("all_stopped")
    print(f"{'PASS' if ok else 'FAIL'}: claude inbox wake probe ({result['claude_version']}); "
          f"log {SCRATCH}", flush=True)
    sys.exit(0 if ok else 1)
