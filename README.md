# Tenfence

**Count patients without exposing one.**

![Every dot is a patient. 66 have an HbA1c above 5.7 %, and 65 have one above 5.8 %. Subtract the two counts and one patient, in orange, is left.](docs/hero.png)

The usual privacy rule hides counts under 10, so it allows both of these.
Tenfence answers the first and refuses the second, because it checks each new answer against the ones it already gave.

**[Click through the attack in your browser](https://tenfence.vercel.app)**, recorded from the real program.

It turns four raw patient files into one clean, private store, and researchers can only ask it "how many".
All patients here are synthetic.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), and the hackathon data unzipped into `data/`.

```sh
git clone https://github.com/heyitsgautham/tenfence.git
cd tenfence
uv run tenfence run --data data/coherent-clinical-data-csv
```

It takes about 10 seconds, and any folder with the same four files works.

```text
Answer    66 patients
```

No data at hand? `uv run tenfence sample sample` makes 400 test patients, and then `--data sample` works too.

## See it work

| Try | You'll see |
|---|---|
| `uv run tenfence serve --demo --synthetic-store out` | The attack below, in your browser at `http://127.0.0.1:8000` |
| `uv run tenfence serve`, then "Ask something else" | Any question about a diagnosis, drug or lab, without writing code |
| `uv run tenfence break` | 16 bad inputs, and what happens to each |
| `uv run tenfence verify --data data/coherent-clinical-data-csv` | A second program that shares no code reach the same answer |
| `uv run python check/measure_guard.py --store out` | How often ordinary questions leak. 30 of 200 studies with the usual rule, 0 with Tenfence |

![The same twelve questions on both sides. The left side uses only the under-10 rule and gives away one woman, her age and two illnesses. On the right, Tenfence refuses the counts that would.](docs/attack-replay.png)

## Read more

- [The one page](docs/ONE_PAGE.pdf), with the design, the limits and the AI log
- [Every rule, limit and mistake](docs/DETAILS.md), with row counts
- [The manual](docs/USAGE.md), for new questions, the API, refusals, pip and the folder guide

MIT licence.
The data is the Coherent Data Set by MITRE, CC BY 4.0, and it isn't in this repo.
