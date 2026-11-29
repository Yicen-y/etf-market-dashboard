import hashlib
import json
import sqlite3

import pytest

from scripts.evidence_archive import inventory, migrate_paths
from scripts.evidence_paths import evidence_path, evidence_matches
from scripts.index_verification import expected_identity, gate_index_candidates, migrate
from scripts.storage import init_reliability_schema, publish_snapshot
from scripts.windows_local_release import prepare, inspect


def evidence_fixture(root):
    root.mkdir()
    database = root / 'etf_market.db'
    init_reliability_schema(database)
    original = root / 'verification' / 'raw' / 'official.json'
    original.parent.mkdir(parents=True)
    original.write_bytes(b'official reference body')
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    with sqlite3.connect(database) as db:
        migrate(db)
        db.execute("INSERT INTO index_verification_runs VALUES ('run','verify','now','{}','COMPLETED',NULL)")
        db.execute('INSERT INTO index_reference_batches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('batch','run','H00300','CSI official HTTP','CSI','{}','now',digest,str(original),
                    json.dumps({'observed': expected_identity('H00300')}),'20260105','20260105','FETCHED'))
        db.execute("INSERT INTO index_reference_observations VALUES ('batch','20260105',0,100,NULL)")
    etf = {'snapshot_id': 'old', 'records': [], 'flatRecords': []}
    index = {'snapshot_id': 'old', 'records': [], 'flatRecords': []}
    publish_snapshot(root, 'old', etf, index)
    return original, digest


def test_legacy_paths_follow_moved_root_even_when_original_exists(tmp_path):
    root = tmp_path / 'original'
    original, digest = evidence_fixture(root)
    backup = tmp_path / 'backup'
    sealed = prepare(root, backup)
    assert sealed['evidence_included']
    assert 'verification/raw/official.json' in sealed['files']
    assert inventory(backup, backup / 'etf_market.db')['verification/raw/official.json'] == digest
    # An unchanged file at the old path must never hide corruption in the restored copy.
    (backup / 'verification/raw/official.json').write_bytes(b'corrupted restored copy')
    assert original.exists()
    assert not evidence_matches(backup, str(original), digest)
    with pytest.raises(ValueError, match='hash mismatch'):
        inspect(backup)


def test_migration_and_backup_reverify_without_original_directory(tmp_path):
    root = tmp_path / 'original'
    original, digest = evidence_fixture(root)
    migrated = migrate_paths(root)
    assert migrated['path_groups_changed'] == 1
    assert migrated['database_backup']
    assert migrate_paths(root)['path_groups_changed'] == 0
    backup = tmp_path / 'backup'
    prepare(root, backup)
    root.rename(tmp_path / 'unavailable-original')
    candidate = {'indexCode': 'H00300', 'tradeDate': '20260105', 'closeValue': 100}
    assert gate_index_candidates(backup / 'etf_market.db', [candidate]) == []
    assert evidence_matches(backup, 'verification/raw/official.json', digest)
    assert inspect(backup)['evidence_included']


@pytest.mark.parametrize('legacy', [
    r'C:\old\data\verification\raw\official.json',
    '/mnt/d/old/data/verification/raw/official.json',
])
def test_cross_platform_archive_suffix(tmp_path, legacy):
    assert evidence_path(tmp_path, legacy) == tmp_path / 'verification/raw/official.json'


@pytest.mark.parametrize('path', ['../outside.json', 'verification/../../outside.json', r'C:\outside.json'])
def test_evidence_cannot_escape_current_root(tmp_path, path):
    with pytest.raises(ValueError):
        evidence_path(tmp_path, path)
