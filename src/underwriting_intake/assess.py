"""Turn one submission pack into a case: settled fields, findings, a proposed route and a broker follow-up."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

from .checklist import Checklist
from .extract import FIELD_SPECS, build_label_index, classify, extract, field_kind, field_label
from .models import (
    GAP,
    OUTSIDE_APPETITE,
    REFER,
    ROUTE_NEEDS_INFO,
    ROUTE_OUTSIDE,
    ROUTE_READY,
    ROUTE_REFER,
    WARN,
    Candidate,
    Case,
    Document,
    Evidence,
    FieldValue,
    Finding,
)
from .parsing import ReadError, format_money, read_file

# Which document kind wins when several give a value for the same field.
_DEFAULT_PRIORITY = ("application", "email", "sov", "loss_runs")
_PRIORITY = {
    "total_insured_value": ("sov", "application", "email"),
    "locations": ("sov", "application", "email"),
    "year_built": ("sov", "application"),
    "sprinklered": ("sov", "application"),
    "broker_contact": ("email", "application"),
    "received_date": ("email", "application"),
}
# Fields where differing values are expected (several locations, free text), so no conflict is raised.
_NO_CONFLICT = {"address_state", "construction", "occupancy", "mailing_address", "broker_contact", "building_updates"}


def list_packs(path: Path) -> list[Path]:
    """A pack is a folder of files. `path` is one pack, or a folder of packs."""
    if not path.is_dir():
        raise FileNotFoundError(f"{path} is not a folder")
    subdirs = sorted(p for p in path.iterdir() if p.is_dir() and not p.name.startswith("."))
    if subdirs:
        return subdirs
    return [path]


def pack_files(pack: Path) -> list[Path]:
    return sorted(p for p in pack.iterdir() if p.is_file() and not p.name.startswith("."))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _norm_text(value: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", str(value).lower())
    text = re.sub(r"\b(inc|llc|ltd|co|corp|company|the)\b", " ", text)
    return " ".join(text.split())


def _agrees(kind: str, a, b, tolerance_pct: float) -> bool:
    if kind == "money":
        if not a and not b:
            return True
        base = max(abs(a), abs(b))
        return abs(a - b) <= base * tolerance_pct / 100.0
    if kind == "text":
        return _norm_text(a) == _norm_text(b)
    return a == b


def _show(name: str, value) -> str:
    kind = field_kind(name)
    if value is None:
        return "-"
    if kind == "money":
        return format_money(value)
    if kind == "date":
        return value.isoformat()
    return str(value)


def assess_pack(pack: Path, checklist: Checklist) -> Case:
    label_index = build_label_index(checklist.field_aliases)
    documents: list[Document] = []
    candidates: dict[str, list[tuple[str, Candidate]]] = {}
    placeholders: dict[str, Candidate] = {}
    unreadable: list[str] = []
    findings: list[Finding] = []
    digest = hashlib.sha256()

    files = pack_files(pack)
    for path in files:
        file_hash = sha256_file(path)
        digest.update(f"{path.name}\0{file_hash}\n".encode())
        try:
            source = read_file(path)
        except ReadError as exc:
            unreadable.append(path.name)
            findings.append(Finding("unreadable-file", GAP, str(exc), ask=f"A readable copy of {path.name}."))
            documents.append(Document(path.name, "unreadable", file_hash, 0))
            continue
        kind = classify(source, label_index)
        documents.append(Document(path.name, kind, file_hash, len(source.lines)))
        found, holes = extract(source, kind, label_index)
        for cand in found:
            candidates.setdefault(cand.field, []).append((kind, cand))
        for hole in holes:
            placeholders.setdefault(hole.field, hole)

    fields: dict[str, FieldValue] = {}
    for name, items in candidates.items():
        order = _PRIORITY.get(name, _DEFAULT_PRIORITY)
        items.sort(key=lambda item: order.index(item[0]) if item[0] in order else len(order))
        primary = items[0][1]
        fields[name] = FieldValue(name, field_label(name), primary.value, primary.evidence, [c for _, c in items[1:]])

    case = Case(
        case_id=pack.name,
        pack=str(pack),
        pack_sha256=digest.hexdigest(),
        checklist=checklist.name,
        checklist_version=checklist.version,
        documents=documents,
        fields=fields,
        findings=findings,
        route=ROUTE_READY,
        route_reason="",
        required_authority=None,
        follow_up=None,
        unreadable=unreadable,
    )
    if not files:
        findings.append(
            Finding("empty-pack", GAP, "The submission folder has no files.", ask="The submission documents.")
        )
    _check_documents(case, checklist)
    _check_fields(case, checklist, placeholders)
    _check_conflicts(case, checklist)
    _check_dates(case, checklist)
    _check_losses(case, checklist)
    _check_risk(case, checklist)
    _check_appetite(case, checklist, candidates)
    _check_authority(case, checklist)
    _route(case)
    case.follow_up = draft_follow_up(case)
    return case


def _check_documents(case: Case, checklist: Checklist) -> None:
    kinds = {d.kind for d in case.documents}
    for kind, label in checklist.required_documents.items():
        if kind not in kinds:
            case.findings.append(
                Finding(
                    f"missing-document:{kind}", GAP, f"No {label} in the pack.", ask=f"{label[:1].upper()}{label[1:]}."
                )
            )


_ASKS = {
    "sprinklered": "Whether each building is sprinklered",
    "signed_by": "A signed and dated application",
    "address_state": "The state of each location",
    "year_built": "The year each building was built",
    "construction": "The construction type of each building",
    "broker_contact": "A contact name and email for this submission",
    "occupancy": "A description of the operations at each location",
}


def _ask(name: str) -> str:
    return _ASKS.get(name, f"The {field_label(name).lower()}")


def _check_fields(case: Case, checklist: Checklist, placeholders: dict[str, Candidate]) -> None:
    for name in checklist.required_fields:
        if name in case.fields:
            continue
        label = field_label(name)
        hole = placeholders.get(name)
        if hole:
            case.findings.append(
                Finding(
                    f"missing-field:{name}",
                    GAP,
                    f"{label} is given as '{hole.value}' at {hole.evidence.where()}.",
                    ask=f"{_ask(name)} (the application says '{hole.value}').",
                    evidence=[hole.evidence],
                )
            )
        else:
            case.findings.append(
                Finding(f"missing-field:{name}", GAP, f"{label} was not found in any document.", ask=f"{_ask(name)}.")
            )


def _check_conflicts(case: Case, checklist: Checklist) -> None:
    for name, fv in case.fields.items():
        if name in _NO_CONFLICT or not fv.others:
            continue
        kind = field_kind(name)
        disagree = [o for o in fv.others if not _agrees(kind, fv.value, o.value, checklist.tiv_tolerance_pct)]
        if not disagree:
            continue
        parts = [f"{_show(name, fv.value)} ({fv.evidence.where()}, {fv.evidence.method})"]
        parts += [f"{_show(name, o.value)} ({o.evidence.where()}, {o.evidence.method})" for o in disagree]
        note = f", beyond the {checklist.tiv_tolerance_pct:g}% tolerance" if kind == "money" else ""
        case.findings.append(
            Finding(
                f"conflict:{name}",
                GAP,
                f"{fv.label} disagrees between documents{note}: " + " vs ".join(parts) + ".",
                ask=f"Confirm the {fv.label.lower()}: the documents give "
                + " and ".join([_show(name, fv.value)] + [_show(name, o.value) for o in disagree])
                + ".",
                evidence=[fv.evidence] + [o.evidence for o in disagree],
            )
        )


def _check_dates(case: Case, checklist: Checklist) -> None:
    received: date | None = case.value("received_date")
    effective: date | None = case.value("effective_date")
    expiry: date | None = case.value("expiry_date")
    if received is None:
        case.findings.append(
            Finding("no-received-date", WARN, "No received date found, so notice and loss-run age checks were skipped.")
        )
    if effective and expiry and expiry <= effective:
        case.findings.append(
            Finding(
                "expiry-before-effective",
                GAP,
                f"Expiry {expiry} is not after effective date {effective}.",
                ask="The correct policy period.",
                evidence=[case.fields["expiry_date"].evidence],
            )
        )
    if received and effective:
        notice = (effective - received).days
        ev = [case.fields["effective_date"].evidence]
        if notice < 0:
            case.findings.append(
                Finding(
                    "effective-in-past",
                    GAP,
                    f"Effective date {effective} is {-notice} days before the submission was received ({received}).",
                    ask="The intended effective date (the one given has already passed).",
                    evidence=ev,
                )
            )
        elif notice < checklist.min_notice_days:
            case.findings.append(
                Finding(
                    "short-notice",
                    WARN,
                    f"Short notice: {notice} days between receipt ({received}) and inception ({effective}); the guideline is {checklist.min_notice_days}.",
                    evidence=ev,
                )
            )
    valued: date | None = case.value("loss_valued_as_of")
    if received and valued and "loss_runs" in {d.kind for d in case.documents}:
        age = (received - valued).days
        if age > checklist.loss_runs_max_age_days:
            case.findings.append(
                Finding(
                    "stale-loss-runs",
                    GAP,
                    f"Loss runs are valued as of {valued}, {age} days before receipt; the limit is {checklist.loss_runs_max_age_days}.",
                    ask=f"Loss runs valued within the last {checklist.loss_runs_max_age_days} days.",
                    evidence=[case.fields["loss_valued_as_of"].evidence],
                )
            )


def _check_losses(case: Case, checklist: Checklist) -> None:
    if "loss_runs" not in {d.kind for d in case.documents}:
        return
    years = case.value("loss_years")
    if years is None:
        case.findings.append(
            Finding(
                "loss-runs-unread",
                GAP,
                "Loss runs are present but no policy years could be read (CSV loss runs are read; text and PDF loss runs are not).",
                ask="Loss runs as a CSV with policy_year, claims and incurred columns.",
            )
        )
        return
    if years < checklist.loss_years_required:
        case.findings.append(
            Finding(
                "short-loss-history",
                GAP,
                f"Loss runs cover {years} policy years; the checklist needs {checklist.loss_years_required}.",
                ask=f"Loss runs for the full {checklist.loss_years_required} years (we have {years}).",
                evidence=[case.fields["loss_years"].evidence],
            )
        )
    if case.value("loss_valued_as_of") is None:
        case.findings.append(Finding("no-valuation-date", WARN, "Loss runs carry no valuation date."))
    largest = case.value("largest_year_incurred")
    if checklist.large_loss_year is not None and largest is not None and largest > checklist.large_loss_year:
        case.findings.append(
            Finding(
                "large-loss-year",
                REFER,
                f"A policy year has {format_money(largest)} incurred, above the {format_money(checklist.large_loss_year)} referral point.",
                evidence=[case.fields["largest_year_incurred"].evidence],
            )
        )
    claims = case.value("loss_claims")
    if checklist.max_claims is not None and claims is not None and claims > checklist.max_claims:
        case.findings.append(
            Finding(
                "claim-frequency",
                REFER,
                f"{claims} claims in the loss history, above the referral point of {checklist.max_claims}.",
                evidence=[case.fields["loss_claims"].evidence],
            )
        )


def _check_risk(case: Case, checklist: Checklist) -> None:
    year = case.value("year_built")
    if year is not None and year < checklist.review_year_built_before and "building_updates" not in case.fields:
        case.findings.append(
            Finding(
                "old-building",
                GAP,
                f"Oldest building was built in {year} (before {checklist.review_year_built_before}) and no roof, wiring or plumbing updates are given.",
                ask=f"The years the roof, wiring and plumbing were last updated for the building built in {year}.",
                evidence=[case.fields["year_built"].evidence],
            )
        )
    tiv = case.value("total_insured_value")
    sprinklered = case.value("sprinklered")
    limit = checklist.unsprinklered_tiv_limit
    if limit is not None and tiv is not None and sprinklered in ("no", "partial") and tiv > limit:
        case.findings.append(
            Finding(
                "unsprinklered-tiv",
                REFER,
                f"Sprinklered: {sprinklered}, with total insured value {format_money(tiv)} above the {format_money(limit)} guideline.",
                evidence=[case.fields["sprinklered"].evidence],
            )
        )


def _matches(keyword: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(keyword)}", text, re.IGNORECASE) is not None


def _check_appetite(case: Case, checklist: Checklist, candidates: dict[str, list[tuple[str, Candidate]]]) -> None:
    if checklist.allowed_states:
        seen: dict[str, Evidence] = {}
        for _, cand in candidates.get("address_state", []):
            seen.setdefault(cand.value, cand.evidence)
        for state, ev in seen.items():
            if state not in checklist.allowed_states:
                case.findings.append(
                    Finding(
                        f"state:{state}",
                        OUTSIDE_APPETITE,
                        f"A location is in {state}, which is not in the appetite states ({', '.join(checklist.allowed_states)}).",
                        evidence=[ev],
                    )
                )
    occupancy = case.fields.get("occupancy")
    if occupancy:
        for keyword in checklist.excluded_occupancies:
            if _matches(keyword, str(occupancy.value)):
                case.findings.append(
                    Finding(
                        f"excluded-occupancy:{keyword}",
                        OUTSIDE_APPETITE,
                        f"Occupancy '{occupancy.value}' matches the excluded class '{keyword}'.",
                        evidence=[occupancy.evidence],
                    )
                )
        for keyword in checklist.referral_occupancies:
            if _matches(keyword, str(occupancy.value)):
                case.findings.append(
                    Finding(
                        f"referral-occupancy:{keyword}",
                        REFER,
                        f"Occupancy '{occupancy.value}' matches the referral class '{keyword}'.",
                        evidence=[occupancy.evidence],
                    )
                )


def _check_authority(case: Case, checklist: Checklist) -> None:
    tiv = case.value("total_insured_value")
    if tiv is None or not checklist.underwriters:
        return
    able = [u for u in checklist.underwriters if u.authority_tiv >= tiv]
    case.required_authority = ", ".join(u.name for u in able) if able else None
    ev = [case.fields["total_insured_value"].evidence]
    if not able:
        case.findings.append(
            Finding(
                "above-all-authority",
                REFER,
                f"Total insured value {format_money(tiv)} is above every listed authority (highest {format_money(checklist.top_authority)}); nobody on the list can approve it.",
                evidence=ev,
            )
        )
    elif tiv > (checklist.standard_authority or 0):
        case.findings.append(
            Finding(
                "authority",
                REFER,
                f"Total insured value {format_money(tiv)} is above the standard {format_money(checklist.standard_authority)} authority; it needs {case.required_authority}.",
                evidence=ev,
            )
        )


def _route(case: Case) -> None:
    def codes(sev: str) -> list[str]:
        return [f.code for f in case.findings if f.severity == sev]

    if outside := codes(OUTSIDE_APPETITE):
        case.route, case.route_reason = (
            ROUTE_OUTSIDE,
            f"{len(outside)} appetite finding(s); an underwriter confirms the decline",
        )
    elif gaps := codes(GAP):
        case.route, case.route_reason = ROUTE_NEEDS_INFO, f"{len(gaps)} gap(s) to clear with the broker"
    elif refers := codes(REFER):
        case.route, case.route_reason = ROUTE_REFER, f"{len(refers)} referral point(s) for a senior underwriter"
    else:
        case.route, case.route_reason = ROUTE_READY, "complete against the checklist"


def draft_follow_up(case: Case) -> str | None:
    """A plain-text email to the broker listing what is missing. It is a draft and is never sent."""
    asks: list[str] = []
    for finding in case.findings:
        if finding.severity == GAP and finding.ask and finding.ask not in asks:
            asks.append(finding.ask)
    if not asks:
        return None
    contact = case.value("broker_contact") or "the broker"
    name_match = re.match(r'\s*"?([^"<]+?)"?\s*<', str(contact))
    greeting = name_match.group(1).split()[0] if name_match else "there"
    insured = case.value("insured_name") or case.case_id
    lines = [
        f"To: {contact}",
        f"Subject: {case.case_id} {insured}: information needed to review the submission",
        "",
        f"Hi {greeting},",
        "",
        f"Thank you for the submission for {insured}. Before an underwriter can review it, we need:",
        "",
    ]
    lines += [f"{i}. {ask}" for i, ask in enumerate(asks, start=1)]
    lines += ["", "Once we have these, the submission goes to an underwriter for review.", "", "Kind regards,"]
    return "\n".join(lines)


def known_fields() -> list[str]:
    return list(FIELD_SPECS)
