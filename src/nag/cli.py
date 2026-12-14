"""The command line."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys

from . import __version__
from .actions import answer, ask, reply
from .answers import (
    WEAK_PHRASES,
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
from .config import BOARD_HINT, CONFIG_FILE, DEFAULT_BOARD_HINT, KINDS, NAME_UNSET, OWNER, TITLE_MAX, read_config
from .guide import GUIDE, HELP, SETUP_PROMPT
from .notify import notify_new
from .pending import pending
from .source import detect_source, herdr_place, in_turn, project_of
from .store import all_nags, load, locked, next_id, save, update, waiting_count
from .text import NAME_HINT, describe, paint, render
from .util import age, norm, now_iso, one_line
from .wake import wake_words


def fail(message):
    print(f"nag: {message}", file=sys.stderr)
    sys.exit(1)


def load_or_fail(nag_id):
    item = load(nag_id)
    if item is None:
        fail(f"there is no nag #{nag_id}. See them all with: nag list --all")
    return item


def approve_phrase(args):
    """Approvals need specific, short words that the person types exactly."""
    phrase = one_line(args.approve_phrase, 10_000) or None
    if args.kind != "approve":
        if phrase:
            fail("--approve-phrase is only for --kind approve")
        return None
    if not phrase or norm(phrase) in WEAK_PHRASES:
        fail(f"an approve nag needs --approve-phrase with specific words {OWNER} must type, "
             'for example --approve-phrase "deploy release 2.4"')
    if len(phrase) > 60:
        fail(f"keep the approve phrase under 60 characters, so {OWNER} can type it")
    return phrase


def check_open_nags(args, key):
    """Call under the lock: one open nag per chat, and only your own open nag can be replaced."""
    if args.replaces is not None:
        old = load_or_fail(args.replaces)
        if old["status"] != "open":
            fail(f"nag #{args.replaces} is {state_words(old)}, so there is nothing to replace")
        if not key or old["source"].get("session_key") != key:
            fail(f"nag #{args.replaces} is not from this chat; you can only replace your own")
        return old
    if key and not args.another:
        mine = [item for item in all_nags() if item["status"] == "open" and item["source"].get("session_key") == key]
        if mine:
            fail(f'you already have nag #{mine[0]["id"]} open: "{mine[0]["title"]}". Wait for the answer. '
                 f"If this replaces it, add --replaces {mine[0]['id']}; if it is a separate thing, add --another")
    return None


def cmd_add(args):
    title = one_line(args.title, TITLE_MAX)
    if not title:
        fail('a nag needs a one-line title, for example: nag add "Sign in to the cloud console" --step "…"')
    phrase = approve_phrase(args)
    source = detect_source()  # these run other programs, so stay outside the lock
    source.update(herdr_place())
    cwd = os.getcwd()
    project = project_of(cwd)
    with locked():
        old = check_open_nags(args, source.get("session_key"))
        item = {"id": next_id(), "created_at": now_iso(), "project": project, "cwd": cwd,
                "kind": args.kind, "approve_phrase": phrase, "title": title,
                "why": (args.why or "").strip() or None,
                "steps": [step.strip() for step in args.step if step.strip()] or None,
                "detail": (args.detail or "").strip() or None,
                "status": "open", "outcome": None, "reply": None, "answered_at": None, "closed_at": None,
                "source": source, "wake_msg_id": f"msg_nag{secrets.token_hex(8)}",
                "wake": {"attempted_at": None, "result": None}}
        save(item)
        if old:
            old.update(status="cancelled", closed_at=now_iso(), replaced_by=item["id"])
            save(old)
            print(f"Nag #{old['id']} withdrawn and replaced.")
    notify_new(item)
    print(f"Nag #{item['id']} sent to {OWNER}.")
    if source.get("opencode_session") or source.get("claude_socket") or source.get("agent") == "codex":
        print("You will get a message when it is answered.")
    elif in_turn(source):
        print("You are told inside your turn when it is answered; if in doubt, run `nag inbox`.")
    else:
        print(f"Get the answer later with: nag inbox --id {item['id']}")


def row(item):
    who = sender(item, brief=True)
    who = f"{who} · " if who else ""
    tag = "" if item.get("kind", "do") == "do" else f"[{item['kind']}] "
    return f"  #{item['id']:<4} {tag}{item['title']}  ({who}{item['project']} · {age(item['created_at'])} ago)"


def cmd_status(_args):
    """One short line for a status bar, such as Herdr's tab bar: nothing when nothing is waiting.

    A board hint you set (board_hint) follows the count, so the bar says how to open the board.
    """
    waiting = waiting_count()
    if waiting:
        print(f"nag: {waiting} waiting" + (f" · {BOARD_HINT}" if BOARD_HINT != DEFAULT_BOARD_HINT else ""))


def cmd_list(args):
    items = list(reversed(all_nags()))
    waiting = [item for item in items if item["status"] == "open"]
    if args.json:
        print(json.dumps(items if args.all else waiting, indent=2))
        return
    print(paint(headline(len(waiting)), "amber" if waiting else "green"))
    for item in waiting:
        turn = turn_words(item)
        print(paint(row(item) + (f"  → {turn}" if turn else ""), "amber"))
        if turn:
            last = conversation(item)[-1]
            print(f"        {speaker(last)}: \"{one_line(last.get('text'), 100)}\"")
    answered = [item for item in items if item["status"] in ("answered", "closed")] if args.all else []
    if answered:
        print(paint("\nAnswered", "green"))
        for item in answered:
            print(paint(f"{row(item)}  → {answer_status(item)}", status_colour(item)))


def cmd_show(args):
    print(render(describe(load_or_fail(args.id))), end="")


def cmd_answer(args, outcome):
    load_or_fail(args.id)
    result, error = answer(args.id, outcome, " ".join(args.reply))
    if error:
        fail(error)
    item = load(args.id)
    print(f"Nag #{args.id} {answer_word(item)}: {wake_words(result, item)}.")


def cmd_cancel(args):
    load_or_fail(args.id)

    def change(item):
        if item["status"] != "open":
            return f"nag #{args.id} is {state_words(item)}"
        item.update(status="cancelled", closed_at=now_iso())
        return None
    _, error = update(args.id, change)
    if error:
        fail(error)
    print(f"Nag #{args.id} withdrawn.")


def cmd_settle(args):
    """The agent closes a nag the person answered in the chat: it stays on the board's answered list."""
    load_or_fail(args.id)
    words = " ".join(args.reply).strip()
    if not words:
        fail('say what was answered or what you saw: nag settle N "their words"')

    def change(item):
        if item["status"] not in ("open", "cancelled"):
            return f"nag #{args.id} is {state_words(item)}"
        item.update(status="closed", outcome="in_chat", reply=words, closed_at=now_iso())
        return None
    _, error = update(args.id, change)
    if error:
        fail(error)
    print(f"Nag #{args.id} answered in chat: kept on the board's answered list.")


def cmd_ask(args):
    load_or_fail(args.id)
    result, error = ask(args.id, " ".join(args.words))
    if error:
        fail(error)
    print(f"Nag #{args.id}: reply sent to the agent; the nag is still open (not answered): "
          f"{wake_words(result, load(args.id))}.")


def cmd_reply(args):
    load_or_fail(args.id)
    error = reply(args.id, " ".join(args.words))
    if error:
        fail(error)
    print(f"Nag #{args.id}: reply added and {OWNER} has been told. The nag is waiting on {OWNER} again; "
          "if they are in this chat, say your reply there too.")


def close_after_reading(item):
    def change(current):
        if current["status"] == "answered":
            current.update(status="closed", closed_at=now_iso())
    update(item["id"], change)


def cmd_inbox(args):
    key = None
    if args.id is not None:
        item = load_or_fail(args.id)
        if item["status"] not in ("answered", "closed") and not (item["status"] == "open" and unreplied(item)):
            print(f"Nag #{args.id} is {state_words(item)}.")
            return
        picked = [item]
    else:
        key = detect_source().get("session_key")
        if not key:
            print("Can't tell which chat this is. Use: nag inbox --id N")
            return
        picked = [item for item in all_nags() if item["source"].get("session_key") == key and (
            item["status"] == "answered" or (item["status"] == "open" and unreplied(item)))]
    if not picked:
        print(f"No new answers from {OWNER}, and no replies waiting for yours.")
    for item in picked:
        print(render(describe(item, for_agent=True)))
        if item["status"] == "answered":
            close_after_reading(item)
    if key:
        still = [item for item in all_nags() if item["status"] == "open" and not unreplied(item)
                 and item["source"].get("session_key") == key]
        if still:
            print(f"Still waiting on {OWNER}: " + ", ".join(f"#{item['id']}" for item in still))


def cmd_pending(_args):
    """For the calling chat only (Claude or Codex): news it has not been told. Prints nothing when there is none."""
    if os.environ.get("CLAUDECODE") == "1":
        session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    else:
        session = os.environ.get("CODEX_THREAD_ID")

    def emit(text):
        print(text, flush=True)
    pending(session, emit)


def cmd_board(_args):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        fail("the board needs a terminal. Use `nag list` instead.")
    # The board needs Textual (the "board" extra); exit code 3 means it could not load.
    code = subprocess.call([sys.executable, "-m", "nag.board"])
    if code == 3:
        fail('the board needs Textual. Reinstall nag with the board extra, for example:\n'
             '  uv tool install --force "nag[board] @ git+https://github.com/danielsannn84/nag"\n'
             "Meanwhile `nag` and `nag done N` still work.")
    if code != 0:
        fail(f"the board stopped with an error (exit code {code}). `nag` and `nag done N` still work.")
    waiting = waiting_count()
    print(f"{waiting} nag{'s' if waiting != 1 else ''} still waiting on you." if waiting else "Nothing waiting on you.")


def cmd_name(args):
    """Show or set the name agents use for the person, kept in the config file."""
    name = " ".join(" ".join(args.name).split())
    if not name:
        print(f'Agents call you "{OWNER}". Change it with: nag name "Sam"')
        return
    if len(name) > 40:
        fail("keep the name under 40 characters")
    settings = {key: value for key, value in read_config().items() if isinstance(value, str)}
    settings["owner"] = name
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # JSON string quoting is valid TOML for these plain text values.
    CONFIG_FILE.write_text("".join(f"{key} = {json.dumps(value)}\n" for key, value in settings.items()))
    print(f'Agents now call you "{name}" (saved in {CONFIG_FILE}).')


def cmd_setup(args):
    from .setup import run
    run(yes=args.yes, project=args.project, undo=args.undo, name=" ".join((args.name or "").split()) or None)


# ---------- command line ----------

def nag_id(text):
    try:
        return int(str(text).lstrip("#"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a nag number (use 5 or #5)") from None


class NagParser(argparse.ArgumentParser):
    """Short, plain error messages instead of argparse's usage dump."""

    def error(self, message):
        message = re.sub(r"argument command: invalid choice: '([^']*)'.*", r"unknown command '\1'", message)
        message = re.sub(r"^argument (id|--id): ", "", message)
        if message.startswith("the following arguments are required: id"):
            message = "which nag? Give its number, for example: nag show 5"
        elif message.startswith("the following arguments are required: title"):
            message = 'what do you need? For example: nag add "Sign in to the cloud console"'
        print(f"nag: {message}. Help: nag --help", file=sys.stderr)
        sys.exit(2)


def build_parser():
    parser = NagParser(prog="nag", usage="nag --help", add_help=False)
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("-V", "--version", action="version", version=f"nag {__version__}")
    sub = parser.add_subparsers(dest="command", parser_class=NagParser)
    add = sub.add_parser("add", usage='nag add "title" [--kind do|check|approve] [--approve-phrase "…"] '
                                      '--why "…" --step "…" [--step "…"] [--detail "…"]')
    add.add_argument("title")
    add.add_argument("--kind", choices=KINDS, default="do")
    add.add_argument("--approve-phrase")
    add.add_argument("--replaces", type=nag_id)
    add.add_argument("--another", action="store_true")
    add.add_argument("--why")
    add.add_argument("--step", action="append", default=[])
    add.add_argument("--detail")
    add.set_defaults(func=cmd_add)
    listing = sub.add_parser("list", usage="nag list [--all] [--json]")
    listing.add_argument("--all", action="store_true")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=cmd_list)
    for name, func in (("show", cmd_show), ("cancel", cmd_cancel)):
        command = sub.add_parser(name, usage=f"nag {name} N")
        command.add_argument("id", type=nag_id)
        command.set_defaults(func=func)
    for name, outcome, extra in (("done", "done", "words"), ("decline", "declined", "why")):
        command = sub.add_parser(name, usage=f"nag {name} N [{extra}]")
        command.add_argument("id", type=nag_id)
        command.add_argument("reply", nargs="*")
        command.set_defaults(func=lambda args, outcome=outcome: cmd_answer(args, outcome))
    settle = sub.add_parser("settle", usage='nag settle N "what was answered in chat"')
    settle.add_argument("id", type=nag_id)
    settle.add_argument("reply", nargs="*")
    settle.set_defaults(func=cmd_settle)
    replies = (("ask", cmd_ask, "your reply to the agent"), ("reply", cmd_reply, "your reply to the person"))
    for name, func, example in replies:
        command = sub.add_parser(name, usage=f'nag {name} N "{example}"')
        command.add_argument("id", type=nag_id)
        command.add_argument("words", nargs="*")
        command.set_defaults(func=func)
    inbox = sub.add_parser("inbox", usage="nag inbox [--id N]")
    inbox.add_argument("--id", type=nag_id)
    inbox.set_defaults(func=cmd_inbox)
    sub.add_parser("pending", usage="nag pending").set_defaults(func=cmd_pending)
    sub.add_parser("status", usage="nag status").set_defaults(func=cmd_status)
    setup = sub.add_parser("setup", usage="nag setup [--project] [--undo] [--yes] [--name NAME]",
                           description="Set your name and connect your agent tools, asking before each change.")
    setup.add_argument("--project", action="store_true",
                       help="put the instructions in this folder's AGENTS.md or CLAUDE.md, not each tool's own file")
    setup.add_argument("--undo", action="store_true", help="take out what nag setup added")
    setup.add_argument("--yes", action="store_true", help="answer yes to every question")
    setup.add_argument("--name", help="the name agents use for you")
    setup.set_defaults(func=cmd_setup)
    sub.add_parser("board", usage="nag board").set_defaults(func=cmd_board)
    name = sub.add_parser("name", usage='nag name ["Sam"]')
    name.add_argument("name", nargs="*")
    name.set_defaults(func=cmd_name)
    sub.add_parser("guide", usage="nag guide").set_defaults(func=lambda _a: print(render(GUIDE, logo=True), end=""))
    sub.add_parser("setup-prompt", usage="nag setup-prompt").set_defaults(
        func=lambda _a: print(SETUP_PROMPT, end=""))
    return parser


def main():
    args = build_parser().parse_args()
    if args.help:
        print(render(HELP, logo=True), end="")
    elif not args.command:
        cmd_list(argparse.Namespace(all=False, json=False))
        print("\nOpen the board: nag board.  Help: nag --help")
        if NAME_UNSET:
            print(NAME_HINT)
    else:
        args.func(args)


if __name__ == "__main__":
    main()
