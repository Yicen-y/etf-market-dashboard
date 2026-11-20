"""Read a saved AkShare/CSI index response as an offline shadow candidate."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path

from .fetch_data import FetchResult
from .providers import DataRequest


class ArchivedAkshareIndexAdapter:
    """Never contacts an upstream or rewrites the archived response."""

    def __init__(self, path: Path, expected_sha256: str):
        self.path = Path(path)
        self.expected_sha256 = expected_sha256

    def __call__(self, request: DataRequest, provider_symbol: str) -> FetchResult:
        raw = self.path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != self.expected_sha256:
            raise ValueError("archived raw hash mismatch")
        payload = json.loads(raw)
        if not isinstance(payload, list):
            raise TypeError("archived index schema changed")
        rows = []
        for item in payload:
            if not isinstance(item, dict) or not {"日期", "指数代码", "指数英文全称", "收盘"}.issubset(item):
                raise KeyError("archived index schema changed")
            if item["指数代码"] != provider_symbol:
                raise ValueError("archived index identity mismatch")
            if "Total Return" not in str(item["指数英文全称"]):
                raise ValueError("archived index return basis mismatch")
            day = datetime.fromisoformat(str(item["日期"])).strftime("%Y%m%d")
            if request.start_date <= day <= request.end_date:
                rows.append({"tradeDate": day, "indexCode": provider_symbol, "closeValue": item["收盘"]})
        return FetchResult(rows, "AkShare", "CSI",
                           {"index_code": provider_symbol, "start_date": request.start_date,
                            "end_date": request.end_date, "return_type": "total_return",
                            "archive_sha256": digest}, raw_bytes=raw,
                           price_basis="ARCHIVED_CSI_TOTAL_RETURN_CLOSE")
