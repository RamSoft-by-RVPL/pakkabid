"""GeM bid PDF -> structured fields, each with the page and label it was read from.

No AI here. GeM renders every bid from the same template, so the Bid Details
table is read cell by cell and the buyer's extra terms are kept as raw clauses.

A scanned bid (pages that are pictures, with no text) is first given a text layer by
Tesseract OCR, the command-line program, so it runs the same on a Linux server
(apt install tesseract-ocr) as on a Mac. The table borders in the picture are found
and drawn back in as lines, so the same table reader works on the scan.
"""
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pymupdf

# (field, pattern on the English part of the label). First match wins, so
# narrower labels sit above the broader ones they overlap with.
LABELS = [
    ("end_date", r"Bid End Date"),
    ("opening_date", r"Bid Opening Date"),
    ("validity_days", r"Bid Offer Validity"),
    ("ministry", r"Ministry/State Name"),
    ("department", r"Department Name"),
    ("organisation", r"Organisation Name"),
    ("office", r"Office Name"),
    ("quantity", r"Total Quantity"),
    ("item_category", r"Item Category"),
    ("oem_turnover_lakh", r"OEM Average Turnover"),
    ("min_turnover_lakh", r"Minimum Average Annual Turnover of the bidder"),
    ("experience_years", r"Years of Past Experience Required"),
    ("turnover_basis", r"Turnover eligibility criteria"),
    ("mse_relaxation", r"MSE Relaxation for"),
    ("startup_relaxation", r"Startup Relaxation for"),
    ("documents_required", r"Document required from seller"),
    ("past_performance_pct", r"Past Performance"),
    ("ra_enabled", r"Bid to RA enabled"),
    ("bid_type", r"Type of Bid"),
    ("estimated_value", r"Estimated Bid Value"),
    ("evaluation_method", r"Evaluation Method"),
    ("emd_amount", r"EMD Amount"),
    ("epbg_pct", r"ePBG Percentage"),
    ("epbg_months", r"Duration of ePBG"),
    ("mii_only_local", r"Class 1/Class 2 local suppliers|Class 2 local suppliers as per"),
    ("mii_reserved", r"Reserved for Make In India"),
    ("mse_reserved", r"Reserved for MSE"),
    ("mii_purchase_pref", r"M[IiLl1|]{2} Purchase Preference$"),  # OCR reads MII as Mil
    ("mse_purchase_pref", r"MSE Purchase Preference$"),
    ("bis_required", r"Bis Required"),
    ("warranty", r"Warranty of required product"),
    ("inspection_required", r"Inspection Required|pre-registered with GeM\)$"),
    ("govt_sellers_only", r"Participation restricted to Government"),
]
NUMERIC = {"quantity", "experience_years", "past_performance_pct", "estimated_value",
           "emd_amount", "epbg_pct", "epbg_months", "validity_days"}
YESNO = {"ra_enabled", "mii_only_local", "mii_reserved", "mii_purchase_pref",
         "mse_purchase_pref", "bis_required", "inspection_required", "govt_sellers_only", "mse_reserved"}
FIELDS = [f for f, _ in LABELS] + ["delivery_days", "local_content_class1_pct",
                                   "local_content_class2_pct", "mse_pref_buyer_state_only", "pac_make_model", "emd_required",
                                   "epbg_required", "excel_upload", "dated"]

# Standard numbered clauses GeM prints under the tables; the opening words are fixed.
CLAUSES = {
    "min_turnover_lakh": r"The minimum average annual financial turnover of the bidder",
    "oem_turnover_lakh": r"OEM Turn ?Over Criteria",
    "experience_years": r"Experience Criteria: ",
    "past_performance_pct": r"Past Performance: ",
    "mse_relaxation": r"If the bidder is a Micro or Small Enterprise",
    "startup_relaxation": r"If the bidder is a DPIIT registered Startup",
    "emd_amount": r"EMD EXEMPTION: ",
    "mii_only_local": r"Preference to Make In India products",
    "mse_purchase_pref": r"Purchase preference to Micro and Small Enterprises",
}


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _english(label):
    """GeM labels are 'Hindi/English'. The Hindi half extracts as mojibake, so drop it."""
    m = re.search(r"[A-Za-z][A-Za-z0-9 ,.()%/&:'\-+]*$", label)
    return m.group(0).strip() if m else label


def _number(s):
    m = re.search(r"-?\d[\d,]*\.?\d*", s)
    if not m:
        return None
    n = float(m.group(0).replace(",", ""))
    return int(n) if n == int(n) else n


def _lakh(s):
    n = _number(s)
    if n is None:
        return None
    return n * 100 if re.search(r"crore", s, re.I) else n


def _relaxation(label, value):
    if not value.lower().startswith("yes"):
        return "none"
    exp, turn = "Experience" in label, "Turnover" in label
    if exp and turn:
        return "experience_and_turnover"
    return "experience" if exp else "turnover"


def _merge_relaxation(a, b):
    parts = {a, b} - {"none", None}
    if not parts:
        return "none"
    if "experience_and_turnover" in parts or parts == {"experience", "turnover"}:
        return "experience_and_turnover"
    return parts.pop()


def _convert(field, label, value):
    if field in ("end_date", "opening_date"):
        try:
            return datetime.strptime(value, "%d-%m-%Y %H:%M:%S").isoformat()
        except ValueError:
            return None
    if field in ("min_turnover_lakh", "oem_turnover_lakh"):
        return _lakh(value)
    if field in NUMERIC:
        return _number(value)
    if field in YESNO:
        return value.lower().startswith("yes")
    if field in ("mse_relaxation", "startup_relaxation"):
        return _relaxation(label, value)
    if field == "documents_required":
        head = value.split("*")[0]
        return [d.strip() for d in re.split(r",(?![^()]*\))", head) if d.strip()]
    return None if value.lower() in ("n/a", "na") else value


# ---- scanned pages ---------------------------------------------------------------------
OCR_DPI = 300
MIN_TEXT = 40  # a page with less text than this, and a picture on it, is a scan
OCR_LANG = os.environ.get("TENDER_OCR_LANG", "eng")  # the labels are read in English; "eng+hin" is slower


def _scanned(page):
    return len(page.get_text().strip()) < MIN_TEXT and bool(page.get_images())


def _long_runs(dark, min_len):
    """Rows of `dark` (a boolean picture) holding a dark run at least min_len long: a ruled line.
    Returns (row, start, end); runs on neighbouring rows (one thick line) count once."""
    out = []
    for y in range(dark.shape[0]):
        row = dark[y]
        if row.sum() < min_len:
            continue
        edges = (row[1:].astype("int8") - row[:-1].astype("int8"))
        starts = list((edges == 1).nonzero()[0] + 1)
        ends = list((edges == -1).nonzero()[0] + 1)
        if row[0]:
            starts.insert(0, 0)
        if row[-1]:
            ends.append(len(row))
        for s, e in zip(starts, ends):
            if e - s >= min_len and not any(abs(y - y2) <= 4 and abs(s - s2) <= 6 and abs(e - e2) <= 6
                                             for y2, s2, e2 in out[-8:]):
                out.append((y, s, e))
    return out


def _ocr_page(page, folder, i):
    """One scanned page -> (a one-page searchable PDF from Tesseract, the page's ruled lines)."""
    import numpy as np
    pix = page.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY)
    pix.set_dpi(OCR_DPI, OCR_DPI)
    png = os.path.join(folder, f"p{i}.png")
    pix.save(png)
    gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    dark = gray < 140
    lines = [("h", y, s, e) for y, s, e in _long_runs(dark, 60)]
    lines += [("v", x, s, e) for x, s, e in _long_runs(np.ascontiguousarray(dark.T), 40)]
    base = png[:-4]
    # one thread each: the pages run side by side instead
    subprocess.run([shutil.which("tesseract"), png, base, "-l", OCR_LANG, "--psm", "3", "pdf"],
                   capture_output=True, check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"}, timeout=300)
    return base + ".pdf", lines, (pix.width, pix.height)


def _with_text_layer(doc, scans):
    """A copy of doc with each scanned page replaced by its OCR'd page, table lines drawn back in."""
    out = pymupdf.open()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(min(4, os.cpu_count() or 2)) as pool:
        done = dict(zip(scans, pool.map(lambda i: _ocr_page(doc[i], folder, i), scans)))
        for i in range(len(doc)):
            if i not in done:
                out.insert_pdf(doc, from_page=i, to_page=i)
                continue
            pdf, lines, (w, h) = done[i]
            with pymupdf.open(pdf) as one:
                out.insert_pdf(one)
            page = out[-1]
            sx, sy = page.rect.width / w, page.rect.height / h
            for kind, at, s, e in lines:
                a, b = ((s * sx, at * sy), (e * sx, at * sy)) if kind == "h" else ((at * sx, s * sy), (at * sx, e * sy))
                page.draw_line(a, b, width=0.6)
    return out


def _open(pdf_path):
    """(doc, OCR'd page numbers, scanned page numbers left unread because Tesseract is missing)."""
    doc = pymupdf.open(pdf_path)
    scans = [i for i, page in enumerate(doc) if _scanned(page)]
    if not scans:
        return doc, [], []
    if not shutil.which("tesseract"):
        return doc, [], [i + 1 for i in scans]
    try:
        return _with_text_layer(doc, scans), [i + 1 for i in scans], []
    except (subprocess.SubprocessError, OSError, RuntimeError):
        return doc, [], [i + 1 for i in scans]


def _rows_by_position(page):
    """Fallback for pages whose borders are filled shapes, which find_tables does
    not see as lines: cut the page into bands at each horizontal rule, then read
    left-of-centre text as the label and the rest as the value."""
    split = page.rect.width * 0.48
    rules = sorted({round(d["rect"].y0) for d in page.get_drawings()
                    if d["rect"].width > 150 and d["rect"].height < 3})
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = _clean("".join(s["text"] for s in line["spans"]))
            if text:
                x0, y0, _, y1 = line["bbox"]
                lines.append(((y0 + y1) / 2, x0, text))
    rows = []
    for top, bottom in zip(rules, rules[1:]):
        band = sorted(l for l in lines if top <= l[0] < bottom)
        label = " ".join(t for _, x, t in band if x < split)
        value = " ".join(t for _, x, t in band if x >= split)
        if label and value:
            rows.append([label, value])
    return rows


def _page_rows(page):
    tables = page.find_tables().tables
    if not tables:
        return _rows_by_position(page)
    return [row for t in tables for row in t.extract()]


def _ocr_heading(text):
    """On an OCR'd page a clause heading can lose its number: a short line on its own, no full stop."""
    text = re.sub(r"^[.,\s]+", "", text).strip()
    if 2 < len(text) <= 60 and len(text.split()) <= 6 and not text.endswith((".", ":", ",", ";")) \
            and text[0].isupper() and "\n" not in text and not re.match(r"\(?[ivxIVX\d]+[.)]", text):
        return text
    return None


def _atc_clauses(doc, ocr_pages=()):
    """Buyer-added terms as [{n, heading, text, page}]; this is the free-text part."""
    out, on = [], False
    for pno, page in enumerate(doc, 1):
        for block in page.get_text("blocks"):
            text = _clean(block[4])
            if not text:
                continue
            if "Buyer Added Bid Specific Terms and Conditions" in text:
                on = True
                continue
            if on and "Disclaimer" in text and len(text) < 60:
                return out
            if not on or re.fullmatch(r"\d+ ?/ ?\d+", text):
                continue
            m = re.match(r"(\d+)\. (.{2,60})$", text)
            bare = pno in ocr_pages and not m and _ocr_heading(block[4])
            if m:
                out.append({"n": int(m.group(1)), "heading": m.group(2), "text": "", "page": pno})
            elif bare:
                out.append({"n": (out[-1]["n"] + 1) if out else 1, "heading": bare, "text": "", "page": pno})
            elif out:
                out[-1]["text"] = _clean(out[-1]["text"] + " " + text)
    return out


def _std_clauses(pages_text):
    found = {}
    for field, opener in CLAUSES.items():
        for pno, text in enumerate(pages_text, 1):
            m = re.search(r"(?:\(a\)\.[^/]*/|\d+\. )?" + opener, text)
            if not m:
                continue
            start = m.start() + (m.group(0).find(opener[:10]) if "EMD" in opener else 0)
            tail = text[start:] + " " + (pages_text[pno] if pno < len(pages_text) else "")
            end = re.search(r" (?=\d{1,2}\. [A-Z])| \(b\)\.", tail[20:])
            found[field] = {"page": pno, "text": tail[: end.start() + 20 if end else 700][:700].strip()}
            break
    return found


def parse(pdf_path):
    pdf_path = Path(pdf_path)
    doc, ocr_pages, unread_pages = _open(pdf_path)
    pages_text = [_clean(p.get_text()) for p in doc]
    all_text = " ".join(pages_text)

    fields = dict.fromkeys(FIELDS)
    sources = {}
    delivery = []
    for pno, page in enumerate(doc, 1):
        for row in _page_rows(page):
            cells = [_clean(c) for c in row]
            if len(cells) == 5 and all(cells[i].isdigit() for i in (0, 3, 4)):
                delivery.append((int(cells[-1]), pno))
            # Staggered schedule: one row per lot as quantity, start after, complete by.
            # Some PDFs print the whole "complete by" column inside its header cell.
            if len(cells) == 6 and not any(cells[:3]) and cells[4].isdigit() and cells[5].isdigit():
                delivery.append((int(cells[5]), pno))
            # The table edge can fall short of the last column, losing Delivery Days:
            # find it in the page text right after this row's quantity.
            if len(cells) == 4 and cells[0].isdigit() and cells[3].isdigit() and len(cells[2]) > 15:
                m = re.search(re.escape(cells[2][-15:]) + r".{0,40}? " + cells[3] + r" (\d{1,4})\b", pages_text[pno - 1])
                if m:
                    delivery.append((int(m.group(1)), pno))
            m = len(cells) == 6 and re.search(r"Delivery to be completed by((?: \d+)+)$", cells[5])
            if m:
                delivery += [(int(n), pno) for n in m.group(1).split()]
            if len(cells) != 2 or not cells[0] or not cells[1]:
                continue
            label = _english(cells[0]).rstrip(" |")  # OCR reads a cell border as "|"
            for field, pat in LABELS:
                if not re.search(pat, label):
                    continue
                value = _convert(field, label, cells[1])
                if field in ("mse_relaxation", "startup_relaxation") and fields[field]:
                    value = _merge_relaxation(fields[field], value)
                elif fields[field] is not None:
                    break
                fields[field] = value
                sources[field] = {"page": pno, "label": label, "text": cells[1]}
                break

    if not delivery and ocr_pages and fields["quantity"]:
        # OCR jumbles the consignee table's cells; the delivery days follow the quantity
        for pno in ocr_pages:
            text = pages_text[pno - 1]
            at = text.find("Consignee")
            m = at >= 0 and re.search(r"\b%d (\d{1,3})\b" % fields["quantity"], text[at:])
            if m:
                delivery.append((int(m.group(1)), pno))
                break
    if delivery:
        days, pno = min(delivery)
        fields["delivery_days"] = days
        sources["delivery_days"] = {"page": pno, "label": "Delivery Days", "text": str(days)}
    m = re.search(r"Minimum (\d+)% and (\d+)% Local Content", all_text)
    if m:
        fields["local_content_class1_pct"], fields["local_content_class2_pct"] = int(m[1]), int(m[2])
    m = re.search(r"Minimum (\d+)% Local Content required for qualifying as Class 1", all_text)
    if m:
        fields["local_content_class1_pct"] = int(m[1])
    if fields["mse_purchase_pref"]:
        fields["mse_pref_buyer_state_only"] = bool(
            re.search(r"Purchase preference will be given to MSEs from the State of Bid Inviting Authority", all_text))
    m = re.search(r"\( ?Under PAC ?\) Make (.+?) Model (\S+)", all_text)
    if m:
        fields["pac_make_model"] = f"{m[1]} {m[2]}"
    elif re.search(r"\( ?PAC Only ?\)", all_text):
        fields["pac_make_model"] = "the make and model named in the bid"
    # "No deposit asked" is its own row, a bare "Required: No" under the section heading
    # (the heading can sit on the page before). Without it, "none asked" reads as "not found".
    for field, head, proof in (("emd_required", "EMD Detail", "emd_amount"), ("epbg_required", "ePBG Detail", "epbg_pct")):
        for pno, text in enumerate(pages_text, 1):
            m = re.search(head + r"(?: \d+ / \d+)? \S{0,25}/Required (Yes|No)\b", (pages_text[pno - 2][-40:] + " " if pno > 1 else "") + text)
            if m:
                fields[field] = m[1] == "Yes"
                sources[field] = {"page": pno, "label": f"{head}: Required", "text": m[1]}
                break
        if fields[proof] is not None:
            fields[field] = True
            sources[field] = sources[proof]
    for pno, text in enumerate(pages_text, 1):
        m = re.search(r"Excel Upload Required ?: ?(.+?\.xlsx?)\b", text)
        if m:
            fields["excel_upload"] = m[1]
            sources["excel_upload"] = {"page": pno, "label": "Excel Upload Required", "text": m[1]}
            break
    m = re.search(r"Dated: ?(\d{2}-\d{2}-\d{4})", all_text)
    if m:
        fields["dated"] = datetime.strptime(m[1], "%d-%m-%Y").date().isoformat()
    m = re.search(r"GEM/\d{4}/[A-Z]+/\d{5,}", all_text) or re.fullmatch(r"(GEM)-(\d{4})-([A-Z]+)-(\d{5,})", pdf_path.stem)
    bid_no = "/".join(m.groups()) if m and m.groups() else m.group(0) if m else None

    return {
        "bid_no": bid_no,
        "file": pdf_path.name,
        "pages": len(doc),
        "recognised": bool(sources),
        "fields": fields,
        "sources": sources,
        "clauses": _std_clauses(pages_text),
        "atc": _atc_clauses(doc, set(ocr_pages)),
        "ocr_pages": ocr_pages,  # read from a scan: check the figures against the PDF
        "unread_pages": unread_pages,  # a scan, and no OCR installed to read it
    }
