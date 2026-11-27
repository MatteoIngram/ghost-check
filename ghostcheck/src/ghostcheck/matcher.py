"""Entity resolution: which application does this email belong to?"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .models import Classification, EmailInput
from .normalize import companies_match, normalize_company, role_similarity
from .stages import Kind, Stage, Status

ROLE_MATCH = 85.0
ROLE_WEAK = 60.0
OPEN = {Status.ACTIVE.value, Status.PRESUMED_REJECTED.value}


@dataclass
class Match:
    application_id: int | None   # None => create a new application
    method: str
    needs_review: bool = False


def find_application(conn: sqlite3.Connection, cls: Classification, email: EmailInput) -> Match:
    cnorm = normalize_company(cls.company)

    # 1. Same Gmail thread (only if the company doesn't contradict it).
    if email.thread_id:
        row = conn.execute(
            "SELECT a.id, a.company_norm FROM app_threads t JOIN applications a ON a.id = t.application_id "
            "WHERE t.thread_id = ?",
            (email.thread_id,),
        ).fetchone()
        if row and (not cnorm or companies_match(cnorm, row["company_norm"])):
            return Match(row["id"], "thread")

    if not cnorm:
        return Match(None, "no_company", needs_review=True)

    apps = conn.execute(
        "SELECT id, company_norm, role, req_id, status, last_event_at FROM applications "
        "ORDER BY last_event_at DESC"
    ).fetchall()
    candidates = [a for a in apps if companies_match(cnorm, a["company_norm"])]
    if not candidates:
        return Match(None, "new")

    # 2. Requisition id.
    if cls.req_id:
        for a in candidates:
            if a["req_id"] and a["req_id"].strip().lower() == cls.req_id.strip().lower():
                return Match(a["id"], "req_id")

    is_new_application = cls.kind == Kind.PROGRESS and cls.stage in (None, Stage.APPLIED)
    open_ = [a for a in candidates if a["status"] in OPEN]

    # 3. Role similarity.
    if cls.role:
        scored = sorted(
            ((role_similarity(cls.role, a["role"]), a) for a in candidates if a["role"]),
            key=lambda x: x[0],
            reverse=True,
        )
        if scored and scored[0][0] >= ROLE_MATCH:
            return Match(scored[0][1]["id"], "role")
        roleless = [a for a in candidates if not a["role"]]
        if roleless:
            return Match(roleless[0]["id"], "company_fill_role")
        if is_new_application:
            return Match(None, "new_role")
        if open_:
            best_open = max(open_, key=lambda a: role_similarity(cls.role, a["role"]))
            sim = role_similarity(cls.role, best_open["role"])
            ambiguous = len(open_) > 1 or sim < ROLE_WEAK
            return Match(best_open["id"], "role_weak", needs_review=ambiguous)
        return Match(None, "new_role")

    # 4. Company only.
    if is_new_application and not open_:
        return Match(None, "reapply")
    if len(open_) == 1:
        return Match(open_[0]["id"], "company")
    if len(open_) > 1:
        return Match(open_[0]["id"], "company_ambiguous", needs_review=True)
    return Match(candidates[0]["id"], "company_closed")
