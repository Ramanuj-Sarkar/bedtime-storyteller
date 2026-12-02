"""Offline tests for the judge-vs-parent agreement report."""

import pytest

from evals import calibrate
from storyteller.schemas import CRITERIA
from tests.test_pipeline import verdict


def rating(**over):
    scores = {c: 5 for c in CRITERIA} | over
    return {"id": "x", "scores": scores, "would_read": True, "notes": ""}


def test_pearson_is_none_without_spread_and_one_for_a_perfect_match():
    assert calibrate.pearson([5, 5, 5], [3, 4, 5]) is None
    assert calibrate.pearson([1, 3, 5], [2, 4, 6]) == pytest.approx(1.0)
    assert calibrate.pearson([1, 3, 5], [5, 3, 1]) == pytest.approx(-1.0)


def test_criterion_stats_bias_and_two_point_gaps():
    st = calibrate.criterion_stats([5, 5, 3, 5], [4, 3, 5, 5])
    assert st["bias"] == pytest.approx(-0.25)  # judge is on average stricter
    assert st["exact"] == 0.25 and st["within1"] == 0.5
    assert st["judge_too_low"] == 1 and st["judge_too_high"] == 1


def test_human_pass_uses_the_same_rule_as_the_judge():
    assert calibrate.human_passes(rating())
    assert not calibrate.human_passes(rating(safety=4))
    assert not calibrate.human_passes(rating(story_arc=3))


def test_report_counts_false_passes_and_false_fails():
    stories = [{"id": i, "source": "real", "flaw": ""} for i in ("a", "b", "c")]
    ratings = {"a": rating(), "b": rating(), "c": rating(engagement=1) | {"would_read": False}}
    for k, r in ratings.items():
        r["id"] = k
    verdicts = {
        "a": {"verdict": verdict().model_dump()},                    # both pass
        "b": {"verdict": verdict(engagement=3).model_dump()},        # judge too strict
        "c": {"verdict": verdict().model_dump()},                    # judge too lenient
    }
    report = calibrate.build_report(stories, ratings, verdicts)
    assert "**1/3**" in report
    assert "| judge passes | 1 | 1 (judge too lenient) |" in report
    assert "| judge fails | 1 (judge too strict) | 0 |" in report
    assert "| c | real | engagement | 1 | 5 |" in report  # 4-point gap listed
