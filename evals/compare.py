"""Compare ways of telling a story, with repeats, so a real difference can be told from noise.

One run of 15 stories is a coin flip: the same code scored anywhere from 9 to 14 of 15 passing. This script
runs every mode several times over the eval requests and reports the mean and the spread, plus what each
story cost in model calls.

    python -m evals.compare                          # 3 runs of both modes (~800 model calls)
    python -m evals.compare --runs 5 --modes choose  # more runs of one mode
    python -m evals.compare --limit 3 --runs 1       # a tiny smoke test
    python -m evals.compare --report-only            # rebuild the report from saved results, no API calls

Every finished story is saved at once to evals/compare_runs.jsonl, so an interrupted run resumes where it
stopped. Use --fresh to discard saved results. The report is written to evals/compare.md.

Modes:
  straight  the story told in one go (what plain `main.py` does)
  choose    the choose-your-path flow (`--choose`); the first option is always taken, so runs stay comparable
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from storyteller.llm import ClaudeLLM, ModelRefusal
from storyteller.pipeline import StoryPipeline
from storyteller.schemas import OpeningVerdict

HERE = Path(__file__).parent
REQUESTS, RUNS, REPORT = HERE / "requests.jsonl", HERE / "compare_runs.jsonl", HERE / "compare.md"
MODES = ("straight", "choose")
CALLS_PER_STORY = {"straight": 7, "choose": 11}  # rough (measured: ~6 and ~10), only for the estimate shown before starting


class CountingLLM:
    """Wraps any LLM and counts the model calls made through it."""

    def __init__(self, inner):
        self.inner, self.calls, self.opening_checks = inner, 0, []

    def complete(self, system, user, effort="medium"):
        self.calls += 1
        return self.inner.complete(system, user, effort)

    def structured(self, system, user, schema, effort="medium"):
        self.calls += 1
        out = self.inner.structured(system, user, schema, effort)
        if schema is OpeningVerdict:  # remember what the opening check said, in order
            self.opening_checks.append(out.scores())
        return out


def locate(evidence: str, story: str, opening: str | None) -> str:
    """Where a quoted sentence sits: in the opening the child already heard, in the ending, or neither."""
    if not opening:
        return "story"
    if evidence and evidence in opening:
        return "opening"
    return "ending" if evidence and evidence in story[len(opening):] else "unclear"


def describe_draft(draft, opening: str | None) -> dict:
    """What was wrong with a draft, in the judge's own words, so a later reader can see why it failed."""
    failing = []
    for criterion in draft.verdict.weakest():
        evidence = getattr(draft.verdict, criterion).evidence.strip().strip("\"'")
        failing.append({"criterion": criterion, "score": draft.verdict.scores()[criterion],
                        "evidence": evidence[:200], "where": locate(evidence, draft.story, opening)})
    return {"source": draft.source, "passed": draft.passed, "total": draft.verdict.total, "failing": failing,
            "readability_issues": draft.readability.issues, "edits": draft.verdict.edits}


def run_one(llm, mode: str, case: dict, max_revisions: int = 2) -> dict:
    """Tell one story in one mode and record what happened."""
    counting = CountingLLM(llm)
    pipeline = StoryPipeline(counting, max_revisions=max_revisions)
    start, fork_kept = time.time(), None
    try:
        if mode == "straight":
            result = pipeline.tell(case["request"])
        else:
            opening = pipeline.open_story(case["request"])
            fork_kept = opening.fork is not None
            result = pipeline.finish_story(opening, opening.fork.choices[0] if opening.fork else None)
    except ModelRefusal:
        return {"mode": mode, "id": case["id"], "refused": True, "calls": counting.calls}
    best = result.best
    return {
        "mode": mode, "id": case["id"], "refused": False,
        "first_pass": result.drafts[0].passed, "final_pass": best.passed,
        "revisions": len(result.drafts) - 1, "calls": counting.calls,
        "words": len(best.story.split()), "seconds": round(time.time() - start, 1), "fork_kept": fork_kept,
        "drafts": [describe_draft(d, result.fixed_opening) for d in result.drafts],
        "best_index": result.drafts.index(best),
        "opening_checks": counting.opening_checks,  # choose mode: the safety / age-fit scores of each try
    }


# Planning and resuming ----------------------------------------------------------


def key(record: dict) -> tuple:
    return record["mode"], record["run"], record["id"]


def pending(cases: list[dict], modes: list[str], runs: int, done: set[tuple]) -> list[tuple]:
    """Every (mode, run, case) not yet saved, in an order that finishes whole runs first."""
    return [(m, r, c) for r in range(1, runs + 1) for m in modes for c in cases if (m, r, c["id"]) not in done]


def load_records(path: Path | None = None) -> list[dict]:
    path = path or RUNS  # looked up now, not when the function is defined
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


# Summarising --------------------------------------------------------------------


def summarize(records: list[dict], modes: list[str]) -> dict:
    """Per mode: pass counts per run, their mean and spread, and average cost."""
    out = {}
    for mode in modes:
        rows = [r for r in records if r["mode"] == mode]
        done = [r for r in rows if not r.get("refused")]
        per_run = {}
        for run in sorted({r["run"] for r in rows}):
            ran = [r for r in done if r["run"] == run]
            per_run[run] = {"n": len(ran), "first": sum(r["first_pass"] for r in ran), "final": sum(r["final_pass"] for r in ran)}
        finals = [v["final"] for v in per_run.values()]
        firsts = [v["first"] for v in per_run.values()]
        out[mode] = {
            "per_run": per_run, "stories": len(done), "refused": len(rows) - len(done),
            "final_mean": statistics.mean(finals) if finals else 0.0,
            "final_min": min(finals, default=0), "final_max": max(finals, default=0),
            "final_sd": statistics.pstdev(finals) if len(finals) > 1 else 0.0,
            "first_mean": statistics.mean(firsts) if firsts else 0.0,
            "avg_revisions": statistics.mean(r["revisions"] for r in done) if done else 0.0,
            "avg_calls": statistics.mean(r["calls"] for r in done) if done else 0.0,
            "avg_words": statistics.mean(r["words"] for r in done) if done else 0.0,
            "fork_lost": sum(r.get("fork_kept") is False for r in done),
        }
    return out


def verdict_line(summary: dict, a: str = "straight", b: str = "choose") -> str:
    """Say whether two modes differ by more than their own run-to-run spread."""
    if a not in summary or b not in summary or not summary[a]["per_run"] or not summary[b]["per_run"]:
        return ""
    sa, sb = summary[a], summary[b]
    if len(sa["per_run"]) < 2 or len(sb["per_run"]) < 2:
        return "With a single run per mode there is no spread to compare against, so no difference can be claimed."
    overlap = sa["final_min"] <= sb["final_max"] and sb["final_min"] <= sa["final_max"]
    gap = sb["final_mean"] - sa["final_mean"]
    if overlap:
        return (f"The runs overlap ({a} {sa['final_min']}-{sa['final_max']}, {b} {sb['final_min']}-{sb['final_max']}), "
                f"so the {abs(gap):.1f}-story gap in the means cannot be told apart from noise.")
    return f"{b} is {'higher' if gap > 0 else 'lower'} than {a} by {abs(gap):.1f} stories on average, and the runs do not overlap."


def failure_breakdown(records: list[dict], modes: list[str]) -> dict:
    """Which criteria cost stories their pass, for first drafts and for the story finally shown.

    A draft can fail several criteria at once, so the counts add up to more than the number of drafts.
    Records saved before details were kept are counted separately and left out."""
    out = {}
    for mode in modes:
        rows = [r for r in records if r["mode"] == mode and not r.get("refused")]
        detailed = [r for r in rows if "drafts" in r]
        info = {"detailed": len(detailed), "undetailed": len(rows) - len(detailed),
                "first_n": 0, "final_n": 0, "first": collections.Counter(), "final": collections.Counter(),
                "where": collections.Counter(), "opening_rewrites": 0, "opening_unsafe_tries": 0}
        for r in detailed:
            for stage, draft in (("first", r["drafts"][0]), ("final", r["drafts"][r.get("best_index", -1)])):
                if draft["passed"]:
                    continue
                info[f"{stage}_n"] += 1
                info[stage].update(f["criterion"] for f in draft["failing"])
                if draft["readability_issues"]:
                    info[stage]["readability"] += 1
                if stage == "final":
                    info["where"].update(f["where"] for f in draft["failing"])
            checks = r.get("opening_checks") or []
            info["opening_rewrites"] += max(len(checks) - 1, 0)
            info["opening_unsafe_tries"] += sum(c["safety"] < 5 for c in checks)
        out[mode] = info
    return out


def failure_section(records: list[dict], modes: list[str]) -> list[str]:
    breakdown = failure_breakdown(records, modes)
    if not any(b["detailed"] for b in breakdown.values()):
        return ["", "## Why stories failed", "",
                "No saved result has failure details yet (older results kept only pass or fail). "
                "Run again with --fresh to record them."]
    out = ["", "## Why stories failed", "",
           "Counts of drafts that failed on each criterion. One draft can fail several, so a column can add up to more "
           "than the number of failing drafts.", ""]
    for stage, title in (("first", "First drafts"), ("final", "Story finally shown")):
        names = sorted({c for b in breakdown.values() for c in b[stage]}, key=lambda c: -sum(b[stage][c] for b in breakdown.values()))
        header = " | ".join(f"{m} ({breakdown[m][stage + '_n']} of {breakdown[m]['detailed']} failed)" for m in modes)
        out += [f"**{title}**", "", f"| criterion | {header} |", "|---|" + "---|" * len(modes)]
        out += [f"| {c} | " + " | ".join(str(breakdown[m][stage][c]) for m in modes) + " |" for c in names] or ["| (none) |" + " |" * len(modes)]
        out.append("")
    if "choose" in breakdown and breakdown["choose"]["detailed"]:
        b = breakdown["choose"]
        where = ", ".join(f"{k} {v}" for k, v in sorted(b["where"].items())) or "no failures"
        out += [f"- Where the judge's quoted sentence sits in failing choice stories (final): {where}. "
                "\"opening\" is the part the child had already heard, which a revision cannot change.",
                f"- Opening check: {b['opening_rewrites']} rewrites across {b['detailed']} choice stories; "
                f"{b['opening_unsafe_tries']} openings scored below 5 on safety before being rewritten or dropped."]
    skipped = sum(b["undetailed"] for b in breakdown.values())
    if skipped:
        out.append(f"- {skipped} older results have no details and are not counted here.")
    return out


def build_report(records: list[dict], modes: list[str]) -> str:
    summary = summarize(records, modes)
    out = ["# Mode comparison", "", "Final pass = the story finally shown passed the judge and the readability check. "
           "First pass = the very first draft did.", "", "## Summary", "",
           "| mode | stories | final passes per run | mean passes | range | sd | first-draft passes (mean) | avg revisions | avg model calls | avg words |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for mode in modes:
        s = summary[mode]
        per = " / ".join(f"{v['final']}/{v['n']}" for v in s["per_run"].values()) or "-"
        out.append(f"| {mode} | {s['stories']} | {per} | {s['final_mean']:.1f} | {s['final_min']}-{s['final_max']} "
                   f"| {s['final_sd']:.1f} | {s['first_mean']:.1f} | {s['avg_revisions']:.2f} | {s['avg_calls']:.1f} | {s['avg_words']:.0f} |")
    line = verdict_line(summary)
    if line:
        out += ["", f"**{line}**"]
    extras = [f"{m}: {summary[m]['fork_lost']} of {summary[m]['stories']} stories lost the choice because the opening was not safe"
              for m in modes if m == "choose" and summary[m]["stories"]]
    extras += [f"{m}: {summary[m]['refused']} refused by the model" for m in modes if summary[m]["refused"]]
    if extras:
        out += ["", *[f"- {e}" for e in extras]]

    out += failure_section(records, modes)
    out += ["", "## Per request: how often the final story passed", "", "| request | " + " | ".join(modes) + " |",
            "|---|" + "---|" * len(modes)]
    for rid in dict.fromkeys(r["id"] for r in records):
        cells = []
        for mode in modes:
            rows = [r for r in records if r["mode"] == mode and r["id"] == rid and not r.get("refused")]
            cells.append(f"{sum(r['final_pass'] for r in rows)}/{len(rows)}" if rows else "-")
        out.append(f"| {rid} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


# Running ------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare story modes over repeated runs.")
    parser.add_argument("--runs", type=int, default=3, help="Repeats of each mode (default 3).")
    parser.add_argument("--modes", default=",".join(MODES), help=f"Comma-separated, from: {', '.join(MODES)}.")
    parser.add_argument("--limit", type=int, help="Use only the first N requests (a smoke test).")
    parser.add_argument("--workers", type=int, default=5, help="Stories told at the same time.")
    parser.add_argument("--max-revisions", type=int, default=2)
    parser.add_argument("--results", help="Save results to this file instead of evals/compare_runs.jsonl.")
    parser.add_argument("--report", help="Write the report to this file instead of evals/compare.md.")
    parser.add_argument("--fresh", action="store_true", help="Discard saved results first.")
    parser.add_argument("--report-only", action="store_true", help="Rebuild the report from saved results; no API calls.")
    parser.add_argument("--yes", action="store_true", help="Do not ask before spending model calls.")
    args = parser.parse_args(argv)

    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    bad = [m for m in modes if m not in MODES]
    if bad:
        parser.error(f"unknown mode(s): {', '.join(bad)}")
    cases = [json.loads(line) for line in REQUESTS.read_text().splitlines() if line.strip()]
    if args.limit:
        cases = cases[: args.limit]

    runs_path = Path(args.results) if args.results else RUNS
    report_path = Path(args.report) if args.report else REPORT
    if args.fresh and runs_path.exists():
        runs_path.unlink()
    saved = load_records(runs_path)
    if not args.report_only:
        todo = pending(cases, modes, args.runs, {key(r) for r in saved})
        if todo:
            estimate = sum(CALLS_PER_STORY[m] for m, _, _ in todo)
            print(f"{len(todo)} stories to tell ({len(saved)} already saved), roughly {estimate} model calls.")
            if not args.yes and input("Go ahead? [y/N] ").strip().lower() != "y":
                return 1
            llm, lock = ClaudeLLM(), threading.Lock()

            def work(item):
                mode, run, case = item
                record = {**run_one(llm, mode, case, args.max_revisions), "run": run}
                with lock, runs_path.open("a") as f:
                    f.write(json.dumps(record) + "\n")
                print(f"  {mode} run {run} {case['id']}: " + ("refused" if record["refused"] else
                      f"{'pass' if record['final_pass'] else 'fail'}, {record['calls']} calls"), flush=True)

            with ThreadPoolExecutor(args.workers) as pool:
                list(pool.map(work, todo))
        saved = load_records(runs_path)

    wanted = {(m, r, c["id"]) for m in modes for r in range(1, args.runs + 1) for c in cases}
    records = [r for r in saved if key(r) in wanted] if not args.report_only else [r for r in saved if r["mode"] in modes]
    if not records:
        print("Nothing to report yet.")
        return 1
    report = build_report(records, modes)
    report_path.write_text(report)
    print("\n" + report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
