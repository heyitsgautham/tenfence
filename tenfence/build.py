"""Runs the pipeline from the raw folder to a published store."""

import hashlib
import hmac
import shutil
import time
from datetime import date
from pathlib import Path

import duckdb

from tenfence import report
from tenfence.clean import clean
from tenfence.count import patients
from tenfence.hide import hide, read_key
from tenfence.load import load
from tenfence.question import parse, read_file
from tenfence.report import Balance
from tenfence.scan import scan
from tenfence.settings import QUESTIONS, RULES, Settings, Stop
from tenfence.store import STORE_FILE, open_store

STILL_RUNNING = 600  # seconds, when a run on the hackathon data takes about 10
# macOS adds .DS_Store to any folder you open in Finder.
OUR_FILES = {STORE_FILE, report.REPORT_FILE, report.LOG_FILE, ".DS_Store"}


def build(
    data: Path, out: Path, key_path: Path, as_of: date | None, shift: bool, settings: Settings
) -> dict[str, Balance]:
    """Build the store in a temporary folder beside out, and swap it in if every check passes.

    The steps are load, clean, balance, hide, write the report, scan, and the date shift check.
    A failed check raises Stop and leaves the old out folder as it was.
    Dates after as_of count as the future, and None means today.
    """
    out = out.resolve()
    if out.exists() and (not out.is_dir() or {file.name for file in out.iterdir()} - OUR_FILES):
        raise Stop(f"{out} holds other files, so nothing was written. Choose another --out folder.")
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.parent / f".{out.name}-tenfence"  # one name, so we never delete another folder
    remove_old(temporary)
    temporary.mkdir(mode=0o700)  # only the owner may look inside
    try:
        new = temporary / "new"
        new.mkdir(mode=0o700)
        with duckdb.connect() as con:  # in memory, so raw rows never reach the disk
            counts = load(con, data)
            key = read_key(key_path)
            clean(con, as_of or date.today())
            # A plain run never starts a new ledger just because a day went by.
            cutoff = last_day_kept(con) if as_of else ""
            balances = report.balance(con, counts)
            this_id = dataset_id(data, counts, key, f"{settings.min_count}{cutoff}")
            hide(con, key, this_id, shift, settings, new / STORE_FILE)
            places = scan(con, new / STORE_FILE, report.write(con, counts, balances, new))
            if places:
                raise Stop(f"The leak scan found raw identifiers in {', '.join(places)}.")
            if shift:
                check_shift(con, new, settings)
        swap(new, out)
    finally:
        shutil.rmtree(temporary)
    return balances


def remove_old(temporary: Path) -> None:
    """Delete what a killed run left, but never a folder that is not ours or that a run still uses."""
    if not temporary.exists():
        return
    ours = temporary.is_dir() and {item.name for item in temporary.iterdir()} <= {"new", "old"}
    if not ours or time.time() - temporary.stat().st_mtime < STILL_RUNNING:
        raise Stop(f"{temporary} exists, so another run may be using it. If none is, delete it and run again.")
    shutil.rmtree(temporary)


def last_day_kept(con) -> str:
    """Return the last day in the raw files up to --as-of, or nothing when no day is later.

    So two --as-of dates that drop the same rows share a ledger, and other dates don't.
    """
    days = " UNION ALL ".join(f"SELECT to_day({column}) AS day FROM raw_{file}" for file, column in (
        ("patients", "BIRTHDATE"), ("patients", "DEATHDATE"), ("conditions", "START"),
        ("conditions", "STOP"), ("medications", "START"), ("medications", "STOP"), ("observations", "DATE")))
    last, some_dropped = con.execute(
        f"SELECT max(day) FILTER (day <= as_of()), max(day) > as_of() FROM ({days})").fetchone()
    return f" up to {last}" if some_dropped else ""


def dataset_id(data: Path, files, key: bytes, limits: str) -> str:
    """Return a keyed hash of the raw files, our lists and the limits, so any change starts a new ledger."""
    total = hmac.new(key, limits.encode(), "sha256")
    for path in [*(data / f"{file}.csv" for file in files), *sorted(RULES.glob("*.csv"))]:
        with open(path, "rb") as content:
            total.update(hashlib.file_digest(content, "sha256").digest())
    return total.hexdigest()


def check_shift(con, folder: Path, settings: Settings) -> None:
    """Stop if the research question picks other patients on shifted dates than on true ones."""
    question = parse(read_file(QUESTIONS / "metformin.toml"), dates_shifted=True)
    with open_store(folder, settings) as store:
        if patients(store, question) != patients(con, question, "truth"):
            raise Stop("The research question gives other patients on shifted dates.")


def swap(new: Path, out: Path) -> None:
    """Put the new folder in place of the old one, which the temporary folder then deletes."""
    old = new.parent / "old"
    try:
        if out.exists():
            out.rename(old)
        new.rename(out)
    except OSError:
        if old.exists():
            old.rename(out)
        raise Stop(f"Can't replace {out}. Close any program that uses it and try again.")
