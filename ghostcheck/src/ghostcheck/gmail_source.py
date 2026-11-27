"""Read-only Gmail access via the Gmail API, using the user's own OAuth client."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterator

from .models import EmailInput
from .parsing import body_from_gmail_payload

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def authorize(client_secret: Path, token_out: Path) -> None:
    """Run the browser consent flow once and store a refresh token locally."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    token_out.write_text(creds.to_json())
    token_out.chmod(0o600)


def load_credentials(token_path: Path):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not token_path.exists():
        raise RuntimeError("Not connected to Gmail. Run `ghostcheck auth` first.")
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json())
        else:
            raise RuntimeError("Gmail authorisation expired. Run `ghostcheck auth` again.")
    return creds


def _header(headers: list[dict], name: str) -> str:
    for h in headers:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


class GmailSource:
    def __init__(self, creds):
        from googleapiclient.discovery import build

        self._svc = build("gmail", "v1", credentials=creds, cache_discovery=False)

    def list_ids(self, query: str) -> list[str]:
        ids: list[str] = []
        req = self._svc.users().messages().list(userId="me", q=query, maxResults=500)
        while req is not None:
            resp = req.execute()
            ids.extend(m["id"] for m in resp.get("messages", []))
            req = self._svc.users().messages().list_next(req, resp)
        return ids

    def get(self, message_id: str) -> EmailInput:
        m = self._svc.users().messages().get(userId="me", id=message_id, format="full").execute()
        payload = m.get("payload", {})
        headers = payload.get("headers", [])
        if m.get("internalDate"):
            received = datetime.fromtimestamp(int(m["internalDate"]) / 1000, tz=timezone.utc)
        else:
            received = parsedate_to_datetime(_header(headers, "Date"))
        return EmailInput(
            id=m["id"],
            thread_id=m.get("threadId"),
            from_addr=_header(headers, "From"),
            subject=_header(headers, "Subject"),
            body=body_from_gmail_payload(payload),
            received_at=received,
        )

    def fetch(self, ids: list[str]) -> Iterator[EmailInput]:
        for mid in ids:
            yield self.get(mid)
