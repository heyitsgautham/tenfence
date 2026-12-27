# Tenfence on one page

Gautham Krishna, Dumroo Hackathon 2026, Problem 3.
Tenfence turns four raw patient files into one clean, private store that answers only "how many patients".
Asked the brief's question, it says **66 patients**.
A second program that shares no code with it also gets 66.

## Design

**Clean.**
Each of the 1,891,032 rows ends as kept, removed or rejected, and the run stops if the totals don't add up.
Dates become YYYY-MM-DD as written, with no time zone change, and drug names become generic names from our own list.
On this data we removed 1,249 repeated rows and rejected none.
We blanked 70 end dates that came before the start, and 2,144 ECG recordings stored as text.
We fixed 25,546 unit labels.
Half are total protein marked g/dL with values of 60 to 80, which only fit g/L.
Trust that label, and 177 patients with diabetes have a protein above 7.5. Fix it, and 153 do.
`out/report.md` lists every rule with its reason and row count.

**Hide.**
Names, addresses and every ID become made-up IDs from a secret key, so the same key gives the same IDs.
Birth dates and places are dropped.
Each patient's dates move back by the same 1 to 365 days.
We work out ages before the shift, because someone who started at 18 can look 17 after it.
Each run checks that true and shifted dates pick the same patients, and reads every text cell of the store for leaks.

**Break.**
`tenfence break` feeds in 16 bad inputs.
HbA1c of 48 mmol/mol becomes 6.5 %, but 48 labelled % is rejected, because we can't tell what is wrong.

## Several queries that reveal one person

The brief asks for this in writing.
We also built it, as our own feature.
The idea came from asking the brief's question twice.
Above 5.7 gives 66 and above 5.8 gives 65, so two counts that look safe point to one person.
Checking pairs is not enough either: 27 women + 39 men above 5.7 - 65 above 5.8 = 1.

Tenfence remembers each study's questions, and refuses if:

1. the group has fewer than 10 people,
2. fewer than 10 people differ from an earlier group, or
3. earlier answers already settle this one, or some way of adding and subtracting them with it leaves 1 to 9 people.

"Everyone" counts as an earlier answer.
All refusals use the same words, so they don't say which rule fired.
A study closes after 15 answers or 40 refusals.

## Limits

- **The store is not anonymous, so it stays with its owner.** Anyone with the raw files can match it back. Diagnosis codes and the days between them were enough for 3,519 of 3,539 patients.
- We store ages of 90 and over as 90, but the dates in the store undo that for 524 of 525 patients.
- Refusals can add up. If women are refused, men are refused and both together are 18, then it's 9 and 9.
- The guard covers one study on one version of the data. Two people with separate studies can still compare notes.
- It doesn't cover estimates from ranges, or what someone already knows about a patient.
- It says no to some fair questions. "Men" is refused after "women", and a folder under 20 patients gets no answer.
- On real patients, we could not print 66 and 65 side by side as we do here.

## Left out, and why

- Questions in plain English through an AI model. A wrong reading gives a wrong count that looks right, so we read the question back in English instead.
- Random noise on counts, because the brief wants one exact number.
- Averages, charts and patient lists, because each is a new way to leak.
- Logins and hosting. It runs on the owner's computer only.
- Ranges for every lab, because a guessed range could throw away good results.

## AI log

AI agents (Claude) drafted plans, then wrote most of the code, the tests and this page.
Gautham Krishna chose the problem and approved the plan.
Three other agents reviewed the result without seeing our reasoning, and tried to break it.

| What the AI got wrong | What caught it | What we changed |
|---|---|---|
| A patient with no birth date was stored as 90 and passed "18 or over". We still got 66, as we do with no age rule. | A made-up test patient with a blank birth date | The age stays blank, and 26 made-up patients test each part of the question |
| The guard counted each person once, so four large counts got past it: 84 + 82 + 56 - 218 = 4. | A reviewer, on the real files | It also tries sums that count a person twice or more |
| It said only globulin had wrong units. | A second AI plan, checked on the raw rows | Protein had 12,773 wrong labels too, and both are fixed |
| It planned to search the store's bytes for leaks. That finds 0 of 3,539 addresses, because the database compresses text. | Trying it on a file full of addresses | The scan reads every cell |
| It kept any text that 10 patients share, so a name typed for 12 people would stay. | A reviewer | Only texts on a shipped list stay |
| Its leak scan stopped a good run, because a patient called Spelling matched a word in our own report. | A reviewer's made-up folder | It doesn't search our report for surnames alone |
| It used a standard code for high blood pressure that nobody in this data has. | A separate count on the raw files, 230 and not 0 | The question now uses the code in the files, 59621000 |

We rejected two of its ideas: answering when a question adds nobody new, which tells "0 people" apart from "1 to 9", and saying that the profile in our demo fits one patient, because it fits two.
