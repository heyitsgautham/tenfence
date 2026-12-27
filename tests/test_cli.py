"""The commands, the settings, the store's tables and the safe error handler."""

import duckdb
import pytest

from tenfence import cli
from tenfence.ledger import Reply
from tenfence.settings import Settings, Stop, load_settings
from tenfence.store import TABLES, open_store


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
    ["sample", "x", "--patients", "0"],
])
def test_bad_options_exit_2(command):
    with pytest.raises(SystemExit) as stopped:
        cli.main(command)
    assert stopped.value.code == 2


def test_attack_on_another_store_needs_both_options(capsys):
    assert cli.main(["attack", "--store", "out"]) == 2
    assert cli.main(["attack", "--synthetic"]) == 2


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
    assert load_settings() == Settings(10, 15, 40)
    path = tmp_path / "settings.toml"
    for text in ["", "min_count = 0\nmax_answers = 1\nmax_refusals = 1",
                 "min_count = true\nmax_answers = 1\nmax_refusals = 1", "min_count ="]:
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
