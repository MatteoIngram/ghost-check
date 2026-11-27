"""Cheap, deterministic filter that decides which emails are worth sending to the classifier.

Goal: drop >95% of an inbox locally so that (a) API cost stays tiny and (b) private mail
never leaves the machine. Tuned for recall: false positives are cheap (the classifier
labels them NOISE), false negatives are lost applications.
"""

from __future__ import annotations

import re

from .models import EmailInput
from .parsing import domain_of

# Applicant tracking systems and assessment vendors that send candidate mail.
ATS_DOMAINS = {
    "greenhouse.io", "greenhouse-mail.io", "lever.co", "myworkday.com", "myworkdayjobs.com",
    "workday.com", "ashbyhq.com", "smartrecruiters.com", "smartrecruitersmail.com",
    "workable.com", "workablemail.com", "icims.com", "successfactors.com", "successfactors.eu",
    "sapsf.com", "sapsf.eu", "taleo.net", "oraclecloud.com", "teamtailor.com",
    "teamtailor-mail.com", "jobvite.com", "bamboohr.com", "recruitee.com", "personio.de",
    "personio.com", "avature.net", "hirevue.com", "pymetrics.ai", "sonru.com", "tal.net",
    "oleeo.com", "eightfold.ai", "phenompeople.com", "beamery.com", "cappfinity.com",
    "pinpointhq.com", "applytojob.com", "breezy.hr", "hibob.com", "rippling.com", "gem.com",
    "codility.com", "hackerrank.com", "hackerrankforwork.com", "codesignal.com", "otta.com",
    "welcometothejungle.com", "amazon.jobs", "brassring.com", "kenexa.com", "shl.com",
    "talentlens.com", "arctic-shores.com", "launchpadrecruits.com", "modernhire.com",
}

# Job-board senders: only some of their mail is about real applications.
BOARD_DOMAINS = {"linkedin.com", "indeed.com", "indeedemail.com", "glassdoor.com", "reed.co.uk",
                 "totaljobs.com", "brightnetwork.co.uk", "gradcracker.com", "efinancialcareers.com"}

BOARD_APPLICATION_SUBJECT = re.compile(
    r"(your application (was sent|was viewed|to|for)|indeed application|application (submitted|received))",
    re.I,
)

SUBJECT_STRONG = re.compile(
    r"\b(application|applying|applied|interview|assessment|candidacy|candidate|hirevue|"
    r"next steps?|offer|superday|online test|video interview|assessment centre|assessment center|"
    r"thank you for (your )?(interest|applying)|update on your|recruitment|your candidature)\b",
    re.I,
)

BODY_STRONG = [
    re.compile(p, re.I)
    for p in (
        r"unfortunately",
        r"regret to (inform|let you know)",
        r"not (to )?(be )?(proceed|progress|move forward)",
        r"(move|moving) forward with other candidates",
        r"decided to (pursue|proceed with) other",
        r"thank you for (applying|your application|your interest in)",
        r"(received|reviewing) your application",
        r"(invite|invitation) (you )?to (an? |the )?(interview|assessment|online|video|call)",
        r"pleased to (offer|extend)",
        r"online (assessment|test)",
        r"(schedule|book) (an?|your) (interview|call)",
        r"assessment cent(re|er)",
        r"superday",
        r"hirevue",
    )
]

NEGATIVE = re.compile(
    r"(job alert|jobs you may be interested|recommended jobs|new jobs for you|jobs matching|"
    r"jobs similar to|is hiring|people also viewed|webinar|newsletter|your order|receipt|"
    r"invoice|% off|sale ends)",
    re.I,
)

THRESHOLD = 3

# Server-side Gmail query: narrows what we download in the first place.
GMAIL_QUERY_TERMS = (
    "application OR applying OR applied OR interview OR assessment OR candidate OR candidacy "
    "OR hirevue OR superday OR offer OR \"next steps\" OR recruitment OR unfortunately"
)


def _domain_matches(domain: str, candidates: set[str]) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in candidates)


def score(email: EmailInput) -> int:
    domain = domain_of(email.from_addr)
    subject = email.subject or ""
    body = (email.body or "")[:6000]
    s = 0
    if _domain_matches(domain, ATS_DOMAINS):
        s += 3
    if _domain_matches(domain, BOARD_DOMAINS):
        if BOARD_APPLICATION_SUBJECT.search(subject):
            s += 3
        else:
            s -= 2
    if SUBJECT_STRONG.search(subject):
        s += 2
    s += min(3, sum(1 for rx in BODY_STRONG if rx.search(body)))
    local = email.from_addr.lower()
    if any(w in local for w in ("recruit", "talent", "careers", "hiring", "graduate", "earlycareers")):
        s += 1
    if NEGATIVE.search(subject) or NEGATIVE.search(body[:1500]):
        s -= 3
    return s


def passes(email: EmailInput, thread_tracked: bool = False) -> tuple[bool, int]:
    s = score(email)
    return (thread_tracked or s >= THRESHOLD), s


def gmail_query(after_epoch: int) -> str:
    domains = " OR ".join(sorted(ATS_DOMAINS))
    return f"after:{after_epoch} (from:({domains}) OR subject:({GMAIL_QUERY_TERMS}))"
