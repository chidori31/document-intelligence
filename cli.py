import argparse
import json
import sqlite3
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


def main():
    parser = argparse.ArgumentParser(description="Local document intake and delivery comparison")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--org", required=True, help="Local operator-selected collection")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compare")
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
    args = parser.parse_args()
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
            print(json.dumps(delivery_terms(db, args.org), ensure_ascii=False))


if __name__ == "__main__":
    main()
