"""The review queue and its append-only, hash-chained audit log.

The intake only ever proposes. Every status change after intake is a decision
by a named underwriter, checked against their authority, and written to the log.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .checklist import Checklist
from .models import GAP, OUTSIDE_APPETITE, Case
from .parsing import format_money

GENESIS = "0" * 64
PENDING = "pending"
INFO_REQUESTED = "info-requested"
APPROVED = "approved"
DECLINED = "declined"
OPEN_STATUSES = (PENDING, INFO_REQUESTED)
ACTIONS = {"approve": APPROVED, "decline": DECLINED, "request-info": INFO_REQUESTED}


class DecisionError(Exception):
    """A decision was refused (unknown case, no authority, missing reason...)."""


class StoreError(Exception):
    """The queue folder is unreadable or corrupt."""


def _canonical(data: dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def entry_hash(entry: dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(_canonical(body)).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class VerifyResult:
    entries: int
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


class Store:
    def __init__(self, root: Path, clock: Callable[[], str] = _utc_now):
        self.root = root
        self.clock = clock
        self.queue_path = root / "queue.json"
        self.log_path = root / "audit.jsonl"

    # --- reading -------------------------------------------------------

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.queue_path.exists():
            return {}
        try:
            data = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StoreError(f"cannot read {self.queue_path}: {exc}") from exc
        if not isinstance(data, dict):
            raise StoreError(f"{self.queue_path} is not a mapping of cases")
        return data

    def get(self, case_id: str) -> dict[str, Any]:
        records = self.load()
        if case_id not in records:
            known = ", ".join(sorted(records)) or "none"
            raise DecisionError(f"no case '{case_id}' in the queue (cases: {known})")
        return records[case_id]

    def entries(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        out = []
        for number, line in enumerate(self.log_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise StoreError(f"{self.log_path}:{number} is not valid JSON") from exc
        return out

    # --- writing -------------------------------------------------------

    def _save(self, records: dict[str, dict[str, Any]]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.queue_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(records, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.queue_path)

    def _append(self, case_id: str, event: str, actor: str, details: dict[str, Any]) -> dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        existing = self.entries()
        prev = existing[-1]["hash"] if existing else GENESIS
        entry = {
            "seq": len(existing) + 1,
            "at": self.clock(),
            "case": case_id,
            "event": event,
            "actor": actor,
            "details": details,
            "prev": prev,
        }
        entry["hash"] = entry_hash(entry)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        return entry

    def intake(self, case: Case, checklist: Checklist) -> str:
        """Queue a case. Returns 'new', 'unchanged', 'resubmitted' (the pack changed, so it reopens)
        or 'reassessed' (same pack, changed checklist, still open)."""
        records = self.load()
        existing = records.get(case.case_id)
        same_pack = bool(existing) and existing["pack_sha256"] == case.pack_sha256
        if same_pack and (
            existing.get("checklist_sha256") == checklist.sha256 or existing["status"] not in OPEN_STATUSES
        ):
            return "unchanged"
        if same_pack:
            event, revision, status = "reassessed", existing["revision"], existing["status"]
        elif existing:
            event, revision, status = "resubmitted", existing["revision"] + 1, PENDING
        else:
            event, revision, status = "intake", 1, PENDING
        records[case.case_id] = {
            "case_id": case.case_id,
            "status": status,
            "revision": revision,
            "pack_sha256": case.pack_sha256,
            "checklist_sha256": checklist.sha256,
            "route": case.route,
            "queued_at": existing["queued_at"] if same_pack else self.clock(),
            "case": case.to_dict(),
            "decisions": existing.get("decisions", []) if existing else [],
        }
        self._append(
            case.case_id,
            event,
            f"uw-intake {__version__}",
            {
                "revision": revision,
                "pack_sha256": case.pack_sha256,
                "checklist": f"{checklist.name} {checklist.version}",
                "checklist_sha256": checklist.sha256,
                "route": case.route,
                "findings": {sev: case.count(sev) for sev in (OUTSIDE_APPETITE, GAP, "refer", "warn")},
                "files": [d.file for d in case.documents],
            },
        )
        self._save(records)
        return "new" if event == "intake" else event

    def decide(
        self,
        case_id: str,
        action: str,
        by: str,
        checklist: Checklist,
        note: str | None = None,
        override: str | None = None,
    ) -> dict[str, Any]:
        if action not in ACTIONS:
            raise DecisionError(f"unknown action '{action}' (use {', '.join(ACTIONS)})")
        records = self.load()
        if case_id not in records:
            raise DecisionError(f"no case '{case_id}' in the queue (cases: {', '.join(sorted(records)) or 'none'})")
        record = records[case_id]
        if record["status"] not in OPEN_STATUSES:
            raise DecisionError(f"{case_id} is already {record['status']}; a changed submission pack reopens it")
        person = checklist.underwriter(by)
        if person is None:
            names = ", ".join(u.name for u in checklist.underwriters) or "nobody (add an 'authority' list)"
            raise DecisionError(f"'{by}' is not on the checklist's authority list ({names})")
        case = record["case"]
        findings = case.get("findings", [])
        open_blockers = [f for f in findings if f["severity"] in (GAP, OUTSIDE_APPETITE)]
        details: dict[str, Any] = {"action": action, "revision": record["revision"], "role": person.role}

        if action == "approve":
            tiv = (case.get("fields", {}).get("total_insured_value") or {}).get("value")
            if tiv is None:
                raise DecisionError(
                    f"{case_id} has no total insured value, so authority can't be checked; it can't be approved"
                )
            if tiv > person.authority_tiv:
                raise DecisionError(
                    f"{person.name}'s authority is {format_money(person.authority_tiv)}; {case_id} has a total insured value of "
                    f"{format_money(tiv)}. It needs: {case.get('required_authority') or 'a referral above every listed authority'}"
                )
            if open_blockers:
                if not override:
                    codes = ", ".join(f["code"] for f in open_blockers)
                    raise DecisionError(
                        f"{case_id} has {len(open_blockers)} open gap or appetite finding(s) ({codes}); give --override with a reason to approve anyway"
                    )
                details["override"] = override
                details["overridden"] = [f["code"] for f in open_blockers]
            referrals = [f["code"] for f in findings if f["severity"] == "refer"]
            if referrals and not (note and note.strip()):
                raise DecisionError(
                    f"{case_id} has referral point(s) ({', '.join(referrals)}); give --note with how they were reviewed"
                )
            if referrals:
                details["referrals_reviewed"] = referrals
            details["authority_tiv"] = person.authority_tiv
            details["tiv"] = tiv
        elif action == "decline" and not (note and note.strip()):
            raise DecisionError("a decline needs a --note with the reason")
        elif action == "request-info":
            follow_up = case.get("follow_up")
            if follow_up:
                details["follow_up_sha256"] = hashlib.sha256(follow_up.encode()).hexdigest()
        if note:
            details["note"] = note.strip()

        entry = self._append(case_id, "decision", person.name, details)
        record["status"] = ACTIONS[action]
        record["decisions"].append({"seq": entry["seq"], "at": entry["at"], "by": person.name, **details})
        self._save(records)
        return entry

    # --- checking ------------------------------------------------------

    def verify(self) -> VerifyResult:
        """Recompute the hash chain and check that the queue matches the log."""
        try:
            entries = self.entries()
        except StoreError as exc:
            return VerifyResult(0, [str(exc)])
        result = VerifyResult(len(entries))
        prev = GENESIS
        expected: dict[str, dict[str, Any]] = {}
        for index, entry in enumerate(entries, start=1):
            if entry.get("seq") != index:
                result.problems.append(f"entry {index}: sequence number is {entry.get('seq')}, expected {index}")
            if entry.get("prev") != prev:
                result.problems.append(f"entry {index}: 'prev' does not match the hash of entry {index - 1}")
            if entry_hash(entry) != entry.get("hash"):
                result.problems.append(f"entry {index}: content does not match its hash (edited after it was written)")
            prev = entry.get("hash", "")
            case_id = entry.get("case")
            details = entry.get("details", {})
            if entry.get("event") in ("intake", "resubmitted"):
                expected[case_id] = {"status": PENDING, "pack_sha256": details.get("pack_sha256")}
            elif entry.get("event") == "decision" and case_id in expected:
                expected[case_id]["status"] = ACTIONS.get(details.get("action"), "?")
        try:
            records = self.load()
        except StoreError as exc:
            result.problems.append(str(exc))
            return result
        for case_id, record in sorted(records.items()):
            want = expected.get(case_id)
            if want is None:
                result.problems.append(f"{case_id}: in the queue but never logged")
                continue
            if record.get("status") != want["status"]:
                result.problems.append(
                    f"{case_id}: queue says '{record.get('status')}', the log says '{want['status']}'"
                )
            if record.get("pack_sha256") != want["pack_sha256"]:
                result.problems.append(f"{case_id}: queue pack hash differs from the logged one")
        for case_id in sorted(set(expected) - set(records)):
            result.problems.append(f"{case_id}: logged but missing from the queue")
        return result
