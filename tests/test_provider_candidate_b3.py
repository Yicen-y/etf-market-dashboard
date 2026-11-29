"""B3 candidate audit and isolated publisher tests. No production paths are used."""
from dataclasses import replace
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from scripts.fetch_data import FetchResult
from scripts.index_verification import expected_identity, migrate
from scripts.provider_registry import ProviderCapability, ProviderRegistry, build_market_catalog
from scripts.provider_source_selection import SourceRule, SourceSelectionPolicy
from scripts.providers import DataRequest
from scripts.snapshot import read_dataset, read_manifest
from scripts.storage import init_reliability_schema, publish_snapshot, upsert_market_records_atomic
from scripts.provider_candidate_b3 import CandidateAuditService, CandidateGrant, IsolatedCandidatePublisher


DAYS = ("20261110", "20261111")
OLD = (100.0, 101.0)
NEW = (102.0, 103.0)


def request(return_type="total_return"):
    return DataRequest("INDEX:CSI:H00922", "index_daily_close", DAYS[0], DAYS[-1],
                       "none", return_type, "CNY", "INDEX_POINT", "MAINLAND",
                       datetime.now(timezone.utc).isoformat(), market="CSI")


def setup(tmp_path, *, values=NEW, provider_symbol="H00922", result_symbol="H00922",
          return_type="total_return", reference=True, calendar=DAYS,
          role="BACKUP_CANDIDATE", upstream="MOCK_TEST", grant=True,
          source_error=None):
    root = tmp_path / "isolated"
    root.mkdir(parents=True)
    (root / ".b3-isolated").write_text("test only", encoding="utf-8")
    database = root / "market.db"
    init_reliability_schema(database)
    etf = {"snapshot_id": "old", "records": [{"tradeDate": DAYS[0]}],
           "flatRecords": [{"tradeDate": DAYS[0], "productCode": "510330", "closePrice": 1.0}]}
    index = {"snapshot_id": "old", "fixture_mode": True,
             "records": [{"tradeDate": day} for day in DAYS],
             "flatRecords": [{"tradeDate": day, "indexCode": "H00922", "closeValue": value}
                             for day, value in zip(DAYS, OLD)]}
    publish_snapshot(root, "old", etf, index)
    upsert_market_records_atomic(database, etf["flatRecords"], index["flatRecords"], "old")
    official_raw = root / "issuer-reference.json"
    official_raw.write_bytes(b"CSI original reference")
    official_sha = hashlib.sha256(official_raw.read_bytes()).hexdigest()
    if reference:
        with sqlite3.connect(database) as db:
            migrate(db)
            db.execute("INSERT INTO index_verification_runs VALUES ('run','verify','now','{}','COMPLETED',NULL)")
            identity = expected_identity("H00922")
            db.execute("INSERT INTO index_reference_batches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ("official", "run", "H00922", "CSI official HTTP", "CSI", "{}", "now",
                        official_sha, str(official_raw), json.dumps({"observed": identity}),
                        DAYS[0], DAYS[-1], "FETCHED"))
            db.executemany("INSERT INTO index_reference_observations VALUES (?,?,?,?,?)",
                           [("official", day, index, value, None)
                            for index, (day, value) in enumerate(zip(DAYS, NEW))])
    raw = root / "candidate.bin"
    raw.write_bytes(b"mock candidate source response")
    datasets, instruments = build_market_catalog()
    registry = ProviderRegistry(datasets, instruments)
    calls = []

    def fetch(req, symbol):
        calls.append((req.instrument_id, symbol))
        if source_error:
            raise source_error
        return FetchResult([{"tradeDate": day, "indexCode": result_symbol, "closeValue": value}
                            for day, value in zip(DAYS, values)], "MockProvider", upstream,
                           {"return_type": return_type}, raw_bytes=raw.read_bytes(),
                           price_basis="OFFICIAL_TOTAL_RETURN_CLOSE")

    registry.register("mock_candidate", fetch,
                      [ProviderCapability("index_daily_close", "INDEX:CSI:H00922", provider_symbol, upstream)])
    rule = SourceRule("index_daily_close", "INDEX:CSI:H00922", "mock_candidate", role, 10,
                      True, "H00922 mapping reviewed", "H00922", upstream, "total_return", "none",
                      "INDEX_POINT", "CNY", "MAINLAND", "CSI H00922 factsheet")
    policy = SourceSelectionPolicy(registry, [rule])
    approval = root / "isolated-approval.json"
    approval.write_text('{"scope":"ISOLATED_TEST"}', encoding="utf-8")
    candidate_grant = CandidateGrant("mock_candidate", "index_daily_close", "INDEX:CSI:H00922",
                                     provider_symbol, upstream, "ISOLATED_TEST", approval,
                                     hashlib.sha256(approval.read_bytes()).hexdigest()) if grant else None
    service = CandidateAuditService(registry, policy, root)
    return root, database, service, candidate_grant, calls


def review(service, grant=None, *, req=None, batch="batch-1", role="BACKUP_CANDIDATE", calendar=DAYS):
    return service.review(req or request(), provider_id="mock_candidate", role=role,
                          candidate_batch_id=batch, grant=grant, trading_dates=set(calendar))


def test_qualified_mock_candidate_passes_existing_gate_then_activates_isolated_manifest(tmp_path):
    root, database, service, grant, calls = setup(tmp_path)
    outcome = review(service, grant)
    assert outcome.record["status"] == "APPROVED"
    assert outcome.record["identity_verified"] is True
    assert outcome.record["numeric_matched"] is True
    assert outcome.record["publication_eligible"] is True
    assert outcome.record["quality_gate"] == "index_verification.gate_index_candidates"
    manifest = IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="mock-new")
    assert manifest["snapshot_id"] == "mock-new"
    assert read_manifest(root)["snapshot_id"] == "mock-new"
    assert read_dataset(root, manifest, "index")["flatRecords"][-1]["closeValue"] == 103.0
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT close_value FROM index_prices WHERE index_code='H00922' AND trade_date=?",
                          (DAYS[-1],)).fetchone()[0] == 103.0
        assert db.execute("SELECT status FROM release_manifest WHERE snapshot_id='mock-new'").fetchone()[0] == "published"
        assert db.execute("SELECT COUNT(*) FROM market_price_revisions").fetchone()[0] == 2
    assert calls == [("INDEX:CSI:H00922", "H00922")]


def test_isolated_publisher_binds_quality_evidence_and_parent_version(tmp_path):
    root, database, service, grant, _ = setup(tmp_path)
    outcome = review(service, grant)
    manifest = IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="mock-new")
    assert manifest["expected_previous_snapshot_id"] == "old"
    assert manifest["quality_gate_report"]["status"] == "PASS"
    assert manifest["quality_gate_report"]["candidate_batch_id"] == outcome.record["batch_id"]
    with sqlite3.connect(database) as db:
        row = db.execute("""SELECT publication_id,candidate_batch_id,previous_snapshot_id,
            quality_gate_result,staged_at,db_committed_at,manifest_activated_at
            FROM release_manifest WHERE snapshot_id='mock-new'""").fetchone()
    assert row[0] and row[1:4] == ("batch-1", "old", "PASS")
    assert all(row[4:])


@pytest.mark.parametrize("change,expected,reason", [
    ({"provider_symbol": "H00821"}, "REJECTED", "SYMBOL_MISMATCH"),
    ({"result_symbol": "H00821"}, "REJECTED", "IDENTITY_CONFLICT"),
    ({"return_type": "price"}, "REJECTED", "RETURN_TYPE_CONFLICT"),
    ({"values": (102.0, 103.02)}, "REJECTED", "MISMATCH"),
    ({"reference": False}, "PENDING_EVIDENCE", "NO_REFERENCE"),
    ({"calendar": (DAYS[0],)}, "REJECTED", "CALENDAR_MISMATCH"),
    ({"grant": False}, "PENDING_EVIDENCE", "NO_CANDIDATE_GRANT"),
    ({"role": "SHADOW"}, "PENDING_EVIDENCE", "SOURCE_ROLE_NOT_CANDIDATE"),
])
def test_rejected_or_pending_candidate_never_changes_market_or_manifest(tmp_path, change, expected, reason):
    root, database, service, grant, _ = setup(tmp_path, **change)
    before_db = database.read_bytes()
    before_manifest = (root / "current_manifest.json").read_bytes()
    outcome = review(service, grant, role=change.get("role", "BACKUP_CANDIDATE"),
                     calendar=change.get("calendar", DAYS))
    assert outcome.record["status"] == expected
    assert reason in outcome.record["reason_codes"]
    with pytest.raises(ValueError):
        IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="blocked")
    assert database.read_bytes() == before_db
    assert (root / "current_manifest.json").read_bytes() == before_manifest
    assert read_manifest(root)["snapshot_id"] == "old"


def test_unknown_return_type_stays_pending_even_if_values_match(tmp_path):
    root, database, service, grant, _ = setup(tmp_path, grant=False)
    datasets, instruments = build_market_catalog()
    registry = ProviderRegistry(datasets, instruments)
    registry.register("unknown", lambda req, symbol: FetchResult(
        [{"tradeDate": day, "indexCode": "H00922", "closeValue": value}
         for day, value in zip(DAYS, NEW)], "iFinD", "Tonghuashun", {"return_type": "UNKNOWN"},
        raw_bytes=b"unknown basis"),
        [ProviderCapability("index_close_unverified", "INDEX:CSI:H00922", "H00922.CSI", "Tonghuashun")])
    policy = SourceSelectionPolicy(registry, [SourceRule("index_close_unverified", "INDEX:CSI:H00922",
        "unknown", "BACKUP_CANDIDATE", 1, True, "symbol mapping", "H00922.CSI", "Tonghuashun",
        "UNKNOWN", "none", "INDEX_POINT", "CNY", "MAINLAND", None)])
    service = CandidateAuditService(registry, policy, root)
    req = replace(request(), dataset_type="index_close_unverified", return_type="UNKNOWN")
    outcome = service.review(req, provider_id="unknown", role="BACKUP_CANDIDATE",
                             candidate_batch_id="unknown", trading_dates=set(DAYS))
    assert outcome.record["status"] == "PENDING_EVIDENCE"
    assert outcome.record["identity_verified"] is False
    assert outcome.record["publication_eligible"] is False
    assert "RETURN_TYPE_UNKNOWN" in outcome.record["reason_codes"]


def test_same_upstream_different_provider_channel_does_not_count_as_independent(tmp_path):
    root, _, service, _, _ = setup(tmp_path, upstream="CSI", grant=False, role="SHADOW")
    outcome = review(service, None, role="SHADOW")
    assert outcome.record["identity_verified"] is True
    assert outcome.record["numeric_matched"] is True
    assert outcome.record["independent_upstream"] is False
    assert outcome.record["status"] == "PENDING_EVIDENCE"


def test_repeated_candidate_batch_is_idempotent_and_conflict_is_rejected(tmp_path):
    _, _, service, grant, calls = setup(tmp_path)
    first = review(service, grant, batch="same")
    second = review(service, grant, batch="same")
    assert first.record == second.record and len(calls) == 1
    with pytest.raises(ValueError, match="batch ID"):
        review(service, grant, batch="same", req=replace(request(), start_date=DAYS[-1]))
    with pytest.raises(ValueError, match="batch ID"):
        review(service, grant, batch="same", calendar=(DAYS[0],))


def test_publisher_failure_keeps_old_database_and_manifest(tmp_path):
    root, database, service, grant, _ = setup(tmp_path)
    outcome = review(service, grant)
    old_manifest = (root / "current_manifest.json").read_bytes()
    with pytest.raises(sqlite3.OperationalError):
        IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="failed", fail_at="sqlite")
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT close_value FROM index_prices WHERE index_code='H00922' ORDER BY trade_date DESC LIMIT 1").fetchone()[0] == 101.0
        assert db.execute("SELECT status,failure_stage FROM release_manifest WHERE snapshot_id='failed'").fetchone() == ("failed", "DB_COMMIT")
    assert (root / "current_manifest.json").read_bytes() == old_manifest
    assert read_manifest(root)["snapshot_id"] == "old"


def test_shadow_mode_cannot_be_published_without_explicit_grant(tmp_path):
    root, _, service, _, _ = setup(tmp_path, role="SHADOW", grant=False)
    outcome = review(service, role="SHADOW")
    assert outcome.record["status"] == "PENDING_EVIDENCE"
    with pytest.raises(ValueError):
        IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="forbidden")


def test_isolated_publisher_rejects_production_or_unmarked_directory(tmp_path):
    with pytest.raises(ValueError, match="isolated"):
        IsolatedCandidatePublisher(tmp_path)


def test_duplicate_publish_of_same_batch_is_idempotent(tmp_path):
    root, database, service, grant, _ = setup(tmp_path)
    outcome = review(service, grant)
    publisher = IsolatedCandidatePublisher(root)
    first = publisher.publish(outcome, snapshot_id="first")
    state = database.read_bytes()
    second = publisher.publish(outcome, snapshot_id="second")
    assert second == first
    assert database.read_bytes() == state
    assert read_manifest(root)["snapshot_id"] == "first"
    assert not (root / "releases" / "second").exists()


def test_concurrent_duplicate_batch_uses_one_isolated_release(tmp_path):
    root, database, service, grant, _ = setup(tmp_path)
    outcome = review(service, grant)
    def attempt(name):
        try:
            return IsolatedCandidatePublisher(root).publish(outcome, snapshot_id=name)
        except OSError as error:
            return error
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ("first", "second")))
    releases = [result for result in results if isinstance(result, dict)]
    assert releases
    assert all(result["snapshot_id"] == releases[0]["snapshot_id"] for result in releases)
    retry = IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="retry")
    assert retry["snapshot_id"] == releases[0]["snapshot_id"]
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM release_manifest WHERE status='published'").fetchone()[0] == 1
    assert read_manifest(root)["snapshot_id"] == releases[0]["snapshot_id"]


def test_missing_day_duplicate_row_and_source_failure_stay_unpublished(tmp_path):
    cases = [((NEW[0],), "CALENDAR_MISMATCH", None),
             (NEW, "INVALID_CANDIDATE", None)]
    for index, (values, reason, _) in enumerate(cases):
        root, database, service, grant, _ = setup(tmp_path / str(index), values=values)
        if index == 1:
            # Use a provider response with a duplicated trade date.
            adapter = service.registry._adapters["mock_candidate"]
            service.registry._adapters["mock_candidate"] = lambda req, symbol: replace(
                adapter(req, symbol), rows=[adapter(req, symbol).rows[0]] * 2)
        before = database.read_bytes()
        outcome = review(service, grant)
        assert reason in outcome.record["reason_codes"]
        assert outcome.record["status"] == "REJECTED"
        assert database.read_bytes() == before
    root, database, service, grant, _ = setup(tmp_path / "offline", source_error=TimeoutError("timeout"))
    outcome = review(service, grant)
    assert outcome.record["status"] == "PENDING_EVIDENCE"
    assert "FETCH_FAILED" in outcome.record["reason_codes"]
    assert read_manifest(root)["snapshot_id"] == "old"


def test_candidate_requires_source_mapping_basis_and_explicit_selection(tmp_path):
    root, _, service, grant, calls = setup(tmp_path)
    rule = service.policy.rules[0]
    service.policy = SourceSelectionPolicy(service.registry, [replace(rule, basis_evidence=None)])
    outcome = review(service, grant, batch="no-basis")
    assert outcome.record["status"] == "PENDING_EVIDENCE"
    assert "RETURN_TYPE_UNKNOWN" in outcome.record["reason_codes"]
    service.policy = SourceSelectionPolicy(service.registry, [])
    outcome = review(service, grant, batch="not-selected")
    assert "SOURCE_NOT_SELECTED" in outcome.record["reason_codes"]
    assert len(calls) == 1


def test_staging_failure_keeps_old_effective_version(tmp_path, monkeypatch):
    root, database, service, grant, _ = setup(tmp_path)
    outcome = review(service, grant)
    before_manifest = (root / "current_manifest.json").read_bytes()
    def broken_stage(*args, **kwargs):
        raise RuntimeError("snapshot stage failed")
    monkeypatch.setattr("scripts.provider_candidate_b3.publish_snapshot", broken_stage)
    with pytest.raises(RuntimeError, match="stage failed"):
        IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="stage-failure")
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT close_value FROM index_prices WHERE index_code='H00922' ORDER BY trade_date DESC LIMIT 1").fetchone()[0] == 101.0
        assert db.execute("SELECT status,failure_stage FROM release_manifest WHERE snapshot_id='stage-failure'").fetchone() == ("failed", "STAGING")
    assert (root / "current_manifest.json").read_bytes() == before_manifest


def test_missing_issuer_identity_and_broken_reference_hash_fail_existing_gate(tmp_path):
    root, database, service, grant, _ = setup(tmp_path)
    with sqlite3.connect(database) as db:
        db.execute("UPDATE index_reference_batches SET identity_json='{}'")
    outcome = review(service, grant, batch="no-identity")
    assert outcome.record["status"] == "PENDING_EVIDENCE"
    assert "IDENTITY_UNCONFIRMED" in outcome.record["reason_codes"]
    assert outcome.record["quality_gate_applied"] is True
    with sqlite3.connect(database) as db:
        db.execute("UPDATE index_reference_batches SET identity_json=?",
                   (json.dumps({"observed": expected_identity("H00922")}),))
    (root / "issuer-reference.json").write_bytes(b"tampered official payload")
    outcome = review(service, grant, batch="tampered-reference")
    assert outcome.record["status"] == "REJECTED"
    assert "REFERENCE_EVIDENCE_MISSING" in outcome.record["reason_codes"]


def test_candidate_raw_evidence_must_survive_until_isolated_publish(tmp_path):
    root, _, service, grant, _ = setup(tmp_path)
    outcome = review(service, grant)
    Path(outcome.record["raw_path"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="raw evidence"):
        IsolatedCandidatePublisher(root).publish(outcome, snapshot_id="blocked")
    assert read_manifest(root)["snapshot_id"] == "old"


def test_primary_failure_leaves_backup_as_review_only_without_grant(tmp_path):
    root, database, service, _, calls = setup(tmp_path, grant=False)
    def broken_primary(req, symbol):
        raise TimeoutError("primary unavailable")
    service.registry.register("primary", broken_primary,
                              [ProviderCapability("index_daily_close", "INDEX:CSI:H00922", "H00922", "CSI")])
    primary_rule = replace(service.policy.rules[0], provider_id="primary", role="PRIMARY",
                           expected_upstream="CSI", priority=1)
    service.policy = SourceSelectionPolicy(service.registry, [primary_rule, *service.policy.rules])
    with pytest.raises(TimeoutError):
        service.registry.fetch(service.policy.select(request(), role="PRIMARY")[0].provider_id, request())
    outcome = review(service, batch="backup-after-primary-failure")
    assert calls == [("INDEX:CSI:H00922", "H00922")]
    assert outcome.record["numeric_matched"] is True
    assert outcome.record["publication_eligible"] is False
    assert outcome.record["status"] == "PENDING_EVIDENCE"
    assert read_manifest(root)["snapshot_id"] == "old"
