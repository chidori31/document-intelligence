"""Organization-owned document sets. Membership never grants read access."""
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

from fastapi import HTTPException

from privacy import mask


def available(database, scope, selected=None):
    org, grants = scope
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='saved_sets'").fetchone():
            return []
        rows = db.execute(
            "SELECT id, name, files FROM saved_sets WHERE org=? AND (? IS NULL OR id=?) ORDER BY name",
            (org, selected, selected),
        )
        visible = []
        for identity, name, raw in rows:
            members = frozenset(json.loads(raw))
            if members and (grants is None or members <= grants):
                visible.append((identity, mask(name), members))
        return visible


def restrict(database, scope, selected):
    if selected is None:
        return scope
    rows = available(database, scope, selected)
    if not rows:
        raise HTTPException(404, "Collection not found")
    return scope[0], rows[0][2]


def create(database, org, policy, name, references):
    name = name.strip()
    if not name or mask(name) != name or not name.isprintable():
        raise HTTPException(422, "Invalid collection name")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS saved_sets(
            id TEXT PRIMARY KEY, org TEXT NOT NULL, name TEXT NOT NULL, files TEXT NOT NULL,
            UNIQUE(org, name))""")
        wanted = set(references)
        files = [file for (file,) in db.execute("SELECT DISTINCT file FROM passages WHERE org=?", (org,))
                 if policy.reference(file) in wanted]
        if len(files) != len(references) or len(wanted) != len(files):
            raise HTTPException(422, "Invalid document selection")
        identity = uuid4().hex
        try:
            db.execute("INSERT INTO saved_sets VALUES (?,?,?,?)", (identity, org, name, json.dumps(files)))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "Collection name in use") from exc
        return {"id": identity, "name": name}


def remove(database, org, identity):
    if not available(database, (org, None), identity):
        raise HTTPException(404, "Collection not found")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True)) as db, db:
        if not db.execute("DELETE FROM saved_sets WHERE org=? AND id=?", (org, identity)).rowcount:
            raise HTTPException(404, "Collection not found")
    return {"deleted": True}
