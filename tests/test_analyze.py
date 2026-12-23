import json
from pathlib import Path

from pulse import github
from pulse.__main__ import render
from pulse.analyze import analyze

CFG = json.loads((Path(__file__).resolve().parent.parent / "pulse.config.json").read_text())


def commit(at, subject, files=("src/a.js",), author="me"):
    return {"sha": "a" * 40, "at": at, "author": author, "subject": subject, "files": list(files)}


def run(i, event="push", commit="0123456789ab", result="success", day="2026-12-01", number=None, label=None):
    return {"id": i, "workflow": "ci.yml", "number": number or i, "attempt": 1, "day": day, "minutes": 2, "auto": False, "event": event, "commit": commit, "result": result, "label": label}


def repo(name="game", commits=(), runs=()):
    return {"name": name, "ci_read": True, "created_at": "2026-12-01T15:00:00Z", "commits": list(commits), "opened": {}, "runs": list(runs)}


def go(*repos):
    return analyze({"owner": "me", "collected_at": "2026-12-22T20:00:00+00:00", "repos": list(repos)}, CFG)


def test_a_full_quiet_day_starts_a_new_session():
    r = go(repo(commits=[commit("2026-12-01T16:00:00Z", "One (#1)"), commit("2026-12-02T16:00:00Z", "Two (#2)"), commit("2026-12-04T16:00:00Z", "Three (#3)")]))["repos"][0]
    assert [(s["start"], s["end"], s["features"]) for s in r["sessions"]] == [("2026-12-01", "2026-12-02", 2), ("2026-12-04", "2026-12-04", 1)]


def test_long_pauses_are_not_active_time():
    r = go(repo(commits=[commit("2026-12-01T15:30:00Z", "One"), commit("2026-12-01T20:00:00Z", "Two"), commit("2026-12-01T20:30:00Z", "Three")]))["repos"][0]
    assert r["sessions"][0]["active_hours"] == 1.0


def test_a_fix_patches_the_latest_change_to_the_same_code_only():
    r = go(repo(commits=[commit("2026-12-01T16:00:00Z", "One (#1)"), commit("2026-12-01T17:00:00Z", "Two (#2)"), commit("2026-12-01T18:00:00Z", "Other (#3)", ["src/b.js"]),
                         commit("2026-12-02T16:00:00Z", "Fix jump (#4)")]))["repos"][0]
    assert r["patched_prs"] == [[2, 4]] and (r["held"], r["settled"]) == (1, 3)  # both changes to a.js were touched again; b.js was not


def test_shared_docs_and_late_fixes_do_not_count_as_rework():
    r = go(repo(commits=[commit("2026-12-01T16:00:00Z", "One (#1)", ["README.md"]), commit("2026-12-01T17:00:00Z", "Two (#2)"), commit("2026-12-01T18:00:00Z", "Fix typo (#3)", ["README.md"]),
                         commit("2026-12-10T16:00:00Z", "Fix old (#4)")]))["repos"][0]
    assert r["patched"] == 0


def test_football_words_are_not_fixes():
    r = go(repo(commits=[commit("2026-12-01T16:00:00Z", "A beaten move is a broken tackle"), commit("2026-12-01T16:10:00Z", "Compact score bug")]))["repos"][0]
    assert (r["features"], r["fixes"]) == (2, 0)


def test_sweeps_bots_and_nightly_refreshes_open_no_session():
    rs = [repo(f"r{i}", [commit("2026-12-01T16:00:00Z", "Build"), commit("2026-12-10T16:00:00Z", f"Shared rule (#{i})")]) for i in range(4)]
    rs[0]["commits"] += [commit("2026-12-15T16:00:00Z", "Bump x", author="dependabot[bot]"), commit("2026-12-18T16:00:00Z", "data: nightly refresh 2026-12-18")]
    assert all(len(r["sessions"]) == 1 for r in go(*rs)["repos"])


def test_same_commit_tested_twice_is_counted_once_as_waste():
    c = repo(commits=[commit("2026-12-01T16:00:00Z", "One")], runs=[run(1), run(2, "pull_request"), run(3, commit="b" * 12)])["runs"]
    ci = go(repo(commits=[commit("2026-12-01T16:00:00Z", "One")], runs=c))["repos"][0]["ci"]
    assert ci["duplicates"] == 1


def test_lost_records_are_counted_from_run_numbers():
    t = go(repo(commits=[commit("2026-12-01T16:00:00Z", "One")], runs=[run(1), run(2, number=40)]))["totals"]
    assert (t["runs_kept"], t["runs_ever"]) == (2, 40)


def test_merge_commits_use_the_pr_title():
    assert github.pr_subject("Merge pull request #7 from me/branch", "\nAdd rain\n") == "Add rain (#7)"
    assert github.pr_subject("Add rain (#7)", "") == "Add rain (#7)"


def test_no_clock_times_are_published_and_data_cannot_break_out_of_the_page():
    d = go(repo("game</script><b>", commits=[commit("2026-12-01T16:00:00Z", "One")]))
    assert "T16:" not in json.dumps(d)
    assert "game</script>" not in render(d)


def test_empty_account_still_builds():
    assert "__DATA__" not in render(go())


def test_republished_pages_are_upkeep_and_code_free_changes_are_not_judged():
    r = go(repo(commits=[commit("2026-12-01T16:00:00Z", "Live page", ["live/x.html"]), commit("2026-12-01T17:00:00Z", "Write the guide", ["docs/a.md"])]))["repos"][0]
    assert (r["upkeep"], r["features"], r["settled"]) == (1, 1, 0)


def test_unlabelled_failures_never_hide_or_deny_a_known_cause():
    runs = [run(i, commit=f"{i:012x}", result="failure", label="dependency_install" if i < 5 else "other") for i in range(1, 11)]
    f = go(repo(commits=[commit("2026-12-01T16:00:00Z", "One")], runs=runs))["findings"][0]
    assert f["title"] == "10 commits failed CI; 4 of 10 failed runs were dependency install"
