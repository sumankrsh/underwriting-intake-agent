"""uw-intake: read submission packs, queue them, and record each underwriter's decision."""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import __version__
from .assess import assess_pack, list_packs
from .checklist import Checklist, ChecklistError, load_checklist
from .extract import FIELD_SPECS
from .models import GAP, OUTSIDE_APPETITE, REFER, ROUTES, WARN
from .parsing import format_money
from .report import render_board
from .store import DecisionError, Store, StoreError

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Read insurance submission packs, check them against an underwriting checklist, and queue each one for a named underwriter's decision.",
)
console = Console(highlight=False)

ROUTE_STYLE = {"ready": "green", "refer": "yellow", "needs-info": "cyan", "outside-appetite": "red"}
SEV_STYLE = {GAP: "cyan", REFER: "yellow", OUTSIDE_APPETITE: "red", WARN: "dim"}
DEFAULT_QUEUE = Path(".uw-intake")

QueueOpt = typer.Option(DEFAULT_QUEUE, "--queue", help="Folder holding queue.json and audit.jsonl.")


def _fail(message: str, code: int = 2) -> None:
    console.print(f"[red]Error:[/red] {message}")
    raise typer.Exit(code)


def _checklist(path: Path | None, queue: Path) -> Checklist:
    if path is None:
        saved = queue / "config.json"
        if saved.exists():
            path = Path(json.loads(saved.read_text(encoding="utf-8"))["checklist"])
        else:
            _fail("no --checklist given and none recorded in the queue yet (run `uw-intake run` first)")
    try:
        return load_checklist(path)
    except ChecklistError as exc:
        _fail(str(exc))
    raise AssertionError  # unreachable


def _store(queue: Path) -> Store:
    return Store(queue)


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _next_step(case) -> str:
    if case.route == "outside-appetite":
        return "underwriter confirms decline"
    if case.route == "needs-info":
        return "send broker follow-up"
    if case.route == "refer":
        if any(f.code == "above-all-authority" for f in case.findings):
            return "refer above listed authority"
        if case.required_authority and any(f.code == "authority" for f in case.findings):
            return f"refer to {case.required_authority}"
        return "senior review"
    return "underwriter review"


@app.command()
def run(
    path: Path = typer.Argument(..., help="A submission folder, or a folder of submission folders."),
    checklist: Path | None = typer.Option(
        None,
        "--checklist",
        "-c",
        help="The underwriting checklist YAML. Defaults to a checklist.yaml in PATH or its parent folder.",
    ),
    queue: Path = QueueOpt,
    html: Path | None = typer.Option(None, "--html", help="Write the queue board as one HTML file."),
    json_out: Path | None = typer.Option(None, "--json", help="Write the assessed cases as JSON."),
    no_queue: bool = typer.Option(False, "--no-queue", help="Assess and print only; don't queue or log anything."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Only print the summary lines."),
) -> None:
    """Read every pack, check it against the checklist and queue it for review."""
    if checklist is None:
        found = [c for c in (path / "checklist.yaml", path.parent / "checklist.yaml") if c.is_file()]
        if not found:
            _fail(f"no --checklist given and no checklist.yaml in {path} or {path.parent}")
        checklist = found[0]
    rules = _checklist(checklist, queue)
    try:
        packs = list_packs(path)
    except FileNotFoundError as exc:
        _fail(str(exc))
    cases = [assess_pack(pack, rules) for pack in packs]

    if not quiet:
        wide = console.width >= 100
        table = Table(title=f"Intake against {rules.name} ({rules.version})", title_justify="left")
        table.add_column("Case", no_wrap=True)
        table.add_column("Insured", min_width=14)
        table.add_column("TIV", justify="right", no_wrap=True)
        table.add_column("Route", no_wrap=True)
        table.add_column("Gaps", justify="right")
        table.add_column("Refer", justify="right")
        if wide:
            table.add_column("Next step")
        for case in cases:
            row = [
                case.case_id,
                str(case.value("insured_name") or "-"),
                format_money(case.value("total_insured_value")),
                Text(case.route, style=ROUTE_STYLE.get(case.route, "")),
                str(case.count(GAP)),
                str(case.count(REFER)),
            ]
            if wide:
                row.append(_next_step(case))
            table.add_row(*row)
        console.print(table)

    files = sum(len(c.documents) for c in cases)
    unreadable = sum(len(c.unreadable) for c in cases)
    routes = Counter(c.route for c in cases)
    sev = Counter(f.severity for c in cases for f in c.findings)
    follow_ups = sum(1 for c in cases if c.follow_up)
    console.print(f"Read {len(cases)} packs, {files} files, {unreadable} unreadable")
    console.print("Routes: " + ", ".join(f"{routes.get(r, 0)} {r}" for r in reversed(ROUTES)))
    console.print(
        f"Findings: {_n(sev.get(GAP, 0), 'gap')}, {_n(sev.get(REFER, 0), 'referral point')}, "
        f"{_n(sev.get(OUTSIDE_APPETITE, 0), 'appetite finding')}, {_n(sev.get(WARN, 0), 'warning')}"
    )
    console.print(f"Broker follow-ups drafted: {follow_ups}")

    if json_out:
        json_out.write_text(json.dumps([c.to_dict() for c in cases], indent=2), encoding="utf-8")
    if no_queue:
        console.print("Not queued (--no-queue).")
    else:
        store = _store(queue)
        try:
            outcomes = Counter(store.intake(case, rules) for case in cases)
        except StoreError as exc:
            _fail(str(exc))
        queue.mkdir(parents=True, exist_ok=True)
        (queue / "config.json").write_text(
            json.dumps({"checklist": str(checklist.resolve())}, indent=2), encoding="utf-8"
        )
        summary = ", ".join(f"{n} {k}" for k, n in sorted(outcomes.items()))
        console.print(f"Queued in {queue}: {summary} (audit log: {len(store.entries())} entries)")
        decided = sum(1 for r in store.load().values() if r["status"] in ("approved", "declined"))
        console.print(f"Decisions made: {decided}. Each open case waits for a named underwriter.")
        if html:
            html.write_text(render_board(store.load()), encoding="utf-8")
    if html and no_queue:
        records = {
            c.case_id: {
                "case_id": c.case_id,
                "status": "not queued",
                "route": c.route,
                "revision": 1,
                "case": c.to_dict(),
                "decisions": [],
            }
            for c in cases
        }
        html.write_text(render_board(records), encoding="utf-8")
    if html:
        console.print(f"Board written to {html}")


@app.command("queue")
def show_queue(queue: Path = QueueOpt) -> None:
    """List queued cases with their route, status and age."""
    try:
        records = _store(queue).load()
    except StoreError as exc:
        _fail(str(exc))
    if not records:
        console.print(f"The queue in {queue} is empty.")
        return
    now = datetime.now(UTC)
    table = Table(title_justify="left")
    for col in ("Case", "Insured", "TIV", "Route", "Status", "Waiting"):
        table.add_column(col, justify="right" if col in ("TIV", "Waiting") else "left")
    for record in sorted(records.values(), key=lambda r: r["case_id"]):
        fields = record["case"]["fields"]
        queued = datetime.fromisoformat(record["queued_at"].replace("Z", "+00:00"))
        days = (now - queued).days
        waiting = f"{days}d" if record["status"] in ("pending", "info-requested") else "-"
        table.add_row(
            record["case_id"],
            str((fields.get("insured_name") or {}).get("value") or "-"),
            format_money((fields.get("total_insured_value") or {}).get("value")),
            Text(record["route"], style=ROUTE_STYLE.get(record["route"], "")),
            record["status"],
            waiting,
        )
    console.print(table)


@app.command()
def show(
    case_id: str = typer.Argument(..., help="The case ID (the submission folder name)."), queue: Path = QueueOpt
) -> None:
    """Show one case: every field with its source, the findings, the follow-up draft and decisions."""
    try:
        record = _store(queue).get(case_id)
    except (DecisionError, StoreError) as exc:
        _fail(str(exc))
    case = record["case"]
    console.print(
        f"[bold]{case_id}[/bold]  route [{ROUTE_STYLE.get(record['route'], '')}]{record['route']}[/]  status {record['status']}  revision {record['revision']}"
    )
    console.print(
        f"{case['route_reason']}"
        + (f"; can approve: {case['required_authority']}" if case.get("required_authority") else "")
    )
    table = Table(title="Fields", title_justify="left")
    table.add_column("Field")
    table.add_column("Value", overflow="fold")
    table.add_column("Source", no_wrap=True)
    table.add_column("How", overflow="fold")
    order = list(FIELD_SPECS)
    for name, fv in sorted(case["fields"].items(), key=lambda item: order.index(item[0]) if item[0] in order else 99):
        value = fv["value"]
        shown = format_money(value) if FIELD_SPECS.get(name) and FIELD_SPECS[name].kind == "money" else str(value)
        ev = fv["evidence"]
        table.add_row(fv["label"], shown, f"{ev['file']}:{ev['line']}" if ev.get("line") else ev["file"], ev["method"])
    console.print(table)
    if case["findings"]:
        console.print("[bold]Findings[/bold]")
        for f in case["findings"]:
            console.print(f"  [{SEV_STYLE.get(f['severity'], '')}]{f['severity']:<16}[/] {f['message']}")
    if case.get("follow_up"):
        console.print("[bold]Broker follow-up (draft, not sent)[/bold]")
        console.print(case["follow_up"], markup=False)
    for d in record.get("decisions", []):
        console.print(
            f"Decision: {d['action']} by {d['by']} at {d['at']} (log entry {d['seq']})"
            + (f": {d.get('note')}" if d.get("note") else "")
        )


def _decide(
    case_id: str, action: str, by: str, note: str | None, override: str | None, checklist: Path | None, queue: Path
) -> None:
    rules = _checklist(checklist, queue)
    store = _store(queue)
    try:
        entry = store.decide(case_id, action, by, rules, note=note, override=override)
    except DecisionError as exc:
        console.print(f"[red]Refused:[/red] {exc}")
        raise typer.Exit(1) from None
    except StoreError as exc:
        _fail(str(exc))
    details = entry["details"]
    done = {"approve": "approved", "decline": "declined", "request-info": "information requested"}[action]
    console.print(
        f"{case_id}: {done} by {entry['actor']} ({details['role']}). Logged as entry {entry['seq']}, hash {entry['hash'][:12]}."
    )
    if details.get("overridden"):
        console.print(f"Override recorded for: {', '.join(details['overridden'])}")
    if action == "request-info":
        follow_up = store.get(case_id)["case"].get("follow_up")
        if follow_up:
            console.print("Draft to send to the broker:")
            console.print(follow_up, markup=False)


ByOpt = typer.Option(..., "--by", help="The underwriter deciding. Must be on the checklist's authority list.")
NoteOpt = typer.Option(None, "--note", help="Why. Required for a decline.")
ChecklistOpt = typer.Option(None, "--checklist", "-c", help="Defaults to the checklist used by the last run.")


@app.command()
def approve(
    case_id: str,
    by: str = ByOpt,
    note: str | None = NoteOpt,
    override: str | None = typer.Option(
        None, "--override", help="Reason for approving with open gaps or appetite findings."
    ),
    checklist: Path | None = ChecklistOpt,
    queue: Path = QueueOpt,
) -> None:
    """Approve a case to go to quote. Refused if it's above the underwriter's authority."""
    _decide(case_id, "approve", by, note, override, checklist, queue)


@app.command()
def decline(
    case_id: str,
    by: str = ByOpt,
    note: str | None = NoteOpt,
    checklist: Path | None = ChecklistOpt,
    queue: Path = QueueOpt,
) -> None:
    """Decline a case. A note with the reason is required."""
    _decide(case_id, "decline", by, note, None, checklist, queue)


@app.command("request-info")
def request_info(
    case_id: str,
    by: str = ByOpt,
    note: str | None = NoteOpt,
    checklist: Path | None = ChecklistOpt,
    queue: Path = QueueOpt,
) -> None:
    """Mark a case as waiting on the broker and print the follow-up draft."""
    _decide(case_id, "request-info", by, note, None, checklist, queue)


@app.command()
def verify(queue: Path = QueueOpt) -> None:
    """Check the audit log's hash chain and that the queue matches it. Exits 1 if not."""
    result = _store(queue).verify()
    if result.ok:
        console.print(f"Audit log: {result.entries} entries, chain intact, queue matches the log.")
        return
    console.print(f"[red]Audit log: {len(result.problems)} problem(s) in {result.entries} entries[/red]")
    for problem in result.problems:
        console.print(f"  {problem}")
    raise typer.Exit(1)


@app.command()
def report(html: Path = typer.Option(..., "--html", help="Where to write the board."), queue: Path = QueueOpt) -> None:
    """Write the queue board, with current statuses and decisions, as one HTML file."""
    try:
        records = _store(queue).load()
    except StoreError as exc:
        _fail(str(exc))
    html.write_text(render_board(records), encoding="utf-8")
    console.print(f"Board for {len(records)} cases written to {html}")


@app.command()
def fields() -> None:
    """List the fields the intake can read and the labels it looks for."""
    table = Table()
    for col in ("Field", "Meaning", "Type", "Labels it reads"):
        table.add_column(col, overflow="fold")
    for spec in FIELD_SPECS.values():
        table.add_row(spec.name, spec.label, spec.kind, ", ".join(spec.labels) or "(computed from SOV or loss runs)")
    console.print(table)


@app.command()
def version() -> None:
    """Print the version."""
    console.print(f"uw-intake {__version__}")


def main() -> None:
    app()
