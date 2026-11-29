"""Explicit offline archive or opt-in online shadow comparison entry point."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from .provider_registry import ProviderCapability, build_legacy_provider_registry
from .provider_shadow import ShadowRunner
from .provider_shadow_archive import ArchivedAkshareIndexAdapter
from .provider_source_selection import SourceSelectionPolicy
from .providers import DataRequest


def _request(registry, instrument_id: str, start_date: str, end_date: str) -> DataRequest:
    instrument = registry.instruments.get(instrument_id, "index_daily_close")
    dataset = registry.datasets.get("index_daily_close")
    return DataRequest(instrument_id, dataset.dataset_id, start_date, end_date,
                       dataset.adjustment, dataset.return_type, dataset.currency,
                       dataset.unit, instrument.calendar,
                       datetime.now(timezone.utc).isoformat(), market=instrument.market)


def run_offline_shadow(*, baseline_path: Path, evidence_path: Path, policy_path: Path,
                       archive_path: Path, archive_sha256: str, instrument_id: str,
                       provider_symbol: str, start_date: str, end_date: str,
                       task_id: str | None = None) -> dict:
    registry = build_legacy_provider_registry()
    registry.register("archived_akshare_csi", ArchivedAkshareIndexAdapter(archive_path, archive_sha256),
                      [ProviderCapability("index_daily_close", instrument_id, provider_symbol, "CSI")])
    policy = SourceSelectionPolicy.from_json(registry, policy_path)
    return ShadowRunner(registry, policy, baseline_path, evidence_path).run(
        _request(registry, instrument_id, start_date, end_date),
        shadow_provider_id="archived_akshare_csi", task_id=task_id)


def run_online_shadow(*, baseline_path: Path, evidence_path: Path, policy_path: Path,
                      instrument_id: str, provider_id: str, start_date: str, end_date: str,
                      task_id: str | None = None) -> dict:
    """Only this separate function/CLI subcommand may invoke live B1 adapters."""
    registry = build_legacy_provider_registry()
    policy = SourceSelectionPolicy.from_json(registry, policy_path)
    return ShadowRunner(registry, policy, baseline_path, evidence_path).run(
        _request(registry, instrument_id, start_date, end_date),
        shadow_provider_id=provider_id, task_id=task_id)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare an explicit source with published index history (read-only)")
    subcommands = parser.add_subparsers(dest="mode", required=True)
    for name in ("offline", "online"):
        command = subcommands.add_parser(name)
        for option in ("baseline", "evidence", "policy"):
            command.add_argument(f"--{option}", type=Path, required=True)
        command.add_argument("--instrument", required=True)
        command.add_argument("--start", required=True)
        command.add_argument("--end", required=True)
        command.add_argument("--task-id")
        if name == "offline":
            command.add_argument("--archive", type=Path, required=True)
            command.add_argument("--archive-sha256", required=True)
            command.add_argument("--provider-symbol", required=True)
        else:
            command.add_argument("--provider-id", required=True)
    args = parser.parse_args(argv)
    common = {"baseline_path": args.baseline, "evidence_path": args.evidence,
              "policy_path": args.policy, "instrument_id": args.instrument,
              "start_date": args.start, "end_date": args.end, "task_id": args.task_id}
    if args.mode == "offline":
        result = run_offline_shadow(**common, archive_path=args.archive,
                                    archive_sha256=args.archive_sha256,
                                    provider_symbol=args.provider_symbol)
    else:
        result = run_online_shadow(**common, provider_id=args.provider_id)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "MATCH" else 1


if __name__ == "__main__":
    raise SystemExit(main())
