import glob
import pathlib

import pytest

from tender_agent.atc import count_by_kind, read_atc

ROOT = pathlib.Path(__file__).resolve().parent.parent


def flags(text, heading="Generic", page=5):
    return read_atc({"atc": [{"n": 1, "heading": heading, "text": text, "page": page}]})


def titles(text, **kw):
    return {f["title"]: f for f in flags(text, **kw)["flags"]}


def test_empty_and_missing_atc():
    for parsed in ({}, {"atc": []}, {"atc": None}):
        out = read_atc(parsed)
        assert out["flags"] == [] and out["extra_documents"] == []
        assert out["summary"] == {"clauses": 0, "unflagged": 0, "high": 0, "unread_attachment": False,
                                  "attachments": [], "by_wording": 0, "not_rejected": 0,
                                  "routine": 0}


def test_unread_attachment_is_high_and_reported():
    out = flags("Buyer uploaded ATC document Click here to view the file.", heading="Buyer Added Bid Specific ATC")
    assert out["summary"]["unread_attachment"] is True
    assert out["flags"][0]["level"] == "high" and out["flags"][0]["kind"] == "unread_attachment"


def test_flag_carries_page_clause_and_number():
    f = titles("Bidder's offer is liable to be rejected if they don't upload any of the certificates sought.", page=7)
    f = f["Any missing certificate or document gets the bid rejected"]
    assert f["page"] == 7 and f["n"] == 1 and "liable to be rejected" in f["clause"]
    assert set(f) == {"level", "kind", "title", "detail", "page", "n", "clause", "impact", "impact_label"}


def test_short_sentence_is_quoted_with_the_one_before():
    f = titles("The bidder shall upload the signed integrity pact with the technical bid. "
               "Failure to do so shall make the bid liable to be rejected.")
    assert f["Bid can be rejected under this clause"]["clause"].startswith("The bidder shall upload")


def test_attached_file_flags(monkeypatch):
    import tender_agent.atc as atc

    item = {"n": 1, "heading": "", "page": None, "file": "X-atc1.pdf", "file_page": 3, "method": "ocr",
            "text": "Bidders who do not submit sample for trial on the bid opening date will be rejected."}
    link = {"n": 1, "heading": "Buyer Added Bid Specific ATC", "page": 6,
            "text": "Buyer uploaded ATC document Click here to view the file."}
    files = [{"file": "X-atc1.pdf", "pages": 4, "read": 3, "ocr": 1, "unread": 0}]
    monkeypatch.setattr(atc, "_attached", lambda parsed: ([item], files))
    atc._memo.clear()
    out = atc.read_atc({"file": "X.pdf", "atc": [link]})
    by_kind = {f["kind"]: f for f in out["flags"]}
    assert out["summary"]["unread_attachment"] is False and "attachment_read" in by_kind
    assert by_kind["attachment_read"]["level"] == "medium" and by_kind["attachment_read"]["page"] == 6
    rej = by_kind["disqualifier"]
    assert rej["page"] is None and rej["file"] == "X-atc1.pdf" and rej["file_page"] == 3

    files[0].update(read=0, ocr=0, unread=4)
    atc._memo.clear()
    out = atc.read_atc({"file": "X.pdf", "atc": [link]})
    assert out["summary"]["unread_attachment"] is True

    files[0].update(read=3, unread=1)
    atc._memo.clear()
    out = atc.read_atc({"file": "X.pdf", "atc": [link]})
    assert out["summary"]["unread_attachment"] is True
    assert "1 of 4 pages could not be read" in out["flags"][0]["title"]


def test_numbers_are_lifted_into_titles():
    t = titles("OPTION CLAUSE: The Purchaser reserves the right to increase or decrease the quantity "
               "to be ordered up to 25 percent of bid quantity at the time of placement of contract.")
    assert "Buyer can raise or cut the quantity by up to 25%" in t
    t = titles("Bidder has to ensure delivery of hardcopy to the Buyer within 5 days of Bid End date.")
    assert t["Deposit hard copy must reach the buyer within 5 days of bid end"]["level"] == "high"
    t = titles("a penalty of 0.5% of Unit Price of the product shall be charged as penalty for each week of delay.")
    assert "Service delay penalty: 0.5% of unit price per week" in t


def test_exemption_overrides():
    t = titles("All atc document should be provided. Emd is mandatory for all bidders it is not exempted by any method.")
    assert t["Buyer says the deposit is compulsory for every bidder"]["kind"] == "exemption_override"
    t = titles("Any trader including authorized dealer of OEM submitting MSME certificate will not be considered "
               "under MSME category for this bid.")
    assert list(t) == ["MSE benefits are not given to traders in this bid"]


def test_goods_rejection_is_not_a_bid_rejection():
    for text in ("The Director reserves the right to accept or reject the tenders by assigning the reasons.",
                 "In case the rejected items are not lifted by the firm within 48 hrs, the firm shall be informed.",
                 "Substandard or defective pieces will be rejected, and the vendor must replace them."):
        assert not [f for f in flags(text)["flags"] if f["kind"] == "disqualifier"], text


def test_generic_rejection_is_caught():
    t = titles("Bid will be rejected in case any faulty/incorrect documents are uploaded.")
    assert t["Bid can be rejected under this clause"]["level"] == "high"


def test_extra_documents_are_listed_once_and_summarised():
    out = read_atc({"atc": [
        {"n": 1, "heading": "Certificates", "page": 4,
         "text": "ISO 9001: The bidder or the OEM of the offered products must have ISO 9001 certification."},
        {"n": 2, "heading": "Generic", "page": 5,
         "text": "The bidder must submit a Non-Blacklisting Certificate on stamp paper. ISO 9001 is compulsory."},
    ]})
    assert [d["name"] for d in out["extra_documents"]] == ["ISO 9001 certificate", "Non-blacklisting certificate"]
    doc_flag = [f for f in out["flags"] if f["kind"] == "extra_document"]
    assert len(doc_flag) == 1 and doc_flag[0]["title"].startswith("2 more documents")
    assert out["extra_documents"][0]["page"] == 4


def test_plain_spec_text_is_left_unflagged():
    out = flags("Full-frame CMOS sensor. High-performance autofocus system suitable for events.", heading="Camera Body")
    assert out["flags"] == [] and out["summary"]["unflagged"] == 1


def test_high_flags_come_first():
    out = read_atc({"atc": [
        {"n": 1, "heading": "Warranty", "page": 3, "text": "Warranty period of the supplied products shall be 2 years."},
        {"n": 2, "heading": "Generic", "page": 9, "text": "Bid will be rejected in case any faulty documents are uploaded."},
    ]})
    assert [f["level"] for f in out["flags"]] == ["high", "info"]


PDFS = sorted(glob.glob(str(ROOT / "data" / "tenders" / "*.pdf")))


@pytest.mark.skipif(not PDFS, reason="no tender PDFs in data/tenders")
def test_real_tenders():
    from tender_agent.parse import parse

    parsed = [parse(p) for p in PDFS]
    outs = [read_atc(p) for p in parsed]
    clauses = sum(o["summary"]["clauses"] for o in outs)
    unflagged = sum(o["summary"]["unflagged"] for o in outs)
    assert clauses > 300
    assert unflagged / clauses < 0.3
    for o in outs:
        for f in o["flags"]:
            assert f["title"] and "{" not in f["title"] and f["clause"]
            assert f["page"] or (f["file"] and f["file_page"])
            assert f["level"] in ("high", "medium", "info")
    linked = sum(any(f["kind"] in ("unread_attachment", "attachment_read") for f in o["flags"]) for o in outs)
    assert linked >= 20
    if any(o["summary"]["attachments"] for o in outs):
        assert sum(o["summary"]["unread_attachment"] for o in outs) <= 5
    assert count_by_kind(parsed)[0]["level"] == "high"


def test_clause_readings_are_kept_on_disk_across_a_restart(tmp_path, monkeypatch):
    from tender_agent import atc
    parsed = {"file": "GEM-X.pdf", "atc": [{"n": 1, "heading": "Generic", "page": 5,
                                            "text": "Bidder must have an office in Delhi. Bidder shall upload the OEM authorisation."}]}
    first = read_atc(parsed)
    atc.save_memo(tmp_path / "atc.json")
    monkeypatch.setattr(atc, "_memo", {})
    monkeypatch.setattr(atc, "_read", lambda p: pytest.fail("read again after a restart"))
    atc.load_memo(tmp_path / "atc.json")
    assert read_atc(parsed) == first


def test_readings_from_older_code_are_not_used(tmp_path, monkeypatch):
    from tender_agent import atc
    read_atc({"file": "GEM-Y.pdf", "atc": [{"n": 1, "heading": "Generic", "text": "Bidder must be ISO 9001 certified.", "page": 2}]})
    atc.save_memo(tmp_path / "atc.json")
    monkeypatch.setattr(atc, "_memo", {})
    monkeypatch.setattr(atc, "_code_stamp", lambda: "changed")
    atc.load_memo(tmp_path / "atc.json")
    assert atc._memo == {}
    atc.load_memo(tmp_path / "missing.json")  # no file yet: nothing happens
