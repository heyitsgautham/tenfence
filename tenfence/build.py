"""Runs the pipeline from the raw folder to a published store."""

import hashlib
import hmac
import shutil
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
from tenfence.settings import QUESTIONS, Settings, Stop
from tenfence.store import STORE_FILE, open_store

# macOS adds .DS_Store to any folder you open in Finder.
OUR_FILES = {STORE_FILE, report.REPORT_FILE, report.LOG_FILE, ".DS_Store"}


def build(
    data: Path, out: Path, key_path: Path, as_of: date, shift: bool, settings: Settings
) -> dict[str, Balance]:
    """Build the store in a temporary folder beside out, and swap it in if every check passes.

    The steps are load, clean, balance, hide, write the report, scan, and the date shift check.
    A failed check raises Stop and leaves the old out folder as it was.
    """
    out = out.resolve()
    if out.exists() and (not out.is_dir() or {file.name for file in out.iterdir()} - OUR_FILES):
        raise Stop(f"{out} holds other files, so nothing was written. Choose another --out folder.")
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.parent / f".{out.name}-tenfence"  # one name, so we never delete another folder
    if temporary.exists():  # from a run that was killed
        shutil.rmtree(temporary)
    temporary.mkdir(mode=0o700)  # only the owner may look inside
    try:
        new = temporary / "new"
        new.mkdir(mode=0o700)
        with duckdb.connect() as con:  # in memory, so raw rows never reach the disk
            counts = load(con, data)
            key = read_key(key_path)
            clean(con, as_of)
            balances = report.balance(con, counts)
            hide(con, key, dataset_id(data, counts, key, settings.min_count), shift, settings, new / STORE_FILE)
            places = scan(con, new / STORE_FILE, report.write(con, counts, balances, new))
            if places:
                raise Stop(f"The leak scan found raw identifiers in {', '.join(places)}.")
            if shift:
                check_shift(con, new, settings)
        swap(new, out)
    finally:
        shutil.rmtree(temporary)
    return balances


def dataset_id(data: Path, files, key: bytes, min_count: int) -> str:
    """Return a keyed hash of the raw files and the limit, so a change in either starts a new ledger."""
    total = hmac.new(key, str(min_count).encode(), "sha256")
    for file in files:
        with open(data / f"{file}.csv", "rb") as content:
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
