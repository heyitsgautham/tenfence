# Tenfence

Tenfence reads four raw patient files, cleans them, hides who the patients are, and saves the result in one private store.
Researchers can only ask it "how many patients", and they never see a record.
It refuses a count when that count points to fewer than 10 people, alone or when added to and subtracted from the counts it already gave.

![The same twelve questions on both sides. The left side uses only the under-10 rule, and 66 - 65 = 1 gives away one woman, her age and two illnesses. The right side is Tenfence, which gives nothing away.](docs/attack-replay.png)

Both sides get the same questions in this replay.
On the left, every count is 10 or more, and still two of them single out one person.
All patients are synthetic.

[ONE_PAGE.md](ONE_PAGE.md) holds the design, its limits and the AI log.

## Set it up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches Python 3.12 if you don't have it.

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

It took about 9 seconds on a MacBook, and it prints this:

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
| `report.md` | Every cleaning rule, why we have it, and how many rows it changed |
| `row_log.csv` | One line for each row we rejected, removed, repaired or blanked, with the reason and never the value |

The secret key and the record of past questions sit in `.tenfence/`.

### With pip

This needs Python 3.12 or later.
Run these inside the cloned folder, and drop `uv run` from every other command on this page.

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
| `uv run tenfence verify --data data/coherent-clinical-data-csv` | Counts again with a second program that shares no code, and compares |
| `uv run tenfence attack` | Runs the attack from the picture on made-up patients, as text |
| `uv run tenfence serve` | Starts the question page and the API on `http://127.0.0.1:8000` |
| `uv run tenfence serve --demo` | Adds the replay from the picture, on made-up patients |
| `uv run tenfence serve --demo --synthetic-store out` | The same replay on your own store, as in the picture. Only for made-up patients |
| `uv run pytest` | Runs the tests, which never need the real data |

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
`--study mine` starts a fresh record, so your earlier questions don't count against this one.

The API takes the same question as JSON while `serve` is running:

```sh
curl -X POST http://127.0.0.1:8000/count -H "Content-Type: application/json" -d '{"has": [{"diagnosis": "44054006"}]}'
```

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

- "Men" is refused after "women", because the total minus the women already gives the men.
- A question that nobody or almost everybody fits is refused too.
- A folder with fewer than 20 patients can't get an answer, because both the group and the people outside it must be at least 10.
- A study closes after 15 answers or 40 refusals. Old questions still get their old reply, and `--study NAME` starts a new study.
- If `run` refuses the research question on your folder, `verify` still says whether both programs agree, without showing the number.

The three limits are in [tenfence/rules/settings.toml](tenfence/rules/settings.toml).
Use `run` again after you change the 10.

## Exit codes

| Code | Meaning |
|---:|---|
| 0 | Answered, or done |
| 2 | Bad input or a failed check. A failed `run` leaves the old `out/` as it was |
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
| `check/` | The second program |
| `tests/` | The tests |

The code is under the MIT licence.
The data is the Coherent Data Set by MITRE, under CC BY 4.0, and this repo doesn't include it.
