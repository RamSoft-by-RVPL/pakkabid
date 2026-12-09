"""The buyer's side: vendors in plain words or a CSV, screened against one tender."""
import pathlib
import sys
from datetime import datetime

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import screening  # noqa: E402
from tender_agent import rules  # noqa: E402

BID = {"bid_no": "GEM/2026/B/1", "file": "x.pdf", "recognised": True, "atc": [], "clauses": {}, "sources": {},
       "fields": {"item_category": "Barcode Scanner (Q2)", "quantity": 77, "delivery_days": 15,
                  "min_turnover_lakh": 3, "experience_years": 3, "end_date": "2026-01-01T12:00:00"}}


def evaluate(parsed, profile):
    return rules.evaluate(parsed, profile, today=datetime(2026, 12, 7))


TEXT = """Apex Scan Systems
We make barcode scanners at our Noida plant, about 300 units a month. Turnover 4 crore, since 2014.

2. Kumar Steel - We make stainless steel vessels, about 1,000 units a month. Turnover 2 crore, since 2017.

NewTech Devices
We make handheld barcode scanners, only 40 units. Turnover 5 lakh, 4 years of experience."""


def test_plain_words_vendors():
    vendors = screening.parse_text(TEXT)
    assert [p["name"] for p, _ in vendors] == ["Apex Scan Systems", "Kumar Steel", "NewTech Devices"]
    assert vendors[0][0]["avg_turnover_lakh"] == 400 and vendors[0][0]["capacity"]["per"] == "month"
    assert "300 units a month" in vendors[0][1]["capacity"]


def test_grid_says_who_qualifies_and_why():
    r = screening.screen(BID, screening.parse_text(TEXT), evaluate)
    by = {x["name"]: x for x in r["rows"]}
    assert by["Apex Scan Systems"]["verdict"] == "eligible"
    assert by["Kumar Steel"]["failed"] == ["Deals in what is asked"]
    assert by["NewTech Devices"]["failed"] == ["Can supply the quantity in time"]
    assert r["rows"][0]["name"] == "Apex Scan Systems"  # qualifiers first
    assert "Bid still open" not in r["columns"]  # the closing date is not the vendor's doing
    assert r["counts"] == {"eligible": 1, "eligible_with_exemption": 0, "needs_review": 0, "not_eligible": 2}
    csv_text = screening.to_csv(r)
    assert csv_text.startswith("﻿Vendor,Verdict") and "Does not qualify" in csv_text


def test_csv_columns_win_over_words():
    text = screening.template_csv()
    vendors = screening.parse_csv(text)
    shree, kumar = vendors[0][0], vendors[1][0]
    assert shree["is_mse"] is True and shree["capacity"] == {"units": 1000, "per": "month", "unit": "units", "per_year": 12000}
    assert kumar["is_oem"] is False and kumar["avg_turnover_lakh"] == 40


def test_csv_needs_a_name_column_and_numbers():
    with pytest.raises(screening.VendorError, match="name"):
        screening.parse_csv("firm,turnover\nA,1\n")
    with pytest.raises(screening.VendorError, match="Row 2"):
        screening.parse_csv("name,avg_turnover_lakh\nA,lots\n")


def test_no_vendors():
    with pytest.raises(screening.VendorError):
        screening.screen(BID, [], evaluate)


def test_capacity_words_and_a_capacity_without_products():
    rows = screening.parse_csv("name,capacity_units,capacity_per\nA,100,monthly\nB,50,Daily\nC,10,annually\nD,5,fortnight\n")
    assert [r[0]["capacity"]["per"] for r in rows] == ["month", "day", "year", None]


def test_iso_said_in_words_is_on_file():
    from tender_agent import products
    d = products.describe("We make barcode scanners. ISO 9001:2015 and ISO 14001 certified.")
    assert d["figures"]["documents"] == ["ISO 9001 certificate", "ISO 14001 certificate"]
    assert "documents" not in products.describe("We make chairs. ISO 9001 applied for.")["figures"]


def test_reasons_speak_about_the_vendor():
    assert screening.for_buyer("The profile does not give the local content share.") == "The vendor did not give the local content share."
    assert "nothing the vendor listed" in screening.for_buyer("The bid asks for X; nothing you listed (Y) is that.")
