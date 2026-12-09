"""Find on GeM: the fetcher (tender_agent/gem_fetch.py) and the app's run manager (app/gem_jobs.py).

Offline: GeM is replaced by FakeGem. One live check runs only with GEM_LIVE=1.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from tender_agent import gem_fetch as gf  # noqa: E402
import gem_jobs  # noqa: E402

BID = {"id": "10170344", "b_id": [10170344], "b_bid_number": ["GEM/2026/B/8277884"],
       "b_category_name": ["Godrej RECTA WORKSTATIONS"], "b_total_quantity": [44], "b_bid_type": [1], "b_eval_type": [0],
       "final_start_date_sort": ["2026-11-16T11:19:36Z"], "final_end_date_sort": ["2026-12-07T12:00:00Z"],
       "bd_category_name": ["Workstation,Chair,Workstation"], "bbt_title": ["Modular Workstation furniture and chairs"],
       "is_high_value": [False], "ba_official_details_minName": ["Ministry of Power"],
       "ba_official_details_deptName": ["POWER GRID Corporation OF INDIA Limited"]}
RA = {"id": "10253970", "b_id": [10253970], "b_bid_number": ["GEM/2026/R/782209"], "b_bid_type": [2], "b_eval_type": [0],
      "b_category_name": ["Carbon Fibre Frame"], "b_id_parent": [10100001], "b_bid_number_parent": ["GEM/2026/B/8200001"],
      "final_end_date_sort": ["2026-12-09T15:00:00Z"], "ba_official_details_minName": ["Ministry of Defence"]}


def bid(n, ministry="Ministry of Power", item="Chair"):
    d = json.loads(json.dumps(BID))
    d["b_id"], d["b_bid_number"] = [1000 + n], [f"GEM/2026/B/{9000 + n}"]
    d["ba_official_details_minName"], d["bbt_title"], d["bd_category_name"] = [ministry], [item], [item]
    return d


REAL_PDF = sorted((ROOT / "data" / "tenders").glob("*.pdf"))[0]


class FakeGem:
    """Stands in for GemClient: a fixed list of bids, 10 a page, and PDFs with a known EMD.

    real=True writes a real tender PDF instead, for tests that read it with the real parser."""

    def __init__(self, docs, emd=None, broken=(), real=False):
        self.docs, self.emd, self.broken, self.real = docs, emd or {}, set(broken), real
        self.pages, self.downloads, self.filters = [], [], None
        self.opened = self.closed = 0

    def __call__(self):  # GemJobs calls its client_factory
        return self

    def __enter__(self):
        self.opened += 1
        return self

    def __exit__(self, *exc):
        self.closed += 1

    def page(self, n, **filters):
        self.pages.append(n)
        self.filters = filters
        return len(self.docs), self.docs[(n - 1) * 10:n * 10]

    def download(self, bid_id, dest):
        if bid_id in self.broken:
            raise gf.GemError("no PDF")
        self.downloads.append(bid_id)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(REAL_PDF.read_bytes() if self.real else b"%PDF-1.4 fake " + str(bid_id).encode())
        return Path(dest)

    def parse(self, path):
        bid_id = int(Path(path).read_bytes().split()[-1])
        return {"fields": {"emd_amount": self.emd.get(bid_id), "estimated_value": 500000}}


# ---- one search result -> one row ---------------------------------------------
def test_record_flattens_a_bid():
    r = gf.record(BID)
    assert r["bid_number"] == "GEM/2026/B/8277884" and r["bid_id"] == 10170344
    assert r["title"] == "Modular Workstation furniture and chairs"
    assert r["items"] == "Workstation; Chair"  # repeats dropped
    assert r["end_date"] == "2026-12-07 12:00"  # GeM's Z is really Indian time
    assert r["ministry"] == "Ministry of Power" and r["quantity"] == 44
    assert r["pdf_url"] == "https://bidplus.gem.gov.in/showbidDocument/10170344"
    assert r["file"] == "GEM-2026-B-8277884.pdf" and r["check_bid_id"] == 10170344
    assert r["tender_kind"] == "Open bid" and r["parent_bid_number"] == ""


def test_record_undoes_gems_html_escapes():
    r = gf.record({**BID, "ba_official_details_deptName": ["Department for Promotion of Industry &amp; Internal Trade"],
                   "bd_category_name": ["Tables &amp; Chairs"]})
    assert r["department"] == "Department for Promotion of Industry & Internal Trade" and r["items"] == "Tables & Chairs"


def test_reverse_auction_is_checked_on_its_parent_bid():
    r = gf.record(RA)
    assert r["tender_kind"] == "Reverse auction"
    assert r["pdf_url"].endswith("/showradocumentPdf/10253970")
    assert r["check_bid_id"] == 10100001 and r["file"] == "GEM-2026-B-8200001.pdf"
    assert r["parent_bid_number"] == "GEM/2026/B/8200001"
    assert gf.record({**RA, "b_eval_type": [1]})["pdf_url"].endswith("/list-ra-schedules/10253970")
    assert gf.record({**RA, "b_bid_type": [5]})["pdf_url"].endswith("/showdirectradocumentPdf/10253970")
    orphan = gf.record({k: v for k, v in RA.items() if "parent" not in k})
    assert orphan["file"] == "" and not orphan["check_bid_id"]


def test_payload_matches_what_the_gem_page_sends():
    p = gf.payload(3, keyword="cctv", bid_type="service", high_value=True, end_from="2026-12-20", sort="start_latest")
    assert p["page"] == 3 and p["param"] == {"searchBid": "cctv", "searchType": "fullText"}
    assert p["filter"] == {"bidStatusType": "ongoing_bids", "byType": "service", "highBidValue": "highValue",
                           "byEndDate": {"from": "20-12-2026", "to": ""}, "sort": "Bid-Start-Date-Latest"}


@pytest.mark.parametrize("bad", [{"status": "open"}, {"bid_type": "goods"}, {"sort": "price"}, {"end_to": "31/12/2026"},
                                 {"max_tenders": "lots"}, {"surprise": 1}])
def test_bad_options_are_refused(bad):
    with pytest.raises(gf.GemError):
        gf.clean_options(bad)


def test_options_are_bounded_and_min_emd_turns_pdfs_on():
    o = gf.clean_options({"max_tenders": 10 ** 9, "max_pages": 0, "min_emd": "25000"})
    assert o["max_tenders"] == gf.MAX_TENDERS and o["max_pages"] == 1 and o["min_emd"] == 25000 and o["pdfs"] is True


def test_the_sync_asks_for_every_open_bid():
    o = gf.clean_options({**gem_jobs.SYNC_OPTIONS, "keyword": "chair"})
    assert o["status"] == "ongoing" and not o["end_from"] and not o["end_to"]  # open bids, any dates
    assert o["max_tenders"] * 1 >= 10000 and o["max_pages"] * gf.PAGE_SIZE >= o["max_tenders"]


def test_matches_is_contains_ignoring_case():
    r = gf.record(BID)
    assert gf.matches(r, category="WORKSTATION", ministry="power")
    assert not gf.matches(r, ministry="defence")
    assert gf.matches(r, department="grid")


# ---- a whole search --------------------------------------------------------------
def test_fetch_pages_until_enough_kept(tmp_path):
    docs = [bid(i, ministry="Ministry of Defence" if i % 3 == 0 else "Ministry of Power") for i in range(45)]
    gem = FakeGem(docs)
    res = gf.fetch({"ministry": "defence", "max_tenders": 6, "keyword": "chair"}, client=gem)
    assert [r["bid_number"] for r in res["results"]] == [f"GEM/2026/B/{9000 + i}" for i in (0, 3, 6, 9, 12, 15)]
    assert gem.pages == [1, 2] and res["scanned"] == 16 and res["total_on_gem"] == 45
    assert gem.filters["keyword"] == "chair" and gem.downloads == []


def test_fetch_stops_at_the_end_of_the_list(tmp_path):
    gem = FakeGem([bid(i) for i in range(23)])
    res = gf.fetch({"max_tenders": 100}, client=gem)
    assert len(res["results"]) == 23 and gem.pages == [1, 2, 3]


def test_fetch_reads_pdfs_and_applies_min_emd(tmp_path):
    docs = [bid(i) for i in range(6)]
    gem = FakeGem(docs, emd={1000: 50000, 1001: 5000, 1003: 30000}, broken={1004})
    res = gf.fetch({"min_emd": 20000}, tmp_path, client=gem, parse_fn=gem.parse, workers=0)
    assert [r["bid_id"] for r in res["results"]] == [1000, 1003]
    assert res["results"][0]["emd_amount"] == 50000 and res["results"][0]["estimated_value"] == 500000
    assert (tmp_path / "GEM-2026-B-9000.pdf").is_file()
    assert len(res["errors"]) == 1 and "GEM/2026/B/9004" in res["errors"][0]


def test_fetch_reuses_a_fresh_pdf(tmp_path):
    gem = FakeGem([bid(0)])
    (tmp_path / "GEM-2026-B-9000.pdf").write_bytes(b"%PDF-1.4 fake 1000")
    gf.fetch({"pdfs": True}, tmp_path, client=gem, parse_fn=gem.parse, workers=0)
    assert gem.downloads == []


def test_fetch_keeps_an_old_pdf_when_asked(tmp_path):
    import os
    gem = FakeGem([bid(0)])
    old = tmp_path / "GEM-2026-B-9000.pdf"
    old.write_bytes(b"%PDF-1.4 fake 1000")
    os.utime(old, (time.time() - 30 * 86400,) * 2)
    gf.fetch({"pdfs": True}, tmp_path, client=gem, parse_fn=gem.parse, workers=0, reuse_hours=None)
    assert gem.downloads == []
    gf.fetch({"pdfs": True}, tmp_path, client=gem, parse_fn=gem.parse, workers=0)
    assert gem.downloads == [1000]  # a normal search fetches a month-old PDF again


def test_fetch_can_start_on_a_later_page():
    gem = FakeGem([bid(i) for i in range(35)])
    res = gf.fetch({"max_tenders": 100}, client=gem, first_page=3)
    assert gem.pages == [3, 4] and len(res["results"]) == 15 and res["scanned"] == 35


def test_fetch_can_be_stopped():
    gem = FakeGem([bid(i) for i in range(50)])
    calls = []
    res = gf.fetch({"max_tenders": 100}, client=gem, stop=lambda: len(calls) >= 3, progress=calls.append)
    assert gem.pages == [1] and len(res["results"]) == 3


def test_csv_has_the_columns(tmp_path):
    gf.write_csv([gf.record(BID)], tmp_path / "x.csv")
    head = (tmp_path / "x.csv").read_text().splitlines()[0].split(",")
    assert head[:3] == ["bid_number", "title", "items"] and "emd_amount" in head


def test_rows_arrive_before_their_pdf_is_read(tmp_path):
    gem = FakeGem([bid(i) for i in range(3)], emd={1000: 7000})
    seen = []
    gf.fetch({"pdfs": True}, tmp_path, client=gem, parse_fn=gem.parse, workers=0,
             progress=lambda d: seen.append([(r["bid_id"], r.get("reading", False)) for r in d["results"]]))
    assert [(1000, True)] in seen  # shown while still being read
    assert seen[-1] == [(1000, False), (1001, False), (1002, False)]


def test_a_pdf_already_read_is_not_read_again(tmp_path):
    gem = FakeGem([bid(0), bid(1)])
    kept, asked = {}, []

    def cached(path):
        asked.append(Path(path).name)
        return {"fields": {"emd_amount": 99}} if Path(path).name == "GEM-2026-B-9000.pdf" else None
    res = gf.fetch({"pdfs": True}, tmp_path, client=gem, parse_fn=gem.parse, workers=0, cached=cached,
                   on_parsed=lambda p, d: kept.setdefault(Path(p).name, d))
    assert res["results"][0]["emd_amount"] == 99 and list(kept) == ["GEM-2026-B-9001.pdf"]
    assert res["new_files"] == ["GEM-2026-B-9000.pdf", "GEM-2026-B-9001.pdf"]


def test_pdfs_are_read_in_parallel_processes(tmp_path):
    gem = FakeGem([bid(i) for i in range(4)], real=True)
    kept = []
    res = gf.fetch({"pdfs": True}, tmp_path, client=gem, workers=2, on_parsed=lambda p, d: kept.append(d))
    assert len(res["results"]) == 4 and len(kept) == 4 and not res["errors"]
    assert all(r.get("estimated_value") or r.get("emd_amount") is not None or "reading" not in r for r in res["results"])
    assert all(d["bid_no"].startswith("GEM/") for d in kept)


# ---- runs in the app -------------------------------------------------------------
def wait(jobs, run_id, owner, states=("done", "stopped", "failed")):
    for _ in range(500):
        run = jobs.get(run_id, owner)
        if run["state"] in states:
            return run
        time.sleep(0.01)
    raise AssertionError(f"run stuck in {run['state']}")


def jobs_for(tmp_path, gem, **kw):
    return gem_jobs.GemJobs(tmp_path / "runs", tmp_path / "pdfs", client_factory=gem, parse_fn=gem.parse, workers=0, **kw)


def test_a_run_keeps_one_chrome_between_searches(tmp_path):
    gem = FakeGem([bid(i) for i in range(5)])
    jobs = jobs_for(tmp_path, gem)
    a = jobs.start({"keyword": "chair"}, "a@x.in")
    assert wait(jobs, a["id"], "a@x.in")["found"] == 5
    b = jobs.start({"keyword": "table", "pdfs": True}, "a@x.in")
    done = wait(jobs, b["id"], "a@x.in")
    assert done["found"] == 5 and done["new"] == 5 and gem.opened == 1
    assert "GEM/2026/B/9000" in jobs.csv_text(done)
    assert [r["id"] for r in jobs.recent("a@x.in")] == [b["id"], a["id"]] and jobs.recent("b@x.in") == []
    with pytest.raises(KeyError):
        jobs.get(a["id"], "b@x.in")
    assert gem_jobs.csv_name(done).startswith("gem-bids-table-")


def test_one_search_at_a_time_per_person(tmp_path, monkeypatch):
    gate = threading.Event()
    real = gf.fetch
    monkeypatch.setattr(gf, "fetch", lambda *a, **k: (gate.wait(5), real(*a, **k))[1])
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]))
    run = jobs.start({}, "a@x.in")
    with pytest.raises(gem_jobs.Busy):
        jobs.start({}, "a@x.in")
    other = jobs.start({}, "b@x.in")  # someone else just waits in line
    assert other["state"] == "queued" and other["ahead"] == 1
    gate.set()
    wait(jobs, run["id"], "a@x.in")
    wait(jobs, other["id"], "b@x.in")


def test_people_go_before_the_sync_and_the_sync_steps_aside(tmp_path, monkeypatch):
    order, gate = [], threading.Event()
    real = gf.fetch

    def tracked(opts, *a, **k):
        order.append(opts.get("keyword"))
        if opts.get("keyword") == "printer" and order.count("printer") == 1:
            gate.wait(5)  # the first sync search is still going when a person asks
            assert k["stop"]()  # ... so it is told to stop
            return {"results": [], "errors": [], "scanned": 0, "total_on_gem": 0, "new_files": []}
        return real(opts, *a, **k)
    monkeypatch.setattr(gf, "fetch", tracked)
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]))
    assert jobs.sync_now(["printer", "toner"]) == ["printer", "toner"]
    assert jobs.sync_now(["printer"]) == []  # already waiting
    for _ in range(200):
        if order:
            break
        time.sleep(0.01)
    run = jobs.start({"keyword": "person"}, "a@x.in")
    gate.set()
    wait(jobs, run["id"], "a@x.in")
    for _ in range(300):
        if not jobs.sync["running"]:
            break
        time.sleep(0.01)
    assert order == ["printer", "person", "toner", "printer"]
    assert jobs.sync["last_finished"] and not jobs.sync["running"]


def wait_sync(jobs):
    for _ in range(500):
        if jobs.sync.get("last_finished") and not jobs.sync["running"]:
            return jobs.sync
        time.sleep(0.01)
    raise AssertionError("sync stuck")


def test_the_sync_pulls_every_bid_gem_lists(tmp_path):
    gem = FakeGem([bid(i) for i in range(73)])
    jobs = jobs_for(tmp_path, gem)
    jobs.sync_now(["chair"])
    s = wait_sync(jobs)
    assert len(gem.downloads) == 73 and gem.pages == list(range(1, 9))
    assert s["added_last"] == 73 and s["now"] is None and len(jobs.listing) == 73
    jobs.sync_now(["chair"])  # the next round reads the list again but keeps the PDFs it has
    jobs.sync["last_finished"] = None
    wait_sync(jobs)
    assert len(gem.downloads) == 73


def test_a_sync_that_steps_aside_carries_on_from_its_page(tmp_path, monkeypatch):
    starts, gate = [], threading.Event()
    real = gf.fetch

    def tracked(opts, *a, **k):
        if opts.get("keyword") == "chair":
            starts.append(k.get("first_page"))
            if len(starts) == 1:
                gate.wait(5)
                assert k["stop"]()
                k["progress"]({"page": 5, "scanned": 50, "found": 0, "total_on_gem": 90, "results": []})
                return {"results": [], "errors": [], "scanned": 50, "total_on_gem": 90, "new_files": []}
        return real(opts, *a, **k)
    monkeypatch.setattr(gf, "fetch", tracked)
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]))
    jobs.sync_now(["chair"])
    for _ in range(200):
        if starts:
            break
        time.sleep(0.01)
    run = jobs.start({"keyword": "person"}, "a@x.in")
    gate.set()
    wait(jobs, run["id"], "a@x.in")
    wait_sync(jobs)
    assert starts == [1, 4]


def test_a_sync_gem_breaks_off_is_tried_again_from_its_page(tmp_path, monkeypatch):
    monkeypatch.setattr(gem_jobs, "SYNC_RETRY_WAIT", 0.05)
    starts, real = [], gf.fetch

    def flaky(opts, *a, **k):
        starts.append(k.get("first_page"))
        if len(starts) == 1:
            k["progress"]({"page": 3, "scanned": 30, "found": 0, "total_on_gem": 25, "results": []})
            raise gf.GemError("ERR_HTTP_RESPONSE_CODE_FAILURE")
        return real(opts, *a, **k)
    monkeypatch.setattr(gf, "fetch", flaky)
    gem = FakeGem([bid(i) for i in range(25)])
    jobs = jobs_for(tmp_path, gem)
    jobs.sync_now(["chair"])
    s = wait_sync(jobs)
    assert starts == [1, 2] and s["errors"] == [] and gem.pages == [2, 3]


def test_a_sync_that_keeps_failing_gives_up_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(gem_jobs, "SYNC_RETRY_WAIT", 0.01)
    calls = []

    def broken(opts, *a, **k):
        calls.append(1)
        raise gf.GemError("down")
    monkeypatch.setattr(gf, "fetch", broken)
    jobs = jobs_for(tmp_path, FakeGem([]))
    jobs.sync_now(["chair"])
    s = wait_sync(jobs)
    assert len(calls) == gem_jobs.SYNC_RETRIES + 1 and s["errors"] == ["chair: down"]


def test_a_firms_new_words_go_before_the_routine_sync(tmp_path, monkeypatch):
    order, gate, real = [], threading.Event(), gf.fetch

    def tracked(opts, *a, **k):
        w = opts.get("keyword")
        order.append(w)
        if w == "printer" and order.count("printer") == 1:
            gate.wait(5)
            assert k["stop"]()  # the routine word steps aside for the new one
            return {"results": [], "errors": [], "scanned": 0, "total_on_gem": 0, "new_files": []}
        if w in ("almirah", "sofa"):
            assert not k["stop"]()  # a new word never steps aside for another new word
        return real(opts, *a, **k)
    monkeypatch.setattr(gf, "fetch", tracked)
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]))
    jobs.sync_now(["printer", "toner", "sofa"])
    for _ in range(200):
        if order:
            break
        time.sleep(0.01)
    assert jobs.sync_now(["almirah", "sofa"], fresh=True) == ["almirah"]  # sofa was waiting: it moves up
    gate.set()
    wait_sync(jobs)
    assert order == ["printer", "sofa", "almirah", "toner", "printer"]


def test_the_sync_fetches_only_the_bids_a_firm_could_want(tmp_path):
    gem = FakeGem([bid(i) for i in range(25)])
    jobs = jobs_for(tmp_path, gem, wanted=lambda word: (lambda row: row["bid_id"] % 2 == 0))
    jobs.sync_now(["chair"])
    wait_sync(jobs)
    assert gem.pages == [1, 2, 3] and sorted(gem.downloads) == list(range(1000, 1025, 2))


def test_firm_words_use_the_products_too():
    prof = {"sells": "Office chair, CCTV", "products": [{"name": "Steel almirah"}, {"name": "office chair"}, "junk", {}]}
    assert gem_jobs.firm_words(prof) == ["office chair", "cctv", "steel almirah"]
    assert gem_jobs.firm_words(None) == [] and gem_jobs.firm_words({"products": [{"name": "Toner"}]}) == ["toner"]


def test_single_pdf_goes_through_the_same_chrome(tmp_path):
    gem = FakeGem([bid(1)])
    jobs = jobs_for(tmp_path, gem)
    run = jobs.start({"keyword": "chair"}, "a@x.in")  # listed without PDFs
    assert wait(jobs, run["id"], "a@x.in")["found"] == 1 and gem.downloads == []
    assert jobs.fetch_pdf("1001", "GEM/2026/B/9001", "a@x.in") == "GEM-2026-B-9001.pdf"
    assert (tmp_path / "pdfs" / "GEM-2026-B-9001.pdf").is_file() and gem.downloads == [1001]
    assert jobs.fetch_pdf("1001", "GEM/2026/B/9001", "a@x.in") == "GEM-2026-B-9001.pdf" and gem.downloads == [1001]


def test_single_pdf_is_only_for_a_bid_gem_listed_to_that_person(tmp_path):
    """The file name comes from the number and the PDF from the id, in a folder every firm reads:
    a made-up pair would put one bid's PDF under another bid's name."""
    gem = FakeGem([bid(1), bid(2)])
    jobs = jobs_for(tmp_path, gem)
    run = jobs.start({"keyword": "chair"}, "a@x.in")
    wait(jobs, run["id"], "a@x.in")
    for bid_id, number, owner in (("1001", "GEM/2026/B/9002", "a@x.in"),   # bid 1's PDF under bid 2's name
                                  ("1001", "GEM/2026/B/7777", "a@x.in"),   # a number GeM never listed
                                  ("1001", "GEM/2026/B/9001", "b@x.in")):  # a right pair, someone else's search
        with pytest.raises(gf.GemError):
            jobs.fetch_pdf(bid_id, number, owner)
    assert gem.downloads == [] and not list((tmp_path / "pdfs").glob("*.pdf"))


def test_a_persons_search_is_capped(tmp_path):
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]))
    run = jobs.start({"keyword": "chair", "max_tenders": 10000, "max_pages": 1000}, "a@x.in")
    assert run["options"]["max_tenders"] == gem_jobs.USER_MAX_TENDERS == 1000
    assert run["options"]["max_pages"] == gem_jobs.USER_MAX_PAGES == 500
    wait(jobs, run["id"], "a@x.in")


def test_a_finished_search_is_handed_on_and_kept_files_outlive_closing(tmp_path):
    seen = []
    gem = FakeGem([bid(1)])
    jobs = jobs_for(tmp_path, gem, on_done=seen.append, keep=lambda: {"mine.pdf"})
    run = jobs.start({"keyword": "GEM/2026/B/9001", "pdfs": True, "max_tenders": 1}, "a@x.in")
    done = wait(jobs, run["id"], "a@x.in")
    for _ in range(200):
        if seen:
            break
        time.sleep(0.01)
    assert [r["id"] for r in seen] == [done["id"]] and seen[0]["results"][0]["file"] == "GEM-2026-B-9001.pdf"
    pdfs = tmp_path / "pdfs"
    for name in ("mine.pdf", "other.pdf"):
        (pdfs / name).write_bytes(b"%PDF-")
        jobs.listing[name] = {"end": "2020-01-01T10:00:00"}
    jobs.cached = lambda p: {}
    assert jobs.drop_closed() == 1 and (pdfs / "mine.pdf").is_file() and not (pdfs / "other.pdf").exists()


def test_a_failing_on_done_does_not_break_the_search(tmp_path):
    def boom(run):
        raise RuntimeError("no")
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]), on_done=boom)
    run = jobs.start({"keyword": "chair"}, "a@x.in")
    assert wait(jobs, run["id"], "a@x.in")["state"] == "done"


def test_a_broken_session_is_opened_again(tmp_path):
    gem = FakeGem([bid(1)])
    calls = {"n": 0}
    real_page = gem.page

    def flaky(n, **f):
        calls["n"] += 1
        if calls["n"] == 1:
            raise gf.GemError("GeM did not return bid data")
        return real_page(n, **f)
    gem.page = flaky
    jobs = jobs_for(tmp_path, gem)
    bad = jobs.start({}, "a@x.in")
    assert wait(jobs, bad["id"], "a@x.in")["state"] == "failed"
    good = jobs.start({}, "a@x.in")
    assert wait(jobs, good["id"], "a@x.in")["found"] == 1 and gem.opened == 2


def test_a_run_cut_by_a_restart_is_marked_stopped(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "r1.json").write_text(json.dumps({"id": "r1", "owner": "a@x.in", "state": "running", "started": "2026-12-06T10:00:00",
                                              "options": {}, "results": [{"bid_number": "x", "reading": True}], "found": 0}))
    jobs = gem_jobs.GemJobs(runs, tmp_path / "pdfs")
    run = jobs.get("r1", "a@x.in")
    assert run["state"] == "stopped" and "reading" not in run["results"][0] and jobs.running() is None


def test_bad_options_never_start_a_run(tmp_path):
    jobs = gem_jobs.GemJobs(tmp_path / "runs", tmp_path / "pdfs")
    with pytest.raises(gf.GemError):
        jobs.start({"status": "nonsense"}, "a@x.in")
    assert jobs.running() is None


def test_single_pdf_fetch_refuses_anything_but_a_gem_bid(tmp_path):
    jobs = gem_jobs.GemJobs(tmp_path / "runs", tmp_path / "pdfs")
    for bid_id, number in (("12; rm", "GEM/2026/B/1"), ("12", "../../etc/passwd"), ("12", "GEM/2026/B/1/../x")):
        with pytest.raises(gf.GemError):
            jobs.fetch_pdf(bid_id, number, "a@x.in")


def test_sell_words():
    assert gem_jobs.sell_words("Office Chair,  steel almirah;CCTV\nchair, office chair, x") == ["office chair", "steel almirah", "cctv", "chair"]
    assert len(gem_jobs.sell_words(",".join(f"item {i}" for i in range(gem_jobs.MAX_WORDS + 5)))) == gem_jobs.MAX_WORDS
    assert gem_jobs.sell_words(None) == []
    # a firm that typed "stationary" is searched on GeM for stationery; a "stationary engine" stays as typed
    assert gem_jobs.sell_words("stationary, pen, Stationary Items, stationary engine") == [
        "stationery", "pen", "stationery items", "stationary engine"]


def test_the_listing_keeps_the_current_closing_date(tmp_path):
    gem = FakeGem([bid(0)])
    jobs = jobs_for(tmp_path, gem)
    run = jobs.start({"pdfs": True}, "a@x.in")
    wait(jobs, run["id"], "a@x.in")
    assert jobs.listing["GEM-2026-B-9000.pdf"] == {"no": "GEM/2026/B/9000", "end": "2026-12-07T12:00:00",
                                                    "dept": "POWER GRID Corporation OF INDIA Limited", "min": "Ministry of Power"}
    again = gem_jobs.GemJobs(tmp_path / "runs", tmp_path / "pdfs")  # kept across a restart
    assert "GEM-2026-B-9000.pdf" in again.listing


def test_closed_bids_are_dropped_from_the_folder(tmp_path):
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()
    for name in ("old.pdf", "open.pdf", "unknown.pdf"):
        (pdfs / name).write_bytes(b"%PDF-")
    ends = {"old.pdf": "2020-01-01T10:00:00", "open.pdf": "2020-01-01T10:00:00"}  # the PDF dates
    jobs = gem_jobs.GemJobs(tmp_path / "runs", pdfs, cached=lambda p: {"fields": {"end_date": ends.get(Path(p).name)}})
    jobs.listing["open.pdf"] = {"end": "2099-01-01T10:00:00"}  # extended on GeM: kept
    assert jobs.drop_closed() == 1 and sorted(p.name for p in pdfs.iterdir()) == ["open.pdf", "unknown.pdf"]


# ---- the real site, only when asked -------------------------------------------------
@pytest.mark.skipif(os.environ.get("GEM_LIVE") != "1", reason="set GEM_LIVE=1 to search the real GeM site")
def test_live_search():
    res = gf.fetch({"keyword": "chair", "max_tenders": 3})
    assert res["total_on_gem"] and len(res["results"]) == 3
    assert all(r["bid_number"].startswith("GEM/") for r in res["results"])


# ---- GeM's own answers ---------------------------------------------------------------
class _Reply:
    def __init__(self, status, text):
        self.status, self._text = status, text

    def text(self):
        return self._text


def _client_answering(*replies):
    """A GemClient that never opens Chrome: its web requests give these replies in turn."""
    client = gf.GemClient.__new__(gf.GemClient)
    client.timeout, client.opened, left = 1000, 0, list(replies)
    client._wait = lambda: None
    client._token = lambda: "t"
    client._open = lambda: setattr(client, "opened", client.opened + 1)
    post = lambda *a, **k: left.pop(0)
    client.web = type("Web", (), {"request": type("Req", (), {"post": staticmethod(post)})()})()
    return client


def test_no_data_found_is_an_empty_answer_not_a_failure():
    """GeM answers a search with no bids (a closed or mistyped bid number) with HTTP 404 and this body."""
    client = _client_answering(_Reply(404, '{"status":0,"code":404,"message":"No data found"}'))
    assert client.page(1, keyword="GEM/2026/B/1000001") == (0, [])
    assert client.opened == 0  # and it does not load the list again for it


def test_a_broken_answer_is_still_a_failure():
    client = _client_answering(_Reply(404, "<html>Not Found</html>"), _Reply(503, "busy"))
    with pytest.raises(gf.GemError):
        client.page(1, keyword="chair")
    assert client.opened == 1
    good = _client_answering(_Reply(200, '{"response": {"response": {"numFound": 2, "docs": [{"a": 1}]}}}'))
    assert good.page(1) == (2, [{"a": 1}])


def test_a_stopped_search_never_blocks_the_next_one(tmp_path):
    """Closing a look-up and trying again at once: the stopped one may still be in line or mid-request."""
    gate = threading.Event()

    class SlowGem(FakeGem):
        def page(self, n, **filters):
            gate.wait(5)
            return super().page(n, **filters)

    gem = SlowGem([bid(1)])
    jobs = jobs_for(tmp_path, gem)
    other = jobs.start({"keyword": "chair"}, "b@x.in")            # holds the one worker
    mine = jobs.start({"keyword": "GEM/2026/B/9001"}, "a@x.in")   # waits in line
    with pytest.raises(gem_jobs.Busy):
        jobs.start({"keyword": "table"}, "a@x.in")
    assert jobs.stop(mine["id"], "a@x.in")["state"] == "stopped"  # out of the line at once
    again = jobs.start({"keyword": "GEM/2026/B/9001"}, "a@x.in")
    jobs.stop(other["id"], "b@x.in")                              # running: told to stop, still winding up
    assert jobs.get(other["id"], "b@x.in")["state"] in ("running", "queued")
    after = jobs.start({"keyword": "table"}, "b@x.in")            # and b can already ask again
    gate.set()
    assert wait(jobs, other["id"], "b@x.in")["state"] == "stopped"
    assert wait(jobs, again["id"], "a@x.in")["state"] == "done" and wait(jobs, after["id"], "b@x.in")["state"] == "done"
    assert jobs.get(mine["id"], "a@x.in")["state"] == "stopped"


def test_search_records_are_kept_for_each_person(tmp_path, monkeypatch):
    monkeypatch.setattr(gem_jobs, "KEEP_RUNS", 3)
    jobs = jobs_for(tmp_path, FakeGem([bid(1)]))
    first = jobs.start({"keyword": "chair"}, "a@x.in")
    wait(jobs, first["id"], "a@x.in")
    for i in range(6):  # a busy other account must not clear a's record
        wait(jobs, jobs.start({"keyword": f"w{i}"}, "b@x.in")["id"], "b@x.in")
    time.sleep(0.05)
    assert jobs.get(first["id"], "a@x.in")["found"] == 1
    assert jobs.fetch_pdf("1001", "GEM/2026/B/9001", "a@x.in") == "GEM-2026-B-9001.pdf"
    assert len(jobs.recent("b@x.in", n=10)) == 3 and len(list((tmp_path / "runs").glob("2*.json"))) == 4


def test_errors_shown_to_people_hold_no_folder_paths(tmp_path, capsys):
    shown = gf._why(RuntimeError("Failed to open file '/Users/someone/app/data/x.pdf' as type pdf."), "could not read the PDF")
    assert shown == "could not read the PDF" and "/Users/someone" in capsys.readouterr().err  # the log keeps the reason
    assert gf._why(gf.GemError("GeM did not send a PDF for bid id 7 (HTTP 500)."), "x") == "GeM did not send a PDF for bid id 7 (HTTP 500)."

    class NoChrome(FakeGem):
        def __enter__(self):
            raise RuntimeError("Executable doesn't exist at /Users/someone/Library/Caches/ms-playwright/chrome")

    jobs = jobs_for(tmp_path, NoChrome([bid(1)]))
    run = wait(jobs, jobs.start({"keyword": "chair"}, "a@x.in")["id"], "a@x.in")
    assert run["state"] == "failed" and "/Users" not in run["message"] and "Try again in a minute" in run["message"]
