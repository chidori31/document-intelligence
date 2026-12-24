"""Bounded local readers for authenticated uploads."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from readers import passages_from

FORMATS = {"txt", "pdf", "docx", "xlsx", "png", "jpg", "jpeg"}


def extract(raw, kind, *, ocr_enabled=False):
    if kind not in FORMATS:
        raise ValueError("Unsupported type")
    if kind == "txt":
        text = raw.decode("utf-8-sig")
        if "\0" in text or len(text.splitlines()) > 10000:
            raise ValueError("Invalid text")
    with TemporaryDirectory() as folder:
        path = Path(folder) / ("upload." + kind)
        path.write_bytes(raw)
        if kind in {"docx", "xlsx"}:
            with ZipFile(path) as archive:
                files = archive.infolist()
                if len(files) > 1024 or sum(f.file_size for f in files) > 16 * 1024**2:
                    raise ValueError("Oversized office archive")
        ocr = None
        if kind in {"pdf", "png", "jpg", "jpeg"} and ocr_enabled:
            from ocr import TesseractOCR

            ocr = TesseractOCR()
        rows = []
        size = 0
        for locator, body in passages_from(path, ocr=ocr):
            size += len(body)
            if len(rows) >= 10000 or size > 2000000:
                raise ValueError("Too many passages")
            rows.append((locator, body))
        if not rows:
            raise ValueError("Empty document")
        return rows
