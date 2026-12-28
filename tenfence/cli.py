"""The commands, their options and the safe error handler."""

import argparse
import os
import re
import signal
import socket
import sys
import tempfile
import textwrap
import traceback
from datetime import date
from pathlib import Path

from tenfence import report
from tenfence.attack import as_text, attack
from tenfence.broken import run_cases
from tenfence.build import build
from tenfence.count import patients
from tenfence.hide import made_up_id, read_key
from tenfence.ledger import ask, explain
from tenfence.madeup import random_people
from tenfence.question import BadQuestion, parse, read_file
from tenfence.settings import PACKAGE, QUESTIONS, REPO, Stop, key_path, ledger_path, load_settings
from tenfence.store import open_store

DONE, FAILED, REFUSED = 0, 2, 3
RESEARCH_QUESTION = QUESTIONS / "metformin.toml"


def run(args) -> int:
    settings = load_settings()
    raw = read_file(RESEARCH_QUESTION)
    balances = build(args.data, args.out, key_path(args.out), args.as_of, args.shift, settings)
    print(report.table(balances))
    unlisted = (args.out / report.LOG_FILE).read_text("utf-8").count("drug_not_listed")
    if unlisted:
        have = "prescription has" if unlisted == 1 else "prescriptions have"
        print(f"\nNote      {unlisted:,} {have} a drug that isn't in rules/drugs.csv. Look for\n          "
              f"drug_not_listed in {args.out / report.LOG_FILE}, and ask for it by code.")
    # build() raises Stop when the scan or the date check fails, so both passed here.
    print("\nLeak scan          passed")
    if args.shift:
        print("Date shift check   same patients with true and shifted dates")
    else:
        print("Date shift check   not needed, because dates are not shifted")
    print()
    with open_store(args.out, settings) as con:
        reply = ask(raw, con, args.study, ledger_path(args.out), settings)
    report.add_reply(args.out, reply)
    code = show_reply(reply)
    if code == REFUSED:
        print(f"\nTo see why, as the owner: tenfence ask {RESEARCH_QUESTION} --out {args.out} --explain")
    return code


def ask_one(args) -> int:
    settings = load_settings()
    raw = read_file(args.file)
    with open_store(args.out, settings) as con:
        reply = ask(raw, con, args.study, ledger_path(args.out), settings)
        code = show_reply(reply)
        if args.explain:
            print("\nOwner only, so don't share this part.")
            for line in explain(raw, con, args.study, ledger_path(args.out), settings):
                print(textwrap.fill(line, 80, subsequent_indent=" " * 10))
    return code


def serve(args) -> int:
    # Only this command needs the web server, which is slow to load.
    import uvicorn

    from tenfence.api import make_app

    if args.synthetic_store and not args.demo:
        raise Stop("--synthetic-store needs --demo.")
    settings = load_settings()
    demo = attack(args.synthetic_store, settings) if args.demo else None
    try:
        # Open the port here, because uvicorn's own message for a busy port is turned off below.
        port = socket.create_server(("127.0.0.1", args.port))
    except OSError:
        raise Stop(f"Port {args.port} is already in use. Pick another one with --port.")
    with port, open_store(args.out, settings) as con:
        app = make_app(con, args.study, ledger_path(args.out), settings, demo)
        print(f"Tenfence is on http://127.0.0.1:{args.port}. Press Ctrl+C to stop.", flush=True)
        # No access log, because it keeps requests, and no error log, because it quotes values.
        config = uvicorn.Config(app, access_log=False, log_level="critical")
        uvicorn.Server(config).run(sockets=[port])
    return DONE


def verify(args) -> int:
    sys.path.insert(0, str(REPO / "check"))
    from plain_check import check

    settings = load_settings()
    question = parse(read_file(RESEARCH_QUESTION), dates_shifted=True)
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out"
        as_of = args.as_of or date.today()
        balances = build(args.data, out, Path(folder) / "key", as_of, True, settings)
        with open_store(out, settings) as con:
            ours = patients(con, question)
        key = read_key(Path(folder) / "key")
    our_rows = {name: balance.read for name, balance in balances.items()}
    theirs, their_rows = check(args.data, as_of)
    # Compare the patients and not only how many, because two wrong answers can be the same size.
    theirs = {made_up_id(key, "patient", patient) for patient in theirs}

    print("Rows per file   " + ("match" if our_rows == their_rows else "DO NOT MATCH"))
    if ours != theirs:
        print("Answer          DO NOT MATCH")
    elif len(ours) < settings.min_count:
        print(f"Answer          both under {settings.min_count}, and they match")
    else:
        print(f"Answer          both {len(ours)}, and they match")
    return DONE if (ours, our_rows) == (theirs, their_rows) else FAILED


def break_it(args) -> int:
    cases = run_cases(load_settings())
    for number, case in enumerate(cases, start=1):
        print(f"{number:>2}  {'ok' if case.passed else 'FAILED'}  {case.bad_input}")
        print(f"      expected  {case.expected}")
        print(f"      actual    {case.actual}")
    return DONE if all(case.passed for case in cases) else FAILED


def attack_it(args) -> int:
    print(as_text(attack(args.synthetic_store, load_settings())))
    return DONE


def sample(args) -> int:
    if args.folder.exists() and (not args.folder.is_dir() or any(args.folder.iterdir())):
        raise Stop(f"{args.folder} is not empty, so nothing was written.")
    args.folder.mkdir(parents=True, exist_ok=True)
    random_people(args.folder, seed=1, patients=400)
    print(f"Wrote 400 made-up patients to {args.folder}.")
    return DONE


def show_reply(reply) -> int:
    """Print the reply and return its exit code."""
    print(textwrap.fill(reply.question, 80, initial_indent="Question  ", subsequent_indent=" " * 10))
    if reply.status == "answered":
        print(f"Answer    {reply.count} patients")
        return DONE
    print(textwrap.fill(reply.message, 80, initial_indent="Answer    ", subsequent_indent=" " * 10))
    return REFUSED


def study_name(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,30}", text):
        raise argparse.ArgumentTypeError("use 1 to 30 letters, digits and dashes")
    return text


def port_number(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError("use a number from 1 to 65535")
    return int(text)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tenfence", description="Private patient counts.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name, function, text):
        added = commands.add_parser(name, help=text, description=text)
        added.set_defaults(function=function)
        return added

    def add_data(to):
        to.add_argument("--data", type=Path, required=True, help="folder with the four raw files")
        to.add_argument("--as-of", type=date.fromisoformat, metavar="DATE",
                        help="dates later than this count as the future, default today")

    def add_store(to):
        to.add_argument("--out", type=Path, default=Path("out"), help="store folder, default out")
        to.add_argument("--study", type=study_name, default="main", help="default main")

    def add_attack_store(to):
        # The attack describes one person, so the option's name makes the owner confirm it.
        to.add_argument("--synthetic-store", type=Path, metavar="DIR",
                        help="attack this store instead, only if its patients are made up")

    added = command("run", run, "Build the store and answer the research question.")
    add_data(added)
    add_store(added)
    added.add_argument("--no-shift", dest="shift", action="store_false", help="keep true dates")

    added = command("ask", ask_one, "Answer or refuse one question.")
    added.add_argument("file", type=Path, help="a question file, such as questions/metformin.toml")
    add_store(added)
    added.add_argument("--explain", action="store_true", help="owner only, show why it refused")

    added = command("serve", serve, "Start the web page and API on this computer.")
    add_store(added)
    added.add_argument("--port", type=port_number, default=8000, help="default 8000")
    added.add_argument("--demo", action="store_true", help="add the split-screen attack")
    add_attack_store(added)

    add_data(command("verify", verify, "Compare the answer with a second program."))
    command("break", break_it, "Try each bad input on made-up patients.")
    add_attack_store(command("attack", attack_it, "Attack made-up patients, with and without the guard."))

    added = command("sample", sample, "Write a folder of made-up patients.")
    added.add_argument("folder", type=Path, metavar="DIR")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    os.umask(0o077)  # every file we make is readable by the owner only
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # so `kill` cleans up like Ctrl+C
    try:
        return args.function(args)
    except Stop as error:
        print(f"Stopped. {error}", file=sys.stderr)
    except BadQuestion as error:
        print("This is not a valid question.", file=sys.stderr)
        for problem in error.problems:
            print(f"- {problem}", file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
    except Exception as error:
        # Never print the error's own text, because a database error can quote a raw value.
        ours = [step for step in traceback.extract_tb(error.__traceback__)
                if Path(step.filename).parent == PACKAGE]
        print(f"Stopped by an unexpected {type(error).__name__} in {Path(ours[-1].filename).name}, "
              f"line {ours[-1].lineno}. The details are hidden, because they can hold patient data.",
              file=sys.stderr)
    return FAILED
