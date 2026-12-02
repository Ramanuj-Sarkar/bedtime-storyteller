"""Evals for the newer flows: routing "other" endings, naming characters, remembering what a change adds, and
bringing favourites back. Each is a small labelled set (evals/*_cases.jsonl) scored in code, with no judge:

  routing    does plain-words feedback map to the right "other" option, and never hijack an ordinary change?
  naming     does intake write short character names, with none missed and none invented?
  capture    does the check on a requested change list exactly the characters it adds?
  bringback  does a favourite handed to the writer actually appear in the finished story?

    python -m evals.flows                         # all four; routing/naming/capture 3 times (~215 cheap calls)
    python -m evals.flows --checks routing        # one check
    python -m evals.flows --runs 1 --story-runs 0 # no repeats; skip the story-writing check
    python -m evals.flows --report-only           # rebuild the report from saved results, no API calls

Every finished case is saved at once to evals/flows_runs.jsonl, so an interrupted run resumes where it stopped
(--fresh discards it). The report is written to evals/flows.md.

The expected labels are judgement calls (is "make the boat red" a change, or a request for the boat path?). A
wrong label shows up as a model failure, so read the failure lists, not just the percentages.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from storyteller.llm import ClaudeLLM, ModelRefusal
from storyteller.memory import character_key
from storyteller.pipeline import StoryPipeline
from storyteller.schemas import StoryFork

HERE = Path(__file__).parent
CASES = {name: HERE / f"{name}_cases.jsonl" for name in ("routing", "naming", "capture", "bringback")}
RUNS, REPORT = HERE / "flows_runs.jsonl", HERE / "flows.md"
CHECKS = tuple(CASES)

_DESCRIPTIVE = re.compile(r"\b(who|that|which|whose|with|named|called)\b", re.IGNORECASE)


# Scoring (pure, tested offline) -----------------------------------------------------------------


def name_matches(got: str, variants: list[str]) -> bool:
    """Same character, ignoring case and articles; 'a friendly dragon' counts as 'dragon'."""
    g = character_key(got).split()
    for variant in variants:
        v = character_key(variant).split()
        if v and g[-len(v):] == v:
            return True
    return False


def is_descriptive(name: str) -> bool:
    """A description rather than a name: long, or saying what the character does."""
    return len(name.split()) > 4 or bool(_DESCRIPTIVE.search(name))


def score_names(got: list[str], groups: list[list[str]], optional: list[list[str]] | None = None) -> dict:
    """Each expected group is a list of acceptable names for one character. Anything that matches no group and no
    optional group is an extra; any group nothing matched is missed."""
    hit, extra = set(), []
    for name in got:
        index = next((i for i, g in enumerate(groups) if name_matches(name, g)), None)
        if index is not None:
            hit.add(index)
        elif not any(name_matches(name, g) for g in optional or []):
            extra.append(name)
    missed = [groups[i][0] for i in range(len(groups)) if i not in hit]
    return {"got": got, "missed": missed, "extra": extra, "descriptive": [n for n in got if is_descriptive(n)],
            "ok": not missed and not extra}


def route_outcome(got: int, expected: int) -> str:
    """correct, or how it went wrong. A hijack (an ordinary change taken as a path request) is the costly one."""
    if got == expected:
        return "correct"
    if expected == 0:
        return "hijack"
    return "missed" if got == 0 else "wrong option"


def appears(name: str, story: str) -> bool:
    """Is the favourite in the story? A given name must appear; for 'a wise owl' the noun ('owl') is enough."""
    words = character_key(name).split()
    word = words[0] if not re.match(r"(a|an|the)\s", name.strip().lower()) else words[-1]
    return re.search(rf"\b{re.escape(word)}", story, re.IGNORECASE) is not None


# Running the checks ------------------------------------------------------------------------------


def load_cases(check: str, path: Path | None = None) -> list[dict]:
    path = path or CASES[check]
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run_routing(pipeline: StoryPipeline, case: dict) -> dict:
    fork = StoryFork(question=case["fork"]["question"], choices=case["fork"]["choices"])
    stub = SimpleNamespace(fork=fork, opening="(opening)", choice=case["chosen"])
    option = pipeline.match_option(stub, case["phrase"])
    got = fork.choices.index(option) + 1 if option in fork.choices else 0
    return {"got": got, "outcome": route_outcome(got, case["expected"])}


def run_naming(pipeline: StoryPipeline, case: dict) -> dict:
    return score_names(pipeline.intake(case["request"]).characters, case["expected"], case.get("optional"))


def run_capture(pipeline: StoryPipeline, case: dict) -> dict:
    stub = SimpleNamespace(best=SimpleNamespace(passed=True, story=""),
                           brief=SimpleNamespace(characters=case["known"]), added_characters=[])
    added = pipeline.note_added_characters(stub, case["feedback"])
    return score_names(added, case["expected"])


def run_bringback(pipeline: StoryPipeline, case: dict) -> dict:
    result = pipeline.tell(case["request"], favorites=case["favorites"])
    story = result.best.story
    missing = [f for f in case["favorites"] if not appears(f, story)]
    return {"missing": missing, "ok": not missing, "passed_judge": result.best.passed,
            "brief_characters": result.brief.characters}


RUNNERS = {"routing": run_routing, "naming": run_naming, "capture": run_capture, "bringback": run_bringback}


def pending(done: set, checks: dict[str, int], cases: dict[str, list[dict]]) -> list[tuple[str, dict, int]]:
    return [(check, case, run) for check, runs in checks.items() for run in range(1, runs + 1)
            for case in cases[check] if (check, case["id"], run) not in done]


def load_records(path: Path | None = None) -> list[dict]:
    path = path or RUNS
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


# Report ------------------------------------------------------------------------------------------


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.0%})" if d else "n/a"


def per_run(rows: list[dict], ok) -> str:
    runs = sorted({r["run"] for r in rows})
    return " / ".join(f"{sum(ok(r) for r in rows if r['run'] == run)}/{sum(1 for r in rows if r['run'] == run)}"
                      for run in runs)


def section_routing(rows: list[dict], cases: dict[str, dict]) -> list[str]:
    out = ["## Routing \"other\" endings", "",
           "Does plain-words feedback map to the right option, without taking ordinary changes for path requests?", ""]
    out += [f"Correct: **{pct(sum(r['outcome'] == 'correct' for r in rows), len(rows))}**  (per run: "
            f"{per_run(rows, lambda r: r['outcome'] == 'correct')})", "",
            "| kind | correct | hijacked | missed | wrong option |", "|---|---|---|---|---|"]
    for kind in dict.fromkeys(cases[r["case"]]["kind"] for r in rows):
        k = [r for r in rows if cases[r["case"]]["kind"] == kind]
        count = lambda o: sum(r["outcome"] == o for r in k)
        out.append(f"| {kind} | {count('correct')}/{len(k)} | {count('hijack')} | {count('missed')} | {count('wrong option')} |")
    bad = {}
    for r in rows:
        if r["outcome"] != "correct":
            bad.setdefault(r["case"], []).append(r)
    out += ["", "**Wrong answers** (a hijack means a change request was taken as 'tell another ending'):", ""]
    if not bad:
        out.append("None.")
    for cid, rs in bad.items():
        c = cases[cid]
        outcomes = ", ".join(f"{r['outcome']} (got {r['got']})" for r in rs)
        out.append(f"- \"{c['phrase']}\": expected {c['expected']}; {len(rs)} of {sum(1 for r in rows if r['case'] == cid)} "
                   f"runs wrong: {outcomes}")
    return out


def section_names(title: str, blurb: str, rows: list[dict], cases: dict[str, dict], phrase) -> list[str]:
    ok = lambda r: r["ok"]
    out = [f"## {title}", "", blurb, "",
           f"Exactly right: **{pct(sum(map(ok, rows)), len(rows))}**  (per run: {per_run(rows, ok)})", "",
           f"Missed characters: {sum(len(r['missed']) for r in rows)}. Extra or invented: {sum(len(r['extra']) for r in rows)}. "
           f"Descriptive names (long, or saying what the character does): {sum(len(r['descriptive']) for r in rows)} "
           f"of {sum(len(r['got']) for r in rows)} names.", "", "**Cases that went wrong:**", ""]
    bad = {}
    for r in rows:
        if not r["ok"] or r["descriptive"]:
            bad.setdefault(r["case"], []).append(r)
    if not bad:
        out.append("None.")
    for cid, rs in bad.items():
        shown = "; ".join(f"{r['got']}" + (f" missed {r['missed']}" if r["missed"] else "")
                          + (f" extra {r['extra']}" if r["extra"] else "")
                          + (f" descriptive {r['descriptive']}" if r["descriptive"] else "") for r in rs[:3])
        out.append(f"- \"{phrase(cases[cid])}\" (expected {[g[0] for g in cases[cid]['expected']]}): {shown}")
    return out


def section_bringback(rows: list[dict], cases: dict[str, dict]) -> list[str]:
    total = sum(len(cases[r["case"]]["favorites"]) for r in rows)
    missing = sum(len(r["missing"]) for r in rows)
    out = ["## Bringing favourites back", "",
           "Each favourite is handed to the writer with the request. Appears = its name (or, for 'a wise owl', its "
           "noun) is in the finished story.", "",
           f"Stories with every favourite present: **{pct(sum(r['ok'] for r in rows), len(rows))}**. "
           f"Favourites present: **{pct(total - missing, total)}**. "
           f"Judge passed the finished story: {pct(sum(r['passed_judge'] for r in rows), len(rows))}. "
           f"Average model calls per story: {sum(r['calls'] for r in rows) / len(rows):.1f}.", "",
           "**Missing favourites:**", ""]
    bad = [r for r in rows if r["missing"]]
    if not bad:
        out.append("None.")
    for r in bad:
        out.append(f"- {r['case']} (run {r['run']}): missing {r['missing']}; intake listed {r['brief_characters']}")
    return out


def build_report(records: list[dict]) -> str:
    out = ["# Flow evals", "",
           "Small labelled sets scored in code. Results vary a little between identical runs, so the cheap checks are "
           "repeated; see the per-run counts.", ""]
    cases = {c: {x["id"]: x for x in load_cases(c)} for c in CHECKS}
    # A case edited or removed since it was run has no label to score against, so its old result is left out.
    by = {c: [r for r in records if r["check"] == c and "error" not in r and r["case"] in cases[c]] for c in CHECKS}
    errors = [r for r in records if "error" in r]
    if by["routing"]:
        out += section_routing(by["routing"], cases["routing"]) + [""]
    if by["naming"]:
        out += section_names("Naming characters", "Does intake write short names, with none missed or invented?",
                             by["naming"], cases["naming"], lambda c: c["request"]) + [""]
    if by["capture"]:
        out += section_names("Characters added by a change", "Does the check list what a request adds, and only that?",
                             by["capture"], cases["capture"], lambda c: c["feedback"]) + [""]
    if by["bringback"]:
        out += section_bringback(by["bringback"], cases["bringback"]) + [""]
    if errors:
        out += ["## Errors", ""] + [f"- {r['check']} {r['case']} run {r['run']}: {r['error']}" for r in errors] + [""]
    return "\n".join(out).rstrip() + "\n"


# Command line ------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evals for routing, naming, capture and bringing favourites back.")
    parser.add_argument("--checks", default=",".join(CHECKS), help=f"Comma-separated, from: {', '.join(CHECKS)}.")
    parser.add_argument("--runs", type=int, default=3, help="Repeats of routing, naming and capture (default 3).")
    parser.add_argument("--story-runs", type=int, default=1, help="Repeats of the story-writing check (default 1).")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--results", default=str(RUNS), help="Where results are saved (default: %(default)s).")
    parser.add_argument("--report", default=str(REPORT), help="Where the report is written (default: %(default)s).")
    parser.add_argument("--fresh", action="store_true", help="Discard saved results first.")
    parser.add_argument("--report-only", action="store_true", help="Rebuild the report from saved results.")
    parser.add_argument("--yes", action="store_true", help="Do not ask before spending model calls.")
    args = parser.parse_args(argv)

    wanted = [c.strip() for c in args.checks.split(",") if c.strip()]
    if unknown := [c for c in wanted if c not in CHECKS]:
        parser.error(f"unknown check: {', '.join(unknown)}")
    runs_path, report_path = Path(args.results), Path(args.report)
    if args.fresh and runs_path.exists():
        runs_path.unlink()

    if not args.report_only:
        repeats = {c: (args.story_runs if c == "bringback" else args.runs) for c in wanted}
        cases = {c: load_cases(c) for c in wanted}
        done = {(r["check"], r["case"], r["run"]) for r in load_records(runs_path)}
        todo = pending(done, repeats, cases)
        if todo:
            estimate = sum(7 if check == "bringback" else 1 for check, _, _ in todo)
            print(f"{len(todo)} cases to run, about {estimate} model calls ({len(done)} already saved).")
            if not args.yes and input("Go ahead? [y/N] ").strip().lower() != "y":
                return 1
            llm, lock = ClaudeLLM(), threading.Lock()

            def work(item):
                check, case, run = item
                counter = _Counter(llm)
                try:
                    record = RUNNERS[check](StoryPipeline(counter), case)
                except ModelRefusal:
                    record = {"error": "the model refused"}
                except Exception as error:  # keep going: one bad case should not lose the rest of the run
                    record = {"error": f"{type(error).__name__}: {error}"[:200]}
                record = {"check": check, "case": case["id"], "run": run, "calls": counter.calls, **record}
                with lock, runs_path.open("a") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                return record

            with ThreadPoolExecutor(args.workers) as pool:
                for i, record in enumerate(pool.map(work, todo), start=1):
                    print(f"  {i}/{len(todo)} {record['check']} {record['case']} run {record['run']}", flush=True)

    report = build_report(load_records(runs_path))
    report_path.write_text(report)
    print(report)
    return 0


class _Counter:
    """Counts model calls, so the story-writing check can report what it cost."""

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def complete(self, system, user, effort="medium"):
        self.calls += 1
        return self.inner.complete(system, user, effort)

    def structured(self, system, user, schema, effort="medium"):
        self.calls += 1
        return self.inner.structured(system, user, schema, effort)


if __name__ == "__main__":
    raise SystemExit(main())
