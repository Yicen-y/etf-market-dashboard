"""Explicit fetch-only dataset, instrument and provider discovery.

This module returns candidates. Existing verification and release code remains
the sole authority for canonical observations and published snapshots.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable

from .fetch_data import FetchResult
from .providers import DataRequest


@dataclass(frozen=True)
class DatasetSpec:
    dataset_id: str
    return_type: str
    unit: str
    adjustment: str
    currency: str


@dataclass(frozen=True)
class InstrumentSpec:
    instrument_id: str
    dataset_id: str
    market: str
    calendar: str


@dataclass(frozen=True)
class ProviderCapability:
    dataset_id: str
    instrument_id: str
    provider_symbol: str
    upstream: str


class DatasetRegistry:
    def __init__(self):
        self._items: dict[str, DatasetSpec] = {}

    def register(self, spec: DatasetSpec) -> None:
        if not spec.dataset_id or spec.dataset_id in self._items:
            raise ValueError("duplicate or empty dataset ID")
        self._items[spec.dataset_id] = spec

    def get(self, dataset_id: str) -> DatasetSpec:
        return self._items[dataset_id]

    def all(self) -> tuple[DatasetSpec, ...]:
        return tuple(self._items.values())


class InstrumentRegistry:
    def __init__(self):
        self._items: dict[tuple[str, str], InstrumentSpec] = {}

    def register(self, spec: InstrumentSpec) -> None:
        key = (spec.instrument_id, spec.dataset_id)
        if not spec.instrument_id or key in self._items:
            raise ValueError("duplicate or empty instrument ID")
        self._items[key] = spec

    def get(self, instrument_id: str, dataset_id: str | None = None) -> InstrumentSpec:
        if dataset_id is not None:
            return self._items[(instrument_id, dataset_id)]
        matches = [item for item in self._items.values() if item.instrument_id == instrument_id]
        if len(matches) != 1:
            raise KeyError("instrument ID requires dataset context")
        return matches[0]

    def for_dataset(self, dataset_id: str) -> tuple[InstrumentSpec, ...]:
        return tuple(item for item in self._items.values() if item.dataset_id == dataset_id)


class LegacyHistoryAdapter:
    """Wrap an existing history function without rewriting its FetchResult."""

    def __init__(self, fetcher: Callable, *, api_key: str | None = None, with_api_key: bool = True):
        self.fetcher = fetcher
        self.api_key = api_key
        self.with_api_key = with_api_key

    def __call__(self, request: DataRequest, provider_symbol: str) -> FetchResult:
        args = (provider_symbol, request.start_date, request.end_date)
        result = self.fetcher(*args, self.api_key) if self.with_api_key else self.fetcher(*args)
        if not isinstance(result, FetchResult):
            raise TypeError("provider must return FetchResult")
        return result


class ProviderRegistry:
    """Capability discovery and candidate fetch; there is no publish operation."""

    def __init__(self, datasets: DatasetRegistry, instruments: InstrumentRegistry):
        self.datasets = datasets
        self.instruments = instruments
        self._adapters: dict[str, Callable[[DataRequest, str], FetchResult]] = {}
        self._capabilities: dict[str, dict[tuple[str, str], ProviderCapability]] = {}

    def register(self, provider_id: str, adapter: Callable[[DataRequest, str], FetchResult],
                 capabilities: list[ProviderCapability]) -> None:
        if not provider_id or provider_id in self._adapters or not callable(adapter):
            raise ValueError("duplicate or invalid provider")
        supported = {}
        for cap in capabilities:
            dataset = self.datasets.get(cap.dataset_id)
            instrument = self.instruments.get(cap.instrument_id, cap.dataset_id)
            if instrument.dataset_id != dataset.dataset_id or not cap.provider_symbol or not cap.upstream:
                raise ValueError("invalid provider capability")
            key = (cap.dataset_id, cap.instrument_id)
            if key in supported:
                raise ValueError("duplicate provider capability")
            supported[key] = cap
        if not supported:
            raise ValueError("provider requires a capability")
        self._adapters[provider_id] = adapter
        self._capabilities[provider_id] = supported

    def capabilities(self, provider_id: str) -> tuple[ProviderCapability, ...]:
        return tuple(self._capabilities[provider_id].values())

    def providers_for(self, dataset_id: str, instrument_id: str) -> tuple[str, ...]:
        """Discover registered fetch routes without implying release authorization."""
        key = (dataset_id, instrument_id)
        return tuple(provider_id for provider_id, caps in self._capabilities.items() if key in caps)

    def _validate(self, provider_id: str, request: DataRequest) -> ProviderCapability:
        try:
            dataset = self.datasets.get(request.dataset_id)
            instrument = self.instruments.get(request.instrument_id, request.dataset_id)
            cap = self._capabilities[provider_id][(request.dataset_id, request.instrument_id)]
        except KeyError as error:
            raise ValueError("unsupported dataset, instrument or provider") from error
        request_market = request.market or (instrument.market if request.dataset_id == "etf_daily_close" else None)
        if instrument.dataset_id != dataset.dataset_id or (request_market, request.calendar) != (instrument.market, instrument.calendar):
            raise ValueError("instrument identity mismatch")
        if (request.return_type, request.unit, request.adjustment, request.currency) != (
                dataset.return_type, dataset.unit, dataset.adjustment, dataset.currency):
            raise ValueError("dataset basis mismatch")
        return cap

    def supports(self, provider_id: str, request: DataRequest) -> bool:
        try:
            self._validate(provider_id, request)
            return True
        except ValueError:
            return False

    def fetch(self, provider_id: str, request: DataRequest) -> FetchResult:
        cap = self._validate(provider_id, request)
        result = self._adapters[provider_id](request, cap.provider_symbol)
        if not isinstance(result, FetchResult):
            raise TypeError("provider must return FetchResult")
        expected_code = request.instrument_id.split(":")[-1]
        identity_field = "productCode" if request.dataset_id == "etf_daily_close" else "indexCode"
        if request.dataset_id in {"etf_daily_close", "index_daily_close", "index_close_unverified", "industry_total_return"}:
            if any(row.get(identity_field) != expected_code for row in result.rows):
                raise ValueError("candidate instrument identity mismatch")
        claimed_basis = result.request.get("return_type") if isinstance(result.request, dict) else None
        if claimed_basis is not None and claimed_basis != request.return_type:
            raise ValueError("candidate return basis mismatch")
        return result


def build_market_catalog() -> tuple[DatasetRegistry, InstrumentRegistry]:
    """Inventory current project instruments; do not infer a return basis from symbols."""
    from .config import INDEXES, PRODUCTS
    from .industry_total_return_sync import INDICES
    from .fund_flow.config import ETF_UNIVERSE

    datasets = DatasetRegistry()
    for spec in (
        DatasetSpec("etf_daily_close", "price", "CNY_PER_SHARE", "none", "CNY"),
        DatasetSpec("index_daily_close", "total_return", "INDEX_POINT", "none", "CNY"),
        DatasetSpec("index_close_unverified", "UNKNOWN", "INDEX_POINT", "none", "CNY"),
        DatasetSpec("industry_total_return", "total_return", "INDEX_POINT", "none", "CNY"),
        DatasetSpec("wind_alla_daily_close", "unverified", "INDEX_POINT", "none", "CNY"),
        DatasetSpec("etf_shares", "not_applicable", "SHARE", "none", "NA"),
        DatasetSpec("etf_nav", "price", "CNY_PER_SHARE", "none", "CNY"),
    ):
        datasets.register(spec)
    instruments = InstrumentRegistry()
    for code in PRODUCTS:
        market = "SH" if code.startswith("5") else "SZ"
        instruments.register(InstrumentSpec(f"ETF:{market}:{code}", "etf_daily_close", market, market))
    for code in INDEXES:
        market = "CNI" if code in {"480080", "480081"} else "CSI"
        calendar = "CSI_NATIVE" if code == "H20915" else "MAINLAND"
        instruments.register(InstrumentSpec(f"INDEX:{market}:{code}", "index_daily_close", market, calendar))
        instruments.register(InstrumentSpec(f"INDEX:{market}:{code}", "index_close_unverified", market, calendar))
    for code, _, _ in INDICES:
        instruments.register(InstrumentSpec(f"INDEX:CSI:{code}", "industry_total_return", "CSI", "MAINLAND"))
    instruments.register(InstrumentSpec("INDEX:WIND:881001.WI", "wind_alla_daily_close", "WIND", "MAINLAND"))
    for exchange_code in ETF_UNIVERSE:
        code, market = exchange_code.split(".")
        for dataset_id in ("etf_shares", "etf_nav"):
            instruments.register(InstrumentSpec(f"ETF:{market}:{code}", dataset_id, market, market))
    return datasets, instruments


def register_ifind_candidates(registry: ProviderRegistry, symbols: dict[str, str], *, fetcher=None) -> None:
    """Register explicit iFinD symbols as unverified reference candidates only."""
    if fetcher is None:
        from .ifind import fetch_index_history
        fetcher = fetch_index_history
    capabilities = []
    for instrument_id, symbol in symbols.items():
        registry.instruments.get(instrument_id, "index_close_unverified")
        if not re.fullmatch(r"[A-Za-z0-9]+\.[A-Za-z0-9]+", symbol):
            raise ValueError("iFinD requires an explicit provider symbol")
        capabilities.append(ProviderCapability("index_close_unverified", instrument_id, symbol, "Tonghuashun"))

    def adapter(request: DataRequest, symbol: str) -> FetchResult:
        local_code = request.instrument_id.rsplit(":", 1)[1]
        return fetcher(local_code, symbol, request.start_date, request.end_date)

    registry.register("ifind_index_unverified", adapter, capabilities)


def build_legacy_provider_registry(*, api_key: str | None = None) -> ProviderRegistry:
    """Register executable legacy history sources without changing dispatch order.

    iFinD needs an independently confirmed symbol and return basis, so it is
    intentionally absent until that mapping is supplied by an authorized caller.
    Wind MCP and fund-flow fetchers currently expose different raw schemas;
    their capability inventory is documented, not coerced into FetchResult.
    """
    from .config import INDEXES, PRODUCTS
    from .fetch_data import (
        fetch_csi_total_return_history, fetch_index_history,
        fetch_index_history_etfirst, fetch_index_history_official,
        fetch_product_history,
    )
    from .industry_total_return_sync import INDICES
    from .providers import LegacyEtfAdapter

    datasets, instruments = build_market_catalog()
    registry = ProviderRegistry(datasets, instruments)
    etf_adapter = LegacyEtfAdapter(fetch_product_history, api_key)
    registry.register("akshare_etf_history", lambda request, _: etf_adapter.fetch(request),
                      [ProviderCapability("etf_daily_close", f"ETF:SH:{code}", code,
                                          "Eastmoney or Sina") for code in PRODUCTS])
    cni = [code for code in INDEXES if code in {"480080", "480081"}]
    csi = [code for code in INDEXES if code not in cni]
    registry.register("official_index_http", LegacyHistoryAdapter(fetch_index_history_official, with_api_key=False),
                      [ProviderCapability("index_daily_close", f"INDEX:{'CNI' if code in cni else 'CSI'}:{code}",
                                          code, "CNI" if code in cni else "CSI") for code in INDEXES])
    registry.register("etfirst_index", LegacyHistoryAdapter(fetch_index_history_etfirst, api_key=api_key),
                      [ProviderCapability("index_daily_close", f"INDEX:{'CNI' if code in cni else 'CSI'}:{code}",
                                          code, "UNDISCLOSED") for code in INDEXES])
    registry.register("akshare_cni_index", LegacyHistoryAdapter(fetch_index_history, api_key=api_key),
                      [ProviderCapability("index_daily_close", f"INDEX:CNI:{code}", code, "CNI") for code in cni])
    registry.register("akshare_csi_index", LegacyHistoryAdapter(fetch_csi_total_return_history, api_key=api_key),
                      [ProviderCapability("index_daily_close", f"INDEX:CSI:{code}", code, "CSI") for code in csi])
    registry.register("official_industry_http", LegacyHistoryAdapter(fetch_index_history_official, with_api_key=False),
                      [ProviderCapability("industry_total_return", f"INDEX:CSI:{code}", code, "CSI")
                       for code, _, _ in INDICES])
    return registry
