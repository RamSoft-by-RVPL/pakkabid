import json
import pathlib
import re

import pymupdf
import pytest

from tender_agent.parse import parse

TENDERS = sorted((pathlib.Path(__file__).parent.parent / "data/tenders").glob("*.pdf"))
SAFES = next(p for p in TENDERS if p.name == "GEM-2026-B-8298341.pdf")


def test_known_bid_reads_exactly():
    p = parse(SAFES)
    f = p["fields"]
    assert p["bid_no"] == "GEM/2026/B/8298341" and p["pages"] == 9
    assert f["end_date"] == "2026-12-11T13:00:00"
    assert f["organisation"] == "Punjab National Bank (pnb)"
    assert f["item_category"] == "Safes (V3) ISI Marked to IS 550 (Q2)"
    assert (f["quantity"], f["min_turnover_lakh"], f["oem_turnover_lakh"]) == (11, 55, 440)
    assert (f["experience_years"], f["past_performance_pct"]) == (3, 80)
    assert (f["mse_relaxation"], f["startup_relaxation"]) == ("none", "none")
    assert (f["emd_amount"], f["epbg_pct"], f["epbg_months"]) == (220000, 3, 12)
    assert f["estimated_value"] == 11000000 and f["delivery_days"] == 15
    assert f["bis_required"] is True and f["mii_only_local"] is True
    assert f["documents_required"] == ["Experience Criteria", "Past Performance", "Bidder Turnover",
                                       "Certificate (Requested in ATC)", "OEM Authorization Certificate",
                                       "OEM Annual Turnover"]
    assert p["sources"]["min_turnover_lakh"]["page"] == 1
    assert p["sources"]["emd_amount"]["page"] == 3
    assert [c["n"] for c in p["atc"]] == [1, 2, 3, 4]


@pytest.mark.parametrize("pdf", TENDERS, ids=lambda p: p.stem)
def test_every_tender_has_the_core_fields(pdf):
    p = parse(pdf)
    f = p["fields"]
    assert re.fullmatch(r"GEM/\d{4}/B/\d{7}", p["bid_no"])
    assert p["bid_no"].replace("/", "-") == pdf.stem
    for key in ("end_date", "item_category", "quantity", "bid_type"):
        assert f[key], key
    assert f["organisation"] or f["department"] or f["ministry"]
    assert f["organisation"] != "N/a"
    assert f["mse_relaxation"] in ("none", "experience", "turnover", "experience_and_turnover")
    json.dumps(p)


@pytest.mark.parametrize("pdf", TENDERS, ids=lambda p: p.stem)
def test_money_fields_appear_in_the_raw_text(pdf):
    """Independent of the table reader: every figure parsed must be printed somewhere in the PDF."""
    f = parse(pdf)["fields"]
    raw = re.sub(r"\s+", " ", " ".join(page.get_text() for page in pymupdf.open(pdf)))
    for key in ("min_turnover_lakh", "oem_turnover_lakh"):
        if f[key] is not None:
            assert re.search(rf"\b{f[key]:g} Lakh", raw), key
    for key in ("emd_amount", "estimated_value"):
        if f[key] is not None:
            assert re.search(rf"\b{f[key]}\b", raw), key
    assert ("Minimum Average Annual Turnover" in raw) == (f["min_turnover_lakh"] is not None)
    assert ("EMD Amount" in raw) == (f["emd_amount"] is not None)
    assert ("Years of Past Experience Required" in raw) == (f["experience_years"] is not None)


def get(name):
    return parse(next(p for p in TENDERS if p.name == name))["fields"]


def test_rows_found_by_the_audit():
    assert get("GEM-2026-B-8289287.pdf")["govt_sellers_only"] is True
    assert get("GEM-2026-B-8298341.pdf")["govt_sellers_only"] is None
    goat = get("GEM-2026-B-8325858.pdf")
    assert goat["mii_reserved"] is True and goat["local_content_class1_pct"] == 100
    assert goat["delivery_days"] == 360
    assert get("GEM-2026-B-8288570.pdf")["delivery_days"] == 15
    assert get("GEM-2026-B-8326312.pdf")["inspection_required"] is True
    assert get("GEM-2026-B-8325922.pdf")["mse_pref_buyer_state_only"] is True
    assert get("GEM-2026-B-8298341.pdf")["mse_pref_buyer_state_only"] is False


def test_rows_found_by_the_audit_second_pass():
    assert get("GEM-2026-B-8338621.pdf")["mse_reserved"] is True
    assert get("GEM-2026-B-8339611.pdf")["pac_make_model"] == "bcs 290is"
    assert get("GEM-2026-B-8281892.pdf")["delivery_days"] == 45
    assert get("GEM-2026-B-8281934.pdf")["delivery_days"] == 45
    assert get("GEM-2026-B-8333666.pdf")["delivery_days"] == 15


def test_a_pdf_that_is_not_a_bid_is_not_recognised():
    other = TENDERS[0].parent.parent / "atc_files" / "GEM-2026-B-8333655-atc1.pdf"
    assert parse(other)["recognised"] is False
    assert parse(TENDERS[0])["recognised"] is True


def test_no_deposit_asked_is_read_not_assumed():
    every = [parse(p) for p in TENDERS]
    emd = [p["fields"]["emd_required"] for p in every]
    epbg = [p["fields"]["epbg_required"] for p in every]
    assert (emd.count(False), emd.count(True), emd.count(None)) == (36, 24, 0)
    assert (epbg.count(False), epbg.count(True), epbg.count(None)) == (44, 16, 0)
    for p in every:
        assert (p["fields"]["emd_amount"] is not None) == p["fields"]["emd_required"]
        assert "page" in p["sources"]["emd_required"] and "page" in p["sources"]["epbg_required"]


def test_excel_sheet_asked_outside_the_table():
    assert get("GEM-2026-B-8328143.pdf")["excel_upload"] == "indent - 1795856233.xlsx"
    assert get("GEM-2026-B-8298341.pdf")["excel_upload"] is None
