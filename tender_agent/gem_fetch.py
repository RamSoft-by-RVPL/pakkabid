"""Find bids on GeM (bidplus.gem.gov.in) and download their bid PDFs.

GeM's bid list page answers plain HTTP clients with a JavaScript check, so this opens
the public list once in headless Google Chrome and then asks for each page of results
through that same browser session: the JSON request the list page itself makes
(POST /all-bids-data, 10 bids a page). Bid PDFs come from /showbidDocument/<id>.
Requests are spaced out (PAUSE seconds) so the site is not hammered.

Library:   with GemClient() as gem: total, docs = gem.page(1, keyword="furniture")
           result = fetch({"keyword": "furniture", "max_tenders": 50}, out_dir)
Command:   python gem_fetch.py --keyword furniture --max 50 --csv bids.csv [--pdfs DIR]
"""
import argparse
import csv
import html
import json
import re
import sys
import time
from pathlib import Path

BASE = "https://bidplus.gem.gov.in"
LIST_URL = BASE + "/all-bids"
DATA_URL = BASE + "/all-bids-data"
PDF_URL = BASE + "/showbidDocument/{}"
PAGE_SIZE = 10
PAUSE = 0.5  # seconds between requests to GeM, one request at a time
REUSE_HOURS = 6  # a bid PDF fetched this recently is not fetched again
MAX_TENDERS = 10000  # the most bids one search keeps (the sync asks for all of them)
MAX_PAGES = 1000  # 10 bids a page

STATUS = {"ongoing": "ongoing_bids", "status": "bidrastatus", "cancelled": "cancelled_bids"}
BID_TYPES = {"all": "All bids and RAs", "product": "Product", "service": "Service", "bidToRA": "Bid to RA",
             "custom": "Product custom", "boq": "BOQ", "rcbid": "Rate contract", "gt": "Global tender",
             "lt": "Limited tender", "st": "Single tender"}
SORTS = {"end_oldest": "Bid-End-Date-Oldest", "end_latest": "Bid-End-Date-Latest",
         "start_latest": "Bid-Start-Date-Latest", "start_oldest": "Bid-Start-Date-Oldest"}

# Fields read from each bid PDF when PDFs are downloaded (names from tender_agent.parse).
PDF_FIELDS = ["estimated_value", "emd_amount", "min_turnover_lakh", "experience_years", "past_performance_pct",
              "epbg_pct", "delivery_days", "mse_purchase_pref", "mii_purchase_pref", "bid_type"]
COLUMNS = ["bid_number", "title", "items", "quantity", "ministry", "department", "start_date", "end_date",
           "high_value", "tender_kind", "parent_bid_number", "pdf_url", "file"] + PDF_FIELDS


class GemError(RuntimeError):
    pass


def _first(doc, key, default=None):
    v = doc.get(key)
    if isinstance(v, list):
        return v[0] if v else default
    return default if v is None else v


def _when(s):
    """GeM writes Indian time with a stray Z: 2026-12-07T09:00:00Z means 7 Dec 2026, 9:00 am IST."""
    m = re.match(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d)", s or "")
    return f"{m.group(1)} {m.group(2)}" if m else (s or "")


def file_name(bid_number):
    """GEM/2026/B/8277884 -> GEM-2026-B-8277884.pdf, the naming data/tenders uses."""
    return re.sub(r"[^A-Za-z0-9]+", "-", bid_number).strip("-") + ".pdf"


def _text(doc, key):
    """A text field of a search result, with GeM's HTML escapes undone (&amp; -> &)."""
    return html.unescape(str(_first(doc, key) or ""))


def record(doc):
    """One flat row from a GeM search result."""
    number = _first(doc, "b_bid_number", "")
    items = []
    for part in (_text(doc, "bd_category_name") or _text(doc, "b_category_name")).split(","):
        part = part.strip()
        if part and part not in items:
            items.append(part)
    bid_id = _first(doc, "b_id") or doc.get("id")
    btype = _first(doc, "b_bid_type")
    ra = btype in (2, 5)
    doc_url = (f"{BASE}/showdirectradocumentPdf/{bid_id}" if btype == 5 else
               f"{BASE}/list-ra-schedules/{bid_id}" if btype == 2 and (_first(doc, "b_eval_type") or 0) > 0 else
               f"{BASE}/showradocumentPdf/{bid_id}" if btype == 2 else PDF_URL.format(bid_id))
    # an RA's eligibility terms are in the bid it came from, so that bid's PDF is the one to check
    check_id, check_no = ((_first(doc, "b_id_parent"), _first(doc, "b_bid_number_parent", "")) if ra else (bid_id, number))
    kind = ("Reverse auction" if ra else
            "Global tender" if _first(doc, "ba_is_global_tendering") else
            "Limited tender" if _first(doc, "ba_is_limited_tendering") else
            "Rate contract" if _first(doc, "is_rc_bid") else
            "Bid to RA" if _first(doc, "b_bid_to_ra") else "Open bid")
    return {
        "bid_number": number,
        "bid_id": bid_id,
        "title": _text(doc, "bbt_title") or _text(doc, "b_category_name"),
        "items": "; ".join(items),
        "quantity": _first(doc, "b_total_quantity"),
        "ministry": _text(doc, "ba_official_details_minName"),
        "department": _text(doc, "ba_official_details_deptName"),
        "start_date": _when(_first(doc, "final_start_date_sort")),
        "end_date": _when(_first(doc, "final_end_date_sort")),
        "high_value": bool(_first(doc, "is_high_value", False)),
        "tender_kind": kind,
        "pdf_url": doc_url,
        "parent_bid_number": check_no if ra else "",
        "check_bid_id": check_id,
        "check_bid_number": check_no,
        "file": file_name(check_no) if check_id and check_no else "",
    }


def _has(text, wanted):
    return not wanted or wanted.strip().lower() in (text or "").lower()


def matches(rec, category="", ministry="", department=""):
    """The filters GeM's list cannot do itself: plain 'contains', case ignored."""
    return (_has(rec["title"] + " " + rec["items"], category) and _has(rec["ministry"], ministry)
            and _has(rec["department"], department))


def payload(page, keyword="", status="ongoing", bid_type="all", high_value=False,
            end_from="", end_to="", sort="end_oldest"):
    """The JSON GeM's bid list page sends. Dates are DD-MM-YYYY, as its date pickers write them."""
    if status not in STATUS:
        raise GemError(f"status must be one of {', '.join(STATUS)}")
    if bid_type not in BID_TYPES:
        raise GemError(f"bid type must be one of {', '.join(BID_TYPES)}")
    if sort not in SORTS:
        raise GemError(f"sort must be one of {', '.join(SORTS)}")
    return {"page": page, "param": {"searchBid": keyword or "", "searchType": "fullText"},
            "filter": {"bidStatusType": STATUS[status], "byType": bid_type,
                       "highBidValue": "highValue" if high_value else "",
                       "byEndDate": {"from": _gem_date(end_from), "to": _gem_date(end_to)},
                       "sort": SORTS[sort]}}


def _gem_date(s):
    """Accept 2026-12-31 or 31-12-2026; GeM wants 31-12-2026."""
    s = (s or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    if s and not re.fullmatch(r"\d\d-\d\d-\d{4}", s):
        raise GemError(f"dates are YYYY-MM-DD, not {s!r}")
    return s


class GemClient:
    """A headless Chrome session on GeM's public bid list. Use it in a with block."""

    def __init__(self, headless=True, pause=PAUSE, timeout_s=60):
        self.headless, self.pause, self.timeout = headless, pause, timeout_s * 1000
        self._pw = self._browser = self.ctx = self.web = None
        self._last = 0.0

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(channel="chrome", headless=self.headless)
        except Exception:
            self._browser = self._pw.chromium.launch(headless=self.headless)  # bundled Chromium, if installed
        self.ctx = self._browser.new_context()
        self.web = self.ctx.new_page()
        self._open()
        return self

    def __exit__(self, *exc):
        for closer in (self._browser, self._pw):
            try:
                closer and (closer.close() if closer is self._browser else closer.stop())
            except Exception:
                pass

    def _open(self):
        self.web.goto(LIST_URL, wait_until="networkidle", timeout=self.timeout)
        if not self._token():
            raise GemError("GeM's bid list did not load (no session token). The site may be down.")

    def _token(self):
        return next((c["value"] for c in self.ctx.cookies() if c["name"] == "csrf_gem_cookie"), "")

    def _wait(self):
        gap = self.pause - (time.monotonic() - self._last)
        if gap > 0:
            time.sleep(gap)
        self._last = time.monotonic()

    def page(self, n, **filters):
        """Page n (from 1) of the bid list. Returns (bids in all, [raw result dicts])."""
        body = json.dumps(payload(n, **filters))
        for attempt in (1, 2):
            self._wait()
            r = self.web.request.post(DATA_URL, form={"payload": body, "csrf_bd_gem_nk": self._token()},
                                      headers={"X-Requested-With": "XMLHttpRequest", "Referer": LIST_URL},
                                      timeout=self.timeout)
            try:
                got = json.loads(r.text())
                if isinstance(got, dict) and got.get("code") == 404 and "no data" in str(got.get("message", "")).lower():
                    return 0, []  # GeM's way of saying the search has no bids: an answer, not a failure
                data = got["response"]["response"]
                return int(data.get("numFound") or 0), data.get("docs") or []
            except (ValueError, KeyError, TypeError):
                if attempt == 2:
                    raise GemError(f"GeM did not return bid data (HTTP {r.status}).")
                self._open()  # session expired or the check came back: load the list again

    def download(self, bid_id, dest):
        """Save the bid PDF to dest. Returns dest."""
        self._wait()
        r = self.web.request.get(PDF_URL.format(bid_id), timeout=self.timeout)
        raw = r.body()
        if r.status != 200 or raw[:5] != b"%PDF-":
            raise GemError(f"GeM did not send a PDF for bid id {bid_id} (HTTP {r.status}).")
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(raw)
        tmp.replace(dest)
        return dest


def parse_file(path):
    """Read one bid PDF with PakkaBid's parser. Top level, so a process pool can run it."""
    from tender_agent.parse import parse
    return parse(str(path))


OPTIONS = {"keyword": "", "category": "", "ministry": "", "department": "", "min_emd": 0, "max_tenders": 50,
           "status": "ongoing", "bid_type": "all", "high_value": False, "end_from": "", "end_to": "",
           "sort": "end_oldest", "pdfs": False, "max_pages": 100}


def clean_options(opts):
    """Fill defaults, coerce types, refuse anything unknown."""
    opts = dict(opts or {})
    unknown = set(opts) - set(OPTIONS)
    if unknown:
        raise GemError(f"unknown option(s): {', '.join(sorted(unknown))}")
    out = {**OPTIONS, **{k: v for k, v in opts.items() if v is not None}}
    for k in ("keyword", "category", "ministry", "department", "status", "bid_type", "end_from", "end_to", "sort"):
        out[k] = str(out[k]).strip()[:200]
    try:
        out["min_emd"] = max(0, int(float(out["min_emd"] or 0)))
        out["max_tenders"] = min(MAX_TENDERS, max(1, int(out["max_tenders"])))
        out["max_pages"] = min(MAX_PAGES, max(1, int(out["max_pages"])))
    except (TypeError, ValueError):
        raise GemError("min_emd, max_tenders and max_pages must be numbers")
    out["high_value"], out["pdfs"] = bool(out["high_value"]), bool(out["pdfs"]) or out["min_emd"] > 0
    payload(1, **{k: out[k] for k in ("keyword", "status", "bid_type", "high_value", "end_from", "end_to", "sort")})
    return out


def _why(e, plain):
    """What a row's error says on screen. Only GemError words are the app's own: a parser or disk
    error can hold folder paths, so it goes to the log."""
    if isinstance(e, GemError):
        return str(e)
    sys.stderr.write(f"gem fetch: {e!r}\n")
    return plain


def fetch(opts, out_dir=None, progress=None, parse_fn=parse_file, client=None, stop=None,
          workers=3, cached=None, on_parsed=None, reuse_hours=REUSE_HOURS, first_page=1, want=None):
    """Run one search the way an Apify run works: page through GeM, filter, optionally fetch PDFs.

    opts: see OPTIONS. min_emd > 0 needs each bid's PDF, so it turns pdfs on.
    out_dir: where PDFs go (needed when pdfs is on).
    progress(dict): called after every bid with page, scanned, found, total_on_gem and the
        results so far, so a screen can show rows as they arrive. A row still being read
        has "reading": True.
    stop(): return True to end early.
    workers: PDFs read at once in separate processes while the next ones download
        (0 reads each one in this process, for tests). parse_fn must then be top level.
    cached(path) -> parsed or None: skip reading a PDF already read. on_parsed(path, parsed):
        hear about every PDF read, to keep it.
    reuse_hours: a PDF already saved this recently is not fetched again (None: any saved PDF is kept).
    first_page: the GeM page to start on, to carry on a search that stepped aside.
    want(row) -> bool: keep only the bids it says yes to (every bid is still read from the list).
    Returns {"options", "total_on_gem", "scanned", "results", "errors", "new_files"}.
    """
    o = clean_options(opts)
    if o["pdfs"] and not out_dir:
        raise GemError("out_dir is needed to save PDFs")
    gem_filters = {k: o[k] for k in ("keyword", "status", "bid_type", "high_value", "end_from", "end_to", "sort")}
    note = progress or (lambda d: None)
    results, errors, new_files = [], [], []
    first_page = max(1, int(first_page or 1))
    state = {"page": first_page - 1, "scanned": (first_page - 1) * PAGE_SIZE, "total": None}
    pending = {}  # future -> (rec, path)
    pool = None
    if o["pdfs"] and workers:
        from concurrent.futures import ProcessPoolExecutor
        pool = ProcessPoolExecutor(max_workers=workers)

    def tell():
        note({"page": state["page"], "scanned": state["scanned"], "found": len(results),
              "total_on_gem": state["total"], "results": results})

    def settle(rec, path, parsed=None, error=None, new=True):
        rec.pop("reading", None)
        if parsed is not None:
            fields = parsed.get("fields") or {}
            rec.update({k: fields.get(k) for k in PDF_FIELDS})
            if on_parsed and new:
                on_parsed(path, parsed)
        if error is not None:
            errors.append(f'{rec["bid_number"]}: {error}')
        keep = not (o["min_emd"] and (rec.get("emd_amount") or 0) < o["min_emd"])
        if o["min_emd"]:  # rows are only shown once their EMD is known
            if keep and len(results) < o["max_tenders"]:
                results.append(rec)
        elif not keep and rec in results:
            results.remove(rec)

    def drain(block):
        if not pending:
            return
        from concurrent.futures import FIRST_COMPLETED, wait
        done, _ = wait(list(pending), timeout=None if block else 0, return_when=FIRST_COMPLETED)
        for fut in done:
            rec, path = pending.pop(fut)
            try:
                settle(rec, path, parsed=fut.result())
            except Exception as e:
                settle(rec, path, error=_why(e, "could not read the PDF"))
        if done:
            tell()

    def kept():
        return len(results) + (len(pending) if o["min_emd"] else 0)

    owned = client is None
    gem = client or GemClient()
    if owned:
        gem.__enter__()
    try:
        for n in range(first_page, o["max_pages"] + 1):
            if stop and stop():
                break
            total, docs = gem.page(n, **gem_filters)
            state.update(page=n, total=total)
            if not docs:
                break
            for doc in docs:
                if stop and stop():
                    break
                drain(block=False)
                if len(results) >= o["max_tenders"]:
                    break
                state["scanned"] += 1
                rec = record(doc)
                if not matches(rec, o["category"], o["ministry"], o["department"]) or (want and not want(rec)):
                    continue
                if not (o["pdfs"] and rec["file"]):
                    results.append(rec)
                    tell()
                    continue
                # with a deposit floor, wait for reads in flight before fetching more than could be kept
                while pending and (kept() >= o["max_tenders"] or len(pending) >= max(2, workers * 3)):
                    drain(block=True)
                if len(results) >= o["max_tenders"]:
                    break
                if not o["min_emd"]:
                    rec["reading"] = True
                    results.append(rec)
                    tell()
                dest = Path(out_dir) / rec["file"]
                try:
                    fresh = dest.is_file() and (reuse_hours is None or time.time() - dest.stat().st_mtime < reuse_hours * 3600)
                    if not fresh:
                        existed = dest.is_file()
                        gem.download(rec["check_bid_id"], dest)
                        if not existed:
                            new_files.append(dest.name)
                except Exception as e:
                    rec["file"] = ""
                    settle(rec, dest, error=_why(e, "GeM did not give the PDF"))
                    tell()
                    continue
                parsed = cached(dest) if cached else None
                if parsed is not None:
                    settle(rec, dest, parsed=parsed, new=False)
                    tell()
                elif pool:
                    pending[pool.submit(parse_fn, str(dest))] = (rec, dest)
                else:
                    try:
                        settle(rec, dest, parsed=parse_fn(str(dest)))
                    except Exception as e:
                        settle(rec, dest, error=_why(e, "could not read the PDF"))
                    tell()
            if len(results) >= o["max_tenders"] or state["scanned"] >= (total or 0) or (stop and stop()):
                break
        while pending:
            drain(block=True)
    finally:
        if pool:
            pool.shutdown(wait=False, cancel_futures=True)
        if owned:
            gem.__exit__(None, None, None)
    for rec in results:
        rec.pop("reading", None)
    return {"options": o, "total_on_gem": state["total"], "scanned": state["scanned"], "results": results,
            "errors": errors, "new_files": new_files}


def write_csv(rows, path_or_file):
    own = isinstance(path_or_file, (str, Path))
    f = open(path_or_file, "w", newline="", encoding="utf-8") if own else path_or_file
    try:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    finally:
        if own:
            f.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Find bids on GeM and save them as CSV or JSON.")
    ap.add_argument("--keyword", default="", help="GeM's own full-text search")
    ap.add_argument("--category", default="", help="item or title contains this")
    ap.add_argument("--ministry", default="")
    ap.add_argument("--department", default="")
    ap.add_argument("--min-emd", type=int, default=0, help="EMD at least this many rupees (reads each PDF)")
    ap.add_argument("--max", type=int, default=50, dest="max_tenders")
    ap.add_argument("--status", default="ongoing", choices=list(STATUS))
    ap.add_argument("--type", default="all", dest="bid_type", choices=list(BID_TYPES))
    ap.add_argument("--high-value", action="store_true")
    ap.add_argument("--end-from", default="", help="YYYY-MM-DD")
    ap.add_argument("--end-to", default="", help="YYYY-MM-DD")
    ap.add_argument("--sort", default="end_oldest", choices=list(SORTS))
    ap.add_argument("--max-pages", type=int, default=100)
    ap.add_argument("--pdfs", metavar="DIR", help="download each bid PDF into DIR and read its EMD and value")
    ap.add_argument("--csv", help="write rows here")
    ap.add_argument("--json", help="write the whole result here")
    a = ap.parse_args(argv)
    opts = {k: getattr(a, k) for k in OPTIONS if k != "pdfs"}
    opts["pdfs"] = bool(a.pdfs)
    if a.min_emd and not a.pdfs:
        ap.error("--min-emd needs --pdfs DIR (the EMD is only in the bid PDF)")
    seen = {"page": 0}

    def say(d):
        if d["page"] != seen["page"]:
            seen["page"] = d["page"]
            print(f'page {d["page"]}: {d["found"]} kept of {d["scanned"]} read ({d["total_on_gem"]} on GeM)', file=sys.stderr)
    res = fetch(opts, a.pdfs, progress=say)
    if a.csv:
        write_csv(res["results"], a.csv)
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1, ensure_ascii=False))
    if not (a.csv or a.json):
        write_csv(res["results"], sys.stdout)
    for e in res["errors"]:
        print("could not get", e, file=sys.stderr)


if __name__ == "__main__":
    main()
