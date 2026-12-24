import sqlite3
import tempfile
import unittest
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter

from readers import passages_from
from search import delivery_terms, init, replace_document, search


class ReaderTests(unittest.TestCase):
    def test_nested_table_preserves_order_and_vertical_merges(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested.docx"
            doc = Document()
            table = doc.add_table(rows=2, cols=1)
            cell = table.cell(0, 0).merge(table.cell(1, 0))
            cell.text = "До"
            nested = cell.add_table(rows=1, cols=2)
            nested.cell(0, 0).text = "Срок поставки:"
            nested.cell(0, 1).text = "12 дней"
            cell.paragraphs[-1].text = "После"
            doc.save(str(path))
            prefix = "table:1/row:1/cell:1/"
            self.assertEqual(list(passages_from(path)), [
                (prefix + "paragraph:1", "До"),
                (prefix + "table:1/row:1", "Срок поставки: | 12 дней"),
                (prefix + "paragraph:2", "После"),
            ])

    def test_table_depth_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "deep.docx"
            doc = Document()
            table = doc.add_table(rows=1, cols=1)
            for _ in range(8):
                table = table.cell(0, 0).add_table(rows=1, cols=1)
            doc.save(str(path))
            with self.assertRaisesRegex(ValueError, "nesting"):
                list(passages_from(path))

    def test_docx_table_rows_preserve_headings_and_merged_cells(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "table.docx"
            doc = Document()
            doc.add_heading("Поставка", 1)
            table = doc.add_table(rows=3, cols=2)
            table.cell(0, 0).merge(table.cell(0, 1)).text = "Спецификация"
            table.cell(1, 0).text = "Срок поставки:"
            table.cell(1, 1).text = "12 дней"
            doc.add_heading("Приёмка", 1)
            doc.add_paragraph("Подписать накладную.")
            doc.save(str(path))

            fragments = list(passages_from(path))
            self.assertEqual(fragments, [
                ("Поставка/paragraph:1", "Поставка"),
                ("Поставка/table:1/row:1", "Спецификация"),
                ("Поставка/table:1/row:2", "Срок поставки: | 12 дней"),
                ("Приёмка/paragraph:2", "Приёмка"),
                ("Приёмка/paragraph:3", "Подписать накладную."),
            ])
            with sqlite3.connect(":memory:") as db:
                self.addCleanup(db.close)
                init(db)
                replace_document(db, "demo", "table.docx", fragments)
                self.assertEqual([row[1] for row in search(db, "demo", ["12", "дней"])],
                                 ["Поставка/table:1/row:2"])
                replace_document(db, "demo", "annex.txt", [("line:1", "Срок поставки: 10 дней.")])
                compared = delivery_terms(db, "demo")
                self.assertEqual(compared["status"], "conflict")
                self.assertEqual({source["days"] for source in compared["evidence"]}, {10, 12})

    def test_docx_and_spreadsheet_sources_survive_indexing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = Document()
            doc.add_heading("Доставка", 1)
            doc.add_paragraph("Срок поставки: 10 дней.")
            doc.save(str(root / "contract.docx"))
            workbook = Workbook()
            sheet = workbook.active
            assert sheet is not None
            sheet.title = "Приложение"
            sheet["B2"] = "Срок поставки: 15 дней."
            workbook.save(root / "annex.xlsx")
            workbook.close()

            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            init(db)
            for path in root.iterdir():
                replace_document(db, "demo", path.name, passages_from(path))
            results = search(db, "demo", ["срок", "поставки"])
            self.assertEqual({row[1] for row in results},
                             {"Доставка/paragraph:2", "Приложение!B2"})
            self.assertEqual(search(db, "another", ["срок"]), [])

    def test_blank_pdf_does_not_invent_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "blank.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=100, height=100)
            writer.write(path)
            writer.close()
            self.assertEqual(list(passages_from(path)), [])

    def test_text_pdf_preserves_page(self):
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "contract.pdf"
            writer = PdfWriter()
            page = writer.add_blank_page(width=200, height=200)
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({
                    NameObject("/F1"): DictionaryObject({
                        NameObject("/Type"): NameObject("/Font"),
                        NameObject("/Subtype"): NameObject("/Type1"),
                        NameObject("/BaseFont"): NameObject("/Helvetica"),
                    }),
                }),
            })
            contents = DecodedStreamObject()
            contents.set_data(b"BT /F1 14 Tf 10 100 Td (Delivery: 10 days) Tj ET")
            page[NameObject("/Contents")] = writer._add_object(contents)
            writer.write(path)
            writer.close()
            self.assertEqual(list(passages_from(path)), [("page:1", "Delivery: 10 days")])

    def test_scanned_pages_call_ocr_and_keep_original_locator(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=100, height=100)
            writer.add_blank_page(width=100, height=100)
            writer.write(path)
            writer.close()
            seen = []

            def recognize(file, page):
                seen.append((file, page))
                return "Срок поставки: 10 дней." if page == 2 else ""

            self.assertEqual(list(passages_from(path, ocr=recognize)),
                             [("page:2", "Срок поставки: 10 дней.")])
            self.assertEqual(seen, [(path, 1), (path, 2)])

    def test_text_keeps_line_locators_and_images_need_ocr(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.txt"
            path.write_text("Header\n\nСрок поставки: 10 дней.\n", encoding="utf-8-sig")
            self.assertEqual(list(passages_from(path)), [
                ("line:1", "Header"), ("line:3", "Срок поставки: 10 дней."),
            ])
            with self.assertRaisesRegex(ValueError, "requires OCR"):
                list(passages_from(Path(folder) / "scan.png"))
