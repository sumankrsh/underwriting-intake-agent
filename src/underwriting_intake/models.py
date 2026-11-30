"""Data shapes shared by extraction, assessment, the queue and the reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Severity of a finding, most serious first.
OUTSIDE_APPETITE = "outside-appetite"
GAP = "gap"
REFER = "refer"
WARN = "warn"
SEVERITIES = (OUTSIDE_APPETITE, GAP, REFER, WARN)

# Routes the intake proposes. A named underwriter always makes the decision.
ROUTE_OUTSIDE = "outside-appetite"
ROUTE_NEEDS_INFO = "needs-info"
ROUTE_REFER = "refer"
ROUTE_READY = "ready"
ROUTES = (ROUTE_OUTSIDE, ROUTE_NEEDS_INFO, ROUTE_REFER, ROUTE_READY)


@dataclass
class Evidence:
    """Where a value came from: the file, the line and the text on that line."""

    file: str
    line: int | None
    text: str
    method: str

    def where(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file


@dataclass
class Candidate:
    """One value for a field, read from one place."""

    field: str
    value: Any
    evidence: Evidence


@dataclass
class FieldValue:
    """The value the intake settled on for a field, and any values that disagree with it."""

    name: str
    label: str
    value: Any
    evidence: Evidence
    others: list[Candidate] = field(default_factory=list)


@dataclass
class Finding:
    code: str
    severity: str
    message: str
    ask: str | None = None  # what to ask the broker for, when this is a gap
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Document:
    file: str
    kind: str
    sha256: str
    lines: int


@dataclass
class Case:
    case_id: str
    pack: str
    pack_sha256: str
    checklist: str
    checklist_version: str
    documents: list[Document]
    fields: dict[str, FieldValue]
    findings: list[Finding]
    route: str
    route_reason: str
    required_authority: str | None
    follow_up: str | None
    unreadable: list[str] = field(default_factory=list)

    def value(self, name: str) -> Any:
        found = self.fields.get(name)
        return found.value if found else None

    def count(self, severity: str) -> int:
        return sum(1 for f in self.findings if f.severity == severity)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["fields"] = {k: _jsonable_field(v) for k, v in self.fields.items()}
        return data


def _jsonable_field(fv: FieldValue) -> dict[str, Any]:
    data = asdict(fv)
    data["value"] = _jsonable(fv.value)
    for other in data["others"]:
        other["value"] = _jsonable(other["value"])
    return data


def _jsonable(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
