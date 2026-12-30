"""Shared export pipeline for GUI and CLI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import gmail_client, mail_files, parser
from .exporter import majority_have_status, read_existing, write_csv
from .parser import TransferRecord


@dataclass
class ExportResult:
    messages_found: int
    rows_written: int
    parse_ok_count: int
    output_path: Path
    status_column: bool
    skipped: int


def is_transfer_notice(msg: dict) -> bool:
    blob = " ".join(
        [
            msg.get("subject") or "",
            msg.get("from_email") or "",
            (msg.get("body") or "")[:8000],
        ]
    ).lower()
    return any(token in blob for token in ("interac", "e-transfer", "etransfer", "e transfer"))


def _field_counts(records: list[TransferRecord]) -> str:
    total = len(records)
    if not total:
        return "No transfer emails to summarize."

    def count(field: str) -> int:
        return sum(1 for record in records if getattr(record, field).strip())

    return (
        f"Extracted from {total} — "
        f"amount {count('amount')}, name {count('name')}, email {count('email')}, "
        f"reference {count('reference_number')}, notes {count('notes')}, "
        f"date {count('date')}, status {count('status')}."
    )


def run_export(
    output_path: str | Path,
    after: str | None = None,
    before: str | None = None,
    max_results: int = 500,
    query: str | None = None,
    dry_run: bool = False,
    append: bool = True,
    input_paths: list[str] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> ExportResult:
    def progress(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    output = Path(output_path)
    paths = [path for path in (input_paths or []) if path]

    if paths:
        loaded = mail_files.load_messages(paths, on_progress=progress)
        for warning in loaded.warnings:
            progress(f"Warning: {warning}")
        scanned = loaded.messages
        messages = [msg for msg in scanned if is_transfer_notice(msg)]
        skipped = len(scanned) - len(messages)
        if skipped:
            progress(f"Skipped {skipped} message(s) that are not Interac e-Transfer notices.")
    else:
        search_query = gmail_client.build_search_query(
            base_query=query or gmail_client.DEFAULT_QUERY,
            after=after or None,
            before=before or None,
        )
        progress("Authenticating with Gmail…")
        service = gmail_client.build_gmail_service()
        progress(f"Searching: {search_query[:80]}…")
        messages = gmail_client.fetch_messages(
            service, search_query, max_results=max_results, on_progress=progress
        )
        skipped = 0

    progress(f"Parsing {len(messages)} emails…")
    records = [parser.parse_message(msg) for msg in messages]
    parse_ok_count = sum(1 for record in records if record.parse_ok)
    progress(_field_counts(records))

    if dry_run:
        sample = next((record for record in records if record.parse_ok), records[0] if records else None)
        if sample:
            progress(
                f"Dry run sample: {sample.direction} | {sample.status or 'no status'} | "
                f"{sample.name} | {sample.email} | ${sample.amount} | "
                f"ref {sample.reference_number} | {sample.notes}"
            )
        include_status = majority_have_status(records)
        if append and output.exists():
            header, _rows = read_existing(output)
            if header:
                include_status = "status" in header
        progress(
            f"Dry run complete: {len(messages)} emails, {parse_ok_count} with amount and reference. "
            f"Status column would be {'on' if include_status else 'off'}."
        )
        return ExportResult(
            messages_found=len(messages),
            rows_written=0,
            parse_ok_count=parse_ok_count,
            output_path=output,
            status_column=include_status,
            skipped=skipped,
        )

    progress(f"{'Appending to' if append else 'Writing'} {output}…")
    written = write_csv(records, output, append=append)
    with_status = sum(1 for record in records if record.status.strip())
    if written.status_column:
        progress(f"Status column on ({with_status}/{len(records)} emails had a status).")
    else:
        progress(
            f"Status column off ({with_status}/{len(records)} emails had a status). "
            "It is included only when most emails in a new file have one, or when the file already has the column."
        )
    progress(
        f"Done: {len(messages)} emails, {parse_ok_count} with amount and reference, "
        f"{written.rows_written} new rows written."
    )

    return ExportResult(
        messages_found=len(messages),
        rows_written=written.rows_written,
        parse_ok_count=parse_ok_count,
        output_path=output,
        status_column=written.status_column,
        skipped=skipped,
    )
