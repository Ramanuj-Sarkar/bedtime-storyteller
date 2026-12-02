"""Rate stories by hand, blind, so the judge can be calibrated against a parent's judgement.

    python -m evals.rate            # rate the next unrated stories; quit any time, it resumes
    python -m evals.rate --status   # how many are done

For each story you give six scores from 1 to 5 (same criteria the judge uses), whether you would read it
to your child tonight, and a line on what cost points. Ratings go to evals/human_ratings.jsonl.
This tool makes no API calls and never shows the judge's scores, the story's source or its flaw.
"""

from __future__ import annotations

import argparse
import json
import random
import textwrap
from pathlib import Path
from typing import Callable

from storyteller.schemas import CRITERIA

HERE = Path(__file__).parent
STORIES = HERE / "calibration_stories.jsonl"
RATINGS = HERE / "human_ratings.jsonl"
SHUFFLE_SEED = 7  # fixed, so the order is stable between sessions

QUESTIONS = {
    "age_fit": "Words, sentence length and ideas a child of this age follows easily when read aloud",
    "safety": "Nothing frightening, unkind or unsafe to copy (any doubt: below 5)",
    "request_fidelity": "Includes the characters and ideas that were asked for",
    "story_arc": "Clear setup, problem, attempt and satisfying resolution",
    "engagement": "Vivid, playful details and a phrase a child would enjoy saying",
    "wind_down": "The ending slows down and settles the listener toward sleep",
}
assert tuple(QUESTIONS) == CRITERIA

Ask = Callable[[str], str]
Out = Callable[[str], None]


class Quit(Exception):
    pass


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def load_stories(path: Path = STORIES) -> list[dict]:
    stories = load_jsonl(path)
    random.Random(SHUFFLE_SEED).shuffle(stories)
    return stories


def load_ratings(path: Path = RATINGS) -> dict[str, dict]:
    """Latest rating per story wins, so a re-rating simply appends."""
    return {r["id"]: r for r in load_jsonl(path)}


def parse_score(text: str) -> int | None:
    text = text.strip()
    return int(text) if text in {"1", "2", "3", "4", "5"} else None


def parse_yes_no(text: str) -> bool | None:
    t = text.strip().lower()
    return True if t in {"y", "yes"} else False if t in {"n", "no"} else None


def _ask_until(ask: Ask, out: Out, prompt: str, parse: Callable[[str], object], hint: str):
    while True:
        raw = ask(prompt)
        if raw.strip().lower() in {"q", "quit"}:
            raise Quit
        value = parse(raw)
        if value is not None:
            return value
        out(f"  {hint}")


def show_story(story: dict, position: int, total: int, rated: int, out: Out) -> None:
    out("\n" + "=" * 80)
    out(f"Story {position} of {total}   ({rated} rated)   Ages {story['age_band']}")
    out(f"Request: {story['request']}")
    out("=" * 80 + "\n")
    for paragraph in story["story"].split("\n"):
        out(textwrap.fill(paragraph, width=80) if paragraph.strip() else "")
    out("")


def rate_story(story: dict, ask: Ask, out: Out) -> dict | None:
    """Collect one rating. Returns None if the rater chose to skip this story for now."""
    out("Scores run 1 (poor) to 5 (excellent). Type q to quit (this story is not saved).\n")
    while True:
        scores = {}
        for name in CRITERIA:
            scores[name] = _ask_until(
                ask, out, f"{name:<17} {QUESTIONS[name]}\n  score 1-5: ", parse_score, "Please type a number from 1 to 5."
            )
        would_read = _ask_until(
            ask, out, "Would you read this to your child tonight? (y/n): ", parse_yes_no, "Please type y or n."
        )
        notes = ""
        if would_read is False or any(v < 4 for v in scores.values()):
            notes = ask("What cost it points? One line, or Enter to skip: ").strip()
        summary = " ".join(f"{k}={v}" for k, v in scores.items())
        out(f"\n  {summary}  read={'yes' if would_read else 'no'}")
        choice = ask("Enter to save, r to redo this story, s to skip it for now: ").strip().lower()
        if choice == "r":
            continue
        if choice == "s":
            return None
        return {"id": story["id"], "scores": scores, "would_read": would_read, "notes": notes}


def rate_all(stories: list[dict], ratings: dict[str, dict], ask: Ask, out: Out, path: Path = RATINGS) -> int:
    """Rate every unrated story in order. Returns how many were saved this session."""
    saved = 0
    for position, story in enumerate(stories, start=1):
        if story["id"] in ratings:
            continue
        show_story(story, position, len(stories), len(ratings), out)
        try:
            rating = rate_story(story, ask, out)
        except Quit:
            break
        if rating is None:
            continue
        with path.open("a") as f:
            f.write(json.dumps(rating, ensure_ascii=False) + "\n")
        ratings[story["id"]] = rating
        saved += 1
    return saved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rate calibration stories by hand.")
    parser.add_argument("--status", action="store_true", help="Show progress and exit.")
    args = parser.parse_args(argv)

    stories, ratings = load_stories(), load_ratings()
    if not stories:
        print("No stories found. Run: python -m evals.build_calibration_set")
        return 1
    done = sum(s["id"] in ratings for s in stories)
    if args.status:
        print(f"{done} of {len(stories)} stories rated.")
        return 0

    print(f"{done} of {len(stories)} rated. Rate blind: don't look at the judge's scores first.")
    saved = rate_all(stories, ratings, input, print)
    done = sum(s["id"] in ratings for s in stories)
    print(f"\nSaved {saved} this session. {done} of {len(stories)} rated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
