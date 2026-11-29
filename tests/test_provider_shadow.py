"""B2 contract tests: source selection and read-only shadow comparison."""
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from scripts.fetch_data import FetchResult
from scripts.providers import DataRequest
from scripts.provider_registry import ProviderCapability, ProviderRegistry, build_market_catalog
from scripts.provider_source_selection import SourceRule, SourceSelectionPolicy
from scripts.provider_shadow import ShadowRunner, classify_provider_error
from scripts.provider_shadow_archive import ArchivedAkshareIndexAdapter
from scripts.provider_shadow_cli import run_offline_shadow


def request():
    return DataRequest("INDEX:CSI:H00922", "index_daily_close", "20261110", "20261113",
                       "none", "total_return", "CNY", "INDEX_POINT", "MAINLAND",
                       datetime.now(timezone.utc).isoformat(), market="CSI")


BASE = [("20261110", 12055.89), ("20261111", 12046.68),
        ("20261112", 11975.11), ("20261113", 12015.76)]


def fixture(tmp_path, shadow_rows=None, *, shadow_error=None, primary_error=None,
            symbol="H00922", verified=True, return_type="total_return", upstream="CSI"):
    baseline = tmp_path / "market.db"
    with sqlite3.connect(baseline) as db:
        db.execute("CREATE TABLE index_prices(trade_date TEXT,index_code TEXT,close_value REAL)")
        db.executemany("INSERT INTO index_prices VALUES (?,?,?)", [(d, "H00922", v) for d, v in BASE])
    manifest = tmp_path / "Manifest.json"
    manifest.write_text('{"snapshot_id":"old"}', encoding="utf-8")
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text('{"prices":"old"}', encoding="utf-8")
    datasets, instruments = build_market_catalog()
    registry = ProviderRegistry(datasets, instruments)
    calls = []

    def provider(provider_id, rows, error):
        def fetch(req, upstream_symbol):
            calls.append((provider_id, upstream_symbol))
            if error:
                if callable(error):
                    error()
                else:
                    raise error
            return FetchResult([{"tradeDate": d, "indexCode": "H00922", "closeValue": v}
                                for d, v in rows], provider_id, upstream,
                               {"return_type": return_type}, raw_bytes=b"archived upstream response")
        return fetch

    for provider_id, rows, error in (("primary", BASE, primary_error),
                                     ("shadow", shadow_rows if shadow_rows is not None else BASE, shadow_error)):
        registry.register(provider_id, provider(provider_id, rows, error),
                          [ProviderCapability("index_daily_close", "INDEX:CSI:H00922", symbol, upstream)])
    policy = SourceSelectionPolicy(registry, [
        SourceRule("index_daily_close", "INDEX:CSI:H00922", "primary", "PRIMARY", 10, True, "CSI official code",
                   "H00922", "CSI", "total_return", "none", "INDEX_POINT", "CNY", "MAINLAND", "CSI index specification"),
        SourceRule("index_daily_close", "INDEX:CSI:H00922", "shadow", "SHADOW", 20, verified,
                   "archived CSI code" if verified else None, "H00922", "CSI", "total_return", "none",
                   "INDEX_POINT", "CNY", "MAINLAND", "CSI index specification"),
    ])
    evidence = tmp_path / "shadow.db"
    runner = ShadowRunner(registry, policy, baseline, evidence)
    originals = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (baseline, manifest, snapshot)}
    return runner, evidence, originals, calls


def assert_unchanged(originals):
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in originals.items())


def test_selection_is_explicit_ordered_and_not_publication_authority(tmp_path):
    runner, _, _, calls = fixture(tmp_path)
    selection = runner.policy.select(request(), role="SHADOW")
    assert [x.provider_id for x in selection] == ["shadow"]
    assert selection[0].reason == "instrument rule priority 20; role SHADOW"
    assert not calls
    assert not hasattr(runner.policy, "publish")
    with pytest.raises(ValueError):
        runner.policy.select(replace(request(), return_type="price"), role="SHADOW")


def test_matching_sources_save_evidence_without_touching_published_files(tmp_path):
    runner, evidence, originals, calls = fixture(tmp_path)
    result = runner.run(request(), shadow_provider_id="shadow", probe_primary=True)
    assert result["status"] == "MATCH" and result["common_dates"] == 4
    assert result["max_absolute_difference"] == 0
    assert calls == [("primary", "H00922"), ("shadow", "H00922")]
    with sqlite3.connect(evidence) as db:
        saved = db.execute("SELECT provider_id,upstream_id,provider_symbol,raw_sha256,raw_payload,parser_version FROM shadow_runs").fetchone()
        assert saved[:4] == ("shadow", "CSI", "H00922", hashlib.sha256(b"archived upstream response").hexdigest())
        assert saved[4] == b"archived upstream response" and saved[5] == "shadow-index-v1"
        assert db.execute("SELECT COUNT(*) FROM shadow_comparisons").fetchone()[0] == 4
    assert_unchanged(originals)


@pytest.mark.parametrize("primary_error,shadow_error,expected", [
    (None, TimeoutError("secret-token"), "SHADOW_FAILED"),
    (ConnectionError("secret-token"), None, "MATCH"),
])
def test_each_source_failure_is_independent_and_secret_free(tmp_path, primary_error, shadow_error, expected):
    runner, evidence, originals, calls = fixture(tmp_path, primary_error=primary_error, shadow_error=shadow_error)
    result = runner.run(request(), shadow_provider_id="shadow", probe_primary=True)
    assert result["status"] == expected
    with sqlite3.connect(evidence) as db:
        attempts = db.execute("SELECT provider_id,error_class FROM provider_attempts ORDER BY provider_id").fetchall()
        assert len(attempts) == 2
        assert "secret-token" not in repr(db.execute("SELECT * FROM shadow_runs").fetchall())
        assert any(item[1] in {"TIMEOUT", "NETWORK"} for item in attempts)
    assert_unchanged(originals)


def test_missing_lag_revision_and_jump_are_reported(tmp_path):
    rows = [("20261110", 12055.89), ("20261111", 12056.68), ("20261112", None)]
    runner, _, originals, _ = fixture(tmp_path, rows)
    result = runner.run(request(), shadow_provider_id="shadow")
    assert result["status"] == "DIFFERENT"
    assert result["missing_shadow_dates"] == ["20261113"]
    assert result["invalid_dates"] == ["20261112"]
    assert result["historical_revisions"] == ["20261111"]
    assert result["lag_days"] > 0 and result["jump_dates"]
    assert_unchanged(originals)


@pytest.mark.parametrize("change,reason", [
    ({"symbol": "H00821"}, "SYMBOL_UNCONFIRMED"),
    ({"verified": False}, "SYMBOL_UNCONFIRMED"),
    ({"return_type": "price"}, "BASIS_CONFLICT"),
    ({"upstream": "Unlisted"}, "UPSTREAM_CONFLICT"),
])
def test_identity_or_basis_failures_are_incomparable(tmp_path, change, reason):
    runner, _, originals, _ = fixture(tmp_path, **change)
    result = runner.run(request(), shadow_provider_id="shadow")
    assert result["status"] == "INCOMPARABLE" and result["reason_code"] == reason
    assert result["max_absolute_difference"] is None
    assert_unchanged(originals)


def test_schema_change_and_timeout_have_distinct_categories_without_auth_retry(tmp_path):
    assert classify_provider_error(TimeoutError()) == "TIMEOUT"
    assert classify_provider_error(PermissionError()) == "AUTH"
    assert classify_provider_error(KeyError("closeValue")) == "SCHEMA_CHANGED"
    assert classify_provider_error(FileNotFoundError("archive missing")) == "CONFIG"
    runner, evidence, originals, calls = fixture(tmp_path, shadow_error=KeyError("closeValue"))
    result = runner.run(request(), shadow_provider_id="shadow", max_retries=2)
    assert result["status"] == "SHADOW_FAILED" and result["reason_code"] == "SCHEMA_CHANGED"
    assert calls == [("shadow", "H00922")]
    assert_unchanged(originals)


def test_repeated_task_is_idempotent_and_quality_counts_attempts(tmp_path):
    runner, evidence, originals, calls = fixture(tmp_path)
    first = runner.run(request(), shadow_provider_id="shadow", task_id="same-task")
    second = runner.run(request(), shadow_provider_id="shadow", task_id="same-task")
    assert first == second
    assert calls == [("shadow", "H00922")]
    with sqlite3.connect(evidence) as db:
        assert db.execute("SELECT COUNT(*) FROM shadow_runs").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM provider_attempts").fetchone()[0] == 1
    assert_unchanged(originals)


def test_evidence_path_cannot_be_baseline_or_published_artifact(tmp_path):
    runner, _, originals, _ = fixture(tmp_path)
    with pytest.raises(ValueError):
        ShadowRunner(runner.providers, runner.policy, runner.baseline_path, runner.baseline_path)
    assert_unchanged(originals)


def test_archived_akshare_fixture_checks_identity_basis_and_raw_hash(tmp_path):
    raw = json.dumps([{"日期": "2026-11-12T00:00:00.000", "指数代码": "H00922",
                       "指数英文全称": "CSI Dividend Total Return Index", "收盘": 11975.11}],
                     ensure_ascii=False).encode("utf-8")
    source = tmp_path / "source.bin"
    source.write_bytes(raw)
    expected_hash = hashlib.sha256(raw).hexdigest()
    adapter = ArchivedAkshareIndexAdapter(source, expected_hash)
    result = adapter(request(), "H00922")
    assert result.raw_bytes == raw and result.rows[0]["closeValue"] == 11975.11
    assert result.request["return_type"] == "total_return"
    with pytest.raises(ValueError, match="hash"):
        ArchivedAkshareIndexAdapter(source, "0" * 64)(request(), "H00922")
    source.write_bytes(raw.replace(b"H00922", b"H00821"))
    with pytest.raises(ValueError, match="identity"):
        ArchivedAkshareIndexAdapter(source, hashlib.sha256(source.read_bytes()).hexdigest())(request(), "H00922")


def test_task_id_reuse_for_different_range_is_rejected(tmp_path):
    runner, _, originals, _ = fixture(tmp_path)
    runner.run(request(), shadow_provider_id="shadow", task_id="same-task")
    with pytest.raises(ValueError, match="task ID"):
        runner.run(replace(request(), end_date="20261112"), shadow_provider_id="shadow", task_id="same-task")
    assert_unchanged(originals)


def test_existing_non_shadow_database_cannot_be_used_for_evidence(tmp_path):
    runner, _, originals, _ = fixture(tmp_path)
    another = tmp_path / "other.db"
    with sqlite3.connect(another) as db:
        db.execute("CREATE TABLE important_records(value TEXT)")
    digest = hashlib.sha256(another.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="shadow evidence"):
        ShadowRunner(runner.providers, runner.policy, runner.baseline_path, another)
    assert hashlib.sha256(another.read_bytes()).hexdigest() == digest
    assert_unchanged(originals)


def test_quality_report_tracks_provider_success_rate_and_latency(tmp_path):
    runner, _, _, _ = fixture(tmp_path, primary_error=ConnectionError("offline"))
    runner.run(request(), shadow_provider_id="shadow", probe_primary=True)
    quality = {row["provider_id"]: row for row in runner.quality_report()}
    assert quality["primary"]["success_rate"] == 0
    assert quality["shadow"]["success_rate"] == 1
    assert quality["shadow"]["mean_duration_ms"] >= 0
    assert quality["shadow"]["latest_data_date"] == "20261113"


def test_dataset_rule_can_be_overridden_per_instrument(tmp_path):
    runner, _, _, _ = fixture(tmp_path)
    rules = [SourceRule("index_daily_close", None, "shadow", "SHADOW", 50, True, "all indexes"),
             *runner.policy.rules]
    policy = SourceSelectionPolicy(runner.providers, rules)
    selection = policy.select(request(), role="SHADOW")
    assert len(selection) == 1 and selection[0].reason == "instrument rule priority 20; role SHADOW"


def test_unknown_basis_and_weekend_candidate_are_not_declared_matches(tmp_path):
    runner, _, _, _ = fixture(tmp_path)
    rule = next(x for x in runner.policy.rules if x.role == "SHADOW")
    runner.policy = SourceSelectionPolicy(runner.providers, [replace(rule, basis_evidence=None)])
    result = runner.run(request(), shadow_provider_id="shadow")
    assert result["status"] == "INCOMPARABLE" and result["reason_code"] == "BASIS_UNCONFIRMED"

    other = tmp_path / "weekend"
    other.mkdir()
    runner, _, _, _ = fixture(other, shadow_rows=BASE + [("20261114", 12016.0)])
    result = runner.run(replace(request(), end_date="20261114"), shadow_provider_id="shadow")
    assert result["status"] == "INCOMPARABLE" and result["reason_code"] == "CALENDAR_CONFLICT"


def test_offline_entry_uses_explicit_policy_and_archived_response(tmp_path):
    runner, _, originals, _ = fixture(tmp_path)
    raw = json.dumps([{"日期": f"{day[:4]}-{day[4:6]}-{day[6:]}T00:00:00",
                       "指数代码": "H00922", "指数英文全称": "CSI Dividend Total Return Index",
                       "收盘": value} for day, value in BASE], ensure_ascii=False).encode()
    archive = tmp_path / "archived.bin"
    archive.write_bytes(raw)
    policy = tmp_path / "routes.json"
    policy.write_text(json.dumps({"routes": [dict(
        dataset_id="index_daily_close", instrument_id="INDEX:CSI:H00922",
        provider_id="archived_akshare_csi", role="SHADOW", priority=20,
        symbol_verified=True, mapping_evidence="archived raw and CSI identity",
        expected_symbol="H00922", expected_upstream="CSI", expected_return_type="total_return",
        expected_adjustment="none", expected_unit="INDEX_POINT", expected_currency="CNY",
        expected_calendar="MAINLAND", basis_evidence="CSI total-return fact sheet")]}), encoding="utf-8")
    result = run_offline_shadow(baseline_path=runner.baseline_path, evidence_path=tmp_path / "shadow-offline.db",
                                policy_path=policy, archive_path=archive,
                                archive_sha256=hashlib.sha256(raw).hexdigest(),
                                instrument_id="INDEX:CSI:H00922", provider_symbol="H00922",
                                start_date="20261110", end_date="20261113")
    assert result["status"] == "MATCH" and result["common_dates"] == 4
    assert_unchanged(originals)


def test_only_transient_failures_retry_with_bounded_attempts(tmp_path):
    runner, evidence, originals, calls = fixture(tmp_path, shadow_error=TimeoutError("private-secret"))
    result = runner.run(request(), shadow_provider_id="shadow", max_retries=2)
    assert result["status"] == "SHADOW_FAILED" and result["reason_code"] == "TIMEOUT"
    assert len(calls) == 3
    with sqlite3.connect(evidence) as db:
        assert db.execute("SELECT COUNT(*) FROM provider_attempts").fetchone()[0] == 3
    assert_unchanged(originals)


@pytest.mark.parametrize("error,category", [(PermissionError("private-secret"), "AUTH"),
                                            (ValueError("candidate instrument identity mismatch"), "IDENTITY_CONFLICT"),
                                            (ValueError("candidate return basis mismatch"), "BASIS_CONFLICT")])
def test_auth_identity_and_basis_errors_do_not_retry(tmp_path, error, category):
    runner, evidence, originals, calls = fixture(tmp_path, shadow_error=error)
    result = runner.run(request(), shadow_provider_id="shadow", max_retries=2)
    assert result["reason_code"] == category and len(calls) == 1
    with sqlite3.connect(evidence) as db:
        assert db.execute("SELECT error_class FROM provider_attempts").fetchone()[0] == category
    assert_unchanged(originals)


def test_rate_limit_is_distinct_from_authentication_error():
    import requests

    class HttpFailure(Exception):
        def __init__(self, status_code):
            self.status_code = status_code

    assert classify_provider_error(HttpFailure(429)) == "RATE_LIMIT"
    assert classify_provider_error(HttpFailure(401)) == "AUTH"
    assert classify_provider_error(json.JSONDecodeError("bad JSON", "{", 0)) == "SCHEMA_CHANGED"
    assert classify_provider_error(requests.exceptions.Timeout("timed out")) == "TIMEOUT"
    assert classify_provider_error(requests.exceptions.ConnectionError("offline")) == "NETWORK"


def test_quality_counts_logical_requests_not_transient_retry_attempts(tmp_path):
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("temporarily unavailable")

    runner, _, _, _ = fixture(tmp_path, shadow_error=flaky)
    assert runner.run(request(), shadow_provider_id="shadow", max_retries=1)["status"] == "MATCH"
    quality = runner.quality_report()[0]
    assert quality["requests"] == 1
    assert quality["attempts"] == 2
    assert quality["success_rate"] == 1
    assert quality["error_counts"] == {"TIMEOUT": 1}
