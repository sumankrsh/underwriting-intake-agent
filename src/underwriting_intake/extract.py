"""Classify each file in a submission pack and pull candidate field values out of it.

Everything here is deterministic: labelled lines ("Named Insured: ..."), email
headers, and the columns of schedule-of-values and loss-run CSVs. Every value
keeps the file, line and text it came from.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .models import Candidate, Evidence
from .parsing import (
    SourceFile,
    normalise_key,
    parse_date,
    parse_email_date,
    parse_int,
    parse_money,
    parse_yes_no,
    read_csv_rows,
)

US_STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH "
    "OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)

PLACEHOLDERS = re.compile(
    r"^(tbd|tba|tbc|n/?a|none provided|not provided|to follow|see attached|pending|unknown|\?+|-+|_+)\.?$",
    re.IGNORECASE,
)


def parse_state(text: str) -> str | None:
    text = text.strip()
    if text.upper() in US_STATES:
        return text.upper()
    match = re.search(r",\s*([A-Z]{2})\s+\d{5}(?:-\d{4})?\b", text)
    if match and match.group(1) in US_STATES:
        return match.group(1)
    return None


def _text(value: str) -> str | None:
    value = re.sub(r"\s+", " ", value).strip()
    return value or None


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    labels: tuple[str, ...]
    parse: Callable[[str], Any]
    kind: str = "text"  # text, money, date, int, yesno, state


FIELD_SPECS: dict[str, FieldSpec] = {
    spec.name: spec
    for spec in [
        FieldSpec(
            "insured_name",
            "Named insured",
            ("named insured", "insured name", "insured", "applicant", "applicant name", "business name"),
            _text,
        ),
        FieldSpec("broker", "Broker", ("broker", "brokerage", "agency", "producer", "broker name"), _text),
        FieldSpec("broker_contact", "Broker contact", ("broker contact", "contact", "producer contact"), _text),
        FieldSpec("received_date", "Received", ("received", "date received", "received date"), parse_date, "date"),
        FieldSpec(
            "line_of_business",
            "Line of business",
            ("line of business", "coverage requested", "coverage", "product"),
            _text,
        ),
        FieldSpec(
            "effective_date",
            "Effective date",
            ("effective date", "proposed effective date", "inception date", "inception", "policy period from"),
            parse_date,
            "date",
        ),
        FieldSpec(
            "expiry_date",
            "Expiry date",
            ("expiration date", "expiry date", "expiry", "policy period to"),
            parse_date,
            "date",
        ),
        FieldSpec("mailing_address", "Mailing address", ("mailing address", "address", "premises address"), _text),
        FieldSpec("address_state", "State", ("state", "premises state", "mailing state"), parse_state, "state"),
        FieldSpec(
            "occupancy",
            "Occupancy",
            ("occupancy", "nature of business", "description of operations", "business description", "operations"),
            _text,
        ),
        FieldSpec("naics", "NAICS code", ("naics", "naics code"), _text),
        FieldSpec("construction", "Construction", ("construction", "construction type"), _text),
        FieldSpec("year_built", "Year built (oldest)", ("year built", "year of construction"), parse_int, "int"),
        FieldSpec(
            "building_updates",
            "Building updates",
            ("building updates", "updates", "roof, wiring and plumbing updates", "roof updated"),
            _text,
        ),
        FieldSpec(
            "sprinklered", "Sprinklered", ("sprinklered", "sprinkler", "sprinkler system"), parse_yes_no, "yesno"
        ),
        FieldSpec(
            "total_insured_value",
            "Total insured value",
            ("total insured value", "tiv", "total values", "total insured values"),
            parse_money,
            "money",
        ),
        FieldSpec("locations", "Locations", ("number of locations", "locations"), parse_int, "int"),
        FieldSpec(
            "requested_limit", "Requested limit", ("requested limit", "limit requested", "limit"), parse_money, "money"
        ),
        FieldSpec("deductible", "Deductible", ("deductible", "requested deductible"), parse_money, "money"),
        FieldSpec(
            "annual_revenue", "Annual revenue", ("annual revenue", "revenue", "gross sales"), parse_money, "money"
        ),
        FieldSpec("employees", "Employees", ("employees", "number of employees"), parse_int, "int"),
        FieldSpec("prior_carrier", "Prior carrier", ("prior carrier", "current carrier", "incumbent carrier"), _text),
        FieldSpec(
            "signed_by",
            "Application signed by",
            ("signed by", "applicant signature", "signature"),
            _text,
        ),
        FieldSpec("loss_years", "Loss history years", (), parse_int, "int"),
        FieldSpec("loss_claims", "Claims in loss history", (), parse_int, "int"),
        FieldSpec("loss_incurred", "Total incurred losses", (), parse_money, "money"),
        FieldSpec("largest_year_incurred", "Largest year incurred", (), parse_money, "money"),
        FieldSpec(
            "loss_valued_as_of", "Loss runs valued as of", ("valued as of", "valuation date"), parse_date, "date"
        ),
    ]
}

# CSV column aliases
SOV_VALUE_COLUMNS = ("building_value", "building", "contents_value", "contents", "bi_value", "business_income", "tiv")
SOV_TOTAL_COLUMNS = ("tiv", "total_insured_value", "total_value", "total")
LOSS_YEAR_COLUMNS = ("policy_year", "year", "policy_period")
LOSS_CLAIM_COLUMNS = ("claims", "claim_count", "number_of_claims")
LOSS_INCURRED_COLUMNS = ("incurred", "total_incurred", "incurred_total")
LOSS_VALUED_COLUMNS = ("valued_as_of", "valuation_date", "as_of")


def build_label_index(extra_aliases: dict[str, list[str]] | None = None) -> list[tuple[str, str]]:
    """(label, field) pairs, longest label first so 'named insured' beats 'insured'."""
    pairs = [(label, spec.name) for spec in FIELD_SPECS.values() for label in spec.labels]
    for name, labels in (extra_aliases or {}).items():
        pairs.extend((label.lower(), name) for label in labels)
    return sorted(set(pairs), key=lambda p: -len(p[0]))


_LABEL_LINE = re.compile(r"^\s*(?:\d+[.)]\s*)?([A-Za-z][A-Za-z ,/&()'-]{1,60}?)\s*[:]\s*(.*?)\s*$")


# --- classification -------------------------------------------------------


def classify(source: SourceFile, label_index: list[tuple[str, str]]) -> str:
    """One of: email, application, sov, loss_runs, other."""
    name = source.name.lower()
    if source.suffix == ".csv":
        rows = read_csv_rows(source)
        headers = set(rows[0][1]) if rows else set()
        if headers & set(LOSS_INCURRED_COLUMNS) or headers & set(LOSS_CLAIM_COLUMNS):
            return "loss_runs"
        if headers & set(SOV_VALUE_COLUMNS) or headers & set(SOV_TOTAL_COLUMNS):
            return "sov"
        return "other"
    head = [line.strip().lower() for line in source.lines[:12]]
    if source.suffix == ".eml" or (
        any(h.startswith("from:") for h in head) and any(h.startswith("subject:") for h in head)
    ):
        return "email"
    if "loss run" in name or "loss_run" in name or any("loss run" in h for h in head):
        return "loss_runs"
    if "application" in name or any("application" in h for h in head):
        return "application"
    if len(list(_labelled_lines(source, label_index))) >= 4:
        return "application"
    return "other"


# --- extraction -----------------------------------------------------------


def _labelled_lines(source: SourceFile, label_index: list[tuple[str, str]]):
    for number, line in enumerate(source.lines, start=1):
        match = _LABEL_LINE.match(line)
        if not match:
            continue
        label = re.sub(r"\s+", " ", match.group(1).strip().lower())
        for alias, name in label_index:
            if label == alias:
                yield number, name, alias, match.group(2), line.strip()
                break


def extract_labelled(source: SourceFile, label_index: list[tuple[str, str]]) -> tuple[list[Candidate], list[Candidate]]:
    """Values from 'Label: value' lines. Returns (candidates, placeholders)."""
    found: list[Candidate] = []
    placeholders: list[Candidate] = []
    for number, name, alias, raw, line in _labelled_lines(source, label_index):
        evidence = Evidence(source.name, number, line, f"label '{alias}'")
        raw = raw.strip()
        if not raw:
            continue
        if PLACEHOLDERS.match(raw):
            placeholders.append(Candidate(name, raw, evidence))
            continue
        spec = FIELD_SPECS.get(name)
        value = spec.parse(raw) if spec else _text(raw)
        if value is None and spec and spec.name == "address_state":
            continue
        if value is None:
            placeholders.append(Candidate(name, raw, evidence))
            continue
        found.append(Candidate(name, value, evidence))
        if name == "mailing_address":
            state = parse_state(raw)
            if state:
                found.append(Candidate("address_state", state, Evidence(source.name, number, line, "state in address")))
    return found, placeholders


_FROM = re.compile(r"^from:\s*(.+)$", re.IGNORECASE)
_DATE = re.compile(r"^date:\s*(.+)$", re.IGNORECASE)


def extract_email(source: SourceFile, label_index: list[tuple[str, str]]) -> tuple[list[Candidate], list[Candidate]]:
    found, placeholders = extract_labelled(source, label_index)
    found = [c for c in found if c.field not in ("broker_contact", "received_date")]
    for number, line in enumerate(source.lines[:20], start=1):
        stripped = line.strip()
        if match := _FROM.match(stripped):
            found.append(
                Candidate(
                    "broker_contact",
                    match.group(1).strip(),
                    Evidence(source.name, number, stripped, "email From header"),
                )
            )
        elif match := _DATE.match(stripped):
            when = parse_email_date(match.group(1))
            if when:
                found.append(
                    Candidate("received_date", when, Evidence(source.name, number, stripped, "email Date header"))
                )
    return found, placeholders


def _column(row: dict[str, str], names: tuple[str, ...]) -> str | None:
    for name in names:
        if row.get(name):
            return row[name]
    return None


def extract_sov(source: SourceFile) -> list[Candidate]:
    rows = read_csv_rows(source)
    if not rows:
        return []
    total = 0.0
    years: list[tuple[int, int]] = []
    sprinklers: list[str] = []
    states: dict[str, int] = {}
    constructions: list[str] = []
    for number, row in rows:
        row_total = parse_money(_column(row, SOV_TOTAL_COLUMNS) or "")
        if row_total is None:
            row_total = sum(parse_money(row[c]) or 0.0 for c in SOV_VALUE_COLUMNS if row.get(c) and c != "tiv")
        total += row_total
        if (year := parse_int(row.get("year_built", ""))) is not None:
            years.append((year, number))
        if (sprinkler := parse_yes_no(row.get("sprinklered", "") or row.get("sprinkler", ""))) is not None:
            sprinklers.append(sprinkler)
        if (state := parse_state(row.get("state", ""))) is not None:
            states.setdefault(state, number)
        if row.get("construction"):
            constructions.append(row["construction"])
    first, last = rows[0][0], rows[-1][0]
    span = f"rows {first}-{last}" if first != last else f"row {first}"

    def ev(method: str, line: int | None = None, text: str | None = None) -> Evidence:
        return Evidence(source.name, line, text or span, method)

    out = [
        Candidate("total_insured_value", total, ev(f"sum of {len(rows)} SOV rows")),
        Candidate("locations", len(rows), ev(f"count of {len(rows)} SOV rows")),
    ]
    if years:
        oldest, line = min(years)
        out.append(
            Candidate("year_built", oldest, ev("oldest year_built in SOV", line, source.lines[line - 1].strip()))
        )
    if sprinklers:
        agg = (
            "yes" if all(s == "yes" for s in sprinklers) else "no" if all(s == "no" for s in sprinklers) else "partial"
        )
        out.append(Candidate("sprinklered", agg, ev(f"sprinklered column across {len(sprinklers)} rows")))
    for state, line in states.items():
        out.append(Candidate("address_state", state, ev("SOV state column", line, source.lines[line - 1].strip())))
    if constructions:
        distinct = sorted(set(constructions))
        out.append(Candidate("construction", ", ".join(distinct), ev("SOV construction column")))
    return out


def extract_loss_runs(source: SourceFile, label_index: list[tuple[str, str]]) -> list[Candidate]:
    if source.suffix != ".csv":
        found, _ = extract_labelled(source, label_index)
        return [c for c in found if c.field == "loss_valued_as_of"]
    rows = read_csv_rows(source)
    if not rows:
        return []
    years: dict[str, float] = {}
    claims = 0
    incurred = 0.0
    valued: list[tuple[Any, int]] = []
    for number, row in rows:
        year = _column(row, LOSS_YEAR_COLUMNS) or f"row {number}"
        row_incurred = parse_money(_column(row, LOSS_INCURRED_COLUMNS) or "") or 0.0
        years[year] = years.get(year, 0.0) + row_incurred
        incurred += row_incurred
        claims += parse_int(_column(row, LOSS_CLAIM_COLUMNS) or "") or 0
        if (when := parse_date(_column(row, LOSS_VALUED_COLUMNS) or "")) is not None:
            valued.append((when, number))
    span = f"rows {rows[0][0]}-{rows[-1][0]}" if len(rows) > 1 else f"row {rows[0][0]}"
    out = [
        Candidate("loss_years", len(years), Evidence(source.name, None, span, f"{len(years)} distinct policy years")),
        Candidate("loss_claims", claims, Evidence(source.name, None, span, "sum of claims column")),
        Candidate("loss_incurred", incurred, Evidence(source.name, None, span, "sum of incurred column")),
        Candidate(
            "largest_year_incurred",
            max(years.values()),
            Evidence(source.name, None, span, "largest policy-year incurred"),
        ),
    ]
    if valued:
        when, line = max(valued)
        out.append(
            Candidate(
                "loss_valued_as_of",
                when,
                Evidence(source.name, line, source.lines[line - 1].strip(), "latest valued_as_of"),
            )
        )
    return out


def extract(
    source: SourceFile, kind: str, label_index: list[tuple[str, str]]
) -> tuple[list[Candidate], list[Candidate]]:
    """Candidates and placeholder answers from one file, by document kind."""
    if kind == "email":
        return extract_email(source, label_index)
    if kind == "sov":
        return extract_sov(source), []
    if kind == "loss_runs":
        return extract_loss_runs(source, label_index), []
    if kind == "application":
        return extract_labelled(source, label_index)
    return [], []


def field_label(name: str) -> str:
    spec = FIELD_SPECS.get(name)
    return spec.label if spec else name.replace("_", " ").capitalize()


def field_kind(name: str) -> str:
    spec = FIELD_SPECS.get(name)
    return spec.kind if spec else "text"


__all__ = [
    "FIELD_SPECS",
    "build_label_index",
    "classify",
    "extract",
    "field_kind",
    "field_label",
    "normalise_key",
    "parse_state",
]
