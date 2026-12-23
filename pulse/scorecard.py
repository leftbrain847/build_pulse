"""Scorecard: reads one fixed-format line from each merged PR and turns it into weekly habits.

    Pulse: kind=fix | cause=spec_gap | steering=clarified | waited_on_j=setup:3h | caught_by=ci | follows=#41

tags.json lists every tag with its rating and blurb, and only values listed there are kept. A tag added later also counts
in older PRs that already carry it. Nothing else from a PR body is ever read into the output, and a title
is kept only for a tagged PR."""
import datetime as dt
import json
import re
from pathlib import Path

TAGS = json.loads((Path(__file__).resolve().parent.parent / "tags.json").read_text())

LINE = re.compile(r"^\W*Pulse:\s*(.+?)\W*$", re.M)
WAIT = re.compile(r"^(\w+):([0-9]{1,3}(?:\.[0-9])?)h$")


def read_tags(body, tags_file=None):
    """The last Pulse line's valid tags, or {} when there is none or it has no valid kind."""
    lines = LINE.findall((body or "").replace("\r", ""))
    fields, tags = (tags_file or TAGS)["fields"], {}
    for part in (lines[-1].split("|") if lines else []):
        key, _, value = part.strip().partition("=")
        wait = WAIT.match(value) if key == "waited_on_j" else None
        if value in fields.get(key, {}).get("values", ()) or (wait and wait[1] in fields[key]["values"]):
            tags[key] = value
        elif key == "follows" and re.fullmatch(r"#[0-9]{1,6}", value):
            tags[key] = value
    return tags if "kind" in tags else {}


def read_pr(p, day, cfg):
    tags = read_tags(p.get("body"))
    title = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", p["title"])[:cfg["scorecard"]["max_title"]] if tags else None
    return {"no": p["number"], "day": day, "tags": tags, "title": title, "bot": (p.get("user") or {}).get("type") == "Bot"}


def week_of(day):
    d = dt.date.fromisoformat(day)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def word(tags, field):
    return tags.get(field, "").split(":")[0]


def hours(tags):
    m = WAIT.match(tags.get("waited_on_j", ""))
    return float(m[2]) if m else 0


def build(repos, cfg, tags_file=None):
    """One chart per tag in the file, whether or not any PR carries it yet."""
    every = [{**p, "repo": r["name"]} for r in repos for p in r.get("prs", []) if not p["bot"]]
    prs = sorted((p for p in every if p["tags"]), key=lambda p: (p["day"], p["repo"], p["no"]))
    weeks = sorted({week_of(p["day"]) for p in prs})
    charts = []
    for field, f in (tags_file or TAGS)["fields"].items():
        for value, v in f["values"].items():
            points = []
            for w in weeks:
                pool = [i for i, p in enumerate(prs) if week_of(p["day"]) == w and field in p["tags"]]
                hit = [i for i in pool if word(prs[i]["tags"], field) == value]
                if pool:
                    amount = round(sum(hours(prs[i]["tags"]) for i in hit), 1) if v.get("measure") == "hours" else round(100 * len(hit) / len(pool))
                    points.append({"week": w, "value": amount, "of": len(pool), "prs": hit})
            charts.append({"tag": f"{field}={value}", "field": field, "when": f["when"], "rating": v["rating"], "blurb": v["blurb"], "better": v["better"],
                           "unit": "h" if v.get("measure") == "hours" else "%", "points": points, "total": sum(len(p["prs"]) for p in points)})
    return {"since": cfg["scorecard"]["since"], "merged": len(every), "tagged": len(prs), "charts": charts,
            "prs": [{"repo": p["repo"], "no": p["no"], "title": p["title"], "tags": p["tags"]} for p in prs]}
