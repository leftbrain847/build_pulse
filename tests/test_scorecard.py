import json
from pathlib import Path

import pytest

from pulse import scorecard

CFG = json.loads((Path(__file__).resolve().parent.parent / "pulse.config.json").read_text())


def pr(no, line, day="2026-12-22", title="Add rain", bot=False):
    return scorecard.read_pr({"number": no, "title": title, "body": f"Why: secret_body\n\n{line}\n", "user": {"type": "Bot" if bot else "User"}}, day, CFG)


@pytest.mark.parametrize("line,tags", [
    ("Pulse: kind=fix | cause=spec_gap | caught_by=j | follows=#41", {"kind": "fix", "cause": "spec_gap", "caught_by": "j", "follows": "#41"}),
    ("`Pulse: kind=new | steering=one_shot | waited_on_j=setup:3h`", {"kind": "new", "steering": "one_shot", "waited_on_j": "setup:3h"}),
    ("Pulse: kind=new | cause=<script> | note=anything | follows=#x | waited_on_j=setup:9999h", {"kind": "new"}),
    ("Pulse: steering=one_shot", {}), ("no line", {}), ("Pulse: kind=security", {}),
])
def test_only_listed_values_are_read(line, tags):
    assert scorecard.read_tags("text\r\n" + line) == tags


def test_untagged_titles_and_all_bodies_stay_out():
    out = json.dumps(scorecard.build([{"name": "a", "prs": [pr(1, "", title="hidden_title"), pr(2, "Pulse: kind=new | steering=one_shot", title="x" * 500)]}], CFG))
    assert "hidden_title" not in out and "secret_body" not in out and "x" * 101 not in out


def test_weekly_numbers_and_the_prs_behind_them():
    prs = [pr(1, "Pulse: kind=new | steering=one_shot | waited_on_j=setup:3h"), pr(2, "Pulse: kind=rework | steering=redirected | cause=changed_mind | caught_by=j"),
           pr(3, "Pulse: kind=upkeep"), pr(4, "", bot=True), pr(5, ""), pr(6, "Pulse: kind=new | steering=one_shot", day="2026-12-29")]
    s = scorecard.build([{"name": "a", "prs": prs}], CFG)
    c = {x["tag"]: x for x in s["charts"]}
    assert (s["merged"], s["tagged"]) == (5, 4)
    assert [(p["week"], p["value"], len(p["prs"]), p["of"]) for p in c["steering=one_shot"]["points"]] == [("2026-12-21", 50, 1, 2), ("2026-12-28", 100, 1, 1)]
    assert [p["value"] for p in c["waited_on_j=setup"]["points"]] == [3]
    assert c["caught_by=ci"]["total"] == 0 and c["cause=changed_mind"]["total"] == 1
    assert [s["prs"][i]["no"] for i in c["steering=one_shot"]["points"][0]["prs"]] == [1]


def test_a_tag_added_to_the_file_gets_a_chart_and_counts_without_code_changes():
    tags = json.loads(json.dumps(scorecard.TAGS))
    tags["fields"]["size"] = {"ask": "How big?", "when": "every PR", "values": {"small": {"rating": "good", "blurb": "b", "better": "c"}}}
    line = "Pulse: kind=new | size=small"
    assert scorecard.read_tags(line) == {"kind": "new"} and scorecard.read_tags(line, tags) == {"kind": "new", "size": "small"}
    assert any(c["tag"] == "size=small" and c["rating"] == "good" for c in scorecard.build([], CFG, tags)["charts"])


def test_the_tag_file_is_complete():
    for name, f in scorecard.TAGS["fields"].items():
        assert name.isidentifier() and f["ask"] and f["when"]
        for value, v in f["values"].items():
            assert value.isidentifier() and v["rating"] in ("good", "bad", "neutral") and v["blurb"] and v["better"]


def test_deleted_accounts_and_empty_bodies_are_fine():
    p = scorecard.read_pr({"number": 1, "title": "t", "body": None, "user": None}, "2026-12-22", CFG)
    assert p["tags"] == {} and p["title"] is None and p["bot"] is False


def test_tag_text_is_plain_because_every_agent_and_the_public_page_read_it():
    import re
    for f in scorecard.TAGS["fields"].values():
        for text in [f["ask"], f["when"], *[t for v in f["values"].values() for t in (v["blurb"], v["better"])]]:
            assert len(text) <= 200 and not re.search(r"https?:|www\.|[`<>{}\[\]$\\]|\n", text), text
        for v in f["values"].values():
            assert set(v) <= {"rating", "blurb", "better", "measure"}
    assert not re.search(r"secur|vuln|exploit|leak|token|secret|password", json.dumps(list({k: list(f["values"]) for k, f in scorecard.TAGS["fields"].items()}.items())), re.I)
