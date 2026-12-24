"""Compare strictly declared RUB quote lines. Never infer equivalence of different baskets."""
import re

from trust import suspicious

HEADER = "Артикул | Количество, шт | Цена за штуку с НДС, RUB"
LINE = re.compile(r"([A-Z0-9][A-Z0-9_-]{0,47})\s*\|\s*([1-9][0-9]{0,6})\s*\|\s*"
                  r"([0-9]{1,12})(?:[,.]([0-9]{1,2}))?")


def compare_offers(db, org, files):
    if not 2 <= len(files) <= 20 or len(files) != len(set(files)):
        raise ValueError("Select distinct offers")
    evidence, offers, baskets = [], [], []
    for file in files:
        rows = db.execute(
            "SELECT locator,body FROM passages WHERE org=? AND file=? ORDER BY rowid", (org, file)
        )
        header = next(rows, None)
        if not header or header[1].strip() != HEADER:
            raise ValueError("Expected RUB quote header")
        evidence.append({"file": file, "locator": header[0], "value": HEADER})
        items = {}
        total = 0
        for locator, body in rows:
            match = LINE.fullmatch(body.strip())
            if not match or suspicious(body) or match[1] in items:
                raise ValueError("Invalid or duplicate line")
            sku, count, whole, cents = match.groups()
            unit = int(whole) * 100 + int((cents or "").ljust(2, "0"))
            items[sku] = int(count)
            subtotal = unit * int(count)
            total += subtotal
            evidence.append({"file": file, "locator": locator, "value": body.strip(),
                             "kopecks": str(subtotal)})
        if not items:
            raise ValueError("Empty offer")
        baskets.append(items)
        offers.append({"file": file, "kopecks": str(total)})
    same = all(basket == baskets[0] for basket in baskets)
    if same:
        offers.sort(key=lambda offer: int(offer["kopecks"]))
    differing = sorted(sku for sku in set().union(*baskets)
                       if len({basket.get(sku) for basket in baskets}) > 1)
    return {"status": "same_basket" if same else "different_baskets",
            "offers": offers, "differences": differing, "evidence": evidence}
