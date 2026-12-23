"""Collect: public repos -> raw dict. Run records expire on GitHub (one day here), so earlier ones are carried over
from the last published history.json, but only for repos that are still public right now."""
import datetime as dt
import http.client
import json
import re
import sys
import tempfile
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from . import github, labels, scorecard

RUN_FIELDS = {"id": int, "workflow": str, "number": int, "attempt": int, "day": str, "minutes": (int, float), "auto": bool,
              "event": str, "commit": str, "result": str, "label": (str, type(None))}
RESULTS = {"success", "failure", "cancelled", "skipped", "timed_out", "action_required", "neutral", "stale", "startup_failure"}
FAILED = {"failure", "timed_out", "startup_failure"}
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def day_of(ts, tz):
    return parse(ts).astimezone(ZoneInfo(tz)).date().isoformat()


def clean_run(r, cfg):
    """Accept a carried-over record only if it has exactly the expected shape."""
    if set(r) != set(RUN_FIELDS) or any(not isinstance(r[k], t) for k, t in RUN_FIELDS.items()):
        raise ValueError("history record has an unexpected shape")
    if not DAY.match(r["day"]) or r["result"] not in RESULTS or not re.fullmatch(r"[\w./ -]{1,120}", r["workflow"]) \
            or not re.fullmatch(r"\w{1,40}", r["event"]) or not re.fullmatch(r"[0-9a-f]{12}", r["commit"]):
        raise ValueError("history record has an unexpected value")
    if r["label"] is not None and r["label"] not in labels.allowed(cfg):
        r = {**r, "label": labels.OTHER}
    return r


def load_history(url, first_run):
    """Last published history. Missing is fine only on the first deploy; any other failure stops the run, because
    publishing without it would erase records GitHub has already deleted."""
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404 and first_run:
            return {"runs": {}}
        raise


def label_failure(client, base, run_id, cfg, read_log):
    try:
        jobs = client.get(f"{base}/actions/runs/{run_id}/jobs?per_page=100")["jobs"]
    except urllib.error.HTTPError as e:
        if e.code != 404:  # deleted between the listing and now
            raise
        return labels.OTHER
    bad = next((j for j in jobs if j["conclusion"] in FAILED), None)
    if not bad:
        return labels.OTHER
    step = next((s["name"] for s in bad.get("steps", []) if s["conclusion"] in FAILED), "")
    if read_log:
        try:
            got = labels.from_log(client.raw(f"{base}/actions/jobs/{bad['id']}/logs").decode("utf-8", "replace"), cfg)
            if got != labels.OTHER:
                return got
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404, 410):
                raise
    return labels.from_step(step, cfg)


def collect_runs(client, owner, name, cfg, known, budget):
    base = f"/repos/{owner}/{name}"
    runs = {r["id"]: r for r in known}
    for r in client.pages(f"{base}/actions/runs", key="workflow_runs"):
        if r["status"] != "completed" or day_of(r["created_at"], cfg["time_zone"]) < cfg["since"]:
            continue
        old = runs.get(r["id"])
        if old and old["attempt"] == r["run_attempt"]:
            continue
        label = None
        if r["conclusion"] in FAILED:
            label = label_failure(client, base, r["id"], cfg, budget["logs"] > 0)
            budget["logs"] -= 1
        minutes = (parse(r["updated_at"]) - parse(r["run_started_at"])).total_seconds() / 60
        runs[r["id"]] = {
            "id": r["id"], "workflow": re.sub(r"[^\w./ -]", "", r["path"].split("@")[0])[:120], "number": r["run_number"], "attempt": r["run_attempt"],
            "day": day_of(r["created_at"], cfg["time_zone"]), "minutes": round(max(minutes, 0), 1),
            "auto": r["event"] in ("schedule", "dynamic") or r["path"].startswith("dynamic/"),
            "event": r["event"], "commit": r["head_sha"][:12],
            "result": r["conclusion"] or "neutral", "label": label,
        }
        if old and old["result"] in FAILED:  # a passing re-run doesn't erase the failure that came first
            runs[r["id"]].update(result=old["result"], label=old["label"])
    return sorted(runs.values(), key=lambda r: r["id"])


def still_public(client, owner, name):
    try:
        github.require_public(client.get(f"/repos/{owner}/{name}"))
        return True
    except github.NotPublic:
        return False
    except urllib.error.HTTPError as e:
        if e.code != 404:  # a rate limit or outage is not evidence that the repo went private: stop, change nothing
            raise
        return False


def collect(client, owner, cfg, history, workdir, repos=None):
    """History is keyed by repo id, so a rename keeps its records and a new repo can't inherit an old one's name."""
    budget = {"logs": cfg["max_failed_logs_per_run"]}
    out, saved, tried, failed = [], {}, 0, 0
    repos = list(repos) if repos is not None else github.public_repos(client, owner)
    if not repos and history.get("runs"):
        raise RuntimeError("GitHub listed no public repos but there is saved history; stopping rather than erase it")
    for repo in repos:
        github.require_public(repo)
        name, key = repo["name"], str(repo["id"])
        if name in cfg["skip_repos"]:  # J's opt-out: its records go too
            continue
        known = [clean_run(r, cfg) for r in history.get("runs", {}).get(key, [])]
        if known:
            saved[key] = known  # kept for every repo that is public now, even if it is skipped below
        if (cfg["skip_forks"] and repo["fork"]) or repo["pushed_at"][:10] < cfg["since"]:
            continue
        tried += 1
        try:
            merged = [p for p in client.pages(f"/repos/{owner}/{name}/pulls?state=closed") if p["merged_at"]]
            got = {
                "name": name, "ci_read": True, "created_at": repo["created_at"],
                "commits": github.git_log(owner, name, cfg["since"], workdir),
                "opened": {str(p["number"]): p["created_at"] for p in merged},
                "prs": [scorecard.read_pr(p, day_of(p["merged_at"], cfg["time_zone"]), cfg) for p in merged if day_of(p["merged_at"], cfg["time_zone"]) >= cfg["scorecard"]["since"]],
                "runs": collect_runs(client, owner, name, cfg, known, budget),
            }
        except (github.RepoUnreadable, urllib.error.URLError, http.client.HTTPException, OSError):
            if repo["size"] == 0:  # GitHub reports 0 for hours on a new repo, so only a failed read shows it is really empty
                tried -= 1
                continue
            failed += 1
            if not still_public(client, owner, name):
                saved.pop(key, None)
            continue
        saved[key] = got["runs"]
        out.append(got)
    if failed > tried * cfg["limits"]["max_failed_repo_share"]:
        raise RuntimeError(f"{failed} of {tried} repos could not be read; keeping the page that is already up")
    print(f"collected {len(out)} repos, {failed} could not be read", file=sys.stderr)
    return {"owner": owner, "collected_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "unreadable": failed, "history": saved, "repos": out}


def history_of(raw):
    return {"runs": raw["history"]}


def scratch():
    return tempfile.TemporaryDirectory(prefix="pulse_")
