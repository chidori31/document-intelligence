"""Run one upload per disposable container. Only bytes and a format cross the boundary."""

import json
import os
import subprocess
from tempfile import TemporaryFile
from threading import BoundedSemaphore, Event, Timer
from uuid import uuid4

from uploads import FORMATS

slots = BoundedSemaphore(2)


class ParserUnavailable(Exception):
    pass


MAX_REPLY = 16 * 1024**2


def run_bounded(cmd, raw, timeout):
    # Avoid communicate() buffering arbitrary parser output in the API process.
    with TemporaryFile() as source:
        source.write(raw)
        source.seek(0)
        with subprocess.Popen(cmd, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            expired = Event()

            def terminate():
                # The reader can observe EOF as soon as the process is killed.
                expired.set()
                proc.kill()

            deadline = Timer(timeout, terminate)
            deadline.start()
            try:
                if proc.stdout is None:
                    raise ParserUnavailable("Missing parser output pipe")
                reply = proc.stdout.read(MAX_REPLY + 1)
                if len(reply) > MAX_REPLY:
                    proc.kill()
                    raise ParserUnavailable("Oversized parser response")
                proc.wait()
                if expired.is_set():
                    raise ParserUnavailable("Parser timeout")
                return subprocess.CompletedProcess(cmd, proc.returncode, reply)
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    proc.kill()


def parse_upload(raw: bytes, kind: str, timeout: float = 90, *, ocr=None):
    if kind not in FORMATS or len(raw) > (1 if kind == "txt" else 8) * 1024**2:
        raise ValueError("Unsupported format")
    if not slots.acquire(timeout=2):
        raise ParserUnavailable("All parser slots are busy")
    name = "di-parse-" + uuid4().hex
    cmd = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "-i",
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--memory=512m",
        "--memory-swap=512m",
        "--cpus=1",
        "--pids-limit=32",
        "--log-driver=none",
        "document-intelligence-parser:lab",
        kind,
    ]
    if ocr is None:
        ocr = os.getenv("DOCUMENT_OCR") == "docker"
    if ocr:
        cmd.append("--ocr")
    try:
        try:
            result = run_bounded(cmd, raw, timeout)
        except ParserUnavailable:
            subprocess.run(
                ["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10
            )
            raise
        except OSError as exc:
            raise ParserUnavailable("Container runtime unavailable") from exc
        if result.returncode in (125, 126, 127):
            raise ParserUnavailable("Parser unavailable")
        if result.returncode or len(result.stdout) > 16 * 1024**2:
            raise ValueError("Parsing failed")
        rows = json.loads(result.stdout)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
            raise ValueError("Invalid parser response")
        size = 0
        for row in rows:
            if (
                not isinstance(row, list)
                or len(row) != 2
                or not all(isinstance(s, str) and s and "\0" not in s for s in row)
            ):
                raise ValueError("Invalid passage")
            size += len(row[1])
            if len(row[0]) > 2048 or size > 2000000:
                raise ValueError("Parser response too large")
        return rows
    finally:
        slots.release()
