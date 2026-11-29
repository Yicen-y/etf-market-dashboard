"""C1 release invariants, exercised only against disposable data roots."""
import sqlite3
import json
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time

import pytest

from scripts.snapshot import read_dataset, read_manifest
from scripts.storage import (activate_snapshot, init_reliability_schema, publish_snapshot,
                             market_fingerprint, record_release_manifest, recover_prepared_release,
                             upsert_market_records_atomic)


def payload(snapshot_id, value):
    return {"snapshot_id": snapshot_id, "records": [{"tradeDate": "20260105"}],
            "flatRecords": [{"tradeDate": "20260105", "productCode": "510330", "closePrice": value}]}


def index_payload(snapshot_id, value):
    return {"snapshot_id": snapshot_id, "records": [{"tradeDate": "20260105"}],
            "flatRecords": [{"tradeDate": "20260105", "indexCode": "H00300", "closeValue": value}]}


def fixture(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / ".c1-isolated").write_text("test", encoding="utf-8")
    database = root / "market.db"
    init_reliability_schema(database)
    old = publish_snapshot(root, "old", payload("old", 1), index_payload("old", 100))
    upsert_market_records_atomic(database, payload("old", 1)["flatRecords"],
                                 index_payload("old", 100)["flatRecords"], "old")
    return root, database, old


def test_prepared_without_quality_evidence_never_auto_activates(tmp_path):
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200), activate=False)
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    result = recover_prepared_release(root, database)
    assert result["state"] == "BLOCKED"
    assert "quality" in result["reason"].lower()
    assert read_manifest(root)["snapshot_id"] == "old"


def test_pointer_already_switched_does_not_hide_database_mismatch(tmp_path):
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200))
    record_release_manifest(database, {**new, "status": "prepared"})
    result = recover_prepared_release(root, database)
    assert result["state"] == "BLOCKED"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status FROM release_manifest WHERE snapshot_id='new'").fetchone()[0] != "published"


def test_active_snapshot_rejects_extra_sqlite_market_row(tmp_path):
    from scripts.storage import inspect_release
    root, database, _ = fixture(tmp_path)
    assert inspect_release(root, database)["state"] == "CONSISTENT"
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO index_prices(trade_date,index_code,close_value,updated_at) "
                   "VALUES ('20260106','H00300',101,'test')")
    report = inspect_release(root, database)
    assert report["state"] == "BLOCKED"
    assert "differ" in report["reason"]


def test_health_rechecks_sqlite_even_when_snapshot_id_is_unchanged(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    init_reliability_schema(database)
    index = {**index_payload("old", 100),
             "strategyMetrics": {"core": [{"tradeDate": "20260105"}]}}
    publish_snapshot(root, "old", payload("old", 1), index)
    upsert_market_records_atomic(database, payload("old", 1)["flatRecords"],
                                 index["flatRecords"], "old")
    monkeypatch.setattr(server, "DATA_ROOT", root)
    monkeypatch.setattr(server, "DATABASE_PATH", database)
    client = TestClient(server.app)
    assert client.get("/api/ready").status_code == 200
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO index_prices(trade_date,index_code,close_value,updated_at) "
                   "VALUES ('20260106','H00300',101,'test')")
    assert client.get("/api/ready").status_code == 503


def test_precommit_rejects_snapshot_that_would_omit_sqlite_history(tmp_path):
    from scripts.storage import assert_market_commit_matches_snapshot
    root, database, _ = fixture(tmp_path)
    with pytest.raises(ValueError, match="candidate snapshot"):
        assert_market_commit_matches_snapshot(
            database, payload("new", 1), {**index_payload("new", 100), "flatRecords": []},
            etf_incoming=[], index_incoming=[], delete_index_keys=[])
    assert read_manifest(root)["snapshot_id"] == "old"


def test_precommit_accepts_matching_upserts_and_explicit_deletions(tmp_path):
    from scripts.storage import assert_market_commit_matches_snapshot
    _, database, _ = fixture(tmp_path)
    assert_market_commit_matches_snapshot(
        database, payload("new", 2), {**index_payload("new", 100), "flatRecords": []},
        etf_incoming=payload("new", 2)["flatRecords"], index_incoming=[],
        delete_index_keys=[("20260105", "H00300")])


def test_precommit_models_index_upsert_after_deletion(tmp_path):
    from scripts.storage import assert_market_commit_matches_snapshot
    _, database, _ = fixture(tmp_path)
    assert_market_commit_matches_snapshot(
        database, payload("new", 1), index_payload("new", 200),
        etf_incoming=[], index_incoming=index_payload("new", 200)["flatRecords"],
        delete_index_keys=[("20260105", "H00300")])


def test_activation_rejects_stale_expected_parent(tmp_path):
    root, _, _ = fixture(tmp_path)
    stale = publish_snapshot(root, "stale", payload("stale", 2), index_payload("stale", 200),
                             activate=False, expected_previous_snapshot_id="old")
    publish_snapshot(root, "other", payload("other", 3), index_payload("other", 300))
    with pytest.raises(ValueError, match="version"):
        activate_snapshot(root, stale)
    assert read_manifest(root)["snapshot_id"] == "other"
    assert read_dataset(root, read_manifest(root), "index")["flatRecords"][0]["closeValue"] == 300


def test_activation_rejects_missing_staged_manifest(tmp_path):
    root, _, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old")
    (root / "releases" / "new" / "manifest.json").unlink()
    with pytest.raises(ValueError, match="staged manifest"):
        activate_snapshot(root, new)
    assert read_manifest(root)["snapshot_id"] == "old"


def test_release_row_tracks_staged_committed_and_completed_state(tmp_path):
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, fetch_batch_id="candidate-1", publication_id="stable-1",
                           expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS", "index_gate": "PASS", "etf_gate": "PASS"})
    record_release_manifest(database, {**new, "status": "staged"})
    with sqlite3.connect(database) as db:
        row = db.execute("""SELECT status,publication_id,candidate_batch_id,previous_snapshot_id,
            quality_gate_result,staged_at,db_committed_at FROM release_manifest WHERE snapshot_id='new'""").fetchone()
    assert row[:5] == ("staged", "stable-1", "candidate-1", "old", "PASS")
    assert row[5] and row[6] is None
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    activate_snapshot(root, new)
    record_release_manifest(database, new)
    with sqlite3.connect(database) as db:
        row = db.execute("""SELECT status,staged_at,db_committed_at,manifest_activated_at,
            manifest_sha256 FROM release_manifest WHERE snapshot_id='new'""").fetchone()
    assert row[0] == "published" and all(row[1:])


def test_published_release_audit_cannot_regress_to_prepared(tmp_path):
    root, database, _ = fixture(tmp_path)
    published = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                                 quality_gate_report={"status": "PASS"})
    record_release_manifest(database, published)
    with pytest.raises(ValueError, match="transition"):
        record_release_manifest(database, {**published, "status": "prepared"})
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status FROM release_manifest WHERE snapshot_id='new'").fetchone()[0] == "published"


def test_failure_records_stage_without_leaking_error_message(tmp_path):
    from scripts.storage import record_release_failure
    root, database, _ = fixture(tmp_path)
    record_release_failure(database, {"snapshot_id": "attempt-1", "created_at": "now",
                                      "publication_id": "stable-1", "fetch_batch_id": "candidate-1"},
                           stage="STAGING", error=RuntimeError("private token text"))
    with sqlite3.connect(database) as db:
        row = db.execute("""SELECT status,failure_stage,failure_type FROM release_manifest
            WHERE snapshot_id='attempt-1'""").fetchone()
    assert row == ("failed", "STAGING", "RuntimeError")
    assert b"private token text" not in database.read_bytes()


def test_recovery_refuses_mutated_staged_manifest_even_with_matching_prices(tmp_path):
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS"})
    record_release_manifest(database, {**new, "status": "prepared"})
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    staged = root / "releases" / "new" / "manifest.json"
    edited = json.loads(staged.read_text(encoding="utf-8"))
    edited["publication_id"] = "changed-after-commit"
    staged.write_text(json.dumps(edited), encoding="utf-8")
    result = recover_prepared_release(root, database)
    assert result["state"] == "BLOCKED"
    assert read_manifest(root)["snapshot_id"] == "old"


def test_recovery_refuses_a_different_current_parent(tmp_path):
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS"})
    record_release_manifest(database, {**new, "status": "prepared"})
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    publish_snapshot(root, "other", payload("other", 3), index_payload("other", 300))
    assert recover_prepared_release(root, database)["state"] == "BLOCKED"
    assert read_manifest(root)["snapshot_id"] == "other"


def test_market_publication_id_is_stable_for_same_prices_and_parent():
    from scripts.update_data import market_publication_id
    etf = [{"productCode": "510330", "tradeDate": "20260105", "closePrice": 1.2}]
    index = [{"indexCode": "H00300", "tradeDate": "20260105", "closeValue": 100.0}]
    first = market_publication_id("old", etf, index)
    assert first == market_publication_id("old", list(reversed(etf)), list(reversed(index)))
    assert first != market_publication_id("newer", etf, index)
    assert first != market_publication_id("old", etf, [{**index[0], "closeValue": 101.0}])


def test_failed_precommit_attempt_allows_same_publication_id_retry(tmp_path):
    from scripts.storage import record_release_failure
    root, database, _ = fixture(tmp_path)
    record_release_failure(database, {"snapshot_id": "failed-1", "publication_id": "stable-1",
                                      "fetch_batch_id": "batch-1"},
                           stage="DB_COMMIT", error=RuntimeError("offline"))
    retry = publish_snapshot(root, "retry-2", payload("retry-2", 2), index_payload("retry-2", 200),
                             activate=False, publication_id="stable-1", fetch_batch_id="batch-2",
                             expected_previous_snapshot_id="old", quality_gate_report={"status": "PASS"})
    record_release_manifest(database, {**retry, "status": "staged"})
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status FROM release_manifest WHERE snapshot_id='retry-2'").fetchone()[0] == "staged"


def test_startup_marks_uncommitted_stage_aborted_without_touching_prices(tmp_path):
    root, database, _ = fixture(tmp_path)
    before = market_fingerprint(database)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           prepublish_fingerprint=before,
                           quality_gate_report={"status": "PASS"})
    record_release_manifest(database, {**new, "status": "staged"})
    result = recover_prepared_release(root, database)
    assert result["state"] == "ABORTED"
    assert read_manifest(root)["snapshot_id"] == "old"
    assert market_fingerprint(database) == before
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status,recovery_action FROM release_manifest WHERE snapshot_id='new'").fetchone() == ("failed", "PRECOMMIT_ABORT")


def test_concurrent_activation_cannot_overwrite_newer_pointer(tmp_path, monkeypatch):
    from scripts import storage
    root, _, _ = fixture(tmp_path)
    first = publish_snapshot(root, "first", payload("first", 2), index_payload("first", 200),
                             activate=False, expected_previous_snapshot_id="old")
    second = publish_snapshot(root, "second", payload("second", 3), index_payload("second", 300),
                              activate=False, expected_previous_snapshot_id="old")
    original = storage._replace_with_reader_retry
    def slow_swap(source, target):
        time.sleep(0.12)
        return original(source, target)
    monkeypatch.setattr(storage, "_replace_with_reader_retry", slow_swap)
    def activate(manifest):
        try:
            storage.activate_snapshot(root, manifest)
            return "activated"
        except ValueError:
            return "version_conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(activate, (first, second)))
    assert sorted(results) == ["activated", "version_conflict"]
    assert read_manifest(root)["snapshot_id"] in {"first", "second"}


def test_forced_process_termination_after_sqlite_commit_recovers_once(tmp_path):
    root, database, _ = fixture(tmp_path)
    child = r'''
import os, sys
from pathlib import Path
from scripts.storage import publish_snapshot, record_release_manifest, commit_market_release
root = Path(sys.argv[1])
etf = {"snapshot_id":"new","records":[{"tradeDate":"20260105"}],
       "flatRecords":[{"tradeDate":"20260105","productCode":"510330","closePrice":2.0}]}
index = {"snapshot_id":"new","records":[{"tradeDate":"20260105"}],
         "flatRecords":[{"tradeDate":"20260105","indexCode":"H00300","closeValue":200.0}]}
manifest = publish_snapshot(root,"new",etf,index,activate=False,fetch_batch_id="kill-batch",
    expected_previous_snapshot_id="old",publication_id="kill-publication",
    quality_gate_report={"status":"PASS","index_gate":"PASS","etf_gate":"PASS"})
record_release_manifest(root / "market.db", {**manifest,"status":"staged"})
commit_market_release(root / "market.db",raw_rows=[],quality_rows=[],etf_rows=etf["flatRecords"],
    index_rows=index["flatRecords"],updated_at="now",etf_sources={},index_sources={},
    delete_index_keys=[],canonical_rows=[],canonical_delete_keys=[],manifest=manifest)
os._exit(23)
'''
    result = subprocess.run([sys.executable, "-c", child, str(root)], cwd=str(Path(__file__).resolve().parents[1]),
                            capture_output=True, text=True)
    assert result.returncode == 23, result.stderr
    assert read_manifest(root)["snapshot_id"] == "old"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT close_value FROM index_prices WHERE index_code='H00300'").fetchone()[0] == 200
        assert db.execute("SELECT status FROM release_manifest WHERE snapshot_id='new'").fetchone()[0] == "prepared"
    assert recover_prepared_release(root, database)["state"] == "RECOVERED"
    assert read_manifest(root)["snapshot_id"] == "new"
    assert recover_prepared_release(root, database)["state"] == "NO_PENDING"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM release_manifest WHERE snapshot_id='new'").fetchone()[0] == 1


def test_recovery_failure_can_be_retried_without_duplicate_release(tmp_path, monkeypatch):
    from scripts import storage
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS"})
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    original = storage._replace_with_reader_retry
    monkeypatch.setattr(storage, "_replace_with_reader_retry", lambda *_: (_ for _ in ()).throw(OSError("temporary lock")))
    assert recover_prepared_release(root, database)["state"] == "BLOCKED"
    assert read_manifest(root)["snapshot_id"] == "old"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status,recovery_action FROM release_manifest WHERE snapshot_id='new'").fetchone() == ("prepared", "BLOCKED")
    monkeypatch.setattr(storage, "_replace_with_reader_retry", original)
    assert recover_prepared_release(root, database)["state"] == "RECOVERED"
    assert read_manifest(root)["snapshot_id"] == "new"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT recovery_action FROM release_manifest WHERE snapshot_id='new'").fetchone()[0] == "ACTIVATED"


def test_read_only_diagnostic_identifies_prepared_release(tmp_path):
    from scripts.storage import inspect_release
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS"})
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    pointer = (root / "current_manifest.json").read_bytes()
    report = inspect_release(root, database)
    assert report["state"] == "RECOVERY_REQUIRED"
    assert report["active_snapshot_id"] == "old"
    assert report["pending_snapshot_ids"] == ["new"]
    assert "recover" in report["recommendation"].lower()
    assert (root / "current_manifest.json").read_bytes() == pointer


def test_read_only_diagnostic_detects_corrupt_or_missing_active_files(tmp_path):
    from scripts.storage import inspect_release
    root, database, old = fixture(tmp_path)
    assert inspect_release(root, database)["state"] == "CONSISTENT"
    (root / old["files"]["index"]).unlink()
    report = inspect_release(root, database)
    assert report["state"] == "BLOCKED"
    assert report["active_snapshot_id"] == "old"


def test_read_only_diagnostic_detects_untracked_database_advance(tmp_path):
    from scripts.storage import inspect_release
    root, database, _ = fixture(tmp_path)
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    report = inspect_release(root, database)
    assert report["state"] == "BLOCKED"
    assert report["active_snapshot_id"] == "old"


def test_diagnostic_cli_defaults_to_read_only_and_supports_explicit_recovery(tmp_path, capsys):
    from scripts.release_diagnostics import main
    root, database, _ = fixture(tmp_path)
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS"})
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    assert main(["--data-root", str(root), "--database", str(database)]) == 2
    assert json.loads(capsys.readouterr().out)["state"] == "RECOVERY_REQUIRED"
    assert read_manifest(root)["snapshot_id"] == "old"
    assert main(["--data-root", str(root), "--database", str(database), "--recover"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "CONSISTENT" and result["recovery"]["state"] == "RECOVERED"
    assert read_manifest(root)["snapshot_id"] == "new"


def test_market_reader_version_guard_rejects_prepared_or_changed_pointer(tmp_path):
    from scripts.storage import assert_market_read_version
    root, database, _ = fixture(tmp_path)
    assert_market_read_version(root, database, "old")
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, expected_previous_snapshot_id="old",
                           quality_gate_report={"status": "PASS"})
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    with pytest.raises(ValueError, match="pending"):
        assert_market_read_version(root, database, "old")
    assert recover_prepared_release(root, database)["state"] == "RECOVERED"
    with pytest.raises(ValueError, match="version"):
        assert_market_read_version(root, database, "old")
    assert_market_read_version(root, database, "new")


def test_http_market_reader_rejects_a_commit_that_happens_during_response(tmp_path):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from scripts.release_read_guard import guard_market_read
    root, database, _ = fixture(tmp_path)
    app = FastAPI()
    @app.middleware("http")
    async def guard(request: Request, call_next):
        return await guard_market_read(request, call_next, root, database)
    @app.get("/api/data-center")
    def mixed_reader():
        new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                               activate=False, expected_previous_snapshot_id="old",
                               quality_gate_report={"status": "PASS"})
        upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                     index_payload("new", 200)["flatRecords"], "new")
        record_release_manifest(database, {**new, "status": "prepared"})
        return {"mixed": True}
    @app.get("/api/snapshot")
    def snapshot_route():
        return {"snapshot_id": read_manifest(root)["snapshot_id"]}
    client = TestClient(app)
    assert client.get("/api/data-center").status_code == 503
    assert client.get("/api/snapshot").json()["snapshot_id"] == "old"


def test_startup_recovery_migrates_legacy_release_audit_columns(tmp_path):
    from scripts.storage import init_database, RELIABILITY_SCHEMA
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    init_database(database)
    with sqlite3.connect(database) as db:
        db.executescript(RELIABILITY_SCHEMA)
    publish_snapshot(root, "old", payload("old", 1), index_payload("old", 100))
    assert recover_prepared_release(root, database)["state"] == "NO_PENDING"
    with sqlite3.connect(database) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(release_manifest)")}
    assert {"publication_id", "manifest_sha256", "recovery_action"} <= columns


def test_read_only_diagnostic_accepts_relative_paths(tmp_path, monkeypatch):
    from scripts.storage import inspect_release
    root, database, _ = fixture(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert inspect_release(Path("data"), Path("data/market.db"))["state"] == "CONSISTENT"


def test_formal_update_refuses_untracked_market_mismatch_before_fetch(tmp_path, monkeypatch):
    from scripts import update_data
    root, database, _ = fixture(tmp_path)
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    monkeypatch.setattr(update_data, "DATA_PATH", root / "etf_prices.json")
    monkeypatch.setattr(update_data, "DATABASE_PATH", database)
    monkeypatch.setattr(update_data, "read_records", lambda *_: (_ for _ in ()).throw(AssertionError("fetch began")))
    with pytest.raises(RuntimeError, match="inconsistent"):
        update_data.update_dataset()
    assert read_manifest(root)["snapshot_id"] == "old"


def test_formal_recovery_rechecks_existing_index_reference_gate(tmp_path):
    from scripts.index_verification import expected_identity, migrate
    root, database, _ = fixture(tmp_path)
    report = {"status": "PASS", "scope": "FORMAL", "index_gate": "PASS", "etf_gate": "PASS",
              "reference_verification_required": True, "candidate_batch_id": "batch-1"}
    new = publish_snapshot(root, "new", payload("new", 2), index_payload("new", 200),
                           activate=False, fetch_batch_id="batch-1",
                           expected_previous_snapshot_id="old", quality_gate_report=report)
    upsert_market_records_atomic(database, payload("new", 2)["flatRecords"],
                                 index_payload("new", 200)["flatRecords"], "new")
    record_release_manifest(database, {**new, "status": "prepared"})
    blocked = recover_prepared_release(root, database)
    assert blocked["state"] == "BLOCKED"
    assert read_manifest(root)["snapshot_id"] == "old"
    raw = root / "reference.raw"
    raw.write_bytes(b"official CSI reference")
    with sqlite3.connect(database) as db:
        migrate(db)
        db.execute("INSERT INTO index_verification_runs VALUES ('run','verify','now','{}','COMPLETED',NULL)")
        db.execute("INSERT INTO index_reference_batches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   ("official", "run", "H00300", "CSI official HTTP", "CSI", "{}", "now",
                    hashlib.sha256(raw.read_bytes()).hexdigest(), str(raw),
                    json.dumps({"observed": expected_identity("H00300")}),
                    "20260105", "20260105", "FETCHED"))
        db.execute("INSERT INTO index_reference_observations VALUES (?,?,?,?,?)",
                   ("official", "20260105", 0, 200.0, None))
    assert recover_prepared_release(root, database)["state"] == "RECOVERED"
    assert read_manifest(root)["snapshot_id"] == "new"


@pytest.mark.parametrize('route', ['/api/industry-rotation/catalog', '/api/industry-rotation/prism', '/api/anchor/metrics'])
@pytest.mark.parametrize('timing', ['before', 'during'])
def test_topic_reads_reject_prepared_publication(tmp_path, route, timing):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from scripts.release_read_guard import guard_market_read
    root, database, _ = fixture(tmp_path)
    app = FastAPI()
    def commit():
        new = publish_snapshot(root, 'new', payload('new', 2), index_payload('new', 200),
                               activate=False, expected_previous_snapshot_id='old',
                               quality_gate_report={'status': 'PASS'})
        upsert_market_records_atomic(database, payload('new', 2)['flatRecords'],
                                     index_payload('new', 200)['flatRecords'], 'new')
        record_release_manifest(database, {**new, 'status': 'prepared'})
    @app.middleware('http')
    async def guard(request: Request, call_next):
        return await guard_market_read(request, call_next, root, database)
    @app.get(route)
    def reader():
        if timing == 'during':
            commit()
        return {'value': 200}
    client = TestClient(app)
    assert client.get(route + '?snapshot_id=obsolete').status_code == 409
    if timing == 'before':
        commit()
    assert client.get(route).status_code == 503
    assert read_manifest(root)['snapshot_id'] == 'old'
