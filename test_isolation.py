import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Event, Timer
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import create_app
from isolated import ParserUnavailable, parse_upload, run_bounded
from search import init


class IsolationTests(unittest.TestCase):
    def test_timeout_removes_container_and_leaves_index_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            with closing(sqlite3.connect(path)) as db:
                init(db)
            with TestClient(create_app(path, {"test": "a"}, writers=frozenset({"test"}))) as client:
                client.headers["Authorization"] = "Bearer test"
                with (
                    patch("isolated.run_bounded", side_effect=ParserUnavailable()) as run,
                    patch("isolated.subprocess.run") as cleanup,
                ):
                    self.assertEqual(client.post("/documents", content=b"data").status_code, 503)
                    command = run.call_args_list[0].args[0]
                    self.assertIn("--network=none", command)
                    self.assertIn("--read-only", command)
                    self.assertEqual(
                        cleanup.call_args.args[0],
                        ["docker", "rm", "-f", command[command.index("--name") + 1]],
                    )
                self.assertEqual(client.get("/documents").json(), [])
                with patch(
                    "isolated.run_bounded", return_value=subprocess.CompletedProcess([], 0, b"[[1,2]]")
                ):
                    self.assertEqual(client.post("/documents", content=b"data").status_code, 422)
                self.assertEqual(client.get("/documents").json(), [])

    def test_real_timeout_then_recovery(self):
        # A warm runner can parse four bytes in under 150 ms. Use a slow
        # worker in the same disposable container with all runtime limits.
        def slow_worker(command, raw, timeout):
            image = command.index("document-intelligence-parser:lab")
            return run_bounded(
                [
                    *command[:image],
                    "--entrypoint=python",
                    command[image],
                    "-B",
                    "-c",
                    "import time; time.sleep(20)",
                ],
                raw,
                timeout,
            )

        with patch("isolated.run_bounded", side_effect=slow_worker):
            with self.assertRaisesRegex(ParserUnavailable, "Parser timeout"):
                parse_upload(b"data", "txt", timeout=1)
        self.assertEqual(parse_upload(b"recovered", "txt"), [["line:1", "recovered"]])

    def test_timeout_is_recorded_before_timer_thread_returns(self):
        # Reaping the killed process can happen before Timer marks itself finished.
        release = Event()
        threads = []

        def held_timer(seconds, callback):
            def fire():
                callback()
                release.wait(5)

            thread = Timer(seconds, fire)
            threads.append(thread)
            return thread

        try:
            with patch("isolated.Timer", held_timer):
                with self.assertRaisesRegex(ParserUnavailable, "Parser timeout"):
                    run_bounded([sys.executable, "-c", "import time; time.sleep(20)"], b"", 0.1)
        finally:
            release.set()
            for thread in threads:
                thread.join(5)

    def test_isolated_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "file.txt"
            file.write_text("test", encoding="utf-8")
            cmd = [
                sys.executable,
                "cli.py",
                "--db",
                str(root / "index.db"),
                "--org",
                "a",
                "index",
                str(file),
                "--document-id",
                "sample",
                "--isolated",
            ]
            subprocess.run(cmd, check=True)
            file.write_bytes(b"\xff")
            self.assertNotEqual(subprocess.run(cmd).returncode, 0)
            with closing(sqlite3.connect(root / "index.db")) as db:
                self.assertEqual(db.execute("select body from passages").fetchall(), [("test",)])

    def test_bounded_output(self):
        with patch("isolated.MAX_REPLY", 128), self.assertRaises(ParserUnavailable):
            run_bounded([sys.executable, "-c", "print('x'*5000)"], b"", 5)
