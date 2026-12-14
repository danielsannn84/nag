"""The nag board: one card per nag, with buttons, mouse support and colour themes.

`nag board` runs this (it needs Textual, the "board" extra). Every answer goes through the
same functions as the command line, so the rules
(kinds, approve phrase, wake-up) are the same here as on the command line.
The person can also Reply on a card (R): a question or a problem. That goes through
`actions.ask`, keeps the nag open and is never an answer.
"""

import sys
from collections.abc import Callable
from typing import NamedTuple

try:
    from rich.text import Text
    from textual import on
    from textual.app import App, ComposeResult, InvalidThemeError
    from textual.binding import Binding
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.css.query import NoMatches
    from textual.message import Message
    from textual.screen import ModalScreen
    from textual.theme import Theme
    from textual.widgets import Button, Footer, Input, Static, TextArea
except ImportError:
    sys.exit(3)  # nag board then explains how to reinstall the toolkit

from .actions import answer, ask
from .answers import (
    answer_status,
    answer_word,
    conversation,
    headline,
    sender,
    speaker,
    state_words,
    status_colour,
    turn_words,
    unreplied,
)
from .brand import AMBER, GREEN, PANEL, RED, TEXT
from .config import HOME, NAME_UNSET
from .guide import ART, HELP
from .store import all_nags, load
from .text import EMPTY_HINT, NAME_HINT, describe, parse_line
from .util import age, norm, one_line
from .wake import wake_words

THEME_FILE = HOME / "theme"
CARD_CLASS = {"amber": "waiting", "green": "done", "red": "declined"}
STYLE = {"heading": f"bold {AMBER}", "amber": f"bold {AMBER}", "green": f"bold {GREEN}", "red": f"bold {RED}",
         "command": GREEN, "prompt": f"bold {GREEN}", "text": f"bold {TEXT}", "muted": "dim"}
THEME = "nag"  # the default theme, from brand.py; Ctrl+P picks another, which is remembered

NOTE = "Note for the agent (optional). Enter sends. Never passwords or codes."


class Flow(NamedTuple):
    """One way to answer: what the dialog asks, and how the typed text becomes the reply."""
    question: str
    button: str
    variant: str
    outcome: str
    reply: Callable[[str], str]
    placeholder: str = NOTE
    required: bool = False  # some text must be typed
    exact_phrase: bool = False  # the text must match the nag's approve phrase
    empty_hint: str = "Type something first."


FLOWS = {
    "done": Flow("Mark it done?", "Done", "success", "done", lambda text: text),
    "ok": Flow("Looks right?", "Looks right", "success", "done",
               lambda text: "Looks right" + (f". {text}" if text else "")),
    "approve": Flow("To approve, type exactly: {phrase}", "Approve", "primary", "done", lambda text: text,
                    "{phrase}", exact_phrase=True),
    "decline": Flow("Decline it? A reason is optional.", "Decline", "error", "declined", lambda text: text,
                    "Reason (optional). Enter sends."),
    # Not an answer: the nag stays open, and the agent fixes it or answers on the nag.
    "reply": Flow("Reply to the agent. This is not an answer: the nag stays open.", "Send reply", "primary",
                  "reply", lambda text: text, "A question, or what is wrong. Enter sends. Never passwords or codes.",
                  required=True, empty_hint="Type your reply first."),
}
CARD_MESSAGES = 2  # newest messages shown on a card; Details shows them all
CARD_MESSAGE_MAX = 400


def buttons_for(item):
    kind = item.get("kind", "do")
    main = {"check": [("Looks right", "ok", "success")],
            "approve": [("Approve…", "approve", "primary")]}.get(kind, [("Done", "done", "success")])
    return [*main, ("Reply", "reply", "default"), ("Decline", "decline", "error"), ("Details", "details", "default")]


def styled_lines(lines):
    """[(text, style)] lines as Rich text."""
    text = Text()
    for line in lines:
        for part, style in line:
            text.append(part, STYLE.get(style, ""))
        text.append("\n")
    return text


def markup_text(markup):
    """nag's markup as Rich text, styled the same way the terminal shows it."""
    text = Text()
    for line in markup.splitlines():
        for part, style in parse_line(line):
            text.append(part, STYLE.get(style, ""))
        text.append("\n")
    return text


class NoteArea(TextArea):
    """A wrapping text box where Enter sends instead of starting a new line."""

    class Send(Message):
        pass

    async def _on_key(self, event):
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            self.post_message(self.Send())
            return
        await super()._on_key(event)


class AnswerScreen(ModalScreen):
    """Asks for one answer. Dismisses with the text (possibly empty), or None when cancelled."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, item, action):
        super().__init__()
        self.item = item
        self.flow = FLOWS[action]
        phrase = item.get("approve_phrase") or ""
        self.question = self.flow.question.format(phrase=phrase)
        self.placeholder = self.flow.placeholder.format(phrase=phrase)
        self.phrase = phrase if self.flow.exact_phrase else None

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(f"#{self.item['id']}  {self.item['title']}", id="dialog-title", markup=False)
            yield Static(self.question, id="dialog-question", markup=False)
            yield Static(id="dialog-hint", markup=False)
            if self.phrase:
                yield Input(placeholder=self.placeholder, id="answer")
            else:
                box = NoteArea(id="answer", soft_wrap=True, show_line_numbers=False)
                box.border_subtitle = self.placeholder
                yield box
            with Horizontal(classes="dialog-buttons"):
                yield Button(self.flow.button, id="send", variant=self.flow.variant, disabled=self.blocked(""))
                yield Button("Cancel", id="cancel")

    def on_mount(self):
        self.query_one("#answer").focus()

    def text(self):
        box = self.query_one("#answer")
        return box.value if isinstance(box, Input) else box.text

    def blocked(self, text):
        if self.phrase:
            return norm(text) != norm(self.phrase)
        return self.flow.required and not text.strip()

    @on(Input.Changed)
    @on(TextArea.Changed)
    def changed(self):
        self.query_one("#send", Button).disabled = self.blocked(self.text())

    @on(Input.Submitted)
    @on(NoteArea.Send)
    @on(Button.Pressed, "#send")
    def send(self):
        if not self.blocked(self.text()):
            self.dismiss(self.text().strip())
        else:
            hint = f"Type exactly: {self.phrase}" if self.phrase else self.flow.empty_hint
            self.query_one("#dialog-hint", Static).update(hint)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self):
        self.dismiss(None)


class ReadScreen(ModalScreen):
    """Scrollable text with buttons: used for a nag's details and for help."""

    BINDINGS = [Binding("escape,q,Q", "close", "Back")]

    def __init__(self, body, buttons=(), logo=False):
        super().__init__()
        self.body, self.buttons, self.logo = body, buttons, logo

    def compose(self) -> ComposeResult:
        with Vertical(id="read"):
            with VerticalScroll(id="read-body"):
                if self.logo:
                    yield Static(styled_lines(ART), id="logo")
                yield Static(markup_text(self.body))
            if self.buttons:
                with Horizontal(classes="dialog-buttons"):
                    for label, action, variant in self.buttons:
                        yield Button(label, name=action, variant=variant, compact=True)
            yield Footer()

    def on_mount(self):
        self.query_one("#read-body").focus()

    @on(Button.Pressed)
    def pressed(self, event):
        self.dismiss(event.button.name)

    def action_close(self):
        self.dismiss(None)


class DetailsScreen(ReadScreen):
    BINDINGS = [Binding("escape,q,Q,v,V", "close", "Back"), Binding("enter", "answer", "Answer"),
                Binding("x,X", "decline", "Decline"), Binding("r,R", "reply", "Reply")]

    def __init__(self, item):
        is_open = item["status"] == "open"
        super().__init__(describe(item), buttons_for(item)[:-1] if is_open else ())
        self.item = item

    def check_action(self, action, parameters):
        """A nag that is no longer open has nothing to answer, decline or reply to: those keys are
        neither shown nor live, so the footer never offers a key that does nothing."""
        if action in ("answer", "decline", "reply"):
            return self.item["status"] == "open"
        return True

    def action_answer(self):
        if self.item["status"] == "open":
            self.dismiss(buttons_for(self.item)[0][1])

    def action_decline(self):
        if self.item["status"] == "open":
            self.dismiss("decline")

    def action_reply(self):
        if self.item["status"] == "open":
            self.dismiss("reply")


class HelpScreen(ReadScreen):
    BINDINGS = [Binding("escape,q,Q,question_mark", "close", "Back")]

    def __init__(self):
        super().__init__(HELP, logo=True)


class Cards(VerticalScroll, can_focus=False):
    """The list of cards. Up and down move between nags: a scroll container's own up and down
    (scroll) come before the app's in the key lookup. Not focusable, so a click in a gap keeps the
    selected card. Page Up, Page Down, Home, End and the mouse wheel still scroll."""
    BINDINGS = [Binding("up", "app.move(-1)", "Up", show=False),
                Binding("down", "app.move(1)", "Down", show=False)]


class Card(Vertical, can_focus=True):
    # Capitals too: the help and the hints show the keys as capitals, and Caps Lock may be on.
    BINDINGS = [Binding("enter", "primary", "Answer"), Binding("x,X", "decline", "Decline"),
                Binding("r,R", "reply", "Reply"), Binding("v,V", "details", "Details")]

    def __init__(self, item):
        super().__init__(classes="card " + CARD_CLASS[status_colour(item)])
        self.item = item

    def compose(self) -> ComposeResult:
        item = self.item
        kind = item.get("kind", "do")
        yield Static(f"#{item['id']} · {kind} · {item['project']} · {age(item['created_at'])} ago",
                     classes="meta", markup=False)
        who = sender(item)
        if who:
            yield Static(f"from {who}", classes="meta", markup=False)
        yield Static(item["title"], classes="title", markup=False)
        if item["status"] != "open":
            reply = f'  "{one_line(item.get("reply"), 120)}"' if item.get("reply") else ""
            yield Static(answer_status(item) + reply, classes="answer", markup=False)
            yield from self.messages()
            return
        if item.get("why"):
            yield Static(item["why"], classes="why", markup=False)
        if kind == "approve":
            yield Static(f"To approve, type: {item.get('approve_phrase')}", classes="phrase", markup=False)
        turn = turn_words(item)
        if turn:
            yield Static(turn, classes="turn " + ("theirs" if unreplied(item) else "yours"), markup=False)
        yield from self.messages()
        with Horizontal(classes="buttons"):
            for label, action, variant in buttons_for(item):
                yield Button(label, name=action, variant=variant, compact=True)

    def messages(self):
        """The newest messages of the conversation, wrapped; Details shows them all."""
        messages = conversation(self.item)
        if len(messages) > CARD_MESSAGES:
            yield Static(f"{len(messages) - CARD_MESSAGES} earlier message(s): V shows them all",
                         classes="why", markup=False)
        for message in messages[-CARD_MESSAGES:]:
            yield Static(f"{speaker(message)} · {age(message.get('at'))} ago: "
                         f"{one_line(message.get('text'), CARD_MESSAGE_MAX)}",
                         classes="msg " + message.get("by", ""), markup=False)

    def action_primary(self):
        self.app.act(self.item, buttons_for(self.item)[0][1])

    def action_reply(self):
        self.app.act(self.item, "reply")

    def action_decline(self):
        self.app.act(self.item, "decline")

    def action_details(self):
        self.app.act(self.item, "details")

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        self.app.act(self.item, event.button.name)


class NagBoard(App):
    TITLE = "nag"
    CSS = """
    * { scrollbar-size-vertical: 0; scrollbar-size-horizontal: 0; }
    #cards, #read-body { overflow-x: hidden; }
    #message { height: 1; padding: 0 1; color: $success; display: none; }
    #message.problem { color: $error; }
    #dialog-hint { color: $error; height: auto; }
    #top { height: 1; padding: 0 1; text-style: bold; color: $warning; }
    #top.clear { color: $success; }
    #cards { padding: 0 1; }
    .card { height: auto; border: round $warning; padding: 0 1; }
    .card.done { border: round $success 60%; }
    .card.declined { border: round $error 60%; }
    .card:focus { border: double $warning; background: $boost; }
    .card.done:focus { border: double $success; }
    .card.declined:focus { border: double $error; }
    .card .meta, .card .why { color: $text-muted; }
    .card .title { text-style: bold; }
    .card .phrase { color: $warning; }
    .card .turn { text-style: bold; color: $text-muted; }
    .card .turn.yours { color: $warning; }
    .card .msg.agent { color: $accent; }
    .card .answer, .card.empty .title { color: $success; }
    /* The nag theme follows the terminal's colours (ANSI mode), where Textual draws buttons as
       plain text. Keep them filled, so each card's buttons stand out. */
    Button:ansi.-primary { background: $primary; color: auto 90%; }
    Button:ansi.-success { background: $success; color: auto 90%; }
    Button:ansi.-error { background: $error; color: auto 90%; }
    Button:ansi.-default { background: $panel; color: $foreground; }
    Button:ansi:hover { tint: $foreground 15%; }
    .card.declined .answer { color: $error; }
    .card .buttons { height: auto; margin: 1 0 0 0; }
    .card .buttons Button { margin: 0 1 0 0; width: auto; min-width: 10; }
    .narrow .card .buttons { layout: grid; grid-size: 2; grid-rows: auto; grid-gutter: 0 1; }
    .narrow .card .buttons Button { width: 100%; margin: 0; }
    AnswerScreen, ReadScreen { align: center middle; }
    #dialog { width: 80%; max-width: 100; height: auto; border: round $warning; padding: 1 2; background: $panel; }
    #dialog-title { text-style: bold; margin: 0 0 1 0; }
    #dialog-question { color: $warning; margin: 0 0 1 0; }
    #answer { height: auto; min-height: 3; max-height: 10; }
    .dialog-buttons { height: auto; margin: 1 0 0 0; }
    .dialog-buttons Button { margin: 0 1 0 0; }
    #read { width: 90%; height: 90%; border: round $accent; padding: 0 1; background: $panel; }
    #read-body { height: 1fr; }
    #logo { margin: 1 0; }
    """
    BINDINGS = [
        Binding("q,Q,escape", "quit", "Close"),
        Binding("a,A", "toggle_answered", "Show answered"),
        Binding("question_mark", "help", "Help"),
        Binding("up", "move(-1)", "Up", show=False),
        Binding("down", "move(1)", "Down", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.show_all = False
        self.signature = None

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Static(id="message", markup=False)
        yield Cards(id="cards")
        yield Footer()

    async def on_mount(self):
        self.register_theme(Theme(
            name=THEME, primary=AMBER, secondary=GREEN, accent=GREEN, warning=AMBER, success=GREEN, error=RED,
            foreground=TEXT, background="ansi_default", surface="ansi_default", panel=PANEL, dark=True))
        try:
            self.theme = THEME_FILE.read_text().strip()
        except (OSError, InvalidThemeError):  # no saved theme, or one this Textual does not know
            self.theme = THEME
        await self.reload(force=True)
        self.set_interval(2, self.tick)

    def watch_theme(self, theme):
        # The nag theme sits on the terminal's own background, so the board matches the terminal.
        self.ansi_color = theme == THEME
        try:
            THEME_FILE.parent.mkdir(parents=True, exist_ok=True)
            THEME_FILE.write_text(theme)
        except OSError:
            pass

    async def reload(self, force=False):
        everything = list(reversed(all_nags()))
        waiting = sum(1 for item in everything if item["status"] == "open")
        items = [item for item in everything
                 if item["status"] == "open" or (self.show_all and item["status"] != "cancelled")]
        self.headline = headline(waiting) + ("   (showing answered)" if self.show_all else "")
        top = self.query_one("#top", Static)
        top.set_class(waiting == 0, "clear")
        self.show_more_hint()
        self.screen_stack[0].set_class(self.size.width < 70, "narrow")
        # A new question or agent reply changes the message count, so the next tick redraws the card.
        signature = (self.show_all, tuple((i["id"], i["status"], i.get("wake", {}).get("result"),
                                           len(conversation(i))) for i in items))
        if signature == self.signature and not force:
            return
        self.signature = signature
        focused = next((node.item["id"] for node in (self.focused, *getattr(self.focused, "ancestors", ()))
                        if isinstance(node, Card)), None) if self.focused else None
        cards = self.query_one("#cards", VerticalScroll)
        await cards.remove_children()
        if not items:
            await cards.mount(Vertical(Static("Nothing waiting on you.  ✓", classes="title"),
                                       Static(EMPTY_HINT + (f"\n{NAME_HINT}" if NAME_UNSET else ""), classes="why"),
                                       classes="card done empty"))
            return
        await cards.mount_all([Card(item) for item in items])
        target = next((card for card in cards.query(Card) if card.item["id"] == focused), None)
        (target or cards.query(Card).first()).focus()
        self.call_after_refresh(self.show_more_hint)

    async def tick(self):
        if not isinstance(self.screen, ModalScreen):
            try:
                await self.reload()
            except NoMatches:  # the board is closing: the timer fired after its cards went
                return
            self.show_more_hint()

    async def on_resize(self, _event):
        try:
            await self.reload()
        except NoMatches:  # the board is closing
            return

    def show_more_hint(self):
        """Scroll bars are hidden, so the headline says when there is more below."""
        try:
            cards = self.query_one("#cards", VerticalScroll)
            top = self.query_one("#top", Static)
        except NoMatches:  # the board is closing
            return
        more = "   ↓ more below" if cards.scroll_y < cards.max_scroll_y else ""
        top.update(getattr(self, "headline", "") + more)

    def say(self, text, problem=False):
        """Show what just happened on the line under the headline, for ten seconds."""
        line = self.query_one("#message", Static)
        line.update(text)
        line.set_class(problem, "problem")
        line.display = True
        if getattr(self, "_say_timer", None):
            self._say_timer.stop()
        self._say_timer = self.set_timer(10, lambda: setattr(line, "display", False))

    def action_move(self, step):
        cards = list(self.query(Card))
        if not cards:
            return
        chain = (self.focused, *self.focused.ancestors) if self.focused else ()
        current = next((index for index, card in enumerate(cards) if card in chain), -1)
        target = cards[max(0, min(len(cards) - 1, current + step))]
        target.focus()
        target.scroll_visible()
        self.call_after_refresh(self.show_more_hint)

    async def action_toggle_answered(self):
        self.show_all = not self.show_all
        await self.reload(force=True)

    def action_help(self):
        self.push_screen(HelpScreen())

    def act(self, item, action):
        item = load(item["id"]) or item
        if action == "details":
            self.push_screen(DetailsScreen(item), lambda chosen: chosen and self.act(item, chosen))
            return
        if item["status"] != "open":
            self.say(f"#{item['id']} is {state_words(item)}.")
            return
        flow = FLOWS[action]

        def send(text):
            if action == "reply":
                result, error = ask(item["id"], text)
                message = f"#{item['id']}: reply sent, not an answer (it stays open): {wake_words(result, item)}."
            else:
                result, error = answer(item["id"], flow.outcome, flow.reply(text))
                message = None
            if error:
                self.call_from_thread(self.say, f"Not sent: {error}.", True)
            elif message:
                self.call_from_thread(self.say, message)
            else:
                answered = load(item["id"]) or item
                self.call_from_thread(self.say, f"#{item['id']} {answer_word(answered)}: "
                                      f"{wake_words(result, answered)}.")
            self.call_from_thread(self.reload, True)

        def finished(text):
            if text is None:
                self.say("Cancelled. Nothing was changed.")
            else:
                self.run_worker(lambda: send(text), thread=True, group="answer")

        self.push_screen(AnswerScreen(item, action), finished)


if __name__ == "__main__":
    NagBoard().run()
