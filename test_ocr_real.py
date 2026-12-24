import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from readers import passages_from
from search import delivery_terms


@unittest.skipUnless(os.getenv("RUN_OCR_DOCKER") == "1", "requires built Tesseract image")
class DockerOCRTests(unittest.TestCase):
    def test_scans_feed_document_comparison_via_cli(self):
        font = ImageFont.truetype(os.getenv("OCR_TEST_FONT", "arial.ttf"), 58)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "ocr.db"
            for document, days in (("contract", 10), ("annex", 15)):
                scan = root / f"{document}.pdf"
                with Image.new("RGB", (1400, 900), "white") as image:
                    ImageDraw.Draw(image).text((90, 110), f"Срок поставки: {days} дней.",
                                               font=font, fill="black")
                    image.save(scan, resolution=150)
                self.assertEqual(list(passages_from(scan)), [])
                subprocess.run([
                    sys.executable, "cli.py", "--db", str(database), "--org", "test",
                    "index", str(scan), "--document-id", document, "--ocr", "docker",
                    "--ocr-languages", "rus",
                ], check=True, timeout=60, capture_output=True)
            with closing(sqlite3.connect(database)) as db:
                result = delivery_terms(db, "test")
            self.assertEqual(result["status"], "conflict")
            self.assertEqual({(row["file"], row["locator"], row["days"])
                              for row in result["evidence"]},
                             {("contract", "page:1", 10), ("annex", "page:1", 15)})

    def test_png_and_jpeg_feed_document_comparison_via_cli(self):
        font = ImageFont.truetype(os.getenv("OCR_TEST_FONT", "arial.ttf"), 58)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "ocr.db"
            for filename, days in (("contract.png", 10), ("annex.jpeg", 15)):
                scan = root / filename
                with Image.new("RGB", (1400, 900), "white") as image:
                    ImageDraw.Draw(image).text((90, 110), f"Срок поставки: {days} дней.",
                                               font=font, fill="black")
                    image.save(scan)
                subprocess.run([
                    sys.executable, "cli.py", "--db", str(database), "--org", "test",
                    "index", str(scan), "--document-id", filename,
                    "--ocr", "docker", "--ocr-languages", "rus",
                ], check=True, timeout=60, capture_output=True)
            with closing(sqlite3.connect(database)) as db:
                result = delivery_terms(db, "test")
            self.assertEqual(result["status"], "conflict")
            self.assertEqual({(row["locator"], row["days"]) for row in result["evidence"]},
                             {("image:1", 10), ("image:1", 15)})
