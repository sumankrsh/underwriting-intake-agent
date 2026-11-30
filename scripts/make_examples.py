"""Write the synthetic submission packs in examples/submissions/.

Run from the project root:  python scripts/make_examples.py

Every insured, broker, person, address and number is invented. Rerunning the
script writes the same files byte for byte.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples" / "submissions"


def write_text_pdf(path: Path, lines: list[str]) -> None:
    """A minimal one-page PDF with a real text layer (Helvetica, one line per row)."""

    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = "BT /F1 10 Tf 13 TL 56 760 Td\n" + "".join(f"({esc(line)}) Tj T*\n" for line in lines) + "ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def email(sender: str, sent: str, subject: str, body: list[str]) -> str:
    head = [
        f"From: {sender}",
        "To: new.business@harbourline-mutual.example",
        f"Date: {sent}",
        f"Subject: {subject}",
        "",
    ]
    return "\n".join(head + body) + "\n"


def application(rows: list[tuple[str, str]], title: str = "COMMERCIAL PROPERTY APPLICATION") -> list[str]:
    lines = [title, "Harbourline Mutual (synthetic example)", ""]
    lines += [f"{label}: {value}" for label, value in rows]
    return lines


SOV_HEADER = (
    "location,address,state,occupancy,construction,year_built,sprinklered,building_value,contents_value,bi_value"
)
LOSS_HEADER = "policy_year,carrier,claims,incurred,valued_as_of"


def write(pack: str, name: str, content: str) -> None:
    folder = OUT / pack
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(content, encoding="utf-8")


def main() -> None:
    # SUB-1001: complete and inside appetite.
    write(
        "SUB-1001",
        "cover-email.eml",
        email(
            '"Lena Ostrowski" <lena.ostrowski@lakeshore-brokers.example>',
            "Mon, 02 Nov 2026 09:14:00 -0600",
            "New submission: Northwind Bakery Co, property, 1 Jan 2027",
            [
                "Hello,",
                "",
                "Please find attached a new commercial property submission for Northwind Bakery Co,",
                "a two-site wholesale bakery. Application, schedule of values and five years of loss",
                "runs are attached. We would like terms by mid-December.",
                "",
                "Lena Ostrowski",
                "Lakeshore Brokers (synthetic)",
            ],
        ),
    )
    write(
        "SUB-1001",
        "application.txt",
        "\n".join(
            application(
                [
                    ("Named Insured", "Northwind Bakery Co"),
                    ("Mailing Address", "1180 W Fulton Market, Chicago, IL 60607"),
                    ("Broker", "Lakeshore Brokers"),
                    ("Line of Business", "Commercial Property"),
                    ("Proposed Effective Date", "01/01/2027"),
                    ("Expiration Date", "01/01/2028"),
                    ("Occupancy", "Wholesale bakery and bread distribution"),
                    ("NAICS Code", "311812"),
                    ("Annual Revenue", "$14,200,000"),
                    ("Number of Employees", "86"),
                    ("Total Insured Value", "$6,100,000"),
                    ("Requested Limit", "$6,100,000"),
                    ("Deductible", "$10,000"),
                    ("Prior Carrier", "Midway Casualty (synthetic)"),
                    ("Signed By", "Tomas Reyes, CFO, 28 Oct 2026"),
                ]
            )
        )
        + "\n",
    )
    write(
        "SUB-1001",
        "sov.csv",
        "\n".join(
            [
                SOV_HEADER,
                "1,1180 W Fulton Market Chicago,IL,Bakery,Joisted masonry,1988,Yes,2600000,900000,700000",
                "2,455 Industrial Dr Elgin,IL,Warehouse,Non-combustible,2004,Yes,1200000,500000,200000",
            ]
        )
        + "\n",
    )
    write(
        "SUB-1001",
        "loss-runs.csv",
        "\n".join(
            [
                LOSS_HEADER,
                "2022,Midway Casualty,0,0,2026-10-15",
                "2023,Midway Casualty,1,22400,2026-10-15",
                "2024,Midway Casualty,0,0,2026-10-15",
                "2025,Midway Casualty,1,15800,2026-10-15",
                "2026,Midway Casualty,0,0,2026-10-15",
            ]
        )
        + "\n",
    )

    # SUB-1002: complete, but above standard authority, a large loss year and a referral occupancy.
    write(
        "SUB-1002",
        "cover-email.eml",
        email(
            '"Raj Bhattacharya" <raj.b@northgate-risk.example>',
            "Wed, 04 Nov 2026 15:40:00 -0600",
            "Alder Street Cold Storage: property renewal from incumbent",
            [
                "Hi team,",
                "",
                "Attached is the application (PDF), SOV for three sites and five years of currently",
                "valued loss runs for Alder Street Cold Storage. The 2024 year includes a refrigeration",
                "failure claim that is now closed.",
                "",
                "Raj Bhattacharya, Northgate Risk Partners (synthetic)",
            ],
        ),
    )
    write_text_pdf(
        OUT / "SUB-1002" / "application.pdf",
        application(
            [
                ("Named Insured", "Alder Street Cold Storage LLC"),
                ("Mailing Address", "2200 Alder St, Milwaukee, WI 53204"),
                ("Broker", "Northgate Risk Partners"),
                ("Line of Business", "Commercial Property"),
                ("Proposed Effective Date", "February 1, 2027"),
                ("Expiration Date", "February 1, 2028"),
                ("Occupancy", "Cold storage warehousing for food distributors"),
                ("Annual Revenue", "$9,800,000"),
                ("Number of Employees", "41"),
                ("Total Insured Value", "$18.4m"),
                ("Requested Limit", "$18,400,000"),
                ("Deductible", "$25,000"),
                ("Prior Carrier", "Great Lakes Indemnity (synthetic)"),
                ("Signed By", "Ana Kovac, Managing Member, 30 Oct 2026"),
            ]
        ),
    )
    write(
        "SUB-1002",
        "sov.csv",
        "\n".join(
            [
                SOV_HEADER,
                "1,2200 Alder St Milwaukee,WI,Cold storage,Non-combustible,1979,Yes,6200000,2100000,900000",
                "2,18 Harbor Rd Racine,WI,Cold storage,Non-combustible,1996,Yes,4100000,1600000,600000",
                "3,901 Commerce Way Kenosha,WI,Cold storage,Masonry non-combustible,2011,Yes,2000000,600000,300000",
            ]
        )
        + "\n",
    )
    write(
        "SUB-1002",
        "loss-runs.csv",
        "\n".join(
            [
                LOSS_HEADER,
                "2022,Great Lakes Indemnity,1,8200,2026-09-30",
                "2023,Great Lakes Indemnity,0,0,2026-09-30",
                "2024,Great Lakes Indemnity,2,312500,2026-09-30",
                "2025,Great Lakes Indemnity,1,6100,2026-09-30",
                "2026,Great Lakes Indemnity,0,0,2026-09-30",
            ]
        )
        + "\n",
    )

    # SUB-1003: no SOV, no loss runs, a placeholder answer, an old building and short notice.
    write(
        "SUB-1003",
        "cover-email.eml",
        email(
            '"Marisol Grant" <mgrant@prairie-insurance-group.example>',
            "Sat, 14 Nov 2026 11:02:00 -0600",
            "URGENT: Ridgeline Auto Body, needs cover from 11/20",
            [
                "Hi,",
                "",
                "Client's current policy is non-renewing. Application attached; SOV and loss runs to follow.",
                "We need a quote quickly if possible.",
                "",
                "Marisol",
            ],
        ),
    )
    write(
        "SUB-1003",
        "application.txt",
        "\n".join(
            application(
                [
                    ("Named Insured", "Ridgeline Auto Body Inc"),
                    ("Mailing Address", "77 Ridgeline Pkwy, Fort Wayne, IN 46802"),
                    ("Broker", "Prairie Insurance Group"),
                    ("Line of Business", "Commercial Property"),
                    ("Proposed Effective Date", "11/20/2026"),
                    ("Expiration Date", "11/20/2027"),
                    ("Occupancy", "Auto body repair and paint shop"),
                    ("Construction", "Masonry"),
                    ("Year Built", "1962"),
                    ("Sprinklered", "TBD"),
                    ("Total Insured Value", "$2,300,000"),
                    ("Requested Limit", "$2,300,000"),
                    ("Deductible", "$5,000"),
                    ("Signed By", "Dale Hutchins, Owner, 12 Nov 2026"),
                ]
            )
        )
        + "\n",
    )

    # SUB-1004: outside appetite (excluded occupancy and an out-of-area location).
    write(
        "SUB-1004",
        "cover-email.eml",
        email(
            '"Owen Pratt" <owen.pratt@buckeye-commercial.example>',
            "Tue, 10 Nov 2026 08:30:00 -0500",
            "Pinecrest Fireworks Supply: property submission",
            [
                "Good morning,",
                "",
                "Complete submission attached for Pinecrest Fireworks Supply, two retail sites.",
                "",
                "Owen Pratt, Buckeye Commercial Insurance (synthetic)",
            ],
        ),
    )
    write(
        "SUB-1004",
        "application.txt",
        "\n".join(
            application(
                [
                    ("Named Insured", "Pinecrest Fireworks Supply"),
                    ("Mailing Address", "5 Pinecrest Ln, Dayton, OH 45402"),
                    ("Broker", "Buckeye Commercial Insurance"),
                    ("Line of Business", "Commercial Property"),
                    ("Proposed Effective Date", "2027-01-15"),
                    ("Expiration Date", "2028-01-15"),
                    ("Occupancy", "Retail and wholesale fireworks and novelty goods"),
                    ("Total Insured Value", "$3,450,000"),
                    ("Requested Limit", "$3,450,000"),
                    ("Deductible", "$10,000"),
                    ("Signed By", "Jo Ellen Marsh, President, 6 Nov 2026"),
                ]
            )
        )
        + "\n",
    )
    write(
        "SUB-1004",
        "sov.csv",
        "\n".join(
            [
                SOV_HEADER,
                "1,5 Pinecrest Ln Dayton,OH,Retail store,Non-combustible,1999,Yes,1500000,700000,250000",
                "2,3300 Dixie Hwy Florence,KY,Retail store,Non-combustible,2008,Yes,600000,300000,100000",
            ]
        )
        + "\n",
    )
    write(
        "SUB-1004",
        "loss-runs.csv",
        "\n".join(
            [
                LOSS_HEADER,
                "2022,Ohio Valley Mutual,0,0,2026-10-01",
                "2023,Ohio Valley Mutual,0,0,2026-10-01",
                "2024,Ohio Valley Mutual,1,4300,2026-10-01",
                "2025,Ohio Valley Mutual,0,0,2026-10-01",
                "2026,Ohio Valley Mutual,0,0,2026-10-01",
            ]
        )
        + "\n",
    )

    # SUB-1005: the application and the SOV disagree on value, and the loss runs are stale.
    write(
        "SUB-1005",
        "cover-email.eml",
        email(
            '"Priya Natarajan" <pnatarajan@twincities-brokerage.example>',
            "Mon, 16 Nov 2026 13:25:00 -0600",
            "Copperleaf Dental Group: new property submission",
            [
                "Hello,",
                "",
                "Attached: application, SOV for three clinics and loss runs from the incumbent.",
                "",
                "Priya Natarajan, Twin Cities Brokerage (synthetic)",
            ],
        ),
    )
    write(
        "SUB-1005",
        "application.txt",
        "\n".join(
            application(
                [
                    ("Named Insured", "Copperleaf Dental Group PLLC"),
                    ("Mailing Address", "410 Nicollet Mall, Minneapolis, MN 55401"),
                    ("Broker", "Twin Cities Brokerage"),
                    ("Line of Business", "Commercial Property"),
                    ("Proposed Effective Date", "1 March 2027"),
                    ("Expiration Date", "1 March 2028"),
                    ("Occupancy", "Dental clinics"),
                    ("Total Insured Value", "$4,200,000"),
                    ("Requested Limit", "$4,200,000"),
                    ("Deductible", "$5,000"),
                    ("Signed By", "Dr. Helen Brandt, Managing Partner, 13 Nov 2026"),
                ]
            )
        )
        + "\n",
    )
    write(
        "SUB-1005",
        "sov.csv",
        "\n".join(
            [
                SOV_HEADER,
                "1,410 Nicollet Mall Minneapolis,MN,Dental clinic,Fire resistive,2001,Yes,1400000,620000,180000",
                "2,88 Grand Ave St Paul,MN,Dental clinic,Joisted masonry,1984,Yes,1150000,540000,160000",
                "3,2700 Hwy 7 Hopkins,MN,Dental clinic,Non-combustible,2015,Yes,620000,320000,122000",
            ]
        )
        + "\n",
    )
    write(
        "SUB-1005",
        "loss-runs.csv",
        "\n".join(
            [
                LOSS_HEADER,
                "2021,North Star Insurance,0,0,2026-04-30",
                "2022,North Star Insurance,1,9800,2026-04-30",
                "2023,North Star Insurance,0,0,2026-04-30",
                "2024,North Star Insurance,0,0,2026-04-30",
                "2025,North Star Insurance,1,3100,2026-04-30",
            ]
        )
        + "\n",
    )
    print(f"wrote {sum(1 for _ in OUT.rglob('*') if _.is_file())} files under {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
