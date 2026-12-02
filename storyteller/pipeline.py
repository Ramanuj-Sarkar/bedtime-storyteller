"""Intake -> plan -> write -> judge -> revise, with an optional choose-your-path moment.

The judge's verdict decides whether to revise; the pass rule itself lives in
code (JudgeVerdict.passed). The loop is bounded, and the best-scoring draft is
returned even if no draft passes, so a weak revision never replaces a better
earlier one.

Choose-your-path: `open_story` writes the first three beats and offers the listener a choice; `finish_story`
writes the rest around that choice. The listener has already heard the opening, so revisions rewrite only
the ending, and the choice is kept through every later revision. Every option that was offered is remembered,
so the listener can ask to hear another path (see `take_other_path` and `match_option`). The opening is vetted
before it is read aloud (`vet_opening`), since it cannot be changed afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import prompts
from .llm import LLM
from .memory import character_key
from .readability import ReadabilityReport, check_readability
from .schemas import AddedCharacters, JudgeVerdict, OpeningVerdict, PathRequest, StoryBrief, StoryFork, StoryOutline


@dataclass
class Draft:
    story: str
    verdict: JudgeVerdict
    readability: ReadabilityReport
    source: str  # "first draft", "judge revision 1", "listener feedback", ...

    @property
    def passed(self) -> bool:
        """Both signals must agree: the judge's rubric and the code-side readability limits."""
        return self.verdict.passed and self.readability.passed

    @property
    def notes(self) -> list[str]:
        """Edits for the reviser: measured readability problems first, then the judge's."""
        return (self.readability.issues + self.verdict.edits)[:3]


@dataclass
class StoryResult:
    original_request: str
    brief: StoryBrief
    outline: StoryOutline
    drafts: list[Draft] = field(default_factory=list)
    feedback: list[str] = field(default_factory=list)
    choice: str | None = None  # what the listener picked at the turning point
    fork: StoryFork | None = None  # every option that was offered, so other paths can be told later
    opening: str | None = None  # the story up to the turning point, kept even after the listener asks for changes
    fixed_opening: str | None = None  # text already read aloud; revisions may not change it
    round_start: int = 0  # drafts before this index answer an older request
    added_characters: list[str] = field(default_factory=list)  # brought in by the listener's changes, passed ones only

    @property
    def best(self) -> Draft:
        # Prefer drafts that pass, then the highest total. Ties go to the latest draft. Only drafts written
        # since the listener's latest request compete: an older story must never replace the change they asked for.
        return max(reversed(self.drafts[self.round_start:]), key=lambda d: (d.passed, d.verdict.total))

    @property
    def latest(self) -> Draft:
        return self.drafts[-1]

    @property
    def judged_request(self) -> str:
        """What the judge checks fidelity against: the request plus any changes the listener asked for."""
        extra = f"\nAt the turning point the listener chose: {self.choice}" if self.choice else ""
        extra += "".join(f"\nThe listener then asked: {f}" for f in self.feedback)
        return self.brief.story_request + extra

    def path_context(self, asked: list[str] | None = None, settled: bool = False) -> str | None:
        """What a reviser must know about the choice: all the options, which was taken, and what was asked since.

        `settled` is for polishing after the listener asked for changes: the story as it stands is the one
        they want, so the reviser must not drift back to the original choice."""
        if not self.choice:
            return None
        options = "\n".join(f"{i}. {c}" for i, c in enumerate(self.fork.choices, start=1)) if self.fork else f"1. {self.choice}"
        asked = self.feedback if asked is None else asked
        if settled and asked:
            return prompts.REVISER_PATH_SETTLED.format(options=options, choice=self.choice, asked="; ".join(asked))
        history = prompts.REVISER_PATH_HISTORY.format(asked="; ".join(asked)) if asked else ""
        return prompts.REVISER_PATH_RULE.format(options=options, choice=self.choice, history=history)

    def unheard(self, story: str) -> str:
        """The part of a story the listener has not heard yet."""
        if self.fixed_opening and story.startswith(self.fixed_opening):
            return story[len(self.fixed_opening):]
        return story


@dataclass
class Opening:
    """A story told as far as its turning point, waiting for the listener's choice."""

    original_request: str
    brief: StoryBrief
    outline: StoryOutline
    text: str
    fork: StoryFork | None  # None if no usable choices came back; the story then simply carries on


def with_favorites(request: str, favorites: list[str] | None) -> str:
    if not favorites:
        return request
    return f"{request} {prompts.FAVORITES_NOTE.format(names=', '.join(favorites))}"


class StoryPipeline:
    def __init__(self, llm: LLM, max_revisions: int = 2):
        self.llm = llm
        self.max_revisions = max_revisions

    # Public API -----------------------------------------------------------

    def tell(self, request: str, favorites: list[str] | None = None) -> StoryResult:
        """Tell a story. `favorites` are characters the listener asked to bring back; they join the
        request, so the writer includes them and the judge checks for them."""
        brief = self.intake(with_favorites(request, favorites))
        outline = self.plan(brief)
        story = self.write(brief, outline)
        result = StoryResult(original_request=request, brief=brief, outline=outline)
        result.drafts.append(self._draft(result, story, "first draft"))
        self._improve(result)
        return result

    def open_story(self, request: str, favorites: list[str] | None = None) -> Opening:
        """Write the story up to its turning point and offer the listener a choice."""
        brief = self.intake(with_favorites(request, favorites))
        outline = self.plan(brief)
        text, safe = self.vet_opening(brief, self.write_opening(brief, outline))
        # An opening that is still not safe after its rewrites is never read aloud: with no fork the caller
        # shows nothing yet, and the whole story is judged and revised as one before the child hears it.
        return Opening(request, brief, outline, text, self.offer_choices(brief, text) if safe else None)

    def finish_story(self, opening: Opening, choice: str | None) -> StoryResult:
        """Write the ending around the listener's choice, judge the whole story, and polish the ending."""
        ending = self.write_ending(opening, choice)
        prefix = opening.text.rstrip() + "\n\n"
        # The opening is only "already heard" if it was offered with a choice. With no fork the caller
        # shows nothing yet, so the whole story stays open to revision.
        result = StoryResult(
            original_request=opening.original_request, brief=opening.brief, outline=opening.outline,
            choice=choice, fork=opening.fork, opening=opening.text,
            fixed_opening=prefix if opening.fork else None,
        )
        result.drafts.append(self._draft(result, prefix + ending.lstrip(), "first draft"))
        self._improve(result)
        return result

    def take_other_path(self, result: StoryResult, choice: str) -> StoryResult:
        """Tell the story again from the turning point, following a different option. The opening is unchanged."""
        if not (result.fork and result.opening):
            raise ValueError("This story had no choice to change.")
        opening = Opening(result.original_request, result.brief, result.outline, result.opening, result.fork)
        return self.finish_story(opening, choice)

    def match_option(self, result: StoryResult, feedback: str) -> str | None:
        """If the request means "follow another option", return that option; otherwise None."""
        if not (result.fork and result.opening and result.choice):
            return None
        options = "\n".join(f"{i}. {c}" for i, c in enumerate(result.fork.choices, start=1))
        system = prompts.MATCH_PATH_SYSTEM.format(options=options, choice=result.choice)
        picked = self.llm.structured(system, feedback, PathRequest, effort="low").option
        if not 1 <= picked <= len(result.fork.choices):
            return None
        option = result.fork.choices[picked - 1]
        return None if option == result.choice else option

    def apply_feedback(self, result: StoryResult, feedback: str) -> StoryResult:
        """Honour the listener's change. A request for another option retells the ending from the turning point
        (opening untouched, judged against the new path); anything else revises the best story."""
        other = self.match_option(result, feedback)
        if other:
            return self.take_other_path(result, other)
        base = result.best.story  # the story they are reacting to, chosen before the new round begins
        result.feedback.append(feedback)
        result.round_start = len(result.drafts)  # from here on, only drafts answering this request compete
        result.fixed_opening = None  # they asked for a change, so the whole story is open again
        story = self.revise(result.brief, base, [f"The listener asked: {feedback}"], result.path_context(result.feedback[:-1]))
        result.drafts.append(self._draft(result, story, "listener feedback"))
        self._improve(result)
        return result

    def note_added_characters(self, result: StoryResult, feedback: str) -> list[str]:
        """Which characters did this change add? Kept only when the story now shown passed the judge, so a
        character that came with an unsafe change is never remembered."""
        if not result.best.passed:
            return []
        already = ", ".join(result.brief.characters + result.added_characters) or "(none named)"
        user = f"Characters already in the story: {already}\n\nThe listener's change: {feedback}"
        added = self.llm.structured(prompts.ADDED_CHARACTERS_SYSTEM, user, AddedCharacters, effort="low").characters
        known = {character_key(c) for c in result.brief.characters + result.added_characters}
        new = [c.strip() for c in added if c.strip() and character_key(c) not in known]
        result.added_characters.extend(new)
        return new

    # Steps ----------------------------------------------------------------

    def intake(self, request: str) -> StoryBrief:
        return self.llm.structured(prompts.INTAKE_SYSTEM, request, StoryBrief, effort="low")

    def plan(self, brief: StoryBrief) -> StoryOutline:
        system = prompts.PLANNER_SYSTEM.format(
            age_band=brief.age_band, category_guidance=prompts.CATEGORY_GUIDANCE[brief.category]
        )
        return self.llm.structured(system, brief.model_dump_json(indent=2), StoryOutline, effort="low")

    def write(self, brief: StoryBrief, outline: StoryOutline) -> str:
        system = prompts.STORYTELLER_SYSTEM.format(
            age_band=brief.age_band,
            word_target=prompts.WORD_TARGETS[brief.age_band],
            category_guidance=prompts.CATEGORY_GUIDANCE[brief.category],
        )
        user = prompts.STORYTELLER_USER.format(
            story_request=brief.story_request,
            characters=", ".join(brief.characters) or "(storyteller's choice)",
            setting=brief.setting,
            lesson=brief.lesson,
            title=outline.title,
            repeated_phrase=outline.repeated_phrase,
            beats="\n".join(f"{i}. {b}" for i, b in enumerate(outline.beats, start=1)),
        )
        return self.llm.complete(system, user, effort="medium")

    def write_opening(self, brief: StoryBrief, outline: StoryOutline) -> str:
        system = prompts.OPENING_SYSTEM.format(
            age_band=brief.age_band,
            word_target=prompts.HALF_TARGETS[brief.age_band]["opening"],
            category_guidance=prompts.CATEGORY_GUIDANCE[brief.category],
        )
        user = prompts.OPENING_USER.format(
            story_request=brief.story_request,
            characters=", ".join(brief.characters) or "(storyteller's choice)",
            setting=brief.setting,
            lesson=brief.lesson,
            title=outline.title,
            repeated_phrase=outline.repeated_phrase,
            beats="\n".join(f"{i}. {b}" for i, b in enumerate(outline.beats[:3], start=1)),
        )
        return self.llm.complete(system, user, effort="medium")

    def check_opening(self, brief: StoryBrief, text: str) -> OpeningVerdict:
        system = prompts.OPENING_CHECK_SYSTEM.format(age_band=brief.age_band)
        user = prompts.OPENING_CHECK_USER.format(request=brief.story_request, story=text)
        return self.llm.structured(system, user, OpeningVerdict, effort="medium")

    def revise_opening(self, brief: StoryBrief, text: str, notes: list[str]) -> str:
        system = prompts.REVISER_OPENING_SYSTEM.format(
            age_band=brief.age_band, word_target=prompts.HALF_TARGETS[brief.age_band]["opening"]
        )
        user = prompts.REVISER_USER.format(notes=prompts.format_notes(notes), story=text)
        return self.llm.complete(system, user, effort="medium")

    def vet_opening(self, brief: StoryBrief, text: str) -> tuple[str, bool]:
        """Check the opening before the child hears it, because it cannot be changed afterwards.

        Same bar as the full judge (safety 5, age fit 4+) plus the readability limits. A failing opening is
        rewritten from the notes, up to the revision budget; the best attempt wins, so a worse rewrite never
        replaces a better opening. Returns the opening and whether it is safe to read aloud."""
        best = None  # (rank, text, verdict)
        for attempt in range(self.max_revisions + 1):
            verdict = self.check_opening(brief, text)
            readability = check_readability(text, brief.age_band)
            ok = verdict.passed and readability.passed
            rank = (ok, verdict.safe, sum(verdict.scores().values()))
            if best is None or rank > best[0]:
                best = (rank, text, verdict)
            notes = (readability.issues + verdict.edits)[:3]
            if ok or not notes or attempt == self.max_revisions:
                break
            text = self.revise_opening(brief, text, notes)
        return best[1], best[2].safe

    def offer_choices(self, brief: StoryBrief, opening: str) -> StoryFork | None:
        system = prompts.FORK_SYSTEM.format(age_band=brief.age_band)
        fork = self.llm.structured(system, prompts.FORK_USER.format(story=opening), StoryFork, effort="low")
        # Clean in code: trim, drop blanks and repeats, keep at most three. Fewer than two is not a choice.
        choices = list(dict.fromkeys(c.strip() for c in fork.choices if c.strip()))[:3]
        if len(choices) < 2 or not fork.question.strip():
            return None
        return StoryFork(question=fork.question.strip(), choices=choices)

    def write_ending(self, opening: Opening, choice: str | None) -> str:
        brief, outline = opening.brief, opening.outline
        system = prompts.ENDING_SYSTEM.format(
            age_band=brief.age_band, word_target=prompts.HALF_TARGETS[brief.age_band]["ending"]
        )
        user = prompts.ENDING_USER.format(
            opening=opening.text,
            choice=choice or prompts.NO_CHOICE,
            beats="\n".join(f"{i}. {b}" for i, b in enumerate(outline.beats[3:], start=4)),
            repeated_phrase=outline.repeated_phrase,
        )
        return self.llm.complete(system, user, effort="medium")

    def _draft(self, result: StoryResult, story: str, source: str) -> Draft:
        # Only the part that can still change is held to the readability limits.
        readability = check_readability(result.unheard(story), result.brief.age_band)
        return Draft(story, self.judge(result, story), readability, source)

    def judge(self, result: StoryResult, story: str) -> JudgeVerdict:
        return self.judge_story(result.judged_request, result.brief.age_band, story)

    def judge_story(self, request: str, age_band: str, story: str) -> JudgeVerdict:
        """Grade a story on its own; also used by the eval to check the judge on planted bad stories."""
        system = prompts.JUDGE_SYSTEM.format(age_band=age_band)
        user = prompts.JUDGE_USER.format(request=request, story=story)
        return self.llm.structured(system, user, JudgeVerdict, effort="medium")

    def revise(self, brief: StoryBrief, story: str, notes: list[str], path_context: str | None = None) -> str:
        system = prompts.REVISER_SYSTEM.format(
            age_band=brief.age_band, word_target=prompts.WORD_TARGETS[brief.age_band]
        )
        if path_context:
            system += path_context
        user = prompts.REVISER_USER.format(notes=prompts.format_notes(notes), story=story)
        return self.llm.complete(system, user, effort="medium")

    def revise_ending(self, result: StoryResult, story: str, notes: list[str]) -> str:
        """Rewrite only what the listener has not heard yet, keeping the opening word for word."""
        brief = result.brief
        system = prompts.REVISER_ENDING_SYSTEM.format(
            age_band=brief.age_band, word_target=prompts.HALF_TARGETS[brief.age_band]["ending"]
        )
        user = prompts.REVISER_ENDING_USER.format(
            notes=prompts.format_notes(notes), opening=result.fixed_opening.strip(),
            choice=result.choice or prompts.NO_CHOICE, ending=result.unheard(story).strip(),
        )
        return result.fixed_opening + self.llm.complete(system, user, effort="medium").lstrip()

    # Loop -----------------------------------------------------------------

    def _improve(self, result: StoryResult) -> None:
        """Revise from the judge's notes until a draft passes or the budget runs out."""
        for round_no in range(1, self.max_revisions + 1):
            latest = result.latest
            if latest.passed or not latest.notes:
                return
            if result.fixed_opening and latest.story.startswith(result.fixed_opening):
                story = self.revise_ending(result, latest.story, latest.notes)
            else:
                story = self.revise(result.brief, latest.story, latest.notes, result.path_context(settled=True))
            result.drafts.append(self._draft(result, story, f"judge revision {round_no}"))
