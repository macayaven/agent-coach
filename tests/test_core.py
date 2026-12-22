import datetime
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import coachlib  # noqa: E402

spec = importlib.util.spec_from_file_location("coach_hook", ROOT / "hooks" / "coach_hook.py")
coach_hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coach_hook)


class IsolatedState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {k: os.environ.pop(k, None) for k in
                    ("AGENT_COACH_MODE", "EVAL_AGENT_COACH_MODE", "AGENT_COACH_REMINDER", "EVAL_AGENT_COACH_REMINDER")}
        os.environ["AGENT_COACH_STATE"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("AGENT_COACH_STATE", None)
        for k, v in self.env.items():
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()


class ModeTests(IsolatedState):
    def test_defaults_to_force(self):
        self.assertEqual(coachlib.get_mode(), "force")

    def test_set_mode_persists_and_on_means_force(self):
        coachlib.set_mode("suggest")
        self.assertEqual(coachlib.get_mode(), "suggest")
        coachlib.set_mode("on")
        self.assertEqual(coachlib.get_mode(), "force")

    def test_env_overrides_saved_mode(self):
        coachlib.set_mode("off")
        os.environ["EVAL_AGENT_COACH_MODE"] = "suggest"
        try:
            self.assertEqual(coachlib.get_mode(), "suggest")
        finally:
            del os.environ["EVAL_AGENT_COACH_MODE"]

    def test_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):
            coachlib.set_mode("loud")

    def test_parse_toggle(self):
        cases = {
            "coach off": "off",
            "  /coach Suggest ": "suggest",
            "/agent-coach:coach force": "force",
            "coach on": "force",
            "coach status": "status",
            "coach off and also fix the bug": None,
            "please coach me": None,
        }
        for prompt, want in cases.items():
            self.assertEqual(coachlib.parse_toggle(prompt), want, prompt)


class RenderTests(unittest.TestCase):
    def test_render_carries_only_the_current_modes_rules(self):
        text = coachlib.render("suggest")
        self.assertIn("suggest mode", text)
        self.assertIn(str(coachlib.SKILL_DIR), text)
        self.assertIn("## suggest", text)
        self.assertIn("## Always", text)
        self.assertNotIn("## force", text)
        self.assertNotIn("description:", text)  # skill frontmatter is stripped

    def test_staleness(self):
        today = datetime.date(2026, 11, 22)
        self.assertFalse(coachlib.is_stale(datetime.date(2026, 11, 1), today))
        self.assertFalse(coachlib.is_stale(datetime.date(2026, 10, 8), today))  # 45 days
        self.assertTrue(coachlib.is_stale(datetime.date(2026, 10, 7), today))
        self.assertTrue(coachlib.is_stale(datetime.date(2026, 8, 1), today))
        self.assertTrue(coachlib.is_stale(None, today))

    def test_shipped_index_has_a_reviewed_date(self):
        self.assertIsNotNone(coachlib.techniques_reviewed())


class ContextBudgetTests(unittest.TestCase):
    """The coach must stay cheap. Budgets are in estimated tokens (chars / 4)."""

    def size(self, path):
        return coachlib.estimate_tokens(path.read_text(encoding="utf-8"))

    def test_always_on_rules(self):
        self.assertLessEqual(coachlib.estimate_tokens(coachlib.render("force")), 650)
        self.assertLessEqual(coachlib.estimate_tokens(coachlib.render("suggest")), 350)
        self.assertLessEqual(coachlib.estimate_tokens(coachlib.render_off_stub()), 100)

    def test_per_prompt_reminders_are_one_short_line(self):
        for text in coachlib.REMINDERS.values():
            self.assertLessEqual(coachlib.estimate_tokens(text), 25)
            self.assertNotIn("\n", text)

    def test_reference_files(self):
        self.assertLessEqual(self.size(coachlib.INDEX), 1600)
        self.assertLessEqual(self.size(coachlib.RULES), 900)
        for path in coachlib.TECHNIQUES.glob("*.md"):
            self.assertLessEqual(self.size(path), 800, path.name)

    def test_index_and_technique_files_match(self):
        listed = set(re.findall(r"^- `([\w-]+)`", coachlib.INDEX.read_text(encoding="utf-8"), re.MULTILINE))
        files = {p.stem for p in coachlib.TECHNIQUES.glob("*.md")}
        self.assertEqual(listed, files)
        self.assertGreaterEqual(len(files), 10)


def _words(text):
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 4}


class CatalogueConsistencyTests(unittest.TestCase):
    """The weekly refresh rewrites the catalogue; these checks keep it one consistent whole."""

    REFS = coachlib.INDEX.parent

    def techniques(self):
        return {p.stem: p.read_text(encoding="utf-8") for p in coachlib.TECHNIQUES.glob("*.md")}

    def test_cross_references_point_at_existing_techniques(self):
        numbers = {int(stem.split("-")[0]) for stem in self.techniques()}
        for stem, text in self.techniques().items():
            for ref in re.findall(r"\((\d{1,2})\)", text):
                self.assertIn(int(ref), numbers, f"{stem} refers to ({ref})")

    def test_techniques_are_dated_and_sourced(self):
        reviewed = coachlib.techniques_reviewed()
        for stem, text in self.techniques().items():
            found = re.search(r"^verified: (\d{4}-\d{2}-\d{2})$", text, re.MULTILINE)
            self.assertIsNotNone(found, f"{stem} has no verified: date")
            verified = datetime.date.fromisoformat(found.group(1))
            self.assertLessEqual(verified, reviewed, f"{stem} was verified after the index was reviewed")
            self.assertRegex(text, r"\*\*Sources:\*\*[\s\S]*https://", stem)

    def test_outdated_lines_have_a_retired_entry(self):
        outdated = coachlib.INDEX.read_text(encoding="utf-8").split("## Outdated", 1)[1]
        retired = (self.REFS / "retired.md").read_text(encoding="utf-8")
        titles = [_words(t) for t in re.findall(r"^- \*\*(.+?)\*\*", retired, re.MULTILINE)]
        lines = re.findall(r"^- (.+?) →", outdated, re.MULTILINE)
        self.assertTrue(lines)
        for line in lines:
            want = _words(line)
            best = max(len(want & title) / len(want) for title in titles)
            self.assertGreaterEqual(best, 0.5, f"no retired.md entry matches: {line}")

    def test_cited_sites_are_ones_the_refresh_can_fetch(self):
        script = (ROOT / ".github" / "scripts" / "run-refresh-agent.sh").read_text(encoding="utf-8")
        allowed = set(re.search(r"sources=\"([^\"]+)\"", script).group(1).split())
        for path in self.REFS.rglob("*.md"):
            for host in re.findall(r"https?://([^/\s)>`]+)", path.read_text(encoding="utf-8")):
                self.assertIn(host, allowed, f"{path.name} cites {host}, which the refresh can't fetch")


class ClaudeHookTests(IsolatedState):
    def test_session_start_injects_rules(self):
        out = coach_hook.handle("claude", "session-start", {"source": "startup"})
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("force mode", ctx)
        self.assertIn("## force", ctx)

    def test_prompt_gets_mode_reminder(self):
        coachlib.set_mode("suggest")
        out = coach_hook.handle("claude", "prompt", {"prompt": "fix the login bug"})
        self.assertIn("agent-coach: suggest", out["hookSpecificOutput"]["additionalContext"])

    def test_toggle_is_handled_without_the_model(self):
        out = coach_hook.handle("claude", "prompt", {"prompt": "coach off"})
        self.assertEqual(out["decision"], "block")
        self.assertEqual(coachlib.get_mode(), "off")

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs POSIX permissions as non-root")
    def test_a_setting_that_cannot_be_saved_reaches_the_model(self):
        os.chmod(self.tmp.name, 0o500)
        try:
            for prompt in ("coach off", "coach reminder off"):
                out = coach_hook.handle("claude", "prompt", {"prompt": prompt})
                self.assertIn("couldn't be saved", out["hookSpecificOutput"]["additionalContext"])
                self.assertEqual(coach_hook.handle("cursor", "prompt", {"prompt": prompt}), {"continue": True})
        finally:
            os.chmod(self.tmp.name, 0o700)
        self.assertEqual(coachlib.get_mode(), "force")

    def test_an_ordinary_prompt_loads_only_light_modules(self):
        code = ("import io, runpy, sys; sys.argv = ['hook', 'claude', 'prompt']; sys.stdin = io.StringIO('{\"prompt\": \"hi\"}');"
                f"runpy.run_path({str(ROOT / 'hooks' / 'coach_hook.py')!r}, run_name='__main__');"
                "print([m for m in ('adapters', 'audit', 'subprocess', 'zipfile') if m in sys.modules])")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(out.stdout.splitlines()[-1], "[]", out.stderr)

    def test_off_adds_nothing(self):
        coachlib.set_mode("off")
        self.assertIsNone(coach_hook.handle("claude", "prompt", {"prompt": "fix it"}))
        self.assertIsNone(coach_hook.handle("claude", "session-start", {}))


class OtherToolHookTests(IsolatedState):
    def test_codex_matches_claude_shape(self):
        out = coach_hook.handle("codex", "prompt", {"prompt": "add retries"})
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")

    def test_gemini_uses_before_agent_and_deny(self):
        out = coach_hook.handle("gemini", "prompt", {"prompt": "add retries"})
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "BeforeAgent")
        out = coach_hook.handle("gemini", "prompt", {"prompt": "coach suggest"})
        self.assertEqual(out["decision"], "deny")
        self.assertEqual(coachlib.get_mode(), "suggest")

    def test_cursor_session_start_adds_context(self):
        out = coach_hook.handle("cursor", "session-start", {"session_id": "x"})
        self.assertIn("force mode", out["additional_context"])

    def test_cursor_switch_persists_and_reaches_the_model(self):
        out = coach_hook.handle("cursor", "prompt", {"prompt": "coach off"})
        self.assertEqual(out, {"continue": True})
        self.assertEqual(coachlib.get_mode(), "off")


class ReminderTests(IsolatedState):
    def test_defaults_to_on_and_persists(self):
        self.assertEqual(coachlib.get_reminder(), "on")
        coachlib.set_reminder("off")
        self.assertEqual(coachlib.get_reminder(), "off")
        self.assertIn("per-prompt reminder off", coachlib.status_line())
        with self.assertRaises(ValueError):
            coachlib.set_reminder("maybe")

    def test_command_matching(self):
        for prompt, want in (("coach reminder off", "off"), ("/coach reminder on", "on"),
                             ("/agent-coach:coach reminder OFF", "off"), ("coach reminder", None),
                             ("coach off", None), ("turn the coach reminder off please", None)):
            self.assertEqual(coachlib.parse_reminder(prompt), want, prompt)
        self.assertIsNone(coachlib.parse_toggle("coach reminder off"))

    def test_off_drops_the_line_and_keeps_everything_else(self):
        coachlib.set_reminder("off")
        self.assertIsNone(coach_hook.handle("claude", "prompt", {"prompt": "fix the login bug"}))
        self.assertIsNone(coach_hook.handle("codex", "prompt", {"prompt": "fix the login bug"}))
        self.assertEqual(coach_hook.handle("cursor", "prompt", {"prompt": "fix it"}), {"continue": True})
        start = coach_hook.handle("claude", "session-start", {})
        self.assertIn("## force", start["hookSpecificOutput"]["additionalContext"])
        audit = coach_hook.handle("claude", "prompt", {"prompt": "coach audit"})
        self.assertIn("coach-audit", audit["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(coach_hook.handle("claude", "prompt", {"prompt": "coach suggest"})["decision"], "block")
        self.assertEqual(coachlib.get_mode(), "suggest")

    def test_typed_command_switches_without_the_model(self):
        with mock.patch.object(coach_hook, "apply_reminder_elsewhere") as elsewhere:
            out = coach_hook.handle("claude", "prompt", {"prompt": "coach reminder off"})
        self.assertEqual(out["decision"], "block")
        self.assertIn("reminder is now off", out["reason"])
        self.assertEqual(coachlib.get_reminder(), "off")
        elsewhere.assert_called_once()
        with mock.patch.object(coach_hook, "apply_reminder_elsewhere"):
            out = coach_hook.handle("cursor", "prompt", {"prompt": "coach reminder on"})
        self.assertEqual(out, {"continue": True})
        self.assertEqual(coachlib.get_reminder(), "on")

    def test_off_costs_no_tokens_per_prompt(self):
        coachlib.set_reminder("off")
        cost = coachlib.context_cost()
        self.assertEqual(cost["every prompt, force (hook tools)"], 0)
        self.assertEqual(cost["every prompt, suggest (hook tools)"], 0)


if __name__ == "__main__":
    unittest.main()
