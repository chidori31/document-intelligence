# Document Intelligence

[По-русски](README.md) · [Sample report](examples/report.md) · [Engineering notes (RU)](docs/ENGINEERING.md) · [Checks](https://github.com/chidori31/document-intelligence/actions/workflows/check.yml)

**Which delivery term changed between the contract and its annex?** This local Python project extracts explicit Russian delivery terms and points to their source locations. It uses SQLite FTS5 and deterministic rules. The example runs offline and needs no API keys or model downloads.

**[Compare the contract and annex](https://chidori31.github.io/chidori31/documents/#terms-conflict).** The contract gives the supplier ten working days, the annex gives fifteen. Then [the numbers match](https://chidori31.github.io/chidori31/documents/#terms-ambiguous), but the annex leaves out “working” before “days”. The second pair still needs review. Explore the results from synthetic documents without uploading any files.

## Reproduce a disagreement

Use Python 3.13 with SQLite FTS5 and a UTF-8 terminal. The two text files are synthetic. From the repository root, run the following commands.

```sh
python cli.py --db demo.db --org demo index examples/contract.txt --document-id contract
python cli.py --db demo.db --org demo index examples/annex.txt --document-id annex
python cli.py --db demo.db --org demo compare --format markdown
```

The result is `conflict`. [Contract line 3](examples/contract.txt#L3) says 10 working days after signing. [Annex line 2](examples/annex.txt#L2) says 15. The [report](examples/report.md) preserves the Russian wording and both line numbers.

## Print a comparison

[![The Russian sample report highlights 10 working days in contract line 3 and 15 in annex line 2.](docs/report.png)](https://github.com/chidori31/document-intelligence/raw/refs/heads/release/document-intelligence/examples/report.html)

[Download the Russian HTML sample](https://github.com/chidori31/document-intelligence/raw/refs/heads/release/document-intelligence/examples/report.html) or reproduce it after indexing the two examples.

```sh
python cli.py --db demo.db --org demo compare --document-id contract --document-id annex --format html --output terms.html
```

Open `terms.html` in a browser. The report marks the differing fields and shows each source position. Click a position to highlight its card. Print from the browser menu. No scripts, network connection or Python installation are needed to read the file.

`--output` creates a new UTF-8 file and refuses to replace an existing one. If it cannot create the file, the command exits with code `1`. Omit the option for standard output. This works for HTML, Markdown and JSON.

## Compare a specific pair

The [revised annex](examples/revised-annex.txt#L3) says 10 working days. Index it under a new ID so the old annex remains available for comparison.

```sh
python cli.py --db demo.db --org demo index examples/revised-annex.txt --document-id revised
python cli.py --db demo.db --org demo compare --document-id contract --document-id revised --format markdown --require-consistent
```

The selected pair is `consistent`. The collection still reports `conflict` because the original annex says 15 days. Repeat `--document-id` once for each document, using at least two distinct IDs. The comparison uses the latest indexed version of each ID in the selected collection.

Try replacing `revised` with `absent`. Only one of the two documents supplies a term. The command prints `insufficient_evidence` and exits with code `3`. JSON reports `incomplete_selection` with the requested and matched document counts. Two matching documents cannot silently pass a check that requested three.

To keep a version history under one ID, index the revised file as `annex` instead. Inspect both versions with `python cli.py --db demo.db --org demo history --document-id annex`.

## Use it in a check

```sh
python cli.py --db demo.db --org demo compare --require-consistent
```

The default output is JSON. Add `--format markdown` for a GitHub table. With `--require-consistent`, the command prints the result before exiting with `0` for `consistent` or `3` for any other comparison status. Treat other nonzero codes as command errors.

| Status | Meaning |
| --- | --- |
| `consistent` | The extracted terms agree under the comparison rules. |
| `conflict` | The day counts, explicit day types or start conditions disagree. |
| `ambiguous` | A detail such as the day type needs clarification. |
| `insufficient_evidence` | Too few documents supply terms, a selected document lacks evidence, or a text safety check blocked the comparison. |

The rules only cover supported phrasings. Review the cited passages and check for missed terms. The local CLI assumes full database access. Its `--org` flag selects a collection. The HTTP API restricts requests by token. JSON can include raw excerpts, and HTML and Markdown can contain sensitive IDs and terms. Review output before sharing it or writing it to a build log.

## Beyond plain text

Install `requirements.txt` in a virtual environment for PDF, DOCX, XLSX and the FastAPI workspace. Optional Tesseract OCR handles scans. The [full guide](README.md) covers Docker-based parsing, read permissions, version history and evaluation on synthetic datasets. Keep the lab service local.

Run `python -S -m unittest -v test_cli_report test_print_report` to exercise the example and all three output formats with the standard library. The [CI workflow](.github/workflows/check.yml) includes the full parser and OCR tests.
