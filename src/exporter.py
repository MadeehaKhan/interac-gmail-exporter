"""CSV export for INTERAC transfer records."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .parser import TransferRecord, normalize_message_id

BASE_COLUMNS = [
    "date",
    "direction",
    "email",
    "name",
    "amount",
    "currency",
    "reference_number",
    "notes",
    "subject",
    "message_id",
]


@dataclass
class WriteResult:
    rows_written: int
    status_column: bool


def columns_for(include_status: bool) -> list[str]:
    if not include_status:
        return list(BASE_COLUMNS)
    columns = list(BASE_COLUMNS)
    columns.insert(2, "status")
    return columns


def majority_have_status(records: list[TransferRecord]) -> bool:
    if not records:
        return False
    found = sum(1 for record in records if record.status.strip())
    return found * 2 > len(records)


def record_to_row(record: TransferRecord) -> dict[str, str]:
    return {
        "date": record.date,
        "direction": record.direction,
        "status": record.status,
        "email": record.email,
        "name": record.name,
        "amount": record.amount,
        "currency": record.currency,
        "reference_number": record.reference_number,
        "notes": record.notes,
        "subject": record.subject,
        "message_id": normalize_message_id(record.message_id),
    }


def _legacy_email(row: dict[str, str]) -> str:
    email_addr = (row.get("email") or "").strip()
    if email_addr:
        return email_addr
    legacy = (row.get("from_email") or "").strip()
    if legacy and "interac" not in legacy.lower():
        return legacy
    return ""


def normalize_existing_row(row: dict[str, str]) -> dict[str, str]:
    return {
        "date": row.get("date", "") or "",
        "direction": row.get("direction", "") or "",
        "status": row.get("status", "") or "",
        "email": _legacy_email(row),
        "name": row.get("name", "") or "",
        "amount": row.get("amount", "") or "",
        "currency": row.get("currency", "") or "",
        "reference_number": row.get("reference_number", "") or "",
        "notes": row.get("notes", "") or "",
        "subject": row.get("subject", "") or "",
        "message_id": normalize_message_id(row.get("message_id") or ""),
    }


def read_existing(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.exists() or path.stat().st_size == 0:
        return [], []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = list(reader.fieldnames or [])
        rows = [normalize_existing_row(row) for row in reader if any((value or "").strip() for value in row.values())]
    return header, rows


def _header_is_legacy(header: list[str]) -> bool:
    names = set(header)
    return "notes" not in names and bool(names & {"parse_ok", "from_email"})


def write_csv(
    records: list[TransferRecord],
    output_path: Path,
    append: bool = True,
) -> WriteResult:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    existing_header: list[str] = []
    existing_rows: list[dict[str, str]] = []
    if append and output_path.exists():
        existing_header, existing_rows = read_existing(output_path)

    if append and existing_header and not _header_is_legacy(existing_header):
        include_status = "status" in existing_header
    else:
        include_status = majority_have_status(records)

    columns = columns_for(include_status)
    existing_ids = {row["message_id"] for row in existing_rows if row.get("message_id")}

    fresh: list[TransferRecord] = []
    seen = set(existing_ids)
    for record in records:
        message_id = normalize_message_id(record.message_id)
        if message_id and message_id in seen:
            continue
        if message_id:
            seen.add(message_id)
        fresh.append(record)

    header_matches = existing_header == columns
    if append and header_matches and not fresh:
        return WriteResult(rows_written=0, status_column=include_status)

    if append and header_matches:
        with output_path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            for record in fresh:
                writer.writerow(record_to_row(record))
        return WriteResult(rows_written=len(fresh), status_column=include_status)

    rows = existing_rows if append else []
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        for record in fresh:
            writer.writerow(record_to_row(record))
    return WriteResult(rows_written=len(fresh), status_column=include_status)
