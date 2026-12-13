#!/usr/bin/env python3
"""Live proof of how nag reaches OpenCode chats (first proved 12 Dec 2026).

Proves, against the installed OpenCode, with real `nag` commands:
  * identity: a nag added from a helper (child) session is keyed to the root session;
  * busy: the person's ANSWER and REPLY, sent while the session is working, are queued by
    `opencode api post /api/session/<id>/synthetic` (delivery "queue"), are not seen by the
    model during the current work, and reach it once that work ends;
  * idle: an ANSWER and a REPLY sent to an idle session each start a new turn;
  * each message keeps nag's own msg_ ID, and arrives once.

Isolation (nothing of yours is touched, never your real nag data):
  * a private `opencode serve` on 127.0.0.1 with its own HOME and XDG folders (its own database,
    no stored credentials, no service registration of yours), a random password, models fetch off,
    Claude Code compatibility off;
  * its only model is a stub OpenAI-compatible endpoint run by this script on 127.0.0.1, so no
    provider credentials are needed and the probe decides when the session is busy;
  * nag (the installed `nag`; PROBE_NAG overrides) runs with a scratch NAG_HOME and NAG_CONFIG,
    NAG_MOSHI_BIN=/bin/true, NAG_HERDR_BIN=/bin/false, and an `opencode` wrapper that adds
    `--server <private url>`.
Both servers are children of this script and are stopped when it ends.

Usage (from the repo root): python3 probes/opencode-nag-probe.py [--keep]
(exit 0 = every cell proved; scratch kept with --keep)
"""

import json
import os
import pathlib
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OPENCODE = os.environ.get("PROBE_OPENCODE_BIN", str(pathlib.Path.home() / ".opencode/bin/opencode"))
NAG = shutil.which(os.environ.get("PROBE_NAG") or "nag")
DEADLINE = 60  # seconds for any single wait


# ---------- stub model: OpenAI-compatible chat completions ----------

class Stub:
    def __init__(self):
        self.requests = []          # [(index, text of every message)]
        self.lock = threading.Lock()
        self.hold = threading.Event()     # set: the next request is held open (the session is "working")
        self.release = threading.Event()
        self.held = threading.Event()     # set once a held request has started

    def record(self, body):
        text = json.dumps(body.get("messages", []))
        with self.lock:
            self.requests.append(text)
            return len(self.requests) - 1

    def seen(self, marker):
        with self.lock:
            return [i for i, text in enumerate(self.requests) if marker in text]


def make_handler(stub):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            self.send_json({"object": "list", "data": [{"id": "m", "object": "model"}]})

        def send_json(self, data):
            raw = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            index = stub.record(body)
            held = False
            if stub.hold.is_set():
                stub.hold.clear()
                held = True
            reply = f"STUB-OK {index}"
            if not body.get("stream"):
                return self.send_json({"id": f"c{index}", "object": "chat.completion", "created": 0, "model": "m",
                                       "choices": [{"index": 0, "message": {"role": "assistant", "content": reply},
                                                    "finish_reason": "stop"}],
                                       "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            def chunk(delta, finish=None, usage=None):
                data = {"id": f"c{index}", "object": "chat.completion.chunk", "created": 0, "model": "m",
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                if usage:
                    data["usage"] = usage
                self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())
                self.wfile.flush()
            chunk({"role": "assistant", "content": "STUB-"})
            if held:
                stub.held.set()
                stub.release.wait(DEADLINE)
            chunk({"content": f"OK {index}"})
            chunk({}, "stop", {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
    return Handler


# ---------- helpers ----------

def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(check, what, deadline=DEADLINE):
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


class Probe:
    def __init__(self, scratch):
        self.scratch = scratch
        self.results = []
        home = scratch / "home"
        self.work = scratch / "work"
        self.work.mkdir(parents=True)
        base = {k: v for k, v in os.environ.items()
                if not k.startswith(("OPENCODE", "CLAUDE", "HERDR", "CODEX", "NAG_", "ANTHROPIC", "OPENAI"))}
        self.password = secrets.token_hex(16)
        self.oc_env = {**base, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
                       "XDG_DATA_HOME": str(home / ".local/share"), "XDG_STATE_HOME": str(home / ".local/state"),
                       "XDG_CACHE_HOME": str(home / ".cache"), "OPENCODE_SERVER_PASSWORD": self.password,
                       "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1"}
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
            pathlib.Path(self.oc_env[key]).mkdir(parents=True, exist_ok=True)
        self.nag_env = {**base, "NAG_HOME": str(scratch / "naghome"), "NAG_CONFIG": str(scratch / "nag-config.toml"),
                        "NAG_OWNER": "Sam", "NAG_MOSHI_BIN": "/bin/true", "NAG_HERDR_BIN": "/bin/false",
                        "NAG_CODEX_BIN": "/bin/false", "NAG_OPENCODE_BIN": str(scratch / "opencode-wrapper"),
                        "OPENCODE_SERVER_PASSWORD": self.password}

    def check(self, cell, ok, detail):
        self.results.append({"cell": cell, "ok": bool(ok), "detail": detail})
        print(json.dumps(self.results[-1]), flush=True)

    def api(self, *args, data=None):
        extra = ["--data", json.dumps(data)] if data is not None else []
        cmd = [OPENCODE, "api", "--server", self.url, *args, *extra]
        done = subprocess.run(cmd, env=self.oc_env, cwd=self.work, capture_output=True, text=True, timeout=30,
                              check=False)
        if done.returncode != 0:
            raise AssertionError(f"opencode api {args}: {done.stderr.strip() or done.stdout.strip()}")
        return json.loads(done.stdout or "null")

    def nag(self, *args, session=None):
        env = {**self.nag_env, **({"OPENCODE_SESSION_ID": session} if session else {})}
        done = subprocess.run([NAG, *args], env=env, cwd=self.work, capture_output=True, text=True,
                              timeout=60, check=False)
        if done.returncode != 0:
            raise AssertionError(f"nag {args}: {done.stderr.strip()}")
        return done.stdout

    def record(self, nag_id):
        return json.loads((self.scratch / "naghome/nags" / f"{nag_id}.json").read_text())

    def active(self):
        return self.root in (self.api("get", "/api/session/active").get("data") or {})

    def message_ids(self):
        listing = self.api("get", f"/api/session/{self.root}/message")
        return {item.get("id") for item in listing.get("data", []) if isinstance(item, dict)}

    def run(self):
        stub = Stub()
        model_server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(stub))
        threading.Thread(target=model_server.serve_forever, daemon=True).start()
        stub_url = f"http://127.0.0.1:{model_server.server_address[1]}/v1"
        self.oc_env["OPENCODE_CONFIG_CONTENT"] = json.dumps({
            "provider": {"stub": {"npm": "@ai-sdk/openai-compatible", "name": "Stub",
                                  "options": {"baseURL": stub_url, "apiKey": "probe-dummy-not-a-secret"},
                                  "models": {"m": {"name": "m"}}}},
            "model": "stub/m", "small_model": "stub/m"})
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        wrapper = self.scratch / "opencode-wrapper"
        wrapper.write_text(f'#!/bin/sh\nsub="$1"; shift\nexec "{OPENCODE}" "$sub" --server "{self.url}" "$@"\n')
        wrapper.chmod(0o755)
        with open(self.scratch / "serve.log", "w") as log:
            server = subprocess.Popen([OPENCODE, "serve", "--hostname", "127.0.0.1", "--port", str(port)],
                                      env=self.oc_env, cwd=self.work, stdout=log, stderr=subprocess.STDOUT)
            try:
                wait_for(lambda: self._can_connect(port), "opencode serve")
                self.cells(stub)
            finally:
                stub.release.set()
                server.terminate()
                try:
                    server.wait(10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
                model_server.shutdown()

    @staticmethod
    def _can_connect(port):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            return True
        except OSError:
            return False

    def cells(self, stub):
        version = subprocess.run([OPENCODE, "--version"], capture_output=True, text=True, check=False).stdout.strip()
        print(json.dumps({"opencode_version": version}), flush=True)
        model = {"id": "m", "providerID": "stub"}
        self.root = self.api("post", "/api/session", data={"title": "nag probe root", "model": model,
                                                           "location": {"directory": str(self.work)}})["data"]["id"]
        child = self.api("post", "/api/session", data={"parentID": self.root, "title": "nag probe helper",
                                                       "model": model})["data"]["id"]

        # Identity: a helper's nag belongs to the chat that started it.
        self.nag("add", "Probe answer while busy", session=child)
        source = self.record(1)["source"]
        self.check("identity: helper nag keyed to root session",
                   source.get("session_key") == f"opencode:{self.root}" and source.get("opencode_session") == self.root,
                   {"child": child, "root": self.root, "session_key": source.get("session_key")})
        self.nag("add", "Probe reply while busy", "--another", session=self.root)

        # Busy: the session is working on a held model call when the person answers and replies.
        stub.hold.set()
        self.api("post", f"/api/session/{self.root}/prompt", data={"text": "PROBE-WORK start some work"})
        wait_for(stub.held.is_set, "the held model call")
        busy = self.active()
        self.nag("done", "1", "PROBE-ANSWER-BUSY")
        self.nag("ask", "2", "PROBE-REPLY-BUSY which floor?")
        time.sleep(2)  # nothing may interrupt the model call in flight
        early = stub.seen("PROBE-ANSWER-BUSY") + stub.seen("PROBE-REPLY-BUSY")
        # While it works, both messages wait in the session's own inbox as "queue" items.
        inbox = self.api("get", f"/api/session/{self.root}/inbox").get("data", [])
        queued = {item.get("id"): item.get("delivery") for item in inbox if isinstance(item, dict)}
        rec1, rec2 = self.record(1), self.record(2)
        expected = {rec1["wake_msg_id"]: "queue", rec2["conversation"][0]["msg_id"]: "queue"}
        self.check("busy: both wait in the session inbox as queue items while it works",
                   busy and all(queued.get(key) == "queue" for key in expected),
                   {"inbox": queued, "expected": expected})
        stub.release.set()
        answer_at = wait_for(lambda: stub.seen("PROBE-ANSWER-BUSY"), "the busy answer to reach the model")
        reply_at = wait_for(lambda: stub.seen("PROBE-REPLY-BUSY"), "the busy reply to reach the model")
        work_at = stub.seen("PROBE-WORK")
        rec1, rec2 = self.record(1), self.record(2)
        ids = self.message_ids()
        self.check("busy: answer queued, delivered after the current work",
                   busy and not early and rec1["wake"]["result"] == "woken" and min(answer_at) > min(work_at)
                   and rec1["wake_msg_id"] in ids and rec1["status"] == "closed",
                   {"session_was_active": busy, "seen_before_work_ended": early, "wake": rec1["wake"]["result"],
                    "msg_id_in_session": rec1["wake_msg_id"] in ids, "status": rec1["status"]})
        reply_id = rec2["conversation"][0]["msg_id"]
        self.check("busy: reply queued, delivered after the current work, nag stays open",
                   busy and not early and rec2["conversation"][0]["wake"]["result"] == "woken"
                   and min(reply_at) > min(work_at) and reply_id in ids and rec2["status"] == "open",
                   {"wake": rec2["conversation"][0]["wake"]["result"], "msg_id_in_session": reply_id in ids,
                    "status": rec2["status"]})

        # Idle: nothing running; each message must start a turn by itself.
        wait_for(lambda: not self.active(), "the session to go idle")
        self.nag("add", "Probe answer while idle", "--another", session=self.root)
        self.nag("done", "3", "PROBE-ANSWER-IDLE")
        idle_answer = wait_for(lambda: stub.seen("PROBE-ANSWER-IDLE"), "the idle answer to start a turn")
        wait_for(lambda: not self.active(), "the session to go idle again")
        self.nag("add", "Probe reply while idle", "--another", session=self.root)
        self.nag("ask", "4", "PROBE-REPLY-IDLE which room?")
        idle_reply = wait_for(lambda: stub.seen("PROBE-REPLY-IDLE"), "the idle reply to start a turn")
        rec3, rec4 = self.record(3), self.record(4)
        ids = self.message_ids()
        self.check("idle: answer starts a new turn", rec3["wake"]["result"] == "woken" and rec3["wake_msg_id"] in ids,
                   {"wake": rec3["wake"]["result"], "model_calls_with_it": len(idle_answer)})
        self.check("idle: reply starts a new turn, nag stays open",
                   rec4["conversation"][0]["wake"]["result"] == "woken"
                   and rec4["conversation"][0]["msg_id"] in ids and rec4["status"] == "open",
                   {"wake": rec4["conversation"][0]["wake"]["result"], "model_calls_with_it": len(idle_reply)})

        # Once: each message ID appears once in the session.
        listing = self.api("get", f"/api/session/{self.root}/message").get("data", [])
        wanted = [rec1["wake_msg_id"], reply_id, rec3["wake_msg_id"], rec4["conversation"][0]["msg_id"]]
        counts = {i: sum(1 for item in listing if isinstance(item, dict) and item.get("id") == i) for i in wanted}
        self.check("each message delivered once", all(n == 1 for n in counts.values()), counts)
        # What the person sees in the transcript: nag's short label, stored with the message.
        labels = {item.get("id"): item.get("description") for item in listing
                  if isinstance(item, dict) and item.get("id") in wanted}
        self.check("each message carries nag's transcript label",
                   all(str(labels.get(i) or "").startswith("Nag #") for i in wanted), labels)


def main():
    if not NAG:
        print(json.dumps({"error": "nag not found: install it or set PROBE_NAG"}), flush=True)
        sys.exit(1)
    keep = "--keep" in sys.argv[1:]
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="nag-opencode-probe-",
                                            dir=os.environ.get("PROBE_SCRATCH") or None))
    probe = Probe(scratch)
    error = None
    try:
        probe.run()
    except Exception as exc:  # report and fail
        error = f"{type(exc).__name__}: {exc}"
        print(json.dumps({"error": error}), flush=True)
    passed = error is None and probe.results and all(r["ok"] for r in probe.results)
    print(json.dumps({"probe": "opencode", "passed": bool(passed), "cells": len(probe.results),
                      "scratch": str(scratch) if keep else "removed"}), flush=True)
    if not keep:
        shutil.rmtree(scratch, ignore_errors=True)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
