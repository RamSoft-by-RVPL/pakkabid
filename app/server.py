"""PakkaBid web app. Stdlib only.

Run from the project root:  .venv/bin/python app/server.py
Then open http://127.0.0.1:8765
"""
import collections
import copy
import hashlib
import json
import mimetypes
import os
import pathlib
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ProcessPoolExecutor

# PyMuPDF prints a package tip once per PDF worker; it buried real errors in the log.
os.environ.setdefault("PYMUPDF_SUGGEST_LAYOUT_ANALYZER", "0")
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import accounts  # noqa: E402
import adapter  # noqa: E402
import gem_jobs  # noqa: E402
import screening  # noqa: E402
from tender_agent import atc, gem_fetch, products  # noqa: E402

try:
    import pymupdf
except ImportError:
    pymupdf = None

STATIC = HERE / "static"
TENDERS = ROOT / "data" / "tenders"
UPLOADS = HERE / "uploads"
PACKS = HERE / "packs"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ATC_FILES = ROOT / "data" / "atc_files"  # the buyer's attached terms files, fetched by tender_agent.attachments
GEM_LIVE = ROOT / "data" / "gem_live"  # bid PDFs fetched from GeM by the Find on GeM page
GEM_RUNS = ROOT / "data" / "gem_runs"  # one JSON file per GeM search
MAX_UPLOAD = 25 * 1024 * 1024

STD = ["Bidder Turnover", "Experience Criteria", "Past Performance", "OEM Authorization Certificate", "OEM Annual Turnover"]
UDYAM, DPIIT, LOCAL, BIS = ("Udyam (MSE) certificate", "DPIIT startup certificate",
                            "Local content certificate (Make in India)", "BIS licence")
# Example firms for the demo. None of them is a real company.
PRESETS = [
    {"id": "startup", "name": "Example startup, 1 year old", "is_mse": False, "is_startup": True, "is_oem": True,
     "avg_turnover_lakh": 12, "experience_years": 1, "max_similar_qty_one_year": 20, "local_content_pct": 80,
     "has_bis": False, "documents": [DPIIT, LOCAL]},
    {"id": "mse-trader", "name": "Example MSE trader", "is_mse": True, "is_startup": False, "is_oem": False,
     "avg_turnover_lakh": 150, "experience_years": 4, "max_similar_qty_one_year": 600, "local_content_pct": 50,
     "oem_turnover_lakh": 2000, "has_bis": False, "documents": [UDYAM, LOCAL] + STD[:4]},
    {"id": "established", "name": "Example established maker", "is_mse": False, "is_startup": False, "is_oem": True,
     "avg_turnover_lakh": 600, "experience_years": 8, "max_similar_qty_one_year": 5000, "local_content_pct": 70,
     "has_bis": True, "documents": [LOCAL, BIS] + STD},
]

CACHE = HERE / "cache" / "parsed.json"
ATC_MEMO = HERE / "cache" / "atc.json"  # each tender's buyer clauses, read once and kept across restarts
ACCOUNTS = accounts.Accounts(HERE / "accounts.json")
DEMO_PRESET = "Sample MSE Manufacturer (fictional)"
PAGES = {"/": "landing.html", "/app": "index.html", "/login": "auth.html", "/signup": "auth.html",
         "/onboarding": "onboarding.html"}


def presets():
    """The team's shared sample firms from data/profiles first, then the app's own examples."""
    shared = []
    for f in sorted((ROOT / "data" / "profiles").glob("*.json")):
        try:
            shared.append({"id": f.stem, **json.loads(f.read_text())})
        except ValueError:
            continue
    return shared + PRESETS


_parsed = {}
_lock = threading.RLock()


def _stamp():
    """Changes whenever the parser's code changes, so stale parses are never served."""
    src = ROOT / "tender_agent" / "parse.py"
    return int(src.stat().st_mtime) if src.is_file() else 0


def _key(path):
    return f"{path.name}:{int(path.stat().st_mtime)}:{path.stat().st_size}:{_stamp()}"


def load_cache():
    if CACHE.is_file():
        try:
            _parsed.update(json.loads(CACHE.read_text()))
        except ValueError:
            pass


def save_cache():
    CACHE.parent.mkdir(exist_ok=True)
    tmp = CACHE.with_suffix(".tmp")
    stamp = f":{_stamp()}"
    tmp.write_text(json.dumps({k: v for k, v in _parsed.items() if k.endswith(stamp)}))
    tmp.replace(CACHE)


def pdf_path(name, user=None):
    """A tender's file. The shared folders come first, so an upload can never stand in for a real bid;
    an upload opens only for the account that made it."""
    name = pathlib.PurePosixPath(name).name
    if not name.lower().endswith(".pdf"):
        return None
    for folder in (TENDERS, ATC_FILES, GEM_LIVE):
        p = folder / name
        if p.is_file():
            return p
    if user and name in ACCOUNTS.files(user):
        p = UPLOADS / name
        if p.is_file():
            return p
    return None


def upload_name(name, user):
    """An upload's own file name: the account's mark keeps two firms' "tender.pdf" apart."""
    name = pathlib.PurePosixPath(name or "").name
    if name.lower().endswith(".pdf"):
        name = name[:-4]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or "tender"
    return f"{name[:80]}-u{str(user['id'])[:6]}.pdf"


def parsed_for(path):
    key = _key(path)
    if key not in _parsed:
        with _lock:
            if key not in _parsed:
                try:
                    _parsed[key] = adapter.parse(str(path))
                except Exception as e:  # a damaged or encrypted file: say so, do not fail the whole request
                    if isinstance(e, LookupError):
                        raise
                    raise LookupError(f"This PDF could not be read ({type(e).__name__}). It may be damaged or password-protected.")
                save_cache()
    return _parsed[key]


def _now():
    """The time now, as tender dates are written. PAKKABID_NOW pins it (the tests use a fixed day)."""
    return os.environ.get("PAKKABID_NOW") or time.strftime("%Y-%m-%dT%H:%M:%S")


def _still_open(d):
    end = (d.get("fields") or {}).get("end_date")
    return not end or end >= _now()


def all_parsed(live=True, closed=False):
    """Every downloaded tender, parsed. Anything not cached is read in parallel first.

    live: also the bids fetched from GeM on the Find on GeM page (data/gem_live) that are
    still open. The landing page's figures leave them out, so they stay on the fixed 60.
    """
    paths = sorted(TENDERS.glob("*.pdf"))
    if live:
        have = {p.name for p in paths}
        paths += sorted(p for p in GEM_LIVE.glob("*.pdf") if p.name not in have)
    with _lock:
        # a fetched bid can be deleted (closed and pruned) or replaced while this runs: skip it, never fail the page
        keyed = {}
        for p in paths:
            try:
                keyed[p] = _key(p)
            except FileNotFoundError:
                pass
        paths = list(keyed)
        todo = [p for p in paths if keyed[p] not in _parsed]
        if todo:
            keys = [keyed[p] for p in todo]
            with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
                futures = [pool.submit(adapter.parse, str(p)) for p in todo]
                for p, key, fut in zip(todo, keys, futures):
                    try:
                        _parsed[key] = fut.result()
                    except Exception as e:
                        sys.stderr.write(f"could not read {p.name}: {e}\n")
            save_cache()
            sys.stderr.write(f"read {len(todo)} tenders\n")
    out = []
    for p in paths:
        try:
            if _key(p) in _parsed:
                out.append((p.name, _enriched(p), p.parent == TENDERS))
        except FileNotFoundError:
            continue
    return [(name, d) for name, d, fixed in out if closed or fixed or _still_open(d)]


_enrich_memo = {}


def _enriched(p):
    """enrich() copies the whole parse; do it once per file and listing date, not on every request."""
    key = _key(p)
    live = INDEX.get(p.name) or GEM.listing.get(p.name)
    memo_key = (key, json.dumps(live, sort_keys=True, default=str) if live else None)
    if memo_key not in _enrich_memo:
        if len(_enrich_memo) > 5000:
            _enrich_memo.clear()
        _enrich_memo[memo_key] = enrich(p.name, _parsed[key])
    return _enrich_memo[memo_key]


def cached_parse(path):
    """A fetched PDF already read, or None. Lets Find on GeM skip reading it again."""
    p = pathlib.Path(path)
    return _parsed.get(_key(p)) if p.is_file() else None


_save_timer = []


def keep_parse(path, parsed):
    """Find on GeM read a PDF: keep it, so the tender list does not read it again. Saved at most every 15 s."""
    with _lock:
        _parsed[_key(pathlib.Path(path))] = parsed
        if not _save_timer:
            def flush():
                with _lock:
                    _save_timer.clear()
                    save_cache()
            t = threading.Timer(15, flush)
            t.daemon = True
            _save_timer.append(t)
            t.start()


def sync_words():
    """Every firm's "What you sell" words and products, for the GeM sync."""
    words = []
    with ACCOUNTS.lock:
        users = list(ACCOUNTS.data["users"].values())
    for u in users:
        for w in gem_jobs.firm_words(u.get("profile")):
            if w not in words:
                words.append(w)
    return words


def sync_want(word):
    """For a sync word: does a bid GeM lists for it fit something a firm with that word sells?
    Every open bid for the word is read from GeM's list; only these have their PDF fetched."""
    names = []
    with ACCOUNTS.lock:
        users = list(ACCOUNTS.data["users"].values())
    for u in users:
        prof = u.get("profile") or {}
        if word in gem_jobs.firm_words(prof):
            for p in products.from_profile(prof) + [{"name": w} for w in gem_jobs.firm_words(prof)]:
                if p["name"] not in names:
                    names.append(p["name"])
    names = names or [word]

    def want(row):
        listed = str(row.get("items") or "").replace("; ", " , ")  # the list joins GeM's items with "; "
        return any(products.match(names, t)["status"] != products.NONE for t in (listed, row.get("title")) if t)
    return want


BID_NO = re.compile(r"GEM/\d{4}/[A-Z]/\d{4,12}")


def keep_found(run):
    """A bid a person looked up by its number is theirs to keep, like an upload: search records are cleared in time."""
    if run.get("state") != "done" or not BID_NO.fullmatch(str((run.get("options") or {}).get("keyword") or "").strip().upper()):
        return  # a look-up the person closed part-way is not kept
    with ACCOUNTS.lock:
        user = ACCOUNTS.data["users"].get(run.get("owner"))
    for r in run.get("results") or []:
        if user and r.get("file") and (GEM_LIVE / r["file"]).is_file():
            ACCOUNTS.add_file(user, r["file"])


def kept_files():
    with ACCOUNTS.lock:
        return {f for u in ACCOUNTS.data["users"].values() for f in u.get("files") or []}


GEM = gem_jobs.GemJobs(GEM_RUNS, GEM_LIVE, cached=cached_parse, on_parsed=keep_parse, wanted=sync_want,
                       on_done=keep_found, keep=kept_files)

_pages = {}


def page_png(path, n):
    """One page of the tender as an image, so the screen can mark the clause on it."""
    k = (_key(path), n)
    if k not in _pages:
        with _lock, pymupdf.open(path) as doc:
            if not 1 <= n <= len(doc):
                return None
            if len(_pages) > 80:
                _pages.clear()
            _pages[k] = doc[n - 1].get_pixmap(matrix=pymupdf.Matrix(1.8, 1.8)).tobytes("png")
    return _pages[k]


def locate(path, n, clause):
    """Where on the page the cited words sit, as fractions of the page: [[x0, y0, x1, y1], ...]."""
    clause = re.sub(r"\s+", " ", clause or "").strip()
    if not clause or not pymupdf:
        return []
    with _lock, pymupdf.open(path) as doc:
        if not 1 <= n <= len(doc):
            return []
        page = doc[n - 1]
        w, h = page.rect.width, page.rect.height
        rects = page.search_for(clause) if len(clause) < 200 else []
        if not rects and ": " in clause:
            label, value = clause.split(": ", 1)
            lab = page.search_for(label) or page.search_for(label[:40])
            val = page.search_for(value[:120]) if value else []
            if lab:
                top, bottom = min(r.y0 for r in lab) - 6, max(r.y1 for r in lab) + 6
                rects = lab + [r for r in val if r.y1 >= top and r.y0 <= bottom]
            elif len(val) <= 4:
                rects = val
        if not rects:
            # a long clause wraps over many lines: find it six words at a time, reading downwards
            words, floor = clause.split(), None
            for i in range(0, len(words), 6):
                hits = page.search_for(" ".join(words[i:i + 6]))
                hits = [r for r in hits if floor is None or floor - 2 <= r.y0 <= floor + 40]
                if hits:
                    first = min(hits, key=lambda r: r.y0)
                    block = [r for r in hits if r.y0 <= first.y0 + 16]
                    rects += block
                    floor = max(r.y0 for r in block)
                elif floor is None and i >= 12:
                    break
        return [[r.x0 / w, r.y0 / h, r.x1 / w, r.y1 / h] for r in rects[:40]]


def _index():
    f = ROOT / "data" / "bids_index.json"
    try:
        return {b["no"].replace("/", "-") + ".pdf": b for b in json.loads(f.read_text())["bids"]}
    except (OSError, ValueError, KeyError):
        return {}


INDEX = _index()


def real(v):
    return v if v and str(v).strip().lower() not in ("n/a", "na", "-") else None


def enrich(name, parsed):
    """Lay the live GeM listing over the PDF: a bid extended after its PDF was made keeps the old date inside."""
    d = copy.deepcopy(parsed)
    f, live = d["fields"], INDEX.get(name) or GEM.listing.get(name)
    if not re.fullmatch(r"GEM/\d{4}/[A-Z]+/\d{5,}", d.get("bid_no") or ""):
        m = re.fullmatch(r"(GEM)-(\d{4})-([A-Z]+)-(\d+)\.pdf", name)
        d["bid_no"] = "/".join(m.groups()) if m else d.get("bid_no")
    for k in ("organisation", "department", "ministry", "office"):
        f[k] = real(f.get(k))
    if live:
        f["department"] = f["department"] or real(live.get("dept"))
        f["ministry"] = f["ministry"] or real(live.get("min"))
        listed = (live.get("end") or "").rstrip("Z")  # GeM prints IST with a Z on it
        if listed:
            d["live"] = {"end_date": listed, "source": "bids_index" if name in INDEX else "Find on GeM"}
        if listed and listed != f.get("end_date"):
            f["pdf_end_date"], f["end_date"] = f.get("end_date"), listed
    return d


_vocab = {}


# papers a firm holds for years that buyers' own terms often ask for; on file, they answer those terms
STANDING = ("ISO 9001 certificate", "ISO 14001 certificate", "GST registration certificate", "EPF and ESIC registration",
            "Labour licence", "PSARA licence (security agencies)")


def doc_vocab():
    """Documents a firm can keep on file, most-asked first. Papers made fresh for each bid are left out.
    Worked out from the 60 fixed tenders, once per parser version: every page load asks for it."""
    key = (_stamp(), adapter.engine_name())
    if key not in _vocab:
        _vocab.clear()
        _vocab[key] = _doc_vocab()
    return _vocab[key]


def _doc_vocab():
    c, proof = collections.Counter(), {}
    probe = {"is_mse": True, "is_startup": True, "is_oem": False}
    for _, d in all_parsed(live=False):
        for doc in adapter.evaluate(d, probe)["documents"]:
            if "never on file" not in (doc.get("note") or ""):
                c[doc["name"]] += 1
        # what each paper is, in words, for a firm with no waiver: "Bidder Turnover" is audited balance sheets
        for doc in adapter.evaluate(d, {"is_mse": False, "is_startup": False, "is_oem": False})["documents"]:
            if doc.get("proof") and doc["proof"] != doc["name"]:
                proof.setdefault(doc["name"], doc["proof"])
    for name in (UDYAM, DPIIT, *STANDING):
        c[name] += 0
    return [{"name": n, "count": k, **({"proof": proof[n]} if n in proof else {})} for n, k in c.most_common()]


NUMERIC = ("avg_turnover_lakh", "experience_years", "max_similar_qty_one_year", "local_content_pct", "oem_turnover_lakh",
           "oem_experience_years", "oem_max_similar_qty_one_year")


class BadRequest(ValueError):
    pass


NEED_LOGIN = {"/api/upload", "/api/tender", "/api/pack", "/api/portfolio", "/api/whatif", "/api/locate", "/api/screen",
              "/api/describe", "/api/role"}


def clean_profile(profile):
    """The profile comes from a browser; a number typed as text must not reach the rules as a string."""
    if not isinstance(profile, dict):
        raise BadRequest("The company profile is missing")
    out = dict(profile)
    for k in NUMERIC:
        if out.get(k) in (None, ""):
            out.pop(k, None)
            continue
        try:
            out[k] = float(out[k])
        except (TypeError, ValueError):
            raise BadRequest(f"{k} in the company profile is not a number")
    if not isinstance(out.get("documents", []), list):
        raise BadRequest("documents in the company profile is not a list")
    if "sells" in out:
        out["sells"] = str(out["sells"] or "")[:400]
    if "about" in out:
        out["about"] = str(out["about"] or "")[:1500]
    if "products" in out:
        items = out["products"] if isinstance(out["products"], list) else []
        out["products"] = [{"name": str(p.get("name"))[:80].strip(), "role": "trade" if p.get("role") == "trade" else "make"}
                           for p in items[:40] if isinstance(p, dict) and str(p.get("name") or "").strip()]
    if "capacity" in out:
        cap = out["capacity"]
        try:
            units = float(cap["units"])
            per = cap.get("per") if cap.get("per") in products.PER_YEAR else None
            if units <= 0:
                raise ValueError
            out["capacity"] = {"units": units, "per": per, "per_year": units * products.PER_YEAR[per] if per else None,
                               "unit": re.sub(r"[^a-z ]", "", str(cap.get("unit") or "units").lower())[:20] or "units"}
        except (TypeError, ValueError, KeyError):
            out.pop("capacity")
    return out


def account_tenders(user, profile):
    """The tenders one account sees. None are kept for an account by default: they come from what the
    firm sells (every tender on file for its products; the GeM sync keeps pulling new ones) plus the
    tenders it brought in itself (its uploads and its own GeM searches)."""
    mine = products.from_profile(profile or {})
    own = set(ACCOUNTS.files(user)) | (GEM.files_of(user["email"]) if user else set())
    out, seen = [], set()
    # the shared pool: the fixed tenders and the fetched bids still open, kept when they are for what the firm sells
    for name, d in all_parsed(live=True):
        # a closed bid can no longer be bid on: it leaves the list (the fixed tenders too), unless the firm brought it in
        if name in own or (mine and _still_open(d) and products.fits(products.match(mine, d["fields"].get("item_category") or ""))):
            out.append((name, d)); seen.add(name)
    # its own fetched bids stay even after they close
    for name, d in all_parsed(live=True, closed=True):
        if name in own and name not in seen:
            out.append((name, d)); seen.add(name)
    for name in sorted(own - seen):  # an upload is not in the shared folders
        p = pdf_path(name, user)
        if p and p.parent == UPLOADS:
            try:
                out.append((name, enrich(name, parsed_for(p))))
            except LookupError:
                pass
    return out


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """A browser that closes its connection early (a tab shut, a page left) is not a fault: keep the log for real ones."""
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def warm():
    """Read every tender and work out each firm's list once at start, so nobody's first page waits for it."""
    atc.load_memo(ATC_MEMO)
    all_parsed()
    doc_vocab()
    for u in list(ACCOUNTS.data["users"].values()):
        if u.get("profile") and u.get("role", "bidder") == "bidder":
            try:
                prof = clean_profile(u["profile"])
                portfolio(prof, account_tenders(u, prof))
            except Exception:  # a broken profile must not stop the server starting
                pass
    _save_atc(force=True)


_atc_saved = [0]


def _save_atc(force=False):
    """Keep the clause readings on disk once a few more are new, so a restart starts warm."""
    n = len(atc._memo)
    if force or n - _atc_saved[0] >= 50:
        try:
            atc.save_memo(ATC_MEMO)
            _atc_saved[0] = n
        except OSError:
            pass


def for_what_you_sell(items, profile):
    """Only the tenders for things the firm deals in, when it has said what it sells: a bid for something
    else is not "one condition away" from it. All of them when it has not said, or when none match."""
    mine = products.from_profile(profile)
    if not mine:
        return items
    keep = [(n, d) for n, d in items if products.match(mine, d["fields"].get("item_category") or "")["status"] != products.NONE]
    return keep or items


_portfolio_memo = {}
_whatif_memo = {}


def whatif_report(items, profile):
    """What would open more tenders, memoised like portfolio(): the rules run again for every change tried."""
    key = (json.dumps(profile, sort_keys=True, default=str), tuple(n for n, _ in items), _enrich_stamp(items))
    if key not in _whatif_memo:
        if len(_whatif_memo) > 32:
            _whatif_memo.pop(next(iter(_whatif_memo)))
        report = adapter.what_if([d for _, d in items], profile)
        # bid number -> file, so the screen can open each tender
        report["files"] = {d.get("bid_no"): name for name, d in items if d.get("bid_no")}
        _whatif_memo[key] = report
    return _whatif_memo[key]


def portfolio(profile, items=None):
    """Memoised on the profile and the exact set of tenders: the same page asked again is instant."""
    items = all_parsed() if items is None else items
    key = (json.dumps(profile, sort_keys=True, default=str), tuple(n for n, _ in items), _enrich_stamp(items))
    if key not in _portfolio_memo:
        if len(_portfolio_memo) > 64:
            _portfolio_memo.pop(next(iter(_portfolio_memo)))
        _portfolio_memo[key] = _portfolio(profile, items)
        _save_atc()
    return _portfolio_memo[key]


def _enrich_stamp(items):
    return hash(tuple((d.get("live") or {}).get("end_date") or "" for _, d in items))


def _portfolio(profile, items):
    plain = copy.deepcopy(profile)
    plain["is_mse"] = plain["is_startup"] = False
    rows, verdicts, plain_verdicts = [], collections.Counter(), collections.Counter()
    fails = collections.Counter()
    missing = collections.Counter()
    waivers = collections.Counter()
    opened = exempt_emd = exempt_rupees = 0
    for name, d in items:
        f = d["fields"]
        r = adapter.evaluate(d, profile)
        rp = adapter.evaluate(d, plain)
        verdicts[r["verdict"]] += 1
        plain_verdicts[rp["verdict"]] += 1
        if rp["verdict"] == "not_eligible" and r["verdict"] in ("eligible", "eligible_with_exemption"):
            opened += 1
        if f.get("emd_amount") and any("waived for you" in w["title"] for w in r["warnings"]):
            exempt_emd += 1
            exempt_rupees += f["emd_amount"]
        failed = [c["name"] for c in r["checks"] if c["status"] == "fail"]
        review = [c["name"] for c in r["checks"] if c["status"] == "review"]
        for n in failed:
            if n != "Deals in what is asked":  # not a condition to work on: the firm just does not sell that
                fails[n] += 1
        for doc in r["documents"]:
            if doc["status"] == "missing" and "never on file" not in (doc.get("note") or ""):
                missing[doc["name"]] += 1
        if adapter.waives(f.get("mse_relaxation")):
            waivers["Turnover and experience waived for MSEs"] += 1
        if adapter.waives(f.get("startup_relaxation")):
            waivers["Turnover and experience waived for startups"] += 1
        if adapter.waives(f.get("mse_purchase_pref")):
            waivers["Purchase preference for MSEs"] += 1
        if not f.get("emd_amount"):
            waivers["No deposit (EMD) asked"] += 1
        rows.append({
            "file": name, "bid_no": d.get("bid_no"), "item": f.get("item_category"),
            "from_gem": not (TENDERS / name).is_file(),
            "buyer": f.get("organisation") or f.get("department") or f.get("ministry"),
            "end_date": f.get("end_date"), "pdf_end_date": f.get("pdf_end_date"), "emd_amount": f.get("emd_amount"),
            "estimated_value": f.get("estimated_value"), "quantity": f.get("quantity"),
            "verdict": r["verdict"], "failed": failed, "review": review,
            "waived": [c["name"] for c in r["checks"] if c["status"] == "exempt"],
            "missing_docs": sum(1 for x in r["documents"] if x["status"] == "missing"),
            "warnings": len(r["warnings"]),
            "fit": next((c["status"] for c in r["checks"] if c["id"] == "product"), None),
        })
    return {
        "engine": adapter.engine_name(), "n": len(items), "rows": rows,
        "verdicts": verdicts, "plain_verdicts": plain_verdicts, "opened_by_status": opened,
        "exempt_emd": exempt_emd, "exempt_emd_rupees": exempt_rupees,
        "fail_reasons": [{"name": n, "count": k} for n, k in fails.most_common(6)],
        "missing_docs": [{"name": n, "count": k} for n, k in missing.most_common(6)],
        "waivers": [{"name": n, "count": k} for n, k in waivers.most_common()],
    }


def demo_profile():
    """The sample firm the demo account starts from (fictional), without the preset's id."""
    ps = presets()
    p = next((x for x in ps if x.get("name") == DEMO_PRESET), ps[0])
    return {k: v for k, v in p.items() if k != "id"}


_stats = {}


def stats():
    """Figures for the landing page, worked out from the 60 tenders and the engine. Nothing is typed in."""
    items = all_parsed(live=False)
    key = (_stamp(), len(items), adapter.engine_name())
    if key in _stats:
        return _stats[key]
    n = len(items)
    F = [d["fields"] for _, d in items]
    pages = sorted(int(d.get("pages") or 0) for _, d in items)
    clauses = sum(len(d.get("atc") or []) for _, d in items)
    emd = sorted(f["emd_amount"] for f in F if f.get("emd_amount"))
    relaxed = lambda f, k: adapter.waives(f.get(k))
    terms = read = 0
    for _, d in items:
        try:
            a = adapter.extra_terms(d)
        except Exception:
            a = None
        kinds = {x.get("kind") for x in (a or {}).get("flags", [])}
        terms += bool(kinds & {"unread_attachment", "attachment_read"})
        read += "attachment_read" in kinds
    ends = sorted(f["end_date"] for f in F if f.get("end_date"))
    out = {
        "engine": adapter.engine_name(), "n": n,
        "pages": {"total": sum(pages), "min": pages[0] if pages else 0, "max": pages[-1] if pages else 0,
                  "median": pages[n // 2] if pages else 0},
        "clauses": {"total": clauses, "avg": round(clauses / n, 1) if n else 0},
        "terms_files": terms, "terms_files_read": read,
        "extended": sum(1 for f in F if f.get("pdf_end_date")),
        "emd": {"n": len(emd), "total": sum(emd), "median": emd[len(emd) // 2] if emd else 0},
        "asks_size": sum(1 for f in F if f.get("min_turnover_lakh") is not None or f.get("experience_years") is not None),
        "relax_mse": sum(1 for f in F if relaxed(f, "mse_relaxation")),
        "relax_startup": sum(1 for f in F if relaxed(f, "startup_relaxation")),
        "bis": sum(1 for f in F if f.get("bis_required")),
        "closing": {"first": ends[0] if ends else None, "last": ends[-1] if ends else None},
    }
    prof = clean_profile(demo_profile())
    p = portfolio(prof)
    demo = {"name": prof["name"], "verdicts": p["verdicts"], "opened_by_status": p["opened_by_status"],
            "exempt_emd": p["exempt_emd"], "exempt_emd_rupees": p["exempt_emd_rupees"],
            "fail_reasons": p["fail_reasons"][:3], "missing_docs": p["missing_docs"][:3]}
    try:
        w = adapter.what_if([d for _, d in items], prof)
        titles = {lv["id"]: lv["title"] for lv in w.get("levers", [])}
        demo["ladder"] = {"start": w["ladder"]["start"], "end": w["ladder"]["end"],
                          "steps": [{**s, "title": titles.get(s["id"], s["id"])} for s in w["ladder"]["steps"]],
                          "near_misses": len(w.get("near_misses", []))}
    except Exception as e:
        sys.stderr.write(f"stats: what-if failed: {e!r}\n")
    # one real tender for the product picture: one the sample firm can bid on thanks to a waiver
    best = None
    for name, d in items:
        r = adapter.evaluate(d, prof)
        ks = [k for k in r["checks"] if k.get("id") != "deadline"]
        if r["verdict"] != "eligible_with_exemption" or len(ks) < 3:
            continue
        rank = (-len(ks), d["fields"].get("end_date") or "9")
        if best is None or rank < best[0]:
            best = (rank, name, d, r, ks)
    if best:
        _, name, d, r, ks = best
        f = d["fields"]
        docs = r["documents"]
        demo["showcase"] = {
            "file": name, "bid_no": d.get("bid_no"), "item": f.get("item_category"),
            "buyer": f.get("organisation") or f.get("department") or f.get("ministry"),
            "end_date": f.get("end_date"), "pages": d.get("pages"), "emd_amount": f.get("emd_amount"),
            "estimated_value": f.get("estimated_value"), "verdict": r["verdict"],
            "checks": [{k: c.get(k) for k in ("id", "name", "status", "required", "company", "reason", "page")} for c in ks[:5]],
            "docs": {"total": len(docs), "have": sum(1 for x in docs if x["status"] == "have"),
                     "names": [x["name"] for x in docs][:6],
                     "held": [x["name"] for x in docs if x["status"] == "have"][:6]},
            "warnings": len(r["warnings"]),
        }
    out["demo"] = demo
    _stats.clear()
    _stats[key] = out
    return out


def safe_next(value, default="/app"):
    """Only a path on this site, never another site, may follow a login."""
    v = (value or "").strip()
    return v if v.startswith("/") and not v.startswith("//") and "\\" not in v else default


class Handler(BaseHTTPRequestHandler):
    server_version = "PakkaBid/0.1"

    def log_message(self, format, *args):
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), format % args))

    # ---- answers ----------------------------------------------------------
    def send_json(self, obj, status=200, cookie=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, download=False):
        data = path.read_bytes()
        ctype = DOCX if path.suffix == ".docx" else mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download:
            nice = re.sub(r"-[0-9a-f]{6}-\d{8}-\d{6}", "", path.name)  # the account mark and time are for the server only
            self.send_header("Content-Disposition", f'attachment; filename="{nice}"')
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, where, cookie=None):
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("file is larger than 25 MB")
        return self.rfile.read(n)

    # ---- who is asking ----------------------------------------------------
    def token(self):
        return accounts.token_from(self.headers.get("Cookie"))

    def user(self):
        return ACCOUNTS.user_for(self.token())

    def need_user(self):
        u = self.user()
        if not u:
            raise accounts.AccountError("Please log in first", 401)
        return u

    def me(self, u):
        return {"user": ACCOUNTS.public(u), "profile": u.get("profile")}

    def send_csv(self, text, name):
        data = text.encode("utf-8-sig")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ---- Find on GeM ----------------------------------------------------------
    def gem_get(self, path, q):
        u = self.need_user()
        if path == "/api/gem/meta":
            return self.send_json({"bid_types": gem_fetch.BID_TYPES, "statuses": list(gem_fetch.STATUS), "sorts": list(gem_fetch.SORTS),
                                   "defaults": gem_fetch.OPTIONS, "runs": GEM.recent(u["email"]), "sync": self.sync_state(u)})
        if path == "/api/gem/sync":
            return self.send_json(self.sync_state(u))
        if path in ("/api/gem/run", "/api/gem/run.csv"):
            try:
                run = GEM.get(q.get("id", [""])[0], u["email"])
            except KeyError:
                return self.send_json({"error": "No such search"}, 404)
            if path == "/api/gem/run":
                return self.send_json(run)
            data = GEM.csv_text(run).encode("utf-8-sig")  # the BOM lets Excel read rupee signs and Hindi names
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{gem_jobs.csv_name(run)}"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return None
        return self.send_json({"error": "not found"}, 404)

    def sync_state(self, u):
        s = {k: v for k, v in GEM.sync.items() if k != "words"}
        return {**s, "mine": gem_jobs.firm_words(u.get("profile")), "n_words": len(GEM.sync.get("words") or [])}

    def gem_post(self, path, data):
        u = self.need_user()
        try:
            if path == "/api/gem/run":
                return self.send_json(GEM.start(data.get("options") or {}, u["email"]), 202)
            if path == "/api/gem/stop":
                return self.send_json(GEM.stop(str(data.get("id", "")), u["email"]))
            if path == "/api/gem/pdf":
                try:
                    got = GEM.fetch_pdf(data.get("bid_id"), data.get("bid_number"), u["email"])
                    ACCOUNTS.add_file(u, got)
                    return self.send_json({"file": got})
                except TimeoutError:
                    return self.send_json({"error": "GeM is busy. Try again in a minute."}, 504)
            if path == "/api/gem/keep":  # a bid looked up by its number that was already in the firm's list
                name = pathlib.PurePosixPath(str(data.get("file") or "")).name
                if not any(n == name for n, _ in account_tenders(u, u.get("profile"))):
                    return self.send_json({"error": "No such tender"}, 404)
                ACCOUNTS.add_file(u, name)
                return self.send_json({"file": name})
            if path == "/api/gem/sync":
                words = gem_jobs.firm_words(u.get("profile"))
                if not words:
                    return self.send_json({"error": "Add what your firm sells to the company profile first."}, 400)
                GEM.sync_now(words, fresh=True)  # a person asked: their words go before the routine sync
                return self.send_json(self.sync_state(u))
        except gem_fetch.GemError as e:
            return self.send_json({"error": str(e)}, 400)
        except gem_jobs.Busy as e:
            return self.send_json({"error": str(e)}, 409)
        except KeyError:
            return self.send_json({"error": "No such search"}, 404)
        return self.send_json({"error": "not found"}, 404)

    # ---- GET ----------------------------------------------------------------
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(url.path)
        q = urllib.parse.parse_qs(url.query)
        if any(len(part.encode()) > 255 for part in path.split("/")):  # longer than any file name can be
            return self.send_json({"error": "not found"}, 404)
        try:
            page = PAGES.get(path.rstrip("/") or "/")
            if page:
                u = self.user()
                here = path.rstrip("/") or "/"
                if here in ("/app", "/onboarding") and not u:
                    return self.redirect("/login?next=" + urllib.parse.quote(here))
                if here in ("/login", "/signup") and u:
                    return self.redirect(safe_next(q.get("next", [""])[0]) if u.get("onboarded") else "/onboarding")
                return self.send_file(STATIC / page)
            if path == "/logout":
                ACCOUNTS.logout(self.token())
                return self.redirect("/", cookie=accounts.cookie("", clear=True))
            if path.startswith("/static/"):
                p = (STATIC / path[len("/static/"):]).resolve()
                if STATIC in p.parents and p.is_file():
                    return self.send_file(p)
            if re.match(r"/(?:page|pdf|pack)/", path) and not self.user():
                return self.send_json({"error": "Please log in first"}, 401)
            m = re.fullmatch(r"/page/([^/]+)/(\d+)\.png", path)
            if m and pymupdf:
                p = pdf_path(m.group(1), self.user())
                png = p and page_png(p, int(m.group(2)))
                if png:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png)))
                    self.send_header("Cache-Control", "max-age=600")
                    self.end_headers()
                    return self.wfile.write(png)
            if path.startswith("/pack/"):
                p = PACKS / pathlib.PurePosixPath(path).name
                mine = {k.get(key) for k in ACCOUNTS.packs(self.user()) for key in ("url", "letters_url", "docx_url")}
                if p.suffix in (".pdf", ".docx") and f"/pack/{p.name}" in mine and p.is_file():
                    return self.send_file(p, download=p.suffix == ".docx")
            if path.startswith("/pdf/"):
                p = pdf_path(path[len("/pdf/"):], self.user())
                if p:
                    return self.send_file(p)
            if path.startswith("/api/gem/"):
                return self.gem_get(path, urllib.parse.parse_qs(url.query))
            if path == "/api/meta":
                return self.send_json({"engine": adapter.engine_name(), "presets": presets(), "doc_vocab": doc_vocab(), "caps": adapter.capabilities(),
                                       "n_pdfs": len(list(TENDERS.glob("*.pdf")))})
            if path == "/api/stats":
                return self.send_json(stats())
            if path == "/api/screen/tenders":
                # the buyer's own tenders (uploads, its GeM searches; closed ones too: it screens after the bid
                # closes) and, if it has said what it sells, the tenders for that
                u = self.need_user()
                rows = [{"file": n, "bid_no": d.get("bid_no"), "item": d["fields"].get("item_category"),
                         "buyer": d["fields"].get("organisation") or d["fields"].get("department"),
                         "end_date": d["fields"].get("end_date")}
                        for n, d in account_tenders(u, u.get("profile")) if d.get("recognised", True)]
                return self.send_json({"tenders": rows})
            if path == "/api/screen/template.csv":
                return self.send_csv(screening.template_csv(), "vendor-template.csv")
            if path == "/api/me":
                return self.send_json(self.me(self.need_user()))
            if path == "/api/profile":
                u = self.need_user()
                return self.send_json({"profile": u.get("profile"), "onboarded": bool(u.get("onboarded"))})
            if path == "/api/packs":
                u = self.need_user()
                packs = [{**k, "exists": (PACKS / pathlib.PurePosixPath(k.get("url", "")).name).is_file()}
                         for k in ACCOUNTS.packs(u)]
                return self.send_json({"packs": packs})
            self.send_json({"error": "not found"}, 404)
        except accounts.AccountError as e:
            self.send_json({"error": str(e)}, e.status)
        except Exception as e:  # never the error's own words: they can hold folder paths
            sys.stderr.write(f"{path} failed: {e!r}\n")
            self.send_json({"error": "The server could not finish that request. The reason is in app/server.log"}, 500)

    # ---- POST and PUT ---------------------------------------------------------
    def do_PUT(self):
        self.do_POST()

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        try:
            if self.command == "PUT" and url.path != "/api/profile":
                return self.send_json({"error": "not found"}, 404)
            if url.path in NEED_LOGIN:
                self.need_user()  # the app's own pages are behind the login; so is the work they ask of the server
            if url.path == "/api/upload":
                q = urllib.parse.parse_qs(url.query)
                raw = self.body()
                if raw[:5] != b"%PDF-":
                    return self.send_json({"error": "That file is not a PDF"}, 400)
                u = self.need_user()
                name = upload_name(q.get("name", ["tender.pdf"])[0], u)
                if pymupdf:
                    try:
                        with pymupdf.open(stream=raw, filetype="pdf") as doc:
                            if doc.needs_pass or not len(doc):
                                raise ValueError
                    except Exception:
                        return self.send_json({"error": "That PDF could not be opened. It may be damaged or password-protected."}, 400)
                UPLOADS.mkdir(exist_ok=True)
                dest = UPLOADS / name
                if dest.is_file() and dest.read_bytes() != raw:  # another tender under the same name: keep both
                    name = f"{name[:-4]}-{hashlib.sha256(raw).hexdigest()[:6]}.pdf"
                (UPLOADS / name).write_bytes(raw)
                ACCOUNTS.add_file(u, name)
                return self.send_json({"file": name})
            try:
                data = json.loads(self.body() or b"{}")
            except ValueError:
                raise BadRequest("The request is not valid JSON")
            if not isinstance(data, dict):
                raise BadRequest("The request is not a JSON object")

            if url.path.startswith("/api/gem/"):
                return self.gem_post(url.path, data)

            # accounts
            if url.path == "/api/signup":
                u, token = ACCOUNTS.signup(data.get("name"), data.get("email"), data.get("password"), data.get("role"))
                return self.send_json(self.me(u), 201, cookie=accounts.cookie(token))
            if url.path == "/api/login":
                u, token = ACCOUNTS.login(data.get("email"), data.get("password"))
                return self.send_json(self.me(u), cookie=accounts.cookie(token))
            if url.path == "/api/logout":
                ACCOUNTS.logout(self.token())
                return self.send_json({"ok": True}, cookie=accounts.cookie("", clear=True))
            if url.path == "/api/screen":
                p = pdf_path(str(data.get("file") or ""), self.user())
                if not p:
                    return self.send_json({"error": "Pick a tender first"}, 404)
                try:
                    vendors = (screening.parse_csv(data["csv"]) if data.get("csv")
                               else screening.parse_text(str(data.get("text") or "")[:60000]))
                    parsed = enrich(p.name, parsed_for(p))
                    result = screening.screen(parsed, vendors, adapter.evaluate)
                except (screening.VendorError, LookupError) as e:
                    return self.send_json({"error": str(e)}, 422)
                result["csv"] = screening.to_csv(result)
                return self.send_json(result)
            if url.path == "/api/role":
                u = self.need_user()
                ACCOUNTS.set_role(u, data.get("role"))
                return self.send_json(self.me(u))
            if url.path == "/api/describe":
                # the firm's own words, read by fixed rules into products and figures for it to confirm
                text = str(data.get("text") or "")[:1500]
                if not text.strip():
                    raise BadRequest("Write a line or two about the firm first")
                return self.send_json(products.describe(text))
            if url.path == "/api/profile":
                u = self.need_user()
                prof = clean_profile(data.get("profile"))
                name = str(prof.get("name") or "").strip()
                if not name:
                    raise BadRequest("Please give the company name")
                if len(json.dumps(prof)) > 20000:
                    raise BadRequest("The company profile is too large")
                prof["name"] = name[:120]
                prof.pop("id", None)
                before = gem_jobs.firm_words(u.get("profile"))
                if "role" in data:
                    ACCOUNTS.set_role(u, data["role"])
                ACCOUNTS.set_profile(u, prof, data.get("onboarded") if "onboarded" in data else None)
                fresh = [w for w in gem_jobs.firm_words(prof) if w not in before]
                if fresh:  # new things this firm sells: pull their bids from GeM now, not at the next sync
                    GEM.sync["words"] = sync_words()
                    GEM.sync_now(fresh, fresh=True)
                return self.send_json(self.me(u))

            u = self.user()
            if url.path in ("/api/portfolio", "/api/tender", "/api/pack", "/api/whatif"):
                # a logged-in browser may leave the profile out; the account's own is used then
                if data.get("profile") is None and u and u.get("profile"):
                    data["profile"] = u["profile"]
                data["profile"] = clean_profile(data.get("profile"))
            if url.path == "/api/portfolio":
                return self.send_json(portfolio(data["profile"], account_tenders(u, data["profile"])))
            if url.path == "/api/whatif":
                items = for_what_you_sell(account_tenders(u, data["profile"]), data["profile"])
                if not items:
                    return self.send_json({"error": "No tenders yet. Add what the firm sells to the company profile: "
                                                    "new GeM bids for it are pulled in for you."}, 422)
                try:
                    return self.send_json(whatif_report(items, data["profile"]))
                except LookupError as e:
                    return self.send_json({"error": str(e)}, 422)
            if url.path == "/api/locate":
                p = pdf_path(data["file"], u)
                if not p:
                    return self.send_json({"rects": [], "pages": 0})
                with _lock, pymupdf.open(p) as doc:
                    pages = len(doc)
                return self.send_json({"rects": locate(p, int(data["page"]), data.get("clause")), "pages": pages})
            if url.path in ("/api/tender", "/api/pack"):
                p = pdf_path(data["file"], u)
                if not p:
                    return self.send_json({"error": "Tender file not found"}, 404)
                try:
                    parsed = enrich(p.name, parsed_for(p))
                except LookupError as e:
                    return self.send_json({"error": str(e)}, 422)
                result = adapter.evaluate(parsed, data["profile"])
                if url.path == "/api/pack":
                    PACKS.mkdir(exist_ok=True)
                    # each account keeps its own packs, so one account never overwrites another's
                    stem = f"{p.stem}-{u['id'][:6]}-{time.strftime('%Y%m%d-%H%M%S')}" if u else p.stem
                    out = PACKS / (stem + "-bid-pack.pdf")
                    try:
                        info = adapter.build_pack(parsed, data["profile"], result, str(out))
                    except LookupError as e:
                        return self.send_json({"error": str(e)}, 422)
                    reply = {**info, "url": f"/pack/{out.name}"}
                    for key, path_key in (("letters_url", "letters_path"), ("docx_url", "docx_path")):
                        if info.get(path_key):
                            reply[key] = f"/pack/{pathlib.Path(info[path_key]).name}"
                    if u:
                        f = parsed.get("fields") or {}
                        reply["record"] = ACCOUNTS.add_pack(u, {
                            "file": p.name, "bid_no": parsed.get("bid_no"), "item": f.get("item_category"),
                            "buyer": f.get("organisation") or f.get("department") or f.get("ministry"),
                            "end_date": f.get("end_date"), "verdict": result.get("verdict"),
                            "company": data["profile"].get("name"), "pages": info.get("pages"),
                            "declarations": list(info.get("declarations") or []),
                            "blanks": len(info.get("blanks") or []), "url": reply["url"],
                            "letters_url": reply.get("letters_url"), "docx_url": reply.get("docx_url")})
                    for key in ("path", "letters_path", "docx_path"):
                        reply.pop(key, None)
                    return self.send_json(reply)
                try:
                    extra = adapter.extra_terms(parsed)
                except Exception as e:
                    sys.stderr.write(f"extra terms failed for {p.name}: {e}\n")
                    extra = None
                return self.send_json({"engine": adapter.engine_name(), "caps": adapter.capabilities(), "file": p.name,
                                       "parsed": parsed, "result": result, "extra": extra})
            self.send_json({"error": "not found"}, 404)
        except accounts.AccountError as e:
            self.send_json({"error": str(e)}, e.status)
        except BadRequest as e:
            self.send_json({"error": str(e)}, 400)
        except (KeyError, TypeError, ValueError) as e:
            # a field left out or of the wrong kind: the request's fault, said plainly
            sys.stderr.write(f"{url.path} bad request: {e!r}\n")
            what = f"'{e.args[0]}' is missing" if isinstance(e, KeyError) and e.args else "a field has the wrong kind of value"
            self.send_json({"error": f"The request is not complete: {what}"}, 400)
        except Exception as e:
            sys.stderr.write(f"{url.path} failed: {e!r}\n")
            self.send_json({"error": "The server could not finish that request. The reason is in app/server.log"}, 500)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"PakkaBid on http://127.0.0.1:{port}  (engine: {adapter.engine_name()})")
    def watch():
        """Restart when the engine or the server code changes, so every session's edits show up at once."""
        files = lambda: {str(f): f.stat().st_mtime for d in (ROOT / "tender_agent", HERE) for f in d.glob("*.py")}
        seen = files()
        while True:
            time.sleep(1)
            try:
                now = files()
            except OSError:
                continue
            if now != seen:
                sys.stderr.write("code changed, restarting\n")
                os.execv(sys.executable, [sys.executable] + sys.argv)

    threading.Thread(target=watch, daemon=True).start()
    ACCOUNTS.seed_demo(demo_profile())
    load_cache()
    threading.Thread(target=warm, daemon=True).start()
    GEM.schedule(sync_words)
    Server(("127.0.0.1", port), Handler).serve_forever()
