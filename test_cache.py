import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter

from index_cache import IndexCache
from search import init, replace_document


def read(cache, scope):
    with cache.open(scope) as (db, org):
        db.execute("BEGIN")
        return db.execute(
            "SELECT body FROM passages WHERE org=? LIMIT 1", (org,)
        ).fetchone()


class CacheTests(unittest.TestCase):
    def test_scopes_and_wal(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            closing(sqlite3.connect(Path(folder) / "db")) as writer,
        ):
            writer.execute("PRAGMA journal_mode=WAL")
            init(writer)
            scopes = [
                ("a", frozenset(["x"])),
                ("a", frozenset(["y"])),
                ("b", frozenset(["x"])),
            ]
            for org, files in scopes:
                name = next(iter(files))
                replace_document(writer, org, name, [("1", org + name)])
            with closing(IndexCache(Path(folder) / "db")) as cache:
                self.assertEqual(read(cache, scopes[0]), ("ax",))
                self.assertEqual(read(cache, scopes[0]), ("ax",))
                self.assertEqual(cache.hits, 1)
                replace_document(writer, "a", "x", [("1", "new")])
                self.assertEqual(read(cache, scopes[0]), ("new",))
                with ThreadPoolExecutor(5) as pool:
                    results = list(pool.map(lambda s: read(cache, s), scopes * 10))
                self.assertEqual(results, [("new",), ("ay",), ("bx",)] * 10)
                self.assertLessEqual(len(cache.idle), 2)
                writer.execute("DELETE FROM passages WHERE org='a'")
                writer.commit()
                self.assertIsNone(read(cache, scopes[0]))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "db"
        with closing(sqlite3.connect(path)) as writer:
            init(writer)
            replace_document(
                writer,
                "a",
                "x",
                [(str(i), "Synthetic evidence " + str(i)) for i in range(5000)],
            )
        for capacity in (0, 2):
            with closing(IndexCache(path, capacity)) as cache:
                times = []
                for i in range(21):
                    start = perf_counter()
                    assert read(cache, ("a", frozenset(["x"]))) == (
                        "Synthetic evidence 0",
                    )
                    times.append((perf_counter() - start) * 1000)
                print(
                    capacity,
                    "slots, first ms",
                    round(times[0], 3),
                    "median next 20 ms",
                    round(median(times[1:]), 3),
                    "hits",
                    cache.hits,
                )
