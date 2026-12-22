"""Install agent-coach into each coding agent's user-level configuration.

Each tool gets the strongest mechanism it supports, and the coach keeps to files
of its own: it adds hooks, or a rules file that belongs to it, and never writes
its rules into an instruction file you share with other things.
  - Hooks at session start and on every prompt: Claude Code, Codex, Gemini CLI.
  - Hooks at session start: Cursor.
  - A rules file of its own: Antigravity, VS Code Copilot.
Plus the portable Agent Skills (`agent-coach`, `coach`, `coach-audit`) wherever skills are read.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import coachlib

HOME = Path.home()
REPO = coachlib.REPO
SKILL_NAMES = ("agent-coach", "coach", "coach-audit")
COPY_MARKER = ".installed-by-agent-coach"
BEGIN = "<!-- agent-coach:begin (managed by `coach`; edits inside this block are overwritten) -->"
END = "<!-- agent-coach:end -->"


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or HOME / ".codex")


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")


def launcher_path() -> Path:
    return coachlib.state_dir().parent / "bin" / "coach-hook"


def hook_command(tool: str, event: str) -> str:
    """The command a tool runs for a hook. It goes through a launcher, so the command
    stays the same when Python or the checkout moves."""
    if os.name == "nt":
        return f'"{sys.executable}" "{REPO / "hooks" / "coach_hook.py"}" {tool} {event}'
    return f'"{launcher_path()}" {tool} {event}'


def write_launcher():
    """A small shell script that runs the hook with whichever Python 3 is available."""
    if os.name == "nt":
        return
    hook = REPO / "hooks" / "coach_hook.py"
    script = (
        "#!/bin/sh\n"
        "# Written by `coach install`. Runs the agent-coach hook with whichever Python 3\n"
        "# is available, so the hooks keep working after a Python upgrade.\n"
        f'for py in "{sys.executable}" python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do\n'
        '  if command -v "$py" > /dev/null 2>&1; then\n'
        f'    exec "$py" "{hook}" "$@"\n'
        "  fi\n"
        "done\n"
        "# No Python: add nothing, and never hold up the prompt.\n"
        'if [ "$1" = cursor ] && [ "$2" = prompt ]; then echo \'{"continue": true}\'; else echo \'{}\'; fi\n'
    )
    path = launcher_path()
    write_text(path, script, keep_backup=False)
    path.chmod(0o755)


# The whole of `"<...>/bin/coach-hook" codex prompt`, or `"<python>" "<...>/hooks/coach_hook.py" codex prompt`
OUR_COMMAND = re.compile(r'(?:"[^"]*[/\\]coach-hook"|"[^"]*" "[^"]*[/\\]coach_hook\.py")'
                         r' (?:codex|gemini|cursor) (?:session-start|prompt)')


def is_ours(handler) -> bool:
    """Whether a hook handler is one the coach wrote."""
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and bool(OUR_COMMAND.fullmatch(command))


def is_our_link(link: Path, *tail) -> bool:
    """Whether a link points at this file or folder in a coach checkout, or where one used to be."""
    target = Path(os.path.join(link.parent, os.readlink(link)))
    if target.parts[-len(tail):] != tail:
        return False
    checkout = target.parents[len(tail) - 1]
    if os.path.exists(target):
        return os.path.exists(checkout / "hooks" / "coach_hook.py")
    return checkout.name == "agent-coach" or str(checkout) == load_installed().get("repo")


class ByHand(Exception):
    """The installer can't finish this tool; the message says what the user has to do."""


# --- file helpers -----------------------------------------------------------


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".agent-coach.bak")


def read_text(path: Path) -> str:
    """A file's text with its line endings as they are, so it can be put back exactly."""
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{path} isn't UTF-8 text, so the coach can't edit it safely")


def write_text(path: Path, new: str, keep_backup: bool = True):
    """Write a file if its content changed. The first change to a file with anything
    of yours in it keeps a copy beside it."""
    old = read_text(path) if path.exists() else None
    if new == old:
        return
    if keep_backup and old is not None and not only_ours(old) and not backup_path(path).exists():
        shutil.copy2(path, backup_path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(new.encode("utf-8"))


def only_ours(text: str) -> bool:
    """Whether a file holds nothing but what the coach put there."""
    if BEGIN in text:
        return text.count(BEGIN) == text.count(END) == 1 and not without_block(text)
    try:
        data = json.loads(text)
        return not same(strip_hooks(data), data) and not without_shell(strip_hooks(data))
    except (ValueError, AttributeError, TypeError):
        return False


def split_block(path: Path, text: str):
    """The text before and after our block, or None when there's no block."""
    if BEGIN not in text and END not in text:
        return None
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(END) < text.index(BEGIN):
        # Guessing where the block ends could take your text with it.
        raise RuntimeError(f"the agent-coach block in {path} is damaged; delete its lines by hand, then run this again")
    return text[: text.index(BEGIN)], text[text.index(END) + len(END) :]


def without_block(text: str) -> str:
    before, after = text[: text.index(BEGIN)], text[text.index(END) + len(END) :]
    kept = (before.rstrip() + "\n" + after.lstrip()).strip()
    return kept + "\n" if kept else ""


def write_block(path: Path, body: str):
    text = read_text(path) if path.exists() else ""
    block = f"{BEGIN}\n{body.rstrip()}\n{END}"
    around = split_block(path, text)
    if around:
        new = around[0] + block + around[1]
    else:
        new = (text.rstrip() + "\n\n" if text.strip() else "") + block + "\n"
    write_text(path, new)


def remove_block(path: Path):
    """Take our managed block out of a file, putting the file back exactly as it
    was before the coach touched it when the saved original still matches."""
    bak = backup_path(path)
    if path.exists():
        text = read_text(path)
        if split_block(path, text):
            new = without_block(text)
            if bak.exists():
                original = read_text(bak)
                if original.strip() == new.strip():
                    new = original
            elif not new and not path.is_symlink():
                path.unlink()  # the coach created this file, and nothing else is in it
                return
            write_text(path, new, keep_backup=False)
    if bak.exists() and path.exists():
        saved, current = read_text(bak), read_text(path)
        if saved == current or BEGIN in saved:  # nothing left worth keeping
            bak.unlink()


def write_own_file(path: Path, content: str):
    """Write a file that belongs to the coach (no backup: there is no original)."""
    write_text(path, content, keep_backup=False)


def edit_json(path: Path, change):
    """Apply change(data) to a JSON file, refusing to touch files we can't parse."""
    raw = read_text(path) if path.exists() else ""
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError as e:
        raise RuntimeError(f"{path} isn't plain JSON ({e}); add the hook by hand (see README)")
    try:
        change(data)
    except (AttributeError, TypeError) as e:
        raise RuntimeError(f"{path} isn't laid out as expected ({e}); add the hook by hand (see README)")
    write_text(path, json.dumps(data, indent=2) + "\n")


def same(a, b) -> bool:
    """Whether two JSON values are equal. Python's == takes 1 and true for the same."""
    return json.dumps(a) == json.dumps(b)


def strip_hooks(data: dict) -> dict:
    """A copy of a settings file's data without our hooks."""
    data = json.loads(json.dumps(data))
    hooks = data.get("hooks", {})
    for event in [name for name, entries in hooks.items() if isinstance(entries, list)]:
        set_hook(hooks, event, None)
    return data


def without_shell(data: dict) -> dict:
    """The data without the empty structure we add around our hooks."""
    data = dict(data)
    if isinstance(data.get("hooks"), dict):
        data["hooks"] = {event: entries for event, entries in data["hooks"].items() if entries != []}
    return {k: v for k, v in data.items() if not same([k, v], ["hooks", {}]) and not same([k, v], ["version", 1])}


def remove_hooks(path: Path, events):
    """Take our hooks out of a settings file. If nothing else changed since the install,
    put the original back, or delete the file when the coach created it."""
    if not path.exists():
        return

    def change(d):
        for event in events:
            set_hook(d.get("hooks", {}), event, None)

    edit_json(path, change)
    left = without_shell(json.loads(read_text(path)))
    bak = backup_path(path)
    if not bak.exists():
        if not left and not path.is_symlink():
            path.unlink()
        return
    original = read_text(bak)
    try:
        data = json.loads(original) if original.strip() else {}
        stripped = strip_hooks(data)
    except (ValueError, AttributeError, TypeError):
        return  # the backup isn't something we can compare, so keep both
    if not same(without_shell(stripped), left):
        return  # you changed the file since, so keep both
    if same(stripped, data):  # a true original, from before our hooks
        write_text(path, original, keep_backup=False)
    bak.unlink()


def wants_hook(arg: str) -> bool:
    """Whether a tool should have our hook for this event; `coach reminder off` drops the per-prompt one."""
    return arg != "prompt" or coachlib.get_reminder() == "on"


def set_hook(hooks: dict, event: str, ours):
    """Put our entry for `event` in {event: [entry, ...]} hooks, or take it out if `ours` is None.
    An entry is a handler (Cursor) or a group, {"hooks": [handler, ...]}, which may hold yours too.
    Ours keeps its place: Codex ties its trust in a hook to the hook's position."""
    if not isinstance(hooks, dict) or not isinstance(hooks.get(event, []), list):
        raise TypeError(f"{event} hooks aren't a list")
    entries, new = [], ours
    for entry in hooks.get(event, []):
        group = entry.get("hooks") if isinstance(entry, dict) else None
        if is_ours(entry):
            entries += [new] if new is not None else []
            new = None
        elif isinstance(group, list) and any(map(is_ours, group)):
            kept = []
            for handler in group:
                if not is_ours(handler):
                    kept.append(handler)
                elif new is not None and "hooks" in new:
                    kept += new["hooks"]
                    new = None
            entries += [dict(entry, hooks=kept)] if kept else []
        else:
            entries.append(entry)
    if new is not None:
        entries.append(new)
    if entries:
        hooks[event] = entries
    elif hooks.get(event):  # an empty list that was already there stays
        del hooks[event]


def shared_skills() -> Path:
    """The skills folder that Codex, Gemini and Cursor all read."""
    return HOME / ".agents" / "skills"


def is_our_skill(dst: Path) -> bool:
    return is_our_link(dst, "skills", dst.name) if dst.is_symlink() else (dst / COPY_MARKER).exists()


def install_skills(dest: Path):
    """Symlink the skills so `coach update` reaches every tool; copy where symlinks fail."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in SKILL_NAMES:  # check them all before changing any
        dst = dest / name
        if not is_our_skill(dst) and (dst.is_symlink() or dst.exists()):
            raise RuntimeError(f"{dst} already exists and isn't ours; remove or rename it first")
    for name in SKILL_NAMES:
        src, dst = REPO / "skills" / name, dest / name
        if dst.is_symlink():
            dst.unlink()
        elif dst.exists():
            shutil.rmtree(dst)
        try:
            dst.symlink_to(src, target_is_directory=True)
        except OSError:
            shutil.copytree(src, dst)
            (dst / COPY_MARKER).write_text("")


def remove_skills(dest: Path):
    if dest != shared_skills() and os.path.realpath(dest) == os.path.realpath(shared_skills()):
        return  # a link to the shared folder; uninstall() clears that once no tool needs it
    for name in SKILL_NAMES:
        dst = dest / name
        if not is_our_skill(dst):
            continue
        if dst.is_symlink():
            dst.unlink()
        else:
            shutil.rmtree(dst)


def hook_problems(path: Path, wanted):
    """What `coach doctor` finds wrong with the hooks in a settings file; wanted is (event, command) pairs."""
    try:
        hooks = json.loads(read_text(path)).get("hooks", {})
        missing = [event for event, command in wanted if json.dumps(command) not in json.dumps(hooks.get(event, []))]
    except (OSError, ValueError, AttributeError) as e:
        return [f"can't read the hooks in {path} ({e.__class__.__name__})"]
    problems = [f"no current {event} hook in {path}" for event in missing]
    if os.name != "nt" and not os.access(launcher_path(), os.X_OK):
        problems.append(f"the hook launcher {launcher_path()} is missing")
    return problems


def skill_problems(dest: Path):
    return [f"no {name} skill in {dest}" for name in SKILL_NAMES if not os.path.exists(dest / name / "SKILL.md")]


def rules_problems(path: Path):
    try:
        text = read_text(path)
    except (OSError, ValueError) as e:
        return [f"can't read the rules: {e}"]
    # Old techniques add a line to the rules. `coach status` reports that, so it's no fault here.
    current = any(instructions(day).rstrip() in text for day in (None, coachlib.techniques_reviewed()))
    return [] if current else [f"the rules in {path} are out of date"]


def instructions(today=None) -> str:
    mode = coachlib.get_mode()
    return coachlib.render(mode, today) if mode != "off" else coachlib.render_off_stub()


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"`{' '.join(cmd)}` failed: {(result.stderr or result.stdout).strip()}")


# --- adapters ---------------------------------------------------------------
#
# Each adapter: detect() -> bool, install() -> [notes], uninstall(), render() to
# rewrite its own rules file after a mode change, update() -> [notes] after `git pull`,
# problems() -> what `coach doctor` finds missing or out of date.
# detect() uses os.path.exists: a folder it can't look into means "not found".
# Path.exists raises PermissionError there up to Python 3.13, which aborted
# `coach install` and `coach doctor`.


class Claude:
    """Claude Code CLI, desktop app and IDE extensions: installed as a plugin from this checkout."""

    name = "claude"
    PLUGIN = "agent-coach@agent-coach"

    def listed(self) -> bool:
        """Whether Claude Code has the plugin, going by its own record."""
        try:
            data = json.loads(read_text(claude_home() / "plugins" / "installed_plugins.json"))
            return bool(data["plugins"].get(self.PLUGIN))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False

    def by_hand(self):
        if self.listed():
            return ByHand("`claude` isn't on PATH, so the plugin wasn't refreshed. "
                          f"In Claude Code, run: /plugin marketplace update agent-coach  then  /plugin update {self.PLUGIN}")
        return ByHand("`claude` isn't on PATH, so the plugin isn't installed yet. "
                      f"In Claude Code, run: /plugin marketplace add {REPO}  then  /plugin install {self.PLUGIN}")

    def detect(self):
        return shutil.which("claude") is not None or os.path.exists(claude_home())

    def install(self):
        if not shutil.which("claude"):
            raise self.by_hand()
        run(["claude", "plugin", "marketplace", "add", str(REPO)])
        run(["claude", "plugin", "install", self.PLUGIN])
        return ["Restart Claude Code to load the plugin."]

    def uninstall(self):
        if shutil.which("claude"):
            run(["claude", "plugin", "uninstall", self.PLUGIN])
            run(["claude", "plugin", "marketplace", "remove", "agent-coach"])
        elif self.listed():
            raise ByHand("`claude` isn't on PATH, so the plugin is still there. "
                         f"In Claude Code, run: /plugin uninstall {self.PLUGIN}")

    def render(self):
        pass  # the plugin's hooks read the mode on every prompt

    def update(self):
        if not shutil.which("claude"):
            raise self.by_hand()
        run(["claude", "plugin", "marketplace", "update", "agent-coach"])
        run(["claude", "plugin", "update", self.PLUGIN])

    def problems(self):
        if not self.listed():
            return ["Claude Code doesn't list the plugin"]
        try:
            settings = json.loads(read_text(claude_home() / "settings.json"))
            on = settings["enabledPlugins"].get(self.PLUGIN) is not False
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            on = True  # nothing says it's off
        return [] if on else ["the plugin is turned off in Claude Code"]


class Codex:
    """Codex CLI, IDE extension and desktop app (they share $CODEX_HOME). Hooks only."""

    name = "codex"
    EVENTS = (("SessionStart", "session-start"), ("UserPromptSubmit", "prompt"))

    def detect(self):
        return shutil.which("codex") is not None or os.path.exists(codex_home())

    def remove_old_block(self):
        # Earlier versions wrote the rules into AGENTS.md.
        for name in ("AGENTS.md", "AGENTS.override.md"):
            remove_block(codex_home() / name)

    def hooks_file(self) -> Path:
        return codex_home() / "hooks.json"

    def set_hooks(self) -> bool:
        """Write our hooks. Returns whether the file changed, because then Codex may ask to trust them."""
        def change(d):
            for event, arg in self.EVENTS:
                group = {"hooks": [{"type": "command", "command": hook_command("codex", arg),
                                    "statusMessage": "agent-coach"}]}
                set_hook(d.setdefault("hooks", {}), event, group if wants_hook(arg) else None)

        path = self.hooks_file()
        before = path.read_bytes() if path.exists() else None
        edit_json(path, change)
        return path.read_bytes() != before

    def install(self):
        self.remove_old_block()
        install_skills(shared_skills())  # first: it can refuse, and then no hook should be live
        changed = self.set_hooks()
        return ["In Codex, run /hooks and trust the agent-coach hooks (Codex asks again whenever they change)."] if changed else []

    def uninstall(self):
        self.remove_old_block()
        remove_hooks(self.hooks_file(), [event for event, _ in self.EVENTS])

    def apply_reminder(self):
        self.set_hooks()

    def render(self):
        pass  # the hooks read the mode

    def update(self):
        return self.install() or self.to_do()

    def problems(self):
        wanted = [(event, hook_command("codex", arg)) for event, arg in self.EVENTS if wants_hook(arg)]
        return hook_problems(self.hooks_file(), wanted) + skill_problems(shared_skills())

    def hook_trust(self):
        """{event: trust status} for the coach's hooks, from Codex itself, or None if it can't be asked.
        Its config file can't tell: an entry there outlives a change to the hook, which Codex then skips."""
        codex = shutil.which("codex")
        if not codex:
            return None
        messages = [{"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-coach", "version": "0"}}},
                    {"method": "initialized"},
                    {"id": 2, "method": "hooks/list", "params": {"cwds": [str(HOME)]}}]
        try:
            with subprocess.Popen([codex, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as server:
                timer = threading.Timer(15, server.kill)
                timer.start()
                try:
                    server.stdin.write("".join(json.dumps(m) + "\n" for m in messages).encode())
                    server.stdin.flush()
                    replies = (json.loads(line) for line in server.stdout)
                    folders = next(r for r in replies if r.get("id") == 2)["result"]["data"]
                finally:
                    timer.cancel()
                    server.kill()
            return {h["eventName"][0].upper() + h["eventName"][1:]: h["trustStatus"] if h["enabled"] else "turned off"
                    for folder in folders for h in folder["hooks"] if is_ours(h)}
        except (OSError, ValueError, LookupError, TypeError, AttributeError, StopIteration):
            return None

    def to_do(self):
        """Codex skips a hook you haven't trusted, or that changed or moved since."""
        trust = self.hook_trust()
        if trust is None:
            return ["couldn't ask Codex whether it trusts the coach's hooks. To check, run /hooks in Codex"]
        status = {event: trust.get(event, "not listed") for event, arg in self.EVENTS if wants_hook(arg)}
        skipped = [f"{event} ({state})" for event, state in status.items() if state not in ("trusted", "managed")]
        return [f"Codex skips these coach hooks until you trust them: {', '.join(skipped)}. Run /hooks in Codex"] if skipped else []


class Gemini:
    """Gemini CLI (API-key and Enterprise users; consumers moved to Antigravity CLI). Hooks only."""

    name = "gemini"
    EVENTS = (("SessionStart", "session-start"), ("BeforeAgent", "prompt"))

    def detect(self):
        return shutil.which("gemini") is not None or os.path.exists(HOME / ".gemini" / "settings.json")

    def hooks_file(self) -> Path:
        return HOME / ".gemini" / "settings.json"

    def set_hooks(self):
        def change(d):
            for event, arg in self.EVENTS:
                group = {"hooks": [{"type": "command", "name": "agent-coach",
                                    "command": hook_command("gemini", arg), "timeout": 10000}]}
                set_hook(d.setdefault("hooks", {}), event, group if wants_hook(arg) else None)

        edit_json(self.hooks_file(), change)

    def install(self):
        remove_block(HOME / ".gemini" / "GEMINI.md")  # earlier versions wrote the rules here
        install_skills(shared_skills())
        self.set_hooks()
        if self.command_file().exists() and not self.owns_command():
            return [f"{self.command_file()} is your own command, so /coach wasn't added. Type `coach <mode>` instead."]
        write_own_file(self.command_file(), read_text(REPO / "adapters" / "gemini" / "coach.toml"))
        return []

    def command_file(self) -> Path:
        return HOME / ".gemini" / "commands" / "coach.toml"

    def owns_command(self) -> bool:
        return self.command_file().exists() and self.command_file().read_bytes().startswith(b'description = "agent-coach: ')

    def uninstall(self):
        remove_block(HOME / ".gemini" / "GEMINI.md")
        remove_hooks(self.hooks_file(), [event for event, _ in self.EVENTS])
        if self.owns_command():
            self.command_file().unlink()

    def apply_reminder(self):
        self.set_hooks()

    def render(self):
        pass  # the hooks read the mode

    def update(self):
        self.install()

    def problems(self):
        wanted = [(event, hook_command("gemini", arg)) for event, arg in self.EVENTS if wants_hook(arg)]
        return hook_problems(self.hooks_file(), wanted) + skill_problems(shared_skills())


class Antigravity:
    """Antigravity App, IDE and CLI (`agy`). A global rules file of the coach's own."""

    name = "antigravity"

    def detect(self):
        return shutil.which("agy") is not None or os.path.exists(HOME / ".gemini" / "config")

    def rule_file(self) -> Path:
        return HOME / ".gemini" / "config" / "rules" / "agent-coach.md"

    def install(self):
        remove_block(HOME / ".gemini" / "GEMINI.md")  # earlier versions wrote the rules here
        install_skills(HOME / ".gemini" / "config" / "skills")  # first: it can refuse, and then no rules should be live
        self.render()
        return ["Antigravity reads the mode when a session starts. To switch mid-session, say `coach <mode>` in chat."]

    def uninstall(self):
        remove_block(HOME / ".gemini" / "GEMINI.md")
        self.rule_file().unlink(missing_ok=True)
        remove_skills(HOME / ".gemini" / "config" / "skills")

    def render(self):
        # Antigravity drops a rules file that has no valid trigger.
        write_own_file(self.rule_file(), "---\ntrigger: always_on\n---\n\n" + instructions())

    def update(self):
        self.install()

    def problems(self):
        return rules_problems(self.rule_file()) + skill_problems(HOME / ".gemini" / "config" / "skills")


class Cursor:
    """Cursor IDE and `agent` CLI. User Rules aren't files, so a sessionStart hook injects the rules."""

    name = "cursor"
    EVENTS = (("sessionStart", "session-start"), ("beforeSubmitPrompt", "prompt"))

    def detect(self):
        return os.path.exists(HOME / ".cursor") or shutil.which("cursor") is not None

    def hooks_file(self) -> Path:
        return HOME / ".cursor" / "hooks.json"

    def set_hooks(self):
        def change(d):
            d.setdefault("version", 1)
            for event, arg in self.EVENTS:
                entry = {"command": hook_command("cursor", arg)}
                set_hook(d.setdefault("hooks", {}), event, entry if wants_hook(arg) else None)

        edit_json(self.hooks_file(), change)

    def apply_reminder(self):
        self.set_hooks()

    def install(self):
        install_skills(shared_skills())
        self.set_hooks()
        return ["If coaching doesn't show up in Cursor, paste `coach render` into Customize > Rules > User Rules."]

    def uninstall(self):
        remove_hooks(self.hooks_file(), [event for event, _ in self.EVENTS])

    def render(self):
        pass  # sessionStart reads the mode for each new chat

    def update(self):
        self.install()

    def problems(self):
        wanted = [(event, hook_command("cursor", arg)) for event, arg in self.EVENTS if wants_hook(arg)]
        return hook_problems(self.hooks_file(), wanted) + skill_problems(shared_skills())


class VSCode:
    """VS Code with GitHub Copilot (Copilot harness; the Claude and Codex harnesses use those adapters)."""

    name = "vscode"

    def detect(self):
        return os.path.exists(HOME / ".copilot") or shutil.which("code") is not None

    def general_file(self) -> Path:
        return HOME / ".copilot" / "copilot-instructions.md"

    def own_file(self) -> Path:
        return HOME / ".copilot" / "instructions" / "agent-coach.instructions.md"

    def install(self):
        install_skills(HOME / ".copilot" / "skills")  # first: it can refuse, and then no rules should be live
        self.render()
        return []

    def uninstall(self):
        remove_block(self.general_file())
        self.own_file().unlink(missing_ok=True)
        remove_skills(HOME / ".copilot" / "skills")

    def render(self):
        # Copilot's general file is the surest always-on place. If it is a link to a
        # file you keep elsewhere, leave that file alone and use one of our own.
        if self.general_file().is_symlink():
            remove_block(self.general_file())
            write_own_file(self.own_file(), '---\napplyTo: "**"\n---\n\n' + instructions())
        else:
            self.own_file().unlink(missing_ok=True)
            write_block(self.general_file(), instructions())

    def update(self):
        self.install()

    def problems(self):
        rules = self.own_file() if self.general_file().is_symlink() else self.general_file()
        return rules_problems(rules) + skill_problems(HOME / ".copilot" / "skills")


ADAPTERS = {a.name: a for a in (Claude(), Codex(), Gemini(), Antigravity(), Cursor(), VSCode())}
SHARED_SKILL_USERS = {"codex", "gemini", "cursor"}  # all read ~/.agents/skills


# --- install state ----------------------------------------------------------


def installed_path() -> Path:
    return coachlib.state_dir() / "installed.json"


def load_installed() -> dict:
    try:
        return json.loads(installed_path().read_text())
    except (OSError, ValueError):
        return {"repo": str(REPO), "tools": []}


def save_installed(tools):
    installed_path().parent.mkdir(parents=True, exist_ok=True)
    installed_path().write_text(json.dumps({"repo": str(REPO), "tools": sorted(tools)}, indent=2) + "\n")


def pick(names, default):
    if not names or names == ["all"]:
        return default
    unknown = [n for n in names if n not in ADAPTERS]
    if unknown:
        raise SystemExit(f"unknown tool(s): {', '.join(unknown)}. Choose from: {', '.join(ADAPTERS)}")
    return names


def each(names, step):
    """Run step(adapter) for each tool; one that fails doesn't stop the others.
    Yields (name, mark, lines): ✓ worked, ! needs the user, ✗ failed."""
    for name in names:
        try:
            notes = step(ADAPTERS[name]) or []
            yield name, "✓", [f"✓ {name}"] + [f"    {n}" for n in notes]
        except ByHand as e:
            yield name, "!", [f"! {name}: {e}"]
        except (RuntimeError, OSError, ValueError) as e:
            yield name, "✗", [f"✗ {name}: {e}"]
        except Exception as e:  # a bug in the coach: still finish the other tools and record what's installed
            yield name, "✗", [f"✗ {name}: unexpected {e.__class__.__name__}: {e}"]


def failed(lines) -> bool:
    return any(line.startswith("✗") for line in lines)


def install(names=None):
    names = pick(names, [n for n, a in ADAPTERS.items() if a.detect()])
    if not coachlib.state_dir().joinpath("mode").exists():
        coachlib.set_mode(coachlib.DEFAULT_MODE)
    write_launcher()
    done = set(load_installed()["tools"])
    lines = []
    for name, mark, report in each(names, lambda a: a.install()):
        if mark != "✗":
            done.add(name)
        lines += report
    lines.append(link_cli())
    save_installed(done)  # last: until then it says where the checkout used to be
    lines.append(coachlib.status_line())
    return lines


def uninstall(names=None):
    done = set(load_installed()["tools"])
    names = pick(names, sorted(done))
    lines = []
    for name, mark, report in each(names, lambda a: a.uninstall()):
        if mark == "✓":
            done.discard(name)
            report = [f"✓ removed {name}"]
        lines += report
    try:
        if not done & SHARED_SKILL_USERS:
            remove_skills(shared_skills())
        if not done and os.name != "nt":
            launcher_path().unlink(missing_ok=True)
    except OSError as e:
        lines.append(f"✗ couldn't remove everything: {e}")
    save_installed(done)
    return lines


# Tools whose per-prompt hook entry the installer writes, so `coach reminder` adds or removes it.
# Claude Code's hooks come with the plugin and can't be turned off one at a time: there the
# hook keeps running and adds nothing while the reminder is off.
PROMPT_HOOK_TOOLS = ("codex", "gemini", "cursor")


def apply_reminder():
    """Match every installed tool's per-prompt hook to the saved reminder setting."""
    value = coachlib.get_reminder()
    done = load_installed()["tools"]
    lines = [f"agent-coach per-prompt reminder: {value}"]
    for name, mark, report in each([n for n in done if n in PROMPT_HOOK_TOOLS], lambda a: a.apply_reminder()):
        lines += [f"✓ {name}: per-prompt hook {'added' if value == 'on' else 'removed'}"] if mark == "✓" else report
    if "codex" in done:
        lines.append("    In Codex, run /hooks and trust the agent-coach hooks again (Codex asks whenever they change).")
    if value == "off" and "claude" in done:
        lines.append("✓ claude: the plugin's prompt hook still runs, but adds nothing")
    return lines


def refresh():
    """Rewrite the coach's own rules files after a mode change. Returns a line for each tool that failed."""
    return [line for _, mark, report in each(load_installed()["tools"], lambda a: a.render()) if mark == "✗" for line in report]


def update():
    write_launcher()
    tools = load_installed()["tools"]
    lines = [line for _, _, report in each(tools, lambda a: a.update()) for line in report]
    save_installed(tools)  # the checkout may have moved
    return lines


def doctor():
    installed = load_installed()
    done = set(installed["tools"])
    yield f"Checkout: {REPO}{version()}"
    if done and installed.get("repo") != str(REPO):
        yield f"✗ the tools were installed from another checkout, {installed.get('repo')}. To use this one, run its `coach install`"
    for name, adapter in ADAPTERS.items():
        state = "installed" if name in done else ("detected" if adapter.detect() else "not found")
        yield f"  {name:<12} {state:<10} {adapter.__doc__.strip()}"
        problems = adapter.problems() if name in done else []
        for problem in problems:
            yield f"✗ {name}: {problem}"
        if problems:
            yield f"    To fix it, run: coach install {name}"
        for note in adapter.to_do() if name == "codex" and name in done else []:
            yield f"! {name}: {note}"
    yield "Estimated context cost (tokens):"
    for label, tokens in coachlib.context_cost().items():
        yield f"  {tokens:>5}  {label}"


def version() -> str:
    """The checkout's commit and its date, or nothing when it isn't a git checkout."""
    try:
        out = subprocess.run(["git", "-C", str(REPO), "log", "-1", "--format=%h, %cd", "--date=short"],
                             capture_output=True, text=True)
    except OSError:
        return ""
    return f" ({out.stdout.strip()})" if out.returncode == 0 and out.stdout.strip() else ""


def pack(out: Path = None) -> Path:
    """Zip the agent-coach skill for upload to claude.ai, the Gemini app or ChatGPT."""
    out = out or REPO / "dist" / "agent-coach-skill.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    skill = coachlib.SKILL_DIR
    files = [skill / "SKILL.md", skill / "references" / "index.md", skill / "references" / "retired.md"]
    files += sorted(coachlib.TECHNIQUES.glob("*.md"))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(path, f"agent-coach/{path.relative_to(skill).as_posix()}")
    return out


def link_cli():
    """Put `coach` on PATH via ~/.local/bin (POSIX). On Windows, print how to run it."""
    if os.name == "nt":
        return f'Run the CLI as: "{sys.executable}" "{REPO / "bin" / "coach"}"'
    target = HOME / ".local" / "bin" / "coach"
    try:
        if not (is_our_link(target, "bin", "coach") if target.is_symlink() else not target.exists()):
            return f"! {target} is another program, so `coach` wasn't linked there. Run it as {REPO / 'bin' / 'coach'}"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        target.symlink_to(REPO / "bin" / "coach")
    except OSError as e:
        return f"! couldn't link `coach` ({e}). Run it as {REPO / 'bin' / 'coach'}"
    on_path = str(target.parent) in os.environ.get("PATH", "").split(os.pathsep)
    return f"`coach` linked at {target}" + ("" if on_path else " (add ~/.local/bin to your PATH)")
