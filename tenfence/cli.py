"""The commands, their options and the safe error handler.

Each command imports what it needs, so `ask` doesn't load the web server.
"""

import argparse
import re
import socket
import sys
import tempfile
import textwrap
import traceback
from datetime import date, datetime
from pathlib import Path

from tenfence.question import BadQuestion, parse, read_file
from tenfence.settings import KEY, LEDGER, PACKAGE, QUESTIONS, REPO, Stop, load_settings
from tenfence.store import open_store

DONE, FAILED, REFUSED = 0, 2, 3
PORT = 8000
RESEARCH_QUESTION = QUESTIONS / "metformin.toml"


def run(args) -> int:
    from tenfence import report
    from tenfence.build import build
    from tenfence.ledger import ask

    settings = load_settings()
    raw = read_file(RESEARCH_QUESTION)
    balances = build(args.data, args.out, KEY, args.as_of, args.shift, settings)
    print(report.table(balances))
    # build() raises Stop when the scan or the date check fails, so both passed here.
    print("\nLeak scan          passed")
    if args.shift:
        print("Date shift check   same patients with true and shifted dates")
    else:
        print("Date shift check   not needed, because dates are not shifted")
    print()
    with open_store(args.out, settings) as con:
        reply = ask(raw, con, args.study, LEDGER, settings)
    report.add_reply(args.out, reply)
    return show_reply(reply)


def ask_one(args) -> int:
    from tenfence.ledger import ask, explain

    settings = load_settings()
    raw = read_file(args.file)
    with open_store(args.out, settings) as con:
        reply = ask(raw, con, args.study, LEDGER, settings)
        code = show_reply(reply)
        if args.explain:
            show_finding(explain(raw, con, args.study, LEDGER, settings))
    return code


def serve(args) -> int:
    import uvicorn

    from tenfence.api import make_app
    from tenfence.attack import attack

    check_attack_store(args)
    if args.store and not args.demo:
        raise Stop("--store and --synthetic need --demo.")
    settings = load_settings()
    demo = attack(args.store, settings) if args.demo else None
    try:
        # Open the port here, because uvicorn's own message for a busy port is turned off below.
        port = socket.create_server(("127.0.0.1", PORT))
    except OSError:
        raise Stop(f"Port {PORT} is already in use. Stop the other program and try again.")
    with port, open_store(args.out, settings) as con:
        app = make_app(con, args.study, LEDGER, settings, demo)
        print(f"Tenfence is on http://127.0.0.1:{PORT}. Press Ctrl+C to stop.", flush=True)
        # No access log, because it keeps requests, and no error log, because it quotes values.
        config = uvicorn.Config(app, access_log=False, log_level="critical")
        uvicorn.Server(config).run(sockets=[port])
    return DONE


def verify(args) -> int:
    from tenfence.build import build
    from tenfence.count import patients

    sys.path.insert(0, str(REPO / "check"))
    from plain_check import check

    settings = load_settings()
    question = parse(read_file(RESEARCH_QUESTION), dates_shifted=True)
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out"
        balances = build(args.data, out, Path(folder) / "key", args.as_of, True, settings)
        with open_store(out, settings) as con:
            ours = len(patients(con, question))
    our_rows = {name: balance.read for name, balance in balances.items()}
    theirs, their_rows = check(args.data, args.as_of)

    print("Rows per file   " + ("match" if our_rows == their_rows else "DO NOT MATCH"))
    if ours != theirs:
        print("Answer          DO NOT MATCH")
    elif ours < settings.min_count:
        print(f"Answer          both under {settings.min_count}, and they match")
    else:
        print(f"Answer          both {ours}, and they match")
    return DONE if (ours, our_rows) == (theirs, their_rows) else FAILED


def break_it(args) -> int:
    from tenfence.broken import run_cases

    cases = run_cases(load_settings())
    for number, case in enumerate(cases, start=1):
        print(f"{number:>2}  {'ok' if case.passed else 'FAILED'}  {case.bad_input}")
        print(f"      expected  {case.expected}")
        print(f"      actual    {case.actual}")
    return DONE if all(case.passed for case in cases) else FAILED


def attack_it(args) -> int:
    from tenfence.attack import as_text, attack

    check_attack_store(args)
    print(as_text(attack(args.store, load_settings())))
    return DONE


def sample(args) -> int:
    from tenfence.madeup import random_people

    if args.folder.exists() and (not args.folder.is_dir() or any(args.folder.iterdir())):
        raise Stop(f"{args.folder} is not empty, so nothing was written.")
    args.folder.mkdir(parents=True, exist_ok=True)
    random_people(args.folder, args.seed, args.patients)
    print(f"Wrote {args.patients} made-up patients to {args.folder}.")
    return DONE


def check_attack_store(args) -> None:
    """The attack profiles one person, so the owner must say that the store is synthetic."""
    if bool(args.store) != args.synthetic:
        raise Stop("Use --store and --synthetic together, and only on made-up patients.")


def show_reply(reply) -> int:
    """Print the reply and return its exit code."""
    print(textwrap.fill(reply.question, 80, initial_indent="Question  ", subsequent_indent=" " * 10))
    if reply.status == "answered":
        print(f"Answer    {reply.count} patients")
        return DONE
    print(textwrap.fill(reply.message, 80, initial_indent="Answer    ", subsequent_indent=" " * 10))
    return REFUSED


def show_finding(finding) -> None:
    """Print the rule behind a refusal, for the owner only."""
    print("\nOwner only, so don't share this part.")
    if finding is None:
        print("No rule refuses this question.")
        return
    print(f"Rule      {finding.rule}")
    print(f"Group     {finding.group_size} people")
    print("Sum       question 0 is everyone, and the others are in the order they were answered")
    for weight, number in finding.mix:
        print(f"          {weight} x question {number}")


def study_name(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,30}", text):
        raise argparse.ArgumentTypeError("use 1 to 30 letters, digits and dashes")
    return text


def day(text: str) -> date:
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError("write the date as YYYY-MM-DD")


def above_zero(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError("use a whole number above 0")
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
        to.add_argument("--as-of", type=day, default=date.today(), metavar="DATE",
                        help="dates later than this count as the future, default today")

    def add_store(to):
        to.add_argument("--out", type=Path, default=Path("out"), help="store folder, default out")
        to.add_argument("--study", type=study_name, default="main", help="default main")

    def add_attack_store(to):
        to.add_argument("--store", type=Path, help="attack this store folder instead")
        to.add_argument("--synthetic", action="store_true", help="confirm its patients are made up")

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
    added.add_argument("--demo", action="store_true", help="add the split-screen attack")
    add_attack_store(added)

    add_data(command("verify", verify, "Compare the answer with a second program."))
    command("break", break_it, "Try each bad input on made-up patients.")
    add_attack_store(command("attack", attack_it, "Attack made-up patients, with and without the guard."))

    added = command("sample", sample, "Write a folder of made-up patients.")
    added.add_argument("folder", type=Path, metavar="DIR")
    added.add_argument("--seed", type=int, default=1, help="default 1")
    added.add_argument("--patients", type=above_zero, default=400, help="default 400")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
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
