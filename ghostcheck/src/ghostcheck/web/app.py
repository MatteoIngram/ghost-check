"""Local dashboard (FastAPI + Jinja2). Binds to 127.0.0.1 by default; there is no auth."""

from __future__ import annotations

import json
import math
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .. import survival, tracker
from ..config import Settings
from ..db import connect, from_iso, get_meta, to_iso, utcnow
from ..normalize import normalize_company
from ..pipeline import create_application
from ..stages import STAGE_LABELS, STAGE_ORDER, STATUS_LABELS, Kind, Stage, Status, stage_rank

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
TEMPLATES.env.globals.update(STAGE_LABELS={s.value: l for s, l in STAGE_LABELS.items()},
                             STATUS_LABELS={s.value: l for s, l in STATUS_LABELS.items()},
                             STAGES=[s.value for s in STAGE_ORDER])


def _days_since(iso: str, now: datetime) -> int:
    return max(0, int((now - from_iso(iso)).total_seconds() // 86400))


def create_app(db_file: Path | str, settings: Settings, sync_fn: Callable[[], str] | None = None) -> FastAPI:
    app = FastAPI(title="ghostcheck", docs_url=None, redoc_url=None)
    state = {"syncing": False, "last_error": None}

    def db():
        return connect(db_file)

    def recompute(conn):
        tracker.recompute_all(conn, settings.presume_threshold)

    def review_count() -> int:
        conn = db()
        n = conn.execute("SELECT COUNT(*) FROM events WHERE needs_review = 1").fetchone()[0]
        conn.close()
        return n

    TEMPLATES.env.globals["review_count_fn"] = review_count

    def model_params() -> dict:
        with db() as conn:
            raw = get_meta(conn, "model_params")
        return json.loads(raw) if raw else {}

    # ---------- dashboard ----------
    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, status: str | None = None):
        now = utcnow()
        params = model_params()
        conn = db()
        apps = [dict(r) for r in conn.execute("SELECT * FROM applications ORDER BY last_event_at DESC")]
        review_count = conn.execute("SELECT COUNT(*) FROM events WHERE needs_review = 1").fetchone()[0]
        responded = {r[0] for r in conn.execute(
            "SELECT DISTINCT application_id FROM events WHERE needs_review = 0 AND "
            "(kind IN ('rejection','offer','status_update') OR (kind = 'progress' AND stage != 'applied'))")}
        stage_rows = conn.execute("SELECT application_id, stage FROM events WHERE needs_review = 0 "
                                  "AND stage IS NOT NULL AND application_id IS NOT NULL").fetchall()
        last_sync = get_meta(conn, "last_sync_at")
        last_report = get_meta(conn, "last_sync_report")
        conn.close()

        for a in apps:
            a["days_silent"] = _days_since(a["last_event_at"], now)
            a["presume_in"] = None
            if a["status"] == Status.ACTIVE.value and a["stage"] in params and not a["manual_status"]:
                p = params[a["stage"]]
                sp = survival.StageParams(pi=p["pi"], mu=math.log(p["median_days"]), sigma=p["sigma"])
                d = survival.days_until_threshold(sp, settings.presume_threshold)
                if d is not None:
                    a["presume_in"] = max(0, round(d - a["days_silent"]))

        total = len(apps)
        counts = {s.value: sum(1 for a in apps if a["status"] == s.value) for s in Status}
        interviewing = sum(1 for a in apps if a["status"] == Status.ACTIVE.value
                           and stage_rank(a["stage"]) >= stage_rank(Stage.VIDEO_INTERVIEW))
        kpis = {
            "total": total,
            "active": counts["active"],
            "interviewing": interviewing,
            "offers": counts["offer"],
            "rejected": counts["rejected"],
            "presumed": counts["presumed_rejected"],
            "response_rate": round(100 * len(responded) / total) if total else 0,
            "ghost_rate": round(100 * counts["presumed_rejected"] / total) if total else 0,
        }
        # Applications that actually went through each stage (an invite at that stage, or currently there).
        visited: dict[str, set[int]] = {s.value: set() for s in STAGE_ORDER}
        for a in apps:
            visited[a["stage"]].add(a["id"])
            visited[Stage.APPLIED.value].add(a["id"])
        for aid, st in stage_rows:
            if st in visited:
                visited[st].add(aid)
        funnel = [(STAGE_LABELS[s], len(visited[s.value])) for s in STAGE_ORDER]
        if status:
            apps = [a for a in apps if a["status"] == status]
        return TEMPLATES.TemplateResponse(request, "index.html", {
            "apps": apps, "kpis": kpis, "funnel": funnel, "filter": status, "review_count": review_count,
            "last_sync": last_sync, "last_report": last_report, "can_sync": sync_fn is not None,
            "syncing": state["syncing"], "sync_error": state["last_error"],
            "threshold": settings.presume_threshold,
        })

    # ---------- application detail ----------
    @app.get("/apps/{app_id}", response_class=HTMLResponse)
    def detail(request: Request, app_id: int):
        conn = db()
        a = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
        if not a:
            conn.close()
            raise HTTPException(404)
        events = conn.execute(
            "SELECT e.*, m.subject, m.snippet, m.from_addr FROM events e LEFT JOIN messages m ON m.id = e.message_id "
            "WHERE e.application_id = ? ORDER BY e.event_at DESC, e.id DESC", (app_id,)).fetchall()
        others = conn.execute("SELECT id, company, role FROM applications WHERE id != ? ORDER BY company",
                              (app_id,)).fetchall()
        conn.close()
        return TEMPLATES.TemplateResponse(request, "app.html", {
            "a": dict(a), "events": [dict(e) for e in events], "others": others,
            "days_silent": _days_since(a["last_event_at"], utcnow()),
        })

    @app.post("/apps/{app_id}/status")
    def set_status(app_id: int, manual_status: str = Form(...)):
        value = None if manual_status == "auto" else Status(manual_status).value
        with db() as conn:
            conn.execute("UPDATE applications SET manual_status = ? WHERE id = ?", (value, app_id))
            recompute(conn)
        return RedirectResponse(f"/apps/{app_id}", status_code=303)

    @app.post("/apps/{app_id}/edit")
    def edit(app_id: int, company: str = Form(...), role: str = Form(""), notes: str = Form("")):
        with db() as conn:
            conn.execute("UPDATE applications SET company = ?, company_norm = ?, role = ?, notes = ? WHERE id = ?",
                         (company.strip(), normalize_company(company), role.strip() or None, notes.strip() or None,
                          app_id))
        return RedirectResponse(f"/apps/{app_id}", status_code=303)

    @app.post("/apps/{app_id}/merge")
    def merge(app_id: int, into_id: int = Form(...)):
        if into_id == app_id:
            return RedirectResponse(f"/apps/{app_id}", status_code=303)
        with db() as conn:
            conn.execute("UPDATE events SET application_id = ? WHERE application_id = ?", (into_id, app_id))
            conn.execute("UPDATE app_threads SET application_id = ? WHERE application_id = ?", (into_id, app_id))
            conn.execute(
                "UPDATE applications SET created_at = MIN(created_at, (SELECT created_at FROM applications WHERE id = ?)) "
                "WHERE id = ?", (app_id, into_id))
            conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))
            recompute(conn)
        return RedirectResponse(f"/apps/{into_id}", status_code=303)

    @app.post("/apps/{app_id}/delete")
    def delete(app_id: int):
        with db() as conn:
            conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))
            recompute(conn)
        return RedirectResponse("/", status_code=303)

    @app.post("/apps/new")
    def new_app(company: str = Form(...), role: str = Form(""), applied_on: str = Form("")):
        when = to_iso(datetime.fromisoformat(applied_on)) if applied_on else to_iso(utcnow())
        with db() as conn:
            app_id = create_application(conn, company.strip(), role.strip() or None, None, None, when, "manual")
            recompute(conn)
        return RedirectResponse(f"/apps/{app_id}", status_code=303)

    # ---------- review queue ----------
    @app.get("/review", response_class=HTMLResponse)
    def review(request: Request):
        conn = db()
        events = conn.execute(
            "SELECT e.*, m.subject, m.snippet, m.from_addr, a.company AS app_company, a.role AS app_role "
            "FROM events e LEFT JOIN messages m ON m.id = e.message_id "
            "LEFT JOIN applications a ON a.id = e.application_id WHERE e.needs_review = 1 ORDER BY e.event_at DESC"
        ).fetchall()
        apps = conn.execute("SELECT id, company, role FROM applications ORDER BY company").fetchall()
        conn.close()
        return TEMPLATES.TemplateResponse(request, "review.html", {
            "events": [dict(e) for e in events], "apps": apps, "kinds": [k.value for k in Kind if k != Kind.NOISE],
        })

    @app.post("/events/{event_id}/resolve")
    def resolve(event_id: int, action: str = Form(...), application_id: int | None = Form(None),
                kind: str | None = Form(None), stage: str | None = Form(None)):
        with db() as conn:
            if action == "noise":
                conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            else:
                if application_id:
                    conn.execute("UPDATE events SET application_id = ? WHERE id = ?", (application_id, event_id))
                if kind:
                    st = stage or None
                    if kind == Kind.OFFER.value:
                        st = Stage.OFFER.value
                    conn.execute("UPDATE events SET kind = ?, stage = ? WHERE id = ?", (Kind(kind).value, st, event_id))
                conn.execute("UPDATE events SET needs_review = 0 WHERE id = ?", (event_id,))
            conn.execute("DELETE FROM applications WHERE source != 'manual' AND id NOT IN "
                         "(SELECT DISTINCT application_id FROM events WHERE application_id IS NOT NULL)")
            recompute(conn)
        return RedirectResponse("/review", status_code=303)

    # ---------- model ----------
    @app.get("/model", response_class=HTMLResponse)
    def model(request: Request):
        params = model_params()
        rows = []
        for s in STAGE_ORDER:
            if s.value not in params:
                continue
            p = params[s.value]
            prior = survival.PRIORS[s]
            sp = survival.StageParams(pi=p["pi"], mu=math.log(p["median_days"]), sigma=p["sigma"])
            rows.append({
                "stage": STAGE_LABELS[s], "pi": p["pi"], "median": p["median_days"], "n": p["n_obs"],
                "prior_pi": prior.pi, "prior_median": prior.median_days,
                "presume_after": survival.days_until_threshold(sp, settings.presume_threshold),
                "curve": [round(100 * survival.p_alive(d, sp)) for d in (7, 14, 21, 30, 45, 60)],
            })
        return TEMPLATES.TemplateResponse(request, "model.html", {
            "rows": rows, "threshold": settings.presume_threshold, "days": (7, 14, 21, 30, 45, 60),
        })

    # ---------- sync ----------
    @app.post("/sync")
    def sync():
        if sync_fn is None or state["syncing"]:
            return RedirectResponse("/", status_code=303)

        def run():
            state["syncing"], state["last_error"] = True, None
            try:
                sync_fn()
            except Exception as exc:
                state["last_error"] = str(exc)[:300]
            finally:
                state["syncing"] = False

        threading.Thread(target=run, daemon=True).start()
        return RedirectResponse("/", status_code=303)

    return app
