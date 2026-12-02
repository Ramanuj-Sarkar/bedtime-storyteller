"""Offline tests for the repeat-run comparison harness."""

import json

import pytest

from evals import compare
from storyteller.llm import ModelRefusal
from storyteller.schemas import StoryFork
from tests.test_choice import ENDING, OPENING, ScriptedLLM
from tests.test_pipeline import FakeLLM, opening_verdict, verdict

CASE = {"id": "kite", "request": "a lost kite"}


def rec(mode, run, rid, first, final, revisions=0, calls=8, words=400, fork_kept=None, refused=False):
    if refused:
        return {"mode": mode, "run": run, "id": rid, "refused": True, "calls": 2}
    return {"mode": mode, "run": run, "id": rid, "refused": False, "first_pass": first, "final_pass": final,
            "revisions": revisions, "calls": calls, "words": words, "seconds": 1.0, "fork_kept": fork_kept}


def test_a_straight_story_is_recorded_with_its_cost():
    out = compare.run_one(FakeLLM([verdict()]), "straight", CASE)
    assert out["mode"] == "straight" and out["id"] == "kite" and not out["refused"]
    assert out["first_pass"] and out["final_pass"] and out["revisions"] == 0
    assert out["calls"] == 4 and out["fork_kept"] is None  # intake, plan, write, judge
    assert out["words"] == 2  # the fake writes "story v1"


def test_a_choice_story_takes_the_first_option_and_counts_the_extra_calls():
    llm = ScriptedLLM([OPENING, ENDING], [verdict()])
    out = compare.run_one(llm, "choose", CASE)
    assert out["final_pass"] and out["fork_kept"] is True
    assert out["calls"] == 7  # intake, plan, opening, opening check, fork, ending, judge
    assert "The child chose: Ask the owl" in llm.calls[-2][2]  # the first of the three options


def test_a_story_that_lost_its_choice_is_recorded_as_such():
    llm = ScriptedLLM([OPENING] * 3 + [ENDING], [verdict()], opening_verdicts=[opening_verdict(safety=1, edits=["x"])] * 3)
    out = compare.run_one(llm, "choose", CASE)
    assert out["fork_kept"] is False


def test_a_refusal_is_recorded_not_raised():
    class Refuses(FakeLLM):
        def structured(self, *a, **k):
            raise ModelRefusal("no")

    out = compare.run_one(Refuses([]), "straight", CASE)
    assert out["refused"] is True and "final_pass" not in out


def test_pending_skips_what_is_saved_and_finishes_whole_runs_first():
    cases = [{"id": "a"}, {"id": "b"}]
    todo = compare.pending(cases, ["straight", "choose"], 2, {("straight", 1, "a"), ("choose", 1, "b")})
    assert [(m, r, c["id"]) for m, r, c in todo] == [
        ("straight", 1, "b"), ("choose", 1, "a"), ("straight", 2, "a"), ("straight", 2, "b"), ("choose", 2, "a"), ("choose", 2, "b"),
    ]
    assert compare.pending(cases, ["straight"], 1, {("straight", 1, "a"), ("straight", 1, "b")}) == []


def test_summary_counts_passes_per_run_and_the_spread():
    records = [rec("straight", r, i, True, p) for r, passes in {1: [1, 1, 0], 2: [1, 0, 0], 3: [1, 1, 1]}.items()
               for i, p in zip("abc", passes)]
    s = compare.summarize(records, ["straight"])["straight"]
    assert {r: v["final"] for r, v in s["per_run"].items()} == {1: 2, 2: 1, 3: 3}
    assert s["final_mean"] == 2 and (s["final_min"], s["final_max"]) == (1, 3)
    assert s["final_sd"] == pytest.approx(0.816, abs=0.001)


def test_refusals_are_counted_apart_and_do_not_count_as_failures():
    records = [rec("straight", 1, "a", True, True), rec("straight", 1, "b", None, None, refused=True)]
    s = compare.summarize(records, ["straight"])["straight"]
    assert s["per_run"][1]["n"] == 1 and s["refused"] == 1 and s["final_mean"] == 1


def test_overlapping_runs_are_called_noise_and_separated_ones_are_not():
    def runs(mode, finals):
        return [rec(mode, run, f"s{i}", True, i < n) for run, n in enumerate(finals, start=1) for i in range(15)]

    noisy = compare.summarize(runs("straight", [13, 12, 14]) + runs("choose", [9, 12, 13]), ["straight", "choose"])
    assert "cannot be told apart from noise" in compare.verdict_line(noisy)
    clear = compare.summarize(runs("straight", [13, 14, 14]) + runs("choose", [8, 9, 7]), ["straight", "choose"])
    line = compare.verdict_line(clear)
    assert "choose is lower than straight" in line and "do not overlap" in line


def test_one_run_per_mode_refuses_to_claim_a_difference():
    one = compare.summarize([rec("straight", 1, "a", True, True), rec("choose", 1, "a", True, False)], ["straight", "choose"])
    assert "no difference can be claimed" in compare.verdict_line(one)


def test_report_has_the_numbers_a_reader_needs():
    records = [rec("straight", r, i, False, r != 2, revisions=1, calls=9) for r in (1, 2) for i in "ab"]
    records += [rec("choose", r, i, True, True, calls=12, fork_kept=(i != "b")) for r in (1, 2) for i in "ab"]
    report = compare.build_report(records, ["straight", "choose"])
    assert "| straight | 4 | 2/2 / 0/2 | 1.0 | 0-2 |" in report
    assert "| choose | 4 | 2/2 / 2/2 | 2.0 | 2-2 |" in report
    assert "2 of 4 stories lost the choice" in report
    assert "| a | 1/2 | 2/2 |" in report  # per-request pass counts


def test_main_resumes_from_saved_results_and_report_only_makes_no_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(compare, "RUNS", tmp_path / "runs.jsonl")
    monkeypatch.setattr(compare, "REPORT", tmp_path / "report.md")
    monkeypatch.setattr(compare, "REQUESTS", tmp_path / "requests.jsonl")
    (tmp_path / "requests.jsonl").write_text("\n".join(json.dumps(c) for c in [{"id": "a", "request": "x"}, {"id": "b", "request": "y"}]))
    told = []

    def fake_run_one(llm, mode, case, max_revisions=2):
        told.append((mode, case["id"]))
        return rec(mode, 0, case["id"], True, True)

    monkeypatch.setattr(compare, "run_one", fake_run_one)
    monkeypatch.setattr(compare, "ClaudeLLM", lambda: None)
    assert compare.main(["--runs", "2", "--modes", "straight", "--yes"]) == 0
    assert len(told) == 4
    told.clear()
    assert compare.main(["--runs", "2", "--modes", "straight", "--yes"]) == 0
    assert told == []  # everything was already saved
    assert compare.main(["--runs", "3", "--modes", "straight", "--yes"]) == 0
    assert len(told) == 2  # only the new third run
    assert "# Mode comparison" in (tmp_path / "report.md").read_text()
    told.clear()
    assert compare.main(["--report-only", "--modes", "straight"]) == 0 and told == []


def test_main_asks_before_spending_and_stops_on_no(tmp_path, monkeypatch):
    monkeypatch.setattr(compare, "RUNS", tmp_path / "runs.jsonl")
    monkeypatch.setattr(compare, "REPORT", tmp_path / "report.md")
    monkeypatch.setattr(compare, "REQUESTS", tmp_path / "requests.jsonl")
    (tmp_path / "requests.jsonl").write_text(json.dumps({"id": "a", "request": "x"}))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    monkeypatch.setattr(compare, "run_one", lambda *a, **k: pytest.fail("spent calls without consent"))
    assert compare.main(["--runs", "1", "--modes", "straight"]) == 1


# Failure details ------------------------------------------------------------------

from storyteller.schemas import CriterionScore, JudgeVerdict  # noqa: E402


def judged(**low):
    """A verdict where the named criteria score low, each given as (score, quoted evidence)."""
    scores = {c: (5, "-") for c in ("age_fit", "safety", "request_fidelity", "story_arc", "engagement", "wind_down")}
    scores.update(low)
    return JudgeVerdict(**{c: CriterionScore(score=s, evidence=e) for c, (s, e) in scores.items()},
                        edits=["Fix the thing."] if low else [])


def test_a_failing_draft_is_recorded_with_the_judges_own_words():
    llm = FakeLLM([judged(safety=(4, '"Maya climbed slowly."')), judged()])
    out = compare.run_one(llm, "straight", CASE)
    assert [d["source"] for d in out["drafts"]] == ["first draft", "judge revision 1"] and out["best_index"] == 1
    first, last = out["drafts"]
    assert first["passed"] is False and last["passed"] is True
    assert first["failing"] == [{"criterion": "safety", "score": 4, "evidence": "Maya climbed slowly.", "where": "story"}]
    assert first["edits"] == ["Fix the thing."] and last["failing"] == []
    json.dumps(out)  # everything recorded can be saved to the results file


def test_long_evidence_is_trimmed_so_the_results_file_stays_small():
    llm = FakeLLM([judged(engagement=(3, "x" * 500)), judged()])
    out = compare.run_one(llm, "straight", CASE)
    assert len(out["drafts"][0]["failing"][0]["evidence"]) == 200


def test_in_choice_mode_the_evidence_is_placed_in_the_opening_or_the_ending():
    llm = ScriptedLLM(
        [OPENING, ENDING, "Revised ending."],
        [judged(safety=(4, "Alice lost her kite."), story_arc=(3, "Alice smiled."), engagement=(3, "never said anywhere")), judged()],
    )
    out = compare.run_one(llm, "choose", CASE)
    where = {f["criterion"]: f["where"] for f in out["drafts"][0]["failing"]}
    assert where == {"safety": "opening", "story_arc": "ending", "engagement": "unclear"}


def test_choice_mode_records_what_the_opening_check_said_on_each_try():
    llm = ScriptedLLM(
        [OPENING, OPENING, ENDING], [verdict()],
        opening_verdicts=[opening_verdict(safety=3, edits=["Gentler."]), opening_verdict()],
    )
    out = compare.run_one(llm, "choose", CASE)
    assert out["opening_checks"] == [{"age_fit": 5, "safety": 3}, {"age_fit": 5, "safety": 5}]
    assert compare.run_one(FakeLLM([verdict()]), "straight", CASE)["opening_checks"] == []


def test_breakdown_counts_criteria_for_first_and_final_failures_and_where_they_sit():
    def detailed(mode, run, failing_first, failing_final, final_pass, where="ending", checks=()):
        drafts = [{"passed": False, "failing": [{"criterion": c, "score": 3, "evidence": "e", "where": where} for c in failing_first], "readability_issues": []},
                  {"passed": final_pass, "failing": [{"criterion": c, "score": 3, "evidence": "e", "where": where} for c in failing_final], "readability_issues": ["Split this"] if failing_final else []}]
        return {**rec(mode, run, "a", False, final_pass, fork_kept=True if mode == "choose" else None),
                "drafts": drafts, "best_index": 1, "opening_checks": list(checks)}

    records = [
        detailed("straight", 1, ["safety"], [], True),
        detailed("choose", 1, ["safety", "story_arc"], ["safety"], False, where="opening", checks=[{"age_fit": 5, "safety": 3}, {"age_fit": 5, "safety": 5}]),
        detailed("choose", 2, ["engagement"], [], True),
        rec("choose", 3, "a", False, False, fork_kept=True),  # an older result with no details
    ]
    b = compare.failure_breakdown(records, ["straight", "choose"])
    assert b["straight"]["first"]["safety"] == 1 and b["straight"]["final_n"] == 0
    assert b["choose"]["first"] == {"safety": 1, "story_arc": 1, "engagement": 1} and b["choose"]["first_n"] == 2
    assert b["choose"]["final"]["safety"] == 1 and b["choose"]["final"]["readability"] == 1 and b["choose"]["final_n"] == 1
    assert b["choose"]["where"] == {"opening": 1} and b["choose"]["undetailed"] == 1
    assert b["choose"]["opening_rewrites"] == 1 and b["choose"]["opening_unsafe_tries"] == 1
    report = compare.build_report(records, ["straight", "choose"])
    assert "## Why stories failed" in report and "| safety | 1 | 1 |" in report
    assert "opening 1" in report and "1 older results have no details" in report


def test_old_results_without_details_get_a_clear_note_not_a_crash():
    records = [rec("straight", 1, "a", True, True), rec("choose", 1, "a", True, True, fork_kept=True)]
    report = compare.build_report(records, ["straight", "choose"])
    assert "No saved result has failure details yet" in report and "--fresh" in report
