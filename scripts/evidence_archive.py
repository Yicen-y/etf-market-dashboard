"""Inventory and relocate the files used by index reference verification."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from .backup_db import backup_database
from .evidence_paths import evidence_path, relative_evidence_path


REFERENCE_COLUMNS = (
    ('index_reference_batches', 'raw_path', 'raw_sha256'),
    ('index_route_approvals', 'akshare_path', 'akshare_sha256'),
)


def inventory(data_root: Path, database: Path) -> dict[str, str]:
    """Require every referenced original and validate its recorded hash."""
    files = {}

    def include(stored, digest=None):
        path = evidence_path(data_root, stored)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest is not None and actual != digest:
            raise ValueError(f'evidence hash mismatch: {stored}')
        files[relative_evidence_path(data_root, path)] = actual

    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, column, digest_column in REFERENCE_COLUMNS:
            if table not in tables:
                continue
            where = " WHERE status='FETCHED'" if table == 'index_reference_batches' else ''
            for stored, digest in db.execute(f'SELECT {column},{digest_column} FROM {table}{where}'):
                if not stored or not digest:
                    raise ValueError(f'evidence reference incomplete: {table}')
                include(stored, digest)
    for name in ('verification/identity/identity-evidence.json', 'verification/mainland_calendar.json'):
        path = data_root / name
        if not path.exists():
            continue
        include(name)
        payload = json.loads(path.read_text(encoding='utf-8'))
        entries = payload.get('indexes', {}).values() if 'indexes' in payload else [payload]
        for item in entries:
            stored = item.get('path') or item.get('raw_path')
            if stored:
                include(stored, item['sha256'] if 'sha256' in item else item['raw_sha256'])
    for directory in ('verification', 'raw', 'source_events'):
        for path in (data_root / directory).rglob('*'):
            if path.is_file():
                name = relative_evidence_path(data_root, path)
                if name not in files:
                    include(name)
    return files


def migrate_paths(data_root: Path) -> dict:
    """Validate first, back up SQLite, then replace machine paths with relative paths."""
    data_root = data_root.resolve()
    database = data_root / 'etf_market.db'
    files = inventory(data_root, database)
    changes = []
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, column, _ in REFERENCE_COLUMNS:
            if table not in tables:
                continue
            for (stored,) in db.execute(f'SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL'):
                relative = relative_evidence_path(data_root, evidence_path(data_root, stored))
                if relative != stored:
                    changes.append((table, column, relative, stored))
    backup = None
    if changes:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
        backup = data_root / 'backups' / f'evidence-paths-{stamp}.db'
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup_database(database, backup)
        with sqlite3.connect(database) as db:
            for table, column, relative, stored in changes:
                db.execute(f'UPDATE {table} SET {column}=? WHERE {column}=?', (relative, stored))
    documents = 0
    for name in ('verification/identity/identity-evidence.json', 'verification/mainland_calendar.json'):
        path = data_root / name
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        entries = payload.get('indexes', {}).values() if 'indexes' in payload else [payload]
        changed = False
        for item in entries:
            for key in ('path', 'raw_path'):
                if item.get(key):
                    relative = relative_evidence_path(data_root, evidence_path(data_root, item[key]))
                    changed |= relative != item[key]
                    item[key] = relative
        if changed:
            temporary = path.with_suffix('.migration.tmp')
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temporary, path)
            documents += 1
    return {'path_groups_changed': len(changes), 'documents_changed': documents,
            'evidence_files': len(files), 'database_backup': str(backup) if backup else None}


if __name__ == '__main__':
    from .config import DATA_ROOT
    from .update_data import _exclusive_update
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    with _exclusive_update(args.data_dir):
        print(json.dumps(migrate_paths(args.data_dir), ensure_ascii=False))
