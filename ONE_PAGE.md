# Tenfence on one page

Gautham Krishna, Dumroo Hackathon 2026, Problem 3.
Tenfence turns four raw patient files into one clean, private store that answers only "how many patients".
Asked the brief's question, it says **66 patients**.
A second program agrees. It shares no code, only the drug and code lists.

## Design

**Clean.**
Each of the 1,891,032 rows ends as kept, removed or rejected, and the run stops if the totals don't add up.
Dates become YYYY-MM-DD as written, with no time zone change, and drug names become generic names from our own list.
On this data we removed 1,249 repeated rows and rejected none.
We blanked 70 end dates that came before the start, and 2,144 ECG recordings stored as text.
We fixed 25,546 unit labels.
Half are total protein marked g/dL with values of 60 to 80, which only fit g/L.
Trust that label, and 177 patients with diabetes have a protein above 7.5. Fix it, and 153 do.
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

The brief asks for this in writing, and we also built it.
Statistics calls the method query auditing.
Our own part is using it here and showing the attack.
The idea came from the brief's question.
Above 5.7 gives 66 and above 5.8 gives 65, so two safe-looking counts point to one person.
Pairs are not enough either: 27 women + 39 men above 5.7 - 65 above 5.8 = 1.

Tenfence remembers each study's questions, and refuses if:

1. the group has fewer than 10 people,
2. fewer than 10 people differ from an earlier group, or
3. earlier answers already settle this one, or some way of adding and subtracting them with it counts nobody below zero and leaves 1 to 9 people.

"Everyone" counts as an earlier answer.
All refusals use the same words, so they don't say which rule fired.
A study closes after 15 answers or 40 refusals.

## Limits

- **The store is not anonymous, so it stays with its owner.** Anyone with the raw files can match it back. Diagnosis codes and the days between them were enough for 3,519 of 3,539 patients.
- We store ages of 90 and over as 90, but the dates in the store undo that for 524 of 525 patients.
- **Refusals can lead to one person.** Here, "meniscus tear with anemia" and "without anemia" are both refused, and "meniscus tear" is 18, so each is 9. "Meniscus tear or childhood asthma, with anemia" is 10, so one person has asthma and anemia but no tear.
- A sum of 10 or more can still cover fewer people, because it can count one person many times. In a test, eight conditions minus "any of the eight" gave 10, from 2 people.
- The guard covers one study on one version of the data, so two people with separate studies can compare notes. It doesn't cover estimates from ranges, or what someone already knows.
- Web replies come at whole seconds, so their speed says little, except when a count takes about a second.
- A broken quote stops the run and names the line.
- It says no to some fair questions. "Men" is refused once the total and "women" are out, and a folder under 20 patients gets no answer.
- With real patients, we could not print both 66 and 65.

## Left out, and why

- Plain-English questions through an AI model. A misread question gives a wrong count that looks right.
- Random noise, because the brief wants an exact count.
- Averages, charts and patient lists. Each can leak.
- Logins and hosting. It runs on the owner's computer only.

## AI log

AI agents (Claude) drafted plans, then wrote the code, the tests and this page.
Gautham Krishna chose the problem and approved the plan.
Other AI agents then tried to break it, and the last round used models from three companies.

| What the AI got wrong | What caught it | What we changed |
|---|---|---|
| A patient with no birth date was stored as 90 and passed "18 or over". We still got 66, as we do with no age rule. | A made-up test patient with a blank birth date | The age stays blank, and 26 made-up patients test the age, diabetes, cutoff and date rules |
| The guard counted each person once, so four large counts got past it: 84 + 82 + 56 - 218 = 4. | A reviewer, on the real files | It also tries sums that count a person twice or more |
| It planned to search the store's bytes for leaks. That finds 0 of 3,539 addresses, because the store is compressed. | Trying it on a file full of addresses | The scan reads every cell |
| It kept any text that 10 patients share, so a name typed for 12 people would stay. | A reviewer | Only texts on a shipped list stay |
| Some refusals came back sooner. After 14 answers, their speed told "0 people" from "1 to 9" in 36 of 36 tries. | A reviewer who timed them | Replies come at whole seconds, and the same test does no better than chance |
| It used a standard code for high blood pressure that nobody in this data has. | A separate count on the raw files, 230 and not 0 | The question now uses the code in the files, 59621000 |

We rejected two of its ideas: answering when a question adds nobody new, which tells "0 people" apart from "1 to 9", and saying that the profile in our demo fits one patient, because it fits two.
