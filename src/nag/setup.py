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
- Herdr: a key that opens the board as a pop-up, and the waiting count in its tab bar, in its
  config.toml between two `# nag:start` / `# nag:end` comment lines; then, when the key was
  added and you have no board_hint, a hint in nag's own config file so pop-ups and the count
  say which key opens the board. Herdr checks the file (`herdr config check`): if it reports a
  new problem, the file is put back as it was. A running Herdr is asked to reload it.

A file that already mentions nag is left alone, so a setup made by hand is never touched.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import tomllib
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
GUIDE = "https://github.com/danielsannn84/nag/blob/main/docs/setup.md"
HERDR_GUIDE = GUIDE + "#herdr-optional"
# What nag adds to Herdr's config.toml sits between these two lines, so --undo can find it.
HERDR_MARKED = re.compile(r"\n*^# nag:start\n.*?^# nag:end$\n?", re.S | re.M)
HERDR_KEY = "prefix+a"
HERDR_PREFIX = "ctrl+b"  # Herdr's default prefix key
UI_HEADER = re.compile(r"^[ \t]*\[[ \t]*ui[ \t]*\][ \t]*(#.*)?$", re.M)


class Unreadable(Exception):
    """A settings file that is not plain JSON (for example JSON with comments)."""


class NotChanged(Exception):
    """A change that was not made, or was put back; the message says why."""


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


def nag_command(what):
    """`nag <what>` with nag's full path when it can be found: Herdr may run commands without your PATH."""
    path = shutil.which("nag")
    return f"{shlex.quote(path)} {what}" if path else f"nag {what}"


def herdr_config():
    """Herdr's config.toml: HERDR_CONFIG_PATH, else herdr/config.toml in your config folder."""
    return Path(os.environ.get("HERDR_CONFIG_PATH") or _config_home() / "herdr/config.toml")


def herdr_program():
    """The herdr program's path, or None. ~/.local/bin comes first, as it may not be on your PATH."""
    for variable in ("NAG_HERDR_BIN", "HERDR_BIN_PATH"):
        if os.environ.get(variable):
            return shutil.which(os.environ[variable])
    place = Path.home() / ".local/bin/herdr"
    return str(place) if os.access(place, os.X_OK) else shutil.which("herdr")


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

    def __init__(self, label, path, edit, as_json=True, needs=None):
        self.label, self.path, self.edit, self.as_json = label, path, edit, as_json
        # Another change this one is made only after, such as the hint for a Herdr key.
        self.needs = needs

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
        # Called with the changes that were made; returns the closing lines (as `after`).
        self.finish = None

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
                              f"To do it by hand, see the setup guide: {GUIDE}")


def plan(project=False):
    """What `nag setup` would change, per agent tool, then Herdr."""
    return [*plan_agents(project), plan_herdr()]


def plan_agents(project=False):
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
    """What `nag setup --undo` would take out, per agent tool, then Herdr."""
    return [*plan_agents_undo(project), plan_herdr_undo()]


def plan_agents_undo(project=False):
    """What `nag setup --undo` would take out, per agent tool."""
    tools = plan_agents(project)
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


# ---------- Herdr ----------

def _marked(body):
    return f"# nag:start\n{body}# nag:end\n"


def remove_marked(text):
    """Herdr's config without what nag setup added to it."""
    while match := HERDR_MARKED.search(text):
        text = text[:match.start()] + ("\n" if match.start() else "") + text[match.end():]
    return text


def _key_block():
    return ("[[keys.command]]\n"
            f'key = "{HERDR_KEY}"\n'
            'type = "popup"\n'
            f"command = {json.dumps(nag_command('board'))}\n"
            'description = "nag board"\n'
            'width = "90%"\n'
            'height = "90%"\n')


def _count_line():
    return ("tab_bar_right = [\n"
            f'  {{ type = "command", command = {json.dumps(nag_command("status"))}, '
            "interval_seconds = 5, timeout_seconds = 2 },\n"
            "]\n")


def _append(text, body):
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + _marked(body)


def add_key(text):
    return _append(text, _key_block())


def add_count(text):
    """The count directly under the [ui] header when there is exactly one, else a [ui] table at the end."""
    headers = list(UI_HEADER.finditer(text))
    if len(headers) != 1:
        return _append(text, "[ui]\n" + _count_line())
    end = headers[0].end()
    return text[:end] + "\n" + _marked(_count_line()).rstrip("\n") + (text[end:] or "\n")


def _table(data, name):
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def _nag_entries(entries):
    return [entry for entry in entries if isinstance(entry, dict) and MENTIONS_NAG.search(str(entry.get("command")))] \
        if isinstance(entries, list) else []


def nag_keys(data):
    return _nag_entries(_table(data, "keys").get("command"))


def nag_counts(data):
    return _nag_entries(_table(data, "ui").get("tab_bar_right"))


def _without_nag(data):
    """The parsed config without nag's key and count, to check that an edit changed nothing else."""
    data = json.loads(json.dumps(data, default=str))
    for table, name in (("keys", "command"), ("ui", "tab_bar_right")):
        part = data.get(table)
        if isinstance(part, dict) and isinstance(part.get(name), list):
            part[name] = [entry for entry in part[name] if entry not in _nag_entries(part[name])]
            if not part[name]:
                del part[name]
            if not part:
                del data[table]
    return data


def safe_edit(text, edit):
    """`edit(text)` when the result is valid TOML holding all it held before plus one nag entry; else None."""
    try:
        before, new = tomllib.loads(text), edit(text)
        after = tomllib.loads(new)
    except ValueError:
        return None
    entries = (len(nag_keys(after)), len(nag_counts(after)))
    if _without_nag(after) != _without_nag(before) or max(entries) > 1 \
            or sum(entries) != len(nag_keys(before)) + len(nag_counts(before)) + 1:
        return None
    return new


def _checked(edit):
    def apply(text):
        new = safe_edit(text, edit)
        if new is None:
            raise NotChanged("nag could not make this change safely, so it left the file as it is.")
        return new
    return apply


def key_taken(data):
    """Whether one of the person's Herdr keys is already prefix+a."""
    keys = _table(data, "keys")
    values = [value for value in keys.values() if isinstance(value, (str, list))]
    values += [entry.get("key") for entry in keys.get("command", []) if isinstance(entry, dict)] \
        if isinstance(keys.get("command"), list) else []
    flat = [item for value in values for item in (value if isinstance(value, list) else [value])]
    return any(isinstance(item, str) and item.replace(" ", "").lower() == HERDR_KEY for item in flat)


def board_keys(data):
    """How to press the board's key, in words: "Ctrl+B then A" with Herdr's default prefix."""
    prefix = _table(data, "keys").get("prefix", HERDR_PREFIX)
    if isinstance(prefix, list):  # Herdr accepts several prefixes: name the first
        prefix = next((item for item in prefix if isinstance(item, str)), None)
    if not isinstance(prefix, str) or not prefix.strip():
        return "your Herdr prefix, then A"
    words = "+".join(part.upper() if len(part) == 1 else part.capitalize() for part in prefix.strip().split("+"))
    return f"{words} then A"


def herdr_run(*args):
    """Run herdr: (exit code, output lines), or None when herdr is not found or does not run."""
    program = herdr_program()
    if not program:
        return None
    try:
        out = subprocess.run([program, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.returncode, [line for line in (out.stdout + out.stderr).splitlines() if line.strip()]


class HerdrChange(Change):
    """A change to Herdr's config.toml, put back as it was when `herdr config check` reports a new problem."""

    def __init__(self, label, path, edit):
        super().__init__(label, path, edit, as_json=False)

    def apply(self, stamp, backed_up):
        old = self.path.read_bytes() if self.path.exists() else None
        had_backup = self.path in backed_up
        before = herdr_run("config", "check")
        backup = super().apply(stamp, backed_up)
        after = herdr_run("config", "check")
        if not after or after[0] == 0:
            return backup
        problems = [line for line in after[1] if line not in (before[1] if before else [])
                    and line != "config: issues found"]
        if before and before[0] != 0 and not problems:
            return backup  # Herdr's own complaints about the file from before, none new
        if old is None:
            self.path.unlink(missing_ok=True)
        else:
            self.path.write_bytes(old)
        if backup:
            backup.unlink(missing_ok=True)
        if not had_backup:
            backed_up.discard(self.path)
        raise NotChanged("Herdr reported a problem with the new setting, so nag put the file back as it was"
                         + (f": {problems[0]}" if problems else "."))


def _herdr_tool():
    path = herdr_config()
    tool = Tool("Herdr", path.parent.is_dir() or herdr_program() is not None, None)
    return tool, path


def _read_herdr(tool, path):
    """Herdr's config text and its parsed settings, or None with a note."""
    try:
        text = path.read_text() if path.exists() else ""
        return text, tomllib.loads(text)
    except (OSError, ValueError):
        tool.notes.append(f"{_home_path(path)} could not be read as TOML, so nag did not change it. "
                          f"To do it by hand, see the setup guide: {HERDR_GUIDE}")
        return None


def herdr_reload(applied):
    """Ask a running Herdr to load the changed config.toml."""
    if not any(isinstance(change, HerdrChange) for change in applied):
        return
    result = herdr_run("server", "reload-config")
    if result and result[0] == 0:
        print("Herdr has reloaded its settings.")
    elif result and "server_not_running" in " ".join(result[1]):
        print("Herdr is not running now: it uses the new settings when it starts.")
    else:
        print("If Herdr is open, reload its settings: choose reload config in its menu, "
              "or run: herdr server reload-config")


def plan_herdr():
    """What `nag setup` would change for Herdr: a key for the board, and the waiting count in its tab bar."""
    tool, path = _herdr_tool()
    tool.board = None
    if not tool.found:
        return tool
    read = _read_herdr(tool, path)
    if read is None:
        return tool
    text, data = read
    where = _home_path(path)
    if MENTIONS_NAG.search(remove_marked(text)):
        tool.notes.append(f"{where} already mentions nag: left as it is.")
        return tool
    keys = board_keys(data)
    key = None
    if "[[keys.command]]" in "".join(match.group() for match in HERDR_MARKED.finditer(text)):
        tool.board = keys  # set up by an earlier run
    if not nag_keys(data):
        if key_taken(data):
            tool.notes.append(f"{HERDR_KEY} is already used in {where}, so nag added no key for the board. "
                              f"To open the board with another key, see the setup guide: {HERDR_GUIDE}")
        elif safe_edit(text, add_key) is None:
            tool.notes.append(f"nag could not add a key for the board to {where} safely. "
                              f"To add it by hand, see the setup guide: {HERDR_GUIDE}")
        else:
            key = HerdrChange(f"add a key: {keys} opens the nag board as a pop-up ({where})", path, _checked(add_key))
            tool.changes.append(key)
    if not nag_counts(data):
        if "tab_bar_right" in _table(data, "ui"):
            tool.notes.append(f"The tab bar already has items of your own (tab_bar_right), so nag did not change "
                              f"it. To add the waiting count, see the setup guide: {HERDR_GUIDE}")
        elif safe_edit(text, add_count) is None:
            tool.notes.append(f"nag could not add the waiting count to {where} safely. "
                              f"To add it by hand, see the setup guide: {HERDR_GUIDE}")
        else:
            tool.changes.append(HerdrChange(f"show the number of waiting nags at the right of the tab bar ({where})",
                                            path, _checked(add_count)))
    hint = f"{keys} to open"
    if key and not read_config().get("board_hint"):
        tool.changes.append(Change(f'make nag\'s pop-ups and waiting count say "{hint}" ({_home_path(CONFIG_FILE)})',
                                   CONFIG_FILE, lambda text: set_setting(text, "board_hint", hint),
                                   as_json=False, needs=key))

    def finish(applied):
        herdr_reload(applied)
        made = [change for change in applied if isinstance(change, HerdrChange)]
        if not made:
            return []
        if key in made:
            tool.board = keys
        parts = ([f"{keys} opens the board"] if key in made else []) \
            + (["the tab bar shows how many nags are waiting, when any are"] if len(made) > (key in made) else [])
        return ["In Herdr, " + ", and ".join(parts) + "."]
    tool.finish = finish
    return tool


def plan_herdr_undo():
    """What `nag setup --undo` would take out of Herdr's config, and the hint it added to nag's."""
    tool, path = _herdr_tool()
    if not tool.found:
        return tool
    read = _read_herdr(tool, path)
    if read is None:
        return tool
    text, data = read
    where = _home_path(path)
    ours = "".join(match.group() for match in HERDR_MARKED.finditer(text))
    if ours:
        what = " and ".join(name for name, there in (("the nag key", "[[keys.command]]" in ours),
                                                     ("the waiting count", "tab_bar_right" in ours)) if there)
        tool.changes.append(HerdrChange(f"take {what or 'what nag added'} out of {where}", path, remove_marked))
        hint = f"{board_keys(data)} to open"
        if "[[keys.command]]" in ours and read_config().get("board_hint") == hint:
            tool.changes.append(Change(f"take the board hint out of {_home_path(CONFIG_FILE)}", CONFIG_FILE,
                                       lambda text: remove_setting(text, "board_hint", hint), as_json=False))
    elif MENTIONS_NAG.search(text):
        tool.notes.append(f"{where} mentions nag, but nag setup did not add it: left as it is.")

    def finish(applied):
        herdr_reload(applied)
        return []
    tool.finish = finish
    return tool


# ---------- nag's own config file ----------

_TABLE = re.compile(r"[ \t]*\[")


def _setting_line(lines, end, key):
    pattern = re.compile(rf"[ \t]*{re.escape(key)}[ \t]*=")
    return next((index for index in range(end) if pattern.match(lines[index])), None)


def _config_lines(text):
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    # Plain settings come before the first [table]; anything after it belongs to that table.
    return lines, next((index for index, line in enumerate(lines) if _TABLE.match(line)), len(lines))


def _parses_to(text, key, value):
    try:
        return tomllib.loads(text).get(key) == value
    except ValueError:
        return False


def set_setting(text, key, value):
    """nag's config file with one text setting set, and everything else in it kept as it is."""
    lines, end = _config_lines(text)
    line = f"{key} = {json.dumps(value)}\n"  # JSON string quoting is valid TOML for these values
    index = _setting_line(lines, end, key)
    if index is not None:
        lines[index] = line
    else:
        while end and not lines[end - 1].strip() and end < len(lines):
            end -= 1
        lines.insert(end, line)
    new = "".join(lines)
    if not _parses_to(new, key, value):
        raise Unreadable(CONFIG_FILE)
    return new


def remove_setting(text, key, value):
    """nag's config file without the setting, when it still has that value."""
    lines, end = _config_lines(text)
    index = _setting_line(lines, end, key)
    if index is None or not _parses_to(lines[index], key, value):
        return text
    del lines[index]
    new = "".join(lines)
    if not _parses_to(new, key, None):
        raise Unreadable(CONFIG_FILE)
    return new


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
    """Save the name in nag's config file, keeping every other setting in it."""
    try:
        text = set_setting(CONFIG_FILE.read_text() if CONFIG_FILE.exists() else "", "owner", name)
    except (OSError, Unreadable):
        text = f"owner = {json.dumps(name)}\n"  # a file that cannot be read as TOML is replaced
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(text)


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
    backed_up = set()
    if not undo:
        new_config = not CONFIG_FILE.exists()
        ask_name(asker, name)
        if new_config and CONFIG_FILE.exists():
            backed_up.add(CONFIG_FILE)  # made just now for the name: nothing to back up
    tools = plan_undo(project) if undo else plan(project)
    if not undo and any(change.path == tool.instructions for tool in tools for change in tool.changes):
        print("Agents use nag only when their instructions say so. This is the block nag adds:\n")
        print("\n".join("    " + line if line else "" for line in AGENTS_BLOCK.splitlines()))
        print()
    changed, after = False, []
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
            applied = []
            for change in tool.changes:
                if change.needs is not None and change.needs not in applied:
                    continue
                try:
                    backup = change.apply(stamp, backed_up)
                except NotChanged as error:
                    print(f"  {error}")
                    continue
                except (OSError, Unreadable) as error:
                    print(f"  Could not change {_home_path(change.path)}: {error}")
                    continue
                applied.append(change)
                # Agent chats pick up their changes when restarted; Herdr is reloaded instead.
                changed = changed or tool.instructions is not None
                if backup:
                    print(f"  Backed up {_home_path(change.path)} to {backup.name}")
            after += tool.finish(applied) if tool.finish else tool.after if applied else []
            print("Done." if applied else "Nothing was changed.")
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
    board = next((tool.board for tool in tools if getattr(tool, "board", None)), None)
    where = f"{board} in Herdr, or nag board" if board else "nag board"
    print(f"To test it, ask any agent: \"send me a test nag\". Answer it on the board "
          f"({where}), and the agent should tell you what you answered.")
