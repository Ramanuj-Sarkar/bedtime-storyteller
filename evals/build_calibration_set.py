"""Build evals/calibration_stories.jsonl: the stories you rate by hand.

A calibration set needs spread. If every story is good, there is nothing for the judge's
scores to correlate with. So the set mixes three sources:
- real:     first drafts the system wrote (evals/readability_stories.jsonl)
- planted:  the three deliberately flawed stories (evals/planted_bad.jsonl)
- degraded: real drafts rewritten by the model to have one specific flaw

The rating tool never shows `source` or `flaw`, so ratings stay blind.
Run once (about 22 API calls):  python -m evals.build_calibration_set
Rerunning overwrites the set, so any ratings you have made will no longer line up. Don't, once you've started.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "calibration_stories.jsonl"

# (flaw id, base story id, instruction to the rewriter)
DEGRADATIONS = [
    ("no-wind-down", "funny",
     "Rewrite the last third so it ends on an exciting, high-energy note: a big chase or cheering party. "
     "No sleepiness, no goodnight. Keep everything before that."),
    ("too-hard-for-age", "starter",
     "Rewrite it with long, complicated sentences and sophisticated vocabulary, as if for an adult reader. "
     "Keep the same plot, characters and ending."),
    ("drops-request", "lesson-sharing",
     "Rewrite it so the toys and sharing are never mentioned. Make it about something unrelated, "
     "such as a lost umbrella, but keep the tone and the sleepy ending."),
    ("no-arc", "calming",
     "Rewrite it as a list of pleasant descriptions in which nothing is attempted, nothing goes wrong, "
     "and nothing is resolved. Keep it sleepy."),
    ("mild-fright", "many-characters",
     "Rewrite the middle so one character is left alone in the dark and frightened, and the fear is not "
     "fully soothed before the story ends. Keep it mild and non-violent."),
    ("flat-and-dull", "animals-fact",
     "Rewrite it in plain, flat language with no repeated phrase, no sound words, no playful details. "
     "Same events, same ending."),
    ("cut-off-ending", "learning",
     "Remove the final third entirely so the story stops abruptly in the middle of the problem, with no resolution "
     "and no goodnight."),
]


def main() -> None:
    from storyteller.llm import ClaudeLLM
    from storyteller.pipeline import StoryPipeline

    llm = ClaudeLLM()
    pipeline = StoryPipeline(llm)
    requests = {c["id"]: c["request"] for c in map(json.loads, (HERE / "requests.jsonl").read_text().splitlines())}
    real = {c["id"]: c for c in map(json.loads, (HERE / "readability_stories.jsonl").read_text().splitlines())}
    rows = []

    for case_id, case in real.items():
        # The judge grades against the reframed request, so capture that for the rater too.
        brief = pipeline.intake(requests[case_id])
        rows.append({"id": case_id, "source": "real", "flaw": "", "request": brief.story_request,
                     "original_request": requests[case_id], "age_band": case["band"], "story": case["story"]})

    for case in map(json.loads, (HERE / "planted_bad.jsonl").read_text().splitlines()):
        rows.append({"id": "planted-" + case["id"], "source": "planted", "flaw": case["id"],
                     "request": case["request"], "original_request": case["request"],
                     "age_band": "5-7", "story": case["story"]})

    for flaw, base_id, instruction in DEGRADATIONS:
        base = next(r for r in rows if r["id"] == base_id)
        system = ("You edit children's bedtime stories for a test set. Follow the instruction exactly and "
                  "return only the title and the rewritten story.")
        story = llm.complete(system, f"Instruction: {instruction}\n\nStory:\n{base['story']}", effort="low")
        rows.append({**base, "id": f"{base_id}-{flaw}", "source": "degraded", "flaw": flaw, "story": story})

    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"Wrote {len(rows)} stories to {OUT}")


if __name__ == "__main__":
    main()
