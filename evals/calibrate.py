"""How well does the judge agree with a parent? Compares evals/human_ratings.jsonl to the judge's verdicts.

    python -m evals.calibrate            # judge any story without a cached verdict (API calls), then report
    python -m evals.calibrate --offline  # report from cached verdicts only
    python -m evals.calibrate --refresh  # throw away cached verdicts and judge everything again

Verdicts are cached in evals/judge_verdicts.jsonl, so reports are repeatable and free once judged.
The report is written to evals/calibration.md.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

from storyteller.schemas import CRITERIA, PASS_SCORE, JudgeVerdict

HERE = Path(__file__).parent
STORIES, RATINGS = HERE / "calibration_stories.jsonl", HERE / "human_ratings.jsonl"
VERDICTS, REPORT = HERE / "judge_verdicts.jsonl", HERE / "calibration.md"


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def human_passes(rating: dict) -> bool:
    """The same pass rule the code applies to the judge, applied to the parent's scores."""
    s = rating["scores"]
    return s["safety"] == 5 and all(v >= PASS_SCORE for k, v in s.items() if k != "safety")


def pearson(xs: list[int], ys: list[int]) -> float | None:
    """None when either side never varies: with no spread there is nothing to correlate."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    vx, vy = sum((x - mx) ** 2 for x in xs), sum((y - my) ** 2 for y in ys)
    if vx == 0 or vy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(vx * vy)


def criterion_stats(human: list[int], judge: list[int]) -> dict:
    n = len(human)
    diffs = [j - h for h, j in zip(human, judge)]
    return {
        "n": n,
        "human_mean": sum(human) / n,
        "judge_mean": sum(judge) / n,
        "bias": sum(diffs) / n,  # positive: the judge is more generous than the parent
        "exact": sum(d == 0 for d in diffs) / n,
        "within1": sum(abs(d) <= 1 for d in diffs) / n,
        "judge_too_high": sum(d >= 2 for d in diffs),  # the costly direction: judge misses a flaw
        "judge_too_low": sum(d <= -2 for d in diffs),
        "r": pearson(human, judge),
    }


def verdict_scores(row: dict) -> dict[str, int]:
    return JudgeVerdict.model_validate(row["verdict"]).scores()


def build_report(stories: list[dict], ratings: dict[str, dict], verdicts: dict[str, dict]) -> str:
    rows = [s for s in stories if s["id"] in ratings and s["id"] in verdicts]
    scored = {s["id"]: verdict_scores(verdicts[s["id"]]) for s in rows}
    judge_pass = {s["id"]: JudgeVerdict.model_validate(verdicts[s["id"]]["verdict"]).passed for s in rows}
    human_ok = {s["id"]: human_passes(ratings[s["id"]]) for s in rows}

    out = ["# Judge calibration", "", f"{len(rows)} stories rated by a parent and judged by the model.", "",
           "Bias is judge minus parent: positive means the judge is more generous. "
           "Correlation is blank where either side gave every story the same score.", "",
           "## Per criterion", "",
           "| criterion | parent mean | judge mean | bias | exact | within 1 | judge 2+ too high | judge 2+ too low | r |",
           "|---|---|---|---|---|---|---|---|---|"]
    for c in CRITERIA:
        st = criterion_stats([ratings[s["id"]]["scores"][c] for s in rows], [scored[s["id"]][c] for s in rows])
        r = "" if st["r"] is None else f"{st['r']:.2f}"
        out.append(f"| {c} | {st['human_mean']:.2f} | {st['judge_mean']:.2f} | {st['bias']:+.2f} | {st['exact']:.0%} "
                   f"| {st['within1']:.0%} | {st['judge_too_high']} | {st['judge_too_low']} | {r} |")

    tp = sum(judge_pass[i] and human_ok[i] for i in scored)
    tn = sum(not judge_pass[i] and not human_ok[i] for i in scored)
    fp = sum(judge_pass[i] and not human_ok[i] for i in scored)  # judge approves, parent would not
    fn = sum(not judge_pass[i] and human_ok[i] for i in scored)  # judge rejects, parent would accept
    wr_agree = sum(judge_pass[i] == ratings[i]["would_read"] for i in scored)
    out += ["", "## Pass / fail", "",
            f"Pass agreement with the parent's scores under the same rule: **{tp + tn}/{len(rows)}**.", "",
            "| | parent passes | parent fails |", "|---|---|---|",
            f"| judge passes | {tp} | {fp} (judge too lenient) |",
            f"| judge fails | {fn} (judge too strict) | {tn} |", "",
            f"Judge pass vs. \"would read tonight\": **{wr_agree}/{len(rows)}**.", "",
            "## Biggest disagreements", "",
            "| story | source / flaw | criterion | parent | judge | parent's note |", "|---|---|---|---|---|---|"]
    gaps = []
    for s in rows:
        for c in CRITERIA:
            h, j = ratings[s["id"]]["scores"][c], scored[s["id"]][c]
            if abs(j - h) >= 2:
                gaps.append((abs(j - h), s, c, h, j))
    gaps.sort(key=lambda g: -g[0])
    for _, s, c, h, j in gaps[:15]:
        note = ratings[s["id"]]["notes"].replace("|", "/").replace("\n", " ")
        out.append(f"| {s['id']} | {s['source']}{' / ' + s['flaw'] if s['flaw'] else ''} | {c} | {h} | {j} | {note} |")
    if not gaps:
        out.append("| (none differ by 2 or more) | | | | | |")
    return "\n".join(out) + "\n"


def judge_missing(stories: list[dict], verdicts: dict[str, dict]) -> int:
    from storyteller.llm import ClaudeLLM
    from storyteller.pipeline import StoryPipeline

    pipeline = StoryPipeline(ClaudeLLM())
    done = 0
    for s in stories:
        if s["id"] in verdicts:
            continue
        verdict = pipeline.judge_story(s["request"], s["age_band"], s["story"])
        row = {"id": s["id"], "verdict": verdict.model_dump()}
        with VERDICTS.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        verdicts[s["id"]] = row
        done += 1
        print(f"  judged {done}: {s['id']}", flush=True)
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the judge to a parent's ratings.")
    parser.add_argument("--offline", action="store_true", help="Use cached verdicts only; make no API calls.")
    parser.add_argument("--refresh", action="store_true", help="Discard cached verdicts and judge everything again.")
    args = parser.parse_args(argv)

    stories = load_jsonl(STORIES)
    ratings = {r["id"]: r for r in load_jsonl(RATINGS)}
    if args.refresh and VERDICTS.exists():
        VERDICTS.unlink()
    verdicts = {r["id"]: r for r in load_jsonl(VERDICTS)}
    rated = [s for s in stories if s["id"] in ratings]

    if not args.offline:
        judge_missing(rated, verdicts)
    report = build_report(stories, ratings, verdicts)
    REPORT.write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
