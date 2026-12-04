"""Daily auto-commit bot that records 10 to 15 structured log commits per run."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DEFAULT_MIN_COMMITS = 10
DEFAULT_MAX_COMMITS = 15
MAX_RECENT_DAYS = 90
LOG_ENTRY_TS_RE = re.compile(r"^- `(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)` \|")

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
    defaults = {
        "total_bot_commits": 0,
        "last_run_date": None,
        "last_run_commits": 0,
        "last_updated_utc": None,
        "streak_start_date": None,
        "streak_end_date": None,
        "current_streak_days": 0,
        "longest_streak_days": 0,
        "total_active_days": 0,
        "recent_days": {},
        "monthly_commits": {},
    }
    if not stats_path.exists():
        return defaults
    with stats_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    for key, default_val in defaults.items():
        data.setdefault(key, default_val.copy() if isinstance(default_val, dict) else default_val)
    return data


def compute_streak_summary(active_dates: set[str] | list[str]) -> dict:
    """Compute streak start/end, current streak, longest streak, and active day count."""
    if not active_dates:
        return {
            "streak_start_date": None,
            "streak_end_date": None,
            "current_streak_days": 0,
            "longest_streak_days": 0,
            "total_active_days": 0,
        }

    parsed = sorted({date.fromisoformat(d) for d in active_dates})
    longest = 1
    run_start = parsed[0]
    run_len = 1

    for prev_day, cur_day in zip(parsed, parsed[1:]):
        if (cur_day - prev_day).days == 1:
            run_len += 1
        else:
            if run_len > longest:
                longest = run_len
            run_start = cur_day
            run_len = 1

    if run_len > longest:
        longest = run_len

    return {
        "streak_start_date": run_start.isoformat(),
        "streak_end_date": parsed[-1].isoformat(),
        "current_streak_days": run_len,
        "longest_streak_days": longest,
        "total_active_days": len(parsed),
    }


def collect_log_daily_counts(logs_dir: Path) -> tuple[dict[str, int], str | None]:
    """Scan monthly markdown log files and return per-day commit counts and latest timestamp."""
    daily_counts: dict[str, int] = {}
    latest_ts: str | None = None
    if not logs_dir.exists():
        return daily_counts, latest_ts

    for log_file in sorted(logs_dir.glob("*.md")):
        with log_file.open("r", encoding="utf-8") as handle:
            for line in handle:
                match = LOG_ENTRY_TS_RE.match(line)
                if not match:
                    continue
                ts = match.group(1)
                day = ts[:10]
                daily_counts[day] = daily_counts.get(day, 0) + 1
                if latest_ts is None or ts > latest_ts:
                    latest_ts = ts
    return daily_counts, latest_ts


def _update_streak_incremental(stats: dict, date_str: str, known_recent: dict[str, int]) -> dict:
    """Incrementally update streak summary when full daily history is not provided."""
    cur_date = date.fromisoformat(date_str)
    streak_start = stats.get("streak_start_date")
    streak_end = stats.get("streak_end_date")
    cur_streak = int(stats.get("current_streak_days") or 0)
    longest_streak = int(stats.get("longest_streak_days") or 0)
    total_active = int(stats.get("total_active_days") or 0)

    is_new_day = date_str not in known_recent
    if not streak_end or not streak_start:
        return compute_streak_summary(set(known_recent.keys()) | {date_str})

    end_d = date.fromisoformat(streak_end)
    start_d = date.fromisoformat(streak_start)

    if is_new_day:
        total_active += 1
        if cur_date == end_d + timedelta(days=1):
            streak_end = date_str
            cur_streak += 1
        elif cur_date > end_d + timedelta(days=1):
            streak_start = date_str
            streak_end = date_str
            cur_streak = 1
        elif cur_date == start_d - timedelta(days=1):
            streak_start = date_str
            cur_streak += 1

    longest_streak = max(longest_streak, cur_streak)
    return {
        "streak_start_date": streak_start,
        "streak_end_date": streak_end,
        "current_streak_days": cur_streak,
        "longest_streak_days": longest_streak,
        "total_active_days": total_active,
    }


def update_stats_data(
    stats: dict,
    date_str: str,
    run_commits: int,
    timestamp_iso: str,
    daily_counts: dict[str, int] | None = None,
) -> dict:
    """Return updated stats dictionary with streak metrics, monthly totals, and recent days."""
    if daily_counts is not None:
        all_days = dict(daily_counts)
        sorted_days = sorted(all_days.keys())
        kept_keys = sorted_days[-MAX_RECENT_DAYS:]
        recent_days = {key: all_days[key] for key in kept_keys}

        monthly_commits: dict[str, int] = {}
        for day, count in all_days.items():
            month = day[:7]
            monthly_commits[month] = monthly_commits.get(month, 0) + count
        monthly_commits = dict(sorted(monthly_commits.items()))
        streak_summary = compute_streak_summary(sorted_days)
        total_bot_commits = sum(all_days.values())
    else:
        prior_recent = dict(stats.get("recent_days", {}))
        streak_summary = _update_streak_incremental(stats, date_str, prior_recent)

        recent_days = dict(prior_recent)
        recent_days[date_str] = recent_days.get(date_str, 0) + 1
        if len(recent_days) > MAX_RECENT_DAYS:
            kept_keys = sorted(recent_days.keys())[-MAX_RECENT_DAYS:]
            recent_days = {key: recent_days[key] for key in kept_keys}
        else:
            recent_days = dict(sorted(recent_days.items()))

        monthly_commits = dict(stats.get("monthly_commits", {}))
        month = date_str[:7]
        monthly_commits[month] = monthly_commits.get(month, 0) + 1
        monthly_commits = dict(sorted(monthly_commits.items()))
        total_bot_commits = stats.get("total_bot_commits", 0) + 1

    existing_last_date = stats.get("last_run_date")
    if existing_last_date and existing_last_date > date_str:
        last_run_date = existing_last_date
        last_run_commits = stats.get("last_run_commits", run_commits)
    else:
        last_run_date = date_str
        last_run_commits = run_commits

    existing_last_updated = stats.get("last_updated_utc")
    if existing_last_updated and existing_last_updated > timestamp_iso:
        last_updated_utc = existing_last_updated
    else:
        last_updated_utc = timestamp_iso

    return {
        "total_bot_commits": total_bot_commits,
        "last_run_date": last_run_date,
        "last_run_commits": last_run_commits,
        "last_updated_utc": last_updated_utc,
        "streak_start_date": streak_summary["streak_start_date"],
        "streak_end_date": streak_summary["streak_end_date"],
        "current_streak_days": streak_summary["current_streak_days"],
        "longest_streak_days": streak_summary["longest_streak_days"],
        "total_active_days": streak_summary["total_active_days"],
        "recent_days": recent_days,
        "monthly_commits": monthly_commits,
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


def run_git_output(repo_dir: Path, *args: str) -> str:
    """Execute a git command inside repo_dir and return stripped stdout."""
    result = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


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

    logs_dir = repo_dir / "logs"
    log_path = logs_dir / f"{month_str}.md"
    stats_path = repo_dir / "data" / "stats.json"
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    daily_counts, _ = collect_log_daily_counts(logs_dir)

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
        daily_counts[date_str] = daily_counts.get(date_str, 0) + 1

        stats = load_stats(stats_path)
        updated_stats = update_stats_data(
            stats=stats,
            date_str=date_str,
            run_commits=idx,
            timestamp_iso=commit_time,
            daily_counts=daily_counts,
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


def _write_fast_import_data(stream, payload: bytes) -> None:
    stream.write(f"data {len(payload)}\n".encode("utf-8"))
    stream.write(payload)
    stream.write(b"\n")


def backfill_commits(
    repo_dir: Path,
    start_date: str,
    end_date: str,
    min_commits: int = DEFAULT_MIN_COMMITS,
    max_commits: int = DEFAULT_MAX_COMMITS,
    explicit_count: int | None = None,
    skip_existing: bool = True,
    dry_run: bool = False,
) -> int:
    """Backfill commits across [start_date, end_date] inclusive using git fast-import."""
    start_d = date.fromisoformat(start_date)
    end_d = date.fromisoformat(end_date)
    if end_d < start_d:
        raise ValueError("end_date must be on or after start_date")

    logs_dir = repo_dir / "logs"
    stats_path = repo_dir / "data" / "stats.json"
    daily_counts, latest_ts = collect_log_daily_counts(logs_dir)

    plan: list[tuple[str, int]] = []
    cur = start_d
    while cur <= end_d:
        day_str = cur.isoformat()
        if not (skip_existing and day_str in daily_counts):
            count = choose_commit_count(min_commits, max_commits, explicit_count)
            plan.append((day_str, count))
        cur += timedelta(days=1)

    total_planned = sum(count for _, count in plan)
    if dry_run:
        print(
            f"[dry-run] Planned {total_planned} commits across {len(plan)} days "
            f"({start_date} to {end_date}) in {repo_dir}"
        )
        return total_planned

    if not plan:
        print(f"No missing dates between {start_date} and {end_date}.")
        return 0

    if run_git_output(repo_dir, "status", "--porcelain"):
        raise RuntimeError("Working tree must be clean before running backfill_commits")

    author_name = run_git_output(repo_dir, "config", "user.name")
    author_email = run_git_output(repo_dir, "config", "user.email")
    head_ref = run_git_output(repo_dir, "symbolic-ref", "HEAD")

    stats = load_stats(stats_path)
    if latest_ts and (not stats.get("last_updated_utc") or latest_ts > stats["last_updated_utc"]):
        stats["last_updated_utc"] = latest_ts

    month_buffers: dict[str, str] = {}
    mark_id = 0

    proc = subprocess.Popen(
        ["git", "fast-import", "--quiet"],
        cwd=repo_dir,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    assert proc.stderr is not None

    try:
        for date_str, day_total in plan:
            month_str = date_str[:7]
            if month_str not in month_buffers:
                existing_log = logs_dir / f"{month_str}.md"
                if existing_log.exists():
                    month_buffers[month_str] = existing_log.read_text(encoding="utf-8")
                else:
                    month_buffers[month_str] = f"# Activity Log ({month_str})\n\n"

            for idx in range(1, day_total + 1):
                mark_id += 1
                commit_time = resolve_commit_timestamp(date_str, idx)
                unix_ts = int(
                    datetime.strptime(commit_time, "%Y-%m-%dT%H:%M:%SZ")
                    .replace(tzinfo=timezone.utc)
                    .timestamp()
                )
                prefix, note = COMMIT_TEMPLATES[(idx - 1) % len(COMMIT_TEMPLATES)]
                entry = f"- `{commit_time}` | Commit `{idx}/{day_total}` | {note}\n"
                month_buffers[month_str] += entry
                daily_counts[date_str] = daily_counts.get(date_str, 0) + 1

                stats = update_stats_data(
                    stats=stats,
                    date_str=date_str,
                    run_commits=idx,
                    timestamp_iso=commit_time,
                    daily_counts=daily_counts,
                )

                commit_message = f"{prefix}: {note} (#{idx}/{day_total} on {date_str})"
                parent_ref = f"{head_ref}^0" if mark_id == 1 else f":{mark_id - 1}"
                header = (
                    f"commit {head_ref}\n"
                    f"mark :{mark_id}\n"
                    f"author {author_name} <{author_email}> {unix_ts} +0000\n"
                    f"committer {author_name} <{author_email}> {unix_ts} +0000\n"
                ).encode("utf-8")
                proc.stdin.write(header)
                _write_fast_import_data(proc.stdin, commit_message.encode("utf-8"))
                proc.stdin.write(f"from {parent_ref}\n".encode("utf-8"))

                proc.stdin.write(f"M 100644 inline logs/{month_str}.md\n".encode("utf-8"))
                _write_fast_import_data(proc.stdin, month_buffers[month_str].encode("utf-8"))

                stats_bytes = (json.dumps(stats, indent=2) + "\n").encode("utf-8")
                proc.stdin.write(b"M 100644 inline data/stats.json\n")
                _write_fast_import_data(proc.stdin, stats_bytes)

        proc.stdin.close()
        stderr_output = proc.stderr.read().decode("utf-8", errors="replace")
        proc.stderr.close()
        return_code = proc.wait()
        if return_code != 0:
            raise RuntimeError(f"git fast-import failed ({return_code}): {stderr_output}")
    except Exception:
        proc.kill()
        if proc.stdin:
            proc.stdin.close()
        if proc.stderr:
            proc.stderr.close()
        proc.wait()
        raise

    run_git(repo_dir, "reset", "--hard", "HEAD")
    print(f"Created {total_planned} commits across {len(plan)} days ({start_date} to {end_date}).")
    return total_planned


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
        "--start-date",
        dest="start_date",
        type=str,
        default=None,
        help="Inclusive start UTC date in YYYY-MM-DD format for range backfill",
    )
    parser.add_argument(
        "--end-date",
        dest="end_date",
        type=str,
        default=None,
        help="Inclusive end UTC date in YYYY-MM-DD format for range backfill",
    )
    parser.add_argument(
        "--no-skip-existing",
        action="store_true",
        help="Do not skip dates that already have logged commits during range backfill",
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
    if args.start_date or args.end_date:
        if not args.start_date:
            raise SystemExit("--start-date is required when using --end-date")
        end_date = args.end_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        backfill_commits(
            repo_dir=args.repo_dir.resolve(),
            start_date=args.start_date,
            end_date=end_date,
            min_commits=args.min_commits,
            max_commits=args.max_commits,
            explicit_count=args.explicit_count,
            skip_existing=not args.no_skip_existing,
            dry_run=args.dry_run,
        )
        return 0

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
