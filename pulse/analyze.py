"""Analyze: raw dict -> the numbers on the page. Pure functions, no network.

Vocabulary
  session   a stretch of active days on one repo, ended by a full quiet day
  change    one commit on main (these repos squash-merge, so usually one PR)
  fix       a change whose title says it repairs something
  upkeep    bots, shared-rule sweeps across many repos, housekeeping titles
  patched   a feature change that a later fix, touching one of the same code files, repaired within the window
  held      a code change older than the window whose files no fix touched within that window
"""
import datetime as dt
import re
from collections import Counter, defaultdict
from statistics import median

from . import scorecard
from .collect import FAILED, day_of, parse

TRY = {
    "other": "Open the next failure within a day, while its log exists, and add a label for it in pulse.config.json.",
    "dependency_install": "Check whether the installs fail on one package or on the registry, then pin or cache it.",
    "network": "Find the outside call and give it a retry, or a saved copy for tests.",
    "timeout": "Find the slowest step and split it or trim it.",
}
PR_NUM = re.compile(r"\(#(\d+)\)\s*$")


def word_re(words):
    return re.compile(r"(?<![\w-])(" + "|".join(re.escape(w) for w in words) + r")(?![\w-])", re.I)


def title_key(subject):
    return PR_NUM.sub("", subject).strip().lower()


def swept_titles(repos, cfg):
    seen = defaultdict(set)
    for r in repos:
        for c in r["commits"]:
            seen[title_key(c["subject"])].add(r["name"])
    return {t for t, names in seen.items() if len(names) >= cfg["sweep_min_repos"] and t != "initial commit"}


def code_files(files, cfg):
    return {f for f in files if not any(f.startswith(p) or f"/{p}" in f for p in cfg["ignore_paths"]) and not f.endswith(tuple(cfg["ignore_suffixes"]))}


def changes(repo, cfg, swept):
    fix, upkeep = word_re(cfg["fix_words"]), word_re(cfg["upkeep_words"])
    out = []
    for c in sorted(repo["commits"], key=lambda c: parse(c["at"])):
        title = title_key(c["subject"])
        if title == "initial commit":
            continue
        republish = c["files"] and all(f.startswith(tuple(cfg["publish_only_paths"])) for f in c["files"])
        kind = "upkeep" if republish or title in swept or "[bot]" in c["author"] or upkeep.search(title) else "fix" if fix.search(title) else "feature"
        num = PR_NUM.search(c["subject"])
        out.append({"at": parse(c["at"]), "day": day_of(c["at"], cfg["time_zone"]), "kind": kind, "pr": int(num[1]) if num else None,
                    "opened": parse(repo["opened"][num[1]]) if num and num[1] in repo["opened"] else None,
                    "files": code_files(c["files"], cfg), "patched_by": None, "refixed": False})
    return out


def mark_patched(ch, cfg):
    window = dt.timedelta(days=cfg["rework_window_days"])
    for i, c in enumerate(ch):
        if c["kind"] != "fix":
            continue
        near = [p for p in ch[:i] if c["at"] - p["at"] <= window and p["kind"] == "feature" and p["files"] & c["files"]]
        for p in near:
            p["refixed"] = True
        if near:
            near[-1]["patched_by"] = near[-1]["patched_by"] or c["pr"] or True
    return ch


def split_sessions(ch, cfg):
    """Group non-upkeep changes into sessions by active day."""
    groups = []
    for c in (c for c in ch if c["kind"] != "upkeep"):
        d = dt.date.fromisoformat(c["day"])
        if groups and (d - dt.date.fromisoformat(groups[-1][-1]["day"])).days <= cfg["quiet_days_end_session"]:
            groups[-1].append(c)
        else:
            groups.append([c])
    return groups


def active_hours(points, gap_minutes):
    """Time between consecutive events, ignoring gaps longer than the idle limit."""
    pts = sorted(points)
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(pts, pts[1:])]
    return round(sum(g for g in gaps if g <= gap_minutes) / 60, 1)


def expected_runs(runs):
    """Run numbers only go up, so the highest one says how many runs a workflow has ever had."""
    top = defaultdict(int)
    for r in runs:
        top[r["workflow"]] = max(top[r["workflow"]], r["number"])
    return sum(top.values())


def ratio(a, b):
    return round(a / b, 3) if b else None


def tally(ch, now, cfg):
    feats = [c for c in ch if c["kind"] == "feature"]
    fixes = [c for c in ch if c["kind"] == "fix"]
    settled = [c for c in feats if c["files"] and now - c["at"] > dt.timedelta(days=cfg["rework_window_days"])]
    held = [c for c in settled if not c["refixed"]]
    return {"features": len(feats), "fixes": len(fixes), "fix_share": ratio(len(fixes), len(feats) + len(fixes)),
            "patched": sum(1 for c in feats if c["patched_by"]), "settled": len(settled), "held": len(held), "held_rate": ratio(len(held), len(settled))}


def run_stats(runs):
    mine = [r for r in runs if not r["auto"]]
    failed = [r for r in mine if r["result"] in FAILED]
    # The same workflow on the same commit, started once by push and once by pull_request, is one test paid for twice.
    once = {(r["workflow"], r["commit"]) for r in mine if r["event"] in ("push", "pull_request")}
    twice = sum(1 for r in mine if r["event"] in ("push", "pull_request")) - len(once)
    return {"runs": len(mine), "duplicates": twice, "failed_commits": len({(r["workflow"], r["commit"]) for r in failed}), "failed": len(failed), "minutes": round(sum(r["minutes"] for r in mine)), "failed_minutes": round(sum(r["minutes"] for r in failed)),
            "labels": dict(Counter(r["label"] or "other" for r in failed).most_common())}


def analyze_repo(repo, cfg, now, swept):
    ch = mark_patched(changes(repo, cfg, swept), cfg)
    sessions = []
    for i, g in enumerate(split_sessions(ch, cfg)):
        first, last = g[0]["day"], g[-1]["day"]
        points = [p for c in g for p in (c["at"], c["opened"]) if p]
        born = parse(repo["created_at"])
        if i == 0 and day_of(repo["created_at"], cfg["time_zone"]) == first:
            points.append(born)
        runs = [r for r in repo["runs"] if first <= r["day"] <= last]
        s = {"n": i + 1, "start": first, "end": last, "days": len({c["day"] for c in g}), "active_hours": active_hours(points, cfg["idle_gap_minutes"]) if repo["ci_read"] else None,
             **tally(g, now, cfg), "ci": run_stats(runs)}
        sessions.append(s)
    exp = expected_runs(repo["runs"])
    return {"name": repo["name"], "created": day_of(repo["created_at"], cfg["time_zone"]), "new": repo["created_at"][:10] >= cfg["since"], "ci_read": repo["ci_read"],
            "sessions": sessions, **tally(ch, now, cfg), "upkeep": sum(1 for c in ch if c["kind"] == "upkeep"), "ci": run_stats(repo["runs"]),
            "runs_kept": len(repo["runs"]), "runs_ever": exp, "coverage": ratio(len(repo["runs"]), exp),
            "patched_prs": [[c["pr"], c["patched_by"]] for c in ch if c["pr"] and isinstance(c["patched_by"], int) and c["patched_by"] is not True]}


def pool(sessions):
    f, x = sum(s["features"] for s in sessions), sum(s["fixes"] for s in sessions)
    return {"sessions": len(sessions), "features": f, "fixes": x, "fix_share": ratio(x, f + x)}


def findings(repos, totals, cfg):
    """Plain-English: problems shared by many repos first, then by count. Each says what was seen and one thing to try; none is shown on thin data."""
    L, out = cfg["limits"], []
    for r in repos:
        n = r["features"] + r["fixes"]
        if n >= L["min_settled_prs"] and r["fixes"] >= 3 and r["fix_share"] >= 0.25:
            out.append((r["fixes"], {"repo": r["name"], "title": f"{r['fixes']} of {n} changes were fixes",
                                    "try": "Before the next session here, list the last few fixes and add one test that would have caught them."}))
        if r["ci"]["failed_commits"] >= 3 and r["ci"]["runs"] >= L["min_runs"]:
            known = {k: v for k, v in r["ci"]["labels"].items() if k != "other"}
            label = max(known, key=known.get) if known else "other"
            thin = f" Only {r['coverage']:.0%} of its runs were still on record." if r["coverage"] < L["low_coverage"] else ""
            out.append((r["ci"]["failed_commits"], {"repo": r["name"], "title": f"{r['ci']['failed_commits']} commits failed CI" + (f"; {known[label]} of {r['ci']['failed']} failed runs were {label.replace('_', ' ')}" if known else ", cause unknown"),
                                                  "try": TRY.get(label, "Have agents run the same check locally before they push.") + thin}))
    if totals["duplicates"] >= L["min_runs"] and totals["duplicate_rate"] >= 0.1:
        out.append((900, {"repo": None, "title": f"{totals['duplicates']} of {totals['runs']} CI runs were second runs of the same commit",
                          "try": "Run CI on pull requests and on pushes to main only. A workflow set to plain push plus pull_request runs twice on every PR commit."}))
    a, b = totals["first"], totals["later"]
    if min(a["features"] + a["fixes"], b["features"] + b["fixes"]) >= L["min_settled_prs"] and b["fix_share"] - a["fix_share"] >= 0.05:
        out.append((1000, {"repo": None, "title": f"Coming back costs more: {b['fix_share']:.0%} of changes are fixes, against {a['fix_share']:.0%} in first sessions",
                           "try": "Start a return session with a short stabilise pass, then build."}))
    return [f for _, f in sorted(out, key=lambda t: -t[0])][:L["max_findings"]]


def analyze(raw, cfg):
    now = parse(raw["collected_at"])
    swept = swept_titles(raw["repos"], cfg)
    repos = [analyze_repo(r, cfg, now, swept) for r in raw["repos"]]
    repos = sorted((r for r in repos if r["sessions"]), key=lambda r: (-len(r["sessions"]), -(r["features"] + r["fixes"])))
    firsts, laters = [r["sessions"][0] for r in repos], [s for r in repos for s in r["sessions"][1:]]
    new = [r for r in repos if r["new"]]
    timed = [r["sessions"][0]["active_hours"] for r in new if r["ci_read"]]
    labels = Counter()
    for r in repos:
        labels.update(r["ci"]["labels"])
    kept, ever = sum(r["runs_kept"] for r in repos), sum(r["runs_ever"] for r in repos)
    t = {"repos": len(repos), "sessions": len(firsts) + len(laters), "features": sum(r["features"] for r in repos), "fixes": sum(r["fixes"] for r in repos),
         "settled": sum(r["settled"] for r in repos), "held": sum(r["held"] for r in repos), "runs": sum(r["ci"]["runs"] for r in repos),
         "failed": sum(r["ci"]["failed"] for r in repos), "failed_commits": sum(r["ci"]["failed_commits"] for r in repos), "duplicates": sum(r["ci"]["duplicates"] for r in repos), "minutes": sum(r["ci"]["minutes"] for r in repos), "runs_kept": kept, "runs_ever": ever,
         "first": pool(firsts), "later": pool(laters), "new_builds": len(new), "one_session_builds": sum(1 for r in repos if r["new"] and len(r["sessions"]) == 1),
         "first_session_hours": round(median(timed), 1) if len(timed) >= cfg["limits"]["min_timed_builds"] else None, "ci_repos": sum(1 for r in repos if r["ci_read"]),
         "labels": dict(labels.most_common())}
    t["duplicate_rate"] = ratio(t["duplicates"], t["runs"])
    t["held_rate"], t["fail_rate"], t["coverage"] = ratio(t["held"], t["settled"]), ratio(t["failed"], t["runs"]), ratio(kept, ever)
    return {"owner": raw["owner"], "as_of": day_of(raw["collected_at"], cfg["time_zone"]), "since": cfg["since"], "window_days": cfg["rework_window_days"],
            "low_coverage": cfg["limits"]["low_coverage"], "ci_note": raw.get("ci_note"), "unreadable": raw.get("unreadable", 0), "totals": t, "findings": findings(repos, t, cfg), "repos": repos, "scorecard": scorecard.build(raw["repos"], cfg) if cfg["publish"]["scorecard"] else None}


PUBLIC_TOTALS = ("repos", "sessions", "features", "fixes", "runs", "failed", "runs_kept", "runs_ever", "first", "later", "new_builds", "one_session_builds",
                 "first_session_hours", "labels")
PUBLIC_REPO = ("name", "created", "new")
PUBLIC_SESSION = ("n", "start", "end", "days", "active_hours")


def public_view(d):
    """What anyone may see: activity by repo, and failures only as totals across all of them. Built from allowlists,
    so a new field stays private until someone adds it here. Which repo is shakiest is for the owner."""
    pick = lambda src, names: {k: src[k] for k in names}
    return {**pick(d, ("owner", "as_of", "since", "ci_note", "unreadable", "scorecard")), "public": True, "findings": [], "totals": pick(d["totals"], PUBLIC_TOTALS),
            "repos": [{**pick(r, PUBLIC_REPO), "changes": r["features"] + r["fixes"],
                       "sessions": [{**pick(s, PUBLIC_SESSION), "changes": s["features"] + s["fixes"]} for s in r["sessions"]]} for r in d["repos"]]}
