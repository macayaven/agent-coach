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


def is_ours(handler) -> bool:
    return has_our_hook(json.dumps(handler))


def has_our_hook(text: str) -> bool:
    return "coach_hook.py" in text or "coach-hook" in text


class ByHand(Exception):
    """The installer can't finish this tool; the message says what the user has to do."""


# --- file helpers -----------------------------------------------------------


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".agent-coach.bak")


def write_text(path: Path, new: str, keep_backup: bool = True):
    """Write a file if its content changed. The first change to a file that isn't
    ours keeps a copy of the original beside it."""
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if new == old:
        return
    touched = old is not None and (BEGIN in old or has_our_hook(old))  # so it's no longer the original
    if keep_backup and old is not None and not touched and not backup_path(path).exists():
        shutil.copy2(path, backup_path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")


def write_block(path: Path, body: str):
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    block = f"{BEGIN}\n{body.rstrip()}\n{END}"
    if BEGIN in text and END in text:
        new = text[: text.index(BEGIN)] + block + text[text.index(END) + len(END) :]
    else:
        new = (text.rstrip() + "\n\n" if text.strip() else "") + block + "\n"
    write_text(path, new)


def remove_block(path: Path):
    """Take our managed block out of a file, putting the file back exactly as it
    was before the coach touched it when the saved original still matches."""
    bak = backup_path(path)
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if BEGIN in text and END in text:
            new = (text[: text.index(BEGIN)].rstrip() + "\n" + text[text.index(END) + len(END) :].lstrip()).strip()
            new = new + "\n" if new else ""
            if bak.exists():
                original = bak.read_text(encoding="utf-8")
                if original.strip() == new.strip():
                    new = original
            elif not new and not path.is_symlink():
                path.unlink()  # the coach created this file, and nothing else is in it
                return
            write_text(path, new, keep_backup=False)
    if bak.exists() and path.exists():
        saved, current = bak.read_text(encoding="utf-8"), path.read_text(encoding="utf-8")
        if saved == current or BEGIN in saved:  # nothing left worth keeping
            bak.unlink()


def write_own_file(path: Path, content: str):
    """Write a file that belongs to the coach (no backup: there is no original)."""
    write_text(path, content, keep_backup=False)


def edit_json(path: Path, change):
    """Apply change(data) to a JSON file, refusing to touch files we can't parse."""
    raw = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError as e:
        raise RuntimeError(f"{path} isn't plain JSON ({e}); add the hook by hand (see README)")
    try:
        change(data)
    except (AttributeError, TypeError) as e:
        raise RuntimeError(f"{path} isn't laid out as expected ({e}); add the hook by hand (see README)")
    write_text(path, json.dumps(data, indent=2) + "\n")


def remove_hooks(path: Path, events):
    """Take our hooks out of a settings file. If nothing else changed since the install,
    put the original back, or delete the file when the coach created it."""
    if not path.exists():
        return

    def change(d):
        for event in events:
            set_hook(d.get("hooks", {}), event, None)

    def without_our_scaffold(d):
        return {k: v for k, v in d.items() if (k, v) not in (("hooks", {}), ("version", 1))}

    edit_json(path, change)
    left = without_our_scaffold(json.loads(path.read_text(encoding="utf-8")))
    bak = backup_path(path)
    if not bak.exists():
        if not left and not path.is_symlink():
            path.unlink()
        return
    original = bak.read_text(encoding="utf-8")
    try:
        same = without_our_scaffold(json.loads(original) if original.strip() else {}) == left
    except (ValueError, AttributeError):
        same = False
    if same:
        write_text(path, original, keep_backup=False)
        bak.unlink()


def wants_hook(arg: str) -> bool:
    """Whether a tool should have our hook for this event; `coach reminder off` drops the per-prompt one."""
    return arg != "prompt" or coachlib.get_reminder() == "on"


def set_hook(hooks: dict, event: str, ours):
    """Put our entry for `event` in {event: [entry, ...]} hooks, or take it out if `ours` is None.
    It keeps its place in the list: Codex ties its trust in a hook to the hook's position."""
    entries = []
    for entry in hooks.get(event, []):
        if not is_ours(entry):
            entries.append(entry)
        elif ours is not None:
            entries.append(ours)
            ours = None
    if ours is not None:
        entries.append(ours)
    if entries:
        hooks[event] = entries
    else:
        hooks.pop(event, None)


def install_skills(dest: Path):
    """Symlink the skills so `coach update` reaches every tool; copy where symlinks fail."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in SKILL_NAMES:
        src, dst = REPO / "skills" / name, dest / name
        if dst.is_symlink():
            dst.unlink()
        elif dst.exists():
            if not (dst / COPY_MARKER).exists():
                raise RuntimeError(f"{dst} already exists and isn't ours; remove or rename it first")
            shutil.rmtree(dst)
        try:
            dst.symlink_to(src, target_is_directory=True)
        except OSError:
            shutil.copytree(src, dst)
            (dst / COPY_MARKER).write_text("")


def remove_skills(dest: Path):
    for name in SKILL_NAMES:
        dst = dest / name
        if dst.is_symlink():
            dst.unlink()
        elif (dst / COPY_MARKER).exists():
            shutil.rmtree(dst)


def hook_problems(path: Path, wanted):
    """What `coach doctor` finds wrong with the hooks in a settings file; wanted is (event, command) pairs."""
    try:
        hooks = json.loads(path.read_text(encoding="utf-8")).get("hooks", {})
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
        current = instructions().rstrip() in path.read_text(encoding="utf-8")
    except OSError:
        return [f"no rules in {path}"]
    return [] if current else [f"the rules in {path} are out of date"]


def instructions() -> str:
    mode = coachlib.get_mode()
    return coachlib.render(mode) if mode != "off" else coachlib.render_off_stub()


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
            data = json.loads((HOME / ".claude" / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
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
        return shutil.which("claude") is not None or os.path.exists(HOME / ".claude")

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
            settings = json.loads((HOME / ".claude" / "settings.json").read_text(encoding="utf-8"))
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
        changed = self.set_hooks()
        install_skills(HOME / ".agents" / "skills")
        return ["In Codex, run /hooks and trust the agent-coach hooks (Codex asks again whenever they change)."] if changed else []

    def uninstall(self):
        self.remove_old_block()
        remove_hooks(self.hooks_file(), [event for event, _ in self.EVENTS])

    def apply_reminder(self):
        self.set_hooks()

    def render(self):
        pass  # the hooks read the mode

    def update(self):
        return self.install()

    def problems(self):
        wanted = [(event, hook_command("codex", arg)) for event, arg in self.EVENTS if wants_hook(arg)]
        return hook_problems(self.hooks_file(), wanted) + skill_problems(HOME / ".agents" / "skills")

    def to_do(self):
        """Hooks Codex has no trust entry for: it skips those. Codex records trust in config.toml
        by file, event and position; the format isn't documented, so this is only a hint."""
        try:
            hooks = json.loads(self.hooks_file().read_text(encoding="utf-8"))["hooks"]
            config = codex_home() / "config.toml"
            trusted = config.read_text(encoding="utf-8") if config.exists() else ""
            waiting = [event for event, _ in self.EVENTS for i, group in enumerate(hooks.get(event, [])) if is_ours(group)
                       and f':{re.sub("(?<!^)(?=[A-Z])", "_", event).lower()}:{i}:0"]' not in trusted]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []
        return [f"Codex has no record that you trust its hooks ({', '.join(waiting)}): run /hooks in Codex"] if waiting else []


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
        self.set_hooks()
        install_skills(HOME / ".agents" / "skills")
        write_own_file(HOME / ".gemini" / "commands" / "coach.toml",
                       (REPO / "adapters" / "gemini" / "coach.toml").read_text())
        return []

    def uninstall(self):
        remove_block(HOME / ".gemini" / "GEMINI.md")
        remove_hooks(self.hooks_file(), [event for event, _ in self.EVENTS])
        (HOME / ".gemini" / "commands" / "coach.toml").unlink(missing_ok=True)

    def apply_reminder(self):
        self.set_hooks()

    def render(self):
        pass  # the hooks read the mode

    def update(self):
        self.install()

    def problems(self):
        wanted = [(event, hook_command("gemini", arg)) for event, arg in self.EVENTS if wants_hook(arg)]
        return hook_problems(self.hooks_file(), wanted) + skill_problems(HOME / ".agents" / "skills")


class Antigravity:
    """Antigravity App, IDE and CLI (`agy`). A global rules file of the coach's own."""

    name = "antigravity"

    def detect(self):
        return shutil.which("agy") is not None or os.path.exists(HOME / ".gemini" / "config")

    def rule_file(self) -> Path:
        return HOME / ".gemini" / "config" / "rules" / "agent-coach.md"

    def install(self):
        remove_block(HOME / ".gemini" / "GEMINI.md")  # earlier versions wrote the rules here
        self.render()
        install_skills(HOME / ".gemini" / "config" / "skills")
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
        self.set_hooks()
        install_skills(HOME / ".agents" / "skills")
        return ["If coaching doesn't show up in Cursor, paste `coach render` into Customize > Rules > User Rules."]

    def uninstall(self):
        remove_hooks(self.hooks_file(), [event for event, _ in self.EVENTS])

    def render(self):
        pass  # sessionStart reads the mode for each new chat

    def update(self):
        self.install()

    def problems(self):
        wanted = [(event, hook_command("cursor", arg)) for event, arg in self.EVENTS if wants_hook(arg)]
        return hook_problems(self.hooks_file(), wanted) + skill_problems(HOME / ".agents" / "skills")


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
        self.render()
        install_skills(HOME / ".copilot" / "skills")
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
    Yields (name, done, lines): ✓ worked, ! needs the user, ✗ failed."""
    for name in names:
        try:
            notes = step(ADAPTERS[name]) or []
            yield name, True, [f"✓ {name}"] + [f"    {n}" for n in notes]
        except ByHand as e:
            yield name, True, [f"! {name}: {e}"]
        except (RuntimeError, OSError) as e:
            yield name, False, [f"✗ {name}: {e}"]


def failed(lines) -> bool:
    return any(line.startswith("✗") for line in lines)


def install(names=None):
    names = pick(names, [n for n, a in ADAPTERS.items() if a.detect()])
    if not coachlib.state_dir().joinpath("mode").exists():
        coachlib.set_mode(coachlib.DEFAULT_MODE)
    write_launcher()
    done = set(load_installed()["tools"])
    lines = []
    for name, ok, report in each(names, lambda a: a.install()):
        if ok:
            done.add(name)
        lines += report
    save_installed(done)
    lines.append(link_cli())
    lines.append(coachlib.status_line())
    return lines


def uninstall(names=None):
    done = set(load_installed()["tools"])
    names = pick(names, sorted(done))
    lines = []
    for name in names:
        try:
            ADAPTERS[name].uninstall()
            done.discard(name)
            lines.append(f"✓ removed {name}")
        except (RuntimeError, OSError) as e:
            lines.append(f"✗ {name}: {e}")
    if not done & SHARED_SKILL_USERS:
        remove_skills(HOME / ".agents" / "skills")
    if not done and os.name != "nt":
        launcher_path().unlink(missing_ok=True)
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
    for name in done:
        if name not in PROMPT_HOOK_TOOLS:
            continue
        try:
            ADAPTERS[name].apply_reminder()
            lines.append(f"✓ {name}: per-prompt hook {'added' if value == 'on' else 'removed'}")
        except (RuntimeError, OSError) as e:
            lines.append(f"✗ {name}: {e}")
    if "codex" in done:
        lines.append("    In Codex, run /hooks and trust the agent-coach hooks again (Codex asks whenever they change).")
    if value == "off" and "claude" in done:
        lines.append("✓ claude: the plugin's prompt hook still runs, but adds nothing")
    return lines


def refresh():
    """Rewrite the coach's own rules files after a mode change. Returns a line for each tool that failed."""
    return [line for _, ok, report in each(load_installed()["tools"], lambda a: a.render()) if not ok for line in report]


def update():
    write_launcher()
    return [line for _, _, report in each(load_installed()["tools"], lambda a: a.update()) for line in report]


def doctor():
    installed = load_installed()
    done = set(installed["tools"])
    yield f"Checkout: {REPO}{version()}"
    if done and installed.get("repo") != str(REPO):
        yield f"✗ the tools were installed from another checkout: {installed.get('repo')}"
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
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or not target.exists():
        if target.is_symlink():
            target.unlink()
        target.symlink_to(REPO / "bin" / "coach")
    else:
        return f"! {target} is another program, so `coach` isn't on your PATH. Run it as {REPO / 'bin' / 'coach'}"
    on_path = str(target.parent) in os.environ.get("PATH", "").split(os.pathsep)
    return f"`coach` linked at {target}" + ("" if on_path else " (add ~/.local/bin to your PATH)")
