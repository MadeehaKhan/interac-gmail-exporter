"""Parse INTERAC e-Transfer notification emails."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from html import unescape


@dataclass
class TransferRecord:
    date: str
    direction: str
    status: str
    email: str
    name: str
    amount: str
    currency: str
    reference_number: str
    notes: str
    subject: str
    message_id: str
    parse_ok: bool


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SYSTEM_LOCAL = {"notify", "noreply", "no-reply", "donotreply", "mailer-daemon", "notifications"}


def strip_html(html: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", html)
    text = re.sub(r"(?i)</p>", "\n", text)
    text = re.sub(r"(?i)</tr>", "\n", text)
    text = re.sub(r"(?i)</div>", "\n", text)
    text = re.sub(r"(?i)</td>", " ", text)
    text = re.sub(r"(?i)</th>", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def normalize_text(body: str, subject: str) -> str:
    body_text = strip_html(body) if "<" in body and ">" in body else body
    combined = f"{subject}\n{body_text}"
    return unescape(combined).replace("\xa0", " ")


def normalize_message_id(value: str) -> str:
    return value.strip().strip("<>").lower()


_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _parse_named_date(token: str) -> str:
    match = re.fullmatch(r"([A-Za-z]{3,9}) (\d{1,2}),? (\d{4})", token.strip())
    if not match:
        return ""
    month = _MONTHS.get(match.group(1).lower())
    if not month:
        return ""
    try:
        return date(int(match.group(3)), month, int(match.group(2))).isoformat()
    except ValueError:
        return ""


def normalize_date(value: str) -> str:
    value = re.sub(r"\s+", " ", value or "").strip()
    if not value:
        return ""

    named = re.search(r"([A-Za-z]{3,9} \d{1,2},? \d{4})", value)
    if named:
        parsed_named = _parse_named_date(named.group(1))
        if parsed_named:
            return parsed_named

    token = value[:10] if re.match(r"\d{4}-\d{2}-\d{2}", value) else value
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(token, fmt).date().isoformat()
        except ValueError:
            continue

    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return value
    if parsed is None:
        return value
    return parsed.date().isoformat()


def _addresses_in(value: str) -> set[str]:
    return {match.group(0).lower().rstrip(".") for match in _EMAIL_RE.finditer(value or "")}


def classify(text: str, subject: str) -> tuple[str, str]:
    combined = f"{subject}\n{text}".lower()

    if re.search(r"\b(cancelled|canceled|annulée|annulé|annule)\b", combined):
        status = "Cancelled"
    elif re.search(r"\b(expired|expirée|expiré)\b", combined):
        status = "Expired"
    elif re.search(r"\b(declined|rejected|refused|refusée|refusé|refuse)\b", combined):
        status = "Rejected"
    elif re.search(
        r"(successfully deposited|automatically deposited|has been deposited|"
        r"was deposited|have been deposited|been successfully deposited|"
        r"a été déposé|a ete depose|déposé automatiquement|depose automatiquement|"
        r"has accepted|accepted your transfer|you have accepted|was accepted)",
        combined,
    ):
        status = "Deposited"
    elif re.search(
        r"(will be automatically deposited|will automatically|"
        r"funds await|waiting to be deposited|not yet been deposited|"
        r"has not been deposited|en attente|your funds await|"
        r"sent you money|vous a envoyé de l'argent)",
        combined,
    ):
        status = "Pending"
    else:
        status = ""

    sent = re.search(
        r"(you sent|you've sent|you have sent|your transfer to|your money transfer to|"
        r"e-transfer to|etransfer to|"
        r"vous avez envoyé|vous avez envoye|transfert envoyé|transfer sent)",
        combined,
    )
    received = re.search(
        r"(has sent you|sent you money|sent you \$|you(?:'ve| have) received|"
        r"your funds await|waiting to be deposited|deposited into your|"
        r"e-transfer from|etransfer from|"
        r"vous a envoyé|vous a envoye|sent from:)",
        combined,
    )
    if sent and not received:
        direction = "sent"
    elif received and not sent:
        direction = "received"
    elif sent and received:
        direction = "sent" if sent.start() < received.start() else "received"
    else:
        direction = "unknown"
    return direction, status


def _currency(text: str) -> str:
    if re.search(r"\bCAD\b|canadian|\$", text, re.I):
        return "CAD"
    return ""


def _normalize_amount(raw: str) -> str:
    cleaned = raw.strip().replace("\xa0", "").replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{2}", cleaned) or (
        "," in cleaned and "." not in cleaned
    ):
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    try:
        return f"{float(cleaned):.2f}"
    except ValueError:
        return ""


def extract_amount(text: str) -> tuple[str, str]:
    number = r"(\d{1,3}(?:[ ,]\d{3})*(?:[.,]\d{2})|\d+[.,]\d{2})"
    patterns = [
        rf"(?:amount|montant)[ \t]*:[ \t]*\$?[ \t]*{number}",
        rf"\$[ \t]*(\d{{1,3}}(?:,\d{{3}})*\.\d{{2}}|\d+\.\d{{2}})",
        rf"(\d{{1,3}}(?: \d{{3}})+,\d{{2}})[ \t]*(?:\$|\(CAD\)|CAD)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if not match:
            continue
        amount = _normalize_amount(match.group(1))
        if amount and amount != "0.00":
            return amount, _currency(text) or "CAD"
    return "", ""


def _looks_like_reference(token: str) -> bool:
    return len(token) >= 6 and any(character.isdigit() for character in token)


def extract_reference(text: str) -> str:
    patterns = [
        r"(?:reference|référence|confirmation)\s*(?:number|no\.?|#|numéro|numero)?\s*[:#\-]\s*([A-Za-z][A-Za-z0-9]{5,23})",
        r"(?:transaction|transfer)\s*(?:id|#)\s*[:#\-]\s*([A-Za-z][A-Za-z0-9]{5,23})",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            token = match.group(1).strip()
            if _looks_like_reference(token):
                return token
    return ""


def _clean_party_name(raw: str) -> str:
    name = re.sub(r"<[^>]+>", " ", raw)
    name = _EMAIL_RE.sub(" ", name)
    name = re.split(
        r"\s+(?:amount|montant|message|reference|référence|date|expiry)\s*:",
        name,
        maxsplit=1,
        flags=re.I,
    )[0]
    name = re.sub(r"\s+", " ", name).strip(" \t:|-")
    name = re.sub(r"^(?:hi|hello|bonjour)\s+", "", name, flags=re.I).strip()
    if "," in name:
        tail = name.split(",")[-1].strip()
        if tail:
            name = tail
    name = re.sub(r"^(?:hi|hello|bonjour)\s+[A-Za-z .'\-]{1,60}\s+", "", name, flags=re.I)
    name = name.strip(" \t:|-")
    if not name.endswith(("Inc.", "Ltd.", "Corp.", "LLC.", "INC.", "LTD.")):
        name = name.strip(".")
    name = name.strip()
    if len(name) < 2 or len(name) > 80:
        return ""
    if "@" in name or "http" in name.lower() or "/" in name:
        return ""
    words = name.split()
    if len(words) > 8:
        return ""
    lowered = name.lower()
    if lowered in {"you", "your", "the", "money", "transfer", "interac", "cad"}:
        return ""
    blocked = (
        "interac corp",
        "do not reply",
        "your funds",
        "this email",
        "reference number",
        "bank account",
        "financial institution",
        "click here",
    )
    if any(phrase in lowered for phrase in blocked):
        return ""
    if re.match(r"^(the|your|you|this|a|an|money|transfer)\b", lowered):
        return ""
    return name


def extract_name(text: str, subject: str, direction: str) -> str:
    del direction  # patterns themselves encode which party is named
    body_patterns = [
        r"([^\n]{2,80}?)\s+has sent you\b",
        r"([^\n]{2,80}?)\s+vous a envoy[ée]\b",
        r"sent from\s*:\s*([^\n]+)",
        r"you sent to\s+([^\n]+?)(?:\s+at\s+\S+@|\s+has\b|\s+was\b|\s+for\b|[.]|$)",
        r"vous avez envoy[ée]\s+(?:un virement\s+)?à\s+([^\n]+?)(?:\s+et\b|[.]|$)",
        r"your (?:money )?transfer to\s+([^\n]+?)\s+(?:was|has been|for the amount)\b",
        r"e-?transfer to\s+([^\n]+?)\s+(?:for the amount|was|has been)\b",
        r"e-?transfer from\s+([^\n]+?)\s+(?:for the amount|was|has been)\b",
        r"(?:recipient|destinataire|beneficiary)\s*:\s*([^\n]+)",
        r"(?:^|\n)\s*(?:to|à)\s*:\s*([^\n]+)",
        r"(?:sender|expéditeur|expediteur)\s*:\s*([^\n]+)",
    ]
    subject_patterns = [
        r"transfer to\s+(.+?)\s+(?:was|has been)\b",
        r"from\s+(.+?)\s+(?:has been|was)\b",
        r"received\b.+?\bfrom\s+(.+?)(?:\s+and\b|$)",
        r"^(.+?)\s+sent you\b",
        r"(?:^|:\s*)(.+?)\s+sent you\b",
    ]
    for source, patterns in ((text, body_patterns), (subject, subject_patterns)):
        for pattern in patterns:
            match = re.search(pattern, source, re.I | re.M)
            if not match:
                continue
            name = _clean_party_name(match.group(1))
            if name:
                return name
    return ""


def extract_email(text: str, exclude: set[str]) -> str:
    labeled = re.search(
        r"(?:e-?mail|courriel|recipient email|sender email)\s*[:\s]\s*([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})",
        text,
        re.I,
    )
    candidates: list[str] = []
    if labeled:
        candidates.append(labeled.group(1))
    at_match = re.search(
        r"\bat\s+([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})",
        text,
        re.I,
    )
    if at_match:
        candidates.append(at_match.group(1))
    candidates.extend(match.group(0) for match in _EMAIL_RE.finditer(text))

    excluded = {addr.lower().rstrip(".") for addr in exclude}
    for candidate in candidates:
        addr = candidate.strip().strip(".").lower()
        if not addr or addr in excluded:
            continue
        local, _, domain = addr.partition("@")
        if not domain or domain.endswith("interac.ca"):
            continue
        if local in _SYSTEM_LOCAL:
            continue
        return addr
    return ""


def extract_notes(text: str) -> str:
    match = re.search(
        r"(?:message|note|notes|memo|commentaire|mention)\s*:\s*(.+?)"
        r"(?=\b(?:reference\s*(?:number|no\.?|#)?|référence|transfer details|expiry|expiration|"
        r"please do not|ne pas répondre|this email was sent|for your security)\b|"
        r"\n\s*(?:date|amount|montant|sent from|expéditeur)\s*:|\Z)",
        text,
        re.I | re.S,
    )
    if not match:
        return ""
    notes = re.sub(r"\s+", " ", match.group(1)).strip(" \t-:|")
    if not notes or notes.lower() in {"none", "n/a", "na", "-", "—"}:
        return ""
    if len(notes) > 500:
        notes = notes[:500].rstrip()
    return notes


def extract_transfer_date(text: str) -> str:
    match = re.search(
        r"(?:^|\n)\s*date\s*:\s*([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        text,
        re.I,
    )
    if not match:
        return ""
    return normalize_date(match.group(1))


def parse_message(msg: dict) -> TransferRecord:
    subject = msg.get("subject", "") or ""
    body = msg.get("body", "") or ""
    text = normalize_text(body, "")
    direction, status = classify(text, subject)
    amount, currency = extract_amount(f"{subject}\n{text}")
    reference = extract_reference(f"{subject}\n{text}")
    name = extract_name(f"{subject}\n{text}", subject, direction)
    exclude = set()
    for key in ("from_email", "to_email", "delivered_to", "cc"):
        exclude |= _addresses_in(msg.get(key, "") or "")
    email_addr = extract_email(text, exclude)
    notes = extract_notes(text)
    body_date = extract_transfer_date(text)
    date = body_date or normalize_date(msg.get("date", "") or "")
    message_id = normalize_message_id(msg.get("id", "") or "")

    return TransferRecord(
        date=date,
        direction=direction,
        status=status,
        email=email_addr,
        name=name,
        amount=amount,
        currency=currency,
        reference_number=reference,
        notes=notes,
        subject=subject,
        message_id=message_id,
        parse_ok=bool(amount and reference),
    )
