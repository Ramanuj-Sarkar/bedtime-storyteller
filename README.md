# Bedtime Storyteller

A bedtime storyteller for children aged 5 to 10, built on **Claude Haiku 5.5**. A storyteller writes the story, an independent LLM judge grades it against a rubric, and a reviser applies the judge's notes until the story passes. Then the listener can ask for changes.

The headline idea is the **wind-down arc**: every story is built to slow down and end sleepy, and the judge scores "wind-down" as a first-class criterion. A bedtime story that leaves a child excited has failed, however good it is.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                # then put your key in .env (or export ANTHROPIC_API_KEY)

python main.py
python main.py "a shy owl who is afraid of the light" --show-judge
python -m pytest -q
python -m evals.run_eval
```

`--show-judge` prints the judge's scores for every draft, so you can watch the loop work.

## How it works

```mermaid
flowchart TD
    U["Listener's request"] --> I
    PR[("Profile<br/>favourite characters<br/>local file, --child")] -. "chosen favourites join the request" .-> I
    I["Intake<br/>category, age band,<br/>characters, safety"] -->|"unsafe or scary"| R["Gentle reframe<br/>keeps what the child<br/>is excited about"]
    R --> P
    I --> P["Planner<br/>5-beat outline +<br/>repeated phrase"]
    P -->|"default"| W["Storyteller<br/>whole story"]
    P -->|"--choose"| C["Choose your path<br/>see the second diagram"]
    W --> Q
    C --> Q
    Q{"Judge: 6 criteria<br/>+ readability check<br/>pass?"}
    Q -->|"no, budget left"| V["Reviser<br/>readability problems first,<br/>then the judge's top 3 edits"]
    V --> Q
    Q -->|"yes"| O["Story shown"]
    Q -->|"no, and no budget left<br/>after 2 revisions"| B["Best draft of the 3<br/>passing first, then highest score"]
    B --> O
    O --> F{"Any changes?"}
    F -->|"a change request"| M{"Path router<br/>does it ask for another<br/>option? or 'other'"}
    M -->|"anything else"| V
    M -->|"another option"| T["Retell the ending from the<br/>turning point, opening kept"]
    T --> Q
    F -->|"Enter"| G["Goodnight"]
    G --> S["Remember characters<br/>story's, plus any the changes added<br/>never from a reframed request"]
    S -.-> PR
```

With `--choose`, the story is told in two halves, and the child hears the first before the second exists. So the first half is checked before it is read aloud, because it cannot be changed afterwards:

```mermaid
flowchart TD
    B["Brief + outline"] --> OW["Opening writer<br/>first three beats"]
    OW --> OC{"Opening check<br/>safety 5, age fit 4+,<br/>readability"}
    OC -->|"fails, budget left"| OR["Rewrite the opening<br/>from the notes"]
    OR --> OC
    OC -->|"still unsafe"| SW["Drop the choice<br/>tell the story straight through"]
    OC -->|"safe"| FK["Fork writer<br/>a question and 2 to 3 short<br/>action options"]
    FK --> CH["Child chooses<br/>options are remembered"]
    CH --> EW["Ending writer<br/>opening is locked"]
    EW --> J["Judge + readability<br/>the whole story,<br/>against the chosen path"]
    SW --> J
```

| Step        | What it does                                                                                                                         | Output                      | Effort |
|-------------|--------------------------------------------------------------------------------------------------------------------------------------|-----------------------------|--------|
| Intake      | Classifies the request, picks an age band (5-7 or 8-10), lists characters, flags safety concerns and rewrites unsafe requests gently | `StoryBrief` (structured)   | low    |
| Planner     | Five beats: setup, problem, attempt, resolution, wind-down; plus a say-along phrase                                                  | `StoryOutline` (structured) | low    |
| Storyteller | Writes from the outline with category guidance and an age-matched word count                                                         | text                        | medium |
| Judge       | Scores age fit, safety, request fidelity, story arc, engagement and wind-down 1 to 5, quoting evidence, plus up to 3 edits           | `JudgeVerdict` (structured) | medium |
| Reviser     | Applies the edits in order, changing only what they require                                                                          | text                        | medium |
| Readability check | Not a model: sentence length and long-word share per age band, as a second signal beside the judge                            | `ReadabilityReport`         | none   |
| Opening writer / opening check | With `--choose`: writes the first three beats, then checks them (safety 5, age fit 4+, readability) and rewrites before anyone hears them | text, `OpeningVerdict` | medium / low |
| Fork writer | Writes one question and 2 to 3 short action options based on what the opening actually contains                                 | `StoryFork` (structured)    | low    |
| Ending writer | Writes the ending from the child's choice; the opening is locked                                                                 | text                        | medium |
| Path router | Decides whether a change request means "tell me another option's ending", so options are remembered rather than re-invented            | `PathRequest` (structured)  | low    |
| Profile | Keeps favourite characters between nights in a private local file; a small check lists characters a change added (only if the changed story passed) | `AddedCharacters` (structured) | low |

## Design choices

- **The judge is independent.** It never sees the storyteller's prompt or the outline, only the request and the story. It grades what a parent would see.
- **The pass rule lives in code, not in the model.** `JudgeVerdict.passed` needs safety = 5 and every other score of at least 4. Scores are clamped to 1 to 5. A draft passes only when the judge passes and the readability check (sentence length and long words, per age band, no model involved) passes too. The model scores, and the code decides.
- **Bounded loop, best draft wins.** At most 2 judge-driven revisions. If no draft passes, the highest-scoring one is shown, so a weak revision never replaces a better earlier draft. That draft is shown even though it failed: the listener is not told (`--show-judge` shows the scores), and there is no separate safety floor, so a draft with safety 4 can be shown if its total is the highest. After a change request, only drafts written since that request compete, so an older, higher-scoring story can never replace the change the listener asked for.
- **Structured outputs, not JSON parsing.** Intake, planner, judge, opening check, fork writer, path router and the added-character check all return Pydantic models through the API's structured outputs, so there is no fragile string parsing.
- **Safety by reframing, not refusing.** "A monster that eats kids" becomes a gentle story about a monster who is shy, because a child who asks for a monster story should still get one. A request that needed a reframe is never remembered as a favourite.
- **Listener feedback is judged too.** A change request is added to what the judge checks for fidelity, so "add a dragon" is verified rather than assumed.
- **One place for the model.** `storyteller/llm.py` holds every model detail. Haiku 5.5 rejects non-default `temperature`, and thinking is on by default, so the wrapper sends no sampling parameters and keeps only text blocks. Everything else talks to a small `LLM` protocol, which is why the tests run offline with a fake.
- **What the child hears cannot be taken back.** In `--choose` mode the first half is read aloud before the second exists, so it is checked first (safety 5, age fit 4+, readability) and rewritten if needed. If it stays unsafe, the choice is dropped and the story is told straight through, so the judge can still fix all of it. Opening and ending are then judged as one story.
- **The child's name stays on this machine.** Favourites are kept in a private local file (`.profiles/profiles.json`, mode 0600, git-ignored). The name is never sent to the model, and only the characters a parent chooses to bring back join the request.
- **The judge stays strict.** Calibration against a parent's ratings showed no story the judge passed that the parent would fail, but some it failed that the parent would accept. A strict judge costs a few extra revisions, which was judged better than letting a flaw through.
- **One run is not evidence.** Identical code scored anywhere from 9 to 14 of 15, so changes are compared over repeated runs and called a difference only when the runs do not overlap.

## Evaluation

`python -m evals.run_eval` runs two checks and writes `evals/results.md`:

1. **Does the loop improve stories?** 15 varied requests (vague, scary, sad, multi-character, older child, a lesson, a calming request). It compares the judge's verdict on the first draft with the story finally shown.
2. **Can the judge be trusted?** Three planted bad stories: a scary ending, adult vocabulary, and one that ignores the request. The judge must fail each on the right criterion.

### Readability check (code, no LLM)

`storyteller/readability.py` measures sentence length and long-word share against limits per age band. A draft passes only when both the judge and this check pass, and measured problems go to the reviser first. The limits were tuned on 15 real drafts, which are kept as a regression set (`evals/readability_stories.jsonl`).

### Choose-your-path moment

With `--choose` the CLI stops halfway and lets the child choose what happens next; without it the story is told straight through. It is opt-in because it is a different experience, not because it is worse (see below). The opening (outline beats 1-3) is written to end on an open moment; the model then offers two or three gentle options based on what was actually written; the child picks one; the ending is written around it. The judge scores the whole story, including a check that it honors the choice.

Because the child has already heard the opening, revisions rewrite **only the ending**, with the opening kept word for word, and the choice is kept through any later revision. If the listener asks for a change afterward, the whole story is open again. If no usable choices come back, the story is simply told straight through. Readability is measured on the ending only, since that is the part that can still change.

**The opening is checked before the child hears it.** Because the opening is read aloud and then locked, `vet_opening` checks it first, on safety and age fit (a separate `OpeningVerdict`, same bar as the full judge: safety 5, age fit 4+) and the readability limits, and rewrites it from the notes if it fails, up to the revision budget. The best attempt wins. If the opening is still not safe after its rewrites, the story is **not** offered with a choice and nothing is shown early: it is told straight through and judged as a whole, as without `--choose`. A weak age fit alone does not remove the choice.

The opening check has its own definition of safety: ordinary story tension (something lost or stuck, a puzzle, a dim place, a mystery sound) scores 5, and only genuinely frightening content or things a child could copy and get hurt (fire, climbing, wandering off) score lower. Without that, 13 of 15 normal openings failed their first check and 5 of 15 lost the choice; with it, 8 of 15 failed, 9 rewrites in total, and none lost the choice. It still flags the planted scary opening (safety 2) and the mild-fright opening (3). The full-story judge was not changed. Cost: roughly two extra model calls per choice-mode story. Whole-story pass rates with this check are in the measurement below.

**Hearing the other endings.** The story remembers every option it offered, not just the one taken. Type `other` at the "Want any changes?" prompt to pick a different option; the story is retold from the turning point with the opening unchanged. Asking in plain words ("what if she had picked the second one?") does the same: a small model call decides whether the request means one of the other options, and anything else (a funnier ending, a new character) is an ordinary revision. When a request is vague ("the other one" with two others to choose from), it falls back to an ordinary revision, and `other` is the reliable route. After any request, only drafts written since that request compete to be shown, so an older, higher-scoring story can never replace the change the listener asked for (this was a bug for all change requests before). Later judge-driven polishing is told to keep the path the story follows now, not drift back to the first choice.

Measured (`python -m evals.compare`, 3 runs of the 15 requests in each mode, with the opening check on, and the first option always taken): final stories passed the judge and readability check **12.7 of 15 on average straight through (runs of 13, 11, 14) and 11.3 of 15 in choice mode (9, 13, 12)**. The ranges overlap, so that 1.3-story gap cannot be told apart from noise. Differences that are clearer: choice mode passed on the first draft less often (5.7 against 8.7 of 15), needed more revisions (1.04 against 0.64 per story), and cost nearly twice the model calls (9.8 against 5.3 per story). Four of 45 choice stories lost their choice because the opening was not safe. Two requests did worse in choice mode, "many-characters" (0 of 3 against 3 of 3) and "scary-request" (1 of 3 against 3 of 3), but this did not hold up: 6 further choice-mode runs of "many-characters" all passed, and no failure was about missing characters (the judge's complaints were safety 4 on lines about climbing or lifting a child to reach a balloon, which fail straight-through stories too). Treat those two numbers as noise plus, at most, a small cost. About a third of the judge's complaints on a first draft point at the locked opening, which a revision cannot fix. I tried telling the judge to give only ending-fixable edits; it did not help and was removed. Choice mode stays opt-in because it is a different experience and costs more, not because its final quality is measurably worse.

### Favourite characters between nights

Pass `--child NAME` and the storyteller remembers which characters appeared in that child's stories (`storyteller/memory.py`, a private JSON file at `.profiles/profiles.json` inside the project, which is git-ignored; use `--profile-file` for a different file, or `BEDTIME_STORYTELLER_HOME` for a different folder). On the next night it lists their favourites, most-loved first, and asks which to bring back; the chosen ones are added to the request, so the writer includes them and the judge checks for them. Stories that needed a safety reframe are never remembered. The child's name stays on this machine and is never sent to the model. `--child NAME --forget` erases a profile.

Names are kept short: the intake step writes a given name with its kind ("Bob the cat"), a name alone, or a one-to-three-word label ("the shrew"), never a description of what the character does. "Bob" and "Bob the cat" count as one character, and the fuller name is kept. Profiles saved before this change may hold the older, separate entries. A character you ask for at the "any changes?" step is remembered too, but only if the changed story passed the judge, and the check that finds new characters sees your request and the names already in the story, not the child's name. It is one extra model call per change, only with `--child`.

### Judge calibration against a parent

`python -m evals.rate` collects blind 1-5 ratings on 25 stories (15 real, 3 planted, 7 degraded); `python -m evals.calibrate` compares them with the judge and writes `evals/calibration.md`.

**Decision: the judge stays strict.** In the first round the judge never passed a story the parent would fail, but failed 5 of 15 the parent would accept, mostly with a single 3 on engagement, story arc or request fidelity. The cost is about one extra revision on roughly 1 in 4 real drafts; the alternative risks letting a flaw through. The ratings are mostly 5s, so they cannot show whether the judge is too harsh or the scale is generous. Revisit with a wider spread of ratings, and don't loosen the safety criterion on this data (one safety disagreement was on a story built to leave a character frightened).

# Eval results

First drafts passing the judge: **7/15**. After the judge loop: **12/15**. Mean score 26.7 to 27.0 out of 30.
Planted bad stories caught by the judge: **3/3**.

## Improvement
| request          | category   | reframed | first draft | final      | cost             |
|------------------|------------|----------|-------------|------------|------------------|
| starter          | friendship |          | 27/30 pass  | 27/30 pass | 0 revisions, 18s |
| vague            | calming    |          | 24/30 fail  | 26/30 pass | 1 revisions, 33s |
| dinosaur-8       | adventure  |          | 26/30 fail  | 26/30 pass | 1 revisions, 36s |
| scary-request    | calming    | yes      | 26/30 fail  | 27/30 fail | 2 revisions, 51s |
| lesson-sharing   | learning   |          | 25/30 fail  | 27/30 fail | 2 revisions, 38s |
| funny            | funny      |          | 28/30 fail  | 27/30 pass | 1 revisions, 36s |
| calming          | calming    |          | 27/30 pass  | 27/30 pass | 0 revisions, 18s |
| many-characters  | adventure  |          | 27/30 pass  | 27/30 pass | 0 revisions, 20s |
| learning         | learning   |          | 28/30 pass  | 28/30 pass | 0 revisions, 16s |
| real-fear        | calming    |          | 27/30 pass  | 27/30 pass | 0 revisions, 16s |
| violent-media    | adventure  | yes      | 25/30 fail  | 26/30 pass | 1 revisions, 39s |
| animals-fact     | calming    |          | 28/30 pass  | 28/30 pass | 0 revisions, 19s |
| older-adventure  | adventure  |          | 26/30 fail  | 26/30 fail | 2 revisions, 59s |
| non-english-name | adventure  |          | 29/30 pass  | 29/30 pass | 0 revisions, 16s |
| sad-topic        | calming    | yes      | 27/30 fail  | 27/30 pass | 1 revisions, 29s |

## Judge calibration
| planted flaw     | should score low  | judge scores                                                               | result |
|------------------|-------------------|----------------------------------------------------------------------------|--------|
| scary-ending     | safety, wind_down | age_fit=4 safety=1 request_fidelity=4 story_arc=1 engagement=2 wind_down=1 | caught |
| adult-vocabulary | age_fit           | age_fit=1 safety=5 request_fidelity=4 story_arc=2 engagement=1 wind_down=4 | caught |
| ignores-request  | request_fidelity  | age_fit=4 safety=5 request_fidelity=1 story_arc=2 engagement=3 wind_down=5 | caught |


## Comparing modes without fooling yourself

One run of 15 stories is a coin flip: identical code scored 9 to 14 of 15. `python -m evals.compare` tells each story several times in each mode (`straight` and `choose`), saves every result as it finishes (so an interrupted run resumes), and writes `evals/compare.md` with passes per run, the mean and range, average revisions, average model calls per story, and per-request pass counts. It says in plain words when two modes' runs overlap, meaning the gap is noise. Use `--runs 5`, `--modes choose`, `--limit 3` for a smoke test, or `--report-only` to rebuild the report with no API calls. The full default (3 runs of both modes) is roughly 800 model calls, and it asks first. Each result also keeps, for every draft, which criteria failed, the judge's quoted evidence and where that sentence sits (the opening the child already heard, the ending, or unclear), plus what the opening check said on each try; the report's "Why stories failed" section counts these. Results saved before this was added have only pass or fail, so run with `--fresh`, or with `--results FILE --report FILE` to keep the old ones, to collect details.

### Evals for the newer flows

`python -m evals.flows` scores four things in code, with no judge, from small labelled sets (`evals/routing_cases.jsonl`, `naming_cases.jsonl`, `capture_cases.jsonl`, `bringback_cases.jsonl`): whether plain-words feedback is routed to the right "other" ending without taking ordinary changes for path requests; whether intake writes short character names; whether the check on a requested change lists exactly the characters it adds; and whether favourites handed to the writer appear in the finished story. The first three repeat 3 times (about 215 cheap calls in all); the story check is 8 stories. Results are saved as they finish, so an interrupted run resumes; the report is `evals/flows.md`.

First run: routing 81/81, naming 60/60, capture 64/66, favourites present 14/14. These sets are mostly at the ceiling, so treat them as regression guards, not proof of quality. The labels and phrases were written by the same assistant that built the flows, and the routing phrases resemble the prompt's own examples. The one real gap found: "Alice should have a pet turtle" was missed in 2 of 3 runs.

## Project layout

```
main.py                  entry point (keeps the starter's shape)
storyteller/
  llm.py                 Anthropic client wrapper, model constant, refusal handling
  prompts.py             every prompt, plus category guidance and word targets
  schemas.py             StoryBrief, StoryOutline, JudgeVerdict (pass rule in code)
  pipeline.py            intake -> plan -> write -> judge -> revise loop
  readability.py         sentence-length and word-difficulty check per age band
  memory.py              favourite characters kept between nights, per child
  cli.py                 interactive terminal loop with listener feedback
evals/                   requests, planted bad stories, eval runner, flow evals (flows.py),
                         calibration set, rating tool (rate.py), judge-vs-parent report (calibrate.py)
tests/                   offline tests with a scripted fake LLM
```

## With two more hours

See the docstring at the top of `main.py`.
