# Tenfence in detail

Gautham Krishna, Dumroo Hackathon 2026, Problem 3.
Tenfence turns four raw patient files into one clean, private store that answers only "how many patients".
It answers the brief's question with **66 patients**.
A second program, which shares only the drug and code lists, agrees.

## Design

**Clean.**
Each of the 1,891,032 rows ends as kept, removed or rejected, and the run stops if the totals don't add up.
Dates become YYYY-MM-DD as written, and drugs get generic names from our own list.
On this data we removed 1,249 repeated rows and rejected none.
We blanked 70 end dates that came before the start, and 2,144 ECG recordings stored as text.
We fixed 25,546 unit labels.
Half are total protein marked g/dL with values of 60 to 80, which only fit g/L.
Trust that label, and 177 patients with diabetes have a protein above 7.5. Fix it, and 153 do.
These are the rules that touched a row in this data.
Every other rule, such as an unknown patient or an impossible date, found 0.
That includes our HbA1c range of 2 to 20 %, so it didn't move the 66.

| Rule | What we do | Rows | Why |
|---|---|---:|---|
| Repeated row | Removed | 1,249 | Every column equals an earlier row |
| Wrong unit label | Repaired | 25,546 | The number is outside our range for its unit and fits exactly one other unit of the lab |
| End date that can't be right | Blanked | 70 | It comes before the start |
| QALY and DALY | Withheld | 46,354 | The two add up to about the patient's age |
| Text that isn't on our list | Withheld | 2,144 | All are ECG recordings, and unlisted text could be a name |

Every lab and drug in this data is on our lists, and no drug has a name and a code that disagree.
If a name and a code were for two different drugs, we would reject the row, because we can't tell which one is wrong.
`out/report.md` lists every rule for bad rows, with its reason and row count, and the 9 patients whose rare race became "other".

**Hide.**
Names, addresses and every ID become made-up IDs from a secret key, so the same key gives the same IDs.
Birth dates and places are dropped.
Each patient's dates move back by the same 1 to 365 days.
We work out ages before the shift, because someone who started at 18 can look 17 after it.
Each run checks that the brief's question picks the same patients on true and shifted dates, and reads every stored text for leaks.

**Break.**
`tenfence break` feeds in 16 bad inputs.
HbA1c of 48 mmol/mol becomes 6.5 %, but 48 labelled % is rejected, because we can't tell what is wrong.

## Several queries that reveal one person

We also built this, although the brief asks only for writing.
In 200 random studies of 15 ordinary questions, with nobody attacking, the under-10 rule alone gave away a small group in 15%.
Tenfence did in none, as expected by design, and it refused 6% of the answers that rule gave.
`check/measure_guard.py` repeats this.

Above 5.7 gives 66 and above 5.8 gives 65, so two safe-looking counts point to one person.
Pairs are not enough either: 27 women + 39 men above 5.7 - 65 above 5.8 = 1.
The method is query auditing, described by Chin and Ozsoyoglu in "Auditing and Inference Control in Statistical Databases", IEEE Trans. Software Eng., 1982.
What we can show is that it catches sums that count one person twice or more, that reply times are even, and the measurement.

Tenfence remembers each study's questions, and refuses if:

1. the group has fewer than 10 people,
2. fewer than 10 people differ from an earlier group, or
3. earlier answers already settle this one, or some way of adding and subtracting them with it counts nobody below zero and leaves 1 to 9 people.

"Everyone" counts as an earlier answer.
All refusals use the same words, so they don't say which rule fired.
A study closes after 15 answers or 40 refusals.

## Limits

- **The store is not anonymous, so it stays with its owner.** Anyone with the raw files can match it back. Diagnosis codes and the days between them were enough for 3,519 of 3,539 patients.
- We store ages of 90 and over as 90 and withhold two scores that gave them away, but the dates in the store still undo the cap for 524 of 525 patients.
- **Refusals can lead to one person.** Here, "meniscus tear with anemia" and "without anemia" are both refused, and "meniscus tear" is 18, so each is 9. "Meniscus tear or childhood asthma, with anemia" is 10, so one person has asthma and anemia but no tear.
- A sum of 10 or more can still cover fewer people, because it can count one person many times. In a test, eight conditions minus "any of the eight" gave 10, from 2 people.
- The guard covers one study on one version of the data, so two people with separate studies can compare notes. It doesn't cover estimates from ranges, or what someone already knows.
- Web replies come at whole seconds, so their speed says little, except when a count takes about a second.
- A broken quote stops the run and names the line.
- It says no to some fair questions. "Men" is refused once the total and "women" are out, and a folder under 20 patients gets no answer.
- With real patients, we could not print both 66 and 65.
- It keeps the raw rows in memory, so that they never touch the disk. This data needs about 2.4 GB, and a much larger folder needs a larger computer.

## Left out, and why

- Plain-English questions through an AI model. A misread question gives a wrong count that looks right.
- Random noise, because the brief wants an exact count.
- Averages, charts and patient lists. Each can leak.
- Logins and hosting. The app runs on the owner's computer only, and just a recorded replay of the attack is online.

## AI log

Gautham Krishna led.
He chose the problem, and had the full guard built when the brief asked only for a paragraph.
He read the main code himself, and had three other models judge it.
When he cut their instructions to a few lines, they found bugs that every earlier review had missed.
He also asked for a check against 123 public entries, which exposed an age leak, and he rejected the first version of the one page as unreadable.

| Model | Used in | What it did |
|---|---|---|
| Claude Opus 5.6 | Claude Code | Drafted the plans, wrote the code, the tests and these documents, and ran the first reviews |
| GPT-6.3 Astra | Codex | Judged the result and tried to break it, twice |
| Gemini Neon | Antigravity | Judged the result and tried to break it, twice |
| Claude Fable 5.2 | Claude Code | Judged the result and tried to break it, twice |

| What the AI got wrong | What caught it | What we changed |
|---|---|---|
| A patient with no birth date was stored as 90 and passed "18 or over". We still got 66, as we do with no age rule. | A made-up test patient with a blank birth date | The age stays blank, and 26 made-up patients test the age, diabetes, cutoff and date rules |
| The guard counted each person once, so four large counts got past it: 84 + 82 + 56 - 218 = 4. | A reviewer, on the hackathon files | It also tries sums that count a person twice or more |
| It planned to search the store's bytes for leaks. That finds 0 of 3,539 addresses, because the store is compressed. | Trying it on a file full of addresses | The scan reads every cell |
| Some refusals came back sooner. After 14 answers, their speed told "0 people" from "1 to 9" in 36 of 36 tries. | A reviewer who timed them | Replies come at whole seconds. The same test is now no better than chance |
| It capped ages at 90 but kept the scores QALY and DALY. They add up to about the age, and showed 91 or more for 414 patients. | LUMEN by UroojAslamm, a public entry here, which withholds them | We withhold both too |

We rejected two of its ideas: answering when a question adds nobody new, which tells "0 people" apart from "1 to 9", and saying that the profile in our demo fits one patient, because it fits two.
