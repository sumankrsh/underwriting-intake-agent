from datetime import date

import pytest

from underwriting_intake.extract import parse_state
from underwriting_intake.parsing import parse_date, parse_email_date, parse_int, parse_money, parse_yes_no


@pytest.mark.parametrize(
    "text, expected",
    [
        ("$18,400,000", 18_400_000),
        ("$18.4m", 18_400_000),
        ("USD 2.5 million", 2_500_000),
        ("250k", 250_000),
        ("10000", 10_000),
        ("no number", None),
    ],
)
def test_parse_money(text, expected):
    assert parse_money(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2027-01-15", date(2027, 1, 15)),
        ("01/02/2027", date(2027, 1, 2)),  # US month/day order
        ("1 March 2027", date(2027, 3, 1)),
        ("February 1, 2027", date(2027, 2, 1)),
        ("Feb 1st 2027", date(2027, 2, 1)),
        ("13/45/2027", None),
        ("soon", None),
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text) == expected


def test_email_date_header():
    assert parse_email_date("Mon, 02 Nov 2026 09:14:00 -0600") == date(2026, 11, 2)


def test_yes_no_and_int():
    assert parse_yes_no("Yes - wet system") == "yes"
    assert parse_yes_no("Partial (warehouse only)") == "partial"
    assert parse_yes_no("No") == "no"
    assert parse_yes_no("TBD") is None
    assert parse_int("86 full-time") == 86
    assert parse_int("1,250") == 1250


def test_parse_state():
    assert parse_state("wi") == "WI"
    assert parse_state("2200 Alder St, Milwaukee, WI 53204") == "WI"
    assert parse_state("Somewhere, ZZ 12345") is None
