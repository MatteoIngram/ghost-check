"""Company and role normalisation for entity resolution."""

from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

SUFFIXES = {
    "ltd", "limited", "plc", "llc", "llp", "lp", "inc", "incorporated", "corp", "corporation",
    "co", "company", "group", "holdings", "holding", "international", "intl", "uk", "europe",
    "emea", "global", "sa", "ag", "nv", "se", "spa", "gmbh", "and", "recruiting", "recruitment",
    "careers", "career", "talent", "acquisition", "team", "hr", "early", "graduate", "jobs",
}

ALIASES = {
    "jp morgan": "jpmorgan",
    "j p morgan": "jpmorgan",
    "jpmorgan chase": "jpmorgan",
    "jpmorganchase": "jpmorgan",
    "jp morgan chase": "jpmorgan",
    "bank of america merrill lynch": "bank of america",
    "bofa": "bank of america",
    "bofa securities": "bank of america",
    "merrill lynch": "bank of america",
    "citi": "citigroup",
    "citibank": "citigroup",
    "gs": "goldman sachs",
    "ubs ag": "ubs",
    "deutsche bank ag": "deutsche bank",
    "lseg": "london stock exchange",
    "london stock exchange group": "london stock exchange",
}


def normalize_company(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    tokens = s.split()
    while tokens and tokens[0] == "the":
        tokens.pop(0)
    while len(tokens) > 1 and tokens[-1] in SUFFIXES:
        tokens.pop()
    s = " ".join(tokens)
    return ALIASES.get(s, s)


def companies_match(a: str, b: str) -> bool:
    """a and b are already normalised."""
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) >= 5 and (a.startswith(b + " ") or b.startswith(a + " ")):
        return True  # "barclays" vs "barclays investment bank"
    return fuzz.ratio(a, b) >= 92


def normalize_role(role: str | None) -> str:
    if not role:
        return ""
    s = role.lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(s.split())


def role_similarity(a: str | None, b: str | None) -> float:
    na, nb = normalize_role(a), normalize_role(b)
    if not na or not nb:
        return 0.0
    return float(fuzz.token_set_ratio(na, nb))
