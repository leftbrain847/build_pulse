# Design decisions (2026-12-22)

| Question | Decision | Why |
|---|---|---|
| Which token? | The workflow's built-in `GITHUB_TOKEN`; no stored secret | It can't see the owner's other private repos, there is nothing to leak or rotate, and forks work unchanged. Reading other public repos' run records with it is expected from GitHub's docs and is proven only once the first refresh runs. |
| How is history keyed? | By repo id, and kept for every repo that is public now even if a refresh skips it | A rename keeps its records, and a new repo can't inherit an old one's name |
| One repo can't be read? | Skip it, keep its history if it is still public, and say so on the page. More than a quarter unreadable, or a rate limit, stops the refresh | Records expire in a day, so one bad repo must not block the rest |
| Can a private repo get in? | Three separate walls: public listing plus a per-repo check that stops the run, a token that can't see them, and git clones with no credentials | One mistake can't open all three |
| Do run records survive one-day log retention? | No. Since 2026-10-01 GitHub deletes runs, checks and statuses on the same setting | https://github.blog/changelog/2026-08-27-actions-retention-will-cover-checks-workflow-runs-and-statuses |
| Where is history kept? (only when `publish.history` is on) | In the published site's `history.json`, read back at each refresh | No write access to the repo is needed, and a repo that goes private drops out at the next refresh with no git history left behind |
| History can't be read? | The run stops, except before the first deploy | Publishing without it would erase records GitHub has already deleted |
| Failed logs | Read in memory, reduced to one label from a fixed list | No log text, step name or error message is ever stored |
| Clock times | Never published as such; days and durations only. With `publish.history` on, run ids and short commit ids would be published, and GitHub shows public times for those | A page of active hours says more about a person than the raw commits do |
| Session | Active days on a repo until one full quiet day | Overnight work stays in one piece |
| Shipped | A change that reached `main` | Works for repos with no page to deploy |
| Efficiency score | Not one number. Failures, duplicate runs and fixes are shown next to changes | With most run records already gone, a single score would be made up |

## Public and private split (2026-12-22, J)

| Question | Decision | Why |
|---|---|---|
| What is public? | Sessions, changes and the timeline by repo; fixes and CI failures only as totals | Failures by repo, kept forever, would undo the one-day retention rule and show which repos are shakiest |
| What is private? | Failures and fixes by repo, what to change next, and any scorecard | Some future checks (merged without a pass, open alerts) must never be public while open |
| Is run history saved? | Not yet. `publish.history` is off, so the history design above is built and tested but unused | It lists failures by repo and needs a private home first |
| How is the split enforced? | `public_view` copies named fields only | A new field stays private until it is added on purpose |
| Is the tag scorecard public? | Yes (J, 2026-12-22, replaces the "any scorecard" line above). Switch: `publish.scorecard` | It repeats only what a public PR already says: number, title and tags from a fixed list. CI failures by repo stay private |
| Where do tags live? | `tags.json`, one file for the page and for the agents that write tags | Adding a tag needs no code change |
| Security fixes? | Tagged like any other fix; `tags.json` never gets a security value | A public list must not point at a weakness |
