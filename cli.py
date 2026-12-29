import argparse
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

from readers import passages_from
from search import (
    delivery_terms,
    document_history,
    document_version,
    init,
    replace_document,
)


def code_cell(value: str | None) -> str:
    """Keep a single literal cell, including pipes and backticks, in a GFM table."""
    if not value:
        return "—"
    text = " ".join(value.split())
    text = "".join(
        "�" if unicodedata.category(char) in {"Cc", "Cf"} else char for char in text
    )
    fence = "`" * (1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    escaped = text.replace("|", r"\|")
    return f"{fence} {escaped} {fence}"


def markdown_report(result: dict) -> str:
    status = result["status"]
    lines = ["## Срок поставки", "", f"Статус — `{status}`", ""]
    if status == "insufficient_evidence":
        # A partial source can contain unrelated or untrusted document text.
        if result.get("reason") == "untrusted_text":
            lines.append("Сравнение остановлено из-за недоверенного текста.")
        elif result.get("reason") == "incomplete_selection":
            lines.append(
                f"Срок найден в {result['matched_documents']} из {result['requested_documents']} "
                "выбранных документов. Проверьте идентификаторы и текст каждого документа."
            )
        else:
            lines.append("Для сравнения нужны сроки хотя бы из двух документов.")
    else:
        lines += [
            "| Документ | Позиция | Срок | Начало отсчёта |",
            "| --- | --- | --- | --- |",
        ]
        for item in result["evidence"]:
            cells = (code_cell(item[key]) for key in ("file", "locator", "duration", "anchor"))
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local document intake and delivery comparison")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--org", required=True, help="Local operator-selected collection")
    commands = parser.add_subparsers(dest="command", required=True)
    compare = commands.add_parser("compare")
    compare.add_argument("--format", choices=["json", "markdown"], default="json")
    compare.add_argument(
        "--document-id",
        action="append",
        metavar="ID",
        help="Repeat for each document to compare. Every selected document must supply a term.",
    )
    compare.add_argument(
        "--require-consistent",
        action="store_true",
        help="Print the report and exit with code 3 unless the status is consistent",
    )
    add = commands.add_parser("index")
    add.add_argument("file", type=Path)
    add.add_argument("--document-id", required=True)
    add.add_argument(
        "--isolated", action="store_true", help="Run the reader in a disposable Docker container"
    )
    add.add_argument("--ocr", choices=["native", "docker"])
    add.add_argument("--ocr-languages", default="rus+eng")
    for action in ("history", "show-version", "delete"):
        command = commands.add_parser(action)
        command.add_argument("--document-id", required=True)
        if action == "show-version":
            command.add_argument("--version", type=int, required=True)
    args = parser.parse_args(argv)
    selection = None
    if args.command == "compare" and args.document_id is not None:
        selection = frozenset(args.document_id)
        if len(selection) < 2 or len(selection) != len(args.document_id) or any(
            not name.strip() for name in selection
        ):
            compare.error(
                "Supply --document-id once per document with at least two distinct, nonblank IDs."
            )
    with closing(sqlite3.connect(args.db)) as db:
        init(db)
        if args.command == "index":
            ocr = None
            if args.isolated and (args.ocr == "native" or args.ocr_languages != "rus+eng"):
                parser.error("Isolated OCR supports --ocr docker with rus+eng")
            if args.ocr and not args.isolated:
                from ocr import TesseractOCR

                command = (
                    ("tesseract",)
                    if args.ocr == "native"
                    else (
                        "docker",
                        "run",
                        "--rm",
                        "-i",
                        "--network",
                        "none",
                        "--env",
                        "OMP_THREAD_LIMIT=1",
                        "document-intelligence-ocr:lab",
                    )
                )
                ocr = TesseractOCR(command, args.ocr_languages)
            if args.isolated:
                from isolated import ParserUnavailable, parse_upload

                try:
                    with args.file.open("rb") as source:
                        passages = parse_upload(
                            source.read(8 * 1024**2 + 1),
                            args.file.suffix[1:].lower(),
                            ocr=args.ocr == "docker",
                        )
                except (ValueError, ParserUnavailable):
                    parser.exit(1, "Isolated import failed. Check image, format and size.\n")
            else:
                passages = list(passages_from(args.file, ocr=ocr))
            if not passages:
                parser.exit(1, "No readable passages. OCR is required for scanned documents.\n")
            version = replace_document(db, args.org, args.document_id, passages)
            print(json.dumps({"passages": len(passages), "version": version}))
        elif args.command == "history":
            print(json.dumps(document_history(db, args.org, args.document_id), ensure_ascii=False))
        elif args.command == "show-version":
            passages = document_version(db, args.org, args.document_id, args.version)
            if passages is None:
                parser.exit(1, "Document version not found.\n")
            print(json.dumps({"version": args.version, "passages": passages}, ensure_ascii=False))
        elif args.command == "delete":
            replace_document(db, args.org, args.document_id, [])
        else:
            if selection and len(selection) + 2 > db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER):
                compare.error("Too many --document-id values for this SQLite build.")
            result = delivery_terms(db, args.org, document_ids=selection)
            if args.format == "markdown":
                print(markdown_report(result))
            else:
                print(json.dumps(result, ensure_ascii=False))
            if args.require_consistent and result["status"] != "consistent":
                return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
