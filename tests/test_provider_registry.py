from dataclasses import replace
from datetime import datetime, timezone

import pytest

from scripts.fetch_data import FetchResult
from scripts.providers import DataRequest
from scripts.provider_registry import (
    DatasetRegistry, DatasetSpec, InstrumentRegistry, InstrumentSpec,
    LegacyHistoryAdapter, ProviderCapability, ProviderRegistry, build_market_catalog,
    build_legacy_provider_registry, register_ifind_candidates,
)


NOW = datetime.now(timezone.utc).isoformat()


def request(instrument="INDEX:CSI:H20596", dataset="industry_total_return", return_type="total_return"):
    return DataRequest(instrument, dataset, "20260101", "20260131", "none",
                       return_type, "CNY", "INDEX_POINT", "MAINLAND", NOW, market="CSI")


def test_explicit_index_identity_and_basis_are_required_before_fetch():
    datasets = DatasetRegistry()
    datasets.register(DatasetSpec("industry_total_return", "total_return", "INDEX_POINT", "none", "CNY"))
    instruments = InstrumentRegistry()
    instruments.register(InstrumentSpec("INDEX:CSI:H20596", "industry_total_return", "CSI", "MAINLAND"))
    calls = []

    def mock_fetch(req, symbol):
        calls.append((req.instrument_id, symbol))
        return FetchResult([{"tradeDate": "20260102", "indexCode": "H20596", "closeValue": 100.0}],
                           "Mock", "Fixture", {"symbol": symbol}, raw_bytes=b"raw")

    providers = ProviderRegistry(datasets, instruments)
    providers.register("mock", mock_fetch, [ProviderCapability(
        "industry_total_return", "INDEX:CSI:H20596", "H20596", "Fixture")])
    result = providers.fetch("mock", request())
    assert calls == [("INDEX:CSI:H20596", "H20596")]
    assert result.provider == "Mock" and result.raw_bytes == b"raw"
    assert not hasattr(providers, "publish")
    for bad in (replace(request(), return_type="price"),
                replace(request(), instrument_id="INDEX:CSI:H00819"),
                replace(request(), dataset_type="unknown"),
                replace(request(), market="CNI")):
        with pytest.raises(ValueError):
            providers.fetch("mock", bad)
    assert len(calls) == 1


def test_candidate_identity_or_claimed_basis_conflict_is_rejected():
    datasets, instruments = build_market_catalog()
    providers = ProviderRegistry(datasets, instruments)
    providers.register("wrong_identity", lambda req, symbol: FetchResult(
        [{"indexCode": "H00819"}], "Mock", "Fixture", {}),
        [ProviderCapability("industry_total_return", "INDEX:CSI:H20596", "H20596", "Fixture")])
    with pytest.raises(ValueError, match="identity"):
        providers.fetch("wrong_identity", request())
    providers.register("wrong_basis", lambda req, symbol: FetchResult(
        [], "Mock", "Fixture", {"return_type": "price"}),
        [ProviderCapability("industry_total_return", "INDEX:CSI:H20596", "H20596", "Fixture")])
    with pytest.raises(ValueError, match="basis"):
        providers.fetch("wrong_basis", request())


def test_legacy_adapter_preserves_result_and_symbol_without_normalizing():
    expected = FetchResult([], "AkShare", "CNI", {"original": True}, price_basis="UNKNOWN")
    calls = []

    def legacy(symbol, start, end, api_key):
        calls.append((symbol, start, end, api_key))
        return expected

    adapter = LegacyHistoryAdapter(legacy, api_key="key")
    assert adapter(request(), "480080") is expected
    assert calls == [("480080", "20260101", "20260131", "key")]


def test_catalog_covers_configured_indexes_all_industries_and_wind_all_a():
    from scripts.config import INDEXES, PRODUCTS
    from scripts.industry_total_return_sync import INDICES

    datasets, instruments = build_market_catalog()
    assert len(instruments.for_dataset("etf_daily_close")) == len(PRODUCTS)
    assert len(instruments.for_dataset("index_daily_close")) == len(INDEXES)
    assert len(instruments.for_dataset("industry_total_return")) == len(INDICES)
    assert instruments.get("INDEX:WIND:881001.WI").dataset_id == "wind_alla_daily_close"
    assert datasets.get("industry_total_return").return_type == "total_return"
    assert datasets.get("etf_shares").unit == "SHARE"
    assert len(instruments.for_dataset("etf_shares")) == 6
    assert instruments.get("INDEX:CSI:H20180", "index_daily_close").dataset_id == "index_daily_close"
    assert instruments.get("INDEX:CSI:H20180", "industry_total_return").dataset_id == "industry_total_return"
    with pytest.raises(KeyError):
        instruments.get("INDEX:CSI:H20180")


def test_new_provider_rejects_unsupported_dataset_without_scheduler_changes():
    datasets, instruments = build_market_catalog()
    providers = ProviderRegistry(datasets, instruments)
    providers.register("new_source", lambda req, symbol: FetchResult([], "New", "Independent", {}),
                       [ProviderCapability("industry_total_return", "INDEX:CSI:H20596", "COAL.TR", "Independent")])
    assert providers.supports("new_source", request())
    assert not providers.supports("new_source", replace(request(), instrument_id="INDEX:CSI:H00819"))
    assert providers.fetch("new_source", request()).provider == "New"


def test_legacy_catalog_registers_existing_history_capabilities():
    from scripts.providers import etf_close_request

    providers = build_legacy_provider_registry()
    assert providers.supports("akshare_etf_history", etf_close_request("512530", "20260101", "20260131"))
    assert providers.supports("official_industry_http", request())
    assert not providers.supports("akshare_cni_index", request())
    assert len(providers.capabilities("official_industry_http")) == 17
    assert len(providers.capabilities("official_index_http")) == 14
    assert providers.providers_for("industry_total_return", "INDEX:CSI:H20596") == ("official_industry_http",)


def test_registered_legacy_official_fetch_preserves_raw_result(monkeypatch):
    from scripts import fetch_data

    expected = FetchResult([{"tradeDate": "20260102", "indexCode": "H20596", "closeValue": 1.0}],
                           "CSI official HTTP", "CSI", {"indexCode": "H20596"},
                           raw_bytes=b"original HTTP body", price_basis="OFFICIAL_DAILY_CLOSE")
    calls = []

    def fake_official(symbol, start, end):
        calls.append((symbol, start, end))
        return expected

    monkeypatch.setattr(fetch_data, "fetch_index_history_official", fake_official)
    providers = build_legacy_provider_registry()
    assert providers.fetch("official_industry_http", request()) is expected
    assert calls == [("H20596", "20260101", "20260131")]


def test_ifind_stays_unverified_and_preserves_original_candidate():
    datasets, instruments = build_market_catalog()
    providers = ProviderRegistry(datasets, instruments)
    expected = FetchResult([], "iFinD", "Tonghuashun", {"return_type": "UNKNOWN"},
                           price_basis="INDEX_CLOSE_UNVERIFIED_RETURN_TYPE")
    calls = []

    def fake_ifind(code, symbol, start, end):
        calls.append((code, symbol, start, end))
        return expected

    register_ifind_candidates(providers, {"INDEX:CSI:H00922": "H00922.CSI"}, fetcher=fake_ifind)
    candidate = DataRequest("INDEX:CSI:H00922", "index_close_unverified", "20260101", "20260131",
                            "none", "UNKNOWN", "CNY", "INDEX_POINT", "MAINLAND", NOW, market="CSI")
    assert providers.fetch("ifind_index_unverified", candidate) is expected
    assert calls == [("H00922", "H00922.CSI", "20260101", "20260131")]
    with pytest.raises(ValueError):
        providers.fetch("ifind_index_unverified", replace(candidate, dataset_type="index_daily_close",
                                                           return_type="total_return"))
