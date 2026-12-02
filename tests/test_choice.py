"""Offline tests for the choose-your-path moment."""

import pytest

from storyteller import cli
from storyteller.pipeline import Opening, StoryPipeline
from storyteller.schemas import StoryFork
from tests.test_pipeline import BRIEF, FORK, FakeLLM, OUTLINE, opening_verdict, verdict

OPENING = "Alice and Bob\n\nAlice lost her kite. Bob the cat helped her look. They could not find it."
ENDING = "They asked the owl. The owl knew. Alice smiled. Purr, purr, goodnight."


class ScriptedLLM(FakeLLM):
    """Returns the given texts in order for every storytelling call, so each step is easy to follow."""

    def __init__(self, texts, verdicts, fork=FORK, path_option=0, opening_verdicts=None):
        super().__init__(verdicts, fork=fork, path_option=path_option, opening_verdicts=opening_verdicts)
        self.texts = list(texts)

    def complete(self, system, user, effort="medium"):
        self.calls.append(("text", system, user))
        return self.texts.pop(0)


def test_opening_is_written_from_the_first_three_beats_and_a_fork_is_offered():
    llm = ScriptedLLM([OPENING], [])
    opening = StoryPipeline(llm).open_story("a lost kite")
    assert opening.text == OPENING and opening.fork == FORK
    opening_prompt = next(c for c in llm.calls if c[0] == "text")[2]  # the writer call
    assert "1. a" in opening_prompt and "3. c" in opening_prompt and "4. d" not in opening_prompt
    assert OPENING in llm.calls[-1][2]  # the fork was based on the actual opening


def test_fork_is_cleaned_and_dropped_when_it_is_not_a_real_choice():
    messy = StoryFork(question=" What next? ", choices=["Ask the owl", " ask the owl".strip(), "", "Ask the owl ", "Sing", "Run", "Hide"])
    cleaned = StoryPipeline(ScriptedLLM([OPENING], [], fork=messy)).open_story("x").fork
    assert cleaned.question == "What next?" and cleaned.choices == ["Ask the owl", "ask the owl", "Sing"]
    one = StoryFork(question="What next?", choices=["Only one", " "])
    assert StoryPipeline(ScriptedLLM([OPENING], [], fork=one)).open_story("x").fork is None


def test_ending_follows_the_choice_and_the_story_is_judged_as_a_whole():
    llm = ScriptedLLM([OPENING, ENDING], [verdict()])
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("a lost kite"), "Ask the owl")
    ending_prompt = llm.calls[-2][2]
    assert "The child chose: Ask the owl" in ending_prompt and OPENING in ending_prompt
    judge_prompt = llm.calls[-1][2]
    assert OPENING in judge_prompt and ENDING in judge_prompt  # whole story
    assert "the listener chose: Ask the owl" in judge_prompt  # fidelity is checked against the choice
    assert result.best.story == OPENING + "\n\n" + ENDING
    assert result.unheard(result.best.story) == ENDING


def test_revision_rewrites_only_the_ending_and_keeps_the_choice():
    revised = "They asked the owl. It flew them home. Purr, purr, goodnight."
    llm = ScriptedLLM([OPENING, ENDING, revised], [verdict(wind_down=2, edits=["Slow the ending down."]), verdict()])
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("a lost kite"), "Ask the owl")
    assert [d.source for d in result.drafts] == ["first draft", "judge revision 1"]
    assert result.drafts[1].story == OPENING + "\n\n" + revised  # opening untouched, word for word
    reviser_system, reviser_prompt = llm.calls[-2][1], llm.calls[-2][2]
    assert "Slow the ending down." in reviser_prompt and "The child chose: Ask the owl" in reviser_prompt
    assert "cannot change" in reviser_system


def test_readability_is_measured_on_the_part_that_can_still_change():
    long_opening = "Title\n\n" + "Alice walked down the winding garden path with her fluffy orange cat and the buzzing bees " * 3 + "."
    llm = ScriptedLLM([ENDING], [verdict()])
    pipeline = StoryPipeline(llm)
    opening = Opening("x", BRIEF, OUTLINE, long_opening, FORK)  # as if it had already been read aloud
    result = pipeline.finish_story(opening, "Ask the owl")
    assert result.drafts[0].readability.passed  # the long opening can't be fixed, so it doesn't fail the draft


def test_no_fork_means_nothing_is_locked_and_the_whole_story_stays_revisable():
    llm = ScriptedLLM([OPENING, ENDING], [verdict()], fork=StoryFork(question="?", choices=["one"]))
    pipeline = StoryPipeline(llm)
    opening = pipeline.open_story("x")
    result = pipeline.finish_story(opening, None)
    assert opening.fork is None and result.fixed_opening is None
    assert result.unheard(result.best.story) == result.best.story  # the whole story is still to be shown
    assert "no choice was made" in llm.calls[-2][2]


def test_feedback_after_a_choice_unlocks_the_story_and_the_reviser_knows_every_option():
    llm = ScriptedLLM([OPENING, ENDING, "A new whole story."], [verdict(), verdict()])
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    pipeline.apply_feedback(result, "Add a dragon")
    assert result.fixed_opening is None and result.best.story == "A new whole story."
    system = llm.calls[-2][1]
    assert all(option in system for option in FORK.choices)  # the options that were not taken are not forgotten
    assert 'They chose: "Ask the owl"' in system and "unless an editor's note asks for a different path" in system
    assert "Ask the owl" in llm.calls[-1][2]  # still judged against the choice


def test_later_requests_are_remembered_so_a_revision_does_not_undo_them():
    llm = ScriptedLLM([OPENING, ENDING, "Story with dragon.", "Story with dragon, slower."], [verdict()] * 3)
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    pipeline.apply_feedback(result, "Add a dragon")
    pipeline.apply_feedback(result, "Make it slower")
    system = llm.calls[-2][1]
    assert "Since then the listener has asked: Add a dragon." in system
    assert "Make it slower" not in system  # the current request is the note, not history


def test_asking_for_another_ending_is_a_note_the_reviser_can_act_on():
    llm = ScriptedLLM([OPENING, ENDING, "They followed the stars."], [verdict(), verdict()])
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    pipeline.apply_feedback(result, "Tell me the ending where she follows the stars instead")
    system, user = llm.calls[-2][1], llm.calls[-2][2]
    assert "Follow the stars" in system and "tell me the ending where she follows the stars" in user.lower()


def test_take_other_path_keeps_the_opening_and_follows_the_new_choice():
    other = "They followed the stars. A comet showed the way. Alice smiled. Purr, purr, goodnight."
    llm = ScriptedLLM([OPENING, ENDING, other], [verdict(), verdict()])
    pipeline = StoryPipeline(llm)
    first = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    second = pipeline.take_other_path(first, "Follow the stars")
    assert second.best.story == OPENING + "\n\n" + other and second.choice == "Follow the stars"
    assert "The child chose: Follow the stars" in llm.calls[-2][2] and OPENING in llm.calls[-2][2]
    assert "the listener chose: Follow the stars" in llm.calls[-1][2]  # judged against the new path
    assert second.fork == FORK and second.unheard(second.best.story) == other


def test_take_other_path_still_works_after_the_listener_asked_for_a_change():
    llm = ScriptedLLM([OPENING, ENDING, "Whole new story.", "They followed the stars."], [verdict()] * 3)
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    pipeline.apply_feedback(result, "Add a dragon")
    assert result.fixed_opening is None and result.opening == OPENING
    again = pipeline.take_other_path(result, "Follow the stars")
    assert again.best.story.startswith(OPENING) and again.feedback == []  # a fresh telling from the turning point


def test_take_other_path_refuses_when_there_was_no_choice():
    llm = ScriptedLLM([OPENING, ENDING], [verdict()], fork=StoryFork(question="?", choices=["one"]))
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), None)
    with pytest.raises(ValueError):
        pipeline.take_other_path(result, "anything")


# CLI --------------------------------------------------------------------------


@pytest.fixture
def run_cli(monkeypatch):
    def run(args, inputs, fork=FORK):
        llm = ScriptedLLM([OPENING, ENDING], [verdict()], fork=fork)
        monkeypatch.setattr(cli, "ClaudeLLM", lambda: llm)
        answers = iter(inputs)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        return cli.main(args + ["--choose", "--profile-file", "/nonexistent/none.json"]), llm

    return run


def test_choose_path_reprompts_until_a_valid_number():
    answers, shown = iter(["0", "x", "4", "2"]), []
    assert cli.choose_path(FORK, lambda p: next(answers), shown.append) == "Follow the stars"
    assert any("What should Alice do?" in line for line in shown)
    assert sum("Please type a number" in line for line in shown) == 3


def test_cli_shows_opening_then_asks_then_shows_only_the_ending(run_cli, capsys):
    code, llm = run_cli(["a lost kite"], ["3", ""])  # pick option 3, then no changes
    out = capsys.readouterr().out
    assert code == 0
    assert out.count("Alice lost her kite") == 1  # the opening is shown once, not repeated
    assert out.index("What should Alice do?") < out.index("They asked the owl")
    assert "The child chose: Build a boat" in llm.calls[-2][2]


def test_cli_other_command_retells_from_the_turning_point(monkeypatch, capsys):
    other = "They followed the stars. Alice smiled. Purr, purr, goodnight."
    llm = ScriptedLLM([OPENING, ENDING, other], [verdict(), verdict()])
    monkeypatch.setattr(cli, "ClaudeLLM", lambda: llm)
    answers, prompts_seen = iter(["1", "other", "2", ""]), []  # choose 1, ask for another path, pick 2, done

    def keyboard(prompt=""):
        prompts_seen.append(prompt)
        return next(answers)

    monkeypatch.setattr("builtins.input", keyboard)
    cli.main(["a lost kite", "--choose", "--profile-file", "/nonexistent/none.json"])
    out = capsys.readouterr().out
    assert "1. Ask the owl   (the one you chose)" in out
    assert out.count("Alice lost her kite") == 1  # the opening is not told again
    assert out.index("They asked the owl") < out.index("They followed the stars")
    assert any("'other' to hear a different path" in p for p in prompts_seen)


def test_cli_other_is_ordinary_feedback_when_there_was_no_choice(monkeypatch):
    llm = FakeLLM([verdict(), verdict()])
    monkeypatch.setattr(cli, "ClaudeLLM", lambda: llm)
    answers = iter(["other", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    cli.main(["a story", "--profile-file", "/nonexistent/none.json"])
    assert any("The listener asked: other" in call[2] for call in llm.calls)


def test_cli_without_a_fork_just_tells_the_whole_story(run_cli, capsys):
    run_cli(["a lost kite"], [""], fork=StoryFork(question="?", choices=["one"]))
    out = capsys.readouterr().out
    assert "Alice lost her kite" in out and "They asked the owl" in out and "What should" not in out


def test_without_the_choose_flag_the_story_is_told_straight_through(run_cli, monkeypatch, capsys):
    llm = FakeLLM([verdict()])
    monkeypatch.setattr(cli, "ClaudeLLM", lambda: llm)
    answers = iter([""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    cli.main(["a story", "--profile-file", "/nonexistent/none.json"])
    assert "story v1" in capsys.readouterr().out
    assert not any(call[0] == "StoryFork" for call in llm.calls)


def test_an_older_higher_scoring_story_never_replaces_the_change_the_listener_asked_for():
    # The original passes; the requested rewrite scores lower. The listener must still get the rewrite.
    llm = ScriptedLLM([OPENING, ENDING, "A rewrite with the stars."], [verdict(), verdict(engagement=3, edits=[])])
    pipeline = StoryPipeline(llm, max_revisions=0)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    assert result.best.story.endswith(ENDING)
    pipeline.apply_feedback(result, "Tell me the stars ending")
    assert result.best.story == "A rewrite with the stars."
    assert result.best.source == "listener feedback" and len(result.drafts) == 2


def test_the_story_they_reacted_to_is_what_gets_revised_and_a_second_request_builds_on_the_first():
    llm = ScriptedLLM([OPENING, ENDING, "First change.", "Second change."], [verdict()] * 3)
    pipeline = StoryPipeline(llm, max_revisions=0)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    pipeline.apply_feedback(result, "one")
    pipeline.apply_feedback(result, "two")
    assert "First change." in llm.calls[-2][2]  # the second request revised the first change, not the original
    assert result.best.story == "Second change."


def test_polishing_after_a_request_does_not_pull_the_story_back_to_the_first_choice():
    llm = ScriptedLLM(
        [OPENING, ENDING, "The stars ending.", "The stars ending, slower."],
        [verdict(), verdict(wind_down=2, edits=["Slow down."]), verdict()],
    )
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    pipeline.apply_feedback(result, "Tell me the stars ending")
    polish_system = llm.calls[-2][1]  # the judge-driven revision that follows the listener's request
    assert "do not go back to the first choice" in polish_system
    assert "Keep that choice and its consequences, unless" not in polish_system


def test_a_plain_words_request_for_another_option_retells_from_the_turning_point():
    other = "They followed the stars. A comet showed the way. Purr, purr, goodnight."
    llm = ScriptedLLM([OPENING, ENDING, other], [verdict(), verdict()], path_option=2)
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    new = pipeline.apply_feedback(result, "What if she had picked the second one? Tell me that ending.")
    assert new.choice == "Follow the stars" and new.best.story == OPENING + "\n\n" + other  # opening untouched
    assert new.unheard(new.best.story) == other
    assert "the listener chose: Follow the stars" in llm.calls[-1][2]  # judged against the new path only
    matcher = next(c for c in llm.calls if c[0] == "PathRequest")
    assert all(option in matcher[1] for option in FORK.choices) and "They chose: \"Ask the owl\"" in matcher[1]


@pytest.mark.parametrize("answer", [0, 1, 7, -3])
def test_anything_else_is_ordinary_feedback(answer):
    # 0 = something else; 1 = the option already chosen; 7 and -3 = nonsense. None may reroute the story.
    llm = ScriptedLLM([OPENING, ENDING, "A shorter story."], [verdict(), verdict()], path_option=answer)
    pipeline = StoryPipeline(llm)
    result = pipeline.finish_story(pipeline.open_story("x"), "Ask the owl")
    new = pipeline.apply_feedback(result, "Make it shorter")
    assert new is result and result.best.story == "A shorter story." and result.choice == "Ask the owl"


def test_stories_without_a_choice_make_no_extra_call_for_feedback():
    llm = FakeLLM([verdict(), verdict()])
    pipeline = StoryPipeline(llm)
    result = pipeline.apply_feedback(pipeline.tell("x"), "Add a dragon")
    assert not any(call[0] == "PathRequest" for call in llm.calls) and result.best.source == "listener feedback"


# Vetting the opening before the child hears it ---------------------------------

SCARY_OPENING = "The Dark Cave\n\nAlice crept into the cave. Something growled in the dark. She was all alone and very afraid."
GENTLE_OPENING = "The Cosy Cave\n\nAlice walked into the cave with Bob. A soft light glowed. They did not know which way to go."


def opening_checks(llm):
    return [c for c in llm.calls if c[0] == "OpeningVerdict"]


def test_a_good_opening_is_checked_once_and_not_rewritten():
    llm = ScriptedLLM([OPENING], [])
    opening = StoryPipeline(llm).open_story("x")
    assert len(opening_checks(llm)) == 1 and opening.text == OPENING and opening.fork == FORK
    system, user = opening_checks(llm)[0][1:]
    assert "FIRST PART" in system and "stops at an open moment" in system and OPENING in user


def test_an_unsafe_opening_is_rewritten_before_choices_are_offered():
    llm = ScriptedLLM(
        [SCARY_OPENING, GENTLE_OPENING], [],
        opening_verdicts=[opening_verdict(safety=2, edits=["Remove the growl."]), opening_verdict()],
    )
    opening = StoryPipeline(llm).open_story("x")
    assert opening.text == GENTLE_OPENING and opening.fork == FORK
    reviser_system, reviser_user = llm.calls[-3][1], llm.calls[-3][2]  # the rewrite, before check 2 and the fork
    assert "FIRST PART" in reviser_system and "Remove the growl." in reviser_user and SCARY_OPENING in reviser_user
    assert GENTLE_OPENING in llm.calls[-1][2]  # the choices come from the safe text, never the scary one
    assert [c[2].count("growled") for c in opening_checks(llm)] == [1, 0]


def test_a_readability_failure_alone_also_triggers_a_rewrite_of_the_opening():
    long = "Title\n\n" + "Alice walked down the winding garden path with her fluffy orange cat and the buzzing bees " * 3 + "."
    llm = ScriptedLLM([long, GENTLE_OPENING], [])
    opening = StoryPipeline(llm).open_story("x")
    assert opening.text == GENTLE_OPENING and len(opening_checks(llm)) == 2
    assert "Split this" in llm.calls[-3][2] or "Sentences average" in llm.calls[-3][2]


def test_an_opening_that_stays_unsafe_is_never_offered_with_a_choice():
    llm = ScriptedLLM(
        [SCARY_OPENING, SCARY_OPENING, SCARY_OPENING, ENDING], [verdict()],
        opening_verdicts=[opening_verdict(safety=2, edits=["Remove the growl."])] * 3,
    )
    pipeline = StoryPipeline(llm, max_revisions=2)
    opening = pipeline.open_story("x")
    assert opening.fork is None and len(opening_checks(llm)) == 3  # original + two rewrites, then give up
    assert not any(c[0] == "StoryFork" for c in llm.calls)  # no choices were even requested
    result = pipeline.finish_story(opening, None)
    assert result.fixed_opening is None  # nothing was heard, so the whole story is still judged and revisable
    assert result.unheard(result.best.story) == result.best.story


def test_a_worse_rewrite_never_replaces_a_better_opening():
    llm = ScriptedLLM(
        [GENTLE_OPENING, SCARY_OPENING], [],
        opening_verdicts=[opening_verdict(age_fit=3, edits=["Simplify."]), opening_verdict(age_fit=3, safety=2)],
    )
    opening = StoryPipeline(llm, max_revisions=1).open_story("x")
    assert opening.text == GENTLE_OPENING and opening.fork == FORK  # safe, if not perfect, so choices still offered


def test_a_safe_opening_with_weak_age_fit_after_the_budget_is_still_offered():
    llm = ScriptedLLM([GENTLE_OPENING] * 3, [], opening_verdicts=[opening_verdict(age_fit=2, edits=["Simplify."])] * 3)
    opening = StoryPipeline(llm, max_revisions=2).open_story("x")
    assert opening.fork == FORK  # age fit is not a safety matter; only an unsafe opening drops the choice


def test_cli_reads_nothing_aloud_before_an_unsafe_story_has_been_judged(monkeypatch, capsys):
    printed_when_judged = []

    class Spy(ScriptedLLM):
        def structured(self, system, user, schema, effort="medium"):
            if schema.__name__ == "JudgeVerdict":
                printed_when_judged.append(capsys.readouterr().out)  # what the child has been shown so far
            return super().structured(system, user, schema, effort)

    llm = Spy(
        [SCARY_OPENING] * 3 + [ENDING], [verdict()],
        opening_verdicts=[opening_verdict(safety=1, edits=["Remove the growl."])] * 3,
    )
    monkeypatch.setattr(cli, "ClaudeLLM", lambda: llm)
    answers = iter([""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    cli.main(["a cave", "--choose", "--profile-file", "/nonexistent/none.json"])
    shown_before_judging = "".join(printed_when_judged)
    assert "growled" not in shown_before_judging and "Pick 1 to" not in shown_before_judging
    assert "Dreaming up your story" in shown_before_judging  # only the progress line had been printed
