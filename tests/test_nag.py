"""Tests for nag using fake herdr, opencode, codex and moshi-hook programs."""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
NAG = [sys.executable, "-m", "nag"]
HOOK = [sys.executable, "-m", "nag.hook"]

FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys, time
    name = os.path.basename(sys.argv[0])
    state = json.load(open(os.environ["FAKE_STATE"]))
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps([name] + sys.argv[1:]) + "\\n")
    cfg = state.get(name, {})
    if cfg.get("sleep"):
        time.sleep(cfg["sleep"])
    args = sys.argv[1:]
    if name == "herdr":
        if args[:2] == ["pane", "process-info"]:
            print(json.dumps({"result": {"process_info": {"shell_pid": cfg.get("shell_pid")}}}))
        elif args[:2] == ["pane", "get"]:
            pane = cfg.get("pane")
            if pane is None:
                print(json.dumps({"error": {"code": "pane_not_found"}})); sys.exit(1)
            print(json.dumps({"result": {"pane": pane}}))
        elif args[:2] == ["pane", "current"]:
            print(json.dumps({"result": {"pane": cfg.get("pane") or {}}}))
        elif args[:2] == ["tab", "get"]:
            tab = cfg.get("tab")
            if tab is None:
                print(json.dumps({"error": {"code": "tab_not_found"}})); sys.exit(1)
            print(json.dumps({"result": {"tab": tab}}))
        elif args[:2] == ["agent", "prompt"]:
            if cfg.get("prompt_error"):
                print(json.dumps({"error": {"code": cfg["prompt_error"]}})); sys.exit(1)
        elif args[:2] == ["config", "check"]:
            path = os.environ.get("HERDR_CONFIG_PATH") or os.path.join(
                os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "herdr", "config.toml")
            text = open(path).read() if os.path.exists(path) else ""
            if cfg.get("reject") and cfg["reject"] in text:
                print("config: issues found"); print("keys.command: rejected by the test"); sys.exit(1)
            print("config: ok")
        elif args[:2] == ["server", "reload-config"]:
            if cfg.get("reload_error"):
                print(json.dumps({"error": {"code": cfg["reload_error"]}})); sys.exit(1)
    elif name == "opencode":
        if args[:2] == ["api", "get"]:
            sid = args[2].rsplit("/", 1)[1]
            parents = cfg.get("parents", {})
            print(json.dumps({"data": {"id": sid, "parentID": parents.get(sid)}}))
        elif args[:2] == ["api", "post"]:
            if cfg.get("post_error"):
                print(cfg["post_error"]); sys.exit(1)
    elif name == "codex":
        if cfg.get("stderr"):
            print(cfg["stderr"], file=sys.stderr)
        if not cfg.get("rc"):
            print("Queued message 01-fake for thread " + args[args.index("--thread") + 1] + ".")
    sys.exit(cfg.get("rc", 0))
""")


# The start of the end-of-turn reminder (remind.py), for a person called Sam.
REMINDS = "[nag] Your last message seems to ask Sam for something"

ANSWER_POINTER = ("[nag #1 answered] Run: nag inbox --id 1. "
                  "This wake-up only tells you to look; what counts is what nag inbox shows.")


def next_second():
    """Wait until the clock's second changes."""
    start = int(time.time())
    while int(time.time()) == start:
        time.sleep(0.02)


class Inbox:
    """A stand-in for a Claude chat's inbox socket: keeps every line it is sent."""

    def __init__(self, path):
        self.path = str(path)
        self.lines = []
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(8)
        self.server.settimeout(0.2)
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while not self.stopped.is_set():
            try:
                conn, _ = self.server.accept()
            except OSError:
                continue
            with conn:
                data = b""
                while chunk := conn.recv(65536):
                    data += chunk
            self.lines += [json.loads(line) for line in data.decode().splitlines() if line]

    def received(self):
        """The text of each message."""
        return [line["message"]["content"] for line in self.lines]

    def close(self, remove=True):
        self.stopped.set()
        self.thread.join(2)
        self.server.close()
        if remove and os.path.lexists(self.path):
            os.unlink(self.path)


class NagTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.bin = root / "bin"
        self.bin.mkdir()
        for name in ("herdr", "opencode", "moshi-hook", "codex"):
            path = self.bin / name
            path.write_text(FAKE)
            path.chmod(0o755)
        self.state_file = root / "state.json"
        self.log = root / "calls.log"
        self.log.write_text("")
        self.state = {}
        self.save_state()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("HERDR_", "OPENCODE_", "NAG_", "CLAUDE_CODE_", "CODEX_"))
                    and k not in ("CLAUDECODE", "CLAUDE_PROJECT_DIR")}
        self.env.update(NAG_HOME=str(root / "home"), NAG_HERDR_BIN=str(self.bin / "herdr"),
                        NAG_OPENCODE_BIN=str(self.bin / "opencode"),
                        NAG_MOSHI_BIN=str(self.bin / "moshi-hook"), NAG_CODEX_BIN=str(self.bin / "codex"),
                        NAG_NOTIFY_TIMEOUT="1", PYTHONPATH=str(SRC), NAG_OWNER="Sam",
                        NAG_CONFIG=str(root / "config.toml"),
                        FAKE_STATE=str(self.state_file), FAKE_LOG=str(self.log))

    def tearDown(self):
        self.tmp.cleanup()

    def save_state(self):
        self.state_file.write_text(json.dumps(self.state))

    def nag(self, *args, env=None, check=True):
        result = subprocess.run([*NAG, *args], capture_output=True, text=True,
                                env={**self.env, **(env or {})}, cwd=self.tmp.name, timeout=30, check=False)
        if check and result.returncode != 0:
            self.fail(f"nag {args} failed: {result.stderr}")
        return result

    def record(self, nag_id):
        return json.loads((Path(self.env["NAG_HOME"]) / "nags" / f"{nag_id}.json").read_text())

    def calls(self, name=None):
        rows = [json.loads(line) for line in self.log.read_text().splitlines() if line]
        return [r for r in rows if name is None or r[0] == name]

    def herdr_env(self):
        return {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1"}

    def open_inbox(self, name="inbox.sock"):
        self.inbox = Inbox(Path(self.tmp.name) / name)
        self.addCleanup(lambda: self.inbox.stopped.is_set() or self.inbox.close())
        return self.inbox

    def claude_pane_env(self, session="sess_A"):
        """A Claude chat running in a Herdr pane, with its inbox socket (open_inbox first)."""
        chat = {**self.herdr_env(), "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": session}
        if getattr(self, "inbox", None):
            chat["CLAUDE_CODE_MESSAGING_SOCKET"] = self.inbox.path
        return chat

    def pointers(self):
        return self.inbox.received()

    def assert_nothing_typed(self):
        """Nothing is ever typed into a terminal, and no pane is ever looked up (nag add reads only
        its own pane's tab and title, with "pane current")."""
        herdr = [c[1:3] for c in self.calls("herdr")]
        self.assertNotIn(["agent", "prompt"], herdr)
        self.assertNotIn(["pane", "process-info"], herdr)
        self.assertNotIn(["pane", "get"], herdr)

    def load_nag_module(self):
        code = ("import pkgutil,importlib,nag;print(sorted(n for m in pkgutil.iter_modules(nag.__path__) "
                "if m.name not in ('board', '__main__') for n in dir(importlib.import_module('nag.'+m.name)) "
                "if 'retry' in n.lower() or 'BUSY' in n))")
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env=self.env, check=True).stdout.strip()

    # --- lifecycle ---

    def test_add_list_done_inbox_close(self):
        self.open_inbox()
        out = self.nag("add", "Sign in to the console", "--detail", "need admin role",
                       env=self.claude_pane_env()).stdout
        self.assertIn("Nag #1 sent to Sam", out)
        self.assertIn("Sign in to the console", self.nag("list").stdout)
        rec = self.record(1)
        self.assertEqual(rec["source"]["session_key"], "claude:sess_A")
        self.assertEqual(rec["source"]["claude_socket"], self.inbox.path, "the chat's inbox carries the wake-up")
        self.assertNotIn("herdr_pane_id", rec["source"], "a pane is never recorded")
        self.assertEqual(rec["source"]["agent"], "claude")
        self.nag("done", "1", "done,", "role", "ops")
        self.assertEqual(self.record(1)["wake"]["result"], "woken")
        rec = self.record(1)
        self.assertEqual((rec["status"], rec["outcome"], rec["reply"]), ("answered", "done", "done, role ops"))
        self.assertIn("nag inbox --id 1", self.pointers()[-1])
        self.assert_nothing_typed()
        inbox = self.nag("inbox", env=self.claude_pane_env()).stdout
        self.assertIn("done, role ops", inbox)
        self.assertEqual(self.record(1)["status"], "closed")
        self.assertIn("No new answers from Sam", self.nag("inbox", env=self.claude_pane_env()).stdout)
        self.nag("add", "Second", env=self.claude_pane_env())
        self.nag("done", "2", "for", "A")
        self.assertIn("No new answers from Sam", self.nag("inbox", env=self.claude_pane_env("sess_B")).stdout,
                      "another Claude chat in the same pane is a different chat")
        self.assertEqual(self.record(2)["status"], "answered")

    def test_show_has_sections_and_numbered_steps(self):
        self.nag("add", "Check staging", "--why", "one-way change", "--step", "Open staging",
                 "--step", "Reply looks right", "--detail", "Meanwhile: 1. checks run 2. snapshot")
        out = self.nag("show", "1").stdout
        for text in ("What you need to do", "Why\n  one-way change", "Steps\n  1. Open staging\n  2. Reply looks right",
                     "More detail\n  Meanwhile:\n  1. checks run\n  2. snapshot"):
            self.assertIn(text, out)

    def test_show_gives_a_step_with_points_a_heading_and_space_between_steps(self):
        self.nag("add", "Set up alerts", "--step", "Make the channel\n- Press plus.\n\n- Name it `alerts`.",
                 "--step", "Tell me the plan", "--detail", "First part.\n\n\nSecond part.\n")
        out = self.nag("show", "1").stdout
        self.assertIn("Steps\n  1. Make the channel\n     • Press plus.\n     • Name it 'alerts'.\n"
                      "\n  2. Tell me the plan\n\nMore detail\n  First part.\n\n  Second part.\n\nHow to answer", out)

    def test_show_spaces_out_long_steps_only(self):
        long = "Open the console and " + "look again " * 8
        self.nag("add", "Check the console", "--step", long, "--step", "Say what you saw")
        self.assertIn(f"  1. {long.strip()}\n\n  2. Say what you saw", self.nag("show", "1").stdout)

    def test_approve_needs_exact_phrase(self):
        failed = self.nag("add", "Release", "--kind", "approve", check=False)
        self.assertIn("--approve-phrase", failed.stderr)
        weak = self.nag("add", "Release", "--kind", "approve", "--approve-phrase", "yes", check=False)
        self.assertNotEqual(weak.returncode, 0)
        self.nag("add", "Deploy release 24", "--kind", "approve", "--approve-phrase", "deploy release 24")
        for wrong in ([], ["done"], ["looks", "right"]):
            refused = self.nag("done", "1", *wrong, check=False)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("nothing approved", refused.stderr)
        self.assertEqual(self.record(1)["status"], "open")
        self.nag("done", "1", "Deploy", "release", "24.")
        self.assertEqual(self.record(1)["status"], "answered")

    def test_check_needs_words_and_do_tick_is_not_approval(self):
        self.state["opencode"] = {}
        self.save_state()
        env = {"OPENCODE_SESSION_ID": "ses_a"}
        self.nag("add", "Check staging", "--kind", "check", env=env)
        self.assertIn("this is a check", self.nag("done", "1", check=False).stderr)
        self.nag("done", "1", "something", "is", "off", env=env)
        text = json.loads([c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1][5])["text"]
        self.assertIn("something is wrong", text)
        self.assertIn("Do not go ahead", text)
        self.assertIn("say in one line what you understood", text)
        self.nag("add", "Sign in to the console", env=env)
        self.nag("done", "2", env=env)
        text = json.loads([c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1][5])["text"]
        self.assertIn("(no note)", text)
        label = json.loads([c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1][5])["description"]
        self.assertEqual(label, "Nag #2 · you marked it done · Sign in to the console")
        self.nag("add", "Pick", env=env)
        self.nag("done", "3", "use", "alpha", env=env)
        label = json.loads([c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1][5])["description"]
        self.assertEqual(label, 'Nag #3 · you answered: "use alpha" · Pick')
        self.assertIn("not approval of anything else", text)

    def test_hash_ids_and_bare_nag(self):
        self.nag("add", "A")
        self.assertIn("A", self.nag("show", "#1").stdout)
        bare = self.nag()
        self.assertIn("nag — 1 waiting on you", bare.stdout)
        self.assertIn("nag board", bare.stdout)

    def test_one_open_nag_per_chat(self):
        self.state["opencode"] = {}
        self.save_state()
        env = {"OPENCODE_SESSION_ID": "ses_a"}
        self.nag("add", "Check staging", "--kind", "check", env=env)
        again = self.nag("add", "Finish the staging check", env=env, check=False)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already have nag #1 open", again.stderr)
        self.nag("add", "Finish the staging check", "--kind", "check", "--replaces", "1", env=env)
        self.assertEqual(self.record(1)["status"], "cancelled")
        self.assertEqual(self.record(1)["replaced_by"], 2)
        self.nag("add", "Sign in to the console", "--another", env=env)
        self.assertEqual(self.record(3)["status"], "open")
        # Another chat is not blocked.
        self.nag("add", "Other chat", env={"OPENCODE_SESSION_ID": "ses_b"})

    def test_check_yes_words_and_safe_default(self):
        for n, reply, word in ((1, ["looks", "good"], "looks right"), (2, ["ok"], "looks right"),
                               (3, ["nothing", "wrong"], "something's wrong"),
                               (4, ["wrong:", "menu", "missing"], "something's wrong")):
            self.nag("add", f"Check {n}", "--kind", "check", "--another")
            out = self.nag("done", str(n), *reply).stdout
            self.assertIn(f"Nag #{n} {word}", out)

    def test_replaces_only_own_chat(self):
        self.state["opencode"] = {}
        self.save_state()
        self.nag("add", "Mine", env={"OPENCODE_SESSION_ID": "ses_a"})
        other = self.nag("add", "Theirs", "--replaces", "1", env={"OPENCODE_SESSION_ID": "ses_b"}, check=False)
        self.assertIn("not from this chat", other.stderr)
        self.assertEqual(self.record(1)["status"], "open")

    def test_add_rules_from_review(self):
        long = self.nag("add", "Go", "--kind", "approve", "--approve-phrase", "x" * 61, check=False)
        self.assertIn("under 60 characters", long.stderr)
        self.nag("add", "No identity one")
        stranger = self.nag("add", "No identity two", "--replaces", "1", check=False)
        self.assertIn("not from this chat", stranger.stderr)
        self.assertEqual(self.record(1)["status"], "open")

    def test_inbox_pointer_never_carries_the_answer(self):
        # Claude Code shows an inbox message as if the person typed it, so it only says where to look;
        # the answer itself comes from nag inbox (or the hook inside the turn).
        self.open_inbox()
        self.nag("add", "Check it", "--kind", "check", env=self.claude_pane_env())
        self.nag("done", "1", "wrong:", "menu", "missing")
        self.assertEqual(self.pointers(), [ANSWER_POINTER])
        self.assertIn("something is wrong", self.nag("inbox", "--id", "1").stdout)
    def test_busy_claude_chat_is_told_in_its_turn_with_the_board_closed(self):
        # nag never retries a wake-up: a busy chat is told by its hook instead.
        self.assertEqual(self.load_nag_module(), "[]", "no busy-retry code is left")
        self.assertNotIn("retry_busy", (SRC / "nag" / "board.py").read_text())
        self.open_inbox()
        self.nag("add", "Busy one", env=self.claude_pane_env())
        out = self.nag("done", "1").stdout
        self.assertEqual(self.record(1)["wake"]["result"], "woken", "the inbox takes it, busy or idle")
        self.assertIn("the agent has been told", out)
        self.assertNotIn("keep the board open", out)
        told = json.loads(self.hook({"session_id": "sess_A", "hook_event_name": "PostToolUse", "tool_name": "Bash"}))
        self.assertIn("[nag #1 answered]", told["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.hook({"session_id": "sess_A", "hook_event_name": "Stop",
                                    "stop_hook_active": False}), "", "told once")
        self.assert_nothing_typed()

    def test_a_nag_says_which_herdr_tab_and_chat_asked(self):
        self.state["herdr"] = {"pane": {"pane_id": "w1:p1", "tab_id": "w1:t7",
                                        "terminal_title_stripped": "Fix the login bug"},
                               "tab": {"tab_id": "w1:t7", "label": "billing"}}
        self.save_state()
        self.nag("add", "Approve the deploy", env=self.claude_pane_env())
        source = self.record(1)["source"]
        self.assertEqual((source["tab"], source["chat_title"]), ("billing", "Fix the login bug"))
        self.assertIn('(claude · tab billing · ', self.nag("list").stdout)
        self.nag("done", "1")
        self.assertIn('from claude · tab billing · "Fix the login bug"', self.nag("inbox", "--id", "1").stdout)
        shown = [call for call in self.calls() if call[:3] == ["herdr", "notification", "show"]]
        self.assertTrue(shown and shown[-1][3].endswith(" · tab billing"), shown)

        # A tab nobody named is called after its program: the chat's title says more.
        self.state["herdr"]["tab"]["label"] = "claude"
        self.save_state()
        self.nag("add", "Second", env=self.claude_pane_env())
        self.assertNotIn("tab", self.record(2)["source"])
        self.assertIn('(claude · "Fix the login bug" · ', self.nag("list").stdout)

        # Outside Herdr there is nothing to add, and nothing breaks.
        self.nag("add", "Third", "--another")
        self.assertNotIn("chat_title", self.record(3)["source"])

    def test_an_agent_ending_with_a_question_is_reminded_once_per_turn(self):
        stop = {"session_id": "sess_A", "hook_event_name": "Stop", "stop_hook_active": False,
                "last_assistant_message": "Built it and the tests pass.\n\nShall I deploy it to staging?"}
        out = json.loads(self.hook(stop))
        self.assertEqual(out["decision"], "block")
        self.assertIn(REMINDS, out["reason"])
        for words in ("add a nag now", "say so in the chat", "If not, just end your turn.",
                      "This reminder comes once."):
            self.assertIn(words, out["reason"], "the reminder explains itself")
        self.assertEqual(self.hook(stop), "", "once per turn")
        self.assertEqual(self.hook({**stop, "stop_hook_active": True}), "")
        self.prompt("sess_A")
        self.assertIn(REMINDS, self.hook(stop), "a new turn can be reminded again")
        self.prompt("sess_A")
        self.assertEqual(self.hook({**stop, "stop_hook_active": True}), "", "never when already carrying on")

        for message in ("All done.", "Done.\n\n```sh\nnag add 'x?'\n```", "See https://example.com/a?b=1",
                        "Is it fixed? Yes.\n\nThe fix is live.", "Run `ls?` next."):
            self.assertEqual(self.hook({**stop, "session_id": "sess_B", "last_assistant_message": message}), "",
                             message)
        self.assertEqual(self.hook({**stop, "session_id": "sess_C"}, env={"NAG_STOP_REMINDER": "0"}), "",
                         "the reminder can be turned off")
        Path(self.env["NAG_CONFIG"]).write_text("stop_reminder = false\n")
        self.assertEqual(self.hook({**stop, "session_id": "sess_C"}), "", "also in the config file")

    def test_in_claude_code_the_reminder_is_not_shown_as_a_problem(self):
        # Claude Code shows a Stop block as "Stop hook reported a problem"; its gentler form for the
        # reminder is additionalContext, shown as "Stop hook says". Codex allows only the block form.
        claude = {"CLAUDE_PROJECT_DIR": self.tmp.name}  # set by Claude Code for every command hook
        ask = {"session_id": "sess_R", "hook_event_name": "Stop", "stop_hook_active": False,
               "transcript_path": "/home/x/.claude/projects/p/sess_R.jsonl",
               "last_assistant_message": "Built it.\n\nShall I deploy it?"}
        self.prompt("sess_R")
        out = json.loads(self.hook(ask, env=claude))
        self.assertEqual(set(out), {"hookSpecificOutput"}, "no decision: not a problem")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "Stop")
        self.assertIn(REMINDS, out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.hook(ask, env=claude), "", "still once per turn")
        self.assertEqual(self.hook({**ask, "stop_hook_active": True}, env=claude), "")

        # Codex (its Stop input always carries turn_id): the block form, even when it was started
        # from inside Claude Code and so inherits CLAUDE_PROJECT_DIR.
        rollout = "/home/x/.codex/sessions/2026/12/12/rollout-2026-12-12T22-00-00-th_R.jsonl"
        codex = {**ask, "session_id": "th_R", "turn_id": "t1", "model": "m", "transcript_path": rollout}
        for env in (None, claude):
            self.prompt("th_R")
            out = json.loads(self.hook(codex, env=env))
            self.assertEqual(set(out), {"decision", "reason"}, env)
            self.assertEqual(out["decision"], "block")
            self.assertIn(REMINDS, out["reason"])

        # News at Stop keeps the block form in Claude Code too; nothing due says nothing.
        self.nag("add", "Busy one", env=self.claude_pane_env("sess_R"))
        self.nag("done", "1", "use", "alpha")
        out = json.loads(self.hook({**ask, "last_assistant_message": "All done."}, env=claude))
        self.assertEqual(set(out), {"decision", "reason"})
        self.assertIn("[nag #1 answered]", out["reason"])
        self.assertEqual(self.hook({**ask, "last_assistant_message": "All done."}, env=claude), "")

    def prompt(self, session):
        """The person's next prompt: a new turn starts (any news for the chat is told here)."""
        self.hook({"session_id": session, "hook_event_name": "UserPromptSubmit", "prompt": "hm"})

    def test_a_request_that_is_not_a_question_is_reminded_too(self):
        middle = ("I made the three pictures and put them in the shared folder.\n\n"
                  "Say if you want anything different once you've looked. The merge does not wait on it.\n\n"
                  "The branch is merged and the checks passed.")
        asks = [middle, "Let me know when it is live.", "LET ME KNOW.", "Tell me which one you prefer.",
                "Tell me if the page looks right.", "Please check the staging page.",
                "Please download the report and open it.", "Please confirm the date.",
                "Could you sign in to the console.", "Can you run the export tonight.",
                "I need your go-ahead before I deploy.", "Waiting for your approval.",
                "I am waiting on you for the sign-in.",
                "The deploy needs you to sign in.", "I need you to run the migration.",
                "Not done yet: I am waiting on you.", "Nothing changed. I am still waiting for your answer.",
                "Once you've checked the page, I will merge.", "Once you\u2019ve looked, I will merge.",
                "When you have looked at it, I will carry on.", "Shall I deploy it?"]
        for number, message in enumerate(asks):
            self.prompt(f"sess_ask{number}")
            out = self.hook({"session_id": f"sess_ask{number}", "hook_event_name": "Stop",
                             "stop_hook_active": False, "last_assistant_message": message})
            self.assertIn(REMINDS, out, message)

        plain = ["I checked the logs and you asked for X.", "All done. The tests pass.",
                 "When you looked at it last week you liked it, so I kept it.", "I used your yesterday notes.",
                 "I can tell you that it works.", "Sam told me the colour; it is blue now.",
                 "Nothing here needs you now.", "The release still needs your yes on the day, as agreed.",
                 "Your board is empty, so nothing is waiting on you.", "nag says: nothing waiting on you.",
                 "Nothing is waiting for your answer now.", "The merge is no longer waiting on you.",
                 "Nobody needs you to do anything.", "The review isn't waiting on you.",
                 "Done.\n\n```sh\necho 'let me know when it is live'\n```",
                 "I ran `please check` from the script.", "See https://example.com/please+check/let-me-know",
                 'Sam wrote "let me know when it is live" in the ticket; it is live now.',
                 "The issue says \u201cplease review the copy\u201d; I reviewed it."]
        for number, message in enumerate(plain):
            self.prompt(f"sess_plain{number}")
            out = self.hook({"session_id": f"sess_plain{number}", "hook_event_name": "Stop",
                             "stop_hook_active": False, "last_assistant_message": message})
            self.assertEqual(out, "", message)

    def test_an_older_open_nag_does_not_hide_a_new_ask(self):
        ask = {"session_id": "sess_A", "hook_event_name": "Stop", "stop_hook_active": False,
               "last_assistant_message": "The pictures are ready. Say if you want anything different."}
        self.prompt("sess_A")
        self.nag("add", "Approve the deploy", "--kind", "approve", "--approve-phrase", "deploy it",
                 env=self.claude_pane_env())
        self.assertEqual(self.hook(ask), "", "the nag was added in this turn")

        next_second()  # times are kept to the second: the next turn starts after the nag was added
        self.prompt("sess_A")
        self.assertIn(REMINDS, self.hook(ask), "nag #1 is from an earlier turn: the new ask has no nag")

        # Restating an open nag of this chat by number is not a new ask.
        for words in ("Nag #1 still waits for your go-ahead.", "Waiting for your go-ahead on nag 1.",
                      "Still waiting on you for #1."):
            self.prompt("sess_A")
            self.assertEqual(self.hook({**ask, "last_assistant_message": words}), "", words)

        # A number that is not one of this chat's open nags does not count.
        self.nag("add", "Another chat's nag", env=self.claude_pane_env("sess_B"))
        self.prompt("sess_A")
        self.assertIn(REMINDS, self.hook({**ask, "last_assistant_message": "Waiting for your yes on nag #2."}))
        self.nag("done", "1", "deploy", "it")
        self.prompt("sess_A")
        self.assertIn(REMINDS, self.hook({**ask, "last_assistant_message": "Waiting for your yes on nag #1."}),
                      "nag #1 is answered, so it is not open")

        # Another chat's nag added this turn does not silence this chat.
        self.prompt("sess_C")
        self.nag("add", "Yet another chat", "--another", env=self.claude_pane_env("sess_B"))
        self.assertIn(REMINDS, self.hook({**ask, "session_id": "sess_C"}))

    def test_without_a_turn_start_a_nag_is_not_taken_as_this_turns(self):
        # No prompt was seen (the hook was installed mid-turn): the reminder errs towards a nudge.
        self.nag("add", "Check the page", "--kind", "check", env=self.claude_pane_env("sess_N"))
        stop = {"session_id": "sess_N", "hook_event_name": "Stop", "stop_hook_active": False,
                "last_assistant_message": "Please check the page."}
        self.assertIn(REMINDS, self.hook(stop))

    def test_the_reminder_reads_a_claude_transcript_when_not_given_the_message(self):
        transcript = Path(self.tmp.name) / "sess_E.jsonl"
        lines = [{"type": "user", "message": {"content": "do it"}},
                 {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}},
                 {"type": "user", "toolUseResult": {}, "message": {"content": []}},
                 {"type": "assistant", "message": {"content": [{"type": "text", "text": "Which colour do you want?"}]}}]
        transcript.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        stop = {"session_id": "sess_E", "hook_event_name": "Stop", "stop_hook_active": False,
                "transcript_path": str(transcript)}
        self.assertIn(REMINDS, self.hook(stop))
        lines.append({"type": "user", "message": {"content": "blue?"}})
        transcript.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        self.assertEqual(self.hook({**stop, "session_id": "sess_F",
                                    "transcript_path": str(transcript).replace("sess_E", "sess_F")}), "")

    def test_stop_hook_tells_a_chat_whose_turn_is_ending(self):
        # Sam answers after the chat's last tool call: the Stop hook keeps the turn going.
        self.open_inbox()
        self.nag("add", "Busy one", env=self.claude_pane_env())
        self.nag("done", "1", "use", "alpha")
        stop = {"session_id": "sess_A", "hook_event_name": "Stop", "stop_hook_active": False,
                "transcript_path": "/home/x/.claude/projects/p/sess_A.jsonl", "last_assistant_message": "All done."}
        out = json.loads(self.hook(stop))
        self.assertEqual(set(out), {"decision", "reason"}, "the shape Claude Code and Codex both accept")
        self.assertEqual(out["decision"], "block")
        self.assertIn("[nag #1 answered]", out["reason"])
        self.assertIn("use alpha", out["reason"])
        self.assertEqual(self.hook({**stop, "stop_hook_active": True}), "", "no news: the turn ends (no loop)")
        self.assertEqual(self.record(1)["status"], "answered", "still unread for nag inbox")
        # Codex: same event, same shape, keyed by thread; a helper's own transcript is skipped.
        self.nag("add", "codex nag", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("ask", "2", "which", "one?")
        rollout = "/home/x/.codex/sessions/2026/12/12/rollout-2026-12-12T22-00-00-th_1.jsonl"
        codex_stop = {"session_id": "th_1", "hook_event_name": "Stop", "stop_hook_active": False,
                      "turn_id": "t1", "transcript_path": rollout, "last_assistant_message": "ok"}
        self.assertEqual(self.hook({**codex_stop, "transcript_path": rollout.replace("th_1", "th_child")}), "")
        out = json.loads(self.hook(codex_stop))
        self.assertEqual(out["decision"], "block")
        self.assertIn("[nag #2: Sam replied, NOT an answer]", out["reason"])
        self.assertEqual(self.hook(codex_stop), "")
        self.assertEqual(self.hook({"session_id": "sess_A", "hook_event_name": "SubagentStop",
                                    "agent_id": "a1", "stop_hook_active": False}), "", "a helper ending says nothing")

    def test_decline_and_cancel(self):
        self.nag("add", "A")
        self.nag("add", "B")
        self.nag("decline", "1", "not now")
        self.assertEqual(self.record(1)["outcome"], "declined")
        self.nag("cancel", "2")
        self.assertEqual(self.record(2)["status"], "cancelled")
        refused = self.nag("done", "2", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("withdrawn by the agent", refused.stderr)
        self.assertEqual(self.record(2)["status"], "cancelled")

    def test_settle_keeps_a_chat_answer_on_the_board_under_its_own_tag(self):
        self.nag("add", "Paste the install")
        refused = self.nag("settle", "1", check=False)
        self.assertNotEqual(refused.returncode, 0, "a settle with no words says nothing about what happened")
        self.assertEqual(self.record(1)["status"], "open")
        out = self.nag("settle", "1", "Sam", "said", "done", "in", "chat").stdout
        self.assertIn("answered in chat", out)
        record = self.record(1)
        self.assertEqual((record["status"], record["outcome"]), ("closed", "in_chat"))
        self.assertEqual(record["reply"], "Sam said done in chat")
        listed = self.nag("list", "--all").stdout
        self.assertIn("answered in chat", listed)
        self.assertNotIn("→ done", listed, "the agent's close never reads as Sam's own done")
        # Sam's own tick is not available afterwards, and a second settle changes nothing.
        self.assertNotEqual(self.nag("done", "1", check=False).returncode, 0)
        self.assertNotEqual(self.nag("settle", "1", "again", check=False).returncode, 0)
        self.assertEqual(self.record(1)["reply"], "Sam said done in chat")

    def test_settle_relabels_a_withdrawn_nag_but_never_an_answered_one(self):
        self.nag("add", "A")
        self.nag("add", "B")
        self.nag("cancel", "1")
        self.nag("settle", "1", "answered in the chat after all")
        self.assertEqual((self.record(1)["status"], self.record(1)["outcome"]), ("closed", "in_chat"))
        self.nag("done", "2")
        refused = self.nag("settle", "2", "too late", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertNotEqual(self.record(2).get("outcome"), "in_chat")

    # --- questions and replies (Sam, 12 Dec) ---

    def prompts(self):
        return [c[4] for c in self.calls("herdr") if c[1:3] == ["agent", "prompt"]]

    def test_question_keeps_nag_open_and_is_never_an_approval(self):
        self.open_inbox()
        self.nag("add", "Deploy release 24", "--kind", "approve", "--approve-phrase", "deploy release 24",
                 env=self.claude_pane_env())
        empty = self.nag("ask", "1", check=False)
        self.assertNotEqual(empty.returncode, 0, "an empty question is refused")
        self.assertNotIn("conversation", self.record(1))
        out = self.nag("ask", "1", "deploy", "release", "24").stdout
        self.assertIn("still open", out)
        rec = self.record(1)
        self.assertEqual((rec["status"], rec["outcome"], rec["reply"]), ("open", None, None),
                         "a question with the approve phrase in it approves nothing")
        self.assertEqual([(m["by"], m["text"]) for m in rec["conversation"]], [("person", "deploy release 24")])
        self.assertEqual(self.pointers()[-1],
                         "[nag #1: Sam replied, NOT an answer] Run: nag inbox --id 1 then reply with nag reply 1. "
                         "This wake-up only tells you to look; what counts is what nag inbox shows.")
        self.assertEqual(rec["conversation"][0]["wake"]["result"], "woken")
        self.assertIn("you replied · waiting for the agent", self.nag("list").stdout)
        self.assertIn("you replied · waiting for the agent", self.nag("show", "1").stdout)
        for inbox in (self.nag("inbox", env=self.claude_pane_env()).stdout, self.nag("inbox", "--id", "1").stdout):
            self.assertIn("deploy release 24", inbox)
            self.assertIn("Sam replied on this nag and has NOT answered it. It may be a question or something "
                          'that is wrong. Fix it or answer, then: nag reply 1 "...". '
                          "Do not go ahead with what the nag asked for.", inbox)
            self.assertNotIn("approved by typing", inbox)
        self.assertEqual(self.record(1)["status"], "open", "reading a question never closes the nag")
        # Sam's real answer still works afterwards, by the same exact-phrase rule.
        self.assertIn("nothing approved", self.nag("done", "1", "yes", check=False).stderr)
        self.nag("done", "1", "deploy release 24")
        self.assertEqual(self.record(1)["status"], "answered")

    def test_inbox_pointer_for_a_reply_carries_no_free_text(self):
        self.open_inbox()
        self.nag("add", "use $skill", env=self.claude_pane_env())
        self.nag("ask", "1", "/exit $HOME @file deploy release 24")
        pointer = self.pointers()[-1]
        for bad in ("$", "@", "/exit", "deploy release 24", "skill"):
            self.assertNotIn(bad, pointer)
        self.assert_nothing_typed()
    def test_reply_tells_the_person_and_hands_the_turn_back(self):
        self.open_inbox()
        self.nag("add", "Pick a branch", env=self.claude_pane_env())
        early = self.nag("reply", "1", "too", "early", check=False)
        self.assertNotEqual(early.returncode, 0)
        self.assertIn("nothing from Sam", early.stderr)
        self.nag("ask", "1", "which", "branch", "do", "you", "mean?")
        self.assertNotEqual(self.nag("reply", "1", check=False).returncode, 0, "an empty reply is refused")
        before = len(self.calls("moshi-hook"))
        out = self.nag("reply", "1", "The", "secret-free", "staging", "one", env=self.claude_pane_env()).stdout
        self.assertIn("Sam has been told", out)
        push = self.calls("moshi-hook")[before:]
        self.assertEqual(len(push), 1)
        self.assertEqual(push[0][-1], "nag #1: the agent replied")
        self.assertNotIn("staging one", json.dumps(push), "the push carries fixed text only")
        toast = [c for c in self.calls("herdr") if c[1:3] == ["notification", "show"]][-1]
        self.assertIn("nag #1: the agent replied", toast[toast.index("--body") + 1])
        rec = self.record(1)
        self.assertEqual(rec["status"], "open")
        self.assertEqual([m["by"] for m in rec["conversation"]], ["person", "agent"])
        self.assertIn("agent replied · your turn", self.nag("list").stdout)
        again = self.nag("reply", "1", "more", check=False)
        self.assertNotEqual(again.returncode, 0, "no second reply until Sam asks again")
        self.assertIn("No new answers from Sam", self.nag("inbox", env=self.claude_pane_env()).stdout)
        # Sam asks again; the agent sees only the new question; everything stays in order.
        self.nag("ask", "1", "and", "the", "room?")
        inbox = self.nag("inbox", "--id", "1").stdout
        self.assertIn("and the room?", inbox)
        self.nag("reply", "1", "room", "two")
        shown = self.nag("show", "1").stdout
        order = [shown.index(text) for text in ("which branch do you mean?", "The secret-free staging one",
                                                 "and the room?", "room two")]
        self.assertEqual(order, sorted(order))
        self.assertIn("You", shown)
        self.assertIn("Agent", shown)
        # Sam's answer after the conversation works as before and keeps the trail.
        self.nag("done", "1", "used", "room", "two")
        rec = self.record(1)
        self.assertEqual((rec["status"], rec["outcome"], rec["reply"]), ("answered", "done", "used room two"))
        self.assertEqual(len(rec["conversation"]), 4)
        self.assertIn("room two", self.nag("show", "1").stdout)
        for command in (["ask", "1", "more?"], ["reply", "1", "more"]):
            refused = self.nag(*command, check=False)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("already answered", refused.stderr)
        self.assertEqual(len(self.record(1)["conversation"]), 4)

    def test_opencode_question_is_a_separate_message_and_never_closes(self):
        self.state["opencode"] = {}
        self.save_state()
        self.nag("add", "Check staging", "--kind", "check", env={"OPENCODE_SESSION_ID": "ses_a"})
        self.nag("ask", "1", "which", "page?")
        self.nag("reply", "1", "the", "rota", env={"OPENCODE_SESSION_ID": "ses_a"})
        self.nag("ask", "1", "ok,", "and", "then?")
        posts = [json.loads(c[5]) for c in self.calls("opencode") if c[1:3] == ["api", "post"]]
        self.assertEqual(len(posts), 2)
        self.assertIn("NOT an answer", posts[0]["text"])
        self.assertIn("which page?", posts[0]["text"])
        self.assertIn('nag reply 1 "..."', posts[0]["text"])
        self.assertIn("Do not go ahead with what the nag asked for", posts[0]["text"])
        self.assertIn("Sam replied, NOT an answer", posts[0]["text"])
        self.assertNotIn("\n", posts[0]["text"])
        self.assertIn("you replied (not an answer)", posts[0]["description"])
        rec = self.record(1)
        ids = [p["id"] for p in posts]
        self.assertTrue(all(i.startswith("msg_") for i in ids))
        self.assertEqual(len(set([*ids, rec["wake_msg_id"]])), 3, "each message has its own ID")
        self.assertEqual(rec["status"], "open")
        self.nag("done", "1", "looks", "right")
        last = json.loads([c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1][5])
        self.assertEqual(last["id"], rec["wake_msg_id"])
        self.assertIn("[nag #1 answered]", last["text"])

    def test_codex_question_is_read_from_its_own_inbox_only(self):
        self.nag("add", "codex nag", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("ask", "1", "why?")
        self.assertEqual(self.record(1)["conversation"][0]["wake"]["result"], "woken")
        queued = self.calls("codex")[-1]
        self.assertEqual(queued[1:4], ["queue", "--thread", "th_1"])
        self.assertNotIn("why?", json.dumps(queued), "a pointer only, never Sam's words")
        self.assertIn("No new answers from Sam", self.nag("inbox", env={"CODEX_THREAD_ID": "th_2"}).stdout)
        mine = self.nag("inbox", env={"CODEX_THREAD_ID": "th_1"}).stdout
        self.assertIn("why?", mine)
        self.assertIn("has NOT answered it", mine)
        self.assertNotIn("Still waiting on Sam: #1", mine)

    def test_busy_question_is_told_in_its_turn_with_the_board_closed(self):
        self.open_inbox()
        self.nag("add", "Busy one", env=self.claude_pane_env())
        out = self.nag("ask", "1", "a", "question").stdout
        self.assertEqual(self.record(1)["conversation"][0]["wake"]["result"], "woken")
        self.assertIn("the agent has been told", out)
        stop = json.loads(self.hook({"session_id": "sess_A", "hook_event_name": "Stop", "stop_hook_active": False}))
        self.assertIn("[nag #1: Sam replied, NOT an answer]", stop["reason"])
        self.assertIn('The reply: "a question"', stop["reason"])
        self.assertEqual(self.hook({"session_id": "sess_A", "hook_event_name": "UserPromptSubmit"}), "", "told once")
        self.assert_nothing_typed()
        self.assertEqual(self.record(1)["status"], "open")

    def test_settle_cancel_and_replaces_still_work_with_a_conversation(self):
        self.state["opencode"] = {}
        self.save_state()
        env = {"OPENCODE_SESSION_ID": "ses_a"}
        self.nag("add", "A", env=env)
        self.nag("ask", "1", "what for?")
        self.nag("add", "A again", "--replaces", "1", env=env)
        self.assertEqual(self.record(1)["status"], "cancelled")
        self.assertEqual(len(self.record(1)["conversation"]), 1)
        self.assertIn("withdrawn", self.nag("ask", "1", "still?", check=False).stderr)
        self.nag("ask", "2", "now?")
        self.nag("settle", "2", "Sam", "said", "go", "in", "chat")
        self.assertEqual((self.record(2)["status"], self.record(2)["outcome"]), ("closed", "in_chat"))
        for command in (["ask", "2", "x"], ["reply", "2", "y"]):
            refused = self.nag(*command, check=False)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("already answered", refused.stderr)
        self.nag("add", "B", env=env)
        self.nag("ask", "3", "hm?")
        self.nag("cancel", "3")
        self.assertIn("withdrawn", self.nag("reply", "3", "z", check=False).stderr)

    def test_old_nag_without_conversation_still_works(self):
        folder = Path(self.env["NAG_HOME"]) / "nags"
        folder.mkdir(parents=True)
        old = {"id": 1, "status": "open", "kind": "do", "title": "Old one", "project": "p", "cwd": "/",
               "created_at": "2026-12-12T10:00:00Z", "source": {"agent": "unknown"}}
        (folder / "1.json").write_text(json.dumps(old))
        self.assertIn("Old one", self.nag("list").stdout)
        shown = self.nag("show", "1").stdout
        self.assertIn("waiting on you", shown)
        self.assertNotIn("Conversation", shown)
        self.nag("ask", "1", "still", "needed?")
        self.assertEqual(self.record(1)["title"], "Old one")
        self.nag("reply", "1", "yes")
        self.nag("done", "1")
        self.assertEqual(self.record(1)["status"], "answered")

    def test_check_reply_then_wrong_from_the_terminal(self):
        # A reply on a check nag is not an answer; `nag done N wrong: ...` still closes it as wrong.
        self.nag("add", "Check the rota", "--kind", "check")
        self.nag("ask", "1", "the", "menu", "is", "missing")
        self.assertEqual((self.record(1)["status"], self.record(1)["outcome"]), ("open", None))
        how = self.nag("show", "1").stdout
        self.assertIn('answer "Looks right", or Reply', how)
        self.assertIn("nag ask 1", how)
        self.assertIn("Nag #1 something's wrong", self.nag("done", "1", "wrong:", "menu", "missing").stdout)
        self.assertEqual(self.record(1)["reply"], "wrong: menu missing")

    def test_guide_and_help_explain_questions(self):
        guide = self.nag("guide").stdout
        self.assertIn("nag reply", guide)
        self.assertIn("never an answer", guide)
        self.assertIn("something to fix", guide)
        helptext = self.nag("--help").stdout
        self.assertIn("nag ask", helptext)
        self.assertIn("terminal form of Reply", helptext)
        self.assertIn("nag reply", helptext)

    def test_parallel_adds_get_unique_ids(self):
        procs = [subprocess.Popen([*NAG, "add", f"nag {n}"], env=self.env,
                                  cwd=self.tmp.name, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                 for n in range(12)]
        for proc in procs:
            self.assertEqual(proc.wait(timeout=30), 0)
        ids = sorted(json.loads(p.read_text())["id"]
                     for p in (Path(self.env["NAG_HOME"]) / "nags").glob("*.json"))
        self.assertEqual(ids, list(range(1, 13)))

    # --- source proof ---

    def test_inbox_socket_is_recorded_only_when_real(self):
        # Only this user's own socket, by absolute path, is ever recorded.
        chat = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "sess_A"}
        for n, path in enumerate((str(Path(self.tmp.name) / "missing.sock"), "relative.sock", ""), 1):
            self.nag("add", f"X{n}", "--another", env={**chat, "CLAUDE_CODE_MESSAGING_SOCKET": path})
            self.assertIsNone(self.record(n)["source"]["claude_socket"], path)
            self.assertEqual(self.record(n)["source"]["session_key"], "claude:sess_A")
        plain = Path(self.tmp.name) / "plain.file"
        plain.write_text("not a socket")
        self.nag("add", "X4", "--another", env={**chat, "CLAUDE_CODE_MESSAGING_SOCKET": str(plain)})
        self.assertIsNone(self.record(4)["source"]["claude_socket"])
        inbox = self.open_inbox()
        link = Path(self.tmp.name) / "link.sock"
        link.symlink_to(inbox.path)
        self.nag("add", "X5", "--another", env={**chat, "CLAUDE_CODE_MESSAGING_SOCKET": str(link)})
        self.assertIsNone(self.record(5)["source"]["claude_socket"], "never through a symlink")
        self.state["opencode"] = {}
        self.save_state()
        for other in ({"OPENCODE_SESSION_ID": "ses_a"}, {"CODEX_THREAD_ID": "th_1"}):
            self.nag("add", "Other tool", "--another", env={**other, "CLAUDE_CODE_MESSAGING_SOCKET": inbox.path})
        for n in (6, 7):
            self.assertIsNone(self.record(n)["source"].get("claude_socket"), "only a Claude chat's own inbox")
        self.nag("done", "1")
        self.assertEqual(self.record(1)["wake"]["result"], "no_route")
        self.assertEqual(inbox.received(), [])
        self.assert_nothing_typed()

    def test_opencode_uses_root_session_and_never_pane(self):
        self.state["opencode"] = {"parents": {"ses_child": "ses_root"}}
        self.save_state()
        env = {**self.herdr_env(), "OPENCODE_SESSION_ID": "ses_child"}
        self.nag("add", "Pick a name", env=env)
        rec = self.record(1)
        self.assertEqual(rec["source"]["opencode_session"], "ses_root")
        self.assertIsNone(rec["source"].get("claude_socket"))
        self.nag("done", "1", "use alpha")
        self.assertEqual(self.record(1)["wake"]["result"], "woken")
        post = [c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1]
        self.assertEqual(post[3], "/api/session/ses_root/synthetic")
        body = json.loads(post[5])
        self.assertEqual(body["delivery"], "queue")
        self.assertEqual(body["id"], rec["wake_msg_id"])
        self.assertTrue(body["id"].startswith("msg_"))
        self.assertFalse([c for c in self.calls("herdr") if c[1:3] == ["agent", "prompt"]])
        # OpenCode got the full answer in the message, so the nag is closed.
        self.assertEqual(self.record(1)["status"], "closed")
        self.assertIn("use alpha", self.nag("inbox", "--id", "1").stdout)

    def test_opencode_session_gone(self):
        self.state["opencode"] = {"post_error": '{"_tag":"SessionNotFoundError"}'}
        self.save_state()
        self.nag("add", "Y", env={"OPENCODE_SESSION_ID": "ses_x"})
        self.nag("done", "1")
        self.assertEqual(self.record(1)["wake"]["result"], "session_gone")

    # --- wake guards ---

    def test_closed_chat_loses_nothing_and_nothing_is_typed(self):
        self.open_inbox()
        self.nag("add", "Z", env=self.claude_pane_env())
        self.inbox.close()  # the chat has ended: its socket file is gone
        out = self.nag("done", "1", "use", "alpha").stdout
        self.assertEqual(self.record(1)["wake"]["result"], "chat_closed")
        self.assertIn("that chat is not running", out)
        self.assertEqual(self.record(1)["status"], "answered", "the answer is kept")
        self.assertIn("use alpha", self.hook({"session_id": "sess_A", "hook_event_name": "UserPromptSubmit"}),
                      "a resumed chat still gets it at its next prompt")
        self.assert_nothing_typed()

    def test_refused_post_loses_nothing(self):
        self.open_inbox()
        self.nag("add", "Z", env=self.claude_pane_env())
        self.inbox.close(remove=False)  # the socket file is left behind, but nothing listens
        self.nag("ask", "1", "which", "one?")
        self.assertEqual(self.record(1)["conversation"][0]["wake"]["result"], "chat_closed")
        self.assertIn("which one?", self.nag("inbox", "--id", "1").stdout)
        os.unlink(self.inbox.path)
        Path(self.inbox.path).write_text("now a plain file")
        self.nag("done", "1")
        self.assertEqual(Path(self.inbox.path).read_text(), "now a plain file", "never written to")
        self.assertEqual(self.record(1)["wake"]["result"], "chat_closed")
        self.assert_nothing_typed()

    def test_inbox_line_is_the_shape_claude_code_reads(self):
        self.open_inbox()
        self.nag("add", "Z", env=self.claude_pane_env())
        self.nag("done", "1")
        self.assertEqual(len(self.inbox.lines), 1, "one line per message, no auth line, no token")
        line = self.inbox.lines[0]
        self.assertEqual(sorted(line), ["message", "type"])
        self.assertEqual((line["type"], line["message"]["role"]), ("user", "user"))
        self.assertIsInstance(line["message"]["content"], str)

    def test_inbox_pointer_for_an_answer_carries_no_free_text(self):
        self.open_inbox()
        self.nag("add", "use $skill @file", env=self.claude_pane_env())
        self.nag("done", "1", "/exit $HOME")
        self.assertEqual(self.pointers(), [ANSWER_POINTER])

    def test_opencode_wake_text_is_one_line_and_capped(self):
        self.state["opencode"] = {}
        self.save_state()
        self.nag("add", "line one\nline two\x1b[31m", env={"OPENCODE_SESSION_ID": "ses_a"})
        self.nag("done", "1", "a" * 500 + "\n" + "b")
        post = [c for c in self.calls("opencode") if c[1:3] == ["api", "post"]][-1]
        text = json.loads(post[5])["text"]
        self.assertNotIn("\n", text)
        self.assertNotIn("\x1b", text)
        self.assertIn("a" * 500, text)
        self.assertLess(len(text), 1500)

    def test_codex_is_woken_through_its_own_queue_with_a_pointer_only(self):
        self.nag("add", "use $skill @file", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("done", "1", "/exit $HOME secret words")
        queued = self.calls("codex")
        self.assertEqual(len(queued), 1)
        args = queued[0][1:]
        self.assertEqual(args[:3], ["queue", "--thread", "th_1"])
        self.assertIn("--resume", args)
        message = args[args.index("--message") + 1]
        self.assertEqual(message, "[nag #1 answered] Run: nag inbox --id 1. "
                                  "This wake-up only tells you to look; what counts is what nag inbox shows.")
        self.assertEqual(self.record(1)["status"], "answered", "still unread: the chat reads it with nag inbox")
        self.nag("add", "second", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("ask", "2", "which", "one?")
        message = self.calls("codex")[-1][self.calls("codex")[-1].index("--message") + 1]
        self.assertTrue(message.startswith("[nag #2: Sam replied, NOT an answer] Run: nag inbox --id 2"))
        self.assertNotIn("which one", message)
        self.assert_nothing_typed()

    def test_codex_queue_without_a_resume_says_so_and_loses_nothing(self):
        self.state["codex"] = {"stderr": "warning: could not resume the thread on the local daemon"}
        self.save_state()
        self.nag("add", "codex nag", env={"CODEX_THREAD_ID": "th_1"})
        out = self.nag("done", "1", "fine").stdout
        self.assertEqual(self.record(1)["wake"]["result"], "queued")
        self.assertIn("queued in its chat", out)
        self.state["codex"] = {"rc": 2, "stderr": "Error: thread not found"}
        self.save_state()
        self.nag("add", "codex nag 2", "--another", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("done", "2", "fine")
        self.assertTrue(self.record(2)["wake"]["result"].startswith("error"))
        self.assertIn("fine", self.nag("inbox", "--id", "2").stdout)

    def test_codex_thread_scopes_inbox_without_wake(self):
        self.nag("add", "codex nag", env={"CODEX_THREAD_ID": "th_1"})
        rec = self.record(1)
        self.assertEqual((rec["source"]["agent"], rec["source"]["session_key"]), ("codex", "codex:th_1"))
        self.nag("done", "1", "fine")
        self.assertEqual(self.record(1)["wake"]["result"], "woken")
        self.assertIn("No new answers from Sam", self.nag("inbox", env={"CODEX_THREAD_ID": "th_2"}).stdout)
        self.assertIn("fine", self.nag("inbox", env={"CODEX_THREAD_ID": "th_1"}).stdout)

    # --- inbox scoping and notifications ---

    def test_inbox_never_matches_by_project(self):
        self.nag("add", "no identity")
        self.nag("done", "1", "ok")
        self.assertIn("Can't tell which chat this is", self.nag("inbox").stdout)
        self.assertEqual(self.record(1)["status"], "answered")
        self.state["opencode"] = {}
        self.save_state()
        self.assertIn("No new answers from Sam", self.nag("inbox", env={"OPENCODE_SESSION_ID": "ses_other"}).stdout)
        self.assertIn("ok", self.nag("inbox", "--id", "1").stdout)
        self.assertEqual(self.record(1)["status"], "closed")

    # --- news delivered inside a Claude chat's own turn (nag pending and its hook, 12 Dec) ---

    def claude_env(self, session="sess_A", herdr=True):
        env = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": session}
        return {**env, **self.herdr_env()} if herdr else env

    def pending(self, session="sess_A", herdr=True):
        result = self.nag("pending", env=self.claude_env(session, herdr))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def hook(self, payload, env=None):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        result = subprocess.run(HOOK, input=raw, capture_output=True, text=True,
                                env={**self.env, **(env or {})}, cwd=self.tmp.name, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def words_the_person_and_inbox_see(self):
        """What the board, list and show say, with ages blanked (a second may pass between reads)."""
        texts = [self.nag("list", "--all").stdout, self.nag("show", "1").stdout,
                 json.dumps(self.record(1).get("wake")), self.record(1)["status"]]
        return [re.sub(r"\b\d+[smhd]\b", "?", text) for text in texts]

    def test_add_records_the_claude_chat(self):
        self.open_inbox()
        self.nag("add", "Sign in to the console", env=self.claude_env())
        source = self.record(1)["source"]
        self.assertEqual(source["session_key"], "claude:sess_A", "one identity: the chat's own session ID")
        self.assertNotIn("claude_session", source, "no second identity field")
        self.state["opencode"] = {}
        self.save_state()
        self.nag("add", "From OpenCode", env={"OPENCODE_SESSION_ID": "ses_a", "CLAUDECODE": "1",
                                              "CLAUDE_CODE_SESSION_ID": "sess_A"})
        self.assertEqual(self.record(2)["source"]["session_key"], "opencode:ses_a")
        self.nag("add", "No Claude", env={"CLAUDE_CODE_SESSION_ID": "stray"})
        self.assertIsNone(self.record(3)["source"]["session_key"], "only a real Claude chat is recorded")
        # A pane with no Claude session behind it gives no identity and no wake route.
        self.nag("add", "Bare pane", env=self.herdr_env())
        self.assertEqual((self.record(4)["source"]["session_key"], self.record(4)["source"].get("claude_socket")),
                         (None, None))

    def test_pending_shows_an_unseen_answer_once(self):
        self.open_inbox()
        self.nag("add", "Check staging", "--kind", "check", env=self.claude_env())
        self.assertEqual(self.pending(), "", "nothing to say before Sam answers")
        self.nag("done", "1", "wrong:", "menu", "missing")
        self.assertEqual(self.record(1)["wake"]["result"], "no_route", "this chat has no inbox: told in its turn")
        before = self.words_the_person_and_inbox_see()
        calls = len(self.calls())
        out = self.pending()
        self.assertIn("[nag #1 answered]", out)
        self.assertIn('Sam checked it and says something is wrong: "wrong: menu missing". Do not go ahead.', out)
        self.assertIn("say in one line what you understood the answer to mean", out)
        self.assertIn("nag inbox --id 1", out)
        self.assertEqual(len(self.calls()), calls, "pending runs no herdr, opencode or moshi-hook")
        self.assertEqual(self.pending(), "", "each answer is shown once")
        self.assertEqual(self.words_the_person_and_inbox_see(), before, "the board, list and inbox words are unchanged")
        self.assertEqual(self.record(1)["status"], "answered", "pending never marks the answer read")
        inbox = self.nag("inbox", env=self.claude_env()).stdout
        self.assertIn("wrong: menu missing", inbox)
        self.assertEqual(self.record(1)["status"], "closed")
        self.assertEqual(self.pending(), "")

    def test_pending_shows_a_reply_waiting_once(self):
        self.open_inbox()
        self.nag("add", "Pick a branch", env=self.claude_env())
        self.nag("ask", "1", "which", "branch", "do", "you", "mean?")
        before = self.words_the_person_and_inbox_see()
        inbox_before = self.nag("inbox", "--id", "1").stdout
        out = self.pending()
        self.assertIn("[nag #1: Sam replied, NOT an answer]", out)
        self.assertIn('The reply: "which branch do you mean?"', out)
        self.assertIn('nag reply 1 "..."', out)
        self.assertIn("Do not go ahead with what the nag asked for", out)
        self.assertEqual(self.pending(), "")
        self.assertEqual(self.words_the_person_and_inbox_see(), before)
        self.assertEqual(re.sub(r"\b\d+[smhd]\b", "?", self.nag("inbox", "--id", "1").stdout),
                         re.sub(r"\b\d+[smhd]\b", "?", inbox_before), "inbox still shows the reply waiting")
        self.assertEqual(self.record(1)["status"], "open")
        # Sam replies again before the agent answers: only the new words are news.
        self.nag("ask", "1", "and", "the", "room?")
        again = self.pending()
        self.assertIn("and the room?", again)
        self.assertNotIn("which branch", again)
        self.nag("reply", "1", "the", "staging", "one", env=self.claude_env())
        self.nag("ask", "1", "thanks,", "which", "floor?")
        self.assertIn("which floor?", self.pending())
        self.assertEqual(self.pending(), "")

    def test_pending_shows_nothing_for_another_chats_nag(self):
        self.open_inbox()
        self.nag("add", "Mine", env=self.claude_env("sess_A"))
        self.nag("done", "1", "ok")
        self.assertEqual(self.pending("sess_B"), "", "another Claude chat, even in the same pane")
        self.assertEqual(self.nag("pending").stdout, "", "no identity at all")
        self.assertEqual(self.nag("pending", env={"CODEX_THREAD_ID": "th_1"}).stdout, "")
        self.assertIn("[nag #1 answered]", self.pending("sess_A"))

    def test_pending_reaches_a_claude_chat_outside_herdr(self):
        self.nag("add", "Outside herdr", env=self.claude_env(herdr=False))
        self.nag("done", "1")
        self.assertEqual(self.record(1)["wake"]["result"], "no_route")
        out = self.pending(herdr=False)
        self.assertIn("[nag #1 answered]", out)
        self.assertIn("nag inbox --id 1", out)

    def test_pending_never_fails_on_bad_state(self):
        missing = {"NAG_HOME": str(Path(self.tmp.name) / "nowhere")}
        result = self.nag("pending", env={**self.claude_env(), **missing})
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse((Path(self.tmp.name) / "nowhere").exists(), "pending creates no folders")
        self.open_inbox()
        self.nag("add", "Good one", env=self.claude_env())
        self.nag("done", "1")
        folder = Path(self.env["NAG_HOME"]) / "nags"
        (folder / "5.json").write_text("{not json")
        (folder / "6.json").write_text("[1, 2]")
        (folder / "7.json").write_text(json.dumps({"id": 7}))
        (folder / "8.json").write_text(json.dumps({"id": 8, "status": "answered",
                                                   "source": {"claude_session": "sess_A"}}))
        out = self.pending()
        self.assertIn("[nag #1 answered]", out, "one bad file does not hide the good ones")
        self.assertEqual(self.pending(), "")
        hook_out = self.hook({"session_id": "sess_A", "hook_event_name": "PostToolUse"},
                             env={**self.claude_env(), **missing})
        self.assertEqual(hook_out, "")

    def test_pending_output_is_capped(self):
        self.open_inbox()
        self.nag("add", "Long talk", env=self.claude_env())
        for n in range(12):
            self.nag("ask", "1", f"message {n} " + "x" * 1500)
        out = self.pending()
        self.assertLess(len(out), 9500, "hook context is capped at 10,000 characters")
        self.assertIn("nag inbox --id 1", out)

    def test_hook_feeds_the_main_chat_and_never_a_helper(self):
        self.open_inbox()
        self.nag("add", "Sign in to the console", env=self.claude_env())
        self.nag("done", "1", "done")
        helper = {"session_id": "sess_A", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                  "agent_id": "agent_123", "agent_type": "general-purpose"}
        self.assertEqual(self.hook(helper), "", "a helper's tool call shows nothing")
        self.assertNotIn("pending_shown_at", self.record(1), "and marks nothing as shown")
        main = {"session_id": "sess_A", "hook_event_name": "PostToolUse", "tool_name": "Bash"}
        out = json.loads(self.hook(main))
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("[nag #1 answered]", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(set(out), {"hookSpecificOutput"})
        self.assertEqual(self.hook(main), "", "shown once")
        self.nag("add", "Second", "--another", env=self.claude_env())
        self.nag("ask", "2", "why?")
        prompt = json.loads(self.hook({"session_id": "sess_A", "hook_event_name": "UserPromptSubmit",
                                       "prompt": "hi"}))
        self.assertEqual(prompt["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("Sam replied, NOT an answer", prompt["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.hook({"session_id": "sess_B", "hook_event_name": "PostToolUse"}), "")

    def test_hook_survives_bad_input(self):
        self.open_inbox()
        self.nag("add", "A", env=self.claude_env())
        self.nag("done", "1")
        for bad in ("", "not json", "[]", json.dumps({"hook_event_name": "PostToolUse"}),
                    json.dumps({"session_id": 5, "hook_event_name": "PostToolUse"})):
            self.assertEqual(self.hook(bad), "")
        self.assertNotIn("pending_shown_at", self.record(1))
        broken = {"NAG_HOME": str(Path(self.tmp.name) / "home" / "nags" / "1.json")}  # a file, not a folder
        self.assertEqual(self.hook({"session_id": "sess_A", "hook_event_name": "PostToolUse"}, env=broken), "")

    def test_codex_thread_is_told_inside_its_turn(self):
        self.nag("add", "codex nag", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("done", "1", "fine")
        self.assertEqual(self.record(1)["wake"]["result"], "woken", "Codex is woken through its own queue")
        rollout = "/home/x/.codex/sessions/2026/12/12/rollout-2026-12-12T22-00-00-th_1.jsonl"
        base = {"session_id": "th_1", "hook_event_name": "PostToolUse", "turn_id": "turn_1",
                "transcript_path": rollout, "tool_name": "Bash"}
        self.assertEqual(self.hook({**base, "agent_id": "a1", "agent_type": "worker"}), "", "a helper's call")
        self.assertEqual(self.hook({**base, "transcript_path": rollout.replace("th_1", "th_child")}), "",
                         "a helper thread's own transcript")
        self.assertEqual(self.hook({**base, "session_id": "th_2", "transcript_path": None}), "")
        out = json.loads(self.hook(base))
        context = out["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(out, {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}},
                         "only the fields Codex accepts")
        self.assertIn("[nag #1 answered]", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.hook(base), "", "shown once")
        self.assertEqual(self.record(1)["status"], "answered", "still unread for nag inbox")
        self.assertIn("fine", self.nag("inbox", env={"CODEX_THREAD_ID": "th_1"}).stdout)
        # The command form, from a Codex shell: its own thread only.
        self.nag("add", "second", env={"CODEX_THREAD_ID": "th_1"})
        self.nag("ask", "2", "which", "one?")
        self.assertEqual(self.nag("pending", env={"CODEX_THREAD_ID": "th_2"}).stdout, "")
        mine = self.nag("pending", env={"CODEX_THREAD_ID": "th_1"}).stdout
        self.assertIn("[nag #2: Sam replied, NOT an answer]", mine)
        self.assertEqual(self.nag("pending", env={"CODEX_THREAD_ID": "th_1"}).stdout, "")

    def test_wake_words_name_the_in_turn_route(self):
        self.state["codex"] = {"rc": 1, "stderr": "Error: no app-server daemon"}
        self.save_state()
        self.nag("add", "codex nag", env={"CODEX_THREAD_ID": "th_1"})
        self.assertIn("could not reach the agent", self.nag("done", "1").stdout)
        self.nag("add", "claude outside herdr", env=self.claude_env(herdr=False))
        self.assertIn("inside its turn", self.nag("done", "2").stdout)
        self.nag("add", "nobody")
        self.assertIn("next time it checks", self.nag("done", "3").stdout)

    def test_guide_says_claude_is_told_inside_its_turn(self):
        guide = self.nag("guide").stdout
        self.assertIn("inside your turn", guide)
        self.assertIn("nag inbox", guide)

    def test_add_survives_slow_or_failing_notifications(self):
        self.state["moshi-hook"] = {"sleep": 5}
        self.state["herdr"] = {"rc": 3}
        self.save_state()
        result = self.nag("add", "still works", env={"HERDR_ENV": "1"})
        self.assertIn("Nag #1 sent to Sam", result.stdout)
        self.assertTrue(self.calls("moshi-hook"))


    # --- the person's name and the board hint ---

    def test_without_a_name_agents_read_the_user(self):
        env = {"NAG_OWNER": ""}
        self.assertIn("Nag #1 sent to the user.", self.nag("add", "Check it", "--kind", "check", env=env).stdout)
        self.nag("done", "1", "looks", "right", env=env)
        self.assertIn('The user checked it and says: "looks right".',
                      self.nag("inbox", "--id", "1", env=env).stdout)

    def test_name_command_saves_the_name_and_agents_use_it(self):
        env = {"NAG_OWNER": ""}
        self.assertIn('Agents call you "the user"', self.nag("name", env=env).stdout)
        out = self.nag("name", "Alex", " Smith ", env=env).stdout
        self.assertIn('Agents now call you "Alex Smith"', out)
        config = Path(self.env["NAG_CONFIG"]).read_text()
        self.assertEqual(config, 'owner = "Alex Smith"\n')
        self.assertIn("Nag #1 sent to Alex Smith.", self.nag("add", "Do it", env=env).stdout)
        self.assertIn("Whenever you ask Alex Smith to do, look at", self.nag("guide", env=env).stdout)
        self.assertNotEqual(self.nag("name", "x" * 41, env=env, check=False).returncode, 0)

    def test_name_command_keeps_other_settings(self):
        Path(self.env["NAG_CONFIG"]).write_text('board_hint = "Ctrl+B then A to open"\n')
        self.nag("name", "Alex", env={"NAG_OWNER": ""})
        config = Path(self.env["NAG_CONFIG"]).read_text()
        self.assertIn('board_hint = "Ctrl+B then A to open"', config)
        self.assertIn('owner = "Alex"', config)

    def test_banner_is_the_logo_with_the_name_beside_it(self):
        code = ("from nag.brand import banner, banner_text; lines = banner('psst... Sam?'); "
                "print(len(lines)); print(banner_text('psst... Sam?'))")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env,
                             check=True).stdout.splitlines()
        self.assertEqual(out[0], "4", "8 rows of pixels, two per line")
        self.assertTrue(out[2].endswith("psst... Sam?"))
        self.assertTrue(all(len(line) <= 42 for line in out[1:] if "psst" not in line))
        self.assertNotIn("█", self.nag("guide").stdout, "agents reading the guide get no banner")

    def test_status_is_one_line_and_empty_when_nothing_waits(self):
        self.assertEqual(self.nag("status").stdout, "")
        self.nag("add", "First")
        self.nag("add", "Second", "--another")
        self.assertEqual(self.nag("status").stdout, "nag: 2 waiting\n")
        self.nag("done", "1")
        self.nag("done", "2")
        self.assertEqual(self.nag("status").stdout, "")

    def test_nag_suggests_setting_a_name_until_one_is_set(self):
        tip = "Tip: set your name and connect your agents with: nag setup"
        self.assertIn(tip, self.nag(env={"NAG_OWNER": ""}).stdout)
        self.assertNotIn(tip, self.nag().stdout)
        self.nag("name", "Alex", env={"NAG_OWNER": ""})
        self.assertNotIn(tip, self.nag(env={"NAG_OWNER": ""}).stdout)
        self.assertIn('ask me what name agents', self.nag("setup-prompt").stdout)

    def setup_home(self, claude=True, codex=True, opencode=True):
        """A home folder with the given agent tools in it, and no agent programs on the PATH."""
        home = Path(self.tmp.name) / "person"
        for wanted, folder in ((claude, ".claude"), (codex, ".codex"), (opencode, ".config/opencode")):
            if wanted:
                (home / folder).mkdir(parents=True, exist_ok=True)
        home.mkdir(exist_ok=True)
        self.env = {k: v for k, v in self.env.items()
                    if k not in ("CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "NAG_HERDR_BIN")}
        self.env.update(HOME=str(home), PATH=os.path.dirname(sys.executable) + ":/usr/bin:/bin",
                        NAG_CONFIG=str(home / ".config/nag/config.toml"), NAG_OWNER="")
        return home

    def setup(self, *args, answers="", cwd=None):
        result = subprocess.run([*NAG, "setup", *args], input=answers, capture_output=True, text=True,
                                env=self.env, cwd=cwd or self.tmp.name, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_setup_connects_each_tool_once_and_undo_takes_it_out(self):
        home = self.setup_home()
        claude_md, settings = home / ".claude/CLAUDE.md", home / ".claude/settings.json"
        hooks, opencode = home / ".codex/hooks.json", home / ".config/opencode/opencode.json"
        claude_md.write_text("# My rules\n\nBe kind.\n")
        mine = {"permissions": {"allow": ["Bash(git:*)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "my-hook"}]}]}}
        settings.write_text(json.dumps(mine))
        hooks.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "codex-hook"}]}]}}))
        opencode.write_text(json.dumps({"permission": {"bash": {"*": "ask"}}}))
        before = {path: path.read_text() for path in (claude_md, settings, hooks, opencode)}

        out = self.setup(answers="Alex\ny\ny\ny\n")
        self.assertIn('Saved: agents call you "Alex"', out)
        self.assertIn("open /hooks and trust", out)
        self.assertIn('owner = "Alex"', (home / ".config/nag/config.toml").read_text())
        for path in (claude_md, home / ".codex/AGENTS.md", home / ".config/opencode/AGENTS.md"):
            self.assertIn("## Asking me for things (nag)", path.read_text())
        self.assertTrue(claude_md.read_text().startswith("# My rules\n\nBe kind.\n\n<!-- nag:start -->"))
        claude = json.loads(settings.read_text())
        self.assertEqual(claude["permissions"]["allow"], ["Bash(git:*)", "Bash(nag:*)"])
        for data in (claude, json.loads(hooks.read_text())):
            for event in ("PostToolUse", "Stop", "UserPromptSubmit"):
                # nag-hook's full path when it is on the PATH, as agent tools may not have that PATH.
                self.assertTrue(data["hooks"][event][-1]["hooks"][0]["command"].endswith("nag-hook"))
        # Existing hooks keep their place: Codex trusts each hook by its position.
        self.assertEqual(claude["hooks"]["Stop"][0]["hooks"][0]["command"], "my-hook")
        self.assertEqual(json.loads(hooks.read_text())["hooks"]["Stop"][0]["hooks"][0]["command"], "codex-hook")
        self.assertEqual(json.loads(opencode.read_text())["permission"]["bash"],
                         {"*": "ask", "nag": "allow", "nag *": "allow"})
        backups = sorted(p.name.split(".nag-backup-")[0] for p in home.rglob("*.nag-backup-*"))
        self.assertEqual(backups, ["CLAUDE.md", "hooks.json", "opencode.json", "settings.json"])
        self.assertEqual(json.loads(next(home.rglob("settings.json.nag-backup-*")).read_text()), mine)

        after = {path: path.read_text() for path in (claude_md, settings, hooks, opencode)}
        self.assertEqual(self.setup(answers="\n").count("Already set up."), 3)
        self.assertEqual({path: path.read_text() for path in after}, after)

        out = self.setup("--undo", answers="y\ny\ny\n")
        self.assertEqual(claude_md.read_text(), before[claude_md])
        for path in (settings, hooks, opencode):
            self.assertEqual(json.loads(path.read_text()), json.loads(before[path]))
        self.assertNotIn("nag", (home / ".codex/AGENTS.md").read_text())

    def test_setup_updates_its_own_block_to_new_wording(self):
        home = self.setup_home(codex=False, opencode=False)
        old = "<!-- nag:start -->\n## Asking me for things (nag)\n\nOld wording.\n<!-- nag:end -->\n"
        (home / ".claude/CLAUDE.md").write_text("# Mine\n\n" + old + "\nMore of mine.\n")
        out = self.setup("--yes")
        self.assertIn("update the nag block in ~/.claude/CLAUDE.md", out)
        text = (home / ".claude/CLAUDE.md").read_text()
        self.assertNotIn("Old wording.", text)
        self.assertIn("whether or not your work waits on it", " ".join(text.split()))
        self.assertTrue(text.startswith("# Mine\n\n<!-- nag:start -->") and text.endswith("\nMore of mine.\n"))
        self.assertNotIn("update the nag block", self.setup("--yes"))

    def test_setup_changes_nothing_without_a_yes(self):
        home = self.setup_home(codex=False, opencode=False)
        out = self.setup(answers="\nn\n")
        self.assertIn("Skipped.", out)
        self.assertIn("Not found on this computer: skipped.", out)
        self.assertEqual(list(home.rglob("*.md")) + list(home.rglob("*.json")), [])
        self.setup(answers="")  # no answers at all, as when nothing is typed: still no changes
        self.assertEqual(list(home.rglob("*.json")), [])

    def test_setup_leaves_a_hand_made_setup_alone(self):
        home = self.setup_home(opencode=False)
        (home / ".claude/CLAUDE.md").write_text("When stuck, add a nag.\n")
        group = [{"hooks": [{"type": "command", "command": "python3 ~/scripts/nag-pending-hook.py"}]}]
        settings = {"permissions": {"allow": ["Bash(nag add:*)"]},
                    "hooks": {event: group for event in ("PostToolUse", "Stop", "UserPromptSubmit")}}
        (home / ".claude/settings.json").write_text(json.dumps(settings))
        (home / ".codex/hooks.json").write_text("{ // comments are not plain JSON\n}")
        out = self.setup("--yes")
        self.assertIn("~/.claude/CLAUDE.md already mentions nag: left as it is.", out)
        self.assertIn("~/.codex/hooks.json could not be read as plain JSON", out)
        self.assertEqual(json.loads((home / ".claude/settings.json").read_text()), settings)
        self.assertEqual((home / ".claude/CLAUDE.md").read_text(), "When stuck, add a nag.\n")
        self.assertIn("Bash(nag add:*)", out + json.dumps(settings))
        out = self.setup("--undo", "--yes")
        self.assertIn("mentions nag, but nag setup did not add it: left as it is.", out)
        self.assertEqual((home / ".claude/CLAUDE.md").read_text(), "When stuck, add a nag.\n")

    def test_setup_for_one_project_uses_that_folders_instructions(self):
        self.setup_home()
        project = Path(self.tmp.name) / "project"
        project.mkdir()
        (project / "CLAUDE.md").write_text("@AGENTS.md\n")
        out = self.setup("--project", "--yes", "--name", "Robin", cwd=project)
        self.assertIn("- add the nag block to", out)
        # Files that did not exist are created without backups, even when two changes touch one.
        self.assertEqual(list(Path(self.env["HOME"]).rglob("*.nag-backup-*")), [])
        self.assertIn("Bash(nag:*)", (Path(self.env["HOME"]) / ".claude/settings.json").read_text())
        self.assertEqual((project / "AGENTS.md").read_text().count("<!-- nag:start -->"), 1)
        self.assertEqual((project / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        self.assertFalse((Path(self.env["HOME"]) / ".claude/CLAUDE.md").exists())
        self.assertIn('owner = "Robin"', Path(self.env["NAG_CONFIG"]).read_text())

    # ---------- nag setup and Herdr ----------

    def herdr_home(self, config=None, program=True):
        """A home folder with Herdr (its program, and its config file when `config` is given) and no agent tools."""
        home = self.setup_home(claude=False, codex=False, opencode=False)
        if program:
            self.env["NAG_HERDR_BIN"] = str(self.bin / "herdr")
        path = home / ".config/herdr/config.toml"
        if config is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(config)
        return home, path

    @staticmethod
    def nag_keys(data):
        return [entry for entry in data.get("keys", {}).get("command", []) if "nag" in entry.get("command", "")]

    @staticmethod
    def nag_counts(data):
        return [entry for entry in data.get("ui", {}).get("tab_bar_right", [])
                if "nag" in str(entry.get("command", ""))]

    def without_nag(self, data):
        """The parsed config without what nag setup adds, to compare with the config before."""
        data = json.loads(json.dumps(data))
        keys = data.get("keys", {})
        if "command" in keys:
            keys["command"] = [entry for entry in keys["command"] if "nag" not in entry.get("command", "")]
            if not keys["command"]:
                del keys["command"]
            if not keys:
                del data["keys"]
        ui = data.get("ui", {})
        if "tab_bar_right" in ui:
            ui["tab_bar_right"] = [e for e in ui["tab_bar_right"] if "nag" not in str(e.get("command", ""))]
            if not ui["tab_bar_right"]:
                del ui["tab_bar_right"]
            if not ui:
                del data["ui"]
        return data

    def nag_config(self):
        path = Path(self.env["NAG_CONFIG"])
        return path.read_text() if path.exists() else ""

    def assert_one_key_and_count(self, path, prefix_words="Ctrl+B"):
        import tomllib
        data = tomllib.loads(path.read_text())
        keys, counts = self.nag_keys(data), self.nag_counts(data)
        self.assertEqual(len(keys), 1, path.read_text())
        self.assertEqual({k: v for k, v in keys[0].items() if k != "command"},
                         {"key": "prefix+a", "type": "popup", "description": "nag board",
                          "width": "90%", "height": "90%"})
        self.assertTrue(keys[0]["command"].endswith("nag board"))
        self.assertEqual(len(counts), 1, path.read_text())
        self.assertEqual({k: v for k, v in counts[0].items() if k != "command"},
                         {"type": "command", "interval_seconds": 5, "timeout_seconds": 2})
        self.assertTrue(counts[0]["command"].endswith("nag status"))
        return data

    def test_setup_skips_herdr_when_it_is_not_there(self):
        home = self.setup_home(claude=False, codex=False, opencode=False)
        out = self.setup("--yes")
        self.assertIn("Herdr\nNot found on this computer: skipped.", out)
        self.assertFalse((home / ".config/herdr").exists())
        self.assertNotIn("board_hint", self.nag_config())
        self.assertEqual(self.calls("herdr"), [])

    def test_setup_gives_a_new_herdr_user_the_key_and_the_count(self):
        home, path = self.herdr_home()
        out = self.setup(answers="\n\n")  # Enter at the name, Enter at Herdr's question: yes
        self.assertIn("- add a key: Ctrl+B then A opens the nag board as a pop-up (~/.config/herdr/config.toml)",
                      out)
        self.assertIn("- show the number of waiting nags at the right of the tab bar", out)
        self.assertIn('say "Ctrl+B then A to open"', out)
        self.assertIn("Herdr has reloaded its settings.", out)
        self.assertIn("In Herdr, Ctrl+B then A opens the board", out)
        self.assertIn("Answer it on the board (Ctrl+B then A in Herdr, or nag board)", out)
        self.assertNotIn("restart them", out)  # no agent tool changed
        self.assert_one_key_and_count(path)
        self.assertEqual(list(home.rglob("*.nag-backup-*")), [])  # a new file needs no backup
        self.assertIn('board_hint = "Ctrl+B then A to open"', self.nag_config())
        self.assertIn(["herdr", "config", "check"], self.calls("herdr"))
        self.assertIn(["herdr", "server", "reload-config"], self.calls("herdr"))

        self.nag("add", "First", env={"NAG_OWNER": "Sam"})
        self.assertEqual(self.nag("status").stdout, "nag: 1 waiting · Ctrl+B then A to open\n")

        made, hint = path.read_text(), self.nag_config()
        out = self.setup("--yes")
        self.assertIn("Herdr\nAlready set up.", out)
        self.assertIn("(Ctrl+B then A in Herdr, or nag board)", out)
        self.assertEqual((path.read_text(), self.nag_config()), (made, hint))
        self.assertEqual(list(home.rglob("*.nag-backup-*")), [])

        out = self.setup("--undo", "--yes")
        self.assertIn("- take the nag key and the waiting count out of ~/.config/herdr/config.toml", out)
        self.assertNotIn("nag", path.read_text())
        self.assertNotIn("board_hint", self.nag_config())
        self.assertIn("Nothing to change.", self.setup("--undo", "--yes"))

    def test_setup_adds_under_an_existing_ui_table_and_keeps_every_other_setting(self):
        import tomllib
        mine = textwrap.dedent("""\
            # My Herdr settings
            [keys]
            prefix = "ctrl+a"
            new_tab = "prefix+c"

            [[keys.command]]
            key = "prefix+g"
            type = "popup"
            command = "lazygit"

            [ui]
            sidebar_width = 30

            [ui.toast]
            delivery = "herdr"
            """)
        _, path = self.herdr_home(mine)
        settings = 'owner = "Sam"\nstop_reminder = false\nmystery = 3\n\n[extra]\nwho = "me"\n'
        Path(self.env["NAG_CONFIG"]).parent.mkdir(parents=True, exist_ok=True)
        Path(self.env["NAG_CONFIG"]).write_text(settings)
        out = self.setup("--yes")
        self.assertIn("Ctrl+A then A opens the nag board", out)
        text = path.read_text()
        self.assertTrue(text.startswith(mine.split("[ui]")[0] + "[ui]\n# nag:start\ntab_bar_right = ["), text)
        data = self.assert_one_key_and_count(path)
        self.assertEqual(self.without_nag(data), tomllib.loads(mine))
        self.assertEqual(data["keys"]["command"][0]["command"], "lazygit")
        self.assertEqual(next(path.parent.glob("config.toml.nag-backup-*")).read_text(), mine)
        hint = tomllib.loads(self.nag_config())
        self.assertEqual(hint, {**tomllib.loads(settings), "board_hint": "Ctrl+A then A to open"})

        self.setup("--undo", "--yes")
        self.assertEqual(path.read_text(), mine)
        self.assertEqual(self.nag_config(), settings)

    def test_setup_puts_the_ui_table_in_its_block_when_there_is_none(self):
        import tomllib
        mine = '[keys]\nprefix = "ctrl+b"\n\n[ui.toast]\ndelivery = "herdr"\n'
        _, path = self.herdr_home(mine, program=False)  # Herdr's folder alone counts as found
        self.setup("--yes")
        text = path.read_text()
        self.assertTrue(text.startswith(mine + "\n# nag:start\n"), text)
        self.assertTrue(text.endswith("# nag:end\n"))
        data = self.assert_one_key_and_count(path)
        self.assertEqual(self.without_nag(data), tomllib.loads(mine))
        self.assertIn('board_hint = "Ctrl+B then A to open"', self.nag_config())
        self.setup("--undo", "--yes")
        self.assertEqual(path.read_text(), mine)

    def test_setup_never_rewrites_the_tab_bar_items_a_person_has(self):
        mine = '[ui]\ntab_bar_right = [{ type = "hostname" }]\n'
        _, path = self.herdr_home(mine)
        out = self.setup("--yes")
        self.assertIn("already has items of your own (tab_bar_right)", out)
        self.assertNotIn("show the number of waiting nags", out)
        import tomllib
        data = tomllib.loads(path.read_text())
        self.assertEqual(data["ui"]["tab_bar_right"], [{"type": "hostname"}])
        self.assertEqual(len(self.nag_keys(data)), 1)
        self.setup("--undo", "--yes")
        self.assertEqual(path.read_text(), mine)

    def test_setup_leaves_a_herdr_config_that_mentions_nag_alone(self):
        mine = '[[keys.command]]\nkey = "prefix+n"\ntype = "popup"\ncommand = "nag board"\n'
        home, path = self.herdr_home(mine)
        out = self.setup("--yes")
        self.assertIn("~/.config/herdr/config.toml already mentions nag: left as it is.", out)
        self.assertEqual(path.read_bytes(), mine.encode())
        self.assertNotIn("board_hint", self.nag_config())
        out = self.setup("--undo", "--yes")
        self.assertIn("mentions nag, but nag setup did not add it: left as it is.", out)
        self.assertEqual(path.read_bytes(), mine.encode())
        self.assertEqual(list(home.rglob("*.nag-backup-*")), [])

    def test_setup_does_not_take_a_key_that_is_in_use(self):
        mine = '[keys]\nnew_tab = "prefix+a"\n'
        _, path = self.herdr_home(mine)
        out = self.setup("--yes")
        self.assertIn("prefix+a is already used in ~/.config/herdr/config.toml", out)
        import tomllib
        data = tomllib.loads(path.read_text())
        self.assertEqual(self.nag_keys(data), [])
        self.assertEqual(len(self.nag_counts(data)), 1)  # the count needs no key
        self.assertNotIn("board_hint", self.nag_config())
        self.assertNotIn("Ctrl+B then A", out)

    def test_setup_leaves_a_herdr_config_it_cannot_read(self):
        mine = "[ui\nbroken = \n"
        _, path = self.herdr_home(mine)
        out = self.setup("--yes")
        self.assertIn("~/.config/herdr/config.toml could not be read as TOML, so nag did not change it.", out)
        self.assertEqual(path.read_bytes(), mine.encode())
        self.assertNotIn("board_hint", self.nag_config())

    def test_setup_puts_herdrs_config_back_when_herdr_rejects_it(self):
        mine = '[keys]\nprefix = "ctrl+b"\n'
        home, path = self.herdr_home(mine)
        self.state = {"herdr": {"reject": "nag"}}
        self.save_state()
        out = self.setup("--yes")
        self.assertIn("Herdr reported a problem with the new setting, so nag put the file back as it was", out)
        self.assertEqual(path.read_bytes(), mine.encode())
        self.assertEqual(list(home.rglob("*.nag-backup-*")), [])
        self.assertNotIn("board_hint", self.nag_config())
        self.assertNotIn("opens the board", out)
        self.assertNotIn(["herdr", "server", "reload-config"], self.calls("herdr"))

        # A file setup would have created is not left behind either.
        path.unlink()
        self.setup("--yes")
        self.assertFalse(path.exists())

    def test_setup_changes_nothing_in_herdr_without_a_yes(self):
        mine = '[keys]\nprefix = "ctrl+b"\n'
        home, path = self.herdr_home(mine)
        out = self.setup(answers="\nn\n")
        self.assertIn("Skipped.", out)
        self.assertEqual(path.read_bytes(), mine.encode())
        self.assertNotIn("board_hint", self.nag_config())
        self.assertEqual(list(home.rglob("*.nag-backup-*")), [])
        self.setup(answers="")  # nothing typed at all
        self.assertEqual(path.read_bytes(), mine.encode())

    def test_setup_keeps_a_board_hint_the_person_set(self):
        _, path = self.herdr_home()
        Path(self.env["NAG_CONFIG"]).parent.mkdir(parents=True, exist_ok=True)
        Path(self.env["NAG_CONFIG"]).write_text('board_hint = "Press F1"\n')
        out = self.setup("--yes")
        self.assertNotIn("say \"Ctrl+B", out)
        self.assertEqual(self.nag_config(), 'board_hint = "Press F1"\n')
        self.assert_one_key_and_count(path)

    def test_undo_leaves_a_hint_the_person_changed(self):
        _, path = self.herdr_home()
        self.setup("--yes")
        config = Path(self.env["NAG_CONFIG"])
        config.write_text(config.read_text().replace("Ctrl+B then A to open", "Press F1"))
        self.setup("--undo", "--yes")
        self.assertIn('board_hint = "Press F1"', self.nag_config())
        self.assertNotIn("nag", path.read_text())

    def test_setup_says_when_herdr_is_not_running(self):
        _, path = self.herdr_home()
        self.state = {"herdr": {"reload_error": "server_not_running"}}
        self.save_state()
        out = self.setup(answers="Robin\n\n")
        # nag's config file was made a moment ago for the name: no backup of it to wonder about.
        self.assertEqual(list(Path(self.env["HOME"]).rglob("*.nag-backup-*")), [])
        self.assertIn('owner = "Robin"', self.nag_config())
        self.assertNotIn("reloaded", out)
        self.assertIn("Herdr is not running now: it uses the new settings when it starts.", out)
        self.assert_one_key_and_count(path)

    def test_status_says_how_to_open_the_board_when_a_hint_is_set(self):
        self.nag("add", "First")
        self.assertEqual(self.nag("status").stdout, "nag: 1 waiting\n")
        self.assertEqual(self.nag("status", env={"NAG_BOARD_HINT": "Ctrl+B then A to open"}).stdout,
                         "nag: 1 waiting · Ctrl+B then A to open\n")
        self.nag("done", "1")
        self.assertEqual(self.nag("status", env={"NAG_BOARD_HINT": "Ctrl+B then A to open"}).stdout, "")

    def test_versions_match(self):
        import tomllib
        root = SRC.parent
        package = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
        plugin = tomllib.loads((root / "herdr-plugin.toml").read_text())["version"]
        code = re.search(r'__version__ = "(.+)"', (SRC / "nag/__init__.py").read_text()).group(1)
        self.assertEqual({package, plugin, code}, {package})
        self.assertEqual(self.nag("--version").stdout, f"nag {package}\n")
        self.assertIn(f"## {package}", (root / "CHANGELOG.md").read_text())

    def test_setup_prompt_carries_the_agents_block_and_the_docs_match_it(self):
        out = self.nag("setup-prompt").stdout
        block = subprocess.run([sys.executable, "-c", "from nag.guide import AGENTS_BLOCK; print(AGENTS_BLOCK)"],
                               capture_output=True, text=True, env=self.env, check=True).stdout.rstrip("\n")
        indented = "\n".join("     " + line if line else "" for line in block.splitlines())
        self.assertIn(indented, out)
        for step in ("nag guide", "Bash(nag:*)", "nag-hook", "/hooks", "nag inbox", "backup", "herdr config check",
                     "tab_bar_right", "board_hint", "herdr server reload-config"):
            self.assertIn(step, out)
        docs = Path(SRC).parent / "docs"
        for page in ("setup.md", "agents.md"):
            self.assertIn("```markdown\n" + block + "\n```", (docs / page).read_text(), page)

    def test_a_nag_is_owed_for_any_ask_not_only_a_blocking_one(self):
        block = subprocess.run([sys.executable, "-c", "from nag.guide import AGENTS_BLOCK; print(AGENTS_BLOCK)"],
                               capture_output=True, text=True, env=self.env, check=True).stdout
        guide = self.nag("guide").stdout
        for text in (" ".join(block.split()), " ".join(guide.split())):
            self.assertIn("whether or not your work waits on it", text)
            self.assertIn("Progress updates and FYIs need none", text)
        self.assertNotIn("stuck waiting", guide)
        docs = Path(SRC).parent / "docs"
        for page in ("agents.md", "how-it-works.md", "setup.md"):
            self.assertIn("OpenCode has no end-of-turn hook", " ".join((docs / page).read_text().split()), page)

    def test_herdr_popup_says_how_to_open_the_board(self):
        self.nag("add", "First", env=self.herdr_env())
        toast = [c for c in self.calls("herdr") if c[1:3] == ["notification", "show"]][-1]
        self.assertEqual(toast[toast.index("--body") + 1], "First  (open it with: nag board)")
        Path(self.env["NAG_CONFIG"]).write_text('board_hint = "Ctrl+B then A to open"\n')
        self.nag("add", "Second", "--another", env=self.herdr_env())
        toast = [c for c in self.calls("herdr") if c[1:3] == ["notification", "show"]][-1]
        self.assertEqual(toast[toast.index("--body") + 1], "Second  (Ctrl+B then A to open)")

if __name__ == "__main__":
    unittest.main()
