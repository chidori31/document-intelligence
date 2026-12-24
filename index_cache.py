"""Bounded idle pool. Each SQLite connection has one exclusive borrower."""

import sqlite3
from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock


class IndexCache:
    def __init__(self, path, capacity=2):
        self.path = path.resolve()
        self.uri = self.path.as_uri() + "?mode=ro"
        self.capacity = capacity
        self.idle = OrderedDict()
        self.lock = Lock()
        self.hits = self.builds = 0

    def close(self):
        with self.lock:
            while self.idle:
                self.idle.popitem()[1][0].close()

    @staticmethod
    def version(db):
        return db.execute("PRAGMA main.data_version").fetchone()[0]

    @contextmanager
    def open(self, scope):
        org, files = scope
        try:
            info = self.path.stat()
        except OSError as exc:
            raise sqlite3.OperationalError("Cannot access index") from exc
        key = (scope, info.st_dev, info.st_ino, info.st_mtime_ns)
        db = None
        version = None
        try:
            with self.lock:
                cached = self.idle.pop(key, None)
            if cached:
                db, version = cached
                if self.version(db) != version:
                    db.close()
                    db = None
                else:
                    with self.lock:
                        self.hits += 1
            if db is None:
                db = sqlite3.connect(self.uri, uri=True, check_same_thread=False)
                version = self.version(db)
                if files is not None:
                    with self.lock:
                        self.builds += 1
                    self.build(db, org, files)
                db.execute("PRAGMA query_only=ON")
            yield db, org
            db.rollback()
            if files is not None and self.capacity > 0 and version is not None:
                with self.lock:
                    if key not in self.idle:
                        if len(self.idle) >= self.capacity:
                            self.idle.popitem(last=False)[1][0].close()
                        self.idle[key] = (db, version)
                        db = None
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def build(db, org, files):
        # A private FTS corpus keeps hidden passages out of ranking and top-k.
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("CREATE TEMP TABLE allowed(file TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO allowed VALUES (?)", ((name,) for name in files))
        db.execute("""CREATE VIRTUAL TABLE temp.passages USING fts5(
            org UNINDEXED, file UNINDEXED, locator UNINDEXED, body)""")
        db.execute(
            """INSERT INTO temp.passages
            SELECT p.org,p.file,p.locator,p.body FROM main.passages p
            JOIN allowed a ON a.file=p.file WHERE p.org=? ORDER BY p.rowid""",
            (org,),
        )
        db.commit()
