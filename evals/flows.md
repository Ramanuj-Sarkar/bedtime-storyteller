# Flow evals

Small labelled sets scored in code. Results vary a little between identical runs, so the cheap checks are repeated; see the per-run counts.

## Routing "other" endings

Does plain-words feedback map to the right option, without taking ordinary changes for path requests?

Correct: **81/81 (100%)**  (per run: 27/27 / 27/27 / 27/27)

| kind | correct | hijacked | missed | wrong option |
|---|---|---|---|---|
| other | 27/27 | 0 | 0 | 0 |
| ambiguous | 6/6 | 0 | 0 | 0 |
| change | 27/27 | 0 | 0 | 0 |
| change-names-option | 12/12 | 0 | 0 | 0 |
| chosen-option | 9/9 | 0 | 0 | 0 |

**Wrong answers** (a hijack means a change request was taken as 'tell another ending'):

None.

## Naming characters

Does intake write short names, with none missed or invented?

Exactly right: **60/60 (100%)**  (per run: 20/20 / 20/20 / 20/20)

Missed characters: 0. Extra or invented: 0. Descriptive names (long, or saying what the character does): 3 of 100 names.

**Cases that went wrong:**

- "a pirate cat named Captain Whiskers and his parrot" (expected ['Captain Whiskers', 'parrot']): ['Captain Whiskers the pirate cat', 'a parrot'] descriptive ['Captain Whiskers the pirate cat']; ['Captain Whiskers the pirate cat', 'a parrot'] descriptive ['Captain Whiskers the pirate cat']; ['Captain Whiskers the pirate cat', 'a parrot'] descriptive ['Captain Whiskers the pirate cat']

## Characters added by a change

Does the check list what a request adds, and only that?

Exactly right: **64/66 (97%)**  (per run: 21/22 / 22/22 / 21/22)

Missed characters: 2. Extra or invented: 0. Descriptive names (long, or saying what the character does): 0 of 40 names.

**Cases that went wrong:**

- "Alice should have a pet turtle" (expected ['turtle']): [] missed ['turtle']; [] missed ['turtle']

## Bringing favourites back

Each favourite is handed to the writer with the request. Appears = its name (or, for 'a wise owl', its noun) is in the finished story.

Stories with every favourite present: **8/8 (100%)**. Favourites present: **14/14 (100%)**. Judge passed the finished story: 8/8 (100%). Average model calls per story: 5.5.

**Missing favourites:**

None.
