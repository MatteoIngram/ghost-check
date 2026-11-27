import base64
import mailbox
from email.message import EmailMessage

from ghostcheck.mbox_source import read_mbox
from ghostcheck.parsing import body_from_gmail_payload, domain_of, html_to_text


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def test_gmail_payload_prefers_plain_text():
    payload = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": b64("Unfortunately we will not proceed.")}},
        {"mimeType": "text/html", "body": {"data": b64("<p>HTML version</p>")}},
    ]}
    assert body_from_gmail_payload(payload) == "Unfortunately we will not proceed."


def test_gmail_payload_html_fallback_strips_tags_and_styles():
    payload = {"mimeType": "text/html", "body": {"data": b64(
        "<html><head><style>.x{color:red}</style></head><body><p>Hello&nbsp;there</p><script>x()</script></body></html>")}}
    assert body_from_gmail_payload(payload) == "Hello there"


def test_html_and_domain_helpers():
    assert "Interview" in html_to_text("<div>Interview<br>invite</div>")
    assert domain_of("Acme Recruiting <no-reply@hire.lever.co>") == "hire.lever.co"
    assert domain_of("not an address") == ""


def test_read_mbox(tmp_path):
    path = tmp_path / "takeout.mbox"
    box = mailbox.mbox(str(path))
    msg = EmailMessage()
    msg["From"] = "Acme <no-reply@greenhouse.io>"
    msg["Subject"] = "Thank you for applying"
    msg["Date"] = "Mon, 02 Nov 2026 10:00:00 +0000"
    msg["Message-ID"] = "<abc@acme>"
    msg["X-GM-THRID"] = "1790000000000000000"
    msg.set_content("We received your application.")
    box.add(msg)
    box.flush()
    emails = list(read_mbox(path))
    assert len(emails) == 1
    e = emails[0]
    assert e.subject == "Thank you for applying" and "received your application" in e.body
    assert e.thread_id == format(1790000000000000000, "x") and e.id.startswith("mbox-")
