"""Parser, mailbox import, and CSV export tests."""

from __future__ import annotations

import csv
import email
import mailbox
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from src.export_job import run_export
from src.exporter import BASE_COLUMNS, columns_for
from src.main import main
from src.parser import parse_message


def _message(**overrides) -> dict:
    base = {
        "id": "<sample@example.com>",
        "date": "Thu, 25 Dec 2025 17:00:00 +0000",
        "subject": "INTERAC e-Transfer",
        "from_email": "Interac <notify@payments.interac.ca>",
        "to_email": "me@gmail.com",
        "body": "",
    }
    base.update(overrides)
    return base


class ParserTests(unittest.TestCase):
    def test_received_autodeposit(self) -> None:
        record = parse_message(
            _message(
                subject="INTERAC e-Transfer: You've received $3,500.00 from Shane Beninsig",
                body=(
                    "Hi ME, Shane Beninsig has sent you $3,500.00 (CAD) and the money has been "
                    "automatically deposited into your bank account at TD CANADA TRUST.\n"
                    "Message: Rent\n"
                    "Reference Number: CAJvWJ8P\n"
                    "Please do not reply to this email.\n"
                ),
            )
        )
        self.assertEqual(record.direction, "received")
        self.assertEqual(record.status, "Deposited")
        self.assertEqual(record.name, "Shane Beninsig")
        self.assertEqual(record.amount, "3500.00")
        self.assertEqual(record.currency, "CAD")
        self.assertEqual(record.reference_number, "CAJvWJ8P")
        self.assertEqual(record.notes, "Rent")
        self.assertEqual(record.date, "2025-12-25")
        self.assertTrue(record.parse_ok)

    def test_sent_deposited_with_counterparty_email(self) -> None:
        record = parse_message(
            _message(
                subject="INTERAC e-Transfer: Your money transfer to Paybilt Inc. was deposited.",
                to_email="kannu@gmail.com",
                body=(
                    "Hi Kannu,\n"
                    "The $100.00 (CAD) you sent to Paybilt Inc. at payments@paybilt.example "
                    "has been successfully deposited.\n"
                    "This notice was sent to kannu@gmail.com.\n"
                    "Amount: $100.00 (CAD)\n"
                    "Message: PB4J6fq7Fo6P\n"
                    "Date: Dec 25, 2025\n"
                    "Reference Number: C1AqP4aZ5EWU\n"
                ),
            )
        )
        self.assertEqual(record.direction, "sent")
        self.assertEqual(record.status, "Deposited")
        self.assertEqual(record.name, "Paybilt Inc")
        self.assertEqual(record.email, "payments@paybilt.example")
        self.assertEqual(record.amount, "100.00")
        self.assertEqual(record.reference_number, "C1AqP4aZ5EWU")
        self.assertEqual(record.notes, "PB4J6fq7Fo6P")
        self.assertEqual(record.date, "2025-12-25")

    def test_pending_deposit_is_not_expired(self) -> None:
        record = parse_message(
            _message(
                body=(
                    "Hi Oasis Convention Centre,\n"
                    "Your funds await! $3,000.00\n"
                    "Expiry: Nov 24, 2026\n"
                    "Message: payment to danny owner\n"
                    "Transfer Details\n"
                    "Date: Oct 26, 2026\n"
                    "Reference Number: CAfjzeR2\n"
                    "Sent From: INCA HOSPITALITY INC.\n"
                    "Amount: $3,000.00 (CAD)\n"
                ),
            )
        )
        self.assertEqual(record.direction, "received")
        self.assertEqual(record.status, "Pending")
        self.assertEqual(record.name, "INCA HOSPITALITY INC.")
        self.assertEqual(record.amount, "3000.00")
        self.assertEqual(record.reference_number, "CAfjzeR2")
        self.assertEqual(record.notes, "payment to danny owner")
        self.assertEqual(record.date, "2026-10-26")

    def test_cancelled_expired_and_rejected(self) -> None:
        cancelled = parse_message(
            _message(
                body=(
                    "Your INTERAC e-Transfer to Jane Doe for the amount of $20.00 has been cancelled.\n"
                    "Reference Number: CAcancel9\n"
                ),
            )
        )
        expired = parse_message(
            _message(
                body=(
                    "Your INTERAC e-Transfer to Jane Doe for the amount of $20.00 has expired.\n"
                    "Reference Number: CAexpire9\n"
                ),
            )
        )
        rejected = parse_message(
            _message(
                body=(
                    "The INTERAC e-Transfer you sent to Jane Doe was declined.\n"
                    "Amount: $40.00 (CAD)\n"
                    "Email: jane.doe@example.com\n"
                    "Reference Number: CAdeclin1\n"
                    "Message: invoice\n"
                ),
            )
        )
        self.assertEqual(cancelled.direction, "sent")
        self.assertEqual(cancelled.status, "Cancelled")
        self.assertEqual(cancelled.name, "Jane Doe")
        self.assertEqual(cancelled.amount, "20.00")
        self.assertEqual(expired.status, "Expired")
        self.assertEqual(rejected.status, "Rejected")
        self.assertEqual(rejected.direction, "sent")
        self.assertEqual(rejected.email, "jane.doe@example.com")
        self.assertEqual(rejected.notes, "invoice")
        self.assertEqual(rejected.name, "Jane Doe")


def _eml(message_id: str, subject: str, body: str) -> email.message.EmailMessage:
    msg = email.message.EmailMessage()
    msg["Message-ID"] = message_id
    msg["From"] = "Interac <notify@payments.interac.ca>"
    msg["To"] = "me@gmail.com"
    msg["Subject"] = subject
    msg["Date"] = "Thu, 25 Dec 2025 17:00:00 +0000"
    msg.set_content(body)
    return msg


def _transfer_body(index: int, *, status_line: str, name: str) -> str:
    return (
        f"Hi there,\n"
        f"{status_line}\n"
        f"Amount: ${index + 1}.00 (CAD)\n"
        f"Email: person{index}@example.com\n"
        f"Reference Number: CAref{index:04d}X\n"
        f"Message: note {index}\n"
        f"To: {name}\n"
    )


class BatchExportTests(unittest.TestCase):
    def test_mbox_of_fifty_appends_without_duplicates(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mbox_path = root / "takeout.mbox"
            box = mailbox.mbox(mbox_path)
            try:
                for index in range(50):
                    box.add(
                        _eml(
                            f"<transfer-{index}@example.com>",
                            "INTERAC e-Transfer",
                            _transfer_body(
                                index,
                                status_line=f"You sent ${index + 1}.00 (CAD) to Alex Rivera and it was deposited.",
                                name="Alex Rivera",
                            ),
                        )
                    )
                box.add(_eml("<other@example.com>", "Monthly statement", "Your account statement is ready."))
            finally:
                box.close()

            output = root / "out" / "transfers.csv"
            first = run_export(output, input_paths=[str(mbox_path)], append=True)
            self.assertEqual(first.messages_found, 50)
            self.assertEqual(first.skipped, 1)
            self.assertEqual(first.rows_written, 50)
            self.assertTrue(first.status_column)

            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(list(rows[0].keys()), columns_for(True))
            self.assertEqual(len(rows), 50)
            self.assertEqual(rows[0]["direction"], "sent")
            self.assertEqual(rows[0]["status"], "Deposited")
            self.assertEqual(rows[0]["name"], "Alex Rivera")
            self.assertEqual(rows[0]["email"], "person0@example.com")
            self.assertEqual(rows[0]["reference_number"], "CAref0000X")
            self.assertEqual(rows[0]["notes"], "note 0")
            self.assertEqual(rows[0]["date"], "2025-12-25")
            self.assertNotIn("parse_ok", rows[0])

            second = run_export(output, input_paths=[str(mbox_path)], append=True)
            self.assertEqual(second.rows_written, 0)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 50)

            other = root / "fresh.csv"
            renamed = run_export(other, input_paths=[str(mbox_path)], append=True)
            self.assertEqual(renamed.rows_written, 50)
            self.assertTrue(other.exists())

    def test_status_column_omitted_when_most_emails_lack_it(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "mail"
            folder.mkdir()
            for index in range(4):
                (folder / f"{index}.eml").write_bytes(
                    _eml(
                        f"<plain-{index}@example.com>",
                        "INTERAC e-Transfer",
                        (
                            f"To: Casey Lee\n"
                            f"Amount: ${index + 5}.00\n"
                            f"Email: casey{index}@example.com\n"
                            f"Reference Number: CAplain{index}Z\n"
                            f"Message: groceries\n"
                        ),
                    ).as_bytes()
                )
            (folder / "one-deposited.eml").write_bytes(
                _eml(
                    "<deposited@example.com>",
                    "INTERAC e-Transfer",
                    _transfer_body(9, status_line="The $10.00 (CAD) you sent to Alex Rivera was deposited.", name="Alex Rivera"),
                ).as_bytes()
            )

            output = root / "no-status.csv"
            result = run_export(output, input_paths=[str(folder)])
            self.assertEqual(result.messages_found, 5)
            self.assertFalse(result.status_column)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                header = next(csv.reader(handle))
            self.assertEqual(header, BASE_COLUMNS)
            self.assertNotIn("status", header)

    def test_zip_and_overwrite(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            eml_path = root / "one.eml"
            eml_path.write_bytes(
                _eml(
                    "<zip-1@example.com>",
                    "INTERAC e-Transfer",
                    _transfer_body(3, status_line="You sent $4.00 (CAD) to Alex Rivera and it was deposited.", name="Alex Rivera"),
                ).as_bytes()
            )
            archive = root / "mail.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.write(eml_path, "one.eml")

            output = root / "transfers.csv"
            first = run_export(output, input_paths=[str(archive)])
            self.assertEqual(first.rows_written, 1)

            replacement = root / "two.eml"
            replacement.write_bytes(
                _eml(
                    "<zip-2@example.com>",
                    "INTERAC e-Transfer",
                    "Your INTERAC e-Transfer to Jane Doe for the amount of $8.00 has been cancelled.\n"
                    "Reference Number: CAcan099\n",
                ).as_bytes()
            )
            code = main(["--input", str(replacement), "--output", str(output), "--no-append"])
            self.assertEqual(code, 0)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["reference_number"], "CAcan099")
            self.assertEqual(rows[0]["status"], "Cancelled")


if __name__ == "__main__":
    unittest.main()
