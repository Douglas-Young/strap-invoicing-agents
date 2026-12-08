"""Command line entry point.

    python main.py --invoice_path=data/invoices/invoice_1001.txt     process one invoice
    python main.py --all                                              run every sample, print the scorecard
    python main.py --resume <run id> --approve | --reject             decide a waiting invoice
    python main.py --reset                                            forget all processed invoices
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from strap import config, db, render, scorecard
from strap.runner import NotWaiting, Runner


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Process invoices: extract, validate, approve, pay.")
    parser.add_argument("--invoice_path", help="the invoice file to process")
    parser.add_argument("--all", action="store_true", help="run every sample on an empty ledger and score it")
    parser.add_argument("--resume", metavar="RUN_ID", help="decide a run that is waiting on a person")
    parser.add_argument("--approve", action="store_true", help="with --resume: approve the payment")
    parser.add_argument("--reject", action="store_true", help="with --resume: reject the invoice")
    parser.add_argument("--note", default="", help="with --resume: a note to record with the decision")
    parser.add_argument("--no-input", action="store_true", help="never ask a question; leave waiting runs waiting")
    parser.add_argument("--reset", action="store_true", help="forget every processed invoice and run")
    return parser.parse_args(argv)


def reset() -> None:
    db.reset()
    for suffix in ("", "-wal", "-shm"):
        Path(str(config.CHECKPOINT_DB) + suffix).unlink(missing_ok=True)
    print("Reset: the ledger, the runs and the saved states are empty. The inventory is re-seeded.")


def make_runner() -> Runner | None:
    load_dotenv(config.ROOT / ".env")
    problem = config.missing_key()
    if problem:
        print(problem, file=sys.stderr)
        return None
    from strap.roles import make_roles

    return Runner(make_roles())


def print_step(node: str, change: dict) -> None:
    line = render.step(node, change)
    if line:
        print(line, flush=True)


def process(runner: Runner, path: Path, ask: bool) -> int:
    print(f"\n{path.name}   (model: {runner.model})")
    view = runner.start(path, on_step=print_step)
    print(render.result(view))

    if view["result"] == "WAITING":
        if ask:
            answer = ""
            while answer not in ("y", "n"):
                answer = input("\n  Approve this payment? [y/n] ").strip().lower()
            note = input("  Note (optional): ").strip()
            view = runner.resume(view["run_id"], approved=answer == "y", note=note, on_step=print_step)
            print(render.result(view))
        else:
            print(render.resume_help(view["run_id"]))
    return 1 if view["result"] == "FAILED" else 0


def run_everything(runner: Runner) -> int:
    """Every sample, in file-name order, on an empty ledger. Never asks; paused runs stay waiting."""
    print(f"Running every sample on an empty ledger   (model: {runner.model})\n")
    print(f"  {'file':<27} {'expected':<9} {'actual':<12} {'':<4} {'time':>6}  detail")

    def print_row(row: dict) -> None:
        mark = "ok" if row["ok"] else "MISS"
        detail = row["summary"][:70]
        line = f"  {row['file']:<27} {row['expected']:<9} {row['actual']:<12} {mark:<4} {row['seconds']:>5.1f}s  {detail}"
        print(line, flush=True)

    rows = scorecard.run_all(runner, on_row=print_row)
    waiting = [row for row in rows if row["actual"] == "WAITING"]
    print(f"\nScorecard: {scorecard.score(rows)}.")
    if waiting:
        print(f"{len(waiting)} invoice(s) are waiting on a person. Decide any of them with:")
        print(f"  python main.py --resume {waiting[0]['run_id']} --approve     (or --reject)")
    return 0 if all(row["ok"] for row in rows) else 1


def decide(runner: Runner, run_id: str, approved: bool, note: str) -> int:
    try:
        view = runner.resume(run_id, approved=approved, note=note, on_step=print_step)
    except NotWaiting as error:
        print(error, file=sys.stderr)
        return 1
    print(render.result(view))
    return 1 if view["result"] == "FAILED" else 0


def main(argv=None) -> int:
    args = parse_args(argv)

    if args.reset:
        reset()
        if not (args.invoice_path or args.resume or args.all):
            return 0

    if args.all:
        runner = make_runner()
        return run_everything(runner) if runner else 2

    if args.resume:
        if args.approve == args.reject:
            print("With --resume, give exactly one of --approve or --reject.", file=sys.stderr)
            return 2
        runner = make_runner()
        return decide(runner, args.resume, args.approve, args.note) if runner else 2

    if args.invoice_path:
        path = Path(args.invoice_path)
        if not path.is_file():
            print(f"No such file: {path}", file=sys.stderr)
            return 2
        runner = make_runner()
        if runner is None:
            return 2
        interactive = sys.stdin.isatty() and sys.stdout.isatty() and not args.no_input
        return process(runner, path, ask=interactive)

    print("Nothing to do. Try: python main.py --invoice_path=data/invoices/invoice_1001.txt", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
