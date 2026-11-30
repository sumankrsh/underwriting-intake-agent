import json

import pytest

from underwriting_intake.assess import assess_pack
from underwriting_intake.store import DecisionError, Store


@pytest.fixture()
def store(tmp_path, packs, checklist, clock):
    s = Store(tmp_path / "queue", clock=clock)
    for pack in sorted(packs.iterdir()):
        s.intake(assess_pack(pack, checklist), checklist)
    return s


def test_intake_is_logged_and_idempotent(store, packs, checklist):
    assert len(store.entries()) == 5
    assert all(r["status"] == "pending" for r in store.load().values())
    assert store.intake(assess_pack(packs / "SUB-1001", checklist), checklist) == "unchanged"
    assert len(store.entries()) == 5
    assert store.verify().ok


def test_authority_is_enforced(store, checklist):
    with pytest.raises(DecisionError, match=r"authority is \$10,000,000"):
        store.decide("SUB-1002", "approve", "Dana Whitfield", checklist, note="reviewed")
    entry = store.decide("SUB-1002", "approve", "Marcus Oyelaran", checklist, note="Loss closed; survey booked")
    assert entry["actor"] == "Marcus Oyelaran"
    assert entry["details"]["referrals_reviewed"] == ["large-loss-year", "referral-occupancy:cold storage", "authority"]
    assert store.load()["SUB-1002"]["status"] == "approved"


def test_only_listed_underwriters_decide(store, checklist):
    with pytest.raises(DecisionError, match="not on the checklist's authority list"):
        store.decide("SUB-1001", "approve", "uw-intake", checklist)


def test_gaps_need_an_override_and_it_is_recorded(store, checklist):
    with pytest.raises(DecisionError, match="--override"):
        store.decide("SUB-1003", "approve", "Dana Whitfield", checklist)
    entry = store.decide("SUB-1003", "approve", "Dana Whitfield", checklist, override="Values confirmed by phone")
    assert entry["details"]["override"] == "Values confirmed by phone"
    assert "missing-document:sov" in entry["details"]["overridden"]


def test_decline_needs_reason_and_closed_cases_stay_closed(store, checklist):
    with pytest.raises(DecisionError, match="needs a --note"):
        store.decide("SUB-1004", "decline", "Dana Whitfield", checklist)
    store.decide("SUB-1004", "decline", "Dana Whitfield", checklist, note="Fireworks are excluded")
    with pytest.raises(DecisionError, match="already declined"):
        store.decide("SUB-1004", "approve", "Marcus Oyelaran", checklist, override="x", note="x")


def test_request_info_keeps_case_open(store, checklist):
    entry = store.decide("SUB-1005", "request-info", "Dana Whitfield", checklist)
    assert len(entry["details"]["follow_up_sha256"]) == 64
    assert store.load()["SUB-1005"]["status"] == "info-requested"
    store.decide("SUB-1005", "decline", "Dana Whitfield", checklist, note="Broker withdrew")


def test_resubmission_reopens_case(store, packs, checklist):
    store.decide("SUB-1001", "approve", "Dana Whitfield", checklist)
    (packs / "SUB-1001" / "note.txt").write_text("updated SOV to follow\n")
    assert store.intake(assess_pack(packs / "SUB-1001", checklist), checklist) == "resubmitted"
    record = store.load()["SUB-1001"]
    assert (record["status"], record["revision"]) == ("pending", 2)
    assert len(record["decisions"]) == 1
    assert store.verify().ok


def test_edited_log_entry_is_detected(store, checklist):
    store.decide("SUB-1004", "decline", "Dana Whitfield", checklist, note="Excluded class")
    lines = store.log_path.read_text().splitlines()
    entry = json.loads(lines[5])
    entry["actor"] = "Marcus Oyelaran"
    lines[5] = json.dumps(entry)
    store.log_path.write_text("\n".join(lines) + "\n")
    problems = store.verify().problems
    assert any("entry 6: content does not match its hash" in p for p in problems)


def test_deleted_entry_and_edited_queue_are_detected(store, checklist):
    lines = store.log_path.read_text().splitlines()
    del lines[1]
    store.log_path.write_text("\n".join(lines) + "\n")
    problems = store.verify().problems
    assert any("'prev' does not match" in p for p in problems)
    assert any("SUB-1002: in the queue but never logged" in p for p in problems)


def test_status_edited_in_queue_is_detected(store):
    records = store.load()
    records["SUB-1003"]["status"] = "approved"
    store.queue_path.write_text(json.dumps(records))
    assert store.verify().problems == ["SUB-1003: queue says 'approved', the log says 'pending'"]


def test_changed_checklist_reassesses_open_cases_only(store, packs, checklist, tmp_path):
    from underwriting_intake.checklist import load_checklist

    store.decide("SUB-1001", "approve", "Dana Whitfield", checklist)
    changed = tmp_path / "checklist.yaml"
    changed.write_text(checklist_text(checklist).replace("max_claims: 6", "max_claims: 1"))
    stricter = load_checklist(changed)
    assert store.intake(assess_pack(packs / "SUB-1001", stricter), stricter) == "unchanged"
    assert store.intake(assess_pack(packs / "SUB-1002", stricter), stricter) == "reassessed"
    record = store.load()["SUB-1002"]
    assert record["status"] == "pending" and record["revision"] == 1
    assert "claim-frequency" in {f["code"] for f in record["case"]["findings"]}
    assert store.entries()[-1]["event"] == "reassessed"
    assert store.verify().ok


def checklist_text(_checklist):
    from .conftest import EXAMPLES

    return (EXAMPLES / "checklist.yaml").read_text()
