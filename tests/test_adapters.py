import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import adapters  # noqa: E402
import coachlib  # noqa: E402


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        env = {"AGENT_COACH_STATE": str(self.home / ".agent-coach" / "state"), "CODEX_HOME": str(self.home / ".codex")}
        self.ask_codex = adapters.Codex.hook_trust  # the tests below never start the real Codex
        trusted = {"SessionStart": "trusted", "UserPromptSubmit": "trusted"}
        for patcher in (mock.patch.object(adapters, "HOME", self.home), mock.patch.dict(os.environ, env),
                        mock.patch.object(adapters.Codex, "hook_trust", lambda self: trusted)):
            patcher.start()
            self.addCleanup(patcher.stop)
        for key in ("CLAUDE_CONFIG_DIR", "AGENT_COACH_MODE", "EVAL_AGENT_COACH_MODE", "AGENT_COACH_REMINDER", "EVAL_AGENT_COACH_REMINDER"):
            os.environ.pop(key, None)
        self.addCleanup(self.tmp.cleanup)

    def read(self, rel):
        return (self.home / rel).read_text()


class BlockTests(FakeHome):
    def test_block_keeps_existing_content_and_is_idempotent(self):
        path = self.home / "AGENTS.md"
        path.write_text("# My rules\n\nUse tabs.\n")
        adapters.write_block(path, "v1")
        adapters.write_block(path, "v2")
        text = path.read_text()
        self.assertTrue(text.startswith("# My rules\n\nUse tabs.\n"))
        self.assertEqual(text.count(adapters.BEGIN), 1)
        self.assertIn("v2", text)
        self.assertNotIn("v1", text)
        adapters.remove_block(path)
        self.assertEqual(path.read_text(), "# My rules\n\nUse tabs.\n")

    def test_first_change_leaves_a_backup(self):
        path = self.home / "AGENTS.md"
        path.write_text("original\n")
        adapters.write_block(path, "v1")
        self.assertEqual((self.home / "AGENTS.md.agent-coach.bak").read_text(), "original\n")

    def test_refuses_to_rewrite_json_it_cannot_parse(self):
        path = self.home / "settings.json"
        path.write_text('{ // comment\n "a": 1 }')
        with self.assertRaises(RuntimeError):
            adapters.edit_json(path, lambda d: d.update(b=2))
        self.assertIn("// comment", path.read_text())


class BlockRemovalTests(FakeHome):
    def test_removal_restores_the_original_bytes_and_drops_the_backup(self):
        path = self.home / "AGENTS.md"
        original = "# Mine\n\nNo trailing newline, two blank lines above the end\n\n\n"
        path.write_text(original)
        adapters.write_block(path, "rules")
        adapters.remove_block(path)
        self.assertEqual(path.read_text(), original)
        self.assertFalse((self.home / "AGENTS.md.agent-coach.bak").exists())

    def test_removal_keeps_edits_made_after_the_block_was_added(self):
        path = self.home / "AGENTS.md"
        path.write_text("old line\n")
        adapters.write_block(path, "rules")
        path.write_text("new line\n\n" + path.read_text().split("old line\n", 1)[1].lstrip())
        adapters.remove_block(path)
        self.assertEqual(path.read_text(), "new line\n")
        self.assertTrue((self.home / "AGENTS.md.agent-coach.bak").exists())  # differs, so it's kept


class InstallTests(FakeHome):
    def hooks(self, rel):
        return json.loads(self.read(rel))["hooks"]

    def test_codex_uses_hooks_and_leaves_agents_md_alone(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "AGENTS.md").write_text("# Mine\n")
        (self.home / ".codex" / "hooks.json").write_text(json.dumps(
            {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]}}))
        adapters.install(["codex"])
        adapters.install(["codex"])  # twice: must not duplicate
        self.assertEqual(self.read(".codex/AGENTS.md"), "# Mine\n")
        hooks = self.hooks(".codex/hooks.json")
        self.assertEqual(len(hooks["SessionStart"]), 1)
        self.assertIn("codex session-start", hooks["SessionStart"][0]["hooks"][0]["command"])
        self.assertEqual(len(hooks["UserPromptSubmit"]), 2)
        self.assertEqual(hooks["UserPromptSubmit"][0]["hooks"][0]["command"], "mine.sh")
        self.assertTrue((self.home / ".agents/skills/agent-coach/SKILL.md").exists())

        adapters.uninstall(["codex"])
        hooks = self.hooks(".codex/hooks.json")
        self.assertNotIn("SessionStart", hooks)
        self.assertEqual([g["hooks"][0]["command"] for g in hooks["UserPromptSubmit"]], ["mine.sh"])
        self.assertFalse((self.home / ".agents/skills/agent-coach").exists())

    def test_install_cleans_up_a_block_an_earlier_version_wrote_through_a_link(self):
        # A setup like a shared "canon" file that several tools' instruction files link to.
        canon = self.home / "vault" / "canon.md"
        canon.parent.mkdir()
        original = "# Canon\n\nShared rules.\n"
        canon.write_text(original)
        for rel in (".codex/AGENTS.md", ".gemini/GEMINI.md"):
            link = self.home / rel
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(canon)
        adapters.write_block(self.home / ".codex" / "AGENTS.md", "old rules")  # what earlier versions did
        self.assertIn("old rules", canon.read_text())

        adapters.install(["codex", "gemini", "antigravity"])
        self.assertEqual(canon.read_text(), original)
        self.assertTrue((self.home / ".codex" / "AGENTS.md").is_symlink())
        coachlib.set_mode("suggest")
        adapters.refresh()
        self.assertEqual(canon.read_text(), original)  # mode changes never touch it either

    def test_gemini_uses_hooks_and_antigravity_its_own_rules_file(self):
        (self.home / ".gemini").mkdir()
        (self.home / ".gemini" / "GEMINI.md").write_text("# Mine\n")
        adapters.install(["gemini", "antigravity"])
        self.assertEqual(self.read(".gemini/GEMINI.md"), "# Mine\n")
        hooks = self.hooks(".gemini/settings.json")
        self.assertIn("gemini session-start", hooks["SessionStart"][0]["hooks"][0]["command"])
        self.assertIn("gemini prompt", hooks["BeforeAgent"][0]["hooks"][0]["command"])
        rule = self.read(".gemini/config/rules/agent-coach.md")
        self.assertTrue(rule.startswith("---\ntrigger: always_on\n---\n"))
        self.assertIn("active in force mode", rule)

        adapters.uninstall(["gemini", "antigravity"])
        self.assertFalse((self.home / ".gemini/settings.json").exists())  # the coach created it
        self.assertFalse((self.home / ".gemini/config/rules/agent-coach.md").exists())
        self.assertEqual(self.read(".gemini/GEMINI.md"), "# Mine\n")

    def test_mode_change_rewrites_only_the_coachs_own_files(self):
        adapters.install(["antigravity", "vscode"])
        coachlib.set_mode("suggest")
        adapters.refresh()
        self.assertIn("active in suggest mode", self.read(".gemini/config/rules/agent-coach.md"))
        self.assertIn("active in suggest mode", self.read(".copilot/copilot-instructions.md"))
        coachlib.set_mode("off")
        adapters.refresh()
        self.assertIn("installed but off", self.read(".gemini/config/rules/agent-coach.md"))
        self.assertNotIn("## force", self.read(".gemini/config/rules/agent-coach.md"))
        self.assertFalse((self.home / ".gemini/config/rules/agent-coach.md.agent-coach.bak").exists())

    def test_vscode_uses_its_own_file_when_the_general_one_is_a_link(self):
        shared = self.home / "vault" / "copilot.md"
        shared.parent.mkdir()
        shared.write_text("# Shared\n")
        (self.home / ".copilot").mkdir()
        (self.home / ".copilot" / "copilot-instructions.md").symlink_to(shared)
        adapters.install(["vscode"])
        self.assertEqual(shared.read_text(), "# Shared\n")
        own = self.read(".copilot/instructions/agent-coach.instructions.md")
        self.assertTrue(own.startswith('---\napplyTo: "**"\n---\n'))
        self.assertIn("active in force mode", own)

    def test_cursor_hooks(self):
        adapters.install(["cursor"])
        adapters.install(["cursor"])
        data = json.loads(self.read(".cursor/hooks.json"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["hooks"]["sessionStart"]), 1)
        self.assertEqual(len(data["hooks"]["beforeSubmitPrompt"]), 1)
        adapters.uninstall(["cursor"])
        self.assertFalse((self.home / ".cursor/hooks.json").exists())

    def test_reinstall_replaces_hooks_from_earlier_versions(self):
        (self.home / ".cursor").mkdir()
        (self.home / ".cursor" / "hooks.json").write_text(json.dumps({"version": 1, "hooks": {
            "sessionStart": [{"command": '"/old/python3.15" "/x/hooks/coach_hook.py" cursor session-start'}]}}))
        adapters.install(["cursor"])
        commands = [h["command"] for h in json.loads(self.read(".cursor/hooks.json"))["hooks"]["sessionStart"]]
        self.assertEqual(len(commands), 1)
        self.assertIn("coach-hook", commands[0])

    def test_reinstall_keeps_our_hook_in_its_place(self):
        # Codex ties its trust in a hook to the hook's position in the file.
        adapters.install(["codex", "cursor"])
        path = self.home / ".codex" / "hooks.json"
        data = json.loads(path.read_text())
        data["hooks"]["SessionStart"].append({"hooks": [{"type": "command", "command": "later.sh"}]})
        path.write_text(json.dumps(data))
        cursor = self.home / ".cursor" / "hooks.json"
        data = json.loads(cursor.read_text())
        data["hooks"]["sessionStart"].append({"command": "later.sh"})
        cursor.write_text(json.dumps(data))
        lines = adapters.install(["codex", "cursor"])
        self.assertTrue(any("/hooks" in line for line in lines), lines)  # the file was reformatted
        settled = path.read_bytes(), cursor.read_bytes()
        lines = adapters.install(["codex", "cursor"])
        self.assertEqual((path.read_bytes(), cursor.read_bytes()), settled)
        self.assertFalse(any("/hooks" in line for line in lines), lines)  # unchanged: nothing to trust again
        commands = [g["hooks"][0]["command"] for g in self.hooks(".codex/hooks.json")["SessionStart"]]
        self.assertIn("coach-hook", commands[0])
        self.assertEqual(commands[1:], ["later.sh"])
        commands = [h["command"] for h in self.hooks(".cursor/hooks.json")["sessionStart"]]
        self.assertIn("coach-hook", commands[0])
        self.assertEqual(commands[1:], ["later.sh"])

    def test_uninstall_restores_a_settings_file_exactly(self):
        original = '{"theme":"dark",\n   "hooks": {"SessionStart": [{"hooks": [{"command": "mine.sh"}]}]}}'
        path = self.home / ".gemini" / "settings.json"
        path.parent.mkdir()
        path.write_text(original)
        adapters.install(["gemini"])
        adapters.install(["gemini"])
        adapters.uninstall(["gemini"])
        self.assertEqual(path.read_text(), original)
        self.assertFalse(adapters.backup_path(path).exists())

    def test_uninstall_puts_back_a_file_that_was_empty(self):
        for text in ("{}", "", '{"version": 1, "hooks": {}}'):
            path = self.home / ".cursor" / "hooks.json"
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
            adapters.install(["cursor"])
            adapters.uninstall(["cursor"])
            self.assertEqual(path.read_text(), text)

    def test_uninstall_keeps_later_edits_and_the_backup(self):
        path = self.home / ".gemini" / "settings.json"
        path.parent.mkdir()
        path.write_text('{"theme": "dark"}')
        adapters.install(["gemini"])
        data = json.loads(path.read_text())
        path.write_text(json.dumps(dict(data, theme="light")))
        adapters.uninstall(["gemini"])
        self.assertEqual(json.loads(path.read_text())["theme"], "light")
        self.assertEqual(adapters.backup_path(path).read_text(), '{"theme": "dark"}')

    def test_a_file_the_coach_already_changed_is_not_backed_up_as_the_original(self):
        adapters.install(["cursor", "vscode"])
        coachlib.set_mode("suggest")
        coachlib.set_reminder("off")
        adapters.install(["cursor", "vscode"])  # both files change again
        self.assertEqual(list(self.home.rglob("*.agent-coach.bak")), [])
        adapters.uninstall(["cursor", "vscode"])
        self.assertFalse((self.home / ".copilot/copilot-instructions.md").exists())

    def test_one_failing_tool_does_not_stop_the_others(self):
        adapters.install(["cursor", "gemini"])
        (self.home / ".cursor" / "hooks.json").write_text("{ // mine")
        (self.home / ".gemini" / "settings.json").unlink()
        lines = adapters.update()
        self.assertTrue(any(line.startswith("✗ cursor") for line in lines), lines)
        self.assertIn("✓ gemini", lines)
        self.assertTrue(adapters.failed(lines))
        self.assertIn("SessionStart", self.hooks(".gemini/settings.json"))
        (self.home / ".cursor" / "hooks.json").write_text('{"hooks": []}')  # valid JSON, wrong layout
        self.assertTrue(any(line.startswith("✗ cursor") for line in adapters.update()))

    def test_claude_without_its_cli_is_not_reported_as_done(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.home / "no-bin")}):
            lines = adapters.install(["claude"])
            self.assertTrue(lines[0].startswith("! claude: "), lines)
            self.assertIn("isn't installed yet", lines[0])
            self.assertFalse(adapters.failed(lines))
            record = self.home / ".claude" / "plugins" / "installed_plugins.json"
            record.parent.mkdir(parents=True)
            record.write_text(json.dumps({"plugins": {"agent-coach@agent-coach": [{"scope": "user"}]}}))
            self.assertIn("wasn't refreshed", adapters.update()[0])

    def test_reminder_off_removes_only_our_per_prompt_hooks(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "hooks.json").write_text(json.dumps(
            {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]}}))
        (self.home / ".gemini").mkdir()
        (self.home / ".gemini" / "settings.json").write_text("{}")
        adapters.install(["codex", "gemini", "cursor"])

        coachlib.set_reminder("off")
        lines = adapters.apply_reminder()
        self.assertIn("✓ codex: per-prompt hook removed", lines)
        self.assertTrue(any("/hooks" in line for line in lines))
        codex = self.hooks(".codex/hooks.json")
        self.assertEqual(len(codex["SessionStart"]), 1)
        self.assertEqual([g["hooks"][0]["command"] for g in codex["UserPromptSubmit"]], ["mine.sh"])
        gemini = self.hooks(".gemini/settings.json")
        self.assertIn("SessionStart", gemini)
        self.assertNotIn("BeforeAgent", gemini)
        cursor = self.hooks(".cursor/hooks.json")
        self.assertIn("sessionStart", cursor)
        self.assertNotIn("beforeSubmitPrompt", cursor)

        adapters.update()  # an update keeps the setting
        self.assertNotIn("BeforeAgent", self.hooks(".gemini/settings.json"))

        coachlib.set_reminder("on")
        adapters.apply_reminder()
        self.assertEqual(len(self.hooks(".codex/hooks.json")["UserPromptSubmit"]), 2)
        self.assertIn("gemini prompt", self.hooks(".gemini/settings.json")["BeforeAgent"][0]["hooks"][0]["command"])
        self.assertEqual(len(self.hooks(".cursor/hooks.json")["beforeSubmitPrompt"]), 1)

    def test_reminder_leaves_tools_that_are_not_installed_alone(self):
        coachlib.set_reminder("off")
        self.assertEqual(adapters.apply_reminder(), ["agent-coach per-prompt reminder: off"])
        self.assertFalse((self.home / ".codex" / "hooks.json").exists())

    def test_will_not_overwrite_someone_elses_skill(self):
        other = self.home / ".copilot" / "skills" / "coach"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("not ours")
        lines = adapters.install(["vscode"])
        self.assertTrue(any(line.startswith("✗ vscode") for line in lines))
        self.assertEqual((other / "SKILL.md").read_text(), "not ours")


@unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs POSIX permissions as non-root")
class DetectTests(FakeHome):
    def test_a_home_it_cannot_look_into_means_not_found(self):
        # Up to Python 3.13 Path.exists raised here, which aborted `coach install` and `coach doctor`.
        locked = self.home / "locked"
        locked.mkdir()
        env = {"PATH": str(self.home / "no-bin"), "CODEX_HOME": str(locked / ".codex")}
        with mock.patch.object(adapters, "HOME", locked), mock.patch.dict(os.environ, env):
            locked.chmod(0)
            try:
                found = {name: adapter.detect() for name, adapter in adapters.ADAPTERS.items()}
                report = "\n".join(adapters.doctor())
            finally:
                locked.chmod(0o755)
        self.assertEqual(found, dict.fromkeys(adapters.ADAPTERS, False))
        self.assertEqual(report.count(" not found "), len(adapters.ADAPTERS), report)


class YourOwnFilesTests(FakeHome):
    """Whatever you put in or beside the files the coach edits is yours and has to survive."""

    def write(self, rel, content):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def commands(self, rel):
        return re.findall(r'"command": "((?:[^"\\\\]|\\\\.)*)"', self.read(rel))

    def test_a_hook_added_inside_our_group_stays(self):
        adapters.install(["codex"])
        path = self.home / ".codex" / "hooks.json"
        data = json.loads(path.read_text())
        for event in ("SessionStart", "UserPromptSubmit"):
            data["hooks"][event][0]["hooks"].append({"type": "command", "command": "mine.sh"})
        path.write_text(json.dumps(data))
        adapters.install(["codex"])
        coachlib.set_reminder("off")
        adapters.apply_reminder()
        self.assertEqual(self.commands(".codex/hooks.json").count("mine.sh"), 2)
        adapters.uninstall(["codex"])
        self.assertEqual(self.commands(".codex/hooks.json"), ["mine.sh", "mine.sh"])

    def test_a_hook_with_a_similar_name_is_not_ours(self):
        for name in ("my-coach-hook.sh", "/x/coach-hook-notes prompt", "/x/my_coach_hook.py"):
            self.write(".cursor/hooks.json", json.dumps({"version": 1, "hooks": {"sessionStart": [{"command": name}]}}))
            adapters.install(["cursor"])
            self.assertIn(name, self.commands(".cursor/hooks.json"))
            adapters.uninstall(["cursor"])
            self.assertEqual(self.commands(".cursor/hooks.json"), [name])

    def test_our_command_wrapped_in_yours_is_yours(self):
        adapters.install(["cursor"])
        path = self.home / ".cursor" / "hooks.json"
        data = json.loads(path.read_text())
        for wrapper in ("mine.sh; ", '"/me/log.sh" '):
            mine = wrapper + adapters.hook_command("cursor", "prompt")
            data["hooks"]["beforeSubmitPrompt"] = [{"command": mine}]
            path.write_text(json.dumps(data))
            adapters.install(["cursor"])
            adapters.uninstall(["cursor"])
            self.assertEqual(json.loads(path.read_text())["hooks"], {"beforeSubmitPrompt": [{"command": mine}]})

    def test_every_command_the_coach_has_written_is_ours(self):
        for command in ('"/h/.agent-coach/bin/coach-hook" codex prompt', '"/usr/bin/python3" "/r/hooks/coach_hook.py" cursor session-start',
                        '"C:\\Py\\python.exe" "C:\\r\\hooks\\coach_hook.py" gemini prompt', adapters.hook_command("codex", "prompt")):
            self.assertTrue(adapters.is_ours({"command": command}), command)

    def test_a_later_edit_from_1_to_true_is_kept(self):
        path = self.write(".gemini/settings.json", '{"x": 1}')
        adapters.install(["gemini"])
        path.write_text(path.read_text().replace('"x": 1', '"x": true'))
        adapters.uninstall(["gemini"])
        self.assertIs(json.loads(path.read_text())["x"], True)
        self.assertTrue(adapters.backup_path(path).exists())

    def test_settings_beside_the_events_are_put_back(self):
        for text in ('{"hooks": {"enabled": true}}', '{"hooks": {"BeforeAgent": [], "Stop": []}}'):
            path = self.write(".gemini/settings.json", text)
            adapters.install(["gemini"])
            adapters.uninstall(["gemini"])
            self.assertEqual(path.read_text(), text)
            self.assertFalse(adapters.backup_path(path).exists())

    def test_our_hook_in_an_unexpected_group_does_not_crash(self):
        entry = {"hooks": [{"command": adapters.hook_command("cursor", "session-start")}, {"command": "mine.sh"}]}
        self.write(".cursor/hooks.json", json.dumps({"hooks": {"sessionStart": [entry]}}))
        self.assertEqual(adapters.install(["cursor"])[0], "✓ cursor")
        self.assertEqual(json.loads(self.read(".cursor/hooks.json"))["hooks"]["sessionStart"],
                         [{"hooks": [{"command": "mine.sh"}]}, {"command": adapters.hook_command("cursor", "session-start")}])

    def test_an_unexpected_error_fails_only_its_own_tool(self):
        with mock.patch.object(adapters.ADAPTERS["cursor"], "install", side_effect=KeyError("odd")):
            lines = adapters.install(["cursor", "gemini"])
        self.assertIn("KeyError", lines[0])
        self.assertEqual(adapters.load_installed()["tools"], ["gemini"])

    def test_a_refused_skill_leaves_no_live_rules(self):
        self.write(".copilot/skills/coach/SKILL.md", "mine")
        self.write(".gemini/config/skills/coach/SKILL.md", "mine")
        lines = adapters.install(["vscode", "antigravity"])
        self.assertEqual([line[0] for line in lines[:2]], ["✗", "✗"])
        self.assertFalse((self.home / ".copilot" / "copilot-instructions.md").exists())
        self.assertFalse((self.home / ".gemini" / "config" / "rules" / "agent-coach.md").exists())

    def test_your_gemini_command_may_mention_the_coach(self):
        toml = self.write(".gemini/commands/coach.toml", '# unlike agent-coach\ndescription = "my trainer"\n')
        before = toml.read_bytes()
        adapters.install(["gemini"])
        adapters.uninstall(["gemini"])
        self.assertEqual(toml.read_bytes(), before)

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_your_link_to_a_drive_that_is_not_mounted_is_left_alone(self):
        link = self.home / ".agents" / "skills" / "coach"
        link.parent.mkdir(parents=True)
        link.symlink_to("/Volumes/not-mounted/skills/coach")
        self.assertTrue(adapters.install(["cursor"])[0].startswith("✗ cursor"))
        adapters.uninstall(["cursor"])
        self.assertEqual(os.readlink(link), "/Volumes/not-mounted/skills/coach")

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_a_skills_folder_shared_by_link_keeps_the_other_tools_skills(self):
        (self.home / ".agents" / "skills").mkdir(parents=True)
        (self.home / ".copilot").mkdir()
        (self.home / ".copilot" / "skills").symlink_to(self.home / ".agents" / "skills")
        adapters.install(["codex", "vscode"])
        adapters.uninstall(["vscode"])
        self.assertEqual(adapters.skill_problems(self.home / ".agents" / "skills"), [])
        adapters.uninstall(["codex"])
        self.assertEqual(os.listdir(self.home / ".agents" / "skills"), [])

    def test_a_file_with_your_content_is_backed_up_even_if_we_are_in_it(self):
        adapters.install(["codex"])
        path = self.home / ".codex" / "hooks.json"
        data = json.loads(path.read_text())
        data["mine"] = 1
        path.write_text(json.dumps(data))
        coachlib.set_reminder("off")
        adapters.apply_reminder()
        self.assertEqual(json.loads(adapters.backup_path(path).read_text())["mine"], 1)
        adapters.uninstall(["codex"])
        self.assertEqual(json.loads(path.read_text())["mine"], 1)
        self.assertFalse(adapters.backup_path(path).exists())  # it held nothing more than the file does

    def test_a_damaged_block_is_refused(self):
        adapters.install(["vscode"])
        path = self.home / ".copilot" / "copilot-instructions.md"
        damaged = path.read_text().replace(adapters.END, "") + "my text\n"
        path.write_text(damaged)
        for step in (adapters.install, adapters.uninstall):
            lines = step(["vscode"])
            self.assertTrue(lines[0].startswith("✗ vscode"), lines)
            self.assertEqual(path.read_text(), damaged)

    def test_odd_layouts_are_refused_untouched(self):
        for text in ('{"hooks": {"sessionStart": {"command": "mine.sh"}}}', '{"hooks": {"sessionStart": "mine.sh"}}',
                     '{"hooks": []}', '[]'):
            path = self.write(".cursor/hooks.json", text)
            self.assertTrue(adapters.install(["cursor"])[0].startswith("✗ cursor"), text)
            self.assertEqual(path.read_text(), text)

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_links_and_commands_that_are_yours_are_left_alone(self):
        mine = self.write("dotfiles/skills/coach/SKILL.md", "mine").parent
        link = self.home / ".agents" / "skills" / "coach"
        link.parent.mkdir(parents=True)
        link.symlink_to(mine)
        cli = self.home / ".local" / "bin" / "coach"
        cli.parent.mkdir(parents=True)
        cli.symlink_to(self.write("dotfiles/bin/coach", "#!/bin/sh\n"))
        toml = self.write(".gemini/commands/coach.toml", 'description = "my trainer"\n')
        lines = adapters.install(["cursor", "gemini", "antigravity"])
        self.assertTrue(lines[0].startswith("✗ cursor"), lines)
        self.assertTrue(any(line.startswith("!") and str(cli) in line for line in lines), lines)
        self.assertFalse((self.home / ".cursor" / "hooks.json").exists())  # refused before adding a hook
        link.unlink()
        lines = adapters.install(["gemini"])
        self.assertTrue(any("your own command" in line for line in lines), lines)
        link.unlink()
        link.symlink_to(mine)
        adapters.uninstall()
        self.assertEqual(os.readlink(link), str(mine))
        self.assertEqual(toml.read_text(), 'description = "my trainer"\n')
        self.assertEqual(cli.read_text(), "#!/bin/sh\n")

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_links_left_by_a_moved_checkout_are_replaced(self):
        link = self.home / ".agents" / "skills" / "coach"
        link.parent.mkdir(parents=True)
        cli = self.home / ".local" / "bin" / "coach"
        cli.parent.mkdir(parents=True)
        for old in (self.home / "old-place", self.home / "src" / "agent-coach"):
            for path, tail in ((link, "skills/coach"), (cli, "bin/coach")):
                if path.is_symlink():
                    path.unlink()
                path.symlink_to(old / tail)
            adapters.installed_path().parent.mkdir(parents=True, exist_ok=True)
            recorded = old if old.name == "old-place" else "/elsewhere"
            adapters.installed_path().write_text(json.dumps({"repo": str(recorded), "tools": ["cursor"]}))
            self.assertEqual(adapters.install(["cursor"])[0], "✓ cursor")
            self.assertEqual(os.readlink(link), str(adapters.REPO / "skills" / "coach"))
            self.assertEqual(os.readlink(cli), str(adapters.REPO / "bin" / "coach"))

    def test_windows_line_endings_come_back(self):
        settings = b'{\r\n  "theme": "dark"\r\n}\r\n'
        rules = b"# Mine\r\n\r\nUse tabs.\r\n"
        self.write(".gemini/settings.json", settings)
        self.write(".copilot/copilot-instructions.md", rules)
        adapters.install(["gemini", "vscode"])
        self.assertIn(b"# Mine\r\n\r\nUse tabs.", (self.home / ".copilot/copilot-instructions.md").read_bytes())
        adapters.uninstall(["gemini", "vscode"])
        self.assertEqual((self.home / ".gemini/settings.json").read_bytes(), settings)
        self.assertEqual((self.home / ".copilot/copilot-instructions.md").read_bytes(), rules)

    def test_a_file_that_is_not_utf_8_fails_only_its_own_tool(self):
        latin = "# Año\n".encode("latin-1")
        self.write(".codex/AGENTS.md", latin)
        self.write(".copilot/copilot-instructions.md", latin)
        lines = adapters.install(["cursor", "codex", "gemini", "vscode"])
        self.assertEqual([line.split(":")[0] for line in lines if line[0] in "✓✗"],
                         ["✓ cursor", "✗ codex", "✓ gemini", "✗ vscode"])
        self.assertTrue(any(line.startswith("✗ codex") and "AGENTS.md isn't UTF-8" in line for line in lines), lines)
        self.assertEqual(adapters.load_installed()["tools"], ["cursor", "gemini"])
        adapters.save_installed({"vscode"})
        self.assertTrue(any(line.startswith("✗ vscode") for line in adapters.doctor()))
        self.assertEqual((self.home / ".copilot/copilot-instructions.md").read_bytes(), latin)


@unittest.skipIf(os.name == "nt", "skills are copied and there is no launcher")
class DoctorTests(FakeHome):
    TOOLS = ["antigravity", "codex", "cursor", "gemini", "vscode"]

    def marked(self, mark):
        return [line for line in adapters.doctor() if line.startswith(mark)]

    def test_a_fresh_install_has_no_problems(self):
        adapters.install(self.TOOLS)
        self.assertEqual(self.marked("✗"), [])
        coachlib.set_reminder("off")
        adapters.apply_reminder()
        self.assertEqual(self.marked("✗"), [])  # a hook you turned off isn't missing

    def test_it_finds_what_is_missing_or_out_of_date(self):
        adapters.install(self.TOOLS)
        (self.home / ".codex" / "hooks.json").unlink()
        (self.home / ".cursor" / "hooks.json").write_text('{"hooks": {}}')
        (self.home / ".copilot" / "skills" / "coach").unlink()
        coachlib.set_mode("suggest")  # without refreshing the rules files
        report = "\n".join(self.marked("✗"))
        self.assertIn("✗ codex: can't read the hooks", report)
        self.assertIn("✗ cursor: no current sessionStart hook", report)
        self.assertIn("✗ vscode: no coach skill", report)
        self.assertIn("✗ antigravity: the rules in", report)
        self.assertNotIn("✗ gemini", report)
        adapters.install(self.TOOLS)
        self.assertEqual(self.marked("✗"), [])

    def test_claude_plugin_missing_or_turned_off(self):
        adapters.save_installed({"claude"})
        self.assertEqual(self.marked("✗"), ["✗ claude: Claude Code doesn't list the plugin"])
        folder = self.home / ".claude"
        (folder / "plugins").mkdir(parents=True)
        (folder / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"agent-coach@agent-coach": [{"scope": "user"}]}}))
        self.assertEqual(self.marked("✗"), [])
        (folder / "settings.json").write_text(json.dumps({"enabledPlugins": {"agent-coach@agent-coach": False}}))
        self.assertEqual(self.marked("✗"), ["✗ claude: the plugin is turned off in Claude Code"])

    def test_claude_config_folder_can_be_elsewhere(self):
        folder = self.home / "elsewhere"
        (folder / "plugins").mkdir(parents=True)
        (folder / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"agent-coach@agent-coach": [{"scope": "user"}]}}))
        adapters.save_installed({"claude"})
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(folder)}):
            self.assertEqual(self.marked("✗"), [])

    def test_uninstalling_claude_without_its_cli_says_it_is_still_there(self):
        record = self.home / ".claude" / "plugins" / "installed_plugins.json"
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({"plugins": {"agent-coach@agent-coach": [{"scope": "user"}]}}))
        adapters.save_installed({"claude"})
        with mock.patch.dict(os.environ, {"PATH": str(self.home / "no-bin")}):
            self.assertIn("/plugin uninstall", adapters.uninstall(["claude"])[0])
            self.assertEqual(adapters.load_installed()["tools"], ["claude"])
            record.write_text("{}")
            self.assertEqual(adapters.uninstall(["claude"]), ["✓ removed claude"])

    def test_rules_are_not_out_of_date_just_because_the_techniques_are_old(self):
        adapters.install(["antigravity"])
        with mock.patch.object(coachlib, "is_stale", lambda reviewed, today=None: today is None):
            self.assertIn("last reviewed over", adapters.instructions())
            self.assertEqual(self.marked("✗"), [])

    def test_update_records_where_the_checkout_is_now(self):
        adapters.install(["cursor"])
        adapters.installed_path().write_text(json.dumps({"repo": "/elsewhere", "tools": ["cursor"]}))
        adapters.update()
        self.assertEqual(self.marked("✗"), [])

    def fake_codex(self, script):
        path = self.home / "bin" / "codex"
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"#!{sys.executable}\n{script}")
        path.chmod(0o755)

    def test_codex_hooks_waiting_for_trust(self):
        adapters.install(["codex"])
        hooks = [{"eventName": "sessionStart", "command": "rex", "trustStatus": "untrusted", "enabled": True},
                 {"eventName": "sessionStart", "command": adapters.hook_command("codex", "session-start"),
                  "trustStatus": "modified", "enabled": True},
                 {"eventName": "userPromptSubmit", "command": adapters.hook_command("codex", "prompt"),
                  "trustStatus": "trusted", "enabled": True}]
        env = {"PATH": str(self.home / "bin")}
        with mock.patch.object(adapters.Codex, "hook_trust", self.ask_codex), mock.patch.dict(os.environ, env):
            self.assertIn("couldn't ask", self.marked("!")[0])  # not on PATH
            for broken in ("import sys; sys.exit(1)", "print('not json')", "print('{\"id\": 2, \"error\": {}}')"):
                self.fake_codex(broken)
                self.assertIn("couldn't ask", self.marked("!")[0], broken)
            reply = "import json, sys\nfor line in sys.stdin:\n    m = json.loads(line)\n    if m['method'] == 'hooks/list':\n" \
                    "        print(json.dumps({'method': 'note'}))\n" \
                    "        print(json.dumps({'id': m['id'], 'result': {'data': [{'hooks': HOOKS}]}}), flush=True)\n"
            self.fake_codex(reply.replace("HOOKS", repr(hooks)))
            self.assertEqual(len(self.marked("!")), 1)
            self.assertIn("SessionStart (modified)", self.marked("!")[0])
            self.assertNotIn("UserPromptSubmit", self.marked("!")[0])
            self.assertTrue(any("SessionStart (modified)" in line for line in adapters.update()))
            hooks[1]["trustStatus"] = "trusted"
            self.fake_codex(reply.replace("HOOKS", repr(hooks)))
            self.assertEqual(self.marked("!"), [])
            hooks[2]["enabled"] = False
            self.fake_codex(reply.replace("HOOKS", repr(hooks)))
            self.assertIn("UserPromptSubmit (turned off)", self.marked("!")[0])
            self.fake_codex(reply.replace("HOOKS", "[]"))
            self.assertIn("SessionStart (not listed)", self.marked("!")[0])

    def test_tools_installed_from_another_checkout(self):
        adapters.installed_path().parent.mkdir(parents=True)
        adapters.installed_path().write_text(json.dumps({"repo": "/elsewhere", "tools": ["claude"]}))
        self.assertIn("/elsewhere", self.marked("✗")[0])


class CommandLineTests(FakeHome):
    def coach(self, *args):
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run([sys.executable, str(ROOT / "bin" / "coach"), *args], capture_output=True, text=True, env=env)

    def test_a_mode_that_does_not_exist_is_an_error_not_a_crash(self):
        for args in (("mode", "loud"), ("render", "loud")):
            out = self.coach(*args)
            self.assertEqual(out.returncode, 2, args)
            self.assertIn("unknown mode 'loud'", out.stderr)
            self.assertNotIn("Traceback", out.stderr)
        self.assertIn("agent-coach mode: force", self.coach("mode").stdout)

    def test_exit_code_says_whether_every_tool_worked(self):
        self.assertEqual(self.coach("install", "cursor").returncode, 0)
        self.assertEqual(self.coach("doctor").returncode, 0)
        (self.home / ".cursor" / "hooks.json").write_text("{ // mine")
        for args in (("install", "cursor"), ("finish-update",), ("doctor",)):
            self.assertEqual(self.coach(*args).returncode, 1, args)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs POSIX permissions as non-root")
    def test_folders_it_cannot_write_to_are_reported(self):
        locked = self.home / ".local"
        locked.mkdir()
        for mode in (0o500, 0o000):  # can't write to it, can't even look inside
            adapters.save_installed([])
            locked.chmod(mode)
            try:
                out = self.coach("install", "cursor")
            finally:
                locked.chmod(0o700)
            self.assertIn("✓ cursor", out.stdout)
            self.assertIn("couldn't link `coach`", out.stdout)
            self.assertNotIn("Traceback", out.stderr)
            self.assertEqual(adapters.load_installed()["tools"], ["cursor"])
        skills = self.home / ".agents" / "skills"
        skills.chmod(0o500)
        try:
            out = self.coach("uninstall", "cursor")
        finally:
            skills.chmod(0o700)
        self.assertEqual(out.returncode, 1)
        self.assertIn("✓ removed cursor", out.stdout)
        self.assertNotIn("Traceback", out.stderr)
        self.assertEqual(adapters.load_installed()["tools"], [])


@unittest.skipIf(os.name == "nt", "the launcher is a shell script")
class LauncherTests(FakeHome):
    def run_launcher(self, *args):
        return subprocess.run([str(adapters.launcher_path()), *args], input='{"prompt": "coach status"}',
                              capture_output=True, text=True)

    def test_hooks_run_through_the_launcher(self):
        adapters.install(["cursor"])
        self.assertTrue(os.access(adapters.launcher_path(), os.X_OK))
        out = self.run_launcher("claude", "prompt")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("agent-coach mode:", json.loads(out.stdout)["reason"])

    def test_launcher_survives_the_install_time_python_disappearing(self):
        with mock.patch.object(sys, "executable", "/gone/python3.99"):
            adapters.write_launcher()
        self.assertIn("/gone/python3.99", adapters.launcher_path().read_text())
        out = self.run_launcher("claude", "prompt")
        self.assertIn("agent-coach mode:", json.loads(out.stdout)["reason"])


class PackTests(FakeHome):
    def test_skill_zip_has_one_top_level_folder_and_portable_frontmatter(self):
        import zipfile
        out = adapters.pack(self.home / "skill.zip")
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertTrue(all(n.startswith("agent-coach/") for n in names))
            self.assertIn("agent-coach/references/index.md", names)
            self.assertIn("agent-coach/references/techniques/03-verification.md", names)
            self.assertFalse(any("REFRESH" in n or "sources" in n for n in names))
            front = z.read("agent-coach/SKILL.md").decode().split("---")[1]
        keys = {line.split(":")[0] for line in front.strip().splitlines()}
        self.assertLessEqual(keys, {"name", "description", "license", "compatibility", "metadata", "allowed-tools"})


if __name__ == "__main__":
    unittest.main()
