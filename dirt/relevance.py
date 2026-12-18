"""Rules that judge how relevant a piece of work is to compact loaders
(skid-steers, compact track loaders, small articulated loaders).

These are INFERENCES, not facts: they say a loader is a plausible fit for the
documented work, never that a company needs or will buy one.
"""
from __future__ import annotations

import re

from . import settings

LEVEL_NAMES = {3: "High", 2: "Medium", 1: "Low", 0: "None"}

# (pattern, relevance, plain-language reason). Checked against TxDOT bid item
# descriptions and project work types. First matching pattern wins per item.
ITEM_RULES: list[tuple[str, int, str]] = [
    (r"EXCAVAT|EMBANKMENT|BACKFILL|TRENCH", 3, "earthwork (excavation, embankment or backfill)"),
    (r"PREPARING RIGHT OF WAY|CLEARING|GRUBBING|BRUSH|TREE REMOVAL", 3, "site clearing / right-of-way preparation"),
    (r"TOPSOIL|SODDING|SEEDING|LANDSCAP|PLANTING|MULCH", 3, "topsoil, sod or landscaping"),
    (r"RIPRAP|CULVERT|DRAIN|INLET|MANHOLE|DITCH|STORM SEWER|CONCRETE PIPE|SAFETY END TREATMENT", 3, "drainage work"),
    (r"CURB|SIDEWALK|DRIVEWAY|TURNOUT|FLATWORK|CONCRETE PAVEMENT(?! REPAIR)", 3, "concrete flatwork (curb, sidewalk, driveways)"),
    (r"FLEXIBLE BASE|LIME TREAT|CEMENT TREAT|SUBGRADE", 3, "base and subgrade work"),
    (r"REMOVING CONCRETE|REMOVING STRUCTURES|DEMOLI|REMOVING TREATED|REMOVING .*PAVEMENT", 3, "demolition / material removal"),
    (r"DEBRIS", 3, "debris removal"),
    (r"WIDEN|NEW LOCATION|CONSTRUCT NEW|RECONSTRUCT|ADD LANES|ADD SHOULDERS", 3, "road widening or new construction"),
    (r"INTERSECTION|PEDESTRIAN|BICYCLE", 2, "intersection / sidewalk improvements"),
    (r"MOWING|VEGETATION|LITTER|SWEEPING", 2, "right-of-way maintenance"),
    (r"^(?!.*GUARD)(?!.*BARRIER).*FENCE", 2, "fencing"),
    (r"FULL-DEPTH REPAIR|PAVEMENT STRUCTURE REPAIR|PAVEMENT REPAIR|BRIDGE REPLACEMENT|HEADWALL|EROSION", 2, "repair or erosion-control work"),
]

_COMPILED = [(re.compile(p), lvl, why) for p, lvl, why in ITEM_RULES]

# "Materials only" contracts just deliver rock, base or backfill; the contractor who wins the
# job does the site work. Suppliers run loaders at their yards (usually large wheel loaders),
# so this work is capped at Medium.
MATERIALS_ONLY = re.compile(r"MATERIALS? ONLY")
MATERIALS_ONLY_LEVEL = 2
MATERIALS_ONLY_NOTE = "supplying materials only, not doing the site work"


def is_materials_only(text) -> bool:
    return bool(text) and bool(MATERIALS_ONLY.search(str(text).upper()))


def classify_text(text: str | None) -> tuple[int, str | None]:
    """Return (relevance 0-3, reason) for one item description or work type."""
    if not text:
        return 0, None
    t = str(text).upper()
    for pattern, level, why in _COMPILED:
        if pattern.search(t):
            if is_materials_only(t):
                return min(level, MATERIALS_ONLY_LEVEL), f"{why} ({MATERIALS_ONLY_NOTE})"
            return level, why
    return 0, None


def classify_many(texts) -> tuple[int, list[str]]:
    """Classify a set of descriptions (e.g. all bid items of one project).

    Returns the highest relevance found and a de-duplicated list of
    explanations such as "earthwork (excavation, embankment or backfill): EXCAVATION".
    """
    best = 0
    reasons: dict[str, list[str]] = {}
    for text in texts:
        level, why = classify_text(text)
        if level == 0:
            continue
        best = max(best, level)
        reasons.setdefault(f"{LEVEL_NAMES[level]}|{why}", []).append(str(text).strip())
    ordered = sorted(reasons.items(), key=lambda kv: kv[0].startswith("High"), reverse=True)
    out = []
    for key, items in ordered:
        why = key.split("|", 1)[1]
        examples = ", ".join(sorted(set(items))[:3])
        out.append(f"{why}: {examples}")
    return best, out


def classify_naics(code) -> tuple[int, str | None]:
    """Relevance of a business's registered trade (NAICS code)."""
    try:
        code = int(float(code))
    except (TypeError, ValueError):
        return 0, None
    if code in settings.NAICS:
        label, level = settings.NAICS[code]
        return level, f"registered trade: {label} (NAICS {code})"
    return 0, None
