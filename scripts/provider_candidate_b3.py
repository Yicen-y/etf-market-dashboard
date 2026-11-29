"""B3 candidate review. Publication is available only inside marked test fixtures.

Selection and numeric agreement are evidence, never publication authority. The
existing dataset gate remains the final check before any isolated release.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from .config import DATA_ROOT
from .index_verification import INCOMPATIBLE_PRICE_BASES, expected_identity, gate_index_candidates
from .provider_registry import ProviderRegistry
from .provider_source_selection import SourceSelectionPolicy
from .providers import DataRequest
from .snapshot import read_dataset, read_manifest
from .storage import (activate_snapshot, commit_market_release, publish_snapshot,
                      record_release_failure, record_release_manifest)
from .validate_data import validate_index_records


PARSER_VERSION = "provider-candidate-b3-v1"
REJECT = {"SOURCE_NOT_SELECTED", "SYMBOL_MISMATCH", "UPSTREAM_CONFLICT", "IDENTITY_CONFLICT", "RETURN_TYPE_CONFLICT",
          "BASIS_CONFLICT", "CALENDAR_MISMATCH", "INVALID_CANDIDATE", "MISMATCH", "CALENDAR_REVIEW",
          "CALENDAR_EXCEPTION", "REFERENCE_EVIDENCE_MISSING", "SOURCE_EVIDENCE_INCOMPLETE",
          "PRICE_BASIS_CONFLICT"}


@dataclass(frozen=True)
class CandidateGrant:
    provider_id: str
    dataset_id: str
    instrument_id: str
    provider_symbol: str
    upstream_id: str
    scope: str
    evidence_path: Path
    evidence_sha256: str

    def valid_for(self, request: DataRequest, provider_id: str, symbol: str, upstream: str) -> bool:
        if (self.provider_id, self.dataset_id, self.instrument_id, self.provider_symbol, self.upstream_id,
            self.scope) != (provider_id, request.dataset_id, request.instrument_id, symbol, upstream, "ISOLATED_TEST"):
            return False
        path = Path(self.evidence_path)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != self.evidence_sha256:
            return False
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("scope") == "ISOLATED_TEST"
        except (ValueError, OSError):
            return False


@dataclass(frozen=True)
class CandidateOutcome:
    record: dict
    rows: tuple[dict, ...]
    audit_database: Path


def _request_fingerprint(request: DataRequest, provider_id: str, role: str,
                         grant: CandidateGrant | None, trading_dates: set[str] | None) -> str:
    # Explicit contract fields only; a request may eventually carry credentials.
    data = {"dataset_id": request.dataset_id, "instrument_id": request.instrument_id,
            "start_date": request.start_date, "end_date": request.end_date,
            "return_type": request.return_type, "adjustment": request.adjustment,
            "unit": request.unit, "currency": request.currency, "calendar": request.calendar,
            "market": request.market, "provider_id": provider_id, "role": role,
            "grant_sha256": grant.evidence_sha256 if grant else None,
            "trading_dates": sorted(trading_dates) if trading_dates is not None else None}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class CandidateAuditService:
    """Fetch and review one explicitly selected candidate; never writes market data."""

    def __init__(self, registry: ProviderRegistry, policy: SourceSelectionPolicy, data_root: Path):
        self.registry = registry
        self.policy = policy
        self.root = Path(data_root)
        production = Path(DATA_ROOT).resolve()
        if self.root.resolve() == production or production in self.root.resolve().parents:
            raise ValueError("candidate audit requires an isolated data directory")
        self.audit_database = self.root / "provider_candidate_audit.sqlite"
        self.root.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.audit_database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS candidate_reviews (
                batch_id TEXT PRIMARY KEY, request_sha256 TEXT NOT NULL,
                review_json TEXT NOT NULL, candidate_rows_json TEXT NOT NULL)""")

    def review(self, request: DataRequest, *, provider_id: str, role: str,
               candidate_batch_id: str, grant: CandidateGrant | None = None,
               trading_dates: set[str] | None = None) -> CandidateOutcome:
        if not candidate_batch_id or not candidate_batch_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError("invalid candidate batch ID")
        digest = _request_fingerprint(request, provider_id, role, grant, trading_dates)
        with sqlite3.connect(self.audit_database) as db:
            previous = db.execute("SELECT request_sha256,review_json,candidate_rows_json FROM candidate_reviews WHERE batch_id=?",
                                  (candidate_batch_id,)).fetchone()
        if previous:
            if previous[0] != digest:
                raise ValueError("candidate batch ID already belongs to another request")
            return CandidateOutcome(json.loads(previous[1]), tuple(json.loads(previous[2])), self.audit_database)

        reasons: list[str] = []
        rows: list[dict] = []
        selection = None
        try:
            selection = next(item for item in self.policy.select(request, role=role)
                             if item.provider_id == provider_id)
        except (StopIteration, ValueError, KeyError):
            reasons.append("SOURCE_NOT_SELECTED")
        provider_symbol = selection.capability.provider_symbol if selection else None
        upstream = selection.capability.upstream if selection else None
        if selection:
            rule = selection.rule
            if not rule.symbol_verified or not rule.mapping_evidence or rule.expected_symbol != provider_symbol:
                reasons.append("SYMBOL_MISMATCH")
            if (request.dataset_id == "index_daily_close" and
                provider_symbol != expected_identity(request.instrument_id.rsplit(":", 1)[1])["code"]):
                reasons.append("SYMBOL_MISMATCH")
            if rule.expected_upstream != upstream:
                reasons.append("UPSTREAM_CONFLICT")
            if (rule.expected_return_type, rule.expected_adjustment, rule.expected_unit,
                rule.expected_currency, rule.expected_calendar) != (
                    request.return_type, request.adjustment, request.unit, request.currency, request.calendar):
                reasons.append("BASIS_CONFLICT")
            if not rule.basis_evidence or request.return_type in {"UNKNOWN", "unverified"}:
                reasons.append("RETURN_TYPE_UNKNOWN")
        result = None
        if selection and not any(item in reasons for item in REJECT):
            try:
                result = self.registry.fetch(provider_id, request)
                rows = list(result.rows)
            except Exception as error:
                message = str(error).lower()
                reason = ("IDENTITY_CONFLICT" if "identity" in message else
                          "RETURN_TYPE_CONFLICT" if "basis" in message or "return" in message else
                          "FETCH_FAILED")
                reasons.append(reason)
        if result:
            if not isinstance(result.rows, list) or any(not isinstance(row, dict) for row in result.rows):
                reasons.append("INVALID_CANDIDATE")
                rows = []
            if result.upstream != upstream:
                reasons.append("UPSTREAM_CONFLICT")
            if result.price_basis in INCOMPATIBLE_PRICE_BASES:
                reasons.append("PRICE_BASIS_CONFLICT")
            elif result.price_basis == "UNKNOWN":
                reasons.append("PRICE_BASIS_UNKNOWN")
            if result.status != "success" or not rows:
                reasons.append("FETCH_FAILED")
            if not result.raw_bytes:
                reasons.append("RAW_EVIDENCE_MISSING")
            if request.dataset_id == "index_daily_close":
                try:
                    errors = validate_index_records(rows, {request.instrument_id.rsplit(":", 1)[1]})
                    if errors:
                        reasons.append("INVALID_CANDIDATE")
                except (ValueError, KeyError, TypeError):
                    reasons.append("INVALID_CANDIDATE")
            else:
                reasons.append("DATASET_GATE_UNAVAILABLE")
            dates = {row.get("tradeDate") for row in rows}
            if (any(day is None or day < request.start_date or day > request.end_date for day in dates)
                or trading_dates is None or dates != set(trading_dates)):
                reasons.append("CALENDAR_MISMATCH")

        gate_failures = []
        gate_applied = False
        if rows and not any(reason in REJECT for reason in reasons) and request.dataset_id == "index_daily_close":
            with sqlite3.connect((self.root / "market.db").as_uri() + "?mode=ro", uri=True) as db:
                has_reference_table = bool(db.execute("""SELECT 1 FROM sqlite_master
                    WHERE type='table' AND name='index_reference_observations'""").fetchone())
            try:
                gate_failures = (gate_index_candidates(self.root / "market.db", rows)
                                 if has_reference_table else [(row["indexCode"], row["tradeDate"], "NO_REFERENCE")
                                                              for row in rows])
                gate_applied = has_reference_table
            except (sqlite3.Error, ValueError, KeyError, TypeError):
                reasons.append("REFERENCE_GATE_UNAVAILABLE")
            reasons.extend(failure[2] for failure in gate_failures)
        identity_verified = bool(result and selection and not any(reason in reasons for reason in
                         ("SYMBOL_MISMATCH", "UPSTREAM_CONFLICT", "IDENTITY_CONFLICT",
                          "RETURN_TYPE_CONFLICT", "RETURN_TYPE_UNKNOWN", "BASIS_CONFLICT",
                          "RAW_EVIDENCE_MISSING", "DATASET_GATE_UNAVAILABLE",
                          "PRICE_BASIS_CONFLICT", "PRICE_BASIS_UNKNOWN")))
        numeric_matched = bool(rows and gate_applied and not gate_failures and "INVALID_CANDIDATE" not in reasons
                               and "CALENDAR_MISMATCH" not in reasons)
        if role != "BACKUP_CANDIDATE":
            reasons.append("SOURCE_ROLE_NOT_CANDIDATE")
        if not grant or not provider_symbol or not upstream or not grant.valid_for(request, provider_id, provider_symbol, upstream):
            reasons.append("NO_CANDIDATE_GRANT")
        publication_eligible = bool(identity_verified and numeric_matched and gate_applied and not reasons)
        status = "APPROVED" if publication_eligible else ("REJECTED" if any(reason in REJECT for reason in reasons)
                                                         else "PENDING_EVIDENCE")
        raw_sha = result.raw_sha256 if result else None
        raw_path = None
        if result and result.raw_bytes:
            raw_path = self.root / "candidate_evidence" / f"{candidate_batch_id}-{raw_sha}.bin"
            raw_path.parent.mkdir(exist_ok=True)
            raw_path.write_bytes(result.raw_bytes)
        record = {
            "batch_id": candidate_batch_id, "request_sha256": digest, "reviewed_at": datetime.now(timezone.utc).isoformat(),
            "dataset_id": request.dataset_id, "instrument_id": request.instrument_id,
            "start_date": request.start_date, "end_date": request.end_date,
            "trading_dates_sha256": (hashlib.sha256(json.dumps(sorted(trading_dates)).encode()).hexdigest()
                                     if trading_dates is not None else None),
            "return_type": request.return_type, "unit": request.unit, "currency": request.currency,
            "adjustment": request.adjustment, "calendar": request.calendar,
            "provider_id": provider_id, "upstream_id": upstream, "provider_symbol": provider_symbol,
            "role": role, "selection_reason": selection.reason if selection else None,
            "mapping_evidence": selection.rule.mapping_evidence if selection else None,
            "basis_evidence": selection.rule.basis_evidence if selection else None,
            "result_provider": result.provider if result else None,
            "result_fetched_at": result.fetched_at if result else None,
            "result_price_basis": result.price_basis if result else None,
            "identity_verified": identity_verified, "numeric_matched": numeric_matched,
            "publication_eligible": publication_eligible,
            "publication_scope": "ISOLATED_TEST" if publication_eligible else None,
            # Different upstream labels alone are not proof of independent origination.
            "independent_upstream": False,
            "declared_upstream_differs": bool(upstream and request.dataset_id == "index_daily_close" and
                upstream != expected_identity(request.instrument_id.rsplit(":", 1)[1])["publisher"]),
            "quality_gate": "index_verification.gate_index_candidates" if rows and request.dataset_id == "index_daily_close" else None,
            "quality_gate_applied": gate_applied,
            "status": status, "reason_codes": sorted(set(reasons)), "gate_failures": gate_failures,
            "record_count": len(rows), "raw_sha256": raw_sha, "raw_path": str(raw_path) if raw_path else None,
            "parser_version": PARSER_VERSION, "grant_evidence_sha256": grant.evidence_sha256 if grant else None,
            "grant_evidence_path": str(grant.evidence_path) if grant else None,
        }
        with sqlite3.connect(self.audit_database) as db:
            db.execute("INSERT INTO candidate_reviews VALUES (?,?,?,?)",
                       (candidate_batch_id, digest, json.dumps(record, ensure_ascii=False),
                        json.dumps(rows, ensure_ascii=False)))
        return CandidateOutcome(record, tuple(rows), self.audit_database)


class IsolatedCandidatePublisher:
    """Exercises the legacy release transaction in a disposable marked directory."""

    def __init__(self, data_root: Path):
        self.root = Path(data_root).resolve()
        production = Path(DATA_ROOT).resolve()
        if not (self.root / ".b3-isolated").is_file() or self.root == production or production in self.root.parents:
            raise ValueError("isolated marked data directory required")

    def publish(self, outcome: CandidateOutcome, *, snapshot_id: str, fail_at: str | None = None) -> dict:
        from .update_data import _exclusive_update
        with _exclusive_update(self.root):
            return self._publish_locked(outcome, snapshot_id=snapshot_id, fail_at=fail_at)

    def _publish_locked(self, outcome: CandidateOutcome, *, snapshot_id: str, fail_at: str | None = None) -> dict:
        if not snapshot_id or not snapshot_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError("invalid snapshot ID")
        record = outcome.record
        if (record["status"] != "APPROVED" or not record["publication_eligible"] or
            record["dataset_id"] != "index_daily_close" or record["instrument_id"] != "INDEX:CSI:H00922" or
            record["role"] != "BACKUP_CANDIDATE" or not record["grant_evidence_sha256"]):
            raise ValueError("candidate lacks isolated publication approval")
        if outcome.audit_database.resolve() != (self.root / "provider_candidate_audit.sqlite").resolve():
            raise ValueError("candidate review belongs to another audit directory")
        with sqlite3.connect(outcome.audit_database) as db:
            saved = db.execute("SELECT review_json,candidate_rows_json FROM candidate_reviews WHERE batch_id=?",
                               (record["batch_id"],)).fetchone()
        if not saved or json.loads(saved[0]) != record or tuple(json.loads(saved[1])) != outcome.rows:
            raise ValueError("candidate audit evidence changed")
        raw_path = Path(record["raw_path"]) if record["raw_path"] else None
        if not raw_path or not raw_path.is_file() or hashlib.sha256(raw_path.read_bytes()).hexdigest() != record["raw_sha256"]:
            raise ValueError("candidate raw evidence changed")
        grant_path = Path(record["grant_evidence_path"]) if record["grant_evidence_path"] else None
        if not grant_path or not grant_path.is_file() or hashlib.sha256(grant_path.read_bytes()).hexdigest() != record["grant_evidence_sha256"]:
            raise ValueError("isolated grant evidence changed")
        if gate_index_candidates(self.root / "market.db", list(outcome.rows)):
            raise ValueError("candidate failed existing index quality gate")
        old = read_manifest(self.root)
        if old.get("fetch_batch_id") == record["batch_id"]:
            current_index = read_dataset(self.root, old, "index")
            current_rows = {(row["tradeDate"], row["indexCode"]): row["closeValue"]
                            for row in current_index["flatRecords"]}
            if all(current_rows.get((row["tradeDate"], row["indexCode"])) == row["closeValue"]
                   for row in outcome.rows):
                return old
            raise ValueError("previously published candidate batch changed")
        etf = read_dataset(self.root, old, "etf")
        index = read_dataset(self.root, old, "index")
        if not index.get("fixture_mode"):
            raise ValueError("isolated fixture snapshot required")
        new_index = dict(index)
        new_etf = {**etf, "snapshot_id": snapshot_id}
        updates = {(row["tradeDate"], row["indexCode"]): dict(row) for row in outcome.rows}
        existing = {(row["tradeDate"], row["indexCode"]): dict(row) for row in index["flatRecords"]}
        existing.update(updates)
        new_index["snapshot_id"] = snapshot_id
        new_index["flatRecords"] = sorted(existing.values(), key=lambda row: (row["tradeDate"], row["indexCode"]))
        quality_report = {"status": "PASS", "index_gate": "PASS", "etf_gate": "UNCHANGED",
                          "candidate_batch_id": record["batch_id"],
                          "audit_request_sha256": record["request_sha256"],
                          "audit_raw_sha256": record["raw_sha256"],
                          "scope": "ISOLATED_TEST"}
        publication_id = hashlib.sha256(f"b3-isolated:{record['batch_id']}".encode()).hexdigest()
        try:
            manifest = publish_snapshot(self.root, snapshot_id, new_etf, new_index, activate=False,
                                        fetch_batch_id=record["batch_id"],
                                        expected_previous_snapshot_id=old["snapshot_id"],
                                        quality_gate_report=quality_report, publication_id=publication_id)
            record_release_manifest(self.root / "market.db", {**manifest, "status": "staged"})
        except Exception as error:
            record_release_failure(self.root / "market.db",
                                   {"snapshot_id": snapshot_id, "publication_id": publication_id,
                                    "fetch_batch_id": record["batch_id"]},
                                   stage="STAGING", error=error)
            raise
        raw_rows = [{"symbol": row["indexCode"], "kind": "index", "trade_date": row["tradeDate"],
                     "value_raw": str(row["closeValue"]), "unit_raw": record["unit"],
                     "provider": record["provider_id"], "upstream_publisher": record["upstream_id"],
                     "provider_request_id": record["batch_id"], "source_url": None,
                     "fetched_at": record["reviewed_at"], "raw_sha256": record["raw_sha256"],
                     "parser_version": record["parser_version"], "fetch_batch_id": record["batch_id"]}
                    for row in outcome.rows]
        canonical = [{"symbol": row["indexCode"], "kind": "index", "trade_date": row["tradeDate"],
                      "normalized_value": row["closeValue"], "normalized_unit": record["unit"],
                      "selection_reason": "B3_ISOLATED_APPROVED", "fact_verified": True,
                      "quality_status": "PASS", "batch_id": record["batch_id"]}
                     for row in outcome.rows]
        sources = {(row["tradeDate"], row["indexCode"]): record["provider_id"] for row in outcome.rows}
        stage = "DB_COMMIT"
        try:
            commit_market_release(self.root / "market.db", raw_rows=raw_rows, quality_rows=[],
                                  etf_rows=[], index_rows=list(outcome.rows), updated_at=record["reviewed_at"],
                                  etf_sources={}, index_sources=sources, delete_index_keys=[],
                                  canonical_rows=canonical, canonical_delete_keys=[], manifest=manifest, fail_at=fail_at)
            stage = "MANIFEST_ACTIVATION"
            activate_snapshot(self.root, manifest)
            stage = "COMPLETION_RECORD"
            record_release_manifest(self.root / "market.db", manifest)
        except Exception as error:
            record_release_failure(self.root / "market.db", manifest, stage=stage, error=error)
            raise
        return manifest
