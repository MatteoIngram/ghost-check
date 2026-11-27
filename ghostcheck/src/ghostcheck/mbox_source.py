"""Import a Google Takeout mbox export (useful to backfill history or test offline)."""

from __future__ import annotations

import hashlib
import mailbox
from datetime import timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterator

from .models import EmailInput
from .parsing import body_from_message


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def read_mbox(path: Path) -> Iterator[EmailInput]:
    for msg in mailbox.mbox(str(path)):
        try:
            received = parsedate_to_datetime(msg.get("Date"))
        except (TypeError, ValueError):
            continue
        if received.tzinfo is None:
            received = received.replace(tzinfo=timezone.utc)
        msgid = msg.get("Message-ID") or f"{msg.get('From')}|{msg.get('Date')}|{msg.get('Subject')}"
        # Takeout includes Gmail's thread id as X-GM-THRID (decimal); Gmail API uses hex.
        thrid = msg.get("X-GM-THRID")
        thread_id = format(int(thrid), "x") if thrid and thrid.strip().isdigit() else None
        yield EmailInput(
            id="mbox-" + hashlib.sha1(msgid.encode()).hexdigest()[:16],
            thread_id=thread_id,
            from_addr=_decode(msg.get("From")),
            subject=_decode(msg.get("Subject")),
            body=body_from_message(msg),
            received_at=received,
        )
