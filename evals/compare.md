# Mode comparison

Final pass = the story finally shown passed the judge and the readability check. First pass = the very first draft did.

## Summary

| mode     | stories | final passes per run  | mean passes | range | sd  | first-draft passes (mean) | avg revisions | avg model calls | avg words |
|----------|---------|-----------------------|-------------|-------|-----|---------------------------|---------------|-----------------|-----------|
| straight | 45      | 13/15 / 11/15 / 14/15 | 12.7        | 11-14 | 1.2 | 8.7                       | 0.64          | 5.3             | 470       |
| choose   | 45      | 9/15 / 13/15 / 12/15  | 11.3        | 9-13  | 1.7 | 5.7                       | 1.04          | 9.8             | 428       |

**The runs overlap (straight 11-14, choose 9-13), so the 1.3-story gap in the means cannot be told apart from noise.**

- choose: 4 of 45 stories lost the choice because the opening was not safe

## Per request: how often the final story passed

| request          | straight | choose |
|------------------|----------|--------|
| starter          | 2/3      | 2/3    |
| vague            | 1/3      | 2/3    |
| scary-request    | 3/3      | 1/3    |
| calming          | 3/3      | 3/3    |
| many-characters  | 3/3      | 0/3    |
| lesson-sharing   | 3/3      | 3/3    |
| dinosaur-8       | 3/3      | 2/3    |
| animals-fact     | 3/3      | 3/3    |
| funny            | 3/3      | 2/3    |
| learning         | 3/3      | 3/3    |
| violent-media    | 2/3      | 2/3    |
| real-fear        | 3/3      | 3/3    |
| non-english-name | 2/3      | 3/3    |
| sad-topic        | 3/3      | 3/3    |
| older-adventure  | 1/3      | 2/3    |
