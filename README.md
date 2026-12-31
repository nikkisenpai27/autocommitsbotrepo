# Auto Commits Bot (`autocommitsbotrepo`)

Automated GitHub Actions bot for [`nikkisenpai27`](https://github.com/nikkisenpai27) that creates **100 to 200 commits per day** cleanly and reliably using `git fast-import`.

## How It Works

1. The GitHub Actions workflow [`.github/workflows/daily-commits.yml`](.github/workflows/daily-commits.yml) runs automatically every day at **00:23 UTC (05:53 IST)**, giving plenty of buffer for GitHub Actions cron delays so runs complete on the same UTC date.
2. [`scripts/auto_commit.py`](scripts/auto_commit.py) picks a random commit count between `100` and `200` (inclusive).
3. Using `git fast-import --depth=50`, intermediate commits update `data/heartbeat.txt` (keeping packfiles small), the final commit of each day appends the full day's entries to `logs/YYYY-MM.md`, and the final commit of the run updates `data/stats.json`.
4. The workflow pushes all generated commits back to `main` using the repository's `GITHUB_TOKEN`.

## Manual Trigger

You can trigger a run anytime from **Actions -> Daily Auto Commits -> Run workflow**, or via GitHub CLI:

```bash
gh workflow run daily-commits.yml
```

Optional inputs on manual dispatch:
- `min_commits` (default: `100`)
- `max_commits` (default: `200`)
- `dry_run` (default: `false`)

## Optional Repository Variables

You can customize behavior in **Settings -> Secrets and variables -> Actions -> Variables**:

| Variable | Default | Description |
| --- | --- | --- |
| `MIN_COMMITS` | `100` | Minimum daily commits |
| `MAX_COMMITS` | `200` | Maximum daily commits |
| `GIT_AUTHOR_NAME` | `Nikki Senpai` | Git author name for bot commits |
| `GIT_AUTHOR_EMAIL` | `280573981+nikkisenpai27@users.noreply.github.com` | Verified GitHub email for contribution attribution |

## Backfill Notes

When backfilling large date ranges:

```bash
python3 scripts/auto_commit.py --start-date 2019-01-01 --end-date 2026-12-31 --total-commits 200000 --no-skip-existing --progress-every 10000
```

> **Important:** Push large backfills to GitHub in chunks of **≤ 900 commits per push** (`git push origin <sha>:refs/heads/main`). GitHub only indexes roughly the latest ~1,000 commits from a single push into the contribution graph and repository commit activity stats.

## Local Usage & Testing

Run the unit tests:

```bash
python3 -m unittest discover -s tests -v
```

Preview a run without modifying files:

```bash
python3 scripts/auto_commit.py --dry-run
```
