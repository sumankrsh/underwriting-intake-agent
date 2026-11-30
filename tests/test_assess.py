import pytest

from underwriting_intake.assess import assess_pack, list_packs
from underwriting_intake.checklist import ChecklistError, load_checklist

from .conftest import EXAMPLES


def codes(case):
    return {f.code for f in case.findings}


@pytest.mark.parametrize(
    "pack, route",
    [
        ("SUB-1001", "ready"),
        ("SUB-1002", "refer"),
        ("SUB-1003", "needs-info"),
        ("SUB-1004", "outside-appetite"),
        ("SUB-1005", "needs-info"),
    ],
)
def test_example_routes(case_of, pack, route):
    assert case_of(pack).route == route


def test_complete_pack_has_no_findings(case_of):
    case = case_of("SUB-1001")
    assert case.findings == []
    assert case.follow_up is None
    assert case.required_authority == "Dana Whitfield, Marcus Oyelaran"


def test_referrals_and_authority(case_of):
    case = case_of("SUB-1002")
    assert codes(case) == {"large-loss-year", "referral-occupancy:cold storage", "authority"}
    assert case.required_authority == "Marcus Oyelaran"
    assert case.value("total_insured_value") == 18_400_000
    # The stated TIV in the PDF agrees with the SOV, so it is kept as a second source.
    assert case.fields["total_insured_value"].others[0].evidence.file == "application.pdf"


def test_missing_documents_placeholder_and_old_building(case_of):
    case = case_of("SUB-1003")
    assert codes(case) == {
        "missing-document:sov",
        "missing-document:loss_runs",
        "missing-field:sprinklered",
        "old-building",
        "short-notice",
    }
    assert "6 days" in next(f.message for f in case.findings if f.code == "short-notice")
    assert "application.txt:13" in next(f.message for f in case.findings if f.code == "missing-field:sprinklered")


def test_follow_up_lists_every_gap_once(case_of):
    draft = case_of("SUB-1003").follow_up
    assert draft.startswith('To: "Marisol Grant" <mgrant@prairie-insurance-group.example>')
    assert "Hi Marisol," in draft
    for ask in (
        "1. Schedule of values.",
        "2. Five years of loss runs.",
        "3. Whether each building is sprinklered",
        "built in 1962",
    ):
        assert ask in draft
    assert "short notice" not in draft.lower()  # warnings are for the underwriter, not the broker


def test_appetite_uses_every_location(case_of):
    case = case_of("SUB-1004")
    assert {"state:KY", "excluded-occupancy:fireworks"} <= codes(case)


def test_conflict_and_stale_loss_runs(case_of):
    case = case_of("SUB-1005")
    assert codes(case) == {"conflict:total_insured_value", "stale-loss-runs"}
    conflict = next(f for f in case.findings if f.code.startswith("conflict"))
    assert "$5,112,000" in conflict.message and "$4,200,000" in conflict.message
    assert {e.file for e in conflict.evidence} == {"sov.csv", "application.txt"}
    assert "200 days" in next(f.message for f in case.findings if f.code == "stale-loss-runs")


def test_values_within_tolerance_do_not_conflict(packs, checklist):
    app = packs / "SUB-1005" / "application.txt"
    app.write_text(app.read_text().replace("$4,200,000", "$5,000,000"))  # 2.2% from the SOV total
    case = assess_pack(packs / "SUB-1005", checklist)
    assert "conflict:total_insured_value" not in codes(case)


def test_unreadable_file_is_a_gap(packs, checklist):
    (packs / "SUB-1001" / "photo.jpg").write_bytes(b"\xff\xd8")
    case = assess_pack(packs / "SUB-1001", checklist)
    assert case.route == "needs-info"
    assert case.unreadable == ["photo.jpg"]


def test_effective_date_before_receipt(packs, checklist):
    app = packs / "SUB-1001" / "application.txt"
    app.write_text(app.read_text().replace("01/01/2027", "10/01/2026"))
    case = assess_pack(packs / "SUB-1001", checklist)
    assert "effective-in-past" in codes(case)


def test_above_every_authority(packs, checklist):
    sov = packs / "SUB-1002" / "sov.csv"
    sov.write_text(sov.read_text().replace("6200000", "16200000"))
    case = assess_pack(packs / "SUB-1002", checklist)
    assert "above-all-authority" in codes(case)
    assert case.required_authority is None


def test_pack_hash_changes_with_content(packs, checklist):
    before = assess_pack(packs / "SUB-1001", checklist).pack_sha256
    (packs / "SUB-1001" / "note.txt").write_text("extra\n")
    assert assess_pack(packs / "SUB-1001", checklist).pack_sha256 != before


def test_list_packs(packs):
    assert [p.name for p in list_packs(packs)] == ["SUB-1001", "SUB-1002", "SUB-1003", "SUB-1004", "SUB-1005"]
    assert list_packs(packs / "SUB-1001") == [packs / "SUB-1001"]


def test_checklist_validation(tmp_path):
    bad = tmp_path / "c.yaml"
    bad.write_text("required_fields: [insured_name, favourite_colour]\n")
    with pytest.raises(ChecklistError, match="favourite_colour"):
        load_checklist(bad)
    bad.write_text("required_documents: [fax]\n")
    with pytest.raises(ChecklistError, match="fax"):
        load_checklist(bad)
    with pytest.raises(ChecklistError, match="cannot read"):
        load_checklist(tmp_path / "missing.yaml")
    assert load_checklist(EXAMPLES / "checklist.yaml").standard_authority == 10_000_000
