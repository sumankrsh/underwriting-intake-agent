from datetime import date
from pathlib import Path

import pytest
from pypdf import PdfWriter

from underwriting_intake.extract import build_label_index, classify, extract
from underwriting_intake.parsing import ReadError, SourceFile, read_file

from .conftest import EXAMPLES

PACKS = EXAMPLES / "submissions"


def _source(name: str, text: str) -> SourceFile:
    return SourceFile(name, Path(name).suffix, text.splitlines())


@pytest.mark.parametrize(
    "path, kind",
    [
        ("SUB-1001/cover-email.eml", "email"),
        ("SUB-1001/application.txt", "application"),
        ("SUB-1001/sov.csv", "sov"),
        ("SUB-1001/loss-runs.csv", "loss_runs"),
        ("SUB-1002/application.pdf", "application"),
    ],
)
def test_classifies_example_documents(path, kind):
    assert classify(read_file(PACKS / path), build_label_index()) == kind


def test_labelled_values_keep_file_and_line():
    index = build_label_index()
    found, _ = extract(read_file(PACKS / "SUB-1001/application.txt"), "application", index)
    by_field = {c.field: c for c in found}
    insured = by_field["insured_name"]
    assert insured.value == "Northwind Bakery Co"
    assert (insured.evidence.file, insured.evidence.line) == ("application.txt", 4)
    assert insured.evidence.text == "Named Insured: Northwind Bakery Co"
    assert by_field["effective_date"].value == date(2027, 1, 1)
    assert by_field["address_state"].value == "IL"


def test_placeholders_are_not_values():
    source = _source("application.txt", "COMMERCIAL PROPERTY APPLICATION\nSprinklered: TBD\nDeductible: to follow\n")
    found, holes = extract(source, "application", build_label_index())
    assert not found
    assert {h.field for h in holes} == {"sprinklered", "deductible"}


def test_longest_label_wins_and_custom_aliases():
    index = build_label_index({"insured_name": ["Legal name of applicant"]})
    source = _source("form.txt", "Application\nLegal name of applicant: Acme Pallets\nInsured Name: Acme Pallets Inc\n")
    found, _ = extract(source, "application", index)
    assert [c.field for c in found] == ["insured_name", "insured_name"]


def test_sov_totals_and_aggregates():
    found, _ = extract(read_file(PACKS / "SUB-1005/sov.csv"), "sov", build_label_index())
    by_field = {c.field: c.value for c in found}
    assert by_field["total_insured_value"] == 5_112_000
    assert by_field["locations"] == 3
    assert by_field["year_built"] == 1984
    assert by_field["sprinklered"] == "yes"


def test_mixed_sprinklers_are_partial():
    source = _source(
        "sov.csv",
        "location,state,year_built,sprinklered,building_value\n1,IL,1990,Yes,100\n2,IL,1995,No,200\n",
    )
    found, _ = extract(source, "sov", build_label_index())
    assert {c.field: c.value for c in found}["sprinklered"] == "partial"


def test_loss_runs_summary():
    found, _ = extract(read_file(PACKS / "SUB-1002/loss-runs.csv"), "loss_runs", build_label_index())
    by_field = {c.field: c.value for c in found}
    assert by_field["loss_years"] == 5
    assert by_field["loss_claims"] == 4
    assert by_field["loss_incurred"] == 326_800
    assert by_field["largest_year_incurred"] == 312_500
    assert by_field["loss_valued_as_of"] == date(2026, 9, 30)


def test_pdf_text_layer_is_read():
    source = read_file(PACKS / "SUB-1002/application.pdf")
    assert "Named Insured: Alder Street Cold Storage LLC" in source.lines


def test_scanned_pdf_and_unknown_types_are_reported(tmp_path):
    blank = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    with blank.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(ReadError, match="no text layer"):
        read_file(blank)
    other = tmp_path / "photo.jpg"
    other.write_bytes(b"\xff\xd8")
    with pytest.raises(ReadError, match="unsupported"):
        read_file(other)
