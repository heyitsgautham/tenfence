"""Checks that every row is accounted for, and writes report.md and row_log.csv."""

from dataclasses import dataclass
from pathlib import Path

from tenfence.clean import COUNTED_ONLY, RULES
from tenfence.ledger import Reply
from tenfence.load import FileCount
from tenfence.settings import Stop
from tenfence.store import make_table

REPORT_FILE = "report.md"
LOG_FILE = "row_log.csv"


@dataclass(frozen=True)
class Balance:
    """Where the rows of one file went, so read = kept + removed + rejected."""

    read: int  # includes unreadable lines
    kept: int
    removed: int
    rejected: int  # includes unreadable lines


def balance(con, counts: dict[str, FileCount]) -> dict[str, Balance]:
    """Count the rows per file, and raise Stop if a file does not add up."""
    balances = {}
    for file, count in counts.items():
        unreadable = len(count.unreadable)
        kept = con.execute(f"SELECT count(*) FROM clean_{file}").fetchone()[0]
        removed, rejected = con.execute(
            "SELECT count(*) FILTER (action = 'removed'), count(*) FILTER (action = 'rejected') "
            "FROM row_log WHERE file = ?", [file]).fetchone()
        if count.rows != kept + removed + rejected:
            raise Stop(f"The rows of {file}.csv don't add up. Read {count.rows:,}, kept {kept:,}, "
                       f"removed {removed:,}, rejected {rejected:,}.")
        balances[file] = Balance(count.rows + unreadable, kept, removed, rejected + unreadable)
    return balances


def table(balances: dict[str, Balance]) -> str:
    """Return the row table that `run` prints."""
    lines = ["Rows    " + "".join(f"  {file}" for file in balances)]
    for field in ("read", "kept", "removed", "rejected"):
        lines.append(f"{field:<8}" + "".join(
            f"  {getattr(row, field):>{len(file)},}" for file, row in balances.items()))
    # balance() stops the run when a file does not add up, so every file is ok here.
    lines.append("balance " + "".join(f"  {'ok':>{len(file)}}" for file in balances))
    return "\n".join(lines)


def write(
    con, counts: dict[str, FileCount], balances: dict[str, Balance], folder: Path
) -> list[Path]:
    """Write report.md and row_log.csv into folder, and return their paths for the scan."""
    report, log = folder / REPORT_FILE, folder / LOG_FILE
    # The log says where a row is and which rule touched it, and never what the row holds.
    make_table(con, "unreadable", {"file": "TEXT", "line": "BIGINT"},
               [(file, line) for file, count in counts.items() for line in count.unreadable])
    con.sql("""
        FROM row_log UNION ALL
        SELECT file, line, 'line', 'rejected', 'unreadable_line', '', NULL FROM unreadable
        ORDER BY file, position_kind, position, rule""").write_csv(str(log))

    touched = dict(con.execute(
        "SELECT file || rule, count(*) FROM row_log GROUP BY ALL").fetchall())
    rules = ["| File | Rule | What we do | Rows | Why |", "|---|---|---|---:|---|"]
    for file, count in counts.items():
        rules.append(f"| {file} | `unreadable_line` | rejected | {len(count.unreadable):,} "
                     "| The line has the wrong number of columns or broken characters. |")
        rules += [f"| {file} | `{rule.name}` | {rule.action} | {touched.get(file + rule.name, 0):,} "
                  f"| {rule.why} |" for rule in RULES[file] if rule.action != "noted"]

    # A code we don't know could be anything, so print how many there are and never the code itself.
    noted = [(rule.name, file, f"clean_{file} WHERE {rule.when}",
              f"{rule.why} `{LOG_FILE}` lists the rows.")
             for file in counts for rule in RULES[file] if rule.action == "noted"]
    counted = ["| Item | File | Count | Different codes | What it means |", "|---|---|---:|---:|---|"]
    for item, file, where, why in COUNTED_ONLY + noted:
        rows, codes = con.execute(f"SELECT count(*), count(DISTINCT code) FROM {where}").fetchone()
        counted.append(f"| `{item}` | {file} | {rows:,} | {codes:,} | {why} |")
    counted += [f"| `extra_column` | {file} | {count.extra_columns:,} | | "
                "Columns we don't know and ignore. |"
                for file, count in counts.items()]

    report.write_text("\n".join([
        "# Tenfence report", "",
        "This report is for the data owner, because it counts rows exactly, also small numbers of them.",
        "In particular, one row in patients.csv is one patient.", "",
        "## Rows in each file", "", "```text", table(balances), "```", "",
        "## What each rule did", "",
        "The first rule that rejects or removes a row wins, so each row is counted there once.",
        "A kept row can have more than one repair.",
        f"`{LOG_FILE}` lists every row.",
        "The limits behind `value_out_of_range` are in `rules/units.csv`, each with its source or a note "
        "that it is our own.", "",
        *rules, "",
        "## Also counted", "",
        "We change none of these except the rare values.", "", *counted, "",
        "## Checks", "",
        "The leak scan passed, and so did the date shift check if dates were shifted.",
        "A run that fails a check never publishes this folder.", "",
    ]), "utf-8")
    return [report, log]


def add_reply(folder: Path, reply: Reply) -> None:
    """Add the research question and its reply to the end of report.md."""
    answer = f"{reply.count} patients" if reply.status == "answered" else reply.message
    with open(folder / REPORT_FILE, "a", encoding="utf-8") as file:
        file.write(f"\n## Research question\n\n{reply.question}\n\nAnswer: {answer}\n")
