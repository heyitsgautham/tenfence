# How Tenfence was built and checked

## Numbers, and the command behind each

| Number | Value | Command |
|---|---|---|
| Patients who answer the brief | 66 | `tenfence run --data PATH` |
| The same with 5.7 counted, or the first day | 68, 70 | the table in `docs/USAGE.md` |
| Patients above 5.8 | 65 | `tenfence serve --demo --synthetic-store out` |
| Repeated rows removed | 1,249, all in observations | `out/report.md` |
| Unit labels fixed | 25,546, half protein and half globulin | `out/report.md` |
| People with diabetes and protein above 7.5 | 177 if the label is trusted, 153 once fixed | `docs/DETAILS.md` |
| Random studies that expose a small group | 30 of 200 with the under-10 rule, 0 with the guard | `check/measure_guard.py --store out` |
| Fair answers the guard costs | 104 of 1,601 | the same |

## Traps in the data

- Dropping the age rule or the diabetes rule still gives 66, so the answer can't show that they work. `tests/edge_people.py` has 26 people for whom each rule matters.
- Total protein says g/dL with values of 60 to 80, and globulin says g/L with values of 2 to 3.5. Converting by the label would make both worse.
- Code 5767-9 is used for the look and the smell of urine, so two values at one time are normal.
- The highest creatinine values are real kidney failure in the data and not a wrong unit, so they stay.
- QALY and DALY from one visit add up to about the patient's age.

## What each round of checking found

| Round | Found | Fixed in |
|---|---|---|
| The second program and the edge people | A blank birth date stored as age 90, and a damaged line that was kept | 5d8cc5d |
| Three blind reviewers | One appended Windows line stopped the run. 84 + 82 + 56 - 218 = 4 got past the guard. An SSN typed as a code reached the report | f4ade2c, afe58e5 |
| A fourth reviewer, with a timer | Refusals for nobody came back faster, 36 of 36 told apart | fe0fd80 |
| Three judges, long instructions | A 7-digit ID stayed in the store, and `a-1` and `A-1` were merged | 88b85e7 |
| The same three, a few lines of instructions | A combination tablet named after one drug lost the patient in both programs, and `--as-of` kept old refusals | 83f7bf6 |
| Two last rounds | The ledger followed the working folder, a repeated bad row was logged wrongly, and `verify` compared sizes and not people | 216fc44, 93c6601 |

## Known limits that nobody closed

- Refusals can lead to one person. "Meniscus tear with anemia" and "without" are refused, "tear" is 18, and "tear or childhood asthma, with anemia" is 10.
- A mix that totals 10 can cover 2 people who are counted many times. `tests/test_guard.py` records it.
- Separate studies can be compared, because there are no logins.
- Anyone with the raw files can match 3,519 of 3,539 patients in the store.

## How to check it again

```sh
uv run pytest
uv run tenfence run --data PATH --study fresh
uv run tenfence verify --data PATH
uv run tenfence break
uv run python check/replay_page.py --store out
```

`--study fresh` matters after a rule changes, because an old study stops when its answers no longer hold.
