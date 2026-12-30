"""Load INTERAC notices from local mail downloads (.mbox, .eml, .zip)."""

from __future__ import annotations

import email
import hashlib
import mailbox
import tempfile
import zipfile
from dataclasses import dataclass, field
from email.header import decode_header
from pathlib import Path
from typing import Callable

MAIL_SUFFIXES = {".mbox", ".mbx", ".box", ".eml", ".zip"}
MAX_ZIP_MEMBER = 200_000_000


@dataclass
class LoadResult:
    messages: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def decode_header_value(value: str | None) -> str:
    if not value:
        return ""
    chunks: list[str] = []
    for text, encoding in decode_header(value):
        if isinstance(text, bytes):
            chunks.append(text.decode(encoding or "utf-8", errors="replace"))
        else:
            chunks.append(text)
    return "".join(chunks).strip()


def extract_email_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        plain: list[str] = []
        html: list[str] = []
        for part in msg.walk():
            if part.get_content_type() not in {"text/plain", "text/html"}:
                continue
            disposition = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            payload = part.get_payload(decode=True)
            if not isinstance(payload, bytes):
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if part.get_content_type() == "text/plain":
                plain.append(decoded)
            else:
                html.append(decoded)
        if plain:
            return "\n".join(plain)
        return "\n".join(html)

    payload = msg.get_payload(decode=True)
    if isinstance(payload, bytes):
        charset = msg.get_content_charset() or "utf-8"
        return payload.decode(charset, errors="replace")
    if isinstance(payload, str):
        return payload
    return ""


def message_to_dict(msg: email.message.Message) -> dict:
    subject = decode_header_value(msg.get("Subject"))
    from_email = decode_header_value(msg.get("From"))
    to_email = decode_header_value(msg.get("To"))
    date = decode_header_value(msg.get("Date"))
    delivered = decode_header_value(msg.get("Delivered-To"))
    cc = decode_header_value(msg.get("Cc"))
    body = extract_email_body(msg)
    message_id = decode_header_value(msg.get("Message-ID") or msg.get("Message-Id"))
    if not message_id:
        digest = hashlib.sha256(f"{subject}|{date}|{body[:2000]}".encode("utf-8", errors="replace")).hexdigest()
        message_id = f"local-{digest[:24]}"
    return {
        "id": message_id,
        "date": date,
        "subject": subject,
        "from_email": from_email,
        "to_email": to_email,
        "delivered_to": delivered,
        "cc": cc,
        "body": body,
    }


def _progress(on_progress: Callable[[str], None] | None, message: str) -> None:
    if on_progress:
        on_progress(message)


def load_eml_bytes(data: bytes) -> dict:
    return message_to_dict(email.message_from_bytes(data))


def load_eml(path: Path) -> dict:
    return load_eml_bytes(path.read_bytes())


def load_mbox(path: Path, on_progress: Callable[[str], None] | None = None) -> list[dict]:
    box = mailbox.mbox(path, create=False)
    messages: list[dict] = []
    try:
        total = len(box)
        for index, msg in enumerate(box, start=1):
            messages.append(message_to_dict(msg))
            if on_progress and (index == 1 or index % 25 == 0 or index == total):
                _progress(on_progress, f"Reading {path.name}: message {index} of {total}…")
    finally:
        box.close()
    return messages


def load_zip(path: Path, on_progress: Callable[[str], None] | None = None) -> LoadResult:
    result = LoadResult()
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        result.warnings.append(f"Skipped {path.name}: not a valid zip file.")
        return result

    with archive:
        members = [info for info in archive.infolist() if not info.is_dir()]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for info in members:
                name = Path(info.filename).name
                if not name or name.startswith("."):
                    continue
                suffix = Path(name).suffix.lower()
                if suffix not in {".mbox", ".mbx", ".box", ".eml"}:
                    continue
                if info.file_size > MAX_ZIP_MEMBER:
                    result.warnings.append(f"Skipped {name}: larger than 200 MB.")
                    continue
                _progress(on_progress, f"Reading {name} from {path.name}…")
                data = archive.read(info)
                if suffix == ".eml":
                    result.messages.append(load_eml_bytes(data))
                    continue
                extracted = tmp_dir / name
                extracted.write_bytes(data)
                result.messages.extend(load_mbox(extracted, on_progress))
    if not result.messages and not result.warnings:
        result.warnings.append(f"{path.name} did not contain .mbox or .eml files.")
    return result


def iter_mail_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    if not path.is_dir():
        return []
    found: list[Path] = []
    for candidate in sorted(path.rglob("*")):
        if not candidate.is_file():
            continue
        if candidate.name.startswith(".") or candidate.name.startswith("._"):
            continue
        if "__MACOSX" in candidate.parts:
            continue
        if candidate.suffix.lower() in MAIL_SUFFIXES:
            found.append(candidate)
    return found


def load_messages(
    paths: list[str | Path],
    on_progress: Callable[[str], None] | None = None,
) -> LoadResult:
    result = LoadResult()
    files: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"No such file or folder: {path}")
        expanded = iter_mail_files(path)
        if path.is_dir() and not expanded:
            result.warnings.append(f"No mail files found in {path}.")
        files.extend(expanded)

    seen: set[Path] = set()
    unique: list[Path] = []
    for path in files:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)

    if not unique:
        return result

    _progress(on_progress, f"Loading {len(unique)} mail file(s)…")
    for index, path in enumerate(unique, start=1):
        suffix = path.suffix.lower()
        _progress(on_progress, f"({index}/{len(unique)}) {path.name}")
        try:
            if suffix == ".zip":
                loaded = load_zip(path, on_progress)
                result.messages.extend(loaded.messages)
                result.warnings.extend(loaded.warnings)
            elif suffix == ".eml":
                result.messages.append(load_eml(path))
            elif suffix in {".mbox", ".mbx", ".box"}:
                result.messages.extend(load_mbox(path, on_progress))
            else:
                head = path.read_bytes()[:64]
                if head.startswith(b"From "):
                    result.messages.extend(load_mbox(path, on_progress))
                else:
                    result.messages.append(load_eml(path))
        except Exception as exc:
            result.warnings.append(f"Could not read {path.name}: {exc}")

    _progress(on_progress, f"Loaded {len(result.messages)} message(s).")
    return result
