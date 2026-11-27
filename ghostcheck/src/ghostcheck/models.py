"""Plain data objects passed between pipeline steps."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .stages import Kind, Stage


@dataclass
class EmailInput:
    id: str
    thread_id: str | None
    from_addr: str
    subject: str
    body: str
    received_at: datetime


@dataclass
class Classification:
    kind: Kind
    stage: Stage | None
    company: str | None
    role: str | None
    req_id: str | None
    ats: str | None
    summary: str
    confidence: float
