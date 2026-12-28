"""The commands, the settings, the store's tables and the safe error handler."""

import os
import signal
import subprocess
import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest
from conftest import AS_OF
from test_clean import DRUG, RESULT
from test_load import PATIENT, write_raw

from tenfence import build as building
from tenfence import cli
from tenfence.build import build
from tenfence.ledger import Reply, ask
from tenfence.settings import QUESTIONS, Settings, Stop, load_settings
from tenfence.store import TABLES, open_store


RUN = "import sys; from tenfence import cli; sys.exit(cli.main(['run', '--data', sys.argv[1]]))"


def test_every_command_has_help(capsys):
    for name in ["run", "ask", "serve", "verify", "break", "attack", "sample"]:
        with pytest.raises(SystemExit) as stopped:
            cli.main([name, "--help"])
        assert stopped.value.code == 0
        assert f"tenfence {name}" in capsys.readouterr().out


@pytest.mark.parametrize("command", [
    ["run"],
    ["run", "--data", "x", "--as-of", "27/12/2026"],
    ["ask", "q.toml", "--study", "a b"],
    ["run", "--data", "x", "--as-of", "2026-02-30"],
])
def test_bad_options_exit_2(command):
    with pytest.raises(SystemExit) as stopped:
        cli.main(command)
    assert stopped.value.code == 2


def test_only_the_demo_attacks_another_store(capsys):
    assert cli.main(["serve", "--synthetic-store", "out"]) == 2
    assert "needs --demo" in capsys.readouterr().err


def test_serve_uses_the_port_it_is_given(monkeypatch, capsys):
    asked = []

    def busy(address):
        asked.append(address)
        raise OSError

    monkeypatch.setattr(cli.socket, "create_server", busy)
    assert cli.main(["serve", "--port", "8123"]) == cli.main(["serve"]) == 2
    assert asked == [("127.0.0.1", 8123), ("127.0.0.1", 8000)]
    assert "Port 8123 is already in use" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["serve", "--port", "70000"])


def test_sample_never_writes_into_a_folder_with_files(tmp_path):
    (tmp_path / "patients.csv").write_text("keep me")
    assert cli.main(["sample", str(tmp_path)]) == 2
    assert (tmp_path / "patients.csv").read_text() == "keep me"


def test_an_unexpected_error_never_prints_its_text(monkeypatch, capsys):
    def crash():
        raise duckdb.ConversionException("Could not convert string 'Ann Smith'")

    monkeypatch.setattr(cli, "load_settings", crash)
    assert cli.main(["break"]) == 2
    printed = "".join(capsys.readouterr())
    assert "ConversionException in cli.py" in printed
    assert "Ann" not in printed


def test_exit_code_follows_the_reply(capsys):
    assert cli.show_reply(Reply("answered", 66, "Patients.", None, 14)) == 0
    assert cli.show_reply(Reply("refused", None, "Patients.", "No count given.", 14)) == 3
    assert cli.show_reply(Reply("closed", None, "Patients.", "All used.", 0)) == 3


def test_settings_must_be_whole_numbers_above_0(tmp_path):
    assert load_settings() == Settings(10, 15, 40, 1.0)
    path = tmp_path / "settings.toml"
    good = "min_count = 1\nmax_answers = 1\nmax_refusals = 1\nmin_reply_seconds = 0"
    path.write_text(good)
    assert load_settings(path) == Settings(1, 1, 1, 0)
    for text in ["", "min_count =", good.replace("min_count = 1", "min_count = 0"),
                 good.replace("min_count = 1", "min_count = true"),
                 good.replace("min_count = 1", "min_count = 32768"),
                 good.replace("seconds = 0", "seconds = -1"), good.replace("seconds = 0", "seconds = nan")]:
        path.write_text(text)
        with pytest.raises(Stop):
            load_settings(path)


def test_store_opens_only_with_the_limit_it_was_built_with(tiny_store, tmp_path):
    tiny_store.close()
    with open_store(tmp_path, Settings(10, 15, 40)) as con:
        tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
    assert tables == TABLES.keys()
    with pytest.raises(Stop):
        open_store(tmp_path, Settings(20, 15, 40))
    with pytest.raises(Stop):
        open_store(tmp_path / "missing", Settings(10, 15, 40))


def test_ctrl_c_stops_without_a_traceback(monkeypatch, capsys):
    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "load_settings", interrupt)
    assert cli.main(["break"]) == 2
    assert capsys.readouterr().err == "Stopped.\n"


def test_build_never_deletes_a_folder_that_is_not_ours(edge_folder, tmp_path, settings):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "thesis.txt").write_text("keep me")
    with pytest.raises(Stop, match="holds other files"):
        build(edge_folder, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    assert (tmp_path / "out" / "thesis.txt").read_text() == "keep me"


@pytest.mark.parametrize("check, result", [("scan", ["patients.name_id"]), ("patients", None)])
def test_a_failed_check_leaves_the_old_store(check, result, edge_folder, tmp_path, monkeypatch, settings):
    out = tmp_path / "out"
    build(edge_folder, out, tmp_path / "key", AS_OF, True, settings)
    before = {file.name: file.read_bytes() for file in out.iterdir()}
    assert before.keys() == {"clean.duckdb", "report.md", "row_log.csv"}

    # Either the scan finds a place, or true and shifted dates give two different answers.
    answers = iter([{"P-1"}, {"P-2"}])
    monkeypatch.setattr(building, check, lambda *_: result or next(answers))
    with pytest.raises(Stop):
        build(edge_folder, out, tmp_path / "key", AS_OF, True, settings)
    assert {file.name: file.read_bytes() for file in out.iterdir()} == before
    assert sorted(file.name for file in tmp_path.iterdir()) == ["key", "out"]  # nothing left behind


def test_run_prints_the_balance_and_writes_the_reply(edge_folder, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    command = ["run", "--data", str(edge_folder), "--as-of", str(AS_OF)]
    assert cli.main(command) == 0
    printed = capsys.readouterr().out
    assert "balance " in printed and "Leak scan          passed" in printed
    assert "Answer    14 patients" in printed
    assert "Answer: 14 patients" in (tmp_path / "out" / "report.md").read_text("utf-8")
    assert cli.main([*command, "--no-shift"]) == 0  # the same data and answer, so the study goes on


def test_a_change_in_our_lists_gets_another_dataset_id(edge_folder, tmp_path, monkeypatch):
    monkeypatch.setattr(building, "RULES", tmp_path)
    (tmp_path / "drugs.csv").write_text("word,generic\n")
    before = building.dataset_id(edge_folder, ["patients"], b"k", "10")
    (tmp_path / "drugs.csv").write_text("word,generic\nactos,pioglitazone\n")
    assert building.dataset_id(edge_folder, ["patients"], b"k", "10") != before


def test_other_data_or_another_limit_gets_another_dataset_id(edge_folder, tmp_path):
    for name in ("patients", "conditions"):
        (tmp_path / f"{name}.csv").write_bytes((edge_folder / f"{name}.csv").read_bytes())
    files = ("patients", "conditions")
    same = building.dataset_id(edge_folder, files, b"k", "10")
    assert building.dataset_id(tmp_path, files, b"k", "10") == same
    assert building.dataset_id(tmp_path, files, b"k", "20") != same
    with open(tmp_path / "conditions.csv", "a") as file:
        file.write("\n")
    assert building.dataset_id(tmp_path, files, b"k", "10") != same
    assert building.dataset_id(edge_folder, files, b"other", "10") != same


def test_a_higher_limit_starts_a_new_ledger(edge_folder, tmp_path, research_question):
    statuses = []
    for limit in (10, 20):
        settings = Settings(limit, 15, 40)
        build(edge_folder, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
        with open_store(tmp_path / "out", settings) as con:
            reply = ask(research_question, con, "main", tmp_path / "ledger.db", settings)
            statuses.append(reply.status)
    assert statuses == ["answered", "refused"]  # and not the old answer of 14 again


def test_a_failed_swap_puts_the_old_store_back(tmp_path, monkeypatch):
    out, new = tmp_path / "out", tmp_path / "temporary" / "new"
    out.mkdir()
    (out / "report.md").write_text("old")
    new.mkdir(parents=True)
    rename = Path.rename

    def fail_on_new(self, target):
        if self == new:
            raise OSError
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_on_new)
    with pytest.raises(Stop, match="Can't replace"):
        building.swap(new, out)
    assert (out / "report.md").read_text() == "old"


def test_a_new_run_deletes_only_what_a_killed_run_left(edge_folder, tmp_path, settings):
    left = tmp_path / ".out-tenfence"
    (left / "new").mkdir(parents=True)
    (tmp_path / ".out-tenfence-notes").mkdir()  # not ours
    with pytest.raises(Stop, match="another run may be using it"):  # it is too fresh to delete
        build(edge_folder, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    os.utime(left, (0, 0))
    build(edge_folder, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    assert sorted(file.name for file in tmp_path.iterdir()) == [".out-tenfence-notes", "key", "out"]


@pytest.mark.skipif(os.name != "posix", reason="Windows has no such permissions or signals")
def test_only_the_owner_can_read_our_files(edge_folder, tmp_path):
    subprocess.run([sys.executable, "-c", RUN, str(edge_folder)], cwd=tmp_path, check=True,
                   capture_output=True)
    for path in [tmp_path / "out", tmp_path / ".tenfence", *(tmp_path / "out").iterdir(),
                 *(tmp_path / ".tenfence").iterdir()]:
        assert path.stat().st_mode & 0o077 == 0, path.name


@pytest.mark.skipif(os.name != "posix", reason="Windows has no such permissions or signals")
def test_a_stopped_run_leaves_no_files(edge_folder, tmp_path):
    slow = ("import time; from tenfence import build; "
            "build.clean = lambda *_: (print('ready', flush=True), time.sleep(60)); ")
    running = subprocess.Popen([sys.executable, "-c", slow + RUN, str(edge_folder)], cwd=tmp_path,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert running.stdout.readline() == "ready\n"
    running.send_signal(signal.SIGTERM)
    _, error = running.communicate(timeout=30)
    assert (running.returncode, error) == (2, "Stopped.\n")
    assert [file.name for file in tmp_path.iterdir()] == [".tenfence"]


def test_run_says_when_a_drug_is_not_listed(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    data.mkdir()
    write_raw(data, patients=[PATIENT], medications=[DRUG | {"DESCRIPTION": "Ann Smith", "CODE": "7654321"}],
              observations=[RESULT | {"CODE": "76543-2"}])
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", "--data", str(data)]) == 3
    assert "1 prescription has a drug that isn't in rules/drugs.csv" in capsys.readouterr().out
    # The report counts codes it doesn't know and never prints them.
    report = (tmp_path / "out" / "report.md").read_text("utf-8")
    assert "| `drug_not_listed` | medications | 1 | 1 |" in report
    assert "| observations | `unit_not_checked` | withheld | 1 |" in report
    assert "7654321" not in report and "76543-2" not in report


def test_the_report_counts_what_the_log_lists(edge_store):
    report = (edge_store / "report.md").read_text("utf-8")
    log = (edge_store / "row_log.csv").read_text("utf-8")
    for rule in ("repeated_row", "date_impossible", "value_out_of_range", "unit_converted"):
        assert log.count(rule) > 0
        assert f"| observations | `{rule}` |" in report
        counts = [int(line.split(" | ")[3]) for line in report.splitlines() if f"| `{rule}` |" in line]
        assert sum(counts) == log.count(rule)


def test_the_report_counts_every_blanked_or_merged_cell(tmp_path, settings):
    def people(first, count, **fields):
        return [PATIENT | {"Id": f"p{first + number}"} | fields for number in range(count)]

    data = tmp_path / "data"
    data.mkdir()
    write_raw(data, patients=[*people(100, 10, RACE="white", ETHNICITY="hispanic"),
                              *people(200, 9, RACE="native", ETHNICITY="nonhispanic", GENDER="x"),
                              *people(300, 2, RACE="Ann Smith")])
    build(data, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    report = (tmp_path / "out" / "report.md").read_text("utf-8")
    assert "| patients | `sex_unknown` | repaired | 9 |" in report
    assert "| patients | `race_unknown` | repaired | 2 |" in report
    assert "| `rare_race` | patients | 9 |" in report
    assert "| `rare_ethnicity` | patients | 9 |" in report
    log = (tmp_path / "out" / "row_log.csv").read_text("utf-8")
    assert (log.count("sex_unknown"), log.count("race_unknown"), log.count("rare_")) == (9, 2, 0)


def test_another_as_of_date_starts_a_new_ledger_only_when_it_drops_other_rows(tmp_path, monkeypatch, settings):
    data = tmp_path / "data"
    data.mkdir()
    write_raw(data, patients=[PATIENT], observations=[
        RESULT | {"DATE": day} for day in ("2015-06-01", "2016-06-01", "2026-12-29", "2099-01-01")])

    class Clock(date):
        today_is = date(2026, 12, 28)

        @classmethod
        def today(cls):
            return cls.today_is

    monkeypatch.setattr(building, "date", Clock)

    def dataset(as_of):
        build(data, tmp_path / "out", tmp_path / "key", as_of, True, settings)
        with open_store(tmp_path / "out", settings) as con:
            return con.execute("SELECT dataset_id FROM build_info").fetchone()[0]

    plain = dataset(None)
    Clock.today_is = date(2026, 12, 30)  # a plain run later never resets the guard
    assert dataset(None) == plain
    assert dataset(date(2099, 1, 1)) == plain  # drops nothing
    early = dataset(date(2015, 12, 31))
    assert early != plain
    assert dataset(date(2016, 1, 31)) == early  # another date that drops the same rows
    assert dataset(date(2016, 12, 31)) not in (plain, early)


def test_the_report_says_that_it_can_count_patients(edge_store):
    report = (edge_store / "report.md").read_text("utf-8")
    assert "never patients" not in report
    assert "one row in patients.csv is one patient" in report


def test_the_guard_remembers_from_any_folder(edge_folder, tmp_path, monkeypatch, capsys):
    out = str(tmp_path / "store" / "out")
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    monkeypatch.chdir(tmp_path / "one")
    cli.main(["run", "--data", str(edge_folder), "--out", out])
    monkeypatch.chdir(tmp_path / "two")
    cli.main(["ask", str(QUESTIONS / "metformin.toml"), "--out", out])
    assert (tmp_path / "store" / ".tenfence" / "ledger.db").exists()
    assert not list((tmp_path / "one").iterdir()) and not list((tmp_path / "two").iterdir())


def test_a_folder_with_our_name_and_other_files_is_never_deleted(edge_folder, tmp_path, settings):
    (tmp_path / ".out-tenfence").mkdir()
    (tmp_path / ".out-tenfence" / "thesis.txt").write_text("mine")
    os.utime(tmp_path / ".out-tenfence", (0, 0))
    with pytest.raises(Stop, match="another run may be using it"):
        build(edge_folder, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    assert (tmp_path / ".out-tenfence" / "thesis.txt").read_text() == "mine"
