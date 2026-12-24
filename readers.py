from pathlib import Path


def _table_passages(table, path, depth=1):
    from docx.table import Table

    if depth > 8:
        raise ValueError("DOCX table nesting exceeds eight levels")
    seen = set()
    for row_index, row in enumerate(table.rows, 1):
        locator = f"{path}/row:{row_index}"
        cells = []
        for column, cell in enumerate(row.cells, 1 + row.grid_cols_before):
            # Horizontal and vertical merges can expose the same XML node repeatedly.
            if cell._tc not in seen:
                seen.add(cell._tc)
                cells.append((column, cell))
        if not any(cell.tables for _, cell in cells):
            text = " | ".join(part for _, cell in cells if (part := cell.text.strip()))
            if text:
                yield locator, text
            continue
        # Do not stitch fragments on opposite sides of a nested table into one statement.
        for column, cell in cells:
            prefix = f"{locator}/cell:{column}"
            nested = paragraph = 0
            for block in cell.iter_inner_content():
                if isinstance(block, Table):
                    nested += 1
                    yield from _table_passages(block, f"{prefix}/table:{nested}", depth + 1)
                else:
                    paragraph += 1
                    if block.text.strip():
                        yield f"{prefix}/paragraph:{paragraph}", block.text.strip()


def passages_from(path: Path, *, ocr=None):
    """Extract passages with locators. An empty PDF page requires OCR."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        scanned = 0
        for index, page in enumerate(PdfReader(path).pages, 1):
            text = page.extract_text().strip()
            if not text and ocr is not None:
                scanned += 1
                if scanned > 20:
                    raise ValueError("OCR supports at most 20 scanned pages per import")
                text = ocr(path, index)
            if text:
                yield f"page:{index}", text
    elif suffix == ".docx":
        from docx import Document
        from docx.table import Table

        section = ""
        paragraph_index = table_index = 0
        for block in Document(str(path)).iter_inner_content():
            if isinstance(block, Table):
                table_index += 1
                locator = f"table:{table_index}"
                yield from _table_passages(block, f"{section}/{locator}" if section else locator)
                continue
            paragraph_index += 1
            text = block.text.strip()
            if not text:
                continue
            if block.style and (block.style.name or "").startswith("Heading"):
                section = text
            locator = f"paragraph:{paragraph_index}"
            yield f"{section}/{locator}" if section else locator, text
    elif suffix == ".xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in workbook:
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.value is not None:
                            yield f"{sheet.title}!{cell.coordinate}", str(cell.value)
        finally:
            workbook.close()
    elif suffix == ".txt":
        with path.open("rb") as stream:
            limit = 4 * 1024 * 1024
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Text file exceeds 4 MiB")
        for index, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
            if line.strip():
                yield f"line:{index}", line.strip()
    elif suffix in {".png", ".jpg", ".jpeg"}:
        if ocr is None:
            raise ValueError("Image input requires OCR")
        text = ocr.image(path)
        if text:
            yield "image:1", text
    else:
        raise ValueError(f"Unsupported document format: {path.suffix}")
