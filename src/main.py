"""CLI entry point for INTERAC e-Transfer export."""

from __future__ import annotations

import argparse
import sys

from .export_job import run_export


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export INTERAC e-Transfer emails to CSV from Gmail or downloaded mail files."
    )
    parser.add_argument(
        "--input",
        "-i",
        action="append",
        default=[],
        help="Local .mbox, .eml, .box, .zip, or a folder of them. Repeat to add more. Omit to use Gmail.",
    )
    parser.add_argument(
        "--output",
        "-o",
        default="output/interac_transfers.csv",
        help="Output CSV path (default: output/interac_transfers.csv)",
    )
    parser.add_argument(
        "--no-append",
        action="store_true",
        help="Overwrite the output file. By default, new rows are appended and duplicates are skipped.",
    )
    parser.add_argument("--after", help="Gmail after date (YYYY/MM/DD)")
    parser.add_argument("--before", help="Gmail before date (YYYY/MM/DD)")
    parser.add_argument("--max", type=int, default=500, help="Max Gmail messages to fetch")
    parser.add_argument("--query", help="Override default Gmail search query")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse without writing CSV",
    )
    args = parser.parse_args(argv)

    def progress(msg: str) -> None:
        print(msg)

    try:
        result = run_export(
            output_path=args.output,
            after=args.after,
            before=args.before,
            max_results=args.max,
            query=args.query,
            dry_run=args.dry_run,
            append=not args.no_append,
            input_paths=args.input,
            on_progress=progress,
        )
        status = "included" if result.status_column else "omitted"
        if args.dry_run:
            print(
                f"\nDry run: {result.messages_found} emails, "
                f"{result.parse_ok_count} with amount and reference. "
                f"Status column would be {status}."
            )
        else:
            print(
                f"\nWrote {result.rows_written} new rows to {result.output_path} "
                f"({result.parse_ok_count}/{result.messages_found} with amount and reference). "
                f"Status column {status}."
            )
        return 0
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        if not args.input:
            print("See README for Google Cloud OAuth setup.", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
