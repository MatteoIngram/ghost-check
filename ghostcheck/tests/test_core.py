from datetime import datetime, timedelta, timezone

import pytest

from ghostcheck import db, pipeline, survival, tracker
from ghostcheck.classifier import FakeClassifier, coerce
from ghostcheck.config import Settings
from ghostcheck.demo import demo_inbox
from ghostcheck.models import EmailInput
from ghostcheck.normalize import companies_match, normalize_company
from ghostcheck.prefilter import passes
from ghostcheck.stages import Kind, Stage

NOW = datetime(2026, 11, 27, 12, tzinfo=timezone.utc)


def mail(mid, days_ago, subject="Your application", body="Thank you for applying.", sender="X <no-reply@greenhouse.io>",
         thread=None):
    return EmailInput(id=mid, thread_id=thread, from_addr=sender, subject=subject, body=body,
                      received_at=NOW - timedelta(days=days_ago))


def run(emails, answers, now=NOW):
    conn = db.connect(":memory:")
    report = pipeline.process(conn, emails, FakeClassifier(answers), Settings())
    tracker.recompute_all(conn, 0.10, now)
    return conn, report


def apps(conn):
    return {r["company"]: dict(r) for r in conn.execute("SELECT * FROM applications")}


# ---------- normalisation & prefilter ----------

@pytest.mark.parametrize("a,b", [
    ("J.P. Morgan", "JPMorgan Chase & Co."),
    ("Goldman Sachs International", "Goldman Sachs"),
    ("Morgan Stanley & Co. International plc", "Morgan Stanley"),
    ("Barclays Early Careers", "Barclays"),
])
def test_company_aliases(a, b):
    assert companies_match(normalize_company(a), normalize_company(b))


def test_different_companies_do_not_match():
    assert not companies_match(normalize_company("Morgan Stanley"), normalize_company("Morgan Sindall"))


def test_prefilter_keeps_ats_and_drops_noise():
    assert passes(mail("1", 1))[0]
    alert = mail("2", 1, subject="30 new jobs for 'analyst'", body="Jobs you may be interested in",
                 sender="LinkedIn <jobalerts-noreply@linkedin.com>")
    assert not passes(alert)[0]
    personal = mail("3", 1, subject="Dinner?", body="See you at 8", sender="Friend <a@gmail.com>")
    assert not passes(personal)[0]
    rejection_plain = mail("4", 1, subject="Your application to Acme", body="Unfortunately we will not proceed.",
                           sender="Jane <jane@acme.com>")
    assert passes(rejection_plain)[0]


def test_coerce_guards_bad_model_output():
    c = coerce({"kind": "progress", "stage": "nonsense", "confidence": 7})
    assert c.kind == Kind.PROGRESS and c.stage == Stage.APPLIED and c.confidence == 1.0
    assert coerce({"kind": "whatever"}).kind == Kind.NOISE
    assert coerce({"kind": "progress", "stage": "offer"}).kind == Kind.OFFER


# ---------- state machine ----------

def test_full_progression_and_rejection():
    emails = [mail("a1", 30, thread="t1"), mail("a2", 20, thread="t1"), mail("a3", 5, thread="t1")]
    answers = {
        "a1": {"kind": "progress", "stage": "applied", "company": "Acme", "role": "Analyst", "confidence": .9},
        "a2": {"kind": "progress", "stage": "first_round", "company": "Acme", "confidence": .9},
        "a3": {"kind": "rejection", "company": "Acme", "confidence": .9},
    }
    conn, _ = run(emails, answers)
    a = apps(conn)["Acme"]
    assert a["stage"] == "first_round" and a["status"] == "rejected"


def test_out_of_order_input_is_sorted():
    emails = [mail("a3", 5), mail("a1", 30), mail("a2", 20)]
    answers = {
        "a1": {"kind": "progress", "stage": "applied", "company": "Acme", "confidence": .9},
        "a2": {"kind": "progress", "stage": "final_round", "company": "Acme", "confidence": .9},
        "a3": {"kind": "offer", "company": "Acme", "confidence": .9},
    }
    conn, _ = run(emails, answers)
    a = apps(conn)["Acme"]
    assert a["status"] == "offer" and a["stage"] == "offer"


def test_stage_never_moves_backwards():
    emails = [mail("a1", 30), mail("a2", 20), mail("a3", 10)]
    answers = {
        "a1": {"kind": "progress", "stage": "applied", "company": "Acme", "confidence": .9},
        "a2": {"kind": "progress", "stage": "second_round", "company": "Acme", "confidence": .9},
        "a3": {"kind": "progress", "stage": "assessment", "company": "Acme", "confidence": .9},
    }
    conn, _ = run(emails, answers)
    assert apps(conn)["Acme"]["stage"] == "second_round"


def test_two_roles_same_company_are_separate():
    emails = [mail("a1", 30), mail("b1", 25), mail("b2", 10)]
    answers = {
        "a1": {"kind": "progress", "stage": "applied", "company": "Acme Bank", "role": "Credit Analyst", "confidence": .9},
        "b1": {"kind": "progress", "stage": "applied", "company": "Acme Bank plc", "role": "Rates Trader", "confidence": .9},
        "b2": {"kind": "rejection", "company": "Acme Bank", "role": "Rates Trader", "confidence": .9},
    }
    conn, _ = run(emails, answers)
    rows = conn.execute("SELECT role, status FROM applications ORDER BY role").fetchall()
    assert [(r["role"], r["status"]) for r in rows] == [("Credit Analyst", "active"), ("Rates Trader", "rejected")]


def test_low_confidence_goes_to_review_and_does_not_change_status():
    emails = [mail("a1", 10), mail("a2", 5)]
    answers = {
        "a1": {"kind": "progress", "stage": "applied", "company": "Acme", "confidence": .9},
        "a2": {"kind": "rejection", "company": "Acme", "confidence": .4},
    }
    conn, report = run(emails, answers)
    assert report.needs_review == 1
    assert apps(conn)["Acme"]["status"] == "active"


def test_reply_after_presumed_rejection_reopens():
    emails = [mail("a1", 120)]
    answers = {"a1": {"kind": "progress", "stage": "applied", "company": "Acme", "confidence": .9},
               "a2": {"kind": "progress", "stage": "phone_screen", "company": "Acme", "confidence": .9}}
    conn, _ = run(emails, answers)
    assert apps(conn)["Acme"]["status"] == "presumed_rejected"
    pipeline.process(conn, [mail("a2", 1)], FakeClassifier(answers), Settings())
    tracker.recompute_all(conn, 0.10, NOW)
    assert apps(conn)["Acme"]["status"] == "active"


def test_reprocessing_is_idempotent():
    emails, clf = demo_inbox(NOW)
    conn = db.connect(":memory:")
    pipeline.process(conn, emails, clf, Settings())
    n_events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    calls = clf.calls
    pipeline.process(conn, emails, clf, Settings())
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == n_events
    assert clf.calls == calls


def test_classifier_errors_are_retried():
    class Flaky:
        def __init__(self):
            self.n = 0

        def classify(self, email):
            self.n += 1
            if self.n == 1:
                raise RuntimeError("rate limited")
            return coerce({"kind": "progress", "stage": "applied", "company": "Acme", "confidence": .9})

    conn = db.connect(":memory:")
    clf = Flaky()
    r1 = pipeline.process(conn, [mail("a1", 3)], clf, Settings())
    assert r1.errors == 1 and conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 0
    pipeline.process(conn, [mail("a1", 3)], clf, Settings())
    assert conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1


# ---------- silence model ----------

def test_p_alive_starts_at_pi_and_decreases():
    p = survival.PRIORS[Stage.FIRST_ROUND]
    values = [survival.p_alive(t, p) for t in (0, 3, 7, 14, 30, 90)]
    assert values[0] == pytest.approx(p.pi)   # before any silence, P(alive) = P(ever replies)
    assert all(a >= b for a, b in zip(values, values[1:]))
    assert values[-1] < 0.05


def test_fit_moves_towards_data():
    prior = survival.PRIORS[Stage.APPLIED]
    # Company responds fast and always: π up, median down.
    fast = survival.fit_stage(prior, [(3.0, True)] * 30)
    assert fast.pi > prior.pi and fast.median_days < prior.median_days
    # Long silences, no replies: π down.
    ghosted = survival.fit_stage(prior, [(60.0, False)] * 30)
    assert ghosted.pi < prior.pi


def test_prior_only_fit_returns_prior_mode():
    prior = survival.PRIORS[Stage.FINAL_ROUND]
    assert survival.fit_stage(prior, []) == prior


def test_days_until_threshold_consistent():
    p = survival.PRIORS[Stage.APPLIED]
    d = survival.days_until_threshold(p, 0.10)
    assert survival.p_alive(d - 0.5, p) >= 0.10 > survival.p_alive(d + 0.5, p)


def test_demo_end_to_end():
    emails, clf = demo_inbox(NOW)
    conn = db.connect(":memory:")
    report = pipeline.process(conn, emails, clf, Settings())
    tracker.recompute_all(conn, 0.10, NOW)
    a = apps(conn)
    assert report.filtered_out == 2 and clf.calls == len(emails) - 2
    assert a["Northbridge Capital"]["status"] == "offer"
    assert a["Albion Credit Partners"]["status"] == "presumed_rejected"
    assert a["Thameside Bank"]["status"] == "rejected" and a["Thameside Bank"]["stage"] == "assessment_centre"
    assert a["Fenwick Fixed Income"]["status"] == "withdrawn"
    assert a["Larkspur Investments"]["stage"] == "second_round"
