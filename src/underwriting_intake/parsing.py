"""Reading submission files and turning loose text into typed values."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

TEXT_SUFFIXES = {".txt", ".md", ".eml"}
CSV_SUFFIXES = {".csv"}
PDF_SUFFIXES = {".pdf"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | CSV_SUFFIXES | PDF_SUFFIXES


class ReadError(Exception):
    """A file in a submission pack could not be read."""


@dataclass
class SourceFile:
    """One file from a submission pack, as text lines."""

    name: str
    suffix: str
    lines: list[str]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def read_file(path: Path) -> SourceFile:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ReadError(f"{path.name}: unsupported file type {suffix or '(none)'}")
    if suffix in PDF_SUFFIXES:
        text = read_pdf_text(path)
    else:
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
    return SourceFile(name=path.name, suffix=suffix, lines=text.splitlines())


def read_pdf_text(path: Path) -> str:
    """Extract the text layer of a PDF. Scanned PDFs (images only) give no text."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, OSError, ValueError) as exc:
        raise ReadError(f"{path.name}: could not read PDF ({exc})") from exc
    text = "\n".join(pages)
    if not text.strip():
        raise ReadError(f"{path.name}: the PDF has no text layer (scanned PDFs need OCR first)")
    return text


def read_csv_rows(source: SourceFile) -> list[tuple[int, dict[str, str]]]:
    """Rows of a CSV file with normalised headers, each with its 1-based line number."""
    reader = csv.reader(io.StringIO(source.text))
    rows: list[tuple[int, dict[str, str]]] = []
    header: list[str] | None = None
    for index, cells in enumerate(reader, start=1):
        if not any(c.strip() for c in cells):
            continue
        if header is None:
            header = [normalise_key(c) for c in cells]
            continue
        rows.append((index, {header[i]: cells[i].strip() for i in range(min(len(header), len(cells)))}))
    return rows


def normalise_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")


_MONEY = re.compile(
    r"(?:usd|us\$|\$)?\s*(-?\d{1,3}(?:,\d{3})+|-?\d+(?:\.\d+)?)\s*(k|m|mm|million|bn|b|billion)?\b",
    re.IGNORECASE,
)
_SCALE = {"k": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}


def parse_money(text: str) -> float | None:
    """'$18,400,000', '18.4m', 'USD 2.5 million', '250k' -> a number of dollars."""
    if text is None:
        return None
    match = _MONEY.search(text.replace(" ", " "))
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    scale = (match.group(2) or "").lower()
    return number * _SCALE.get(scale, 1.0)


_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")
_MDY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")


def parse_date(text: str) -> date | None:
    """ISO dates, US MM/DD/YYYY, '1 February 2027', 'Feb 1, 2027' and RFC 2822 email dates."""
    if not text:
        return None
    for pattern, order in ((_ISO, "ymd"), (_DMY, "dmy"), (_MDY, "mdy"), (_US, "us")):
        for match in pattern.finditer(text):
            a, b, c = match.groups()
            try:
                if order == "ymd":
                    return date(int(a), int(b), int(c))
                if order == "us":
                    return date(int(c), int(a), int(b))
                if order == "dmy":
                    month = _MONTHS.get(b.lower())
                    if month:
                        return date(int(c), month, int(a))
                if order == "mdy":
                    month = _MONTHS.get(a.lower())
                    if month:
                        return date(int(c), month, int(b))
            except ValueError:
                continue
    return None


def parse_yes_no(text: str) -> str | None:
    """Sprinkler-style answers: 'yes', 'no' or 'partial'."""
    if not text:
        return None
    low = text.strip().lower()
    if re.match(r"^(partial|partly|part)\b", low):
        return "partial"
    if re.match(r"^(yes|y|true|fully|full|sprinklered)\b", low):
        return "yes"
    if re.match(r"^(no|n|none|false|not sprinklered|unsprinklered)\b", low):
        return "no"
    return None


def parse_int(text: str) -> int | None:
    if not text:
        return None
    match = re.search(r"-?\d[\d,]*", text)
    if not match:
        return None
    try:
        return int(match.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_email_date(text: str) -> date | None:
    """The date in an email 'Date:' header (RFC 2822), falling back to parse_date."""
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError, IndexError):
        return parse_date(text)


def format_money(value: float | None) -> str:
    if value is None:
        return "-"
    return f"${value:,.0f}"


def today() -> date:
    return datetime.now().date()
