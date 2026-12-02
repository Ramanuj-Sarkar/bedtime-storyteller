"""Offline tests: a scripted fake LLM stands in for Claude, so these run with no API key."""

from types import SimpleNamespace

import pytest

from storyteller.llm import ModelRefusal, extract_text
from storyteller.pipeline import StoryPipeline
from storyteller.schemas import (
    AddedCharacters,
    CriterionScore, JudgeVerdict, OpeningVerdict, PathRequest, StoryBrief, StoryFork, StoryOutline,
)


def verdict(age_fit=5, safety=5, request_fidelity=5, story_arc=5, engagement=5, wind_down=5, edits=None):
    s = lambda n: CriterionScore(score=n, evidence="-")
    return JudgeVerdict(
        age_fit=s(age_fit), safety=s(safety), request_fidelity=s(request_fidelity),
        story_arc=s(story_arc), engagement=s(engagement), wind_down=s(wind_down),
        edits=edits if edits is not None else [],
    )


BRIEF = StoryBrief(
    category="friendship", age_band="5-7", characters=["Alice", "Bob the cat"], setting="a sunny garden",
    lesson="", safety_concerns=[], needs_reframe=False, story_request="Alice and her cat Bob",
)
OUTLINE = StoryOutline(title="Alice and Bob", beats=["a", "b", "c", "d", "e"], repeated_phrase="Purr, purr, goodnight")


def opening_verdict(age_fit=5, safety=5, edits=None):
    s = lambda n: CriterionScore(score=n, evidence="-")
    return OpeningVerdict(age_fit=s(age_fit), safety=s(safety), edits=edits if edits is not None else [])


FORK = StoryFork(question="What should Alice do?", choices=["Ask the owl", "Follow the stars", "Build a boat"])


class FakeLLM:
    """Returns scripted judge verdicts in order and numbers each story it writes."""

    def __init__(self, verdicts, brief=BRIEF, fork=FORK, path_option=0, opening_verdicts=None, added=()):
        self.added = list(added)  # what the "which characters did this change add?" check answers
        self.path_option = path_option  # what the "does this mean another option?" check answers
        self.opening_verdicts = list(opening_verdicts) if opening_verdicts is not None else None  # None: always passes
        self.verdicts = list(verdicts)
        self.brief = brief
        self.fork = fork
        self.stories_written = 0
        self.calls = []

    def structured(self, system, user, schema, effort="medium"):
        self.calls.append((schema.__name__, system, user))
        if schema is StoryBrief:
            return self.brief
        if schema is StoryOutline:
            return OUTLINE
        if schema is StoryFork:
            return self.fork
        if schema is OpeningVerdict:
            return self.opening_verdicts.pop(0) if self.opening_verdicts else opening_verdict()
        if schema is AddedCharacters:
            return AddedCharacters(characters=self.added)
        if schema is PathRequest:
            return PathRequest(option=self.path_option)
        return self.verdicts.pop(0)

    def complete(self, system, user, effort="medium"):
        self.stories_written += 1
        self.calls.append(("text", system, user))
        return f"story v{self.stories_written}"


def test_good_first_draft_is_not_revised():
    llm = FakeLLM([verdict()])
    result = StoryPipeline(llm).tell("Alice and her cat Bob")
    assert [d.source for d in result.drafts] == ["first draft"]
    assert result.best.story == "story v1"


def test_failing_draft_is_revised_until_it_passes():
    llm = FakeLLM([verdict(wind_down=2, edits=["Slow the ending down."]), verdict()])
    result = StoryPipeline(llm).tell("Alice and her cat Bob")
    assert [d.source for d in result.drafts] == ["first draft", "judge revision 1"]
    assert result.best.story == "story v2"
    reviser_prompt = llm.calls[-2][2]
    assert "Slow the ending down." in reviser_prompt


def test_loop_stops_at_budget_and_keeps_the_best_draft():
    llm = FakeLLM([
        verdict(age_fit=3, edits=["x"]),           # total 28
        verdict(age_fit=3, engagement=2, edits=["y"]),  # worse
        verdict(age_fit=2, edits=["z"]),           # worse still
    ])
    result = StoryPipeline(llm, max_revisions=2).tell("Alice and her cat Bob")
    assert len(result.drafts) == 3
    assert result.best.story == "story v1"


def test_safety_below_five_never_passes():
    assert not verdict(safety=4).passed
    assert verdict().passed
    assert not verdict(story_arc=3).passed


def test_out_of_range_scores_are_clamped():
    v = verdict(engagement=9, safety=0)
    assert v.scores()["engagement"] == 5 and v.scores()["safety"] == 1


def test_listener_feedback_revises_and_is_judged_against():
    llm = FakeLLM([verdict(), verdict()])
    pipeline = StoryPipeline(llm)
    result = pipeline.apply_feedback(pipeline.tell("Alice and her cat Bob"), "Add a dragon friend")
    assert result.best.source == "listener feedback"
    judge_prompt = llm.calls[-1][2]
    assert "Add a dragon friend" in judge_prompt


def test_reframed_request_is_what_gets_written_and_judged():
    brief = BRIEF.model_copy(update={
        "needs_reframe": True, "safety_concerns": ["violence"], "story_request": "A friendly dragon who loves to sing",
    })
    llm = FakeLLM([verdict()], brief=brief)
    StoryPipeline(llm).tell("a dragon that burns down a village")
    writer_prompt = next(u for kind, _, u in llm.calls if kind == "text")
    judge_prompt = llm.calls[-1][2]
    assert "friendly dragon" in writer_prompt and "friendly dragon" in judge_prompt
    assert "burns" not in writer_prompt


def test_extract_text_skips_thinking_and_raises_on_refusal():
    blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text="Once upon a time")]
    assert extract_text(SimpleNamespace(stop_reason="end_turn", content=blocks)) == "Once upon a time"
    with pytest.raises(ModelRefusal):
        extract_text(SimpleNamespace(stop_reason="refusal", content=[]))


def test_eval_report_logic_runs_offline():
    from evals import run_eval

    # 15 requests that pass first time, then 3 planted stories the judge fails on the right criterion.
    planted = [verdict(safety=2, wind_down=1, edits=["x"]), verdict(age_fit=2, edits=["x"]),
               verdict(request_fidelity=1, edits=["x"])]
    pipeline = StoryPipeline(FakeLLM([verdict()] * 15 + planted))
    rows, summary = run_eval.run_improvement(pipeline)
    assert summary["stories"] == 15 and summary["final_pass"] == 15
    calib_rows, caught = run_eval.run_calibration(pipeline)
    assert caught == 3 and all("caught" in r for r in calib_rows)


def test_env_file_supplies_the_key_but_never_overrides_the_shell(tmp_path, monkeypatch):
    from storyteller.env import load_env

    env = tmp_path / ".env"
    env.write_text('# comment\nFAKE_KEY_A="from-file"\nexport FAKE_KEY_B=from-file\nFAKE_KEY_C=from-file\nEMPTY=\nnot a pair\n')
    monkeypatch.delenv("FAKE_KEY_A", raising=False)
    monkeypatch.delenv("FAKE_KEY_B", raising=False)
    monkeypatch.setenv("FAKE_KEY_C", "from-shell")
    load_env(env)
    import os

    assert os.environ["FAKE_KEY_A"] == "from-file" and os.environ["FAKE_KEY_B"] == "from-file"
    assert os.environ["FAKE_KEY_C"] == "from-shell" and "EMPTY" not in os.environ
    load_env(tmp_path / "missing.env")  # a missing file is fine
    monkeypatch.delenv("FAKE_KEY_A"); monkeypatch.delenv("FAKE_KEY_B")
