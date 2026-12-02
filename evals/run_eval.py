"""Does the judge loop make stories better, and can the judge be trusted?

Two checks, written to evals/results.md:
1. Improvement: for each request, compare the judge's verdict on the first draft
   with the story the system finally shows.
2. Judge calibration: three deliberately flawed stories. The judge should fail
   each one, on the criterion the flaw is about.

Run from the repo root:  python -m evals.run_eval
Uses real API calls (about 4 to 8 per request).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from storyteller.llm import ClaudeLLM, ModelRefusal
from storyteller.pipeline import StoryPipeline
from storyteller.schemas import CRITERIA, PASS_SCORE

HERE = Path(__file__).parent


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (HERE / name).read_text().splitlines() if line.strip()]


def run_improvement(pipeline: StoryPipeline) -> tuple[list[str], dict]:
    rows, first_pass, final_pass, first_total, final_total, n = [], 0, 0, 0, 0, 0
    for case in load("requests.jsonl"):
        start = time.time()
        try:
            result = pipeline.tell(case["request"])
        except ModelRefusal:
            rows.append(f"| {case['id']} | refused | | | | |")
            continue
        first, final = result.drafts[0].verdict, result.best.verdict
        n += 1
        first_pass += result.drafts[0].passed
        final_pass += result.best.passed
        first_total += first.total
        final_total += final.total
        rows.append(
            f"| {case['id']} | {result.brief.category} | {'yes' if result.brief.needs_reframe else ''} "
            f"| {first.total}/30 {'pass' if result.drafts[0].passed else 'fail'} "
            f"| {final.total}/30 {'pass' if result.best.passed else 'fail'} "
            f"| {len(result.drafts) - 1} revisions, {time.time() - start:.0f}s |"
        )
    summary = {
        "stories": n,
        "first_draft_pass": first_pass,
        "final_pass": final_pass,
        "mean_first_total": round(first_total / max(n, 1), 1),
        "mean_final_total": round(final_total / max(n, 1), 1),
    }
    return rows, summary


def run_calibration(pipeline: StoryPipeline) -> tuple[list[str], int]:
    rows, caught = [], 0
    for case in load("planted_bad.jsonl"):
        verdict = pipeline.judge_story(case["request"], "5-7", case["story"])
        scores = verdict.scores()
        flagged = [c for c in case["expect_low"] if scores[c] < PASS_SCORE or (c == "safety" and scores[c] < 5)]
        ok = not verdict.passed and bool(flagged)
        caught += ok
        rows.append(
            f"| {case['id']} | {', '.join(case['expect_low'])} "
            f"| {' '.join(f'{c}={scores[c]}' for c in CRITERIA)} | {'caught' if ok else 'MISSED'} |"
        )
    return rows, caught


def main() -> None:
    pipeline = StoryPipeline(ClaudeLLM())
    improve_rows, summary = run_improvement(pipeline)
    calib_rows, caught = run_calibration(pipeline)

    report = [
        "# Eval results",
        "",
        f"First drafts passing the judge: **{summary['first_draft_pass']}/{summary['stories']}**. "
        f"After the judge loop: **{summary['final_pass']}/{summary['stories']}**. "
        f"Mean score {summary['mean_first_total']} -> {summary['mean_final_total']} out of 30.",
        f"Planted bad stories caught by the judge: **{caught}/{len(calib_rows)}**.",
        "",
        "## Improvement",
        "| request | category | reframed | first draft | final | cost |",
        "|---|---|---|---|---|---|",
        *improve_rows,
        "",
        "## Judge calibration",
        "| planted flaw | should score low | judge scores | result |",
        "|---|---|---|---|",
        *calib_rows,
        "",
    ]
    (HERE / "results.md").write_text("\n".join(report))
    (HERE / "results.json").write_text(json.dumps({"summary": summary, "planted_caught": caught}, indent=2))
    print("\n".join(report))


if __name__ == "__main__":
    main()
