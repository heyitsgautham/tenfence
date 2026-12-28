# Log

Newest first. One entry per session.

## 2026-12-28 Tenfence, from the brief to the final version

Agent: Claude Opus 5.6, plus Opus 5.6 subagents as planners, builders and reviewers, and Claude Fable 5.2, GPT-6.3 Astra and Gemini Neon as judges.

What was done
- Built the pipeline, the guard, the page, the second program and the tests, 1d4149a to 54ba246.
- Closed what three blind reviews found, f4ade2c to 741c724: mixed line endings, IDs typed as codes, and four counts that exposed one patient.
- Gave every web reply the same minimum time, fe0fd80, `tenfence/api.py`.
- Closed what the judges found, 88b85e7, 83f7bf6, 216fc44 and 93c6601. The largest were IDs of any length typed as codes, a drug whose code and name disagree, and a ledger that reset when run from another folder.
- Withheld QALY and DALY, 876f318, an idea from the public entry LUMEN by UroojAslamm.
- Measured the guard on 200 random studies, e7e19ab, `check/measure_guard.py`.
- Cut the README and the one page down and moved the manual to `docs/USAGE.md` and the full limits to `docs/DETAILS.md`, 97d7f32.
- Wrote the replay as one page without a server, 898e9a1, `check/replay_page.py` and `docs/index.html`.
- Closed the last round's findings. A drug row whose name and code are two different drugs is now rejected, in both programs. An ID number under 6 digits blocks a code only on its own patient's row. A change in `tenfence/rules/*.csv` starts a fresh study.

Tried and didn't work
- Searching the store's bytes for leaked names. DuckDB compresses text, so 0 of 3,539 addresses were found in a file that held them all.
- Checking only pairs of answers, and then only sums that count each person once. Both let one patient through.
- Keeping any text that 10 patients share. A name typed for 12 patients stayed.

State now
- Finished. The answer on the hackathon data is 66, 833 tests pass on macOS, and `verify` compares the patients and not only the count.
- The replay in `docs/index.html` is online at https://tenfence.vercel.app. A new version needs a new deploy.
- A second build of the same `--out` folder at the same moment stops with a message and deletes nothing.

Details: logs/2026-12-28-tenfence-build.md
