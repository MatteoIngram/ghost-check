"""State machine and status recomputation.

An application's state is always *derived* by folding its confirmed events in time
order, so out-of-order imports, merges and manual edits can never leave it inconsistent.
The silence model is then applied on top for active applications.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from . import survival
from .db import from_iso, set_meta, to_iso, utcnow
from .stages import RESPONSE_KINDS, Kind, Stage, Status, furthest

REOPENABLE = {Status.REJECTED, Status.PRESUMED_REJECTED, Status.WITHDRAWN}


@dataclass
class FoldResult:
    stage: Stage
    status: Status
    last_event_at: datetime
    status_changed_at: datetime | None
    observations: list[tuple[Stage, float, bool]]   # (waiting stage, days, responded)
    open_since: tuple[Stage, datetime] | None        # interval still waiting for a reply


def _confirmed_events(conn: sqlite3.Connection, app_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM events WHERE application_id = ? AND needs_review = 0 AND kind != ? "
        "ORDER BY event_at, id",
        (app_id, Kind.NOISE.value),
    ).fetchall()


def fold(app: sqlite3.Row, events: list[sqlite3.Row]) -> FoldResult:
    stage, status = Stage.APPLIED, Status.ACTIVE
    last = from_iso(app["created_at"])
    changed: datetime | None = None
    obs: list[tuple[Stage, float, bool]] = []
    # The event that created the application starts the clock; it is not itself a response.
    waiting: tuple[Stage, datetime] | None = None if events else (stage, last)

    for e in events:
        kind = Kind(e["kind"])
        at = from_iso(e["event_at"])
        prev_status = status
        # Automated "we received your application" mail is not a decision by the company.
        is_ack = kind == Kind.PROGRESS and (e["stage"] or Stage.APPLIED.value) == Stage.APPLIED.value

        if waiting and kind in RESPONSE_KINDS and not is_ack:
            days = max((at - waiting[1]).total_seconds() / 86400, 0.0)
            obs.append((waiting[0], days, True))
        elif waiting and kind == Kind.WITHDRAWAL:
            days = max((at - waiting[1]).total_seconds() / 86400, 0.0)
            obs.append((waiting[0], days, False))

        if kind == Kind.PROGRESS:
            stage = furthest(stage, e["stage"] or Stage.APPLIED)
            if status in REOPENABLE:
                status = Status.ACTIVE
        elif kind == Kind.STATUS_UPDATE:
            if status == Status.PRESUMED_REJECTED:
                status = Status.ACTIVE
        elif kind == Kind.REJECTION:
            status = Status.REJECTED
        elif kind == Kind.OFFER:
            stage, status = Stage.OFFER, Status.OFFER
        elif kind == Kind.WITHDRAWAL:
            status = Status.WITHDRAWN

        if status != prev_status:
            changed = at
        last = max(last, at)
        if is_ack and waiting:
            continue  # duplicate acknowledgement: keep the original clock running
        waiting = (stage, at) if status == Status.ACTIVE and stage != Stage.OFFER else None

    return FoldResult(stage, status, last, changed, obs, waiting)


def recompute_all(conn: sqlite3.Connection, threshold: float, now: datetime | None = None) -> dict:
    """Refold every application, refit the silence model, update statuses. Returns fitted params."""
    now = now or utcnow()
    apps = conn.execute("SELECT * FROM applications").fetchall()
    folded: dict[int, FoldResult] = {}
    observations: dict[Stage, list[tuple[float, bool]]] = {}

    for app in apps:
        fr = fold(app, _confirmed_events(conn, app["id"]))
        folded[app["id"]] = fr
        for st, days, responded in fr.observations:
            observations.setdefault(st, []).append((days, responded))
        # Still-pending interval is right-censored at the current silence
        # (skipped if the user closed it manually: we don't know what happened).
        if fr.open_since and not app["manual_status"]:
            st, since = fr.open_since
            observations.setdefault(st, []).append(((now - since).total_seconds() / 86400, False))

    params = survival.fit_all(observations)

    for app in apps:
        fr = folded[app["id"]]
        status, p = fr.status, None
        if app["manual_status"]:
            status = Status(app["manual_status"])
        elif fr.status == Status.ACTIVE and fr.open_since and fr.open_since[0] in params:
            st, since = fr.open_since
            silence = (now - since).total_seconds() / 86400
            p = survival.p_alive(silence, params[st])
            if p < threshold:
                status = Status.PRESUMED_REJECTED
        changed = app["status_changed_at"]
        if status.value != app["status"]:
            changed = to_iso(now if status == Status.PRESUMED_REJECTED else (fr.status_changed_at or now))
        conn.execute(
            "UPDATE applications SET stage = ?, status = ?, last_event_at = ?, p_alive = ?, "
            "status_changed_at = ? WHERE id = ?",
            (fr.stage.value, status.value, to_iso(fr.last_event_at), p, changed, app["id"]),
        )

    set_meta(conn, "model_params", json.dumps({
        s.value: {"pi": v.pi, "median_days": v.median_days, "sigma": v.sigma, "n_obs": v.n_obs}
        for s, v in params.items()
    }))
    conn.commit()
    return params
