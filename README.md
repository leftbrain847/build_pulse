# Build Pulse

Shows where agent builds lose time, from one owner's public GitHub repos: work sessions, new work against fixes, and CI failures as totals. A fuller page with failures by repo is built for the owner only and never uploaded.

## Run
In GitHub Actions, `refresh` runs daily and on every merge. By hand, from a clean clone (Python 3.11+, git, no packages):
```
export GITHUB_REPOSITORY=OWNER/build_pulse
export GITHUB_TOKEN=...   # optional; without it GitHub allows 60 requests an hour, too few for many repos
python3 -m pulse collect
python3 -m pulse build    # writes the public site/, and raw/private.html for you only
```

## Test
```
pip install pytest && pytest -q
node --test
```

## Deployed
- Live: https://leftbrain847.github.io/build_pulse/
- Day snapshot: `snapshots/2026-12-22 - Build Pulse.html` (frozen; never edited)

## Tags and the scorecard
Every merged PR can end with one line, such as `Pulse: kind=new | steering=one_shot | waited_on_j=none`. `tags.json` lists every tag with its rating (good, bad or neutral), what it means and what better looks like. The page draws one chart per tag. To add a tag, edit `tags.json` only; older PRs that already carry it are counted too.

## Use it on your own repos
Fork it, set Pages to "GitHub Actions" and turn on the `refresh` workflow. It reads the public repos of whoever owns the fork. No token to create. Settings are in `pulse.config.json`.

## What it reads and what it never stores
Only public repos. Private ones are blocked three separate ways: see [docs/decisions/design.md](docs/decisions/design.md). It never stores log text, error messages, step names or times of day.

## Limits
- Fixes are found by words in change titles, so quiet repairs are missed.
- GitHub deletes run records on the log-retention timer. CI totals cover only runs still on record, and run history isn't saved yet.
- GitHub turns off scheduled workflows in a public repo after 60 days without activity. If that happens, turn `refresh` back on.
- Token use and planning time in chat don't appear in GitHub.
