"""Offline tests for the flow evals: the scoring, the datasets, the resumable runner and the report."""

import json

import pytest

from evals import flows
from storyteller.pipeline import StoryPipeline
from storyteller.schemas import StoryBrief
from tests.test_pipeline import BRIEF, FakeLLM, verdict


def test_names_match_ignoring_case_articles_and_leading_adjectives():
    assert flows.name_matches("A friendly Dragon", ["dragon"])
    assert flows.name_matches("the shrew", ["a shrew"])
    assert flows.name_matches("Bob the cat", ["Bob the cat", "Bob"])
    assert not flows.name_matches("Bob the cat", ["cat"])  # a given name is not a common noun
    assert not flows.name_matches("a bear", ["bear cub"])
    assert not flows.name_matches("dragon friend", ["dragon"])  # the noun must end the name, not just appear in it


def test_descriptive_names_are_long_or_say_what_the_character_does():
    assert flows.is_descriptive("a shrew who dreams") and flows.is_descriptive("the very small sleepy grey mouse")
    assert not flows.is_descriptive("Bob the cat") and not flows.is_descriptive("a dancer")


def test_score_names_counts_missed_extra_and_ignores_optional():
    groups = [["Alice"], ["Bob the cat", "Bob"]]
    assert flows.score_names(["Alice", "Bob"], groups)["ok"]
    r = flows.score_names(["Alice", "a dragon"], groups, optional=[["dragon"]])
    assert r["missed"] == ["Bob the cat"] and r["extra"] == [] and not r["ok"]
    assert flows.score_names(["Alice", "Bob", "Zed"], groups)["extra"] == ["Zed"]
    assert flows.score_names([], [])["ok"]  # nothing expected, nothing found


def test_route_outcomes_separate_a_hijack_from_a_miss():
    assert flows.route_outcome(2, 2) == "correct" and flows.route_outcome(0, 0) == "correct"
    assert flows.route_outcome(2, 0) == "hijack"
    assert flows.route_outcome(0, 3) == "missed" and flows.route_outcome(2, 3) == "wrong option"


def test_a_favourite_appears_by_name_or_by_noun():
    assert flows.appears("Bob the cat", "Then Bob padded in.") and not flows.appears("Bob the cat", "A cat padded in.")
    assert flows.appears("a wise owl", "The owl blinked.") and not flows.appears("a wise owl", "Nobody was there.")
    assert not flows.appears("a dancer", "She danced")  # no stemming: this check is deliberately literal


@pytest.mark.parametrize("check", flows.CHECKS)
def test_every_case_file_is_well_formed(check):
    cases = flows.load_cases(check)
    assert cases and len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        if check == "routing":
            n = len(c["fork"]["choices"])
            assert c["chosen"] in c["fork"]["choices"] and 0 <= c["expected"] <= n
            assert c["expected"] == 0 or c["fork"]["choices"][c["expected"] - 1] != c["chosen"]
        elif check in ("naming", "capture"):
            assert all(isinstance(g, list) and g for g in c["expected"])
        else:
            assert c["favorites"]


def test_routing_runner_turns_the_models_answer_into_an_outcome():
    case = next(c for c in flows.load_cases("routing") if c["expected"] == 2)
    assert flows.run_routing(StoryPipeline(FakeLLM([], path_option=2)), case) == {"got": 2, "outcome": "correct"}
    assert flows.run_routing(StoryPipeline(FakeLLM([], path_option=0)), case)["outcome"] == "missed"
    chosen = case["fork"]["choices"].index(case["chosen"]) + 1
    assert flows.run_routing(StoryPipeline(FakeLLM([], path_option=chosen)), case)["got"] == 0  # already heard


def test_naming_and_capture_runners_score_what_the_pipeline_returns():
    brief = StoryBrief(**{**BRIEF.model_dump(), "characters": ["Alice", "Bob the cat"]})
    naming = next(c for c in flows.load_cases("naming") if c["id"] == "alice-bob")
    assert flows.run_naming(StoryPipeline(FakeLLM([], brief=brief)), naming)["ok"]
    capture = next(c for c in flows.load_cases("capture") if c["id"] == "dragon")
    assert flows.run_capture(StoryPipeline(FakeLLM([], added=["a friendly dragon"])), capture)["ok"]
    assert not flows.run_capture(StoryPipeline(FakeLLM([], added=["a dragon", "a goat"])), capture)["ok"]
    none = next(c for c in flows.load_cases("capture") if c["kind"] == "none")
    assert flows.run_capture(StoryPipeline(FakeLLM([], added=[])), none)["ok"]


def test_bringback_runner_reports_favourites_missing_from_the_story():
    case = {"id": "x", "request": "a story", "favorites": ["Bob the cat", "Zed"]}
    r = flows.run_bringback(StoryPipeline(FakeLLM([verdict()])), case)  # the fake story is "story v1"
    assert r["missing"] == ["Bob the cat", "Zed"] and not r["ok"] and r["passed_judge"]


def test_pending_skips_finished_cases_so_a_run_resumes():
    cases = {"routing": [{"id": "a"}, {"id": "b"}]}
    todo = flows.pending({("routing", "a", 1)}, {"routing": 2}, cases)
    assert [(c["id"], run) for _, c, run in todo] == [("b", 1), ("a", 2), ("b", 2)]


def test_report_lists_wrong_answers_and_survives_missing_data(tmp_path):
    assert "Flow evals" in flows.build_report([])
    records = [
        {"check": "routing", "case": "other-1", "run": 1, "got": 0, "outcome": "missed", "calls": 1},
        {"check": "routing", "case": "change-12", "run": 1, "got": 2, "outcome": "hijack", "calls": 1},
        {"check": "naming", "case": "dancer-shrew", "run": 1, "calls": 1, "got": ["a shrew who dreams"],
         "missed": ["dancer"], "extra": [], "descriptive": ["a shrew who dreams"], "ok": False},
        {"check": "bringback", "case": "kite", "run": 1, "calls": 5, "missing": ["Zed"], "ok": False,
         "passed_judge": True, "brief_characters": ["Bob"]},
        {"check": "naming", "case": "ember", "run": 1, "error": "ModelRefusal"},
    ]
    report = flows.build_report(records)
    assert "hijack" in report and "a shrew who dreams" in report and "missing ['Zed']" in report
    assert "Errors" in report and "ember" in report


def test_results_for_cases_no_longer_in_the_set_are_left_out_of_the_report():
    old = {"check": "routing", "case": "deleted-case", "run": 1, "got": 2, "outcome": "hijack", "calls": 1}
    assert "hijack" not in flows.build_report([old])
