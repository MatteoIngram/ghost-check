"""Turning raw email (Gmail API payloads or RFC 822 messages) into plain text."""

from __future__ import annotations

import base64
import email.message
import html
import re
from email.utils import parseaddr
from html.parser import HTMLParser


class _TextExtractor(HTMLParser):
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "table"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(raw_html: str) -> str:
    p = _TextExtractor()
    try:
        p.feed(raw_html)
        text = "".join(p.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", raw_html)
    return clean_whitespace(html.unescape(text))


def clean_whitespace(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def domain_of(from_addr: str) -> str:
    _, addr = parseaddr(from_addr)
    return addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""


def _b64url(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def body_from_gmail_payload(payload: dict) -> str:
    """Walk a Gmail API 'full' payload; prefer text/plain, fall back to stripped HTML."""
    plain: list[str] = []
    htmls: list[str] = []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_b64url(data))
        elif data and mime == "text/html":
            htmls.append(_b64url(data))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    if plain:
        return clean_whitespace("\n".join(plain))
    if htmls:
        return html_to_text("\n".join(htmls))
    return ""


def body_from_message(msg: email.message.Message) -> str:
    """Same idea for an email.message.Message (mbox import)."""
    plain: list[str] = []
    htmls: list[str] = []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart":
            continue
        if part.get("Content-Disposition", "").lower().startswith("attachment"):
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        raw = part.get_payload(decode=True)
        if raw is None:
            continue
        text = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
        (plain if ctype == "text/plain" else htmls).append(text)
    if plain:
        return clean_whitespace("\n".join(plain))
    if htmls:
        return html_to_text("\n".join(htmls))
    return ""
