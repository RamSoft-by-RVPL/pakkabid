"""Scanned bids: pages that are pictures get a text layer from Tesseract, then the usual reader."""
import pathlib
import shutil

import numpy as np
import pymupdf
import pytest

from tender_agent import parse as P
from tender_agent import rules

ROOT = pathlib.Path(__file__).resolve().parent.parent
TENDER = ROOT / "data" / "tenders" / "GEM-2026-B-8193201.pdf"


def scan(src, dest, dpi=150):
    """What a scanner gives: every page a greyscale picture, no text."""
    doc, new = pymupdf.open(src), pymupdf.open()
    for p in doc:
        page = new.new_page(width=p.rect.width, height=p.rect.height)
        page.insert_image(page.rect, pixmap=p.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY))
    new.save(dest)
    return dest


def test_ruled_lines_are_found_once():
    dark = np.zeros((100, 400), dtype=bool)
    dark[10:13, 20:380] = True  # one thick line
    dark[50, 20:60] = True  # too short: a letter stroke, not a border
    assert P._long_runs(dark, 60) == [(10, 20, 380)]


@pytest.mark.parametrize("text,heading", [
    ("Financial Criteria \n", "Financial Criteria"),
    (". \nTurnover \n", "Turnover"),
    ("V. Termination Clause: \n", None),
    ("Copy of valid License, if applicable. \n", None),
    ("(i) Single order of at least 35%", None),
])
def test_a_heading_that_lost_its_number(text, heading):
    assert P._ocr_heading(text) == heading


def test_text_pdf_is_not_touched():
    p = P.parse(TENDER)
    assert p["ocr_pages"] == [] and p["unread_pages"] == []


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract is not installed")
def test_scanned_bid_reads_like_the_text_one(tmp_path):
    text = P.parse(TENDER)
    scanned = P.parse(scan(TENDER, tmp_path / TENDER.name))
    assert scanned["ocr_pages"] == list(range(1, text["pages"] + 1))
    keys = [k for k, v in text["fields"].items() if v is not None]
    same = [k for k in keys if text["fields"][k] == scanned["fields"][k]]
    assert len(same) >= len(keys) - 1, set(keys) - set(same)
    for k in ("min_turnover_lakh", "experience_years", "quantity", "emd_amount", "end_date", "delivery_days"):
        assert scanned["fields"][k] == text["fields"][k], k
    assert [c["heading"] for c in scanned["atc"]] == [c["heading"] for c in text["atc"]]
    w = rules.evaluate(scanned, {"avg_turnover_lakh": 10, "experience_years": 5})["warnings"]
    assert w[0]["title"] == "Read from a scanned PDF"


def test_no_tesseract_says_so(tmp_path, monkeypatch):
    path = scan(TENDER, tmp_path / TENDER.name, dpi=40)
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    p = P.parse(path)
    assert p["ocr_pages"] == [] and p["unread_pages"] == list(range(1, p["pages"] + 1))
    w = rules.evaluate(p, {"avg_turnover_lakh": 10, "experience_years": 5})["warnings"]
    assert w[0]["title"] == "Scanned pages could not be read" and w[0]["level"] == "high"
