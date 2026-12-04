"""Unit tests for the daily auto-commit bot."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import auto_commit  # noqa: E402


class AutoCommitTests(unittest.TestCase):
    """Verify commit count bounds, dry-run behavior, and git repository updates."""

    def _init_temp_repo(self, root: Path) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, stdout=subprocess.PIPE)
        subprocess.run(["git", "config", "user.name", "Test Bot"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "bot@example.com"], cwd=root, check=True)
        (root / "README.md").write_text("# Test Repo\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-m", "chore: initial commit"], cwd=root, check=True, stdout=subprocess.PIPE)

    def test_choose_commit_count_respects_bounds(self) -> None:
        for _ in range(100):
            count = auto_commit.choose_commit_count(10, 15)
            self.assertGreaterEqual(count, 10)
            self.assertLessEqual(count, 15)

    def test_choose_commit_count_rejects_invalid_bounds(self) -> None:
        with self.assertRaises(ValueError):
            auto_commit.choose_commit_count(0, 10)
        with self.assertRaises(ValueError):
            auto_commit.choose_commit_count(15, 10)
        with self.assertRaises(ValueError):
            auto_commit.choose_commit_count(10, 15, explicit_count=0)

    def test_dry_run_makes_no_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            self._init_temp_repo(repo_dir)

            planned = auto_commit.create_daily_commits(
                repo_dir=repo_dir,
                min_commits=10,
                max_commits=15,
                dry_run=True,
            )
            self.assertGreaterEqual(planned, 10)
            self.assertLessEqual(planned, 15)
            self.assertFalse((repo_dir / "logs").exists())
            self.assertFalse((repo_dir / "data").exists())

            rev_count = subprocess.check_output(
                ["git", "rev-list", "--count", "HEAD"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertEqual(rev_count, "1")

    def test_creates_10_to_15_commits_and_updates_stats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            self._init_temp_repo(repo_dir)

            created = auto_commit.create_daily_commits(
                repo_dir=repo_dir,
                min_commits=10,
                max_commits=15,
                dry_run=False,
            )
            self.assertGreaterEqual(created, 10)
            self.assertLessEqual(created, 15)

            rev_count = subprocess.check_output(
                ["git", "rev-list", "--count", "HEAD"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertEqual(int(rev_count), 1 + created)

            stats = json.loads((repo_dir / "data" / "stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["total_bot_commits"], created)
            self.assertEqual(stats["last_run_commits"], created)

            status = subprocess.check_output(
                ["git", "status", "--porcelain"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertEqual(status, "")

    def test_backdated_commits_use_target_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            self._init_temp_repo(repo_dir)

            created = auto_commit.create_daily_commits(
                repo_dir=repo_dir,
                explicit_count=3,
                target_date="2026-12-01",
                dry_run=False,
            )
            self.assertEqual(created, 3)

            author_date = subprocess.check_output(
                ["git", "log", "-1", "--format=%aI"],
                cwd=repo_dir,
                text=True,
            ).strip()
            committer_date = subprocess.check_output(
                ["git", "log", "-1", "--format=%cI"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertTrue(author_date.startswith("2026-12-01T"))
            self.assertTrue(committer_date.startswith("2026-12-01T"))

            stats = json.loads((repo_dir / "data" / "stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["recent_days"]["2026-12-01"], 3)
            self.assertEqual(stats["current_streak_days"], 1)
            self.assertEqual(stats["streak_start_date"], "2026-12-01")
            self.assertEqual(stats["streak_end_date"], "2026-12-01")

    def test_compute_streak_summary_handles_gaps(self) -> None:
        summary = auto_commit.compute_streak_summary(
            ["2020-01-01", "2020-01-02", "2020-01-04", "2020-01-05", "2020-01-06"]
        )
        self.assertEqual(summary["streak_start_date"], "2020-01-04")
        self.assertEqual(summary["streak_end_date"], "2020-01-06")
        self.assertEqual(summary["current_streak_days"], 3)
        self.assertEqual(summary["longest_streak_days"], 3)
        self.assertEqual(summary["total_active_days"], 5)

    def test_backfill_commits_skips_existing_and_updates_streak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            self._init_temp_repo(repo_dir)

            auto_commit.create_daily_commits(
                repo_dir=repo_dir,
                explicit_count=2,
                target_date="2020-01-02",
                dry_run=False,
            )

            created = auto_commit.backfill_commits(
                repo_dir=repo_dir,
                start_date="2020-01-01",
                end_date="2020-01-03",
                explicit_count=2,
                skip_existing=True,
                dry_run=False,
            )
            self.assertEqual(created, 4)

            rev_count = subprocess.check_output(
                ["git", "rev-list", "--count", "HEAD"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertEqual(int(rev_count), 1 + 2 + 4)

            stats = json.loads((repo_dir / "data" / "stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["total_bot_commits"], 6)
            self.assertEqual(stats["streak_start_date"], "2020-01-01")
            self.assertEqual(stats["streak_end_date"], "2020-01-03")
            self.assertEqual(stats["current_streak_days"], 3)
            self.assertEqual(stats["longest_streak_days"], 3)
            self.assertEqual(stats["total_active_days"], 3)
            self.assertEqual(stats["monthly_commits"]["2020-01"], 6)

            status = subprocess.check_output(
                ["git", "status", "--porcelain"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertEqual(status, "")


if __name__ == "__main__":
    unittest.main()
