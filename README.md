# underwriting-intake-agent

Read commercial insurance submission packs, check each one against your underwriting checklist with the source line behind every value, and queue it for a named underwriter's decision in a tamper-evident log.

![uw-intake reads five synthetic commercial property submissions: one is ready, one is referred because its $18,400,000 total insured value is above the standard authority, two need information from the broker and one is outside appetite. It finds 6 gaps and drafts 2 broker follow-ups. An underwriter with a $10,000,000 limit is refused when approving the $18,400,000 risk, a senior underwriter approves it, and the audit log verifies as intact](docs/demo.svg)

▶ [Watch the 55-second demo video](https://github.com/sumankrsh/underwriting-intake-agent/releases/latest/download/demo.mp4)

## The problem

A commercial insurance submission arrives as a bundle: a broker's email, an application form (often a PDF), a schedule of values and some loss runs. Before an underwriter looks at it, someone has to check it, and that first pass goes wrong in familiar ways:

- **Gaps are found late.** The loss runs are "to follow", the sprinkler question says "TBD", or the loss runs are eight months old. Nobody notices until the underwriter opens the file days later.
- **Documents disagree.** The application says $4.2m and the schedule of values adds up to $5.1m. Someone has to spot it.
- **Cases reach the wrong person.** An $18m risk lands with someone whose authority stops at $10m, and nothing records who approved what, or on what basis.

`underwriting-intake-agent` does that first pass deterministically. It reads the pack, extracts the fields your checklist needs and records the file and line each value came from. Then it checks the pack against your rules, appetite and authority levels, proposes a route, and drafts the email asking the broker for whatever is missing. It never decides: a case is approved or declined only when a named underwriter on your authority list does it, and every step goes into a hash-chained audit log.

## Quickstart

```bash
git clone https://github.com/sumankrsh/underwriting-intake-agent && cd underwriting-intake-agent
pip install .
uw-intake run examples/submissions --checklist examples/checklist.yaml --html report.html
```

The examples are five synthetic commercial property submissions for a made-up regional carrier, with a sample checklist in `examples/checklist.yaml`. On a Linux cloud machine the command took about a quarter of a second, with no API key and no network. It prints a table and this summary:

| Case | Insured | Proposed route | Why |
|---|---|---|---|
| SUB-1001 | Northwind Bakery Co | ready | Complete against the checklist |
| SUB-1002 | Alder Street Cold Storage LLC | refer | $18,400,000 is above the $10,000,000 standard authority, a policy year has $312,500 incurred, and cold storage is a referral class |
| SUB-1003 | Ridgeline Auto Body Inc | needs-info | No schedule of values or loss runs, "Sprinklered: TBD", a 1962 building with no update years, and 6 days' notice |
| SUB-1004 | Pinecrest Fireworks Supply | outside-appetite | Fireworks are an excluded class, and one location is in Kentucky |
| SUB-1005 | Copperleaf Dental Group PLLC | needs-info | The application says $4,200,000 and the schedule of values adds up to $5,112,000; the loss runs are 200 days old |

`report.html` is the review board: every case with its findings, the broker follow-up draft, every extracted field with its source line, and the hash of each file. It is a single file with no scripts and no external requests.

Now try the decisions. The cases are queued in `.uw-intake/`:

```bash
uw-intake approve SUB-1002 --by "Dana Whitfield" --note "Loss closed, survey booked"
uw-intake approve SUB-1002 --by "Marcus Oyelaran" --note "Loss closed, survey booked"
uw-intake verify
```

The first is refused with exit code 1, because Dana Whitfield's authority in the checklist is $10,000,000. The second is approved and logged as entry 6, and `verify` reports 6 entries with the chain intact. Edit any line of `.uw-intake/audit.jsonl` and `verify` names the entry that no longer matches.

If the checklist is called `checklist.yaml` and sits in the packs folder or the folder above it, you can leave out `--checklist`: `uw-intake run examples/submissions` gives the same result.

## Features

- **Reads the pack as it arrives.** Plain-text, Markdown and `.eml` emails and forms, CSV schedules of values and loss runs, and PDFs with a text layer. Each file is classified as a cover email, application, schedule of values or loss runs from its headers and content.
- **Every value has a source.** 28 fields, from the named insured and effective date to the oldest year built and the largest loss year. Each records the file, line, the text on that line and how it was read ("label 'named insured'", "sum of 3 SOV rows"). `uw-intake show CASE` lists them; `uw-intake fields` lists the labels it understands, and the checklist can add your own.
- **Checks you set in YAML.** Required fields and documents; placeholder answers such as "TBD" or "to follow"; values that disagree between documents (money within a set tolerance); policy period; notice before inception; loss runs too old or too short; older buildings without update years; unsprinklered values over a limit; large loss years; claim counts; appetite states (checked for every location) and excluded or referral occupancies.
- **Authority built in.** Each underwriter on the checklist has a maximum total insured value. The intake says who can approve each case, and `approve` refuses anyone above their limit. There is no override for that.
- **Four proposed routes.** `outside-appetite`, `needs-info`, `refer` and `ready`, each with its reason. These are proposals only: every case waits in the queue as `pending`.
- **A broker follow-up for every gap.** A plain email draft listing what is missing, addressed to the broker from the cover email. It is never sent; `request-info` records that it was used and prints it.
- **Decisions with rules.** `approve`, `decline` and `request-info` need a named underwriter from the checklist. Approving with open gaps or appetite findings needs a written `--override`, approving with referral points needs a `--note`, and declining needs a reason. Decided cases stay closed unless the pack changes, which reopens them as a new revision.
- **A tamper-evident audit log.** Every intake, reassessment, resubmission and decision is appended to `audit.jsonl`, with the pack's SHA-256, the checklist's version and hash, and the previous entry's hash. `verify` recomputes the chain and checks that the queue's statuses match the log.
- **Outputs.** Terminal tables, a single-file HTML board (light and dark), and JSON with every field, finding and source.

## How it works

```mermaid
flowchart LR
    P[Submission pack<br/>email, application,<br/>SOV, loss runs] --> R[Read and classify<br/>each file]
    R --> E[Extract fields<br/>with file and line]
    C[checklist.yaml<br/>rules, appetite,<br/>authority] --> K
    E --> K[Checks: gaps, conflicts,<br/>dates, losses, appetite,<br/>authority]
    K --> T[Proposed route and<br/>broker follow-up draft]
    T --> Q[(Queue + hash-chained<br/>audit log)]
    U[Named underwriter] -->|approve / decline /<br/>request-info| Q
    Q --> V[verify, board, JSON]
```

1. Each file is read: text as UTF-8, PDFs through their text layer with `pypdf`. Files it can't read become gaps, so nothing is silently skipped.
2. Applications and emails are read line by line for `Label: value` pairs, matched against known labels (longest first, so "named insured" wins over "insured"). Dates in ISO, US `MM/DD/YYYY` and written forms, and amounts such as `$18.4m`, are normalised. Email `From:` and `Date:` headers give the broker contact and the received date.
3. Schedules of values are summed by row (`building_value + contents_value + bi_value`, or a `tiv` column) and give the location count, oldest year built, sprinkler status and the state of every location. Loss runs give policy years, claims, total incurred, the largest year and the valuation date.
4. When several documents give the same field, one wins by document type (the SOV for values and locations, the application for most others) and the rest are kept. If they disagree, that is a gap.
5. Date checks are measured from the received date in the cover email, not from today, so the same pack gives the same result whenever it is run.
6. The route is the most serious finding: any appetite finding, then any gap, then any referral point, otherwise ready.

Every number in this README came from running the commands above on the bundled synthetic packs, which `scripts/make_examples.py` writes; rerunning it produces the same files. The timing was measured with three runs of `uw-intake run examples/submissions -q --no-queue` on a Linux cloud machine.

## Configuration

### The checklist

Read [examples/checklist.yaml](examples/checklist.yaml) for a complete one with comments.

| Key | What goes in it |
|---|---|
| `name`, `version` | Shown in the output and written to every intake log entry, with the file's SHA-256 |
| `required_fields` | Field names from `uw-intake fields` |
| `required_documents` | A list of `{kind, label}`, where `kind` is `email`, `application`, `sov` or `loss_runs` |
| `rules` | `min_notice_days` (15), `loss_years_required` (5), `loss_runs_max_age_days` (90), `tiv_tolerance_pct` (5), `review_year_built_before` (1970), `unsprinklered_tiv_limit`, `large_loss_year`, `max_claims` |
| `appetite` | `states` (two-letter codes), `excluded_occupancies` and `referral_occupancies` (words matched at the start of a word in the occupancy) |
| `authority` | A list of `{name, role, max_tiv}`. Only these people can decide, each up to their `max_tiv` |
| `field_aliases` | Extra labels for a field, for example `insured_name: [legal name of applicant]` |

A changed checklist reassesses open cases on the next `run` and logs it; decided cases are left alone.

### Submission packs

A pack is a folder of files, and the folder name is the case ID. Point `run` at one pack or at a folder of packs. CSV columns are matched after lower-casing and replacing spaces with underscores: schedules of values use `state`, `construction`, `year_built`, `sprinklered`, `building_value`, `contents_value`, `bi_value` or `tiv`; loss runs use `policy_year`, `claims`, `incurred` and `valued_as_of`.

### Commands

| Command | Does |
|---|---|
| `uw-intake run PATH` | Assesses every pack and queues it. `--checklist`, `--queue DIR` (default `.uw-intake`), `--html`, `--json`, `--no-queue`, `-q` |
| `uw-intake queue` | Lists cases with route, status and days waiting |
| `uw-intake show CASE` | Every field with its source, the findings, the follow-up draft and decisions |
| `uw-intake approve CASE --by NAME` | `--note`, `--override REASON` |
| `uw-intake decline CASE --by NAME --note REASON` | |
| `uw-intake request-info CASE --by NAME` | Marks the case as waiting on the broker and prints the draft |
| `uw-intake verify` | Checks the hash chain and the queue against the log |
| `uw-intake report --html FILE` | The board with current statuses and decisions |
| `uw-intake fields` | The fields and the labels it reads |

Decisions use the checklist from the last `run` unless you pass `--checklist`. Exit status: 0 on success, 1 when a decision is refused or `verify` finds a problem, 2 for a bad file or option.

## Limitations

- Extraction is rule-based. It reads `Label: value` lines and CSV columns, not free-form prose, tables inside PDFs or ACORD form field layouts. A value the broker wrote in a sentence is reported as missing. That is safer than a guess, but it means more follow-ups than a person would send.
- Scanned PDFs have no text layer and are reported as unreadable; run OCR first. Loss runs are only summarised from CSV; text or PDF loss runs are classified, but their years and amounts are not read.
- Dates in `NN/NN/YYYY` form are read as US month/day.
- The routes and findings are suggestions from your checklist, not an underwriting opinion. The tool does no pricing, no rating and no external data lookups.
- The audit log shows tampering; it doesn't prevent it. Someone who can rewrite the whole file can rebuild a valid chain, so keep the log somewhere append-only or copy the latest hash elsewhere. The `--by` name is not authenticated: it records who the operator says decided.
- All examples are synthetic: the carrier, brokers, insureds, people, addresses and figures are invented.

## More tools

Part of a small family of open-source tools for running AI with governance built in:

- **[ai-register](https://github.com/sumankrsh/ai-register)**: scans a codebase and keeps an AI inventory for EU AI Act and ISO/IEC 42001 reviews.
- **[mcp-gatekeeper](https://github.com/sumankrsh/mcp-gatekeeper)**: permissions, approvals and a tamper-evident audit log for MCP tool calls.
- **[enterprise-data-skills](https://github.com/sumankrsh/enterprise-data-skills)**: everyday data checks (SQL review, profiling, PII scans, model cards) for people and agents.
- **[agentbreak](https://github.com/sumankrsh/agentbreak)**: tests whether an attack makes an AI agent take an unauthorised action.
- **[prompt-ci](https://github.com/sumankrsh/prompt-ci)**: keeps prompts as owned, versioned and tested code, with a CI gate on changes.
- **[ai-policy-lint](https://github.com/sumankrsh/ai-policy-lint)**: checks agent configs, MCP configs and prompts against your company's AI policy.
- **[agent-crashlab](https://github.com/sumankrsh/agent-crashlab)**: injects tool failures into an agent and counts what it does twice.
- **[model-cost-pilot](https://github.com/sumankrsh/model-cost-pilot)**: routes each kind of request to the cheapest model that still passes your checks.
- **[contextlens](https://github.com/sumankrsh/contextlens)**: shows what each LLM call's context window held and where tokens were wasted.
- **[meeting-to-actions](https://github.com/sumankrsh/meeting-to-actions)**: turns meeting transcripts into owned, dated actions with the quote behind each one.
- **[model-card-generator](https://github.com/sumankrsh/model-card-generator)**: model cards and model-risk summaries computed from your predictions, with a CI check for missing sections.
- **underwriting-intake-agent**: this tool, submission intake with source lines, authority checks and a named human decision.

See [github.com/sumankrsh](https://github.com/sumankrsh) for newer tools.

## Credits

No code was adapted from other projects. PDF text is read with [pypdf](https://github.com/py-pdf/pypdf) (BSD licence). Open-source submission-intake projects on GitHub mostly send each document to an LLM for extraction. This tool takes the other route: deterministic extraction you can trace line by line, checks you write as YAML, and a queue where only a named person with enough authority can decide.

## Licence

MIT. See [LICENSE](LICENSE).
