"""D1 rule templates and immutable, opt-in strategy overrides.

This store has no publication authority. Existing strategy endpoints continue
to use their published indicators until an explicit later integration.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3


_PRISM_INDICATOR = {
    "ratio_ma_window": 242, "bollinger_sigma": 2.0,
    "spread_window": 40, "spread_ma_window": 242,
    "rsi_period": 14, "rsi_ma_window": 242,
}

TEMPLATES = {
    "anchor": {
        "indicator": {"ma_window": 1250, "upper_band_pct": .15,
                      "lower_band_pct": .15, "rsi_period": 90},
        "execution": {"pause_above_pct": .15, "resume_at_pct": 0.0,
                      "rebalance_below_pct": .15, "rsi_first_up_cross": 57.0,
                      "rsi_second_up_cross": 70.0},
        "observation": {"daily_move_warning_pct": .10,
                        "research_quantile_window": 756,
                        "research_quantile": .8,
                        "research_trial_thresholds": [.10, .15, .20, .25, .30],
                        "research_train_days": 500,
                        "research_test_days": 242},
    },
    "prism": {
        "indicator": dict(_PRISM_INDICATOR), "execution": {},
        "observation": {"recent_event_days": 5, "spread_zero": 0.0,
                        "rsi_midline": 50.0, "rsi_low": 30.0, "rsi_high": 70.0},
    },
    "industry_prism": {
        "indicator": dict(_PRISM_INDICATOR), "execution": {},
        "observation": {"spread_direction_cutoff": 0.0,
                        "rsi_reference_line": 50.0},
    },
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS strategy_rule_versions (
    family TEXT NOT NULL, strategy_id TEXT NOT NULL, version INTEGER NOT NULL,
    overrides_json TEXT NOT NULL, effective_json TEXT NOT NULL,
    restored_from INTEGER, created_at TEXT NOT NULL,
    PRIMARY KEY (family, strategy_id, version)
);
CREATE TABLE IF NOT EXISTS strategy_rule_heads (
    family TEXT NOT NULL, strategy_id TEXT NOT NULL, version INTEGER NOT NULL,
    PRIMARY KEY (family, strategy_id)
);
"""

_INT_LIMITS = {
    "ma_window": (1, 5000), "rsi_period": (1, 5000),
    "ratio_ma_window": (1, 5000), "spread_window": (1, 5000),
    "spread_ma_window": (1, 5000), "rsi_ma_window": (1, 5000),
    "recent_event_days": (1, 100), "research_quantile_window": (20, 3000),
    "research_train_days": (30, 3000), "research_test_days": (10, 1000),
}


def _float_limits(key: str) -> tuple[float, float]:
    if key == "research_quantile" or key in {"lower_band_pct", "rebalance_below_pct"}:
        return 0, 1
    if key.startswith("rsi_"):
        return 0, 100
    if key == "bollinger_sigma":
        return 0, 10
    return 0, 2


def _known_ids(family: str) -> tuple[str, ...]:
    if family not in TEMPLATES:
        raise ValueError("unknown rule family")
    if family == "anchor":
        return tuple(f"{code}:{mode}" for code in ("H20903", "H00922")
                     for mode in ("DCA_ALWAYS", "DCA_ANCHOR", "REBAL_CALENDAR", "REBAL_ANCHOR"))
    if family == "prism":
        from .config import STRATEGIES
        return ("prism", *(item["id"] for item in STRATEGIES))
    from .industry_total_return_sync import INDICES
    return (*(item[0] for item in INDICES), "H00922")


def catalog() -> dict[str, list[str]]:
    """Discover the existing strategies without opening any database."""
    return {family: list(_known_ids(family)) for family in TEMPLATES}


def _validate_identity(family: str, strategy_id: str) -> None:
    if strategy_id not in _known_ids(family):
        raise ValueError("unknown strategy ID")


def _validate_patch(family: str, patch: dict) -> None:
    if not isinstance(patch, dict) or not patch:
        raise ValueError("rule patch must be a nonempty object")
    for category, values in patch.items():
        if category not in TEMPLATES[family] or not isinstance(values, dict) or not values:
            raise ValueError("unknown or empty rule category")
        for key, value in values.items():
            if key not in TEMPLATES[family][category]:
                raise ValueError("unknown rule parameter")
            default = TEMPLATES[family][category][key]
            if type(default) is int:
                low, high = _INT_LIMITS[key]
                if type(value) is not int or not low <= value <= high:
                    raise ValueError("invalid integer rule parameter")
            elif type(default) is list:
                if (not isinstance(value, list) or not 1 <= len(value) <= 10
                    or any(type(item) not in (int, float) or not math.isfinite(item)
                           or not 0 <= item <= 2 for item in value)):
                    raise ValueError("invalid research threshold trials")
            else:
                low, high = _float_limits(key)
                if (type(value) not in (int, float) or not math.isfinite(value)
                    or not low <= value <= high):
                    raise ValueError("invalid numeric rule parameter")


def _validate_effective(family: str, effective: dict) -> None:
    if family == "anchor":
        if (effective["indicator"]["upper_band_pct"] != effective["execution"]["pause_above_pct"]
            or effective["indicator"]["lower_band_pct"] != effective["execution"]["rebalance_below_pct"]):
            raise ValueError("anchor band and execution thresholds are bound in the existing API")
        if effective["execution"]["rsi_first_up_cross"] >= effective["execution"]["rsi_second_up_cross"]:
            raise ValueError("RSI crossings must be ordered")


def _merged(family: str, overrides: dict) -> dict:
    effective = copy.deepcopy(TEMPLATES[family])
    for category, values in overrides.items():
        effective[category].update(values)
    _validate_effective(family, effective)
    return effective


def _read_connection(path: Path):
    if not path.is_file():
        return None
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def _version(db: sqlite3.Connection, family: str, strategy_id: str) -> int:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='strategy_rule_heads'").fetchone():
        return 0
    row = db.execute("SELECT version FROM strategy_rule_heads WHERE family=? AND strategy_id=?",
                     (family, strategy_id)).fetchone()
    return row[0] if row else 0


def _stored(db: sqlite3.Connection, family: str, strategy_id: str,
            version: int) -> tuple[dict, int | None, dict | None]:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='strategy_rule_versions'").fetchone():
        return {}, None, None
    row = db.execute("""SELECT overrides_json,restored_from,effective_json FROM strategy_rule_versions
        WHERE family=? AND strategy_id=? AND version=?""", (family, strategy_id, version)).fetchone()
    if not row:
        if version == 0:
            return {}, None, None
        raise ValueError("rule version not found")
    return json.loads(row[0]), row[1], json.loads(row[2])


def resolve_rules(path: Path, family: str, strategy_id: str, *, version: int | None = None) -> dict:
    """Read effective rules without creating a DB or changing published data."""
    _validate_identity(family, strategy_id)
    path = Path(path)
    db = _read_connection(path)
    try:
        current = _version(db, family, strategy_id) if db else 0
        selected = current if version is None else version
        if type(selected) is not int or selected < 0:
            raise ValueError("invalid rule version")
        if db is None and selected:
            raise ValueError("rule version not found")
        overrides, restored_from, pinned = _stored(db, family, strategy_id, selected) if db else ({}, None, None)
        return {"family": family, "strategy_id": strategy_id, "version": selected,
                "template_version": 0, "overrides": overrides,
                "effective": pinned if pinned is not None else _merged(family, overrides),
                "restored_from": restored_from,
                "publication_authority": False}
    finally:
        if db:
            db.close()


def _save(path: Path, family: str, strategy_id: str, patch: dict, expected_version: int,
          *, replace: bool = False, restored_from: int | None = None,
          restored_effective: dict | None = None) -> dict:
    _validate_identity(family, strategy_id)
    if type(expected_version) is not int or expected_version < 0:
        raise ValueError("invalid expected version")
    if patch:
        _validate_patch(family, patch)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path, timeout=10) as db:
        db.executescript(_SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        current = _version(db, family, strategy_id)
        if current != expected_version:
            raise ValueError("rule version conflict")
        existing, _, pinned = _stored(db, family, strategy_id, current)
        if current == 0 and pinned is None:
            pinned = _merged(family, {})
            db.execute("INSERT INTO strategy_rule_versions VALUES (?,?,?,?,?,?,?)",
                       (family, strategy_id, 0, "{}", json.dumps(pinned, sort_keys=True),
                        None, datetime.now(timezone.utc).isoformat()))
        merged = {} if replace else copy.deepcopy(existing)
        for category, values in patch.items():
            merged.setdefault(category, {}).update(values)
        effective = copy.deepcopy(restored_effective if restored_effective is not None else pinned)
        for category, values in patch.items():
            effective[category].update(values)
        _validate_effective(family, effective)
        new_version = current + 1
        db.execute("""INSERT INTO strategy_rule_versions VALUES (?,?,?,?,?,?,?)""",
                   (family, strategy_id, new_version,
                    json.dumps(merged, sort_keys=True, separators=(",", ":")),
                    json.dumps(effective, sort_keys=True, separators=(",", ":")), restored_from,
                    datetime.now(timezone.utc).isoformat()))
        db.execute("""INSERT INTO strategy_rule_heads VALUES (?,?,?)
            ON CONFLICT(family,strategy_id) DO UPDATE SET version=excluded.version""",
            (family, strategy_id, new_version))
    return resolve_rules(path, family, strategy_id, version=new_version)


def save_override(path: Path, family: str, strategy_id: str, patch: dict,
                  *, expected_version: int) -> dict:
    """Add a new immutable strategy version after an optimistic version check."""
    return _save(path, family, strategy_id, patch, expected_version)


def restore_version(path: Path, family: str, strategy_id: str, source_version: int,
                    *, expected_version: int) -> dict:
    """Copy a historical override into a new head; never mutate history."""
    _validate_identity(family, strategy_id)
    if type(source_version) is not int or source_version < 0:
        raise ValueError("invalid source version")
    old = resolve_rules(path, family, strategy_id, version=source_version)
    source = old["overrides"]
    return _save(path, family, strategy_id, source, expected_version,
                 replace=True, restored_from=source_version,
                 restored_effective=old["effective"])


def history(path: Path, family: str, strategy_id: str) -> list[dict]:
    _validate_identity(family, strategy_id)
    result = [{"version": 0, "restored_from": None, "overrides": {}}]
    db = _read_connection(Path(path))
    if db is None:
        return result
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='strategy_rule_versions'").fetchone():
            return result
        for version, source, overrides, created in db.execute("""SELECT version,restored_from,
            overrides_json,created_at FROM strategy_rule_versions
            WHERE family=? AND strategy_id=? AND version>0 ORDER BY version""", (family, strategy_id)):
            result.append({"version": version, "restored_from": source,
                           "overrides": json.loads(overrides), "created_at": created})
        return result
    finally:
        db.close()
