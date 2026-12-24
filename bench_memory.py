"""Run once per worker count in a fresh Windows process."""

import ctypes
import sqlite3
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

from index_cache import IndexCache
from search import init, replace_document


def memory():
    counters = (ctypes.c_size_t * 12)()
    size = ctypes.sizeof(counters)
    ctypes.cast(counters, ctypes.POINTER(ctypes.c_uint32))[0] = size
    if not ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(-1), counters, size
    ):
        raise ctypes.WinError()
    return counters[8 // ctypes.sizeof(ctypes.c_size_t)]


def measure(n):
    barrier = Barrier(n, timeout=30)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "db"
        with closing(sqlite3.connect(path)) as db:
            init(db)
            replace_document(
                db,
                "a",
                "fixture",
                [(str(i), "Synthetic evidence " + str(i)) for i in range(5000)],
            )
        with closing(IndexCache(path)) as cache:

            def worker(_):
                with cache.open(("a", frozenset(["fixture"]))) as (reader, org):
                    barrier.wait()
                    return reader.execute(
                        "SELECT COUNT(*) FROM passages WHERE org=?", (org,)
                    ).fetchone()[0]

            before = memory()
            with ThreadPoolExecutor(n) as pool:
                counts = list(pool.map(worker, range(n)))
            assert counts == [5000] * n
            print(
                n,
                "workers, peak working set MiB before/after",
                round(before / 2**20, 2),
                round(memory() / 2**20, 2),
                "idle",
                len(cache.idle),
            )


if __name__ == "__main__":
    measure(int(sys.argv[1]))
