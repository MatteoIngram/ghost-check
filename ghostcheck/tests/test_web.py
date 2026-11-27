from fastapi.testclient import TestClient

from ghostcheck import db, pipeline
from ghostcheck.config import Settings
from ghostcheck.demo import demo_inbox
from ghostcheck.web.app import create_app


def make_client(tmp_path):
    path = tmp_path / "t.db"
    conn = db.connect(path)
    emails, clf = demo_inbox(db.utcnow())
    pipeline.process(conn, emails, clf, Settings())
    conn.close()
    return TestClient(create_app(path, Settings())), path


def test_pages_render(tmp_path):
    c, _ = make_client(tmp_path)
    r = c.get("/")
    assert r.status_code == 200 and "Northbridge Capital" in r.text
    assert c.get("/?status=rejected").status_code == 200
    assert c.get("/apps/1").status_code == 200
    assert c.get("/review").status_code == 200
    assert "Silence model" in c.get("/model").text
    assert c.get("/apps/9999").status_code == 404


def test_manual_override_and_review(tmp_path):
    c, path = make_client(tmp_path)
    conn = db.connect(path)
    app_id = conn.execute("SELECT id FROM applications WHERE company = 'Vantage Quant'").fetchone()[0]
    c.post(f"/apps/{app_id}/status", data={"manual_status": "withdrawn"})
    assert db.connect(path).execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()[0] == "withdrawn"
    c.post(f"/apps/{app_id}/status", data={"manual_status": "auto"})
    assert db.connect(path).execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()[0] == "active"

    ev = conn.execute("SELECT id, application_id FROM events WHERE needs_review = 1").fetchone()
    c.post(f"/events/{ev[0]}/resolve", data={"action": "confirm", "application_id": ev[1], "kind": "status_update"})
    assert db.connect(path).execute("SELECT COUNT(*) FROM events WHERE needs_review = 1").fetchone()[0] == 0


def test_add_and_merge(tmp_path):
    c, path = make_client(tmp_path)
    r = c.post("/apps/new", data={"company": "Kestrel Markets", "role": "", "applied_on": "2026-11-01"},
               follow_redirects=False)
    new_id = int(r.headers["location"].rsplit("/", 1)[1])
    target = db.connect(path).execute(
        "SELECT id FROM applications WHERE company = 'Kestrel Markets' AND id != ?", (new_id,)).fetchone()[0]
    c.post(f"/apps/{new_id}/merge", data={"into_id": target})
    assert db.connect(path).execute("SELECT COUNT(*) FROM applications WHERE company = 'Kestrel Markets'").fetchone()[0] == 1
