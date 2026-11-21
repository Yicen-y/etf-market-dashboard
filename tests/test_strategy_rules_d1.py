"""D1 rules are versioned separately from published price and indicator data."""
import json
import hashlib
from pathlib import Path
import shutil

import pytest

from scripts.strategy_rules import (TEMPLATES, catalog, history, resolve_rules,
                                    restore_version, save_override)


def test_three_default_templates_and_known_strategy_ids_do_not_create_database(tmp_path):
    path = tmp_path / "rules.db"
    anchor = resolve_rules(path, "anchor", "H20903:DCA_ANCHOR")
    ordinary = resolve_rules(path, "prism", "dividend-hs300")
    industry = resolve_rules(path, "industry_prism", "H20596")
    assert anchor["version"] == ordinary["version"] == industry["version"] == 0
    assert anchor["effective"]["indicator"]["ma_window"] == 1250
    assert anchor["effective"]["execution"]["pause_above_pct"] == .15
    assert ordinary["effective"]["indicator"]["ratio_ma_window"] == 242
    assert industry["effective"]["indicator"] == ordinary["effective"]["indicator"]
    assert ordinary["effective"]["execution"] == industry["effective"]["execution"] == {}
    assert not path.exists()
    assert set(TEMPLATES) == {"anchor", "prism", "industry_prism"}
    assert {family: len(ids) for family, ids in catalog().items()} == {
        "anchor": 8, "prism": 9, "industry_prism": 18}


def test_strategy_override_versions_are_immutable_and_restore_copies_old_version(tmp_path):
    path = tmp_path / "rules.db"
    first = save_override(path, "prism", "dividend-hs300",
                          {"observation": {"recent_event_days": 3}}, expected_version=0)
    second = save_override(path, "prism", "dividend-hs300",
                           {"observation": {"recent_event_days": 4}}, expected_version=1)
    assert (first["version"], second["version"]) == (1, 2)
    assert resolve_rules(path, "prism", "dividend-hs300", version=1)["effective"]["observation"]["recent_event_days"] == 3
    assert resolve_rules(path, "prism", "growth-value-300")["version"] == 0
    restored = restore_version(path, "prism", "dividend-hs300", 1, expected_version=2)
    assert restored["version"] == 3
    assert restored["restored_from"] == 1
    assert restored["effective"]["observation"]["recent_event_days"] == 3
    assert [row["version"] for row in history(path, "prism", "dividend-hs300")] == [0, 1, 2, 3]
    assert resolve_rules(path, "prism", "dividend-hs300", version=2)["effective"]["observation"]["recent_event_days"] == 4


def test_concurrent_version_conflict_and_invalid_or_cross_category_values_are_rejected(tmp_path):
    path = tmp_path / "rules.db"
    save_override(path, "industry_prism", "H20596", {"observation": {"spread_direction_cutoff": .02}}, expected_version=0)
    with pytest.raises(ValueError, match="version"):
        save_override(path, "industry_prism", "H20596", {"observation": {"spread_direction_cutoff": .03}}, expected_version=0)
    for patch in ({"indicator": {"unknown": 1}}, {"execution": {"buy_when_minus_ten": True}},
                  {"observation": {"spread_direction_cutoff": True}}, {"observation": {"spread_direction_cutoff": -1}},
                  {"indicator": {"ratio_ma_window": 0}}, {"provider_id": "anything"}):
        with pytest.raises(ValueError):
            save_override(path, "industry_prism", "H20596", patch, expected_version=1)
    with pytest.raises(ValueError):
        resolve_rules(path, "industry_prism", "UNKNOWN")
    assert resolve_rules(path, "industry_prism", "H20596")["version"] == 1


def test_research_parameters_follow_existing_api_ranges(tmp_path):
    path = tmp_path / "rules.db"
    assert TEMPLATES["anchor"]["observation"]["research_trial_thresholds"] == [.1, .15, .2, .25, .3]
    for patch in ({"observation": {"research_quantile": 1.5}},
                  {"observation": {"research_train_days": 1}},
                  {"observation": {"research_trial_thresholds": [True]}},
                  {"observation": {"research_trial_thresholds": [2.1]}}):
        with pytest.raises(ValueError):
            save_override(path, "anchor", "H20903:DCA_ANCHOR", patch, expected_version=0)


def test_anchor_existing_band_and_execution_binding_cannot_diverge(tmp_path):
    path = tmp_path / "rules.db"
    with pytest.raises(ValueError, match="bound"):
        save_override(path, "anchor", "H20903:DCA_ANCHOR", {"execution": {"pause_above_pct": .2}}, expected_version=0)
    changed = save_override(path, "anchor", "H20903:DCA_ANCHOR",
                            {"indicator": {"upper_band_pct": .2},
                             "execution": {"pause_above_pct": .2}}, expected_version=0)
    assert changed["version"] == 1
    assert resolve_rules(path, "anchor", "H00922:DCA_ANCHOR")["version"] == 0


def test_historical_effective_version_is_pinned_when_code_template_later_changes(tmp_path, monkeypatch):
    path = tmp_path / "rules.db"
    save_override(path, "prism", "prism", {"observation": {"recent_event_days": 3}}, expected_version=0)
    monkeypatch.setitem(TEMPLATES["prism"]["indicator"], "ratio_ma_window", 300)
    assert resolve_rules(path, "prism", "prism", version=0)["effective"]["indicator"]["ratio_ma_window"] == 242
    assert resolve_rules(path, "prism", "prism", version=1)["effective"]["indicator"]["ratio_ma_window"] == 242
    restored = restore_version(path, "prism", "prism", 0, expected_version=1)
    assert restored["effective"]["indicator"]["ratio_ma_window"] == 242


def test_rule_config_has_no_data_identity_or_publication_authority(tmp_path):
    path = tmp_path / "rules.db"
    for patch in ({"return_type": "total_return"}, {"upstream": "Wind"},
                  {"quality_gate": {"status": "PASS"}}, {"instrument_id": "H00922"}):
        with pytest.raises(ValueError):
            save_override(path, "anchor", "H00922:DCA_ANCHOR", patch, expected_version=0)
    assert not path.exists()


def test_default_rules_match_pinned_published_history_in_isolated_copy(tmp_path, monkeypatch):
    """Check dates, full rows, nulls and anchor transitions against pre-D1 output."""
    from scripts.config import STRATEGIES
    from scripts.anchor import api as anchor_api
    from scripts.anchor.backtest import run_backtest
    from scripts.industry_rotation import prism
    from scripts.industry_total_return_sync import INDICES
    from scripts.prism_metrics import calculate_prism_metrics, trim_to_analysis_ready
    from scripts.snapshot import read_manifest, read_dataset
    from scripts.update_data import complete_metric_rows, index_records_to_calendar

    baseline = json.loads((Path(__file__).parent / "fixtures/d1_golden_baseline.json").read_text(encoding="utf-8"))
    source_root = Path(__file__).resolve().parents[1] / "data"
    source_db = source_root / "etf_market.db"
    if not source_db.is_file() or not (source_root / "current_manifest.json").is_file():
        pytest.skip("pinned published data unavailable")
    original_manifest = read_manifest(source_root)
    source_index = source_root / original_manifest["files"]["index"]
    if (hashlib.sha256(source_index.read_bytes()).hexdigest() != baseline["index_snapshot_sha256"]
        or hashlib.sha256(source_db.read_bytes()).hexdigest() != baseline["database_sha256"]):
        pytest.skip("published data changed; pinned D1 Golden Baseline requires explicit refresh")
    copied_index = tmp_path / original_manifest["files"]["index"]
    copied_index.parent.mkdir(parents=True)
    shutil.copyfile(source_index, copied_index)
    shutil.copyfile(source_root / "current_manifest.json", tmp_path / "current_manifest.json")
    copied_db = tmp_path / "etf_market.db"
    shutil.copyfile(source_db, copied_db)
    monkeypatch.setattr(anchor_api, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(anchor_api, "DATABASE_PATH", copied_db)

    def digest(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":"), allow_nan=False).encode()).hexdigest()

    def check(rows, expected, fields):
        assert len(rows) == expected["count"]
        assert (rows[0]["tradeDate"], rows[-1]["tradeDate"]) == (expected["first"], expected["last"])
        assert {key: sum(row.get(key) is None for row in rows) for key in fields} == expected["nulls"]
        assert digest(rows) == expected["sha256"]

    assert TEMPLATES["anchor"]["indicator"]["ma_window"] == 1250
    assert TEMPLATES["anchor"]["indicator"]["rsi_period"] == 90
    assert TEMPLATES["prism"]["indicator"]["spread_window"] == 40
    assert TEMPLATES["industry_prism"]["indicator"] == TEMPLATES["prism"]["indicator"]
    manifest = read_manifest(tmp_path)
    assert manifest["snapshot_id"] == baseline["snapshot_id"]
    index = read_dataset(tmp_path, manifest, "index")
    prism_fields = ["ratio", "ratioMa242", "ratioUpper242", "ratioLower242",
                    "return40Spread", "return40Ma242", "rsi14", "rsiMa242"]
    check(index["records"], baseline["ordinary_prism"]["prism"], prism_fields)
    base_calendar = index_records_to_calendar(index["flatRecords"])
    calendar = index["tradingCalendar"]["dates"]
    computed = complete_metric_rows(trim_to_analysis_ready(
        calculate_prism_metrics(base_calendar, trading_dates=calendar)), "480080", "480081")
    check(computed, baseline["ordinary_prism"]["prism"], prism_fields)
    for strategy in STRATEGIES:
        check(index["strategyMetrics"][strategy["id"]],
              baseline["ordinary_prism"][strategy["id"]], prism_fields)
        computed = complete_metric_rows(trim_to_analysis_ready(calculate_prism_metrics(
            base_calendar, strategy["a"], strategy["b"], trading_dates=calendar)),
            strategy["a"], strategy["b"])
        check(computed, baseline["ordinary_prism"][strategy["id"]], prism_fields)
    anchor_parameters = resolve_rules(tmp_path / "rules.db", "anchor", "H20903:DCA_ANCHOR")["effective"]
    anchor = anchor_api.get_metrics("all", anchor_parameters["indicator"]["ma_window"],
                                    anchor_parameters["indicator"]["upper_band_pct"],
                                    anchor_parameters["indicator"]["lower_band_pct"])
    for code, item in anchor["indexes"].items():
        expected = baseline["anchor"][code]
        check(item["rows"], expected["rows"], ["close", "ma", "upper", "lower", "deviation", "rsi"])
        assert digest([row["quality"] for row in item["rows"]]) == expected["quality"]
        assert digest(item["dca"]) == expected["dca"]
        assert digest(item["rebalanceEvents"]) == expected["rebalance_events"]
        assert item["provenance"] == expected["provenance"]
        for mode in ("DCA_ALWAYS", "DCA_ANCHOR", "REBAL_CALENDAR", "REBAL_ANCHOR"):
            rules = resolve_rules(tmp_path / "rules.db", "anchor", f"{code}:{mode}")["effective"]
            result = run_backtest(item["rows"], strategy=mode, start="20190101", end="20211231",
                                  amount=1000, initial=10000, weight=.6, commission=0,
                                  slippage=0, upper=rules["execution"]["pause_above_pct"],
                                  lower=rules["execution"]["rebalance_below_pct"],
                                  rebalance_frequency="yearly")
            expected_backtest = baseline["anchor_backtests"][f"{code}:{mode}"]
            assert digest(result) == expected_backtest["sha256"]
            assert len(result["valuations"]) == expected_backtest["valuations"]
            assert result["tradeCount"] == expected_backtest["trade_count"]
            assert result["signalCount"] == expected_backtest["signal_count"]
    assert anchor["indexes"]["H00922"]["provenance"] == "LEGACY_UNVERIFIED"
    for code in [item[0] for item in INDICES] + ["H00922"]:
        industry_view = prism(code, copied_db)
        check(industry_view["rows"], baseline["industry_prism"][code], prism_fields)
        assert "收益口径不同" in industry_view["basisNote"]
    assert hashlib.sha256(source_index.read_bytes()).hexdigest() == baseline["index_snapshot_sha256"]
    assert hashlib.sha256(source_db.read_bytes()).hexdigest() == baseline["database_sha256"]
