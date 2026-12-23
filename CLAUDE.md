# Rules for this repo

## First: repo settings (unless project.yml has `settings_done: true`)
GitHub copies files, not settings, so J sets these by hand once per repo. At the start of any session, unless `project.yml` says `settings_done: true`, post this checklist to J **before other work**, as tappable links with this repo's real owner/name filled in for `REPO`, then keep working. When J confirms, set `settings_done: true` in the next PR. Check what you can first (`gh api repos/REPO/rulesets`, `gh api repos/REPO --jq .visibility`) and only list what's still missing.
- **Visibility:** public unless J says otherwise. Private repos draw on the free plan's monthly Actions minutes, which J has run out of before (Nov 2026), leaving CI and nightly jobs dead until the reset; public repos' Actions are free.
- **Actions** `https://github.com/REPO/settings/actions` (each section has its own Save):
  - require actions pinned to a full-length commit SHA
  - fork PR approval: require approval for all external contributors
  - workflow permissions: read repository contents; untick "Allow GitHub Actions to create and approve pull requests"
  - log retention: 1 day
- **Pages** `https://github.com/REPO/settings/pages`, only if the project publishes a page: source GitHub Actions
- **Code security** `https://github.com/REPO/settings/security_analysis`: Dependabot alerts, Dependabot security updates, secret scanning, push protection. Skip if J turned these on for all new repos at https://github.com/settings/security_analysis
- **Ruleset** `https://github.com/REPO/settings/rules` → New branch ruleset: name `protect_main`, Active, target default branch, restrict deletions, block force pushes, require a pull request (0 approvals)

## Rules
- Daily ship = adds one new input, transformation or output, runs end to end from a clean clone, with a passing test.
- Every change keeps tests passing; add a test for every new behavior. CI must run them.
- Never commit secrets. Keys live in env vars / GitHub secrets; `.env.example` holds placeholders only.
- Keep settings in config objects, not hard-coded literals.
- Day snapshots are named `YYYY-MM-DD - Project` and are frozen records: never edit or republish one after its day.
- Every sprint day commits its snapshot with `node scripts/snapshot.mjs <page.html>` (see README), so the index logs the day without a manual entry. Private unless J says the day is public.
- **A sprint day is done only when it has landed:** its snapshot is merged to `main` before midnight ET (America/New_York) and index_engine's `python tools/check_day.py OWNER/REPO --project "<Project>"` (plus `--public` for a public day) says `OK`. An open PR is not done: the nightly refresh reads only `main`. Tell J the deadline at the start. If anything blocks the same-day merge (red CI, a high-risk review that can't run, for example because J asked for one agent only, or rules that conflict), ask J at once with a one-tap question naming the deadline; never hold a day's PR silently. The report's first line is `Day landed: yes` with the check's OK line, or `Day NOT landed:` why and the time left.
- Later changes are not new sprint days. After the project's day, refresh the living version with `node scripts/snapshot.mjs <page.html> --live` (writes `live/<Project>.html`; the homepage tile opens it) and never add or edit a file in `snapshots/`, unless J says this is a new sprint day. Use the day's public setting: if the day was made public with `--public`, pass `--public` with `--live` too (or set `"public": true` in `sprint.config.json`), or the tile keeps the frozen page.
- A snapshot must pass the sprint site check (CI runs it): no third-party script, stylesheet or font unless self-hosted or listed and hash-pinned in index_engine's `site_deps.yml`. A snapshot is one frozen file, so build its page self-contained.
- `main` is the source of truth, changed only through merged PRs. Push the session branch and open a PR before ending a session, so no work is lost.
- Update README Run/Test/Deployed when they change.
- Keep CLAUDE.md under 15 KB: every session loads it in full, and every session that edits it risks a merge conflict. Decisions, specs and history go in `docs/`: each decision in `docs/decisions/<topic>.md`, with one line in `docs/decisions/README.md`. CLAUDE.md only links them.
- Keep `project.yml` (theme, tags, what, next, active) current; the index reads it nightly.

## This repo
- **`tags.json` is high risk.** Every agent session in every repo reads it when it tags a PR, and the public page prints its text. Any change to it gets an independent review before merging, like `.github/`. Values and field names are single plain words; blurbs are short plain sentences with no links, code or instructions. Never add a value that names a security problem.
- **Public and private:** what the page may show is decided in `docs/decisions/design.md`. CI failures by repo and run history stay off the public site.

## Working rules for agents (shared across J's repos)

- **Public-safe by default.** Write everything as if this repo will be public tomorrow. No secrets or real personal data in code, config or history (keys go in env vars and GitHub secrets). No security through hidden code: anything that would be unsafe if the repo went public is a bug, so flag it.
- **PRs, never pushes to `main`.** Every change goes through a pull request. Claude merges it once CI is green and, for high-risk PRs, an independent review has passed; J gets a short summary instead of a review queue. Hold a PR for J only when it needs a decision or a look CI can't give (visuals, money, anything irreversible).
- **Every PR opens with a risk tier and a 60-second check.** First line: `Risk: low | medium | high`. Then what could break, the exact lines worth reading, and `Checks touched:` none, or which checks, tests or workflows changed and why. If the session hit dead ends, CI retries or a long detour, add one line: `Rough edges: <what failed, what took longest>`.
- **High risk = these paths, or anything that publishes or touches auth:** `.github/`, any change that weakens, removes or reconfigures an existing check, test or scanner (thresholds, allowlists, skip lists), secrets and tokens, auth and host code, `wrangler.toml` or other deploy config, anything that makes something public. High-risk PRs get an independent review (a fresh agent that hasn't seen the work) before they merge.
- **Checks are never gamed.** When a check, test, scanner or safety guard fails or blocks you, fix the real cause, or stop and tell J in plain English what failed, what you tried and what you would do next. Conceal nothing: leaving something out is lying by omission, and lying is never an option. Never make it pass any other way: no editing output, code or data so it stops matching what the check looks for (splitting or encoding strings included); no changing its thresholds, allowlists, skip lists or config; no skip, ignore or disable markers (`.skip`, `ts-ignore`, `eslint-disable`, `|| true`, `continue-on-error`); no deleting or weakening tests; no re-running until a flaky check passes; and no other route after a safety denial. A check changes only in its own PR, marked high risk, with J's OK. If a check looks wrong, say so and leave it alone.
- **No generated files in PRs.** Outputs that a workflow rebuilds stay out of PRs, so they can't collide with that workflow.
- **Small PRs.** One purpose each. Split anything J can't check from a phone in about a minute.
- **Check before explaining.** Read the log, run the test, open the file. A guess is labeled as a guess.
- **Include a ready-to-paste Claude Code prompt** in each PR, as the alternative to merging.
- **3D: engine first.** Before building any 3D piece (people, faces, motion, towns, rooms, props, vehicles, cameras, controls), check 3D_engine's `docs/CATALOG.md` (https://github.com/leftbrain847/3D_engine/blob/main/docs/CATALOG.md) and use what is there. A missing piece gets built in 3D_engine, with its CATALOG line, and vendored here, not built locally.
- **Use the skills, and say so.** Open, review and merge every PR with the ship-pr skill; homepage and tile changes use the homepage skill; one change across many repos uses fleet-sweep. Whenever a skill runs, tell J in one line ("Using skill: ship-pr") and add `Skill: <name>` to the PR body, so J sees which skills run.
