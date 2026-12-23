"""python -m pulse collect | build. See README for the environment variables."""
import json
import os
import re
import sys
from pathlib import Path

from . import analyze, collect, github

ROOT = Path(__file__).resolve().parent.parent


def config():
    return json.loads((ROOT / "pulse.config.json").read_text())


def render(data):
    # "<" can't appear inside the JSON, so nothing in the data can close the script tag.
    blob = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    return (ROOT / "pulse" / "page.html").read_text().replace("__DATA__", blob)


def ever_deployed(client, owner, name):
    """A deployment record exists even when the deploy failed, so look for one that worked."""
    base = f"/repos/{owner}/{name}/deployments"
    return any(s["state"] in ("success", "inactive")
               for d in client.pages(f"{base}?environment=github-pages") for s in client.get(f"{base}/{d['id']}/statuses?per_page=100"))


def do_collect(raw_path):
    owner, name = os.environ["GITHUB_REPOSITORY"].split("/")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", owner):
        raise ValueError("unexpected owner name")
    client = github.Client(os.environ.get("GITHUB_TOKEN"))
    cfg, history = config(), {"runs": {}}
    if cfg["publish"]["history"]:
        history = collect.load_history(f"https://{owner.lower()}.github.io/{name}/history.json", first_run=not ever_deployed(client, owner, name))
    with collect.scratch() as work:
        raw = collect.collect(client, owner, cfg, history, work)
    Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
    Path(raw_path).write_text(json.dumps(raw))


def do_build(raw_path, out):
    raw = json.loads(Path(raw_path).read_text())
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = config()
    full = analyze.analyze(raw, cfg)
    data = full if cfg["publish"]["per_repo_failures"] else analyze.public_view(full)
    (out / "index.html").write_text(render(data))
    (out / "data.json").write_text(json.dumps(data, indent=1))
    if cfg["publish"]["history"]:
        (out / "history.json").write_text(json.dumps(collect.history_of(raw)))
    # The full page, for the owner only: it stays beside the raw data, which is ignored by git and never uploaded.
    Path(raw_path).with_name("private.html").write_text(render(full))
    t = data["totals"]
    print(f"built: {t['repos']} repos, {t['sessions']} sessions, {t['runs_kept']} run records")


if __name__ == "__main__":
    {"collect": lambda: do_collect("raw/raw.json"), "build": lambda: do_build("raw/raw.json", "site")}[sys.argv[1]]()
