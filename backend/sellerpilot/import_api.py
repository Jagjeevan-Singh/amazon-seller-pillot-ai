"""Manual-only import endpoints for the local operator."""

from dataclasses import asdict
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Path, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import ValidationError

from sellerpilot.config import Mode
from sellerpilot.import_repository import ImportConflict, ImportRepository
from sellerpilot.report_parser import MAX_FILE, MAX_ISSUES, InvalidFile, ImportOptions, Issue, analyze, json_value
from sellerpilot.report_specs import FIELDS, REPORTS


def options_schema():
    return {
        "maximum_bytes": MAX_FILE,
        "reports": [
            {
                "id": key, "label": spec.label, "default_channel": spec.channel,
                "required_groups": spec.required,
                "fields": [
                    {"id": field, "label": FIELDS[field].label, "kind": FIELDS[field].kind}
                    for field in spec.fields
                ],
            }
            for key, spec in REPORTS.items()
        ],
    }


def upload_name(raw):
    name = PurePosixPath((raw or "").replace("\\", "/")).name
    name = "".join(character for character in name if character.isprintable()).strip()
    if not 1 <= len(name) <= 190:
        raise HTTPException(422, "Invalid report filename")
    return name


async def receive_file(file: UploadFile, options: str):
    name = upload_name(file.filename)
    try:
        content = await file.read(MAX_FILE + 1)
    finally:
        await file.close()
    if len(content) > MAX_FILE:
        raise HTTPException(413, "Maximum file size is 8 MiB")
    try:
        config = ImportOptions.model_validate_json(options)
    except ValidationError as exc:
        errors = exc.errors(include_context=False, include_input=False, include_url=False)
        raise HTTPException(422, "Invalid import options: " + errors[0]["msg"]) from exc
    return name, content, config


def conflict(error):
    return HTTPException(409, {"message": str(error), "job_id": error.job_id})


def analyze_upload(name, content, options):
    try:
        return analyze(name, content, options)
    except InvalidFile as error:
        raise HTTPException(422, str(error)) from error


def preview_payload(repo, name, content, options):
    try:
        parsed = analyze(name, content, options)
    except InvalidFile as error:
        if not error.sheets:
            raise HTTPException(422, str(error)) from error
        return {
            "headers": [], "sheets": error.sheets, "sheet": error.sheet, "mapping": {}, "rows": [],
            "row_count": 0, "valid_rows": 0, "date_start": None, "date_end": None, "reported_periods": 0, "duplicate_of": None,
            "error_count": 1, "issues": [asdict(Issue(None, None, str(error)))],
            "unavailable_fields": [], "partial_fields": {},
        }
    duplicate, overlap = repo.duplicates(content, options, parsed)
    overlap_issues = [
        Issue(row.row_no, None, f"Record overlaps committed import #{overlap[row.key]}")
        for row in parsed.rows if row.key in overlap
    ]
    start, end = parsed.coverage
    spec = REPORTS[options.kind]
    tracked = spec.measures or tuple(key for key in spec.fields if FIELDS[key].kind in {"money", "nonnegative_money", "count"})
    readings = {field: sum(row.values.get(field) is not None for row in parsed.rows) for field in tracked}
    return {
        "headers": parsed.raw.headers,
        "sheets": parsed.raw.sheets,
        "sheet": parsed.raw.sheet,
        "mapping": parsed.mapping,
        "rows": [{"row_no": row_no, "cells": [json_value(cell) for cell in cells]}
                 for row_no, cells in parsed.raw.rows[:12]],
        "row_count": len(parsed.raw.rows),
        "valid_rows": len(parsed.rows) - len(overlap),
        "date_start": start,
        "date_end": end,
        "reported_periods": parsed.reported_periods,
        "duplicate_of": duplicate,
        "error_count": parsed.error_count + len(overlap),
        "issues": [asdict(issue) for issue in (parsed.issues + overlap_issues)[:MAX_ISSUES]],
        "unavailable_fields": [field for field, count in readings.items() if not count],
        "partial_fields": {field: count for field, count in readings.items() if 0 < count < len(parsed.rows)},
    }


def create_import_router(engine, mode: Mode, *, repository=None):
    repo = repository if repository is not None else ImportRepository(engine)

    def manual():
        if mode is not Mode.MANUAL:
            raise HTTPException(403, "Report files and history are available only in Manual mode")

    def verified_write(request: Request, token: Annotated[str | None, Header(alias="X-SellerPilot-Import")] = None):
        manual()
        # Browsers cannot send this non-simple header cross-origin without a successful preflight.
        if token != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Import actions require the local workspace request header")

    router = APIRouter(prefix="/api/v1/imports", tags=["Manual imports"])

    @router.get("/types")
    def types():
        return options_schema()

    @router.post("/preview", dependencies=[Depends(verified_write)])
    async def preview(file: UploadFile, options: Annotated[str, Form(max_length=8192)]):
        name, content, config = await receive_file(file, options)
        return await run_in_threadpool(preview_payload, repo, name, content, config)

    @router.post("/commit", status_code=201, dependencies=[Depends(verified_write)])
    async def commit(file: UploadFile, options: Annotated[str, Form(max_length=8192)]):
        name, content, config = await receive_file(file, options)

        def persist():
            parsed = analyze_upload(name, content, config)
            try:
                return repo.commit(name, content, config, parsed)
            except ImportConflict as error:
                raise conflict(error) from error

        return await run_in_threadpool(persist)

    @router.get("", dependencies=[Depends(manual)])
    def history(limit: Annotated[int, Query(ge=1, le=100)] = 30, offset: Annotated[int, Query(ge=0, le=100_000)] = 0):
        return {"jobs": repo.history(limit, offset)}

    @router.get("/{job_id}", dependencies=[Depends(manual)])
    def detail(job_id: Annotated[int, Path(gt=0)]):
        result = repo.detail(job_id)
        if result is None:
            raise HTTPException(404, "Import not found")
        return result

    @router.get("/{job_id}/original", dependencies=[Depends(manual)])
    def original(job_id: Annotated[int, Path(gt=0)]):
        result = repo.original(job_id)
        if result is None:
            raise HTTPException(404, "Import not found")
        filename, content = result
        return Response(content, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename),
            "X-Content-Type-Options": "nosniff",
        })

    @router.post("/{job_id}/rollback", dependencies=[Depends(verified_write)])
    def rollback(job_id: Annotated[int, Path(gt=0)]):
        try:
            result = repo.rollback(job_id)
        except ImportConflict as error:
            raise conflict(error) from error
        if result is None:
            raise HTTPException(404, "Import not found")
        return result

    return router
