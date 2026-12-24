import io
import re
import subprocess
from collections.abc import Callable, Sequence
from typing import cast

MAX_PIXELS = 20_000_000


class TesseractOCR:
    """Render a scanned page locally and send only its PNG bytes to Tesseract."""

    def __init__(self, command: Sequence[str] = ("tesseract",), languages: str = "rus+eng"):
        if not re.fullmatch(r"[a-z]{3}(?:\+[a-z]{3}){0,3}", languages):
            raise ValueError("Invalid OCR language list")
        self.command = tuple(command)
        self.languages = languages

    def __call__(self, path, page_number):
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(path) as document:
            page = document[page_number - 1]
            try:
                scale = 200 / 72
                width, height = page.get_size()
                if width * height * scale**2 > MAX_PIXELS:
                    raise ValueError("OCR page exceeds pixel limit")
                # PDFium documents float scales but the unannotated default is 1.
                render = cast(Callable[[float], pdfium.PdfBitmap], page.render)
                bitmap = render(scale)
                try:
                    output = io.BytesIO()
                    bitmap.to_pil().save(output, format="PNG")
                finally:
                    bitmap.close()
            finally:
                page.close()
        return self._recognize(output.getvalue())

    def image(self, path):
        from PIL import Image, ImageOps

        output = io.BytesIO()
        with Image.open(path, formats=("PNG", "JPEG")) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Image exceeds OCR size or frame limit")
            ImageOps.exif_transpose(image).convert("RGB").save(output, format="PNG")
        return self._recognize(output.getvalue())

    def _recognize(self, image):
        result = subprocess.run(
            [*self.command, "stdin", "stdout", "-l", self.languages],
            input=image, capture_output=True, timeout=30, check=False,
        )
        if result.returncode:
            raise RuntimeError(f"OCR exited with status {result.returncode}")
        return result.stdout.decode("utf-8").strip()
