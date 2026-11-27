"""Synthetic inbox for the demo and tests. All companies are fictional."""

from __future__ import annotations

from datetime import datetime, timedelta

from .classifier import FakeClassifier
from .models import EmailInput

# (company, role, ats domain, [(days_ago, kind, stage, subject, body, confidence)])
SCENARIOS = [
    ("Northbridge Capital", "Summer Analyst – Markets", "greenhouse.io", [
        (60, "progress", "applied", "Thank you for applying to Northbridge Capital", "We have received your application for Summer Analyst – Markets.", 0.98),
        (52, "progress", "assessment", "Next steps: online assessment", "Please complete the numerical reasoning test within 5 days.", 0.97),
        (41, "progress", "video_interview", "Invitation to HireVue interview", "We'd like to invite you to a video interview.", 0.97),
        (30, "progress", "first_round", "Interview invitation – Summer Analyst", "We'd like to invite you to an interview with the desk.", 0.95),
        (19, "progress", "final_round", "Superday invitation", "Congratulations, we'd like to invite you to our Superday.", 0.96),
        (4, "offer", "offer", "Your offer from Northbridge Capital", "We are delighted to offer you a place on our Summer Analyst programme.", 0.99),
    ]),
    ("Halden & Rowe", "Graduate Analyst", "myworkday.com", [
        (45, "progress", "applied", "Application received – Graduate Analyst", "Thank you for your application.", 0.98),
        (31, "rejection", None, "Update on your application", "Unfortunately we will not be progressing your application on this occasion.", 0.97),
    ]),
    ("Meridian Asset Management", "Fixed Income Analyst", "lever.co", [
        (44, "progress", "applied", "Thanks for applying to Meridian", "We have received your application for Fixed Income Analyst.", 0.98),
        (36, "progress", "video_interview", "Video interview invitation", "Please record your video interview via HireVue.", 0.96),
    ]),
    ("Kestrel Markets", "Sales & Trading Analyst", "ashbyhq.com", [
        (21, "progress", "applied", "Application received – Sales & Trading", "Thank you for applying.", 0.98),
        (15, "progress", "assessment", "Online test invitation", "Please complete the online assessment.", 0.97),
        (5, "progress", "first_round", "Interview invitation", "We'd like to invite you to a first-round interview.", 0.95),
    ]),
    ("Albion Credit Partners", "Credit Analyst", "smartrecruiters.com", [
        (88, "progress", "applied", "Your application to Albion Credit Partners", "Thank you for your application for Credit Analyst.", 0.98),
    ]),
    ("Vantage Quant", "Quantitative Researcher", "greenhouse.io", [
        (8, "progress", "applied", "Thank you for applying to Vantage Quant", "We received your application.", 0.98),
    ]),
    ("Thameside Bank", "Risk Graduate Programme", "tal.net", [
        (50, "progress", "applied", "Application submitted", "Your application for the Risk Graduate Programme has been submitted.", 0.98),
        (43, "progress", "assessment", "Online assessment", "Please complete the situational judgement test.", 0.96),
        (26, "progress", "assessment_centre", "Assessment centre invitation", "We'd like to invite you to our assessment centre.", 0.96),
        (12, "rejection", "assessment_centre", "Your application", "Unfortunately, on this occasion, we will not be offering you a place.", 0.96),
    ]),
    ("Corvid Analytics", "Data Analyst", "workable.com", [
        (30, "progress", "applied", "Thanks for applying!", "We received your application for Data Analyst.", 0.98),
        (9, "status_update", None, "An update on your application", "We are still reviewing applications and will be in touch.", 0.55),
    ]),
    ("Larkspur Investments", "Investment Analyst", "teamtailor.com", [
        (26, "progress", "applied", "Application received", "Thank you for applying to Larkspur.", 0.98),
        (19, "progress", "phone_screen", "Quick call?", "Could we schedule a call with our recruitment team?", 0.93),
        (12, "progress", "first_round", "Interview invitation", "We'd like to invite you to an interview.", 0.95),
        (3, "progress", "second_round", "Second round interview", "We'd like to invite you to a second interview.", 0.95),
    ]),
    ("Oakhurst Securities", "Equity Research Associate", "icims.com", [
        (72, "progress", "applied", "Thank you for your application", "We have received your application.", 0.98),
        (66, "rejection", None, "Your application to Oakhurst", "Unfortunately we have decided to move forward with other candidates.", 0.97),
    ]),
    ("Fenwick Fixed Income", "Rates Analyst", "bamboohr.com", [
        (35, "progress", "applied", "Application received", "Thank you for applying for Rates Analyst.", 0.98),
        (20, "withdrawal", None, "Application withdrawn", "This confirms you have withdrawn your application.", 0.95),
    ]),
    ("Brightwater Risk", "Risk Analyst", "greenhouse.io", [
        (40, "progress", "applied", "Thank you for applying to Brightwater", "We received your application.", 0.98),
        (28, "progress", "first_round", "Interview invitation", "We'd like to invite you to an interview.", 0.95),
        (16, "progress", "final_round", "Final round interview", "We'd like to invite you to the final round.", 0.95),
    ]),
]


def demo_inbox(now: datetime) -> tuple[list[EmailInput], FakeClassifier]:
    emails: list[EmailInput] = []
    answers: dict[str, dict] = {}
    for i, (company, role, domain, steps) in enumerate(SCENARIOS):
        for j, (days, kind, stage, subject, body, conf) in enumerate(steps):
            mid = f"demo-{i:02d}-{j:02d}"
            emails.append(EmailInput(
                id=mid, thread_id=f"demo-thread-{i:02d}",
                from_addr=f"{company} Recruiting <no-reply@{domain}>",
                subject=subject, body=f"Dear candidate,\n\n{body}\n\nKind regards,\n{company} Early Careers",
                received_at=now - timedelta(days=days, hours=j),
            ))
            answers[mid] = {"kind": kind, "stage": stage, "company": company, "role": role,
                            "ats": domain.split(".")[0], "summary": subject, "confidence": conf}
    # Mail the prefilter should drop without ever calling the classifier.
    emails.append(EmailInput(
        id="demo-noise-1", thread_id="demo-thread-noise",
        from_addr="LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>",
        subject="30 new jobs for 'analyst' in London", body="Jobs you may be interested in...",
        received_at=now - timedelta(days=2),
    ))
    emails.append(EmailInput(
        id="demo-noise-2", thread_id="demo-thread-noise2",
        from_addr="Mum <mum@example.com>", subject="Sunday lunch?", body="Are you coming on Sunday?",
        received_at=now - timedelta(days=1),
    ))
    return emails, FakeClassifier(answers)
