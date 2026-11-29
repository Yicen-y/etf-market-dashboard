"""Explicit source ordering for candidate fetches, never publication authority."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from .provider_registry import ProviderCapability, ProviderRegistry
from .providers import DataRequest


ROLES = frozenset({"PRIMARY", "REFERENCE", "BACKUP_CANDIDATE", "SHADOW"})


@dataclass(frozen=True)
class SourceRule:
    dataset_id: str
    instrument_id: str | None
    provider_id: str
    role: str
    priority: int
    symbol_verified: bool
    mapping_evidence: str | None
    expected_symbol: str | None = None
    expected_upstream: str | None = None
    expected_return_type: str | None = None
    expected_adjustment: str | None = None
    expected_unit: str | None = None
    expected_currency: str | None = None
    expected_calendar: str | None = None
    basis_evidence: str | None = None

    def __post_init__(self) -> None:
        if self.role not in ROLES or not self.dataset_id or not self.provider_id or self.priority < 0:
            raise ValueError("invalid source rule")


@dataclass(frozen=True)
class SourceSelection:
    provider_id: str
    capability: ProviderCapability
    rule: SourceRule
    reason: str


class SourceSelectionPolicy:
    """Only rules passed explicitly to this object can cause provider requests."""

    def __init__(self, registry: ProviderRegistry, rules: list[SourceRule]):
        self.registry = registry
        self.rules = tuple(rules)

    @classmethod
    def from_json(cls, registry: ProviderRegistry, path: Path) -> "SourceSelectionPolicy":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("routes"), list):
            raise ValueError("source policy requires routes list")
        return cls(registry, [SourceRule(**entry) for entry in data["routes"]])

    def select(self, request: DataRequest, *, role: str) -> tuple[SourceSelection, ...]:
        if role not in ROLES:
            raise ValueError("invalid source role")
        applicable = [rule for rule in self.rules if rule.dataset_id == request.dataset_id
                      and rule.role == role and rule.instrument_id in (None, request.instrument_id)]
        if not applicable:
            return ()
        # Instrument rules override dataset defaults for the same provider.
        by_provider: dict[str, SourceRule] = {}
        for rule in sorted(applicable, key=lambda item: (item.instrument_id is None, item.priority)):
            by_provider.setdefault(rule.provider_id, rule)
        selections = []
        for rule in by_provider.values():
            if not self.registry.supports(rule.provider_id, request):
                raise ValueError(f"provider {rule.provider_id} does not support request identity or basis")
            capability = next(cap for cap in self.registry.capabilities(rule.provider_id)
                              if (cap.dataset_id, cap.instrument_id) == (request.dataset_id, request.instrument_id))
            level = "instrument" if rule.instrument_id else "dataset"
            selections.append(SourceSelection(rule.provider_id, capability, rule,
                                              f"{level} rule priority {rule.priority}; role {role}"))
        return tuple(sorted(selections, key=lambda item: (item.rule.priority, item.provider_id)))
