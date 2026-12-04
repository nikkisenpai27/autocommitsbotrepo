"""Daily auto-commit bot that records 10 to 15 structured log commits per run."""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_MIN_COMMITS = 10
DEFAULT_MAX_COMMITS = 15
MAX_RECENT_DAYS = 90

COMMIT_TEMPLATES = (
    ("chore(bot)", "log daily heartbeat"),
    ("docs(journal)", "append activity checkpoint"),
    ("data(metrics)", "update daily commit counters"),
    ("chore(sync)", "record scheduled progress entry"),
    ("chore(archive)", "append monthly log snapshot"),
)


def parse_bool(value: str | bool | None) -> bool:
    """Parse a string or boolean flag into a bool."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def choose_commit_count(
    min_commits: int,
    max_commits: int,
    explicit_count: int | None = None,
) -> int:
    """Return a validated commit count within [min_commits, max_commits] or an explicit count."""
    if explicit_count is not None:
        if explicit_count < 1:
            raise ValueError("explicit_count must be at least 1")
        return explicit_count
    if min_commits < 1:
        raise ValueError("min_commits must be at least 1")
    if max_commits < min_commits:
        raise ValueError("max_commits must be greater than or equal to min_commits")
    return random.randint(min_commits, max_commits)


def load_stats(stats_path: Path) -> dict:
    """Load existing stats JSON or return an initialized structure."""
    if not stats_path.exists():
        return {
            "total_bot_commits": 0,
            "last_run_date": None,
            "last_run_commits": 0,
            "last_updated_utc": None,
            "recent_days": {},
        }
    with stats_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    data.setdefault("total_bot_commits", 0)
    data.setdefault("recent_days", {})
    return data


def update_stats_data(
    stats: dict,
    date_str: str,
    run_commits: int,
    timestamp_iso: str,
) -> dict:
    """Return updated stats dictionary trimmed to MAX_RECENT_DAYS entries."""
    recent_days = dict(stats.get("recent_days", {}))
    recent_days[date_str] = recent_days.get(date_str, 0) + 1

    if len(recent_days) > MAX_RECENT_DAYS:
        kept_keys = sorted(recent_days.keys())[-MAX_RECENT_DAYS:]
        recent_days = {key: recent_days[key] for key in kept_keys}
    else:
        recent_days = dict(sorted(recent_days.items()))

    existing_last_date = stats.get("last_run_date")
    if existing_last_date and existing_last_date > date_str:
        last_run_date = existing_last_date
        last_run_commits = stats.get("last_run_commits", run_commits)
    else:
        last_run_date = date_str
        last_run_commits = run_commits

    return {
        "total_bot_commits": stats.get("total_bot_commits", 0) + 1,
        "last_run_date": last_run_date,
        "last_run_commits": last_run_commits,
        "last_updated_utc": timestamp_iso,
        "recent_days": recent_days,
    }


def append_monthly_log(
    log_path: Path,
    month_str: str,
    timestamp_iso: str,
    index: int,
    total: int,
    note: str,
) -> None:
    """Append a single commit entry to the monthly markdown log file."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not log_path.exists():
        log_path.write_text(f"# Activity Log ({month_str})\n\n", encoding="utf-8")

    entry = f"- `{timestamp_iso}` | Commit `{index}/{total}` | {note}\n"
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(entry)


def run_git(repo_dir: Path, *args: str, extra_env: dict[str, str] | None = None) -> None:
    """Execute a git command inside repo_dir and fail fast on non-zero exit."""
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def resolve_commit_timestamp(target_date: str | None, index: int) -> str:
    """Return an ISO-8601 UTC timestamp for either now or a spaced slot on target_date."""
    if target_date is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = datetime.strptime(target_date, "%Y-%m-%d").replace(
        hour=4, minute=0, second=0, tzinfo=timezone.utc
    )
    slot = base + timedelta(minutes=(index - 1) * 20)
    return slot.strftime("%Y-%m-%dT%H:%M:%SZ")


def create_daily_commits(
    repo_dir: Path,
    min_commits: int = DEFAULT_MIN_COMMITS,
    max_commits: int = DEFAULT_MAX_COMMITS,
    explicit_count: int | None = None,
    target_date: str | None = None,
    dry_run: bool = False,
) -> int:
    """Generate between min_commits and max_commits git commits in repo_dir."""
    total_commits = choose_commit_count(min_commits, max_commits, explicit_count)
    if target_date is not None:
        parsed_date = datetime.strptime(target_date, "%Y-%m-%d")
        date_str = parsed_date.strftime("%Y-%m-%d")
        month_str = parsed_date.strftime("%Y-%m")
    else:
        now_utc = datetime.now(timezone.utc)
        date_str = now_utc.strftime("%Y-%m-%d")
        month_str = now_utc.strftime("%Y-%m")

    if dry_run:
        print(f"[dry-run] Planned {total_commits} commits for {date_str} in {repo_dir}")
        for idx in range(1, total_commits + 1):
            prefix, note = COMMIT_TEMPLATES[(idx - 1) % len(COMMIT_TEMPLATES)]
            print(f"[dry-run] {prefix}: {note} (#{idx}/{total_commits} on {date_str})")
        return total_commits

    log_path = repo_dir / "logs" / f"{month_str}.md"
    stats_path = repo_dir / "data" / "stats.json"
    stats_path.parent.mkdir(parents=True, exist_ok=True)

    for idx in range(1, total_commits + 1):
        commit_time = resolve_commit_timestamp(target_date, idx)
        prefix, note = COMMIT_TEMPLATES[(idx - 1) % len(COMMIT_TEMPLATES)]

        append_monthly_log(
            log_path=log_path,
            month_str=month_str,
            timestamp_iso=commit_time,
            index=idx,
            total=total_commits,
            note=note,
        )

        stats = load_stats(stats_path)
        updated_stats = update_stats_data(
            stats=stats,
            date_str=date_str,
            run_commits=idx,
            timestamp_iso=commit_time,
        )
        stats_path.write_text(
            json.dumps(updated_stats, indent=2) + "\n",
            encoding="utf-8",
        )

        rel_log = str(log_path.relative_to(repo_dir))
        rel_stats = str(stats_path.relative_to(repo_dir))
        run_git(repo_dir, "add", rel_log, rel_stats)

        commit_message = f"{prefix}: {note} (#{idx}/{total_commits} on {date_str})"
        date_env = (
            {"GIT_AUTHOR_DATE": commit_time, "GIT_COMMITTER_DATE": commit_time}
            if target_date is not None
            else None
        )
        run_git(repo_dir, "commit", "-m", commit_message, extra_env=date_env)

    print(f"Created {total_commits} commits for {date_str}.")
    return total_commits


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(description="Daily auto-commits generator")
    parser.add_argument(
        "--repo-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Path to the git repository root",
    )
    parser.add_argument(
        "--min",
        dest="min_commits",
        type=int,
        default=int(os.getenv("MIN_COMMITS", str(DEFAULT_MIN_COMMITS))),
        help="Minimum commits per run (default: 10)",
    )
    parser.add_argument(
        "--max",
        dest="max_commits",
        type=int,
        default=int(os.getenv("MAX_COMMITS", str(DEFAULT_MAX_COMMITS))),
        help="Maximum commits per run (default: 15)",
    )
    parser.add_argument(
        "--count",
        dest="explicit_count",
        type=int,
        default=None,
        help="Exact number of commits to create (overrides --min/--max)",
    )
    parser.add_argument(
        "--date",
        dest="target_date",
        type=str,
        default=None,
        help="Target UTC date in YYYY-MM-DD format (defaults to today)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=parse_bool(os.getenv("DRY_RUN")),
        help="Preview planned commits without writing files or committing",
    )
    return parser


def main() -> int:
    """CLI entrypoint."""
    args = build_parser().parse_args()
    create_daily_commits(
        repo_dir=args.repo_dir.resolve(),
        min_commits=args.min_commits,
        max_commits=args.max_commits,
        explicit_count=args.explicit_count,
        target_date=args.target_date,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
