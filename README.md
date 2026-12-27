# Tenfence

Tenfence reads four raw patient files, cleans them, hides who the patients are, and saves the result in one private store.
Researchers can only ask it "how many patients", and they never see a record.
It refuses a count when that count points to fewer than 10 people, alone or when added to and subtracted from the counts it already gave in the same study.

![The same twelve questions on both sides. The left side uses only the under-10 rule, and 66 - 65 = 1 gives away one woman, her age and two illnesses. The right side is Tenfence, where no count singles her out.](docs/attack-replay.png)

Both sides get the same questions in this replay.
On the left, every count is 10 or more, and still two of them single out one person.
All patients are synthetic.

[ONE_PAGE.md](ONE_PAGE.md) holds the design, its limits and the AI log.

## Set it up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches a suitable Python if you don't have 3.12 or later.

```sh
git clone https://github.com/heyitsgautham/tenfence.git
cd tenfence
uv sync
```

Unzip the hackathon data into a folder called `data`, so that `data/coherent-clinical-data-csv/patients.csv` exists.
Git ignores that folder.

## Run it

```sh
uv run tenfence run --data data/coherent-clinical-data-csv
```

It took under 10 seconds on a MacBook, and it prints this:

```text
Rows      patients  conditions  medications  observations
read         3,539      35,874      371,210     1,480,409
kept         3,539      35,874      371,210     1,479,160
removed          0           0            0         1,249
rejected         0           0            0             0
balance         ok          ok           ok            ok

Leak scan          passed
Date shift check   same patients with true and shifted dates

Question  Patients who started metformin at age 18 or over, have type 2 diabetes
          (44054006) on any date, and have at least 1 HbA1c result above 5.7 %
          on a later day than the start.
Answer    66 patients
```

`--data` takes any folder with the same four files.
The run writes three files to `out/`:

| File | What it holds |
|---|---|
| `clean.duckdb` | The clean store. It stays with the data owner |
| `report.md` | Every rule that rejects, removes, repairs or blanks something in a row, why we have it, and how many rows it changed. It also counts what we kept as it was, and the patients whose rare race or ethnicity became "other" |
| `row_log.csv` | One line each time one of those rules touched a row, with the rule's name and never the value |

A line with a broken quote stops the run and names the file and the line, because we can't tell where the next rows begin.
Dates must start with YYYY-MM-DD. We reject a row dated 01/05/2016, because that could be two different days.
The secret key and the record of past questions sit in `.tenfence/`.

### Which rules move the answer

On the hackathon data, the age rule and the diabetes rule change nothing, so 66 alone can't show that they work.
We therefore made up 26 test people, and there each change moves the answer.

| Change to the question | Hackathon data | Test people |
|---|---:|---:|
| None | 66 | 14 |
| No age rule | 66 | 17 |
| No diabetes rule | 66 | 16 |
| HbA1c of 5.7 counts too | 68 | 16 |
| A test on the start day counts too | 70 | 16 |
| A test on any date counts | 70 | 18 |

`uv run pytest tests/test_answers.py` checks the last column.

### With pip

This needs Python 3.12 or later.
Run these inside the cloned folder, and drop `uv run` from every other command on this page.
For the tests, run `pip install pytest==9.2.0 httpx==0.29.0` first.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
tenfence run --data data/coherent-clinical-data-csv
```

Keep the `-e`, because the questions and the second program stay in the cloned folder.

### Without the data

`sample` writes 400 made-up patients with plenty of bad rows, and `run` works on them too.

```sh
uv run tenfence sample sample
uv run tenfence run --data sample --out out-sample
```

## Every other command

| Command | What it does |
|---|---|
| `uv run tenfence ask questions/diabetes-never-metformin.toml` | Answers or refuses one question |
| `uv run tenfence break` | Feeds in 16 bad inputs and shows the expected and the actual response to each |
| `uv run tenfence verify --data data/coherent-clinical-data-csv` | Counts again with a second program and compares. The two share no code, but both read the same drug and code lists |
| `uv run tenfence attack` | Runs the attack from the picture on made-up patients, as text |
| `uv run tenfence serve` | Starts the question page and the API on `http://127.0.0.1:8000`. Add `--port 8100` to use another port |
| `uv run tenfence serve --demo` | Adds the replay from the picture, on made-up patients |
| `uv run tenfence serve --demo --synthetic-store out` | The same replay on your own store, as in the picture. Only for made-up patients |
| `uv run python check/measure_guard.py --store out` | Measures what the guard stops and what it costs, in about 35 seconds |
| `uv run pytest` | Runs the tests, which never need the hackathon data |

`uv run tenfence run --help` lists the options, such as `--no-shift` to keep true dates.

## Ask a new question

A question is a small text file.
Save this as `questions/mine.toml`:

```toml
[[has]]
diagnosis = "44054006"   # type 2 diabetes

[[has]]
lab = "72166-2"          # smoking status
is = "Never smoker"
```

```sh
uv run tenfence ask questions/mine.toml --study mine
```

```text
Question  Patients who have type 2 diabetes (44054006) on any date and have at
          least 1 smoking status result of "Never smoker" on any date.
Answer    229 patients
```

Read the English sentence, because it says what the program understood.
[questions/template.toml](questions/template.toml) shows every field.
The codes, drug names and units it knows are in [tenfence/rules](tenfence/rules).
It takes no question about QALY or DALY, because those two scores add up to about the patient's age, and we store no exact age from 90 up.
`verify` has its own list of HbA1c units in [check/plain_check.py](check/plain_check.py), so an HbA1c unit that you add to `units.csv` needs the same edit there.
`--study mine` starts a fresh record, so your earlier questions don't count against this one.

The API takes the same question as JSON while `serve` is running:

```sh
curl -X POST http://127.0.0.1:8000/count -H "Content-Type: application/json" -d '{"has": [{"diagnosis": "44054006"}]}'
```

You can also try it in the browser at `http://127.0.0.1:8000/docs`, which needs internet to load.

## When a count is refused

A refusal is normal, and it's what the program is for.
After the research question, ask it again with a cutoff of 5.8:

```sh
uv run tenfence ask questions/above-5-8.toml --explain
```

```text
Question  Patients who started metformin at age 18 or over, have type 2 diabetes
          (44054006) on any date, and have at least 1 HbA1c result above 5.8 %
          on a later day than the start.
Answer    No count given. This answer could point to fewer than 10 people, alone
          or with earlier answers, or earlier answers already settle it.

Owner only, so don't share this part.
1 person is in only one of these two groups:
66  Patients who started metformin at age 18 or over, have type 2 diabetes
          (44054006) on any date, and have at least 1 HbA1c result above 5.7 %
          on a later day than the start.
65  this question
```

A researcher sees only the first part, and every refusal has the same words.
`--explain` is for the owner at the command line, and the web page and API don't have it.

- "Men" is refused once the total and "women" are out, because the total minus the women already gives the men.
- A question that nobody or almost everybody fits is refused too.
- A folder with fewer than 20 patients can't get an answer, because both the group and the people outside it must be at least 10.
- A study closes after 15 answers or 40 refusals. Old questions still get their old reply, and `--study NAME` starts a new study.
- If `run` refuses the research question on your folder, `verify` still says whether both programs agree. It hides the number only when it is under 10, so keep its output to yourself.

The web page and the API reply only at whole seconds, one count at a time, so the speed of a refusal says little about the reason.
The limits are in [tenfence/rules/settings.toml](tenfence/rules/settings.toml).
Use `run` again after you change the 10.

## What the guard stops, and what it costs

`check/measure_guard.py` plays 200 random studies of 15 ordinary questions on your store, and nobody in them attacks.
A separate solver then looks for a group of 1 to 9 people that the answers give away.
This is the result on the hackathon data:

| | Only the under-10 rule | Tenfence |
|---|---:|---:|
| Studies that give away a small group | 30 of 200 | 0 of 200 |
| Questions answered | 1,601 | 1,497 |

So the simple rule leaks in 15% of the studies, and the guard refuses 104 of its 1,601 answers, or 6%.
Read it with care.
The guard is built to refuse such sums, so the 0 is what we expect and no surprise.
In all 30 studies, one answer minus another was enough, so this says nothing about longer sums.
Random questions are not real studies either.

## Exit codes

| Code | Meaning |
|---:|---|
| 0 | Answered, or done |
| 2 | Bad input or a failed check. A `run` that fails a check leaves the old `out/` as it was. If only the question stops, because the rules changed after earlier answers, the new `out/` is already in place |
| 3 | The count was refused, or the study is closed |

## What is in the folder

| Path | What it holds |
|---|---|
| `tenfence/cli.py` | The commands |
| `tenfence/build.py` | The pipeline from start to end, which calls the next five files |
| `tenfence/load.py`, `clean.py`, `hide.py` | Read the files, apply the cleaning rules, swap identifiers for made-up IDs and shift dates |
| `tenfence/scan.py`, `report.py` | Check that no identifier got out, and write the report and the row log |
| `tenfence/question.py`, `count.py` | Check a question, read it back in English, and find who fits |
| `tenfence/guard.py`, `ledger.py` | Decide on a refusal, and remember each study's questions |
| `tenfence/api.py`, `page.html` | The web page and the API |
| `tenfence/attack.py`, `broken.py`, `madeup.py` | The attack, the bad inputs and the made-up patients |
| `tenfence/rules/` | Units, drug names, diagnosis names, allowed texts and the limits, as tables you can edit |
| `questions/` | The research question, 12 more, and the template |
| `check/` | The second program, and the measurement of the guard |
| `tests/` | The tests |

The code is under the MIT licence.
The data is the Coherent Data Set by MITRE, under CC BY 4.0, and this repo doesn't include it.
