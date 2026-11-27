"""Orchestration: emails in -> prefilter -> classify -> match -> events -> recompute."""

from __future__ import annotations

import logging
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Iterable

from . import prefilter, tracker
from .classifier import Classifier
from .config import Settings
from .db import from_iso, get_meta, set_meta, to_iso, utcnow
from .matcher import find_application
from .models import Classification, EmailInput
from .normalize import normalize_company
from .parsing import domain_of
from .stages import Kind, Stage, Status

log = logging.getLogger("ghostcheck")
_sync_lock = threading.Lock()


@dataclass
class SyncReport:
    seen: int = 0
    skipped_existing: int = 0
    filtered_out: int = 0
    classified: int = 0
    events: int = 0
    new_applications: int = 0
    needs_review: int = 0
    errors: int = 0
    error_messages: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{self.seen} emails seen, {self.filtered_out} filtered locally, {self.classified} classified, "
                f"{self.events} events, {self.new_applications} new applications, "
                f"{self.needs_review} need review, {self.errors} errors")


def _thread_tracked(conn: sqlite3.Connection, thread_id: str | None) -> bool:
    if not thread_id:
        return False
    return conn.execute("SELECT 1 FROM app_threads WHERE thread_id = ?", (thread_id,)).fetchone() is not None


def _store_message(conn, email: EmailInput, score: int, state: str, settings: Settings) -> None:
    snippet = " ".join(email.body.split())[:300] if settings.store_snippets else None
    conn.execute(
        "INSERT INTO messages(id, thread_id, from_addr, from_domain, subject, snippet, received_at, "
        "prefilter_score, state) VALUES (?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET state = excluded.state, prefilter_score = excluded.prefilter_score, "
        "snippet = excluded.snippet",
        (email.id, email.thread_id, email.from_addr, domain_of(email.from_addr), email.subject, snippet,
         to_iso(email.received_at), score, state),
    )


def create_application(conn, company: str, role: str | None, req_id: str | None, ats: str | None,
                       created_at: str, source: str) -> int:
    cur = conn.execute(
        "INSERT INTO applications(company, company_norm, role, req_id, ats, stage, status, source, "
        "created_at, last_event_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (company, normalize_company(company), role, req_id, ats, Stage.APPLIED.value, Status.ACTIVE.value,
         source, created_at, created_at),
    )
    return int(cur.lastrowid)


def record(conn: sqlite3.Connection, email: EmailInput, cls: Classification, settings: Settings,
           report: SyncReport) -> None:
    """Attach one classified email to an application (creating it if needed)."""
    if cls.kind == Kind.NOISE:
        return
    match = find_application(conn, cls, email)
    at = to_iso(email.received_at)
    app_id = match.application_id
    if app_id is None:
        company = cls.company or "Unknown company"
        source = "email" if cls.kind == Kind.PROGRESS and cls.stage == Stage.APPLIED else "inferred"
        app_id = create_application(conn, company, cls.role, cls.req_id, cls.ats, at, source)
        report.new_applications += 1
    else:
        # Fill in details the first email didn't have.
        conn.execute(
            "UPDATE applications SET role = COALESCE(role, ?), req_id = COALESCE(req_id, ?), "
            "ats = COALESCE(ats, ?) WHERE id = ?",
            (cls.role, cls.req_id, cls.ats, app_id),
        )
        # An application can't predate the first email we have about it.
        conn.execute("UPDATE applications SET created_at = MIN(created_at, ?) WHERE id = ?", (at, app_id))

    needs_review = match.needs_review or cls.confidence < settings.min_confidence
    conn.execute(
        "INSERT INTO events(application_id, message_id, kind, stage, confidence, company, role, req_id, ats, "
        "event_at, summary, match_method, needs_review) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (app_id, email.id, cls.kind.value, cls.stage.value if cls.stage else None, cls.confidence, cls.company,
         cls.role, cls.req_id, cls.ats, at, cls.summary, match.method, int(needs_review)),
    )
    if email.thread_id:
        conn.execute("INSERT OR IGNORE INTO app_threads(thread_id, application_id) VALUES (?, ?)",
                     (email.thread_id, app_id))
    report.events += 1
    report.needs_review += int(needs_review)


def process(conn: sqlite3.Connection, emails: Iterable[EmailInput], classifier: Classifier,
            settings: Settings, report: SyncReport | None = None) -> SyncReport:
    report = report or SyncReport()
    batch = sorted(emails, key=lambda e: e.received_at)   # oldest first: state builds forward in time
    for email in batch:
        report.seen += 1
        row = conn.execute("SELECT state FROM messages WHERE id = ?", (email.id,)).fetchone()
        if row and row["state"] != "error":
            report.skipped_existing += 1
            continue
        ok, score = prefilter.passes(email, _thread_tracked(conn, email.thread_id))
        if not ok:
            _store_message(conn, email, score, "skipped", settings)
            report.filtered_out += 1
            continue
        try:
            cls = classifier.classify(email)
        except Exception as exc:  # network, rate limit, bad output: retry on next sync
            log.warning("classification failed for %s: %s", email.id, exc)
            _store_message(conn, email, score, "error", settings)
            report.errors += 1
            if len(report.error_messages) < 5:
                report.error_messages.append(str(exc)[:200])
            conn.commit()
            continue
        _store_message(conn, email, score, "classified", settings)
        report.classified += 1
        record(conn, email, cls, settings, report)
        conn.commit()
    tracker.recompute_all(conn, settings.presume_threshold)
    return report


def sync_gmail(conn: sqlite3.Connection, source, classifier: Classifier, settings: Settings) -> SyncReport:
    """Incremental Gmail sync. `source` is a GmailSource (or anything with list_ids/get)."""
    if not _sync_lock.acquire(blocking=False):
        r = SyncReport()
        r.error_messages.append("A sync is already running.")
        return r
    try:
        now = utcnow()
        last = get_meta(conn, "last_sync_at")
        since = from_iso(last) - timedelta(days=1) if last else now - timedelta(days=settings.initial_lookback_days)
        ids = source.list_ids(prefilter.gmail_query(int(since.timestamp())))
        retry = [r["id"] for r in conn.execute("SELECT id FROM messages WHERE state = 'error'")]
        known = {r["id"] for r in conn.execute("SELECT id FROM messages WHERE state != 'error'")}
        todo = [i for i in dict.fromkeys(ids + retry) if i not in known]
        report = SyncReport(skipped_existing=len(ids) - len([i for i in ids if i not in known]))
        emails = []
        for mid in todo:
            try:
                emails.append(source.get(mid))
            except Exception as exc:
                report.errors += 1
                report.error_messages.append(f"fetch {mid}: {exc}"[:200])
        process(conn, emails, classifier, settings, report)
        report.seen += report.skipped_existing
        set_meta(conn, "last_sync_at", to_iso(now))
        set_meta(conn, "last_sync_report", report.summary())
        conn.commit()
        return report
    finally:
        _sync_lock.release()
