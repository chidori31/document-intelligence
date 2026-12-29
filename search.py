import json
import re
import sqlite3
from datetime import datetime, timezone

from deadlines import DELIVERY, compare_terms, delivery_details
from trust import suspicious


def init(db: sqlite3.Connection) -> None:
    db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS passages
               USING fts5(org UNINDEXED, file UNINDEXED, locator UNINDEXED, body)""")
    db.execute("""CREATE TABLE IF NOT EXISTS document_versions (
        org TEXT NOT NULL, file TEXT NOT NULL, version INTEGER NOT NULL,
        indexed_at TEXT, passage_count INTEGER NOT NULL, content TEXT NOT NULL,
        PRIMARY KEY (org, file, version)
    )""")


def replace_document(db, org, file, passages):
    passages = [tuple(passage) for passage in passages]
    key = (org, file)
    with db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        if not passages:
            db.execute("DELETE FROM passages WHERE org=? AND file=?", key)
            db.execute("DELETE FROM document_versions WHERE org=? AND file=?", key)
            return None

        latest = db.execute("""
            SELECT version, content FROM document_versions
            WHERE org=? AND file=? ORDER BY version DESC LIMIT 1
        """, key).fetchone()
        if latest is None:
            legacy = current_passages(db, org, file)
            if legacy:
                legacy_content = encode_passages(legacy)
                save_version(db, key, 1, legacy_content, len(legacy), indexed_at=None)
                latest = (1, legacy_content)
        content = encode_passages(passages)
        if latest is not None and latest[1] == content:
            return latest[0]
        version = latest[0] + 1 if latest is not None else 1
        save_version(db, key, version, content, len(passages), indexed_at=datetime.now(timezone.utc).isoformat())
        db.execute("DELETE FROM passages WHERE org=? AND file=?", key)
        db.executemany("INSERT INTO passages VALUES (?, ?, ?, ?)",
                       ((org, file, locator, body) for locator, body in passages))
        return version


def encode_passages(passages):
    return json.dumps(passages, ensure_ascii=False, separators=(",", ":"))


def save_version(db, key, version, content, count, *, indexed_at):
    db.execute("INSERT INTO document_versions VALUES (?, ?, ?, ?, ?, ?)",
               (*key, version, indexed_at, count, content))


def current_passages(db, org, file):
    return db.execute(
        "SELECT locator, body FROM passages WHERE org=? AND file=? ORDER BY rowid", (org, file)
    ).fetchall()


def document_history(db, org, file):
    rows = db.execute("""
        SELECT version, indexed_at, passage_count FROM document_versions
        WHERE org=:org AND file=:file
        UNION ALL
        SELECT 1, NULL, COUNT(*) FROM passages
        WHERE org=:org AND file=:file
          AND NOT EXISTS (SELECT 1 FROM document_versions WHERE org=:org AND file=:file)
        HAVING COUNT(*) > 0
        ORDER BY version DESC
    """, {"org": org, "file": file}).fetchall()
    return [{"version": version, "indexed_at": indexed_at, "passages": count}
            for version, indexed_at, count in rows]


def document_version(db, org, file, version):
    row = db.execute("""
        SELECT content FROM document_versions WHERE org=:org AND file=:file AND version=:version
        UNION ALL
        SELECT json_group_array(json_array(locator, body))
        FROM (SELECT locator, body FROM passages WHERE org=:org AND file=:file ORDER BY rowid)
        WHERE :version=1 AND NOT EXISTS (SELECT 1 FROM document_versions WHERE org=:org AND file=:file)
        HAVING COUNT(*) > 0
    """, {"org": org, "file": file, "version": version}).fetchone()
    return json.loads(row[0]) if row is not None else None


def search(db, org, terms, *, match_any=False, limit=5):
    if not 1 <= limit <= 100:
        raise ValueError("Search limit must be between 1 and 100")
    if not org or not terms:
        return []
    operator = " OR " if match_any else " AND "
    query = operator.join('"' + term.replace('"', '""') + '"' for term in terms)
    return db.execute("""
        SELECT file, locator, body FROM passages
        WHERE org=? AND passages MATCH ? ORDER BY rank, file, locator LIMIT ?
    """, (org, query, limit)).fetchall()


def delivery_terms(db, org, *, document_ids: frozenset[str] | None = None):
    # A ranked preview cannot establish agreement across the collection.
    query = "SELECT file, locator, body FROM passages WHERE org=? AND passages MATCH ?"
    parameters = [org, '"срок" AND "поставки"']
    if document_ids is not None:
        if len(document_ids) < 2:
            raise ValueError("A comparison needs at least two document IDs")
        query += " AND file IN (" + ", ".join("?" for _ in document_ids) + ")"
        parameters.extend(document_ids)
    matches = db.execute(query + " ORDER BY rowid", parameters)
    rows = []
    evidence = []
    pattern = re.compile(DELIVERY, re.IGNORECASE)
    for file, locator, body in matches:
        if suspicious(body):
            return {"status": "insufficient_evidence", "reason": "untrusted_text", "sources": []}
        if len(rows) < 5:
            rows.append((file, locator, body))
        for number in pattern.finditer(body):
            evidence.append({"file": file, "locator": locator, **delivery_details(number)})
    matched = {item["file"] for item in evidence}
    if document_ids is not None and matched != document_ids:
        # Two matching documents cannot vouch for a missing third one.
        return {
            "status": "insufficient_evidence",
            "reason": "incomplete_selection",
            "requested_documents": len(document_ids),
            "matched_documents": len(matched),
            "sources": [],
        }
    if len(matched) < 2:
        return {"status": "insufficient_evidence", "sources": rows}
    return {"status": compare_terms(evidence), "evidence": evidence}


if __name__ == "__main__":
    with sqlite3.connect(":memory:") as db:
        init(db)
        replace_document(db, "demo", "Договор", [("§ 2", "Срок поставки: 10 дней.")])
        replace_document(db, "demo", "Приложение", [("§ 1", "Срок поставки: 15 дней.")])
        print(delivery_terms(db, "demo"))
