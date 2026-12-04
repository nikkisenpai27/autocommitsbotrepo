# Auto Commits Bot (`autocommitsbotrepo`)

Automated GitHub Actions bot for [`nikkisenpai27`](https://github.com/nikkisenpai27) that creates **10 to 15 commits per day** cleanly and reliably.

## How It Works

1. The GitHub Actions workflow [`.github/workflows/daily-commits.yml`](.github/workflows/daily-commits.yml) runs automatically every day at **03:17 UTC (08:47 IST)**.
2. [`scripts/auto_commit.py`](scripts/auto_commit.py) picks a random commit count between `10` and `15` (inclusive).
3. For each commit, it appends a timestamped entry to `logs/YYYY-MM.md`, updates `data/stats.json`, and creates a commit on `main`.
4. The workflow pushes all generated commits back to `main` using the repository's `GITHUB_TOKEN`.

## Manual Trigger

You can trigger a run anytime from **Actions -> Daily Auto Commits -> Run workflow**, or via GitHub CLI:

```bash
gh workflow run daily-commits.yml
```

Optional inputs on manual dispatch:
- `min_commits` (default: `10`)
- `max_commits` (default: `15`)
- `dry_run` (default: `false`)

## Optional Repository Variables

You can customize behavior in **Settings -> Secrets and variables -> Actions -> Variables**:

| Variable | Default | Description |
| --- | --- | --- |
| `MIN_COMMITS` | `10` | Minimum daily commits |
| `MAX_COMMITS` | `15` | Maximum daily commits |
| `GIT_AUTHOR_NAME` | `Nikki Senpai` | Git author name for bot commits |
| `GIT_AUTHOR_EMAIL` | `280573981+nikkisenpai27@users.noreply.github.com` | Verified GitHub email for contribution attribution |

## Local Usage & Testing

Run the unit tests:

```bash
python3 -m unittest discover -s tests -v
```

Preview a run without modifying files:

```bash
python3 scripts/auto_commit.py --dry-run
```
