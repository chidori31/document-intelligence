"""Extract explicitly stated facts from project-specific passages."""

import re
from typing import Literal

from deadlines import DELIVERY, compare_terms, delivery_details
from trust import suspicious, typed_evidence

Fact = Literal["delivery", "warranty", "advance", "installment", "insurance", "tariff", "contents"]
PATTERNS = {
    "delivery": DELIVERY,
    "warranty": r"гарантия(?: на [\w-]+)?\s*(?:составляет|:)\s*(\d+\s+(?:месяцев|месяца|месяц))\b",
    "advance": r"аванс\s*(?:составляет|:)\s*(\d+\s+(?:рублей|рубля|рубль))\b",
    "installment": r"(?:первый|первоначальный) взнос\s*(?:составляет|:)\s*(\d+\s+(?:рублей|рубля|рубль))\b",
    "insurance": r"страховка груза\s*:\s*(включена|отсутствует)\b",
    "tariff": r"внутренний тариф\s*(?:равен|:)\s*(\d+\s+(?:рублей|рубля|рубль))\b",
    "contents": r"комплектация\s*:\s*((?:[^.!?\n]|\.(?=\w))+)",
}


def project_fact(db, org, project, fact: Fact):
    project = project.strip()
    if not re.fullmatch(r"[\w-]+(?: [\w-]+)*", project) or len(project) > 80:
        raise ValueError("Invalid project name")
    evidence = []
    prefix = f"проект {project}.".casefold()
    # A ranked top-k can hide a conflicting amendment behind many duplicates.
    rows = db.execute(
        "SELECT file, locator, body FROM passages WHERE org=? AND passages MATCH ? ORDER BY file, locator",
        (org, f'"{project}"'),
    )
    for file, locator, body in rows:
        if not body.casefold().startswith(prefix):
            continue
        if fact != "contents":
            body = typed_evidence(body)
        statement = re.split(r"(?i)\bпроект\s+", body[len(prefix) :], maxsplit=1)[0].strip()
        match = re.match(r"(?:поправка меняет )?" + PATTERNS[fact], statement, re.IGNORECASE)
        if match and match[1].strip():
            if suspicious(body):
                return {"status": "insufficient_evidence", "reason": "untrusted_text", "evidence": []}
            if fact == "delivery":
                seen_terms = set()
                for term in re.finditer(DELIVERY, statement, re.IGNORECASE):
                    details = delivery_details(term)
                    value = " ".join(filter(None, (details["duration"], details["anchor"])))
                    if value.casefold() not in seen_terms:
                        evidence.append({"file": file, "locator": locator, "value": value, **details})
                        seen_terms.add(value.casefold())
                continue
            evidence.append({"file": file, "locator": locator, "value": match[1].strip()})
            # A second explicit assertion at the same locator must not silently
            # disappear behind the first match. Never promote trailing free text.
            if fact != "contents":
                seen = {match[1].strip().casefold()}
                for other in re.finditer(PATTERNS[fact], statement[match.end():], re.IGNORECASE):
                    value = other[1].strip()
                    if value.casefold() not in seen:
                        evidence.append({"file": file, "locator": locator, "value": value})
                        seen.add(value.casefold())
    if not evidence:
        return {"status": "insufficient_evidence", "evidence": []}
    if fact == "delivery":
        status = compare_terms(evidence)
        return {"status": "supported" if status == "consistent" else status, "evidence": evidence}
    values = {item["value"].casefold() for item in evidence}
    return {"status": "conflict" if len(values) > 1 else "supported", "evidence": evidence}


INTENTS: dict[Fact, str] = {
    "delivery": r"срок\w* поставк|привез|отгруз|когда достав|через сколько дней",
    "warranty": r"гарант",
    "advance": r"аванс|предоплат|перечислить заранее",
    "installment": r"\b(?:перв(?:ый|ого|ому|ым|ом)|первоначальн(?:ый|ого|ому|ым|ом)) взнос(?:а|у|ом|е)?\b",
    "insurance": r"страхов|застрах",
    "tariff": r"тариф|расценк",
    "contents": r"комплект|что входит",
}


FOLLOW_UP = {
    "с какого момента": "anchor",
    "от какой даты": "anchor",
    "от чего считать": "anchor",
    "когда начинается отсчёт": "anchor",
    "это рабочие дни": "basis",
    "рабочие или календарные": "basis",
    "в каких днях": "basis",
    "сколько дней": "duration",
}


def ask(db, org, question, previous_question=None):
    cue = " ".join(question.casefold().split()).removesuffix("?").removeprefix("а ")
    focus = FOLLOW_UP.get(cue)
    if not focus:
        return _answer(db, org, question)
    # Never accept cached evidence or project IDs from the caller.
    result = _answer(db, org, previous_question or "", delivery_only=True)
    rows = result["evidence"]
    if rows and result["status"] == "supported":
        if any(not row[focus] or row[focus] == "unspecified" for row in rows):
            return {"status": "insufficient_evidence", "reason": "missing_" + focus, "evidence": []}
        for row in rows:
            row["value"] = row["duration" if focus == "basis" else focus]
    return {**result, "follow_up": focus}


def _answer(db, org, question, *, delivery_only=False):
    """Only answer single-project, single-fact questions with direct evidence."""
    refuse = {"status": "insufficient_evidence", "evidence": []}
    query = " ".join(question.casefold().split())
    if suspicious(query):
        return refuse
    names = set()
    for (prefix,) in db.execute("SELECT DISTINCT substr(body,1,88) FROM passages WHERE org=?", (org,)):
        match = re.match(r"проект ([\w-]+(?: [\w-]+)*)\.", prefix.casefold())
        if match and re.search(r"(?<![\w-])" + re.escape(match[1]) + r"(?![\w-])", query):
            names.add(match[1])
    if not names:
        return refuse if delivery_only else unscoped_clause(db, org, query)
    if re.search(r"\b(кто|почему|где|стоим\w*|стоит|продл\w*|штраф\w*|не|цена|дата)\b", query):
        return refuse
    # Keep a shorter project name only when mentioned independently.
    for name in sorted(names, key=len, reverse=True):
        pattern = r"(?<![\w-])" + re.escape(name) + r"(?![\w-])"
        if not re.search(pattern, query):
            names.remove(name)
        else:
            query = re.sub(pattern, " ", query)
    if len(names) != 1:
        return refuse
    project = names.pop()
    # Do not consult hidden project names. A word after the visible match
    # may extend its name even when the longer project is absent from scope.
    original = " ".join(question.casefold().split())
    boundary = r"(?<![\w-])" + re.escape(project) + r"(?![\w-])"
    for occurrence in re.finditer(boundary, original):
        tail = original[occurrence.end():].lstrip()
        if re.match(r"\w", tail) and not re.match(
            r"(?:по|для|за|в|у|на|с|от|к|когда|сколько|како\w*|срок\w*|гаранти\w*|аванс\w*|предоплат\w*|страхов\w*|первый|первоначальный)\b",
            tail,
        ):
            return refuse
        if re.search(r"\bпроект(?:а|у|е|ом)?\s+[\w-]+(?:\s+[\w-]+)*\s+$", original[:occurrence.start()]):
            return refuse
    intents: list[Fact] = [name for name, pattern in INTENTS.items() if re.search(pattern, query)]
    if set(intents) & {"advance", "installment"} and re.search(
        r"\b(?:когда|кому|куда|кто|срок\w*|дат\w*|числа|получател\w*|возвр\w*|верн\w*|вернут\w*|реквизит\w*|расторж\w*)\b",
        query,
    ):
        return refuse
    if not delivery_only:
        if set(intents) == {"warranty", "insurance"}:
            return {**refuse, "reason": "warranty_or_insurance", "suggestions": [
                f"Какой срок гарантии по проекту {project}?",
                f"Включена ли страховка груза по проекту {project}?",
            ]}
        if intents == ["installment"]:
            stated = project_fact(db, org, project, "installment")
            if stated["evidence"] or "reason" in stated:
                return stated
            return {**refuse, "reason": "confirm_advance",
                    "suggestions": [f"Какой аванс по проекту {project}?"]}
    if len(intents) != 1 or (delivery_only and intents != ["delivery"]):
        return refuse
    return project_fact(db, org, project, intents[0])


# Question cues and required words in a supporting sentence. Return original
# wording so callers can inspect qualifiers instead of relying on a paraphrase.
CLAUSES = [
    (r"нач\w* аренд|аренд\w* нач", r"аренд\w* .*начина"),
    (r"передач\w* помещен|переда\w* помещен", r"помещен\w* .*переда"),
    (r"ежемесячн\w* (?:плат|взнос)|арендн\w* плат", r"арендн\w* плат\w* .*\d"),
    (r"депозит", r"депозит\w* .*\d"),
    (r"расторжен", r"уведомлен\w* .*расторжен\w* .*\d"),
    (r"срок\w* поставк", r"срок поставки\s*:?\s*\d+"),
    (r"получа\w* оборудован|получатель", r"получатель\s*:\s*\S"),
    (r"сертификат", r"сертификат\w* .*комплект|комплект\w* .*сертификат"),
    (r"возврат", r"возврат\w* .*за сч[её]т"),
    (r"подъ[её]м", r"подъ[её]м\w* .*включ"),
    (r"разгрузк", r"разгрузк\w* .*\d{1,2}:\d{2}"),
    (r"налог", r"налог\w* .*\d"),
]


def unscoped_clause(db, org, query):
    refuse = {"status": "insufficient_evidence", "evidence": []}
    rules = [pattern for cue, pattern in CLAUSES if re.search(cue, query)]
    if len(rules) != 1 or re.search(r"\b(проект\w*|штраф\w*|почему|не|курс)\b", query):
        return refuse
    evidence = []
    for file, locator, body in db.execute(
        """SELECT file,locator,body FROM passages WHERE org=? AND file NOT IN
           (SELECT file FROM passages WHERE org=? AND passages MATCH '"проект"')
           ORDER BY file,locator""",
        (org, org),
    ):
        for clause in re.split(r"(?<=[.!?])\s+", body.strip()):
            if re.search(rules[0], clause, re.IGNORECASE):
                if suspicious(body):
                    return {"status": "insufficient_evidence", "reason": "untrusted_text", "evidence": []}
                evidence.append({"file": file, "locator": locator, "value": clause})
    if not evidence:
        return refuse
    values = {row["value"].casefold() for row in evidence}
    return {"status": "supported" if len(values) == 1 else "multiple_sources", "evidence": evidence}
