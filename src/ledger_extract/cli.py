"""CLI entry point for Swanvik Ledger Extract."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from ledger_extract.api import create_app
from ledger_extract.bootstrap import bootstrap
from ledger_extract.config import Settings
from ledger_extract.eval_runner import (
    DEFAULT_DATASET_PATH,
    DEFAULT_RESULTS_PATH,
    run_eval_suite,
    save_eval_results,
)
from ledger_extract.service import configure_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledger-extract",
        description="Swanvik Ledger Extract CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="Run the FastAPI server")
    sub.add_parser("bootstrap", help="Run migrations, role setup, and seed")

    ev = sub.add_parser("eval", help="Run 30-document extraction & validation benchmark")
    ev.add_argument("--offline", action="store_true")
    ev.add_argument("--live", action="store_true")
    ev.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    ev.add_argument("--output", type=Path, default=DEFAULT_RESULTS_PATH)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level)

    if args.command == "bootstrap":
        bootstrap(settings)
        return 0
    if args.command == "serve":
        uvicorn.run(
            create_app(settings=settings),
            host=settings.host,
            port=settings.port,
            log_config=None,
        )
        return 0
    if args.command == "eval":
        offline = not args.live
        report = run_eval_suite(dataset_path=args.dataset, offline=offline, settings=settings)
        save_eval_results(report, args.output)
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
        return 0 if report["passed"] == report["total"] else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
