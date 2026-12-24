"""Consolidate indexed RUB ledgers while retaining the source of every amount."""

import re
from collections import defaultdict


def consolidate(db, org, files):
    if not 2 <= len(files) <= 20 or len(set(files)) != len(files):
        raise ValueError("Select 2–20 distinct ledgers")
    evidence = []
    totals = defaultdict(int)
    for file in files:
        rows = defaultdict(dict)
        for locator, value in db.execute(
            "SELECT locator,body FROM passages WHERE org=? AND file=?", (org, file)
        ):
            match = re.fullmatch(r"(.+)!([A-Z]+)([1-9][0-9]*)", locator)
            if not match:
                raise ValueError("Non-spreadsheet passage")
            sheet, column, index = match.groups()
            row = rows[sheet, int(index)]
            if column in row:
                raise ValueError("Duplicate cell")
            row[column] = value.strip()
        sheets = {sheet for sheet, _ in rows}
        if not sheets:
            raise ValueError("Missing or empty ledger")
        for sheet in sorted(sheets):
            header = rows.get((sheet, 1), {})
            if header.get("A") != "Проект" or header.get("B") != "Сумма, RUB":
                raise ValueError("Expected project and RUB columns")
            if not any(s == sheet and i > 1 for s, i in rows):
                raise ValueError("Missing data rows")
        for (sheet, index), row in sorted(rows.items()):
            if index == 1:
                continue
            project = row.get("A")
            amount = row.get("B", "")
            if not project or not re.fullmatch(r"[0-9]{1,13}([.,][0-9]{1,2})?", amount):
                raise ValueError("Missing project or invalid amount")
            whole, _, fraction = amount.replace(",", ".").partition(".")
            kopecks = int(whole) * 100 + int(fraction.ljust(2, "0"))
            totals[project] += kopecks
            evidence.append(
                dict(file=file, locator=f"{sheet}!B{index}", project=project, kopecks=str(kopecks))
            )
    return {"totals_kopecks": {k: str(v) for k, v in totals.items()}, "evidence": evidence}
