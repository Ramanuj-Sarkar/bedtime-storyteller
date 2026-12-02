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
