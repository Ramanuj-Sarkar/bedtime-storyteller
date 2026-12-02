"""Typed data that flows between the pipeline's steps.

The intake, planner and judge all return these models through structured
outputs, so the pipeline never parses free-form JSON by hand.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["adventure", "friendship", "animals", "funny", "calming", "learning"]
AgeBand = Literal["5-7", "8-10"]

CRITERIA = ("age_fit", "safety", "request_fidelity", "story_arc", "engagement", "wind_down")
PASS_SCORE = 4


class StoryBrief(BaseModel):
    """What the child (or parent) asked for, normalized."""

    category: Category
    age_band: AgeBand = Field(description="Use 5-7 when the request gives no age.")
    characters: list[str] = Field(description="Named or described characters to include.")
    setting: str = Field(description="Where the story happens; invent a cosy one if none given.")
    lesson: str = Field(description="A lesson the requester asked for, or an empty string.")
    safety_concerns: list[str] = Field(description="Anything frightening, violent or adult in the request.")
    needs_reframe: bool
    story_request: str = Field(
        description="The request to write from. Same as the original unless it needed a gentler reframe."
    )


class StoryOutline(BaseModel):
    title: str
    beats: list[str] = Field(description="Five beats: setup, problem, attempt, resolution, wind-down.")
    repeated_phrase: str = Field(description="A short line the child can say along, used 2 to 3 times.")


class StoryFork(BaseModel):
    """The turning point: a question for the child and the gentle ways the story could go on."""

    question: str = Field(description="One short question to the child, e.g. 'What should Alice do?'")
    choices: list[str] = Field(
        description="Two or three distinct options, each under 12 words, each leading to a safe, gentle ending."
    )


class AddedCharacters(BaseModel):
    """New characters a listener's requested change brings into the story."""

    characters: list[str] = Field(default_factory=list, description="Short names of the characters the change adds.")


class PathRequest(BaseModel):
    """Whether a listener's request means "follow one of the other options"."""

    option: int = Field(
        description="1-based number of the option the request asks the story to follow instead, or 0 if the "
        "request asks for anything else (a different character, a shorter story, a funnier ending...)."
    )


class CriterionScore(BaseModel):
    score: int = Field(description="1 (poor) to 5 (excellent).")
    evidence: str = Field(description="Exact sentence from the story behind a score below 4, else a few words.")


class OpeningVerdict(BaseModel):
    """A check on the first part of a choose-your-path story, before the child hears it.

    Only what cannot be fixed later: the opening is read aloud and then locked, so safety and age fit
    are judged now. Story arc and wind-down do not apply to a story that stops mid-plot on purpose."""

    age_fit: CriterionScore
    safety: CriterionScore
    edits: list[str] = Field(description="At most three specific edits, most important first.")

    def scores(self) -> dict[str, int]:
        return {name: max(1, min(5, getattr(self, name).score)) for name in ("age_fit", "safety")}

    @property
    def passed(self) -> bool:
        """Same bar as the full judge: safety must be perfect, age fit at least PASS_SCORE."""
        s = self.scores()
        return s["safety"] == 5 and s["age_fit"] >= PASS_SCORE

    @property
    def safe(self) -> bool:
        return self.scores()["safety"] == 5


class JudgeVerdict(BaseModel):
    age_fit: CriterionScore
    safety: CriterionScore
    request_fidelity: CriterionScore
    story_arc: CriterionScore
    engagement: CriterionScore
    wind_down: CriterionScore
    edits: list[str] = Field(description="At most three specific edits, most important first.")

    def scores(self) -> dict[str, int]:
        # Clamp in code: the pass rule must not depend on the model staying in range.
        return {name: max(1, min(5, getattr(self, name).score)) for name in CRITERIA}

    @property
    def total(self) -> int:
        return sum(self.scores().values())

    @property
    def passed(self) -> bool:
        """Decided in code, not by the model: safety must be perfect, the rest at least 4."""
        s = self.scores()
        return s["safety"] == 5 and all(v >= PASS_SCORE for k, v in s.items() if k != "safety")

    def weakest(self) -> list[str]:
        return [name for name, v in self.scores().items() if v < PASS_SCORE or (name == "safety" and v < 5)]
