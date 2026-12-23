"""The promise that matters most: nothing that isn't public can get in, and failure stops the run."""
import http.client
import json
import re
import subprocess
from pathlib import Path
from urllib.error import HTTPError

import pytest

from pulse import collect, github, labels

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "pulse.config.json").read_text())
PUBLIC = {"id": 11, "name": "good", "private": False, "visibility": "public", "fork": False, "size": 5, "pushed_at": "2026-12-20T00:00:00Z", "created_at": "2026-12-01T00:00:00Z"}
RUN = {"id": 1, "workflow": ".github/workflows/ci.yml", "number": 1, "attempt": 1, "day": "2026-12-02", "minutes": 1.0, "auto": False,
       "event": "push", "commit": "0123456789ab", "result": "success", "label": None}


class Fake:
    def __init__(self, repos=(), runs=(), jobs=None, log=b""):
        self.repos, self.runs, self.jobs, self.log = list(repos), list(runs), jobs, log

    def pages(self, path, key=None, **_):
        if path.startswith("/users/"):
            return iter(self.repos)
        return iter(self.runs if key else [])

    def get(self, path):
        return {"jobs": self.jobs}

    def raw(self, path):
        if isinstance(self.log, Exception):
            raise self.log
        return self.log


@pytest.mark.parametrize("bad", [{"private": True}, {"visibility": "private"}, {"visibility": "internal"}, {"private": None}, {"visibility": None}])
def test_a_repo_that_is_not_plainly_public_stops_the_run(bad):
    with pytest.raises(github.NotPublic) as e:
        github.public_repos(Fake([PUBLIC, {**PUBLIC, "name": "secret_name", **bad}]), "me")
    assert "secret_name" not in str(e.value)


def test_missing_visibility_is_not_public():
    with pytest.raises(github.NotPublic):
        github.require_public({"name": "x"})


def test_collect_checks_again_even_when_handed_a_list(tmp_path):
    with pytest.raises(github.NotPublic):
        collect.collect(Fake(), "me", CFG, {}, tmp_path, repos=[{**PUBLIC, "private": True}])


def test_history_of_a_repo_that_went_private_is_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(github, "git_log", lambda *a: [])
    raw = collect.collect(Fake([PUBLIC]), "me", CFG, {"runs": {"11": [RUN], "99": [RUN]}}, tmp_path)
    assert collect.history_of(raw) == {"runs": {"11": [RUN]}}


@pytest.mark.parametrize("change", [{"size": 0}, {"name": "renamed"}, {"pushed_at": "2026-01-01T00:00:00Z"}])
def test_history_survives_a_skipped_or_renamed_repo(change, tmp_path, monkeypatch):
    monkeypatch.setattr(github, "git_log", lambda *a: [])
    raw = collect.collect(Fake([{**PUBLIC, **change}]), "me", CFG, {"runs": {"11": [RUN]}}, tmp_path)
    assert collect.history_of(raw) == {"runs": {"11": [RUN]}}


def flaky(monkeypatch, answer):
    """Five good repos, one that git can't read; answer is what GitHub then says about it."""
    def log(owner, name, *a):
        if name == "bad":
            raise github.RepoUnreadable("git could not read a repo")
        return []
    monkeypatch.setattr(github, "git_log", log)
    fake = Fake([{**PUBLIC, "id": i, "name": f"r{i}"} for i in range(5)] + [{**PUBLIC, "name": "bad"}])

    def get(path):
        if isinstance(answer, Exception):
            raise answer
        return answer
    fake.get = get
    return fake


def test_one_unreadable_repo_keeps_its_history_and_the_rest_go_on(tmp_path, monkeypatch):
    raw = collect.collect(flaky(monkeypatch, PUBLIC), "me", CFG, {"runs": {"11": [RUN]}}, tmp_path)
    assert len(raw["repos"]) == 5 and raw["unreadable"] == 1 and raw["history"]["11"] == [RUN]


@pytest.mark.parametrize("answer", [HTTPError("u", 404, "x", {}, None), {**PUBLIC, "private": True}])
def test_a_repo_that_goes_private_mid_run_loses_its_history_and_is_not_named(answer, tmp_path, monkeypatch, capfd):
    raw = collect.collect(flaky(monkeypatch, answer), "me", CFG, {"runs": {"11": [RUN]}}, tmp_path)
    assert "11" not in raw["history"]
    assert "bad" not in "".join(capfd.readouterr())


def test_an_empty_listing_never_erases_history(tmp_path):
    with pytest.raises(RuntimeError):
        collect.collect(Fake([]), "me", CFG, {"runs": {"11": [RUN]}}, tmp_path)
    assert collect.collect(Fake([]), "me", CFG, {"runs": {}}, tmp_path)["repos"] == []


def test_opting_a_repo_out_removes_its_records(tmp_path):
    cfg = {**CFG, "skip_repos": ["good"]}
    assert collect.collect(Fake([PUBLIC]), "me", cfg, {"runs": {"11": [RUN]}}, tmp_path)["history"] == {}


def test_a_rate_limit_stops_the_run_instead_of_dropping_history(tmp_path, monkeypatch):
    with pytest.raises(HTTPError):
        collect.collect(flaky(monkeypatch, HTTPError("u", 403, "x", {}, None)), "me", CFG, {"runs": {"11": [RUN]}}, tmp_path)


def test_git_command_is_anonymous_and_its_errors_name_nothing(monkeypatch, tmp_path):
    seen = []

    def fake_run(cmd, **k):
        seen.append((cmd, k["env"]))
        raise subprocess.CalledProcessError(128, cmd)
    monkeypatch.setenv("GITHUB_TOKEN", "leaked-value-123")
    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(github.RepoUnreadable) as e:
        github.git_log("me", "secret_name", "2026-11-01", str(tmp_path))
    cmd, env = seen[0]
    assert cmd == ["git", "-c", "credential.helper=", "clone", "-q", "--bare", "--filter=blob:none", "--single-branch",
                   "https://github.com/me/secret_name.git", f"{tmp_path}/secret_name.git"]
    assert "leaked-value-123" not in " ".join([*cmd, *env.values()])
    # What Python prints after our own source lines: this message only, with the git command suppressed.
    assert "secret_name" not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


def test_a_failed_first_deploy_still_counts_as_first():
    from pulse.__main__ import ever_deployed

    class Deploys:
        def __init__(self, *states):
            self.states = states

        def pages(self, path):
            return iter([{"id": i} for i in range(len(self.states))])

        def get(self, path):
            return [{"state": self.states[int(path.split("/")[-2])]}]
    assert not ever_deployed(Deploys(), "me", "p") and not ever_deployed(Deploys("failure", "error"), "me", "p")
    assert ever_deployed(Deploys("failure", "success"), "me", "p") and ever_deployed(Deploys("inactive"), "me", "p")


def test_git_runs_without_any_credentials(monkeypatch):
    for k in ("GITHUB_TOKEN", "GH_TOKEN", "MY_SECRET"):
        monkeypatch.setenv(k, "x")
    env = github.git_env()
    assert not {"GITHUB_TOKEN", "GH_TOKEN", "MY_SECRET"} & set(env) and env["GIT_TERMINAL_PROMPT"] == "0"


def test_token_is_not_sent_to_the_log_storage_host():
    import urllib.request
    req = urllib.request.Request("https://api.github.com/x")
    req.add_unredirected_header("Authorization", "Bearer t")
    new = github._NoAuthOnRedirect().redirect_request(req, None, 302, "Found", {}, "https://storage.example/y")
    assert not new.has_header("Authorization")


def test_lost_history_stops_the_run(monkeypatch):
    def gone(*a, **k):
        raise HTTPError("u", 404, "x", {}, None)
    monkeypatch.setattr("urllib.request.urlopen", gone)
    assert collect.load_history("https://x", first_run=True) == {"runs": {}}
    with pytest.raises(HTTPError):
        collect.load_history("https://x", first_run=False)


@pytest.mark.parametrize("change", [{"extra": 1}, {"day": "<b>"}, {"result": "hacked"}, {"commit": "zz"}, {"id": "1"}, {"workflow": "<script>"}])
def test_odd_history_records_are_refused(change):
    with pytest.raises(ValueError):
        collect.clean_run({**RUN, **change}, CFG)


SECRET = "leaked-value-123"
API_RUN = {"id": 9, "status": "completed", "conclusion": "failure", "created_at": "2026-12-20T12:00:00Z", "run_started_at": "2026-12-20T12:00:00Z",
           "updated_at": "2026-12-20T12:03:00Z", "run_attempt": 1, "run_number": 4, "path": ".github/workflows/ci.yml", "event": "push", "head_sha": "a" * 40}
JOBS = [{"id": 1, "conclusion": "failure", "steps": [{"name": f"Weird {SECRET}", "conclusion": "failure"}]}]


@pytest.mark.parametrize("log", [f"2026-12-20T12:00:00Z boom {SECRET}\n2026-12-20T12:00:01Z ##[error]{SECRET}".encode(), HTTPError("u", 403, "x", {}, None)])
def test_only_a_label_survives_from_a_log_or_step_name(log):
    out = collect.collect_runs(Fake(runs=[API_RUN], jobs=JOBS, log=log), "me", "good", CFG, [], {"logs": 5})
    assert out[0]["label"] == "other" and SECRET not in json.dumps(out)
    assert set(out[0]) == set(collect.RUN_FIELDS)


@pytest.mark.parametrize("text,label", [("x\nAssertionError: no", "test_failure"), ("npm error code E500", "dependency_install"), ("AssertionError: no\nnpm error Lifecycle script failed", "test_failure"),
                                        ("ok respects timeout option\nnot ok 2 jump", "test_failure"), ("added wrangler 4\nnpm error Cannot read properties of null", "dependency_install"), ("nothing known", "other")])
def test_labels(text, label):
    log = "\n".join(f"2026-12-20T12:00:00Z {l}" for l in [*text.split("\n"), "##[error]Process completed with exit code 1."])
    assert labels.from_log(log, CFG) == label


def test_workflow_holds_no_stored_secret_and_the_collector_cannot_write():
    text = (ROOT / ".github/workflows/refresh.yml").read_text()
    assert "secrets." not in text and "pull_request" not in text.split("jobs:")[0]
    assert "write" not in text.split("  deploy:")[0]
    assert all(re.search(r"@[0-9a-f]{40}\b", l) for l in text.splitlines() if "uses:" in l)


def test_a_passing_rerun_does_not_erase_the_failure():
    old = {**RUN, "id": 9, "result": "failure", "label": "deploy"}
    out = collect.collect_runs(Fake(runs=[{**API_RUN, "conclusion": "success", "run_attempt": 2}]), "me", "good", CFG, [old], {"logs": 5})
    assert (out[0]["result"], out[0]["label"], out[0]["attempt"]) == ("failure", "deploy", 2)


def keys(x):
    if isinstance(x, dict):
        return set(x) | {k for v in x.values() for k in keys(v)}
    return {k for v in x for k in keys(v)} if isinstance(x, list) else set()


def test_end_to_end_nothing_but_counts_reaches_the_published_files(tmp_path, monkeypatch, capfd):
    """Plant a marker in every field GitHub gives us, run the real commands, and look in every file and the log."""
    from pulse import __main__ as cli
    marks = ["mk_title", "mk_body", "mk_author", "mk_path", "mk_log", "mk_step", "mk_job", "mk_token", "mk_branch", "mk_actor", "mk_desc", ":13:"]
    commits = [{"sha": "c" * 40, "at": f"2026-12-0{d}T17:13:13Z", "author": "mk_author", "subject": f"mk_title {w} (#{d})", "files": ["mk_path.js"]} for d, w in ((1, "add"), (2, "fix"))]
    repos = [{**PUBLIC, "id": i, "name": f"repo{i}", "description": "mk_desc"} for i in (1, 2)]
    bad = {**API_RUN, "created_at": "2026-12-01T17:13:13Z", "head_branch": "mk_branch", "actor": {"login": "mk_actor"}}

    class Api(Fake):
        def __init__(self, token):
            super().__init__(repos, [bad], [{"id": 1, "name": "mk_job", "conclusion": "failure", "steps": [{"name": "mk_step", "conclusion": "failure"}]}], b"mk_log\n##[error]mk_log")

        def pages(self, path, key=None, **_):
            if "/pulls" in path:
                return iter([{"number": 1, "created_at": "2026-12-01T16:13:13Z", "merged_at": "2026-12-22T17:13:13Z", "title": "mk_title", "body": "mk_body", "user": {"type": "User", "login": "mk_actor"}}])
            return iter([]) if "/deployments" in path else super().pages(path, key)
    monkeypatch.setenv("GITHUB_REPOSITORY", "me/build_pulse")
    monkeypatch.setenv("GITHUB_TOKEN", "mk_token")
    monkeypatch.setattr(github, "Client", Api)
    monkeypatch.setattr(github, "git_log", lambda *a: commits)
    monkeypatch.setattr(collect, "load_history", lambda *a, **k: {"runs": {}})
    cli.do_collect(tmp_path / "raw.json")
    cli.do_build(tmp_path / "raw.json", tmp_path / "site")
    log = "".join(capfd.readouterr())
    files = {p.name: p.read_text() for p in (tmp_path / "site").iterdir()}
    assert set(files) == {"index.html", "data.json"}
    for where, text in {**files, "log": log}.items():
        assert not [m for m in marks if m in text], where
    assert not re.search(r"repo\d", log)
    assert not re.search(r"\d\d:\d\d", files["data.json"])
    published = json.loads(files["data.json"])
    assert published["totals"]["failed"] == 2 and published["findings"] == []
    assert all(keys(r) == {"name", "created", "new", "changes", "sessions", "n", "start", "end", "days", "active_hours"} for r in published["repos"])
    assert set(published) == {"owner", "as_of", "since", "ci_note", "unreadable", "public", "findings", "totals", "repos", "scorecard"}
    assert published["scorecard"]["merged"] == 2 and published["scorecard"]["prs"] == []
    assert keys(published["totals"]) == {"repos", "sessions", "features", "fixes", "runs", "failed", "runs_kept", "runs_ever", "first", "later", "new_builds",
                                         "one_session_builds", "first_session_hours", "labels", "other", "fix_share"}


def test_real_client_retries_outages_but_not_refusals():
    import io
    client = github.Client("t")
    client.waits = (0, 0)
    answers = []

    class Opener:
        def open(self, req, timeout):
            assert req.get_header("Authorization") == "Bearer t" and req.full_url.startswith("https://api.github.com/")
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return io.BytesIO(a)
    client.opener = Opener()
    answers[:] = [HTTPError("u", 502, "x", {}, None), http.client.IncompleteRead(b""), b"[1]"]
    assert list(client.pages("/x")) == [1]
    answers[:] = [HTTPError("u", 404, "x", {}, None), b"[]"]
    with pytest.raises(HTTPError):
        client.get("/x")
    assert len(answers) == 1


def test_a_new_repo_that_still_reports_size_zero_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(github, "git_log", lambda *a: [])
    assert len(collect.collect(Fake([{**PUBLIC, "size": 0}]), "me", CFG, {}, tmp_path)["repos"]) == 1

    def empty(*a):
        raise github.RepoUnreadable("x")
    monkeypatch.setattr(github, "git_log", empty)
    fake = Fake([{**PUBLIC, "size": 0}])
    fake.get = lambda path: PUBLIC
    raw = collect.collect(fake, "me", CFG, {"runs": {"11": [RUN]}}, tmp_path)
    assert raw["repos"] == [] and raw["unreadable"] == 0 and raw["history"] == {"11": [RUN]}
