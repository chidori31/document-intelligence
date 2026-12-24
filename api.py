import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from secrets import compare_digest
from time import perf_counter
from typing import Annotated
from uuid import uuid4

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

import saved_sets
from facts import Fact, ask, project_fact
from index_cache import IndexCache
from isolated import ParserUnavailable, parse_upload
from ledgers import consolidate
from offers import compare_offers
from privacy import Disclosure, mask
from search import delivery_terms, replace_document
from uploads import FORMATS

access = logging.getLogger("uvicorn.error.document_requests")


def create_app(
    database: Path,
    tokens: dict[str, str],
    *,
    writers: frozenset[str] = frozenset(),
    grants=None,
) -> FastAPI:
    if not tokens or any(not token or not org for token, org in tokens.items()):
        raise ValueError("Configure nonempty bearer tokens and organization IDs")
    cache = IndexCache(database)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            cache.close()

    app = FastAPI(
        lifespan=lifespan,
        title="Document Intelligence Lab",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.index_cache = cache

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        try:
            with closing(sqlite3.connect(cache.uri, uri=True, timeout=0.25)) as db:
                db.execute("SELECT org,file,locator,body FROM passages LIMIT 0")
                db.execute("SELECT 1 FROM passages WHERE passages MATCH ? LIMIT 1",
                           ("readinessprobeindex",)).fetchone()
                db.execute("SELECT org,file,version,indexed_at,passage_count,content "
                           "FROM document_versions LIMIT 0")
        except sqlite3.Error:
            raise HTTPException(503, "Index unavailable") from None
        return {"status": "ready"}

    # When enabled, grants are exhaustive. Missing principals have no readable files.
    if grants is not None:
        if not isinstance(grants, dict) or not grants.keys() <= tokens.keys():
            raise ValueError("Invalid document principals")
        for files in grants.values():
            if files != "*" and (
                not isinstance(files, list)
                or any(not isinstance(f, str) or not f for f in files)
            ):
                raise ValueError("Expected a file list or explicit wildcard")
        grants = {k: None if v == "*" else frozenset(v) for k, v in grants.items()}

    policies = {
        org: Disclosure(min(k for k, v in tokens.items() if v == org).encode(), org)
        for org in set(tokens.values())
    }

    @app.middleware("http")
    async def request_metadata(request, call_next):
        started = perf_counter()
        request_id = uuid4().hex
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            # Only router templates are safe. Raw paths can contain collection IDs.
            access.info(json.dumps({
                "event": "request", "request_id": request_id,
                "route": getattr(request.scope.get("route"), "path", "unmatched"),
                "status": status, "elapsed_ms": round((perf_counter() - started) * 1000, 3),
            }))
        response.headers["X-Request-ID"] = request_id
        if request.url.path != "/":
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.exception_handler(sqlite3.DatabaseError)
    async def unavailable_index(request, exc):
        if isinstance(exc, (sqlite3.ProgrammingError, sqlite3.IntegrityError, sqlite3.DataError)):
            raise exc
        return JSONResponse({"detail": "Index unavailable"}, status_code=503)

    def organization(authorization: str = Header(default="")):
        signature = (
            authorization.removeprefix("Bearer ").encode()
            if authorization.startswith("Bearer ")
            else b""
        )
        org = next(
            (
                value
                for token, value in tokens.items()
                if compare_digest(token.encode(), signature)
            ),
            None,
        )
        if org is None:
            raise HTTPException(
                401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"}
            )
        return org

    def base_scope(
        org: str = Depends(organization), authorization: str = Header(default="")
    ):
        token = authorization.removeprefix("Bearer ")
        return org, None if grants is None else grants.get(token, frozenset())

    def read_scope(scope: tuple = Depends(base_scope), x_collection: str | None = Header(default=None)):
        return saved_sets.restrict(database, scope, x_collection)

    collection = cache.open

    @app.get("/")
    def workspace():
        return FileResponse(
            Path(__file__).with_name("workspace.html"),
            headers={
                "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
            },
        )

    def may_write(authorization):
        token = authorization.removeprefix("Bearer ").encode()
        if (
            grants is not None
            and grants.get(authorization.removeprefix("Bearer "), ()) is not None
        ):
            return False
        return any(compare_digest(token, key.encode()) for key in writers)

    @app.get("/collections")
    def collections(scope: tuple = Depends(base_scope)):
        return [{"id": uid, "name": name} for uid, name, _ in saved_sets.available(database, scope)]

    def collection_writer(org: str = Depends(organization), authorization: str = Header(default="")):
        if not may_write(authorization):
            raise HTTPException(403, "Read-only collection")
        return org

    @app.post("/collections", status_code=201)
    def create_collection(name: Annotated[str, Body(min_length=1, max_length=80)],
                          files: Annotated[list[str], Body(min_length=1, max_length=100)],
                          org: str = Depends(collection_writer)):
        return saved_sets.create(database, org, policies[org], name, files)

    @app.delete("/collections/{identity}")
    def remove_collection(identity: str, org: str = Depends(collection_writer)):
        return saved_sets.remove(database, org, identity)

    @app.get("/permissions")
    def permissions(
        org: str = Depends(organization), authorization: str = Header(default="")
    ):
        return {
            "upload": may_write(authorization),
            "ocr": os.getenv("DOCUMENT_OCR") == "docker",
        }

    @app.post("/documents", status_code=201)
    async def upload(
        request: Request,
        org: str = Depends(organization),
        authorization: str = Header(default=""),
    ):
        if not may_write(authorization):
            raise HTTPException(403, "Read-only collection")
        from starlette.concurrency import run_in_threadpool

        kind = request.query_params.get("format", "txt").lower()
        if kind not in FORMATS:
            raise HTTPException(415, "Unsupported document type")
        raw = bytearray()
        limit = (1 if kind == "txt" else 8) * 1024**2
        async for part in request.stream():
            if len(raw) + len(part) > limit:
                raise HTTPException(413, "File size limit exceeded")
            raw.extend(part)
        try:
            passages = await run_in_threadpool(parse_upload, bytes(raw), kind)
        except ParserUnavailable as exc:
            raise HTTPException(503, "Parser unavailable") from exc
        except Exception as exc:
            raise HTTPException(422, "Unable to extract document") from exc
        name = f"{kind.upper()}-{uuid4().hex}.{kind}"

        def index():
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True)) as db:
                replace_document(db, org, name, passages)

        await run_in_threadpool(index)
        return {"file": policies[org].reference(name), "count": len(passages)}

    @app.get("/documents")
    def documents(scope: tuple = Depends(read_scope)):
        with collection(scope) as (db, org):
            return [
                {"file": policies[org].reference(name), "count": count}
                for name, count in db.execute(
                    "SELECT file, count(*) FROM passages WHERE org=? GROUP BY file ORDER BY file",
                    (org,),
                )
            ]

    @app.get("/source")
    def source(file: str, locator: str, scope: tuple = Depends(read_scope)):
        with collection(scope) as (db, org):
            try:
                file = policies[org].resolve(db, file)
                locator = policies[org].resolve(db, locator, file)
            except ValueError as exc:
                raise HTTPException(404, "Source unavailable") from exc
            row = db.execute(
                "SELECT body FROM passages WHERE org=? AND file=? AND locator=?",
                (org, file, locator),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Source unavailable")
            return {"body": mask(row[0])}

    @app.get("/projects/{project}/facts/{fact}")
    def fact_lookup(
        project: str, fact: Fact, request: Request, scope: tuple = Depends(read_scope)
    ):
        if request.query_params:
            raise HTTPException(400, "Unexpected query parameters")
        with collection(scope) as (db, org):
            try:
                return policies[org].public(project_fact(db, org, project, fact))
            except ValueError as exc:
                raise HTTPException(422, "Invalid project name") from exc

    @app.post("/reports/offers")
    def quote_report(
        files: Annotated[list[str], Body(embed=True, min_length=2, max_length=20)],
        scope: tuple = Depends(read_scope),
    ):
        with collection(scope) as (db, org):
            db.execute("BEGIN")
            try:
                names = [policies[org].resolve(db, name) for name in files]
                return policies[org].public(compare_offers(db, org, names))
            except ValueError as exc:
                raise HTTPException(422, "Invalid quote selection or format") from exc

    @app.post("/reports/ledgers")
    def ledger_report(
        files: Annotated[list[str], Body(embed=True, min_length=2, max_length=20)],
        scope: tuple = Depends(read_scope),
    ):
        with collection(scope) as (db, org):
            db.execute("BEGIN")
            try:
                names = [policies[org].resolve(db, name) for name in files]
                return policies[org].public(consolidate(db, org, names))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    @app.post("/ask")
    def answer(
        question: str = Body(embed=True, min_length=1, max_length=500),
        previous_question: str | None = Body(default=None, min_length=1, max_length=500),
        scope: tuple = Depends(read_scope),
    ):
        with collection(scope) as (db, org):
            db.execute("BEGIN")
            return policies[org].public(ask(db, org, question, previous_question))

    @app.get("/delivery-terms")
    def compare(request: Request, scope: tuple = Depends(read_scope)):
        if request.query_params:
            raise HTTPException(400, "This operation does not accept query parameters")
        with collection(scope) as (db, org):
            return policies[org].public(delivery_terms(db, org))

    return app


def configured_app() -> FastAPI:
    grants = None
    if "DOCUMENT_GRANTS" in os.environ:
        grants = json.loads(os.environ["DOCUMENT_GRANTS"])
        if not isinstance(grants, dict):
            raise ValueError("Expected DOCUMENT_GRANTS object")
    return create_app(
        Path(os.environ["DOCUMENT_DB"]),
        json.loads(os.environ["DOCUMENT_TOKENS"]),
        grants=grants,
        writers=frozenset(json.loads(os.getenv("DOCUMENT_WRITERS", "[]"))),
    )
