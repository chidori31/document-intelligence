"""Response boundary for the organization-scoped API. Raw storage remains private."""

import hmac
import re

_PATTERNS = (
    (
        re.compile(
            r"(?i)\b(?:bearer\s+|(?:api[_-]?key|password|пароль|token)\s*[:=]\s*)[^\s,;]+"
        ),
        "[SECRET]",
    ),
    (re.compile(r"[\w%+.-]{1,128}@[\w.-]{1,255}"), "[EMAIL]"),
    (
        re.compile(r"(?i)\b(?:инн|снилс|паспорт)\s*[:№]?\s*\d(?:[ -]?\d){9,11}(?!\d)"),
        "[ID]",
    ),
    (
        re.compile(
            r"(?<!\d)(?:\+7|8)[ ()-]*\d{3}[ )-]*\d{3}[ -]?\d{2}[ -]?\d{2}(?!\d)"
        ),
        "[PHONE]",
    ),
    (re.compile(r"(?<!\d)\d{4}(?:[ -]?\d{4}){3}(?!\d)"), "[CARD]"),
)


def mask(text):
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class Disclosure:
    def __init__(self, key, org):
        self.key = hmac.digest(key, org.encode(), "sha256")
        self.org = org

    def reference(self, value):
        if not value.startswith("ref-") and mask(value) == value:
            return value
        return "ref-" + hmac.digest(self.key, value.encode(), "sha256").hex()[:32]

    def resolve(self, db, value, file=None):
        if not value.startswith("ref-"):
            return value
        rows = (
            db.execute("SELECT DISTINCT file FROM passages WHERE org=?", (self.org,))
            if file is None
            else db.execute(
                "SELECT locator FROM passages WHERE org=? AND file=?", (self.org, file)
            )
        )
        for (raw,) in rows:
            if self.reference(raw) == value:
                return raw
        raise ValueError("Unknown reference")

    def public(self, item):
        if isinstance(item, dict):
            result = {}
            for key, value in item.items():
                if key in {"file", "locator", "project"}:
                    result[key] = self.reference(value)
                elif key == "totals_kopecks":
                    result[key] = {self.reference(k): v for k, v in value.items()}
                elif key == "kopecks":
                    result[key] = value
                else:
                    result[key] = self.public(value)
            return result
        if isinstance(item, tuple):
            file, locator, body = item
            return self.reference(file), self.reference(locator), mask(body)
        if isinstance(item, list):
            return [self.public(row) for row in item]
        return mask(item) if isinstance(item, str) else item
