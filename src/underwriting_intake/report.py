"""A single-file HTML board of the review queue: no scripts, no external requests."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from html import escape
from typing import Any

from . import __version__
from .extract import field_kind, field_label
from .models import ROUTES
from .parsing import format_money

KEY_FIELDS = (
    "insured_name",
    "broker",
    "total_insured_value",
    "effective_date",
    "address_state",
    "occupancy",
    "locations",
    "sprinklered",
    "year_built",
    "loss_incurred",
)

CSS = """
:root{--bg:#f7f5f0;--card:#fff;--ink:#1f2328;--muted:#5d646c;--line:#dedad2;--accent:#a4471f;
--ready:#1f6f43;--refer:#8a5a00;--info:#1d4f91;--out:#9b1c1c;--chip:#efece6}
@media (prefers-color-scheme:dark){:root{--bg:#16181b;--card:#1f2226;--ink:#e8e6e1;--muted:#a3a8ae;--line:#33373c;
--accent:#e08a5f;--ready:#5cc28a;--refer:#e0b050;--info:#7fb0ef;--out:#f08080;--chip:#2a2e33}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1100px;margin:0 auto;padding:28px 16px 60px}h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:0}
.sub{color:var(--muted);margin:0 0 20px}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0 0 26px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}.tile b{display:block;font-size:26px}
.tile span{color:var(--muted);font-size:13px}.case{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;margin:0 0 18px}
.head{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between}.badges{display:flex;gap:6px;flex-wrap:wrap}
.badge{font-size:12px;font-weight:600;padding:3px 9px;border-radius:99px;border:1px solid currentColor}
.r-ready{color:var(--ready)}.r-refer{color:var(--refer)}.r-needs-info{color:var(--info)}.r-outside-appetite{color:var(--out)}
.st{color:var(--muted)}.why{color:var(--muted);margin:4px 0 12px}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:8px 16px;margin:0 0 12px}dt{font-size:12px;color:var(--muted)}dd{margin:0;overflow-wrap:anywhere}
ul.f{list-style:none;padding:0;margin:0 0 12px}ul.f li{padding:6px 0;border-top:1px solid var(--line)}
.sev{display:inline-block;min-width:118px;font-size:12px;font-weight:600}.s-gap{color:var(--info)}.s-refer{color:var(--refer)}
.s-outside-appetite{color:var(--out)}.s-warn{color:var(--muted)}code,.ev{font:12px/1.4 ui-monospace,Menlo,Consolas,monospace;color:var(--muted)}
pre{background:var(--chip);padding:12px;border-radius:8px;white-space:pre-wrap;font:13px/1.45 ui-monospace,Menlo,Consolas,monospace;margin:6px 0 0}
details{margin:8px 0 0}summary{cursor:pointer;color:var(--accent);font-weight:600}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:6px}td,th{text-align:left;padding:5px 6px;border-top:1px solid var(--line);vertical-align:top}
.tw{overflow-x:auto}footer{color:var(--muted);font-size:13px;margin-top:30px}
"""


def _fmt(name: str, value: Any) -> str:
    if value is None:
        return "-"
    if field_kind(name) == "money":
        return format_money(value)
    return str(value)


def _where(ev: dict[str, Any]) -> str:
    return f"{ev['file']}:{ev['line']}" if ev.get("line") else ev["file"]


def render_board(records: dict[str, dict[str, Any]], title: str = "Underwriting intake queue") -> str:
    cases = sorted(
        records.values(), key=lambda r: (ROUTES.index(r["route"]) if r["route"] in ROUTES else 9, r["case_id"])
    )
    routes = Counter(r["route"] for r in cases)
    statuses = Counter(r["status"] for r in cases)
    tiles = [(len(cases), "submissions")] + [(routes.get(route, 0), route) for route in ROUTES]
    tiles.append((statuses.get("pending", 0) + statuses.get("info-requested", 0), "awaiting a decision"))
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{escape(title)}</title><style>{CSS}</style></head><body><main>",
        f"<h1>{escape(title)}</h1>",
        "<p class='sub'>Proposed routes come from the checklist rules. Nothing is approved or declined until a named underwriter decides, and every decision is in the audit log.</p>",
        "<div class='tiles'>"
        + "".join(f"<div class='tile'><b>{n}</b><span>{escape(label)}</span></div>" for n, label in tiles)
        + "</div>",
    ]
    for record in cases:
        parts.append(_case_html(record))
    parts.append(
        f"<footer>uw-intake {__version__} · generated {now} · all example data is synthetic</footer></main></body></html>"
    )
    return "\n".join(parts)


def _case_html(record: dict[str, Any]) -> str:
    case = record["case"]
    fields = case["fields"]
    route = record["route"]
    insured = (fields.get("insured_name") or {}).get("value") or record["case_id"]
    out = [
        f"<section class='case' id='{escape(record['case_id'])}'><div class='head'><h2>{escape(record['case_id'])} · {escape(str(insured))}</h2>",
        f"<div class='badges'><span class='badge r-{escape(route)}'>{escape(route)}</span><span class='badge st'>{escape(record['status'])}</span></div></div>",
        f"<p class='why'>{escape(case['route_reason'])}"
        + (f" · can approve: {escape(case['required_authority'])}" if case.get("required_authority") else "")
        + f" · revision {record['revision']}</p><dl>",
    ]
    for name in KEY_FIELDS:
        if name == "insured_name":
            continue
        value = (fields.get(name) or {}).get("value")
        out.append(f"<div><dt>{escape(field_label(name))}</dt><dd>{escape(_fmt(name, value))}</dd></div>")
    out.append("</dl>")
    findings = case["findings"]
    if findings:
        out.append("<ul class='f'>")
        for f in findings:
            ev = " ".join(_where(e) for e in f["evidence"])
            out.append(
                f"<li><span class='sev s-{escape(f['severity'])}'>{escape(f['severity'])}</span>{escape(f['message'])}"
                + (f" <span class='ev'>{escape(ev)}</span>" if ev else "")
                + "</li>"
            )
        out.append("</ul>")
    else:
        out.append("<p class='why'>No findings against the checklist.</p>")
    if case.get("follow_up"):
        out.append(
            f"<details><summary>Broker follow-up (draft, not sent)</summary><pre>{escape(case['follow_up'])}</pre></details>"
        )
    rows = "".join(
        f"<tr><td>{escape(fv['label'])}</td><td>{escape(_fmt(name, fv['value']))}</td><td class='ev'>{escape(_where(fv['evidence']))}</td>"
        f"<td class='ev'>{escape(fv['evidence']['method'])}</td><td class='ev'>{escape(fv['evidence']['text'])}</td></tr>"
        for name, fv in sorted(fields.items())
    )
    out.append(
        "<details><summary>Every extracted field, with its source</summary><div class='tw'><table><tr><th>Field</th><th>Value</th>"
        f"<th>Where</th><th>How</th><th>Source text</th></tr>{rows}</table></div></details>"
    )
    docs = "".join(
        f"<tr><td>{escape(d['file'])}</td><td>{escape(d['kind'])}</td><td class='ev'>{escape(d['sha256'][:16])}</td></tr>"
        for d in case["documents"]
    )
    out.append(
        f"<details><summary>Documents ({len(case['documents'])})</summary><div class='tw'><table><tr><th>File</th><th>Read as</th><th>SHA-256</th></tr>{docs}</table></div></details>"
    )
    if record.get("decisions"):
        items = "".join(
            f"<tr><td>{escape(d['at'])}</td><td>{escape(d['by'])} ({escape(d.get('role', ''))})</td><td>{escape(d['action'])}</td>"
            f"<td>{escape(d.get('note', '') or d.get('override', ''))}</td><td class='ev'>entry {d['seq']}</td></tr>"
            for d in record["decisions"]
        )
        out.append(
            f"<details open><summary>Decisions</summary><div class='tw'><table><tr><th>When</th><th>Who</th><th>Action</th><th>Note</th><th>Log</th></tr>{items}</table></div></details>"
        )
    out.append("</section>")
    return "".join(out)
