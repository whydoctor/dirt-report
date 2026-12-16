"""Company-name normalization.

Names are only merged when their normalized form is IDENTICAL. We deliberately do
not use fuzzy matching, because wrongly merging two different businesses is worse
than showing the same business twice.
"""
from __future__ import annotations

import re

_SUFFIXES = {
    "LLC", "L L C", "INC", "INCORPORATED", "LTD", "LIMITED", "LP", "L P", "LLP",
    "CO", "COMPANY", "CORP", "CORPORATION", "PLLC", "PC", "THE",
}

_ENGINEER_ESTIMATE = re.compile(r"ENGINEER'?S ESTIMATE", re.I)


def normalize(name: str | None) -> str:
    """'Jackson Excavation, LLC' -> 'JACKSON EXCAVATION'."""
    if not name:
        return ""
    n = str(name).upper().replace("&", " AND ")
    n = re.sub(r"[^A-Z0-9 ]+", " ", n)
    words = n.split()
    # strip legal suffixes and a leading "THE" from the ends only
    while words and words[-1] in _SUFFIXES:
        words.pop()
    while words and words[0] == "THE":
        words.pop(0)
    # handle "L L C" split into letters
    joined = " ".join(words)
    joined = re.sub(r"( L L C| L P| L L P)$", "", joined)
    return joined.strip()


def is_engineer_estimate(name: str | None) -> bool:
    return bool(name) and bool(_ENGINEER_ESTIMATE.search(str(name)))


def display(name: str | None) -> str:
    """Tidy display form: keeps the official spelling but trims whitespace."""
    return re.sub(r"\s+", " ", str(name or "")).strip()
