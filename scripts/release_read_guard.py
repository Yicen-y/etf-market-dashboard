"""Prevent market SQLite endpoints from returning a mixed release version."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from fastapi import Request
from fastapi.responses import JSONResponse

from .snapshot import read_manifest
from .storage import assert_market_read_version


MARKET_DB_READ_PREFIXES = (
    "/api/data-center", "/api/provenance", "/api/research", "/api/industry-rotation",
    "/api/anchor",
)


async def guard_market_read(request: Request, call_next, data_root: Path, database: Path):
    """Check before and after mixed-source endpoints; snapshot-only reads remain usable."""
    if request.method != "GET" or not request.url.path.startswith(MARKET_DB_READ_PREFIXES):
        return await call_next(request)
    try:
        expected = read_manifest(data_root)["snapshot_id"]
        requested = request.query_params.get("snapshot_id")
        if requested is not None and requested != expected:
            return JSONResponse({"detail": "snapshot is not the current published snapshot"}, status_code=409)
        assert_market_read_version(data_root, database, expected)
        response = await call_next(request)
        assert_market_read_version(data_root, database, expected)
        response.headers["X-Market-Snapshot-Id"] = expected
        return response
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return JSONResponse({"detail": "market publication recovery required"}, status_code=503)
