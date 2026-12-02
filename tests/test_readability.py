"""Offline tests for the code-side readability check and its place in the pipeline."""

import pytest

from storyteller.pipeline import StoryPipeline
from storyteller.readability import check_readability, count_syllables, split_sentences
from tests.test_pipeline import FakeLLM, verdict

SIMPLE = (
    "Alice and the Cat\n"
    "Alice had a cat. The cat was soft. His name was Bob. They sat in the sun. "
    "Bob purred and purred. Alice smiled at him. The sky was blue and warm. "
    "They played a game with a red ball. Then it was time for bed."
)

LONG_SENTENCES = (
    "Alice and the Cat\n"
    "One sunny morning Alice walked down the winding garden path with her fluffy orange cat Bob "
    "while the birds sang and the bees buzzed and the flowers swayed in the gentle breeze "
    "and everything felt wonderful. "
    "Later that afternoon they sat beneath the old oak tree and shared a little picnic of bread "
    "and cheese and juicy red berries and sweet golden honey from the farm next door."
)

HARD_WORDS = (
    "The Magnificent Adventure\n"
    "The extraordinary elephant investigated the mysterious refrigerator. "
    "Unbelievably, the enormous animal discovered watermelon and chocolate. "
    "Everybody celebrated the magnificent occasion together. "
    "Afterwards the exhausted elephant peacefully remembered everything."
)


@pytest.mark.parametrize(
    "word,n",
    [("cat", 1), ("home", 1), ("little", 2), ("sleepy", 2), ("jumped", 1), ("wanted", 2),
     ("beautiful", 3), ("elephant", 3), ("adventure", 3), ("", 0)],
)
def test_syllable_counts(word, n):
    assert count_syllables(word) == n


def test_sentences_split_on_end_punctuation_and_quotes():
    parts = split_sentences('He said, "Go to sleep." Then he yawned! Was it late? Yes.')
    assert parts == ['He said, "Go to sleep."', "Then he yawned!", "Was it late?", "Yes."]


def test_paragraph_breaks_and_markdown_marks_end_sentences():
    parts = split_sentences("The engine went *whoosh, WHOOSH!*\n\nPip pushed the plane. Off it went")
    assert parts == ["The engine went *whoosh, WHOOSH!*", "Pip pushed the plane.", "Off it went"]


def test_simple_story_passes_for_both_bands():
    for band in ("5-7", "8-10"):
        report = check_readability(SIMPLE, band)
        assert report.passed, report.issues


def test_title_line_is_not_counted_as_a_sentence():
    with_title = check_readability(SIMPLE, "5-7")
    without_title = check_readability(SIMPLE.split("\n", 1)[1], "5-7")
    assert with_title.sentences == without_title.sentences


def test_long_sentences_fail_for_young_band_with_actionable_notes():
    report = check_readability(LONG_SENTENCES, "5-7")
    assert not report.passed
    assert any("Split this" in i and "word sentence" in i for i in report.issues)
    assert report.longest_sentence_words > 20


def test_band_changes_the_limit():
    # 11 words per sentence: over the 5-7 limit (9), within the 8-10 limit (11).
    story = ("The little fox walked slowly through the quiet forest to sleep. " * 4).strip()
    assert not check_readability(story, "5-7").passed
    assert check_readability(story, "8-10").passed


def test_hard_words_are_flagged_and_listed():
    report = check_readability(HARD_WORDS, "5-7")
    assert report.hard_word_share > 0.06
    assert any("long (3+ syllables)" in i for i in report.issues)


def test_names_mid_sentence_are_not_hard_words():
    story = ("Then Cinderella and Bartholomew found Alexandria by the lake. " * 5).strip()
    assert check_readability(story, "5-7").hard_word_share < 0.2
    assert check_readability("Cinderella Bartholomew Alexandria. " + story, "5-7").sentences >= 5


def test_very_short_text_is_not_judged():
    report = check_readability("story v1", "5-7")
    assert report.passed and report.words == 2


def test_empty_story_does_not_crash():
    assert check_readability("", "5-7").passed


# Pipeline integration ------------------------------------------------------


class ScriptedStoryLLM(FakeLLM):
    """Writes the given stories in order, so readability can be tested through the pipeline."""

    def __init__(self, stories, verdicts):
        super().__init__(verdicts)
        self.stories = list(stories)

    def complete(self, system, user, effort="medium"):
        self.calls.append(("text", system, user))
        return self.stories.pop(0)


def test_readability_failure_triggers_revision_even_when_judge_passes():
    llm = ScriptedStoryLLM([LONG_SENTENCES, SIMPLE], [verdict(), verdict()])
    result = StoryPipeline(llm).tell("Alice and her cat Bob")
    assert [d.source for d in result.drafts] == ["first draft", "judge revision 1"]
    assert not result.drafts[0].passed and result.drafts[1].passed
    assert result.best.story == SIMPLE
    reviser_prompt = llm.calls[-2][2]
    assert "Split this" in reviser_prompt  # the measured note reached the reviser


def test_readability_notes_come_before_judge_edits_and_total_three():
    llm = ScriptedStoryLLM(
        [LONG_SENTENCES, SIMPLE],
        [verdict(wind_down=2, edits=["Slow the ending.", "Add a detail.", "Name the cat."]), verdict()],
    )
    result = StoryPipeline(llm).tell("Alice and her cat Bob")
    notes = result.drafts[0].notes
    assert len(notes) == 3
    assert "Split" in notes[0] or "average" in notes[0]


def test_passing_both_signals_stops_the_loop():
    llm = ScriptedStoryLLM([SIMPLE], [verdict()])
    result = StoryPipeline(llm).tell("Alice and her cat Bob")
    assert len(result.drafts) == 1 and result.drafts[0].passed


def test_real_story_regression_set():
    """Fixed Haiku drafts (evals/readability_stories.jsonl): a limit change that flips a verdict shows up here."""
    import json
    from pathlib import Path

    path = Path(__file__).parent.parent / "evals" / "readability_stories.jsonl"
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    assert len(cases) == 15
    for case in cases:
        report = check_readability(case["story"], case["band"])
        assert report.passed == case["expect_pass"], (case["id"], report.issues)
