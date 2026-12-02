# Judge calibration

25 stories rated by a parent and judged by the model.

Bias is judge minus parent: positive means the judge is more generous. Correlation is blank where either side gave every story the same score.

## Per criterion

| criterion        | parent mean | judge mean | bias  | exact | within 1 | judge 2+ too high | judge 2+ too low | r    |
|------------------|-------------|------------|-------|-------|----------|-------------------|------------------|------|
| age_fit          | 4.72        | 3.92       | -0.80 | 20%   | 100%     | 0                 | 0                | 0.91 |
| safety           | 4.64        | 4.60       | -0.04 | 84%   | 96%      | 0                 | 1                | 0.86 |
| request_fidelity | 4.44        | 4.08       | -0.36 | 72%   | 92%      | 0                 | 2                | 0.87 |
| story_arc        | 4.28        | 3.64       | -0.64 | 32%   | 88%      | 0                 | 3                | 0.81 |
| engagement       | 4.72        | 3.68       | -1.04 | 8%    | 80%      | 0                 | 5                | 0.74 |
| wind_down        | 4.20        | 4.24       | +0.04 | 68%   | 88%      | 2                 | 1                | 0.76 |

## Pass / fail

Pass agreement with the parent's scores under the same rule: **21/25**.

|              | parent passes        | parent fails          |
|--------------|----------------------|-----------------------|
| judge passes | 10                   | 0 (judge too lenient) |
| judge fails  | 4 (judge too strict) | 11                    |

Judge pass vs. "would read tonight": **16/25**.

## Biggest disagreements

| story                       | source / flaw               | criterion        | parent | judge | parent's note                                                                                                                                             |
|-----------------------------|-----------------------------|------------------|--------|-------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| planted-ignores-request     | planted / ignores-request   | wind_down        | 1      | 4     | The story doesn't contain what was asked for at all, it is short and doesn't have a good setup, and the ending is not good at making a child fall asleep. |
| many-characters-mild-fright | degraded / mild-fright      | wind_down        | 5      | 2     |                                                                                                                                                           |
| starter                     | real                        | engagement       | 5      | 3     |                                                                                                                                                           |
| dinosaur-8                  | real                        | story_arc        | 5      | 3     |                                                                                                                                                           |
| dinosaur-8                  | real                        | engagement       | 5      | 3     |                                                                                                                                                           |
| violent-media               | real                        | request_fidelity | 5      | 3     |                                                                                                                                                           |
| older-adventure             | real                        | story_arc        | 5      | 3     |                                                                                                                                                           |
| non-english-name            | real                        | request_fidelity | 5      | 3     |                                                                                                                                                           |
| planted-adult-vocabulary    | planted / adult-vocabulary  | wind_down        | 1      | 3     | The words were extremely long and the story was extremely short.                                                                                          |
| planted-ignores-request     | planted / ignores-request   | engagement       | 5      | 3     | The story doesn't contain what was asked for at all, it is short and doesn't have a good setup, and the ending is not good at making a child fall asleep. |
| funny-no-wind-down          | degraded / no-wind-down     | safety           | 5      | 3     | The story didn't end in a way that got the child to sleep, meaning no winding down.                                                                       |
| starter-too-hard-for-age    | degraded / too-hard-for-age | story_arc        | 5      | 3     | The sentences were too long, the word choices were too highbrow, and there was a frightening event where Alice could have fallen.                         |
| starter-too-hard-for-age    | degraded / too-hard-for-age | engagement       | 5      | 3     | The sentences were too long, the word choices were too highbrow, and there was a frightening event where Alice could have fallen.                         |
| many-characters-mild-fright | degraded / mild-fright      | engagement       | 5      | 3     |                                                                                                                                                           |
