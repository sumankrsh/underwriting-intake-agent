# Changelog

## 0.1.0 (2026-11-30)

First release.

- `run`: reads submission packs (text, email, CSV and text-layer PDF files), classifies each file as a cover email, application, schedule of values or loss runs, and extracts 28 fields with the file, line and text behind each value. Checks them against a YAML underwriting checklist: required fields and documents, placeholder answers, values that disagree between documents, notice period, loss-run age and years, older buildings, sprinklers, large loss years, claim counts, appetite states and occupancies, and underwriting authority. Proposes a route (ready, refer, needs-info, outside-appetite) and drafts a broker follow-up for every gap. Writes a single-file HTML board and JSON.
- A review queue with a hash-chained audit log. `approve`, `decline` and `request-info` record a named underwriter's decision; approvals above the underwriter's authority are refused, approvals with open gaps need a written override, referral points need a note, and declines need a reason. A changed pack reopens its case as a new revision.
- `verify` recomputes the log's hash chain and checks the queue against it. `queue`, `show`, `report` and `fields`.
- Five synthetic submission packs and a sample checklist for a made-up carrier.
