"""Tests for bidpack.py. Run with: pytest

The PDF is read back with pymupdf, so the checks are on what is really on the page.
"""

import ast
import copy
import json
import re
import subprocess
import sys
import xml.dom.minidom
import zipfile
from datetime import datetime
from pathlib import Path

import pymupdf
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from tender_agent import bidpack  # noqa: E402
from tender_agent.bidpack import build_pack  # noqa: E402

MODULE = ROOT / "tender_agent" / "bidpack.py"
SAMPLES = ROOT / "handoff" / "manas-bidpack" / "samples"
NAMES = ["exempt_mse", "not_eligible_startup", "eligible_established"]

VERDICT_WORDS = {
    "eligible": "Eligible",
    "eligible_with_exemption": "Eligible under the MSE or startup relaxation",
    "not_eligible": "Not eligible",
    "needs_review": "Needs a human check",
}

T_BLACKLIST = "Undertaking of non-blacklisting"
T_LAND_BORDER = "Declaration under Rule 144 (xi) of the General Financial Rules (land border)"
T_ACCEPT = "Acceptance of bid terms (no deviation)"
T_MSE = "Declaration of MSE status"
T_STARTUP = "Declaration of startup status"
T_LOCAL = "Self-certification of local content (Make in India)"
T_EMD = "Request for exemption from the deposit (EMD)"
T_COVER = "Submission of bid documents"

DRAFT_NOTE = (
    "Draft prepared by PakkaBid. The firm must check this against the "
    "tender and its own records, then sign."
)
PREPARED = (
    "Prepared by PakkaBid for review. Check every line against the "
    "tender before you sign. Nothing here has been submitted."
)

# Characters that must never reach the page.
BANNED = {
    "rupee sign": "₹",
    "black box": "■",
    "replacement character": "�",
    "em dash": "—",
    "en dash": "–",
    "right arrow": "→",
    "left arrow": "←",
}


# ---------------------------------------------------------------- helpers


def load(name):
    return json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def build(data, path):
    return build_pack(data.get("parsed"), data.get("profile"), data.get("result"), str(path))


def page_texts(path):
    with pymupdf.open(path) as doc:
        return [page.get_text() for page in doc]


def squash(text):
    """Collapse all white space, so a title that wraps still matches."""
    return " ".join(text.replace(" ", " ").split())


def full_text(path):
    return squash(" ".join(page_texts(path)))


def letters_of(path):
    """The letters file written next to the report."""
    return Path(str(path)[:-4] + "-letters.pdf")


def letter_pages(path):
    return [squash(t) for t in page_texts(letters_of(path))]


def letters_text(path):
    return " ".join(letter_pages(path))


def assert_clean(text):
    assert "None" not in text
    for name, ch in BANNED.items():
        assert ch not in text, f"{name} found in the PDF text"
    for ch in text:
        assert ord(ch) <= 0xFF, f"character outside Latin-1 in the PDF text: {ch!r}"


def assert_inside_page(path, tolerance=1.0, fonts_ok=("Helvetica", "Helvetica-Bold")):
    """No text outside the 18 mm margins (the footer band is allowed), only the
    expected fonts, and no page that holds nothing but its footer."""
    margin = 18 * 72 / 25.4
    with pymupdf.open(path) as doc:
        for number, page in enumerate(doc, start=1):
            rect = page.rect
            fonts = {f[3] for f in page.get_fonts()}
            assert fonts <= set(fonts_ok), (
                f"page {number}: fonts {fonts}. Another font means a character that could not be drawn"
            )
            assert page.get_text().strip().count("\n") >= 1, f"page {number} is blank but for the footer"
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        if not span["text"].strip():
                            continue
                        x0, y0, x1, y1 = span["bbox"]
                        where = f"page {number}: {span['text'][:40]!r}"
                        assert x0 >= margin - tolerance, where
                        assert x1 <= rect.width - margin + tolerance, where
                        assert y0 >= margin - 4, where
                        assert y1 <= rect.height - 18, where  # above the paper edge


def expected_declarations(data):
    """The 'include when' table from the brief, written out again on its own."""
    fields = data["parsed"]["fields"]
    profile = data["profile"]

    def relaxed(key):
        return fields.get(key) not in (None, "none")

    emd_set = fields.get("emd_amount") is not None
    # the MSE Policy covers a maker of the goods or a provider of the service, not a reseller of goods
    covered = profile.get("is_mse") and (profile.get("is_oem") or bidpack._is_service(fields.get("item_category")))
    titles = [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT]
    if profile.get("is_mse") and (relaxed("mse_relaxation") or (covered and (fields.get("mse_purchase_pref") is True or emd_set))):
        titles.append(T_MSE)
    if profile.get("is_startup") and relaxed("startup_relaxation"):
        titles.append(T_STARTUP)
    if fields.get("mii_only_local") is True or fields.get("mii_purchase_pref") is True:
        pct, floor = profile.get("local_content_pct"), fields.get("local_content_class2_pct") or 20
        if not isinstance(pct, (int, float)) or pct >= floor:  # below the Class-II floor: nothing to certify
            titles.append(T_LOCAL)
    if emd_set and (covered or profile.get("is_startup")):
        titles.append(T_EMD)
    return titles


@pytest.fixture
def fixed_now(monkeypatch):
    """Freeze 'today' at 6 Dec 2026, 10:00 so date checks do not depend on the clock."""
    monkeypatch.setattr(bidpack, "_now", lambda: datetime(2026, 12, 6, 10, 0))


# ---------------------------------------------------------------- the three samples


@pytest.mark.parametrize("name", NAMES)
def test_sample_builds_and_page_count_matches(name, tmp_path):
    out = tmp_path / f"{name}.pdf"
    info = build(load(name), out)
    assert out.exists() and out.stat().st_size > 2000
    assert set(info) == {"path", "pages", "declarations", "blanks", "letters_path", "letters_pages", "docx_path", "letters"}
    assert info["path"] == str(out)
    assert info["letters_path"] == str(letters_of(out))
    assert info["letters"] == [T_COVER] + info["declarations"]
    with pymupdf.open(out) as doc:
        assert doc.page_count == info["pages"]
    with pymupdf.open(info["letters_path"]) as doc:
        assert doc.page_count == info["letters_pages"] == len(info["letters"])  # one letter a page
    import zipfile
    with zipfile.ZipFile(info["docx_path"]) as z:
        body = z.read("word/document.xml").decode()
        assert "word/styles.xml" in z.namelist()
    for title in info["letters"]:
        assert title in body.replace("&amp;", "&")


@pytest.mark.parametrize("name", NAMES)
def test_sample_shows_bid_number_item_and_verdict(name, tmp_path):
    data = load(name)
    out = tmp_path / "pack.pdf"
    build(data, out)
    pages = page_texts(out)
    text = squash(" ".join(pages))
    first = squash(pages[0])
    bid_no = data["parsed"]["bid_no"]
    assert bid_no in first
    assert data["parsed"]["fields"]["item_category"] in first
    first_lines = [line.strip() for line in pages[0].splitlines()]
    assert VERDICT_WORDS[data["result"]["verdict"]] in first_lines  # the whole line, not a part of it
    assert "Bid pack" in first
    assert PREPARED in first
    # The bid number and a page number are in the footer of every page.
    for number, page in enumerate(pages, start=1):
        page = squash(page)
        assert bid_no in page
        assert f"Page {number} of {len(pages)}" in page
        assert "PakkaBid" in page
    assert text.count(bid_no) >= len(pages)


@pytest.mark.parametrize("name", NAMES)
def test_sample_declarations_follow_the_rules(name, tmp_path):
    data = load(name)
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    assert info["declarations"] == expected_declarations(data)

    report = full_text(out)
    letters = letter_pages(out)
    for text in (report, " ".join(letters)):
        for title in info["declarations"]:
            assert title in text
        for title in (T_MSE, T_STARTUP, T_LOCAL, T_EMD):
            if title not in info["declarations"]:
                assert title not in text

    # The covering letter, then one declaration per page, in order, in their own file.
    assert "Subject: Submission of bid documents" in letters[0]
    for title, page in zip(info["declarations"], letters[1:]):
        assert f"Subject: {title}" in page
        assert "Seal of the firm" in page and "(Signature of the Authorised Signatory)" in page
        assert data["profile"]["name"] in page
        assert data["profile"]["name"].upper() in page  # the letterhead
    # The letters go to the buyer: the firm's papers, with no word of the tool.
    for page in letters:
        assert "PakkaBid" not in page and "Draft" not in page
    assert "Subject:" not in report


def test_expected_declarations_per_sample(tmp_path):
    got = {name: build(load(name), tmp_path / f"{name}.pdf")["declarations"] for name in NAMES}
    # The MSE sample is a trader (is_oem false): no deposit exemption request, as in the rules engine.
    assert got["exempt_mse"] == [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT, T_MSE, T_LOCAL]
    # The startup sample has no MSE page, and no startup page as the tender gives no relaxation.
    assert got["not_eligible_startup"] == [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT, T_LOCAL, T_EMD]
    assert got["eligible_established"] == [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT]


@pytest.mark.parametrize("name", NAMES)
def test_sample_text_is_clean_and_inside_the_page(name, tmp_path):
    out = tmp_path / "pack.pdf"
    build(load(name), out)
    assert_clean(" ".join(page_texts(out)))
    assert_inside_page(out)
    assert_clean(" ".join(page_texts(letters_of(out))))
    assert_inside_page(letters_of(out), fonts_ok=("Times-Roman", "Times-Bold"))


def test_blanks_per_sample(tmp_path):
    got = {name: build(load(name), tmp_path / f"{name}.pdf")["blanks"] for name in NAMES}
    assert got["exempt_mse"] == ["oem_name", "works_address"]  # a reseller: the maker and its works are for the firm to write
    assert got["eligible_established"] == [
        "address", "gstin", "pan", "signatory_name", "signatory_designation", "place",
    ]
    assert set(got["not_eligible_startup"]) == {
        "address", "gstin", "pan", "signatory_name", "signatory_designation", "place",
        "local_content_pct", "dpiit_no", "works_address",
    }
    for blanks in got.values():
        assert len(blanks) == len(set(blanks))


def test_report_content_of_the_mse_sample(tmp_path, fixed_now):
    data = load("exempt_mse")
    out = tmp_path / "pack.pdf"
    build(data, out)
    pages = [squash(t) for t in page_texts(out)]
    first, text = pages[0], " ".join(pages)
    # Summary: buyer falls back to the department because organisation is "N/a".
    assert "Forests And Environment Department Gujarat" in first
    assert "N/a" not in text
    assert "7,50,000" in first
    assert "10 Dec 2026, 18:00" in first
    assert "4 days left" in first
    assert "Rs 30,000" in first and "Rs 10,00,000" in first and "5% for 6 months" in first
    # Sections, in order.
    order = [text.index(t) for t in ("Eligibility checks", "Document checklist", "Warnings", "Buyer's extra terms", "Letters to sign")]
    assert order == sorted(order)
    assert "10 documents asked, 2 ready, 8 to arrange" in text
    # Missing documents come before the ones the firm has.
    assert text.index("Past Performance") < text.index("Experience Criteria", text.index("Document checklist"))
    # Checks carry the page and the clause text.
    assert "Tender text: Minimum Average Annual Turnover of the bidder" in text
    checks_part = text[text.index("Eligibility checks"):text.index("Document checklist")]
    assert checks_part.count("p. 1") == 2
    warnings_part = text[text.index("Warnings"):text.index("Buyer's extra terms")]
    assert warnings_part.count("p. 3") == 2
    # Warnings: high before medium.
    assert text.index("EMD of Rs 30,000 must be paid") < text.index("Performance guarantee of 5% for 6 months")
    # The letters use the profile and the tender.
    text = letters_text(out)
    assert "UDYAM-MH-00-0000000" in text
    assert "local content of the offered item is 60 percent" in text
    assert "'Class-I local supplier'" in text  # 60 percent clears the 50 percent bar
    assert "50 percent for a Class-I local supplier and 20 percent for a Class-II local supplier." in text
    assert T_EMD not in text  # trader
    assert "we are the manufacturer" not in text
    maker = load("exempt_mse")
    maker["profile"]["is_oem"] = True
    build(maker, out)
    text = letters_text(out)
    assert T_EMD in text
    assert "Earnest Money Deposit (EMD) of Rs 30,000, stated on page 3" in text
    assert "as the tender provides on page 3" in text
    assert "Micro or Small Enterprise with Udyam Registration Number UDYAM-MH-00-0000000" in text
    assert "A. Kumar" in text and "Proprietor" in text
    assert "Ref. No.: ESM/GeM/8333684/01" in text and "To, The Buyer," in text and "Sir/Madam," in text


# ---------------------------------------------------------------- wording rules


@pytest.mark.parametrize("name", NAMES)
def test_wording_rules(name, tmp_path):
    out = tmp_path / "pack.pdf"
    build(load(name), out)
    text = (full_text(out) + " " + letters_text(out)).lower()
    for phrase in (
        "exemption is granted", "exemption has been granted", "is exempt from",
        "official gem format", "official format", "prescribed format",
    ):
        assert phrase not in text


# ---------------------------------------------------------------- awkward inputs


def test_empty_lists_still_build(tmp_path):
    data = load("exempt_mse")
    data["result"]["checks"] = []
    data["result"]["documents"] = []
    data["result"]["warnings"] = []
    data["parsed"]["atc"] = []
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    text = full_text(out)
    assert info["pages"] >= 2
    assert "Buyer's extra terms" not in text
    assert "PART 5 OF 5" in text and "PART 6" not in text and "PART 5 OF 6" not in text
    assert_inside_page(out)
    assert "No eligibility checks were returned" in text
    assert "No documents were listed" in text
    assert "No warnings were raised" in text
    assert_clean(text)


def null_everything(value):
    """Every leaf value becomes None, lists become empty."""
    if isinstance(value, dict):
        return {k: null_everything(v) for k, v in value.items()}
    if isinstance(value, list):
        return []
    return None


def test_every_optional_field_null_still_builds(tmp_path):
    data = load("exempt_mse")
    for key in ("address", "gstin", "pan", "udyam_no", "dpiit_no", "signatory_name",
                "signatory_designation", "place", "local_content_pct"):
        data["profile"][key] = None
    data["parsed"]["fields"] = {k: None for k in data["parsed"]["fields"]}
    data["parsed"]["sources"] = {}
    data["parsed"]["clauses"] = {}
    for row in data["result"]["checks"] + data["result"]["documents"] + data["result"]["warnings"]:
        for key in list(row):
            row[key] = None
    for row in data["parsed"]["atc"]:
        for key in list(row):
            row[key] = None
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    text = full_text(out)
    assert info["declarations"] == [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT]
    assert "No end date read" in text
    assert_clean(text)
    assert_inside_page(out)


@pytest.mark.parametrize(
    "parsed, profile, result",
    [
        (None, None, None),
        ({}, {}, {}),
        ({"fields": None, "sources": None, "clauses": None, "atc": None}, {"name": None}, {"checks": None}),
        ({"fields": [], "atc": "text", "bid_no": 5}, {"documents": None}, {"verdict": 3, "checks": "x", "documents": [None, 1, "a"], "warnings": [[]]}),
        (null_everything(load("not_eligible_startup")["parsed"]), null_everything(load("not_eligible_startup")["profile"]), null_everything(load("not_eligible_startup")["result"])),
    ],
)
def test_broken_shapes_never_crash(parsed, profile, result, tmp_path):
    out = tmp_path / "pack.pdf"
    info = build_pack(parsed, profile, result, str(out))
    text = full_text(out)
    assert info["pages"] == len(page_texts(out))
    assert info["declarations"] == [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT]
    assert "name" in info["blanks"]
    assert "Needs a human check" in text
    assert_clean(text)


def test_unknown_keys_and_values_are_ignored(tmp_path):
    data = load("exempt_mse")
    data["future"] = {"x": 1}
    data["parsed"]["new_block"] = [1, 2, 3]
    data["parsed"]["fields"]["brand_new_field"] = {"deep": [None]}
    data["profile"]["cin"] = "U00000MH2026PTC000000"
    data["result"]["score"] = 0.5
    data["result"]["verdict"] = "some_new_verdict"
    data["result"]["checks"].append({"id": "new", "name": "New rule", "status": "brand_new", "extra": {"a": 1}})
    data["result"]["documents"].append({"name": "New paper", "status": "pending"})
    data["result"]["warnings"].append({"level": "critical", "title": "New level"})
    out = tmp_path / "pack.pdf"
    build(data, out)
    text = full_text(out)
    assert "Needs a human check" in text
    assert "New rule" in text and "New paper" in text and "New level" in text
    assert "11 documents asked, 2 ready, 9 to arrange" in text
    assert_clean(text)


def test_non_latin_text_markup_and_long_strings(tmp_path):
    data = load("exempt_mse")
    hindi = "नर्सरी बैग"
    data["parsed"]["fields"]["item_category"] = f"Nursery Bags {hindi} <b>&amp; R&D</b> — size → big ₹ 500"
    data["profile"]["name"] = "A & B <Traders> Pvt Ltd"
    data["profile"]["address"] = "X" * 260
    long_word = "LONG" + "W" * 300
    data["result"]["checks"][0]["required"] = long_word
    data["result"]["checks"][0]["clause"] = "clause " * 200 + " <i>unclosed & raw"
    data["result"]["documents"][0]["name"] = "Doc/" + "Z" * 250
    data["result"]["warnings"][0]["detail"] = "None of the bidders may — see <table>"
    data["parsed"]["atc"][0]["text"] = "word " * 400
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    text = full_text(out)
    assert info["pages"] == len(page_texts(out))
    assert "Nursery Bags <b>&amp; R&D</b> - size big Rs 500" in text
    assert "A & B <Traders> Pvt Ltd" in text
    for ch in list(BANNED.values()) + list(hindi.replace(" ", "")):
        assert ch not in text
    assert_inside_page(out)
    # Long clause and long term text are cut with three dots.
    clause = [t for t in text.split("Tender text: ")[1:]][0]
    assert "..." in clause[:330]
    assert text.count("word word") < 100


def test_long_tables_split_and_repeat_their_header(tmp_path):
    data = load("eligible_established")
    check = data["result"]["checks"][0]
    data["result"]["checks"] = [dict(check, name=f"Check number {i}") for i in range(1, 61)]
    doc = data["result"]["documents"][0]
    data["result"]["documents"] = [dict(doc, name=f"Paper number {i}") for i in range(1, 81)]
    warning = data["result"]["warnings"][0]
    data["result"]["warnings"] = [dict(warning, title=f"Warning number {i}") for i in range(1, 41)]
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    pages = [squash(t) for t in page_texts(out)]
    text = " ".join(pages)
    for i in (1, 60):
        assert f"Check number {i} " in text
    assert "Paper number 80" in text and "Warning number 40" in text
    assert "80 documents asked, 80 ready, 0 to arrange" in text
    # The header row is printed again on every page the table runs onto.
    check_pages = [p for p in pages if "Check number" in p]
    assert len(check_pages) >= 3
    assert all("Tender asks" in p and "Firm has" in p for p in check_pages)
    paper_pages = [p for p in pages if "Paper number" in p]
    assert len(paper_pages) >= 2 and all("Document Status Page" in p for p in paper_pages)
    assert info["pages"] == len(pages)
    assert_inside_page(out)


# ---------------------------------------------------------------- dates, money, small helpers


@pytest.mark.parametrize(
    "end, shown, left",
    [
        ("2026-12-12T15:00:00", "12 Dec 2026, 15:00", "6 days left (counted from 6 Dec 2026)"),
        ("2026-12-07T09:00:00", "7 Dec 2026, 09:00", "1 day left"),
        ("2026-12-06T18:30:00", "6 Dec 2026, 18:30", "Closes today"),
        ("2026-12-06T09:59:00", "6 Dec 2026, 09:59", "Closed"),
        ("2026-11-01T15:00:00", "1 Nov 2026, 15:00", "Closed"),
        ("2026-12-12T09:30:00+00:00", "12 Dec 2026, 15:00", "6 days left"),
        ("2026-12-12", "12 Dec 2026", "6 days left"),
        ("12-12-2026 15:00:00", "12 Dec 2026, 15:00", "6 days left"),
        (None, "No end date read", "No end date read"),
        ("", "No end date read", "No end date read"),
        ("soon", "soon", "No end date read"),
    ],
)
def test_end_date_and_days_left(end, shown, left, tmp_path, fixed_now):
    data = load("exempt_mse")
    data["parsed"]["fields"]["end_date"] = end
    out = tmp_path / "pack.pdf"
    build(data, out)
    first = squash(page_texts(out)[0])
    assert shown in first
    assert left in first
    assert "-" not in first.split("Days left")[1].split("Bid opening")[0]  # never a negative count


def test_indian_grouping_and_rupees():
    assert bidpack._rs(358800) == "Rs 3,58,800"
    assert bidpack._rs(30000) == "Rs 30,000"
    assert bidpack._rs(1000000) == "Rs 10,00,000"
    assert bidpack._rs(123456789) == "Rs 12,34,56,789"
    assert bidpack._rs(999) == "Rs 999"
    assert bidpack._rs("44,000") == "Rs 44,000"
    assert bidpack._rs(1500.5) == "Rs 1,500.50"
    assert bidpack._rs(None) == "" and bidpack._rs("abc") == "" and bidpack._rs(True) == ""
    assert bidpack._count(750000) == "7,50,000"


def test_text_cleaning():
    assert bidpack._text(None) == ""
    assert bidpack._text("None") == "" and bidpack._text(" null ") == ""
    assert bidpack._text("a\n\tb   c") == "a b c"
    assert bidpack._text("café हिंदी bag") == "café bag"
    assert bidpack._text(5.0) == "5" and bidpack._text(2.5) == "2.5"
    assert bidpack._text({"a": 1}) == "" and bidpack._text([1]) == ""
    cut = bidpack._text("word " * 100, 300)
    assert cut.endswith("...") and len(cut) <= 303
    assert bidpack._value("N/a") == "" and bidpack._value("***********") == "" and bidpack._value("NA") == ""
    assert bidpack._esc("a & <b>") == "a &amp; &lt;b&gt;"


def test_money_cards_only_when_present(tmp_path):
    data = load("eligible_established")
    out = tmp_path / "pack.pdf"
    build(data, out)
    first = squash(page_texts(out)[0])
    assert "Deposit (EMD)" in first and "Rs 20,000" in first
    assert "Performance guarantee" not in first and "Estimated value" not in first
    data["parsed"]["fields"]["emd_amount"] = None
    build(data, out)
    first = squash(page_texts(out)[0])
    assert "Deposit (EMD)" not in first
    assert "No deposit, guarantee or estimated value was read" in first


# ---------------------------------------------------------------- declaration conditions


def declarations_for(tmp_path, fields=None, profile=None):
    data = load("eligible_established")
    data["parsed"]["fields"].update(
        {"emd_amount": None, "mse_relaxation": "none", "startup_relaxation": "none",
         "mse_purchase_pref": False, "mii_only_local": False, "mii_purchase_pref": False}
    )
    data["parsed"]["fields"].update(fields or {})
    data["profile"].update({"is_mse": False, "is_startup": False})
    data["profile"].update(profile or {})
    return build(data, tmp_path / "pack.pdf")


ALWAYS = [T_BLACKLIST, T_LAND_BORDER, T_ACCEPT]


@pytest.mark.parametrize(
    "fields, profile, extra",
    [
        ({}, {}, []),
        ({}, {"is_mse": True, "is_startup": True}, []),
        ({"mse_relaxation": "experience"}, {"is_mse": True}, [T_MSE]),
        ({"mse_relaxation": "experience"}, {"is_mse": False}, []),
        ({"mse_relaxation": None}, {"is_mse": True}, []),
        ({"mse_purchase_pref": True}, {"is_mse": True}, [T_MSE]),
        ({"emd_amount": 5000}, {"is_mse": True}, [T_MSE, T_EMD]),
        ({"emd_amount": 5000}, {}, []),
        ({"emd_amount": 5000}, {"is_startup": True}, [T_EMD]),
        # a trader MSE: the Policy leaves it out, so only a relaxation the bid gives makes a letter
        ({"emd_amount": 5000}, {"is_mse": True, "is_oem": False}, []),
        ({"emd_amount": 5000}, {"is_mse": True, "is_oem": None}, []),
        ({"emd_amount": 5000}, {"is_mse": True, "is_oem": False, "is_startup": True}, [T_EMD]),
        ({"mse_purchase_pref": True}, {"is_mse": True, "is_oem": False}, []),
        ({"mse_relaxation": "turnover", "mse_purchase_pref": True}, {"is_mse": True, "is_oem": False}, [T_MSE]),
        # below the Class-II floor there is nothing to certify; a blank figure still gets the form
        ({"mii_only_local": True}, {"local_content_pct": 10}, []),
        ({"mii_only_local": True, "local_content_class2_pct": 30}, {"local_content_pct": 25}, []),
        ({"mii_only_local": True}, {"local_content_pct": 20}, [T_LOCAL]),
        ({"mii_only_local": True}, {"local_content_pct": None}, [T_LOCAL]),
        ({"startup_relaxation": "turnover"}, {"is_startup": True}, [T_STARTUP]),
        ({"startup_relaxation": "turnover"}, {"is_mse": True}, []),
        ({"mii_only_local": True}, {}, [T_LOCAL]),
        ({"mii_purchase_pref": True}, {}, [T_LOCAL]),
        (
            {"emd_amount": 5000, "mse_relaxation": "turnover", "startup_relaxation": "experience_and_turnover", "mii_only_local": True},
            {"is_mse": True, "is_startup": True},
            [T_MSE, T_STARTUP, T_LOCAL, T_EMD],
        ),
    ],
)
def test_declaration_conditions(fields, profile, extra, tmp_path):
    info = declarations_for(tmp_path, fields, profile)
    assert info["declarations"] == ALWAYS + extra


def test_startup_declaration_states_the_dpiit_number(tmp_path):
    data = load("not_eligible_startup")
    data["parsed"]["fields"]["startup_relaxation"] = "experience"
    data["profile"]["dpiit_no"] = "DIPP000000"
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    text = letters_text(out)
    assert T_STARTUP in info["declarations"]
    assert "with recognition number DIPP000000" in text
    assert "dpiit_no" not in info["blanks"]
    data["profile"]["dpiit_no"] = None
    assert "dpiit_no" in build(data, out)["blanks"]


def test_blanks_only_list_keys_that_were_needed(tmp_path):
    data = load("exempt_mse")
    data["profile"]["udyam_no"] = None
    data["profile"]["local_content_pct"] = None
    data["profile"]["place"] = ""
    info = build(data, tmp_path / "pack.pdf")
    assert info["blanks"] == ["place", "udyam_no", "local_content_pct", "oem_name", "works_address"]
    # dpiit_no is null in this sample, but no page uses it, so it is not listed.
    assert "dpiit_no" not in info["blanks"]


# ---------------------------------------------------------------- interface rules


def test_same_input_gives_the_same_pdf(tmp_path, fixed_now):
    data = load("not_eligible_startup")
    before = copy.deepcopy(data)
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    build(data, a)
    build(data, b)
    assert a.read_bytes() == b.read_bytes()
    assert data == before  # the input is not changed


def test_command_line(tmp_path):
    out = tmp_path / "deep" / "folder" / "out.pdf"
    run = subprocess.run(
        [sys.executable, str(MODULE), str(SAMPLES / "exempt_mse.json"), str(out)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(run.stdout)
    assert info["path"] == str(out) and out.exists()
    assert info["pages"] == len(page_texts(out))
    assert info["blanks"] == ["oem_name", "works_address"]
    bad = subprocess.run([sys.executable, str(MODULE)], capture_output=True, text=True)
    assert bad.returncode == 2 and "usage" in bad.stderr


def test_only_reportlab_is_imported():
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            roots.add((node.module or "").split(".")[0])
    third_party = {r for r in roots if r not in sys.stdlib_module_names} - {"", "docx_lite"}  # its own Word writer
    assert third_party == {"reportlab"}
    tree = ast.parse((MODULE.parent / "docx_lite.py").read_text(encoding="utf-8"))
    roots = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    roots |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert all(r in sys.stdlib_module_names or r == "__future__" for r in roots)


def test_only_built_in_helvetica_fonts(tmp_path):
    out = tmp_path / "pack.pdf"
    build(load("exempt_mse"), out)
    fonts = set()
    with pymupdf.open(out) as doc:
        for page in doc:
            fonts.update(f[3] for f in page.get_fonts())
        assert doc.metadata["author"] == "PakkaBid"
        assert doc.metadata["creator"] == "PakkaBid"
        page = doc[0]
        assert abs(page.rect.width - 595.28) < 0.5 and abs(page.rect.height - 841.89) < 0.5
    assert fonts == {"Helvetica", "Helvetica-Bold"}


# ---------------------------------------------------------------- found in review, fixed, kept fixed


def test_warnings_are_sorted_high_medium_info(tmp_path):
    data = load("exempt_mse")
    data["result"]["warnings"] = [
        {"level": "info", "title": "Zed info"},
        {"level": "odd", "title": "Wye unknown"},
        {"level": "medium", "title": "Yak medium"},
        {"level": "HIGH", "title": "Xen high"},
        {"level": "medium", "title": "Yak second medium"},
    ]
    out = tmp_path / "pack.pdf"
    build(data, out)
    text = full_text(out)
    order = [text.index(t) for t in ("Xen high", "Yak medium", "Yak second medium", "Zed info", "Wye unknown")]
    assert order == sorted(order)


def test_local_content_page_only_when_the_tender_data_gives_one(tmp_path):
    data = load("exempt_mse")
    out = tmp_path / "pack.pdf"
    build(data, out)
    assert "local supplier (page" not in letters_text(out)
    data["parsed"]["sources"]["local_content_class1_pct"] = {"page": 6, "label": "x", "text": "50"}
    build(data, out)
    assert "20 percent for a Class-II local supplier (page 6)." in letters_text(out)
    # Only one threshold given.
    data["parsed"]["fields"]["local_content_class2_pct"] = None
    build(data, out)
    text = letters_text(out)
    assert "sets a minimum of 50 percent for a Class-I local supplier (page 6)." in text
    assert "Class-II" not in text


def test_extra_terms_keep_the_tender_numbers(tmp_path):
    out = tmp_path / "pack.pdf"
    build(load("not_eligible_startup"), out)
    text = full_text(out)
    # The parser split term 24 in two and numbered the second piece 1. It is shown without a number.
    assert "24. Generic" in text and "25. Turnover" in text and "36. Inspection" in text
    assert "1. I M/s." not in text and "I M/s." in text
    data = load("exempt_mse")
    for row in data["parsed"]["atc"]:
        row["n"] = None
    build(data, out)
    text = full_text(out)
    assert "1. Generic" in text and "3. Buyer Added Bid Specific ATC" in text


def test_characters_outside_latin_1_are_dropped_not_spaced():
    assert bidpack._text("Com​postable Bags") == "Compostable Bags"
    assert bidpack._text("A﻿B") == "AB"
    assert bidpack._text("Société Générale") == "Société Générale"
    assert bidpack._text("a b c\x00d\x7fe") == "a b c d e"
    assert bidpack._text("Bags (बैग) V2") == "Bags () V2"
    assert bidpack._text(12345678901234567890) == "12345678901234567890"
    assert bidpack._text(10 ** 120, 80).endswith("...")


@pytest.mark.parametrize("huge", [10 ** 309, 1.7e308, float("inf"), float("nan"), "9" * 5000, -(10 ** 400)])
def test_huge_numbers_never_crash(huge, tmp_path):
    data = load("exempt_mse")
    data["parsed"]["bid_no"] = huge
    data["parsed"]["fields"].update(
        {"emd_amount": huge, "estimated_value": huge, "quantity": huge, "epbg_pct": huge,
         "validity_days": huge, "mii_only_local": huge}
    )
    data["profile"].update({"is_mse": huge, "local_content_pct": huge, "udyam_no": huge})
    data["result"]["checks"][0].update({"page": huge, "required": huge})
    data["parsed"]["atc"][0].update({"n": huge, "page": huge})
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    assert info["pages"] == len(page_texts(out))
    assert_clean(" ".join(page_texts(out)))
    assert_inside_page(out)


def test_number_helpers_at_the_edges():
    assert bidpack._count(2.999) == "3" and bidpack._count(49.996) == "50"
    assert bidpack._count(1234567.25) == "12,34,567.25"
    assert bidpack._rs(1e307).startswith("Rs 9") and bidpack._rs(1.7e308).startswith("Rs 1")
    assert bidpack._rs(12345678901234567890) == "Rs 1,23,45,67,89,01,23,45,67,168"  # no invented paise
    assert bidpack._num(10 ** 400) is None and bidpack._num("1e999") is None
    assert bidpack._page("9" * 5000) is None and bidpack._page(10 ** 400) is None
    assert bidpack._page("p. 12") == 12 and bidpack._page(3.0) == 3 and bidpack._page(0) is None
    assert bidpack._truthy(10 ** 400) is True and bidpack._truthy("TRUE") is True and bidpack._truthy("no") is False


@pytest.mark.parametrize(
    "end",
    ["9999-12-31T23:59:59Z", "0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-12:00", 1765532400, True, ["2026"]],
)
def test_end_dates_that_cannot_be_read(end, tmp_path, fixed_now):
    data = load("exempt_mse")
    data["parsed"]["fields"]["end_date"] = end
    data["parsed"]["fields"]["opening_date"] = end
    out = tmp_path / "pack.pdf"
    build(data, out)
    first = squash(page_texts(out)[0])
    assert "Days left No end date read" in first
    assert "1765532400" not in first and "Yes" not in first


def test_compact_iso_end_date_keeps_its_time(tmp_path, fixed_now):
    data = load("exempt_mse")
    data["parsed"]["fields"]["end_date"] = "20261206T093000"
    out = tmp_path / "pack.pdf"
    build(data, out)
    first = squash(page_texts(out)[0])
    assert "6 Dec 2026, 09:30" in first and "Closed" in first


def grid_pack(base, documents, warnings, tmp_path):
    data = load(base)
    doc = data["result"]["documents"][0]
    data["result"]["documents"] += [dict(doc, name=f"Extra paper {i}") for i in range(documents)]
    warning = data["result"]["warnings"][-1]
    data["result"]["warnings"] = [dict(warning, title=f"Warning number {i}") for i in range(1, warnings + 1)]
    out = tmp_path / "pack.pdf"
    build(data, out)
    return out


@pytest.mark.parametrize("base", NAMES)
def test_no_blank_page_and_no_heading_left_alone(base, tmp_path):
    """Sweep the lengths of the documents and warnings tables so every section
    lands at many heights on the page. No page may be empty, and a section
    heading must have the first row of its table on the same page."""
    firsts = {
        "Eligibility checks": "Bidder turnover",
        "Document checklist": "Document Status Page",
        "Warnings": "Warning number 1 ",
        "Buyer's extra terms": "No. Term Page",
        "Letters to sign": "No. Letter",
    }
    seen = set()
    for documents in range(0, 16, 3):
        for warnings in (1, 2, 3, 4, 6, 9, 16, 30):
            out = grid_pack(base, documents, warnings, tmp_path)
            pages = [squash(t) for t in page_texts(out)]
            for number, page in enumerate(pages, start=1):
                body = page.replace(f"Page {number} of {len(pages)}", "")
                assert len(body) > 60, f"page {number} is blank ({documents} documents, {warnings} warnings)"
                for heading, first_row in firsts.items():
                    label = re.search(r"OF \d " + re.escape(heading), page)
                    if label:
                        seen.add(heading)
                        rest = page[label.start():]
                        assert first_row in rest, (
                            f"'{heading}' is alone at the foot of page {number} "
                            f"({documents} documents, {warnings} warnings)"
                        )
    assert seen >= {"Document checklist", "Warnings", "Letters to sign"}  # the check really ran
    assert_inside_page(out)


def test_summary_stays_on_one_page_with_many_failed_checks(tmp_path):
    data = load("exempt_mse")
    check = dict(data["result"]["checks"][1], status="fail", reason="reason " * 60)
    data["result"]["checks"] = [dict(check, name=f"Check number {i}") for i in range(1, 41)]
    data["parsed"]["fields"]["item_category"] = "Long item name " * 20
    out = tmp_path / "pack.pdf"
    build(data, out)
    pages = [squash(t) for t in page_texts(out)]
    assert PREPARED in pages[0] and "Money at a glance" in pages[0]
    assert "And 35 more, listed under the eligibility checks." in pages[0]
    assert "Eligibility checks" in pages[1] and "Check number 40" in " ".join(pages)


def test_each_declaration_stays_on_one_page_with_long_values(tmp_path):
    data = load("exempt_mse")
    data["profile"].update(
        {"is_startup": True, "name": "Long Firm Name " * 14, "address": "Long address line " * 20,
         "signatory_name": "Long Signatory Name " * 10, "signatory_designation": "Long Designation " * 12,
         "place": "Long Place " * 20, "udyam_no": "UDYAM-" * 30, "dpiit_no": "DIPP" * 50}
    )
    fields = data["parsed"]["fields"]
    fields.update({"organisation": "Long Buyer Name " * 12, "office": "Long Office " * 16})
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    assert len(info["declarations"]) == 7
    letters = letter_pages(out)
    # Each letter starts on a new page; with values this long a letter may run on to a second page,
    # and its signature block always closes it before the next letter.
    starts = [i for i, page in enumerate(letters) if "Subject:" in page]
    assert len(starts) == 8 and starts[0] == 0
    for title, a, b in zip([T_COVER] + info["declarations"], starts, starts[1:] + [len(letters)]):
        letter = " ".join(letters[a:b])
        assert f"Subject: {title}" in letters[a] and letter.count("Seal of the firm") == 1
        assert b - a <= 2
    assert "Subject:" not in full_text(out)
    assert_inside_page(out)
    assert_inside_page(letters_of(out), fonts_ok=("Times-Roman", "Times-Bold"))


def test_long_item_name_is_left_out_of_letter_sentences(tmp_path):
    data = load("exempt_mse")
    data["parsed"]["fields"]["item_category"] = ", ".join(f"Garden Item {i} (Q3)" for i in range(1, 16))
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    pages = [squash(t) for t in page_texts(out)]
    letters = letters_text(out)
    assert "...." not in letters and "...," not in letters
    assert "Garden Item" not in letters
    assert "submission of our bid against bid number GEM/2026/B/8333684." in letters
    assert "Reference: GeM Bid No. GEM/2026/B/8333684 dated" in letters
    assert "Garden Item 1 (Q3)" in pages[0]


def test_letters_read_well_without_a_bid_number(tmp_path):
    data = load("exempt_mse")
    data["parsed"]["bid_no"] = None
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    pages = [squash(t) for t in page_texts(out)]
    text = letters_text(out)
    assert "against this bid for" not in text and "for this bid for" not in text
    assert "submission of our bid for Compostable Nursery Bags (V2) (Q3)." in text
    assert "have read and understood the bid document for Compostable Nursery Bags (V2) (Q3), including" in text
    assert "Reference: Our bid on GeM dated" in text and "None" not in text and "not read" not in text
    assert "Bid number not read" in pages[0]
    for number, page in enumerate(pages, start=1):
        assert "Bid pack, bid number not read" in page
    for title, page in zip(info["declarations"], letter_pages(out)[1:]):
        assert f"Subject: {title}" in page


def test_missing_name_and_address_get_a_caption(tmp_path):
    out = tmp_path / "pack.pdf"
    build(load("eligible_established"), out)
    text = letters_text(out)
    assert "Address:" in text and "Firm name:" not in text
    data = load("eligible_established")
    data["profile"]["name"] = None
    info = build(data, out)
    assert "Firm name:" in letters_text(out) and "name" in info["blanks"]
    build(load("exempt_mse"), out)
    text = letters_text(out)
    assert "Address:" not in text and "Firm name:" not in text


def test_wide_bid_number_does_not_run_over_the_page_number(tmp_path):
    data = load("exempt_mse")
    data["parsed"]["bid_no"] = "GEM/" + "W" * 200
    out = tmp_path / "pack.pdf"
    build(data, out)
    assert_inside_page(out)
    with pymupdf.open(out) as doc:
        page = doc[0]
        left = page.search_for("Bid pack, bid no.")[0]
        right = page.search_for("Page 1 of")[0]
        spans = [
            span
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
            if span["text"].startswith("Bid pack, bid no.")
        ]
        assert len(spans) == 1 and spans[0]["text"].endswith("...")
        assert spans[0]["bbox"][2] < right.x0 - 4 and abs(left.y0 - right.y0) < 2


def test_command_line_reads_a_file_with_a_byte_order_mark(tmp_path):
    src = tmp_path / "bom.json"
    src.write_bytes(b"\xef\xbb\xbf" + (SAMPLES / "exempt_mse.json").read_bytes())
    out = tmp_path / "out.pdf"
    run = subprocess.run(
        [sys.executable, str(MODULE), str(src), str(out)],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(run.stdout)["pages"] == len(page_texts(out))


def test_report_section_labels_sit_at_the_top_margin(tmp_path):
    """A section that starts a page begins at the 18 mm margin, like page 1."""
    out = tmp_path / "pack.pdf"
    build(load("exempt_mse"), out)
    with pymupdf.open(out) as doc:
        top_page_1 = doc[0].search_for("PAKKABID REPORT")[0].y0
        top_page_2 = doc[1].search_for("REPORT, PART 2 OF 6")[0].y0
    assert abs(top_page_1 - top_page_2) < 0.5
    with pymupdf.open(letters_of(out)) as doc:  # every letter starts its letterhead at the same height
        tops = [page.search_for("Ref. No.:")[0].y0 for page in doc]
    assert max(tops) - min(tops) < 0.5


# ---------------------------------------------------------------- what the letters may say


LETTER_FONTS = ("Times-Roman", "Times-Bold")


def letter_named(out, title):
    """The text of the letter with this subject."""
    for page in letter_pages(out):
        if "Subject: " + title in page:
            return page
    return ""


def test_land_border_letter_cites_the_order_in_force(tmp_path):
    out = tmp_path / "pack.pdf"
    build(load("exempt_mse"), out)
    text = letter_named(out, T_LAND_BORDER)
    assert "Order (Public Procurement No. 4) of the Department of Expenditure dated 23 February 2023" in text
    assert "No. 1" not in text and "23 July 2020" not in text


def test_blacklisting_letter_speaks_of_today_only(tmp_path):
    out = tmp_path / "pack.pdf"
    build(load("exempt_mse"), out)
    text = letter_named(out, T_BLACKLIST)
    assert "is not blacklisted, debarred or suspended" in text and "has not been" not in text


def test_a_trader_mse_does_not_ask_for_purchase_preference(tmp_path):
    data = load("exempt_mse")  # an MSE that resells, on a bid with relaxation and purchase preference
    assert data["profile"]["is_mse"] and not data["profile"].get("is_oem")
    out = tmp_path / "pack.pdf"
    build(data, out)
    text = letter_named(out, T_MSE)
    assert "relaxation in" in text and "purchase preference" not in text and "Order, 2012" not in text
    data["profile"]["is_oem"] = True
    build(data, out)
    text = letter_named(out, T_MSE)
    assert "purchase preference" in text and "Order, 2012" in text and "manufacturer of the goods offered" in text


def test_local_content_letter_never_gives_the_office_as_the_works(tmp_path):
    data = load("exempt_mse")
    address = data["profile"]["address"]
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    text = letter_named(out, T_LOCAL)
    assert "meets the minimum local content requirement" in text
    assert "strike out" not in text
    assert "The item is manufactured by" in text and "(name of the manufacturer)" in text and "(address of the works)" in text
    assert "manufacturer's certificate of the percentage of local content" in text
    assert address not in text.split("Sir/Madam,")[1]
    assert "Manufacturer's certificate of local content" in letter_named(out, T_COVER)
    assert {"oem_name", "works_address"} <= set(info["blanks"])
    report = " ".join(squash(t) for t in page_texts(out))
    assert "Place where the goods are made" in report and "Add them to the company profile" not in report
    data["profile"]["is_oem"] = True
    info = build(data, out)
    text = letter_named(out, T_LOCAL)
    assert "The local value addition is made at our works at" in text and "manufactured by" not in text
    assert "oem_name" not in info["blanks"] and "works_address" in info["blanks"]


def test_local_content_below_the_floor_makes_no_certificate(tmp_path):
    data = load("exempt_mse")
    data["profile"]["local_content_pct"] = 10
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    assert T_LOCAL not in info["declarations"]
    assert "minimum local content" not in letters_text(out)


def test_emd_letter_names_a_service_provider_for_a_service(tmp_path):
    data = load("exempt_mse")
    data["profile"]["is_oem"] = False  # a service firm does not tick "makes the product"
    data["parsed"]["fields"]["emd_amount"] = 25000
    data["parsed"]["fields"]["item_category"] = "Manpower Outsourcing Services - Minimum wage - Unskilled; Others"
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    assert T_EMD in info["declarations"]
    text = letter_named(out, T_EMD)
    assert "the service provider for the services offered" in text and "manufacturer of the goods" not in text


def test_covering_letter_lists_only_documents_the_firm_has(tmp_path):
    data = load("exempt_mse")
    data["result"]["documents"] = [
        {"name": "Experience Criteria", "status": "have", "note": "Relaxed for this firm: upload the Udyam certificate in place of this document."},
        {"name": "Bidder Turnover", "status": "have", "proof": "Nothing to upload: GeM reads the turnover from your GeM profile"},
        {"name": "Past Performance", "status": "missing"},
        {"name": "OEM Authorization Certificate", "status": "have"},
        {"name": "Certificate (Requested in ATC)", "status": "have"},
        {"name": "Additional Doc 1 (Requested in ATC)", "status": "have"},
    ]
    out = tmp_path / "pack.pdf"
    build(data, out)
    text = letter_named(out, T_COVER)
    assert "OEM Authorization Certificate" in text and "Certificate (as asked in the ATC)" in text
    assert "Udyam Registration Certificate (self-attested copy)" in text
    for absent in ("Past Performance", "Experience Criteria", "Bidder Turnover", "Additional Doc"):
        assert absent not in text


def test_letters_carry_no_count_of_the_whole_file(tmp_path):
    for name in NAMES:
        out = tmp_path / f"{name}.pdf"
        build(load(name), out)
        for page in letter_pages(out):
            assert not re.search(r"Page \d+ of \d+", page)
        assert re.search(r"Page 1 of \d+", squash(page_texts(out)[0]))  # the report keeps its own


def test_no_letter_page_holds_only_the_signature(tmp_path):
    data = load("exempt_mse")
    data["profile"].update({
        "name": "Shree Balaji Industrial Supplies and Engineering Works Private Limited",
        "address": "Plot No. 117/A, Phase II, Gujarat Industrial Development Corporation Estate, Near Water Tank, "
                   "Vatva, Ahmedabad, Gujarat 382445",
        "phone": "079 2583 0000", "email": "tenders@example.in", "is_oem": True, "is_startup": True, "dpiit_no": "DIPP00000",
    })
    data["parsed"]["fields"].update({"emd_amount": 50000, "startup_relaxation": "experience_and_turnover"})
    data["result"]["documents"] = [{"name": f"Certificate number {i} of the firm", "status": "have"} for i in range(1, 15)]
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    pages = letter_pages(out)
    assert info["letters_pages"] == len(pages) > len(info["letters"])  # the long covering letter runs over
    for page in pages:
        assert "Yours faithfully" not in page or re.search(r"\d\. [A-Z]", page.split("Yours faithfully")[0].split("Place:")[0]), \
            "a page holds the signature block with no paragraph of the letter"
        assert not page.startswith("Place:")
    assert_inside_page(letters_of(out), fonts_ok=LETTER_FONTS)


def test_letters_stay_clean_with_hostile_input(tmp_path):
    data = load("exempt_mse")
    data["parsed"]["bid_no"] = "GEM/" + "W" * 200
    data["profile"]["name"] = "A & B <Traders> Pvt Ltd \u0928\u093f\u0935\u093f\u0926\u093e " + "X" * 300
    data["profile"]["address"] = "<b>bold</b> &amp; " + "street " * 80
    out = tmp_path / "pack.pdf"
    build(data, out)
    assert_clean(letters_text(out))
    assert_inside_page(letters_of(out), fonts_ok=LETTER_FONTS)
    with pymupdf.open(letters_of(out)) as doc:
        for page in doc:
            foot = [b for b in page.get_text("blocks") if b[1] > page.rect.height - 40]
            assert all(b[2] < page.rect.width - 40 for b in foot), "the footer runs off the page"


def test_word_copy_follows_the_pdf(tmp_path):
    out = tmp_path / "pack.pdf"
    info = build(load("exempt_mse"), out)
    with zipfile.ZipFile(info["docx_path"]) as z:
        doc = z.read("word/document.xml").decode("utf-8")
        styles = z.read("word/styles.xml").decode("utf-8")
    xml.dom.minidom.parseString(doc)  # well-formed
    assert '<w:sz w:val="22"/>' in styles  # 11 pt, as the PDF
    # the rule under the letterhead is a small empty paragraph, not a blank text line
    assert re.search(r'<w:p><w:pPr><w:pBdr>.*?<w:rPr><w:sz w:val="8"/><w:szCs w:val="8"/></w:rPr></w:pPr></w:p>', doc)
    text = re.sub(r"<[^>]+>", " ", doc)
    for phrase in ("Order (Public Procurement No. 4)", "Yours faithfully,", "Seal of the firm", "Place:", "Designation:"):
        assert phrase in text
    assert "Page " not in text


def test_a_service_bid_has_no_manufacturer_in_its_local_content_letter(tmp_path):
    data = load("exempt_mse")  # is_oem false
    data["parsed"]["fields"]["item_category"] = "Comprehensive Annual Maintenance Service Contract for Computers, Printers, Peripherals"
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    text = letter_named(out, T_LOCAL)
    assert "The services are provided by us" in text and "(place the services are provided from)" in text
    assert "manufactur" not in text
    assert "Manufacturer's certificate" not in letter_named(out, T_COVER)
    assert "service_place" in info["blanks"] and "oem_name" not in info["blanks"]
    assert "we are the service provider for the services offered" in letter_named(out, T_MSE)


@pytest.mark.parametrize("item, service", [
    ("Manpower Outsourcing Services - Minimum wage - Unskilled; Others", True),
    ("Cleaning, Sanitation and Disinfection Service - Outcome Based - Office", True),
    ("Comprehensive Annual Maintenance Service Contract for Computers, Printers, Peripherals", True),
    ("Model , Processor , RAM , SSD , HDD , Monitor , UPS , Warranty , AMC", False),  # a computer purchase
    ("Bty UPS 12V 7AH , Maintenance Box , Toner", False),
    ("Supply of spares for maintenance of pumps", False),
    ("High End Desktop Computer (Q2)", False),
    (None, False),
])
def test_what_counts_as_a_service_bid(item, service):
    from tender_agent import rules
    assert bidpack._is_service(item) is service
    assert rules._service_bid({"fields": {"item_category": item}}) is service  # the engine reads it the same way


def test_a_trader_on_a_goods_list_that_mentions_amc_is_still_a_trader(tmp_path):
    data = load("exempt_mse")  # an MSE that resells
    data["parsed"]["fields"]["item_category"] = "Model , Processor , RAM , SSD , HDD , Monitor , UPS , Warranty , AMC"
    out = tmp_path / "pack.pdf"
    build(data, out)
    text = letter_named(out, T_MSE)
    assert "purchase preference" not in text and "service provider" not in text


def test_covering_letter_lists_the_local_content_paper_once(tmp_path):
    data = load("exempt_mse")
    data["result"]["documents"] = [{"name": "Local content certificate (Make in India)", "status": "have"},
                                   {"name": "OEM Authorization Certificate", "status": "have"}]
    out = tmp_path / "pack.pdf"
    build(data, out)
    text = letter_named(out, T_COVER)
    assert text.count("ertificate of local content") == 1 and "Local content certificate" not in text
    assert "OEM Authorization Certificate" in text


def test_word_closing_wraps_under_the_signature_column(tmp_path):
    data = load("exempt_mse")
    data["profile"]["name"] = "Sharma Engineering Works Private Limited"
    data["profile"]["place"] = "Navi Mumbai, District Thane, Maharashtra"
    out = tmp_path / "pack.pdf"
    info = build(data, out)
    with zipfile.ZipFile(info["docx_path"]) as z:
        doc = z.read("word/document.xml").decode("utf-8")
    xml.dom.minidom.parseString(doc)
    paras = re.findall(r"<w:p>.*?</w:p>", doc)
    firm = [p for p in paras if "SHARMA ENGINEERING WORKS PRIVATE LIMITED" in p and ">For <" in p.replace("For ", "For <")][0]
    assert '<w:ind w:left="4048" w:hanging="4048"/>' in firm and '<w:tab w:val="left" w:pos="4048"/>' in firm
    assert "Place:" not in firm  # a long place has its own line, so it cannot push the firm name off its column
    assert any("Place: Navi Mumbai, District Thane, Maharashtra" in re.sub(r"<[^>]+>", "", p) for p in paras)
