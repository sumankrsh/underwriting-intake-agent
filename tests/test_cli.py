import json
import os

from typer.testing import CliRunner

from underwriting_intake.cli import app

from .conftest import EXAMPLES

runner = CliRunner()


def invoke(*args):
    return runner.invoke(app, list(args))


def test_full_flow(tmp_path, packs):
    os.chdir(tmp_path)
    checklist = str(EXAMPLES / "checklist.yaml")
    result = invoke("run", str(packs), "--checklist", checklist, "--html", "board.html", "--json", "cases.json")
    assert result.exit_code == 0, result.output
    assert "Routes: 1 ready, 1 refer, 2 needs-info, 1 outside-appetite" in result.output
    assert "Broker follow-ups drafted: 2" in result.output
    html = (tmp_path / "board.html").read_text()
    assert "<script" not in html and "http" not in html.split("<main>")[1]
    assert "Alder Street Cold Storage LLC" in html
    assert len(json.loads((tmp_path / "cases.json").read_text())) == 5

    refused = invoke("approve", "SUB-1002", "--by", "Dana Whitfield", "--note", "ok")
    assert refused.exit_code == 1 and "Refused" in refused.output
    ok = invoke("approve", "SUB-1002", "--by", "Marcus Oyelaran", "--note", "Loss closed")
    assert ok.exit_code == 0 and "Logged as entry 6" in ok.output
    info = invoke("request-info", "SUB-1003", "--by", "Dana Whitfield")
    assert "Draft to send to the broker" in info.output

    assert "approved" in invoke("queue").output
    shown = invoke("show", "SUB-1002")
    assert "application.pdf:3" in shown.output and "Decision: approve by Marcus Oyelaran" in shown.output
    verified = invoke("verify")
    assert verified.exit_code == 0 and "7 entries, chain intact" in verified.output

    report = invoke("report", "--html", "after.html")
    assert report.exit_code == 0 and "Decisions" in (tmp_path / "after.html").read_text()


def test_verify_fails_on_tampering(tmp_path, packs):
    os.chdir(tmp_path)
    invoke("run", str(packs), "-c", str(EXAMPLES / "checklist.yaml"), "-q")
    log = tmp_path / ".uw-intake" / "audit.jsonl"
    log.write_text(
        log.read_text().replace('"route":"ready"', '"route":"refer"').replace('"route": "ready"', '"route": "refer"')
    )
    result = invoke("verify")
    assert result.exit_code == 1
    assert "does not match its hash" in result.output


def test_no_queue_and_bad_inputs(tmp_path, packs):
    os.chdir(tmp_path)
    result = invoke("run", str(packs), "-c", str(EXAMPLES / "checklist.yaml"), "--no-queue", "-q")
    assert result.exit_code == 0 and "Not queued" in result.output
    assert not (tmp_path / ".uw-intake").exists()
    assert invoke("run", str(tmp_path / "nope"), "-c", str(EXAMPLES / "checklist.yaml")).exit_code == 2
    assert invoke("run", str(packs), "-c", str(tmp_path / "missing.yaml")).exit_code == 2
    assert invoke("show", "SUB-9999").exit_code == 2
    assert "insured_name" in invoke("fields").output


def test_checklist_found_next_to_the_packs(tmp_path, packs):
    os.chdir(tmp_path)
    assert invoke("run", str(packs), "-q", "--no-queue").exit_code == 2
    (packs.parent / "checklist.yaml").write_text((EXAMPLES / "checklist.yaml").read_text())
    result = invoke("run", str(packs), "-q", "--no-queue")
    assert result.exit_code == 0, result.output
    assert "1 ready" in result.output
