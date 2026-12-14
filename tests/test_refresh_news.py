"""Tests for .github/scripts/refresh-has-news.py: weekly runs that only move the
review date shouldn't open a pull request until the last review is 28 days old."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "refresh-has-news.py"
REFS = "skills/agent-coach/references"
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")


class RefreshNewsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        refs = self.repo / REFS
        (refs / "techniques").mkdir(parents=True)
        (refs / "index.md").write_text("---\nreviewed: 2026-12-01\n---\n\n- `01-a` — When: x.\n")
        (refs / "techniques" / "01-a.md").write_text("---\nverified: 2026-11-01\n---\n\n# A\n")
        for args in (("init", "-q"), ("add", "."), ("commit", "-qm", "base")):
            subprocess.run(("git",) + args, cwd=self.repo, check=True, env=GIT_ENV)

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, name, old, new):
        path = self.repo / REFS / name
        path.write_text(path.read_text().replace(old, new))

    def news(self, today):
        out = subprocess.run([sys.executable, str(SCRIPT), REFS, today], cwd=self.repo, check=True,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
        return out.stdout.strip()

    def test_no_change_is_no_news(self):
        self.assertEqual(self.news("2026-12-08"), "news=false")

    def test_review_date_only_within_28_days_is_no_news(self):
        self.edit("index.md", "reviewed: 2026-12-01", "reviewed: 2026-12-08")
        self.assertEqual(self.news("2026-12-08"), "news=false")

    def test_a_reverified_file_is_news(self):
        self.edit("index.md", "reviewed: 2026-12-01", "reviewed: 2026-12-08")
        self.edit("techniques/01-a.md", "verified: 2026-11-01", "verified: 2026-12-08")
        self.assertEqual(self.news("2026-12-08"), "news=true")

    def test_review_date_only_after_28_days_is_news(self):
        self.edit("index.md", "reviewed: 2026-12-01", "reviewed: 2026-12-29")
        self.assertEqual(self.news("2026-12-29"), "news=true")

    def test_content_change_is_news(self):
        self.edit("techniques/01-a.md", "# A", "# A, revised")
        self.assertEqual(self.news("2026-12-08"), "news=true")

    def test_new_or_removed_file_is_news(self):
        (self.repo / REFS / "techniques" / "02-b.md").write_text("# B\n")
        self.assertEqual(self.news("2026-12-08"), "news=true")
        (self.repo / REFS / "techniques" / "02-b.md").unlink()
        (self.repo / REFS / "techniques" / "01-a.md").unlink()
        self.assertEqual(self.news("2026-12-08"), "news=true")


if __name__ == "__main__":
    unittest.main()
