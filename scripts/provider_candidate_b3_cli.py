"""Offline H00922 candidate audit. Copies references; never publishes or fetches online."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from .evidence_paths import evidence_path, relative_evidence_path
from .provider_candidate_b3 import CandidateAuditService
from .provider_registry import ProviderCapability, ProviderRegistry, build_market_catalog
from .provider_shadow_archive import ArchivedAkshareIndexAdapter
from .provider_source_selection import SourceSelectionPolicy
from .providers import DataRequest


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_offline_review(*, baseline_database: Path, archive_path: Path, archive_sha256: str,
                       policy_path: Path, start_date: str, end_date: str,
                       evidence_root: Path) -> dict:
    """Run against a SQLite backup and copied reference payloads only."""
    evidence_root = Path(evidence_root).resolve()
    evidence_root.mkdir(parents=True, exist_ok=True)
    if any(evidence_root.iterdir()):
        raise ValueError("evidence directory must be empty")
    baseline_database = Path(baseline_database).resolve()
    original_database_sha = _sha256_file(baseline_database)
    manifest_path = baseline_database.parent / "current_manifest.json"
    original_manifest_sha = _sha256_file(manifest_path) if manifest_path.is_file() else None
    source = sqlite3.connect(Path(baseline_database).resolve().as_uri() + "?mode=ro", uri=True)
    target_path = evidence_root / "market.db"
    with sqlite3.connect(target_path) as target:
        source.backup(target)
    source.close()
    copied_references = []
    with sqlite3.connect(target_path) as db:
        refs = db.execute("""SELECT batch_id,raw_path,raw_sha256 FROM index_reference_batches
            WHERE index_code='H00922' AND coverage_end>=? AND coverage_start<=? AND status='FETCHED'""",
                          (start_date, end_date)).fetchall()
        for batch_id, original, expected_sha in refs:
            raw = evidence_path(baseline_database.parent, original).read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected_sha:
                raise ValueError("official reference hash mismatch")
            copy = evidence_root / "official_references" / f"{batch_id}-{expected_sha}.bin"
            copy.parent.mkdir(exist_ok=True)
            copy.write_bytes(raw)
            db.execute("UPDATE index_reference_batches SET raw_path=? WHERE batch_id=?", (relative_evidence_path(evidence_root, copy), batch_id))
            copied_references.append({"batch_id": batch_id, "sha256": expected_sha})
        dates = {row[0] for row in db.execute("""SELECT DISTINCT o.trade_date
            FROM index_reference_observations o JOIN index_reference_batches b ON b.batch_id=o.batch_id
            WHERE b.index_code='H00922' AND b.status='FETCHED' AND o.trade_date BETWEEN ? AND ?""",
            (start_date, end_date))}
    datasets, instruments = build_market_catalog()
    registry = ProviderRegistry(datasets, instruments)
    provider_id = "archived_akshare_csi"
    registry.register(provider_id, ArchivedAkshareIndexAdapter(archive_path, archive_sha256),
                      [ProviderCapability("index_daily_close", "INDEX:CSI:H00922", "H00922", "CSI")])
    policy = SourceSelectionPolicy.from_json(registry, policy_path)
    req = DataRequest("INDEX:CSI:H00922", "index_daily_close", start_date, end_date,
                      "none", "total_return", "CNY", "INDEX_POINT", "MAINLAND",
                      datetime.now(timezone.utc).isoformat(), market="CSI")
    outcome = CandidateAuditService(registry, policy, evidence_root).review(
        req, provider_id=provider_id, role="SHADOW", candidate_batch_id=f"h00922-{start_date}-{end_date}",
        trading_dates=dates)
    final_database_sha = _sha256_file(baseline_database)
    final_manifest_sha = _sha256_file(manifest_path) if manifest_path.is_file() else None
    if (original_database_sha, original_manifest_sha) != (final_database_sha, final_manifest_sha):
        raise RuntimeError("baseline database or Manifest changed during offline review")
    summary = {"pilot": "H00922 archived CSI/AkShare 2019", "offline": True,
               "copied_reference_batches": copied_references, "authoritative_calendar_days": len(dates),
               "candidate": outcome.record, "release_attempted": False,
               "baseline_database_sha256_before": original_database_sha,
               "baseline_database_sha256_after": final_database_sha,
               "baseline_manifest_sha256_before": original_manifest_sha,
               "baseline_manifest_sha256_after": final_manifest_sha}
    (evidence_root / "review-result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline B3 candidate review; no publication")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--start", default="20190102")
    parser.add_argument("--end", default="20191231")
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args(argv)
    if args.evidence:
        result = run_offline_review(baseline_database=args.database, archive_path=args.archive,
                                    archive_sha256=args.archive_sha256, policy_path=args.policy,
                                    start_date=args.start, end_date=args.end, evidence_root=args.evidence)
    else:
        with tempfile.TemporaryDirectory(prefix="b3-h00922-") as folder:
            result = run_offline_review(baseline_database=args.database, archive_path=args.archive,
                                        archive_sha256=args.archive_sha256, policy_path=args.policy,
                                        start_date=args.start, end_date=args.end, evidence_root=Path(folder))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["candidate"]["status"] == "PENDING_EVIDENCE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
