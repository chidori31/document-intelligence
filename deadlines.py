"""Russian delivery terms. Preserve the basis without inferring a calendar."""

import re
from datetime import date

MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]


def anchor_key(raw):
    """Canonicalize explicit dates only. None means a malformed calendar date."""
    text = " ".join((raw or "").casefold().split())
    match = re.fullmatch(
        r"(?:начиная )?с (\d{1,2})(?:\.(\d{1,2})\.| ([а-я]+) )(\d{4})(?: г(?:ода)?)?",
        text,
    )
    if not match:
        return text
    day, numeric, month, year = match.groups()
    try:
        number = int(numeric) if numeric else MONTHS.index(month) + 1
        return date(int(year), number, int(day)).isoformat()
    except ValueError:
        return None


DURATION = (
    r"(\d{1,9}\s+(?:(?:рабочих|рабочий|календарных|календарный)\s+)?"
    r"(?:дней|дня|день))\b"
)

# Keep the exact start condition for review. Avoid equating "after" with
# "from the day of" without explicit rules for inclusive counting.
DELIVERY = (
    r"срок\s+поставки\s*(?::\s*|на\s+)?(?:\|\s*)?"
    + DURATION
    + r"(?:[ \t]+(?P<anchor>(?:после|от|со дня|с даты|с момента|начиная с|с)\s+"
    r"(?:[^.!?;\n|]|\.(?=\d)){1,160}))?"
)


def delivery_details(match):
    duration = match[1]
    anchor = (match["anchor"] or "").strip() or None
    return {
        "days": int(duration.split()[0]),
        "basis": day_basis(duration),
        "duration": duration,
        "anchor": anchor,
    }


def compare_terms(evidence):
    bases = {item["basis"] for item in evidence}
    anchors = {anchor_key(item["anchor"]) for item in evidence}
    if len({item["days"] for item in evidence}) > 1 or {"working", "calendar"} <= bases:
        return "conflict"
    if None in anchors:
        return "ambiguous"
    if len(anchors - {""}) > 1:
        return "conflict"
    if len(bases) > 1 or len(anchors) > 1:
        return "ambiguous"
    return "consistent"


def day_basis(duration):
    words = duration.casefold().split()
    if len(words) == 2:
        return "unspecified"
    return "working" if words[1].startswith("рабоч") else "calendar"
