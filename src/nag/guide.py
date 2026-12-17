"""Help for the person (`nag --help`) and the guide for agents (`nag guide`)."""

from .brand import banner
from .config import OWNER, OWNER_START


def _speech(name):
    """The speech bubble's words: the person's name when it fits, else a plain call."""
    words = f"psst... {name}?" if name != "the user" and len(name) <= 9 else "psst... hey you!"
    return f"{words:<17}"


ART = banner(_speech(OWNER).strip())  # the logo, with nag's "psst..." to the person beside it


def table(rows, width):
    return "\n".join(f"  `{left}`{' ' * max(2, width - len(left))}{right}" for left, right in rows)


HELP = f"""\
Things your agents are waiting on you for.

# Answering, by kind
{table([("do", "you did it: press Done (a note is optional)"),
        ("check", "you looked at it: Looks right, or Reply to say what is wrong"),
        ("approve", "a go-ahead for something risky: type the exact words shown")], 10)}

# The board (`nag board`)
{table([("↑ ↓", "move between nags"), ("Enter", "answer the selected nag"), ("X", "decline it"),
        ("R", "reply to the agent: a question or a problem (it stays waiting)"),
        ("V", "details"), ("A", "show answered nags (again to hide)"), ("Ctrl+P", "colour theme"),
        ("Q  Esc", "close the board")], 10)}
  Everything can be clicked with the mouse too.

# Commands
{table([("nag", "what is waiting"), ("nag board", "open the board"), ("nag show 5", "details of nag 5"),
        ("nag done 5 [words]", "answer nag 5 (check: ok / wrong: …)"), ("nag decline 5 [why]", "say no to nag 5"),
        ("nag ask 5 words", "reply on nag 5 (terminal form of Reply); not an answer"),
        ("nag list --all", "include answered nags"), ('nag name "Sam"', "the name agents call you"),
        ("nag setup", "set your name and connect your agent tools"),
        ("nag --version", "which version you have"),
        ("nag status", "one line for a status bar: how many are waiting"),
        ("nag setup-prompt", "a prompt that has your AI agent set nag up")], 22)}

# For agents
{table([("nag guide", "how to use nag (read this first)"), ('nag add "title" …', f"ask {OWNER} for something"),
        ("nag inbox", "read the answers and replies"), ("nag reply 5 words", "reply on nag 5"),
        ("nag settle 5 words", "answered in the chat instead"), ("nag cancel 5", "withdraw a nag")], 22)}

# Good to know
  • The agent is told when you answer, and must say what it understood.
  • Not ready to answer? Reply (R): a question, or what is wrong. The nag
    stays waiting, the agent fixes it or answers on it, and a reply never
    counts as an answer.
  • Never type passwords, tokens or codes."""

GUIDE = f"""\
# When to add a nag
Whenever you ask {OWNER} to do, look at, decide or approve something,
whether or not your work waits on it:
  • something only {OWNER} can do: sign-ins, one-time codes, account or
    repository settings, anything on their own computer or phone
  • a decision only {OWNER} can make: product, wording, scope, data rules
  • a go-ahead before anything live, irreversible or customer-facing
  • something {OWNER} needs to look at
A question counts ("Shall I deploy it?", "Which option do you want?"), and
so does a request that is not one ("Say if you want anything different",
"Please check the page"): add the nag.
Progress updates and FYIs need none, nor do questions you can answer
yourself or approvals already given. Add the nag even when {OWNER} is talking
to you in this chat, and ask in the chat as well: with several chats running,
the board is how nothing is missed. {OWNER_START} answers in one place only: if the
answer comes in the chat, settle the nag at once (`nag settle N "their words"`).

# One nag per question
  • Keep one open nag per chat. If you need something different, replace
    it (`--replaces N`); add `--another` only for a truly separate thing.
  • Never add a new nag for something already answered. If the answer was
    not enough, ask in the chat; if {OWNER} seems away, add one follow-up
    nag that says exactly what is still missing.
  • Pick the right kind first time, so one answer is enough.

# Pick the kind
  `--kind do`         {OWNER} does something ("Sign in to the cloud console"). Default.
  `--kind check`      {OWNER} looks and reports: "looks right" or what is wrong.
  `--kind approve`    a go-ahead for something risky you will do. Add
                    `--approve-phrase "deploy release 2.4"`; {OWNER} must type it
                    exactly. Use it for anything live or irreversible.

# Write it so {OWNER} can act without asking
  `nag add "One-line action" --kind check \\`
  `    --why "One or two sentences on why you need it." \\`
  `    --step "Short step." --step "Next step." [--detail "Anything else."]`
When a step has several parts, start it with a short heading and put each part
on its own line under it. Use real line breaks inside the quotes:
  `    --step "Make the channel`
  `- Press the plus sign beside Channels.`
  `- Name it alerts and make it private."`
The nag then shows a numbered heading, its points as a list, and a blank line
between steps. A blank line in `--why` or `--detail` starts a new paragraph.
Then say in chat, in one line, that you added nag #N, and carry on with
other in-scope work or end your turn.

# When {OWNER} answers
  • You are told inside your turn, even while busy: a note after a tool
    call, before your turn ends, or with your next prompt (OpenCode: a
    queued message). An idle chat is woken where its tool allows. If in
    doubt, run `nag inbox`. A wake-up only tells you to look; the
    answer is what `nag inbox` shows.
  • First say in one line what you understood the answer to mean.
  • A `do` answer only confirms the step. It is never approval of anything else.
  • Only an `approve` answer with the exact words is a go-ahead.
  • If the answer comes in the chat instead, run `nag settle N "their words"`:
    the nag stays on the board's answered list as "answered in chat", as a trail.
    `nag cancel N` is only for a nag that is no longer needed.

# When {OWNER} replies instead of answering
  • {OWNER_START} can reply on the nag before answering: a question, or
    something to fix ("the menu is missing"). You are told like an answer,
    marked "{OWNER_START} replied, NOT an answer"; `nag inbox` also shows every
    reply you have not answered.
  • A reply is never an answer or an approval, whatever its words. The nag
    stays open. Do not go ahead with what the nag asked for.
  • Fix the problem or answer, then reply on the nag: `nag reply N "…"`
    (no secrets). If {OWNER} is talking to you in this chat, say it there too.
    Then wait: {OWNER} may reply again, or answer the nag as usual.

# Never
  • Put secrets in a nag, or ask {OWNER} to type a password, token or code."""


AGENTS_BLOCK = """\
## Asking me for things (nag)

Whenever you ask me to do, look at, decide or approve something, add a nag with
the `nag` command and say it in the chat too, whether or not your work waits on
it, and also when I am in the chat with you. Progress updates and FYIs need none.
Read `nag guide` once before your first one and follow it. Never put passwords,
keys or codes in a nag."""


def _indent(text, spaces):
    return "\n".join(" " * spaces + line if line else "" for line in text.splitlines())


SETUP_PROMPT = f"""\
Please set up nag for me. nag is a command-line tool, already installed, that lets
coding agents like you ask me to do, check or approve something, and tells you
when I answer. (`nag setup` does the same in the terminal; this prompt is for
setups it cannot handle.) Do these steps in order:

1. Run `nag guide` and read it, so you know how nag is used.

2. Run `nag name`. If it says agents call me "the user", ask me what name agents
   should use for me, then run `nag name "<that name>"`.

3. Add the block below to the instructions file my agents always read. For each
   agent tool I use, that is its global file: Claude Code ~/.claude/CLAUDE.md,
   Codex ~/.codex/AGENTS.md, OpenCode ~/.config/opencode/AGENTS.md. If I keep my
   instructions in a project's AGENTS.md or CLAUDE.md instead, or you are not
   sure which file, ask me. Add the block once, at the end, and leave the rest
   of the file as it is. If the file already mentions nag, show me that part
   and ask before changing anything.

{_indent(AGENTS_BLOCK, 5)}

4. Connect each agent tool I have installed, and skip the ones I do not have:
   - Claude Code, in ~/.claude/settings.json: add "Bash(nag:*)" to
     permissions.allow, and add this hook group on each of the PostToolUse,
     Stop and UserPromptSubmit events:
       {{"hooks": [{{"type": "command", "command": "nag-hook", "timeout": 2}}]}}
   - Codex, in ~/.codex/hooks.json: the same hook group on the same three
     events. Then tell me to open /hooks in Codex and trust each nag-hook entry.
   - OpenCode: nothing to install. Make sure its bash permission lets agents
     run nag.
   Keep every existing setting and hook. If a tool cannot find nag-hook on its
   PATH, use the full path that `command -v nag-hook` prints.

5. If I use Herdr (its settings are in ~/.config/herdr/config.toml), and that
   file does not mention nag yet:
   - add a key that opens the board as a pop-up, at the end of the file, unless
     prefix+a is already used there (then ask me which key to use):
       [[keys.command]]
       key = "prefix+a"
       type = "popup"
       command = "nag board"
       description = "nag board"
       width = "90%"
       height = "90%"
   - show the waiting count in the tab bar: in the [ui] table, add
       tab_bar_right = [
         {{ type = "command", command = "nag status", interval_seconds = 5, timeout_seconds = 2 }},
       ]
     If tab_bar_right is already there, ask me before changing it.
   Herdr may run these without my PATH: use the full path that `command -v nag`
   prints. Then run `herdr config check`; if it reports a new problem, put the
   file back. If ~/.config/nag/config.toml has no board_hint, add
   board_hint = "Ctrl+B then A to open" (with my Herdr prefix if I changed it).
   Then run `herdr server reload-config` so an open Herdr picks it up.

6. Before you change a file, copy it to a backup next to it, show me the change,
   and wait for my OK.

7. Test it. Run:
     nag add "Test: answer this to finish setting up nag" \\
       --why "Checks that my answers reach you." \\
       --step "Answer it on the board (nag board), or run: nag done N"
   Tell me the nag's number, then wait. When you are told I answered (or if I
   say so in the chat), run `nag inbox` and tell me what you received.
"""
