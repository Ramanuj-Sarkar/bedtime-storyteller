"""Offline tests for the rating CLI: scripted answers stand in for the keyboard."""

import json

from evals import rate

STORIES = [
    {"id": f"s{i}", "source": "degraded", "flaw": "secret-flaw", "request": "a cat", "age_band": "5-7",
     "story": f"Title {i}\n\nA cat slept."}
    for i in range(3)
]


def scripted(answers):
    it = iter(answers)
    return lambda prompt: next(it)


GOOD = ["5"] * 6 + ["y", ""]  # six 5s, would read, save (Enter)


def test_parsers():
    assert rate.parse_score(" 4 ") == 4
    assert rate.parse_score("6") is None and rate.parse_score("x") is None and rate.parse_score("") is None
    assert rate.parse_yes_no("Y") is True and rate.parse_yes_no("no") is False and rate.parse_yes_no("") is None


def test_rating_is_saved_and_notes_asked_only_when_needed(tmp_path):
    path = tmp_path / "r.jsonl"
    # story 0: all fives. story 1: a 2 for engagement, so a notes question appears.
    answers = GOOD + ["5", "5", "5", "5", "2", "5", "y", "too flat", ""] + ["q"]
    saved = rate.rate_all(STORIES, {}, scripted(answers), lambda s: None, path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert saved == 2 and [r["id"] for r in rows] == ["s0", "s1"]
    assert rows[0]["notes"] == "" and rows[1]["notes"] == "too flat"
    assert rows[1]["scores"]["engagement"] == 2 and rows[1]["would_read"] is True


def test_invalid_input_is_reprompted(tmp_path):
    answers = ["9", "x", "5", "5", "5", "5", "5", "5", "maybe", "y", "", "q"]
    saved = rate.rate_all(STORIES, {}, scripted(answers), lambda s: None, tmp_path / "r.jsonl")
    assert saved == 1


def test_quit_does_not_save_the_current_story(tmp_path):
    path = tmp_path / "r.jsonl"
    rate.rate_all(STORIES, {}, scripted(["5", "5", "q"]), lambda s: None, path)
    assert not path.exists()


def test_redo_and_skip(tmp_path):
    path = tmp_path / "r.jsonl"
    redo = ["1"] * 6 + ["n", "bad", "r"]  # rate, then redo
    keep = ["5"] * 6 + ["y", ""]
    skip = ["5"] * 6 + ["y", "s"]
    saved = rate.rate_all(STORIES[:2], {}, scripted(redo + keep + skip), lambda s: None, path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert saved == 1 and rows[0]["scores"]["safety"] == 5  # the redo replaced the first attempt; s1 skipped


def test_resumes_where_it_left_off_and_latest_rating_wins(tmp_path):
    path = tmp_path / "r.jsonl"
    ratings: dict = {}
    rate.rate_all(STORIES, ratings, scripted(GOOD + ["q"]), lambda s: None, path)
    reloaded = rate.load_ratings(path)
    assert list(reloaded) == ["s0"]
    shown = []
    rate.rate_all(STORIES, reloaded, scripted(["q"]), shown.append, path)
    assert any("Story 2 of 3" in line for line in shown)  # skipped the rated one
    with path.open("a") as f:
        f.write(json.dumps({"id": "s0", "scores": {}, "would_read": False, "notes": "changed"}) + "\n")
    assert rate.load_ratings(path)["s0"]["notes"] == "changed"


def test_rater_never_sees_source_flaw_or_id(tmp_path):
    shown = []
    rate.rate_all(STORIES[:1], {}, scripted(["q"]), shown.append, tmp_path / "r.jsonl")
    text = "\n".join(shown)
    assert "secret-flaw" not in text and "degraded" not in text and "s0" not in text.replace("Story", "")


def test_real_calibration_set_is_well_formed():
    stories = rate.load_stories()
    assert len(stories) == 25 and len({s["id"] for s in stories}) == 25
    assert {s["source"] for s in stories} == {"real", "planted", "degraded"}
    assert all(s["age_band"] in ("5-7", "8-10") and s["story"].strip() and s["request"] for s in stories)
