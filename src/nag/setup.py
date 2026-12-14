"""`nag setup`: set your name and connect your agent tools, asking before each change.

It changes only files it is allowed to, backs each one up first, and running it twice
changes nothing the second time. `nag setup --undo` takes out what it added.

What it adds, per tool found on this computer:
- The short nag block to the tool's own instructions file, which the tool reads in every
  project (or, with --project, to this folder's AGENTS.md or CLAUDE.md). The block sits
  between two invisible markers, so --undo can find it again.
- Claude Code: permission to run nag, and nag-hook on three events in settings.json.
- Codex: nag-hook on the same three events in hooks.json (Codex then asks you to trust it).
- OpenCode: permission to run nag, only when its settings ask before every command.

A file that already mentions nag is left alone, so a setup made by hand is never touched.
"""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .config import CONFIG_FILE, read_config
from .guide import AGENTS_BLOCK
from .text import paint

START = "<!-- nag:start -->"
END = "<!-- nag:end -->"
BLOCK = f"{START}\n{AGENTS_BLOCK}\n{END}\n"
EVENTS = ("PostToolUse", "Stop", "UserPromptSubmit")
CLAUDE_PERMISSION = "Bash(nag:*)"
OPENCODE_PATTERNS = ("nag", "nag *")
NAG_HOOK = re.compile(r"nag(-pending)?-hook")
MENTIONS_NAG = re.compile(r"\bnag\b")


class Unreadable(Exception):
    """A settings file that is not plain JSON (for example JSON with comments)."""


# ---------- where each tool keeps its files ----------

def _config_home():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def claude_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def codex_dir():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def opencode_dir():
    return _config_home() / "opencode"


def _found(folder, program, *places):
    return folder.is_dir() or bool(shutil.which(program)) or any(Path(p).exists() for p in places)


def hook_command():
    """nag-hook's full path when it can be found: agent tools may run hooks without your PATH."""
    return shutil.which("nag-hook") or "nag-hook"


# ---------- the changes ----------

def read_json(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text() or "{}")
    except (OSError, ValueError):
        raise Unreadable(path) from None
    if not isinstance(data, dict):
        raise Unreadable(path)
    return data


def _nag_group(group):
    """A hook group that runs nag-hook."""
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(hooks, list) and any(NAG_HOOK.search(str(hook.get("command", "")))
                                           for hook in hooks if isinstance(hook, dict))


def _hook_lists(data):
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict) or not all(isinstance(hooks.get(event, []), list) for event in EVENTS):
        raise Unreadable("hooks")
    return hooks


def has_hooks(data):
    hooks = _hook_lists(data)
    return all(any(_nag_group(group) for group in hooks.get(event, [])) for event in EVENTS)


def add_hooks(data, command):
    """Add a nag-hook group at the end of each event, so existing hooks keep their places."""
    hooks = _hook_lists(data)
    data["hooks"] = hooks
    for event in EVENTS:
        groups = hooks.setdefault(event, [])
        if not any(_nag_group(group) for group in groups):
            groups.append({"hooks": [{"type": "command", "command": command, "timeout": 2}]})


def remove_hooks(data):
    hooks = _hook_lists(data)
    for event in EVENTS:
        if event in hooks:
            hooks[event] = [group for group in hooks[event] if not _nag_group(group)]
            if not hooks[event]:
                del hooks[event]
    if "hooks" in data and not hooks:
        del data["hooks"]


def _allow_list(data):
    permissions = data.get("permissions", {})
    allow = permissions.get("allow", []) if isinstance(permissions, dict) else None
    if not isinstance(allow, list):
        raise Unreadable("permissions")
    return permissions, allow


def has_claude_permission(data):
    return any(str(rule).startswith("Bash(nag") for rule in _allow_list(data)[1])


def add_claude_permission(data):
    permissions, allow = _allow_list(data)
    allow.append(CLAUDE_PERMISSION)
    permissions["allow"] = allow
    data["permissions"] = permissions


def remove_claude_permission(data):
    permissions, allow = _allow_list(data)
    if CLAUDE_PERMISSION in allow:
        permissions["allow"] = [rule for rule in allow if rule != CLAUDE_PERMISSION]


def _opencode_bash(data):
    permission = data.get("permission")
    return permission.get("bash") if isinstance(permission, dict) else permission


def opencode_needs_permission(data):
    """Only when OpenCode's bash rules are a list of patterns without nag: otherwise it already
    lets agents run commands, or asks about every command, which the person chose."""
    bash = _opencode_bash(data)
    return isinstance(bash, dict) and not any(MENTIONS_NAG.match(pattern) for pattern in bash)


def add_opencode_permission(data):
    bash = _opencode_bash(data)
    for pattern in OPENCODE_PATTERNS:
        bash[pattern] = "allow"


def remove_opencode_permission(data):
    bash = _opencode_bash(data)
    if isinstance(bash, dict):
        for pattern in OPENCODE_PATTERNS:
            if bash.get(pattern) == "allow":
                del bash[pattern]


def add_block(text):
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + BLOCK


def update_block(text):
    """The marked nag block replaced with the current one (its wording changes between versions)."""
    return re.sub(re.escape(START) + r".*?" + re.escape(END) + r"\n?", lambda _: BLOCK, text, count=1, flags=re.S)


def remove_block(text):
    """The text without the marked nag block; None when there is no marked block."""
    pattern = re.compile(r"\n*" + re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.S)
    if not pattern.search(text):
        return None
    left = pattern.sub("\n", text).strip("\n")
    return left + "\n" if left else ""


# ---------- one tool ----------

class Change:
    """One change to one file: `edit` turns the file's content into the new content."""

    def __init__(self, label, path, edit, as_json=True):
        self.label, self.path, self.edit, self.as_json = label, path, edit, as_json

    def apply(self, stamp, backed_up):
        if self.as_json:
            data = read_json(self.path)
            self.edit(data)
            new = json.dumps(data, indent=2) + "\n"
        else:
            new = self.edit(self.path.read_text() if self.path.exists() else "")
        old = self.path.read_text() if self.path.exists() else None
        if new == old:
            return None
        backup = None
        if old is not None and self.path not in backed_up:
            # One backup per file per run: the file as it was before nag setup touched it.
            backup = self.path.with_name(f"{self.path.name}.nag-backup-{stamp}")
            shutil.copy2(self.path, backup)
        # A file this run created needs no backup when a later change edits it.
        backed_up.add(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(new)
        return backup


def _home_path(path):
    try:
        return "~/" + str(Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)


class Tool:
    def __init__(self, name, found, instructions):
        self.name, self.found, self.instructions = name, found, instructions
        self.changes, self.notes, self.after = [], [], []

    def plan_block(self, planned):
        """`planned`: instructions files another tool already adds the block to, and which tool."""
        path = self.instructions
        text = path.read_text() if path.exists() else ""
        if path in planned:
            self.notes.append(f"{_home_path(path)}: shared with {planned[path]}, which adds the block.")
        elif remove_block(text) is not None:
            if BLOCK not in text:
                self.changes.append(Change(f"update the nag block in {_home_path(path)} to this version's wording",
                                           path, update_block, as_json=False))
                planned[path] = self.name
        elif MENTIONS_NAG.search(text):
            self.notes.append(f"{_home_path(path)} already mentions nag: left as it is.")
        else:
            self.changes.append(Change(f"add the nag block to {_home_path(path)}", path, add_block, as_json=False))
            planned[path] = self.name

    def plan_json(self, path, label, needed, edit):
        try:
            if needed(read_json(path)):
                self.changes.append(Change(f"{label} ({_home_path(path)})", path, edit))
        except Unreadable:
            self.notes.append(f"{_home_path(path)} could not be read as plain JSON, so nag did not change it. "
                              "To do it by hand, see the setup guide: "
                              "https://github.com/danielsannn84/nag/blob/main/docs/setup.md")


def plan(project=False):
    """What `nag setup` would change, per agent tool."""
    here = Path.cwd()
    project_claude = here / "CLAUDE.md"
    if project_claude.exists() and "@AGENTS.md" in project_claude.read_text():
        project_claude = here / "AGENTS.md"
    command = hook_command()

    claude = Tool("Claude Code", _found(claude_dir(), "claude"),
                  project_claude if project else claude_dir() / "CLAUDE.md")
    codex = Tool("Codex", _found(codex_dir(), "codex"), here / "AGENTS.md" if project else codex_dir() / "AGENTS.md")
    opencode = Tool("OpenCode", _found(opencode_dir(), "opencode", Path.home() / ".opencode/bin/opencode"),
                    here / "AGENTS.md" if project else opencode_dir() / "AGENTS.md")
    tools = [claude, codex, opencode]
    planned = {}
    for tool in tools:
        if tool.found:
            tool.plan_block(planned)

    if claude.found:
        settings = claude_dir() / "settings.json"
        claude.plan_json(settings, "let Claude run nag without asking each time",
                         lambda data: not has_claude_permission(data), add_claude_permission)
        claude.plan_json(settings, "add nag-hook, so a chat is told when you answer",
                         lambda data: not has_hooks(data), lambda data: add_hooks(data, command))
    if codex.found:
        codex.plan_json(codex_dir() / "hooks.json", "add nag-hook, so a chat is told when you answer",
                        lambda data: not has_hooks(data), lambda data: add_hooks(data, command))
        if any("nag-hook" in change.label for change in codex.changes):
            codex.after.append("In Codex, open /hooks and trust the three nag-hook entries. "
                               "Codex skips a new hook until you do.")
    if opencode.found:
        opencode.plan_json(opencode_dir() / "opencode.json", "let OpenCode run nag without asking each time",
                           opencode_needs_permission, add_opencode_permission)
    return tools


def plan_undo(project=False):
    """What `nag setup --undo` would take out, per agent tool."""
    tools = plan(project)
    for tool in tools:
        tool.changes, tool.notes, tool.after = [], [], []
        if not tool.found:
            continue
        path = tool.instructions
        text = path.read_text() if path.exists() else ""
        if path in [other.instructions for other in tools[:tools.index(tool)] if other.found]:
            continue
        if remove_block(text) is not None:
            tool.changes.append(Change(f"take the nag block out of {_home_path(path)}", path,
                                       remove_block, as_json=False))
        elif MENTIONS_NAG.search(text):
            tool.notes.append(f"{_home_path(path)} mentions nag, but nag setup did not add it: left as it is.")

    def json_undo(tool, path, label, present, edit):
        try:
            if path.exists() and present(read_json(path)):
                tool.changes.append(Change(f"{label} ({_home_path(path)})", path, edit))
        except Unreadable:
            tool.notes.append(f"{_home_path(path)} could not be read as plain JSON: left as it is.")

    claude, codex, opencode = tools
    if claude.found:
        settings = claude_dir() / "settings.json"
        json_undo(claude, settings, "take out the nag permission",
                  lambda data: CLAUDE_PERMISSION in _allow_list(data)[1], remove_claude_permission)
        json_undo(claude, settings, "take out nag-hook",
                  lambda data: any(any(_nag_group(g) for g in _hook_lists(data).get(e, [])) for e in EVENTS),
                  remove_hooks)
    if codex.found:
        json_undo(codex, codex_dir() / "hooks.json", "take out nag-hook",
                  lambda data: any(any(_nag_group(g) for g in _hook_lists(data).get(e, [])) for e in EVENTS),
                  remove_hooks)
    if opencode.found:
        json_undo(opencode, opencode_dir() / "opencode.json", "take out the nag permission",
                  lambda data: isinstance(_opencode_bash(data), dict)
                  and any(_opencode_bash(data).get(p) == "allow" for p in OPENCODE_PATTERNS),
                  remove_opencode_permission)
    return tools


# ---------- talking to the person ----------

class Asker:
    def __init__(self, yes):
        self.yes = yes

    def confirm(self, question):
        if self.yes:
            print(f"{question} yes")
            return True
        while True:
            try:
                reply = input(f"{question} [Y/n] ").strip().lower()
            except EOFError:
                print()
                return False
            if reply in ("", "y", "yes"):
                return True
            if reply in ("n", "no"):
                return False
            print("Please answer y or n.")

    def text(self, question, default):
        if self.yes:
            return default
        try:
            reply = " ".join(input(f"{question} [{default}] " if default else f"{question} ").split())
        except EOFError:
            print()
            return default
        return reply or default


def _git_name():
    try:
        out = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(out.stdout.split())


def save_name(name):
    settings = {key: value for key, value in read_config().items() if isinstance(value, str)}
    settings["owner"] = name
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # JSON string quoting is valid TOML for these plain text values.
    CONFIG_FILE.write_text("".join(f"{key} = {json.dumps(value)}\n" for key, value in settings.items()))


def ask_name(asker, name):
    current = " ".join(str(read_config().get("owner") or "").split())
    print(paint("Your name", "heading"))
    print("Agents use it when they talk about you, for example \"Sam answered\".")
    if name:
        chosen = name
    elif asker.yes:
        chosen = ""
    else:
        chosen = asker.text("What should agents call you?", current or _git_name().split(" ")[0])
    chosen = chosen[:40]
    if chosen and chosen != current:
        save_name(chosen)
        print(f"Saved: agents call you \"{chosen}\".")
    elif current:
        print(f"Agents call you \"{current}\".")
    else:
        print('Skipped. Set it later with: nag name "Your name"')
    print()


def run(yes=False, project=False, undo=False, name=None):
    asker = Asker(yes)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    print(paint("nag setup", "heading") + (" (undo)" if undo else ""))
    print("Nothing changes without your yes. Each file is backed up before it changes.\n")
    if not undo:
        ask_name(asker, name)
    tools = plan_undo(project) if undo else plan(project)
    if not undo and any(change.as_json is False for tool in tools for change in tool.changes):
        print("Agents use nag only when their instructions say so. This is the block nag adds:\n")
        print("\n".join("    " + line if line else "" for line in AGENTS_BLOCK.splitlines()))
        print()
    changed, after, backed_up = False, [], set()
    for tool in tools:
        print(paint(tool.name, "heading"))
        if not tool.found:
            print("Not found on this computer: skipped.\n")
            continue
        for note in tool.notes:
            print(f"- {note}")
        if not tool.changes:
            print("Nothing to change." if undo else "Already set up.")
            print()
            continue
        for change in tool.changes:
            print(f"- {change.label}")
        if asker.confirm("Make these changes?" if not undo else "Take these out?"):
            for change in tool.changes:
                try:
                    backup = change.apply(stamp, backed_up)
                except (OSError, Unreadable) as error:
                    print(f"  Could not change {_home_path(change.path)}: {error}")
                    continue
                changed = True
                if backup:
                    print(f"  Backed up {_home_path(change.path)} to {backup.name}")
            print("Done.")
            after += tool.after
        else:
            print("Skipped.")
        print()
    if undo:
        print("Your name and your nags are kept. To remove nag itself: brew uninstall nag, "
              "or uv tool uninstall nag.")
        return
    for line in after:
        print(paint(line, "amber"))
    if changed:
        print("Chats that are already open pick this up when you restart them.")
    print("To test it, ask any agent: \"send me a test nag\". Answer it on the board "
          "(nag board), and the agent should tell you what you answered.")
