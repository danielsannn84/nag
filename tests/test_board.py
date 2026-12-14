"""Headless tests for the nag board (needs the "board" extra, Textual)."""

import asyncio
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
TMP = tempfile.mkdtemp(prefix="nag-board-test-")
atexit.register(shutil.rmtree, TMP, True)
os.environ.update(NAG_HOME=TMP, NAG_OWNER="Sam", NAG_CONFIG=os.path.join(TMP, "config.toml"),
                  NAG_MOSHI_BIN="/bin/true", NAG_HERDR_BIN="/bin/false",
                  NAG_OPENCODE_BIN="/bin/false", NAG_CODEX_BIN="/bin/false")
# No chat identity or wake route of the chat running these tests may reach nag (its inbox socket,
# Codex thread, OpenCode session or Herdr pane).
for key in [key for key in os.environ
            if key.startswith(("CLAUDE_CODE_", "CODEX_", "OPENCODE_", "HERDR_")) or key == "CLAUDECODE"]:
    os.environ.pop(key, None)

sys.path.insert(0, str(SRC))
from nag import board  # noqa: E402  (after NAG_HOME is set)


def add(*args):
    subprocess.run([sys.executable, "-m", "nag", "add", *args, "--another"], check=True,
                   capture_output=True, env={**os.environ, "PYTHONPATH": str(SRC)})


def rec(n):
    return json.loads((Path(TMP) / "nags" / f"{n}.json").read_text())


class BoardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        add("Sign in to the console for the admin role", "--why", "Needed for a staging read.")
        add("Check the Manager screen", "--kind", "check")
        add("Deploy release 24", "--kind", "approve", "--approve-phrase", "deploy release 24")
        add("Something to decline")

    def run_board(self, script, size=(110, 40)):
        async def go():
            app = board.NagBoard()
            async with app.run_test(size=size) as pilot:
                await pilot.pause()
                await script(app, pilot)
                await app.workers.wait_for_complete()
                await pilot.pause()
        asyncio.run(go())

    def card(self, app, n):
        return next(c for c in app.query(board.Card) if c.item["id"] == n)

    def test_0_board_opens_in_the_nag_theme(self):
        from nag.brand import AMBER

        async def script(app, pilot):
            self.assertEqual(app.theme, "nag")
            self.assertEqual(app.current_theme.primary, AMBER)
            # The terminal's own background, so the board matches the terminal it runs in.
            self.assertEqual(app.current_theme.background, "ansi_default")
            self.assertTrue(app.ansi_color)
            self.assertEqual((Path(TMP) / "theme").read_text(), "nag")
        self.run_board(script)

    def test_1_cards_and_counts(self):
        async def script(app, pilot):
            self.assertEqual(len(app.query(board.Card)), 4)
            self.assertIn("4 waiting on you", str(app.query_one("#top").render()))
            # Every kind: its tick, one Reply, Decline and Details (Sam, 12 Dec: one Reply button).
            for n, tick in ((1, "Done"), (2, "Looks right"), (3, "Approve…")):
                labels = [str(b.label) for b in self.card(app, n).query("Button")]
                self.assertEqual(labels, [tick, "Reply", "Decline", "Details"])
        self.run_board(script)

    def test_2_approve_needs_exact_words(self):
        async def script(app, pilot):
            self.card(app, 3).focus()
            await pilot.press("enter")
            await pilot.pause()
            send = app.screen.query_one("#send")
            await pilot.press(*"yes")
            await pilot.pause()
            self.assertTrue(send.disabled)
            await pilot.press("enter")
            await pilot.pause()
            self.assertEqual(rec(3)["status"], "open")
            await pilot.press(*["backspace"] * 3, *"Deploy release 24")
            await pilot.pause()
            self.assertFalse(send.disabled)
            await pilot.press("enter")
            await pilot.pause()
        self.run_board(script)
        self.assertEqual(rec(3)["status"], "answered")

    def test_3_check_reply_needs_words_then_sends_and_stays_open(self):
        # "Something's wrong" became Reply (Sam, 12 Dec): the problem goes to the agent, the nag stays open.
        async def script(app, pilot):
            self.card(app, 2).focus()
            await pilot.press("v")
            await pilot.pause()
            labels = [str(b.label) for b in app.screen.query("Button")]
            self.assertEqual(labels, ["Looks right", "Reply", "Decline"])
            await pilot.press("escape")
            await pilot.pause()
            card = self.card(app, 2)
            reply = next(b for b in card.query("Button") if b.name == "reply")
            reply.press()
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen)
            self.assertIn("This is not an answer", self.texts(app.screen))
            self.assertTrue(app.screen.query_one("#send").disabled)
            await pilot.press("enter")  # nothing typed: must not send
            await pilot.pause()
            self.assertNotIn("conversation", rec(2))
            await pilot.press(*"menu missing")
            await pilot.press("enter")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual((rec(2)["status"], rec(2)["outcome"]), ("open", None))
            self.assertIn("you replied · waiting for the agent", self.texts(self.card(app, 2)))
            # The tick still closes it afterwards.
            self.card(app, 2).focus()
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
        self.run_board(script)
        self.assertEqual([(m["by"], m["text"]) for m in rec(2)["conversation"]], [("person", "menu missing")])
        self.assertEqual((rec(2)["status"], rec(2)["reply"]), ("answered", "Looks right"))

    def test_4_done_with_note_and_cancel(self):
        async def script(app, pilot):
            self.card(app, 1).focus()
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            self.assertEqual(rec(1)["status"], "open")
            self.card(app, 1).focus()
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press(*"used the admin role")
            await pilot.press("enter")
            await pilot.pause()
        self.run_board(script)
        self.assertEqual((rec(1)["status"], rec(1)["reply"]), ("answered", "used the admin role"))

    def test_5_decline_and_details(self):
        async def script(app, pilot):
            self.card(app, 4).focus()
            await pilot.press("v")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.DetailsScreen)
            await pilot.press("x")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen)
            await pilot.press(*"not now", "enter")
            await pilot.pause()
        self.run_board(script)
        self.assertEqual((rec(4)["outcome"], rec(4)["reply"]), ("declined", "not now"))

    def test_6_answered_toggle_and_help(self):
        async def script(app, pilot):
            self.assertEqual(len(app.query(board.Card)), 0)
            await pilot.press("a")
            await pilot.pause()
            self.assertEqual(len(app.query(board.Card)), 4)
            await pilot.press("question_mark")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.HelpScreen)
        self.run_board(script)

    def test_7_long_answer_kept_whole(self):
        add("Long note")
        long_text = "word " * 120

        async def script(app, pilot):
            self.card(app, 5).focus()
            await pilot.press("enter")
            await pilot.pause()
            app.screen.query_one("#answer").insert(long_text)
            await pilot.press("enter")
            await pilot.pause()
        self.run_board(script, size=(60, 30))
        self.assertEqual(rec(5)["reply"], long_text.strip())

    def texts(self, widget):
        return " ".join(str(s.render()) for s in widget.query("Static"))

    def test_8_reply_from_the_card_keeps_it_open(self):
        add("Pick a branch")  # nag 6

        async def script(app, pilot):
            card = self.card(app, 6)
            ask = next(b for b in card.query("Button") if b.name == "reply")
            self.assertEqual(str(ask.label), "Reply")
            card.focus()
            await pilot.pause()
            self.assertEqual(app.screen.active_bindings["r"].binding.description, "Reply")
            self.assertTrue(app.screen.active_bindings["r"].binding.show, "the Reply key is in the footer")
            await pilot.press("r")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen)
            self.assertTrue(app.screen.query_one("#send").disabled)
            await pilot.press("enter")  # nothing typed: must not send
            await pilot.pause()
            self.assertNotIn("conversation", rec(6))
            await pilot.press(*"which branch?", "enter")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(rec(6)["status"], "open")
            card = self.card(app, 6)
            self.assertIn("you replied · waiting for the agent", self.texts(card))
            self.assertIn("which branch?", self.texts(card))
            subprocess.run([sys.executable, "-m", "nag", "reply", "6", "the staging one"], check=True,
                           capture_output=True, env={**os.environ, "PYTHONPATH": str(SRC)})
            await app.tick()  # the board's normal 2-second refresh, not a forced redraw
            await pilot.pause()
            card = self.card(app, 6)
            self.assertIn("agent replied · your turn", self.texts(card))
            self.assertIn("the staging one", self.texts(card))
        self.run_board(script)
        self.assertEqual([m["by"] for m in rec(6)["conversation"]], ["person", "agent"])
        self.assertEqual((rec(6)["status"], rec(6)["outcome"]), ("open", None))

    def test_9_reply_from_details_at_phone_width_then_answer(self):
        async def script(app, pilot):
            self.card(app, 6).focus()
            await pilot.press("v")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.DetailsScreen)
            body = self.texts(app.screen)
            self.assertIn("which branch?", body)
            self.assertIn("the staging one", body)
            self.assertIn("Reply", [str(b.label) for b in app.screen.query("Button")])
            self.assertEqual(app.screen.active_bindings["r"].binding.description, "Reply")
            self.assertTrue(app.screen.active_bindings["r"].binding.show, "the Reply key is in the footer")
            await pilot.press("r")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen)
            app.screen.query_one("#answer").insert("and the room? " + "long words " * 40)
            await pilot.press("enter")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(rec(6)["status"], "open")
            self.card(app, 6).focus()
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press(*"used room two", "enter")
            await pilot.pause()
        self.run_board(script, size=(50, 40))
        record = rec(6)
        self.assertEqual((record["status"], record["reply"]), ("answered", "used room two"))
        self.assertEqual([m["by"] for m in record["conversation"]], ["person", "agent", "person"])

        async def answered(app, pilot):
            await pilot.press("a")
            await pilot.pause()
            self.assertIn("long words", self.texts(self.card(app, 6)), "the trail stays on the answered card")
        self.run_board(answered)

    def test_a_keys_work_as_capitals_too(self):
        """The help shows the keys as capitals, and Caps Lock may be on: R, X, V, A and Q all work."""
        add("A nag for the capital keys")

        async def script(app, pilot):
            card = next(c for c in app.query(board.Card) if c.item["title"] == "A nag for the capital keys")
            card.focus()
            await pilot.press("V")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.DetailsScreen)
            await pilot.press("R")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen, "capital R replies from Details")
            await pilot.press("escape")
            await pilot.pause()
            card.focus()
            await pilot.press("V")
            await pilot.pause()
            await pilot.press("X")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen, "capital X declines from Details")
            await pilot.press("escape")
            await pilot.pause()
            card.focus()
            await pilot.press("V")
            await pilot.pause()
            await pilot.press("V")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, board.DetailsScreen, "capital V closes Details")
            card.focus()
            await pilot.press("R")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen, "capital R replies from the card")
            await pilot.press("escape")
            await pilot.pause()
            shown = len(app.query(board.Card))
            await pilot.press("A")
            await pilot.pause()
            self.assertGreater(len(app.query(board.Card)), shown, "capital A shows the answered nags")
        self.run_board(script)

    def test_b_details_of_an_answered_nag_offers_no_dead_keys(self):
        """Nothing can be answered, declined or replied to on a nag that is no longer open, so its
        Details neither shows nor accepts those keys."""
        async def script(app, pilot):
            await pilot.press("a")
            await pilot.pause()
            self.card(app, 6).focus()
            await pilot.press("v")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.DetailsScreen)
            self.assertEqual(app.screen.item["status"], "answered")
            offered = set(app.screen.active_bindings)
            self.assertFalse(offered & {"r", "R", "x", "X", "enter"}, offered)
            self.assertIn("v", offered)
            await pilot.press("r")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.DetailsScreen)
            await pilot.press("v")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, board.DetailsScreen)
        self.run_board(script)

    def test_c_arrows_move_between_nags(self):
        """Up and down change the selected nag (the list's own scroll keys used to take them)."""
        for n in range(1, 11):
            add(f"Arrow nag {n}")

        def selected(app):
            return next((node for node in (app.focused, *getattr(app.focused, "ancestors", ()))
                         if isinstance(node, board.Card)), None) if app.focused else None

        async def script(app, pilot):
            cards = list(app.query(board.Card))
            self.assertGreater(len(cards), 8)
            self.assertIs(selected(app), cards[0])
            self.assertIn("more below", str(app.query_one("#top").render()))
            await pilot.press("down")
            self.assertIs(selected(app), cards[1], "down selects the next nag")
            await pilot.press("up")
            self.assertIs(selected(app), cards[0], "up selects the one before")
            await pilot.press("up")
            self.assertIs(selected(app), cards[0], "at the top it stays")

            # A click in the list's gap does not take the selection away.
            await pilot.click("#cards", offset=(0, 0))
            await pilot.press("down")
            self.assertIsNotNone(selected(app), "after a click in the gap an arrow still selects a nag")
            app.set_focus(None)
            await pilot.press("down")
            self.assertIs(selected(app), cards[0], "with nothing selected, an arrow selects the first")

            # Moving down keeps the selected nag on screen; at the bottom it stays.
            box = app.query_one("#cards")
            await pilot.press(*["down"] * (len(cards) + 2))
            await pilot.pause()
            self.assertIs(selected(app), cards[-1])
            self.assertGreater(box.scroll_y, 0, "the list scrolled")
            self.assertNotIn("more below", str(app.query_one("#top").render()))
            region = cards[-1].virtual_region
            self.assertGreaterEqual(region.y, box.scroll_y)
            self.assertLessEqual(region.bottom, box.scroll_y + box.scrollable_content_region.height + 1)

            # In Details the arrows scroll the text; the selected nag underneath stays the same.
            cards[1].focus()
            await pilot.press("v")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.DetailsScreen)
            await pilot.press("down", "down")
            await pilot.press("escape")
            await pilot.pause()
            self.assertIs(selected(app), cards[1])

            # In the answer box, typing and the arrows work on the text.
            await pilot.press("enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, board.AnswerScreen)
            area = app.screen.query_one("#answer")
            area.insert("one\ntwo")
            await pilot.press("up")
            self.assertEqual(area.cursor_location[0], 0, "up moves the text cursor")
            await pilot.press("down", *"x")
            self.assertEqual(area.text, "one\ntwox")
            await pilot.press("escape")
            await pilot.pause()
            self.assertIs(selected(app), cards[1])
        self.run_board(script, size=(80, 24))



class IsolationTest(unittest.TestCase):
    def test_board_tests_never_reach_a_real_chat(self):
        # Run from a Claude or Codex chat, these tests once posted wake-up pointers to that real chat.
        leaked = sorted(key for key in os.environ
                        if key.startswith(("CLAUDE_CODE_", "CODEX_", "OPENCODE_", "HERDR_")) or key == "CLAUDECODE")
        self.assertEqual(leaked, [])
        self.assertEqual(os.environ.get("NAG_CODEX_BIN"), "/bin/false")

if __name__ == "__main__":
    unittest.main()
