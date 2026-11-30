"""The underwriting checklist: required fields and documents, rules, appetite and authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .extract import FIELD_SPECS

DOCUMENT_KINDS = ("email", "application", "sov", "loss_runs")


class ChecklistError(Exception):
    """The checklist file is missing or invalid."""


@dataclass
class Underwriter:
    name: str
    authority_tiv: float
    role: str = "underwriter"


@dataclass
class Checklist:
    name: str
    version: str
    sha256: str
    required_fields: list[str]
    required_documents: dict[str, str]  # kind -> label
    min_notice_days: int = 15
    loss_years_required: int = 5
    loss_runs_max_age_days: int = 90
    tiv_tolerance_pct: float = 5.0
    review_year_built_before: int = 1970
    unsprinklered_tiv_limit: float | None = None
    large_loss_year: float | None = None
    max_claims: int | None = None
    allowed_states: list[str] = field(default_factory=list)
    excluded_occupancies: list[str] = field(default_factory=list)
    referral_occupancies: list[str] = field(default_factory=list)
    underwriters: list[Underwriter] = field(default_factory=list)
    field_aliases: dict[str, list[str]] = field(default_factory=dict)

    @property
    def standard_authority(self) -> float | None:
        limits = [u.authority_tiv for u in self.underwriters]
        return min(limits) if limits else None

    @property
    def top_authority(self) -> float | None:
        limits = [u.authority_tiv for u in self.underwriters]
        return max(limits) if limits else None

    def underwriter(self, name: str) -> Underwriter | None:
        for person in self.underwriters:
            if person.name.lower() == name.strip().lower():
                return person
        return None


def _as_list(data: dict[str, Any], key: str) -> list:
    value = data.get(key) or []
    if not isinstance(value, list):
        raise ChecklistError(f"'{key}' must be a list")
    return value


def load_checklist(path: Path) -> Checklist:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ChecklistError(f"cannot read checklist {path}: {exc.strerror}") from exc
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        raise ChecklistError(f"{path}: invalid YAML ({exc})") from exc
    if not isinstance(data, dict):
        raise ChecklistError(f"{path}: the checklist must be a mapping")

    required_fields = [str(f) for f in _as_list(data, "required_fields")]
    unknown = [f for f in required_fields if f not in FIELD_SPECS]
    if unknown:
        raise ChecklistError(f"unknown required field(s): {', '.join(unknown)}. Known: {', '.join(FIELD_SPECS)}")

    documents: dict[str, str] = {}
    for entry in _as_list(data, "required_documents"):
        if isinstance(entry, str):
            kind, label = entry, entry.replace("_", " ")
        elif isinstance(entry, dict) and "kind" in entry:
            kind, label = str(entry["kind"]), str(entry.get("label", entry["kind"]))
        else:
            raise ChecklistError("each required_documents entry needs a 'kind'")
        if kind not in DOCUMENT_KINDS:
            raise ChecklistError(f"unknown document kind '{kind}'. Known: {', '.join(DOCUMENT_KINDS)}")
        documents[kind] = label

    rules = data.get("rules") or {}
    appetite = data.get("appetite") or {}
    if not isinstance(rules, dict) or not isinstance(appetite, dict):
        raise ChecklistError("'rules' and 'appetite' must be mappings")

    underwriters = []
    for entry in _as_list(data, "authority"):
        if not isinstance(entry, dict) or "name" not in entry or "max_tiv" not in entry:
            raise ChecklistError("each authority entry needs 'name' and 'max_tiv'")
        underwriters.append(
            Underwriter(str(entry["name"]), float(entry["max_tiv"]), str(entry.get("role", "underwriter")))
        )

    aliases = data.get("field_aliases") or {}
    if not isinstance(aliases, dict):
        raise ChecklistError("'field_aliases' must map a field name to a list of labels")
    for name in aliases:
        if name not in FIELD_SPECS:
            raise ChecklistError(f"field_aliases: unknown field '{name}'")

    def opt_float(key: str) -> float | None:
        value = rules.get(key)
        return float(value) if value is not None else None

    try:
        return Checklist(
            name=str(data.get("name", path.stem)),
            version=str(data.get("version", "unversioned")),
            sha256=hashlib.sha256(raw).hexdigest(),
            required_fields=required_fields,
            required_documents=documents,
            min_notice_days=int(rules.get("min_notice_days", 15)),
            loss_years_required=int(rules.get("loss_years_required", 5)),
            loss_runs_max_age_days=int(rules.get("loss_runs_max_age_days", 90)),
            tiv_tolerance_pct=float(rules.get("tiv_tolerance_pct", 5.0)),
            review_year_built_before=int(rules.get("review_year_built_before", 1970)),
            unsprinklered_tiv_limit=opt_float("unsprinklered_tiv_limit"),
            large_loss_year=opt_float("large_loss_year"),
            max_claims=int(rules["max_claims"]) if rules.get("max_claims") is not None else None,
            allowed_states=[str(s).upper() for s in appetite.get("states") or []],
            excluded_occupancies=[str(s).lower() for s in appetite.get("excluded_occupancies") or []],
            referral_occupancies=[str(s).lower() for s in appetite.get("referral_occupancies") or []],
            underwriters=underwriters,
            field_aliases={k: [str(v) for v in vs] for k, vs in aliases.items()},
        )
    except (TypeError, ValueError) as exc:
        raise ChecklistError(f"{path}: a rule has the wrong type ({exc})") from exc
