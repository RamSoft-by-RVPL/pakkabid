"""Each account's tenders come from what it sells and what it brought in itself; none are kept by default.
Two kinds of account: a firm that bids, and a buyer that screens vendors."""
import http.client
import threading
from http.server import ThreadingHTTPServer

import pytest

from test_accounts import PROFILE, ROOT, Browser  # noqa: F401  (also puts app/ on the path)
from accounts import Accounts  # noqa: E402

POOL = ["GEM-2026-B-8193201.pdf", "GEM-2026-B-8152969.pdf", "GEM-2026-B-8287271.pdf"]  # barcode scanner, syringe destroyer, desktop
UPLOAD = "GEM-2026-B-8165973.pdf"  # operating table


@pytest.fixture
def server(tmp_path, monkeypatch):
    import server as srv
    monkeypatch.setattr(srv, "ACCOUNTS", Accounts(tmp_path / "accounts.json"))
    monkeypatch.setattr(srv, "PACKS", tmp_path / "packs")
    monkeypatch.setattr(srv, "CACHE", tmp_path / "parsed.json")
    monkeypatch.setattr(srv, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(srv.GEM, "sync_now", lambda words, fresh=False: None)  # never reach GeM from a test
    pool = [(n, srv.enrich(n, srv.parsed_for(srv.TENDERS / n))) for n in POOL]
    monkeypatch.setattr(srv, "all_parsed", lambda live=True, closed=False: list(pool))
    srv._portfolio_memo.clear()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()


def account(port, email, role=None, sells=None):
    b = Browser(port)
    body = {"name": "Asha", "email": email, "password": "longenough"}
    if role:
        body["role"] = role
    assert b("POST", "/api/signup", body)[0] == 201
    prof = {k: v for k, v in PROFILE.items() if k not in ("sells", "products")}
    if sells:
        prof["sells"] = sells
    assert b("POST", "/api/profile", {"profile": prof, "onboarded": True})[0] == 200
    return b


def files(b):
    status, p, _ = b("POST", "/api/portfolio", {})
    assert status == 200
    return {r["file"] for r in p["rows"]}


def test_a_new_account_has_no_tenders_until_it_says_what_it_sells(server):
    b = account(server, "new@example.com")
    assert files(b) == set()
    status, body, _ = b("POST", "/api/whatif", {})
    assert status == 422 and "what the firm sells" in body["error"]
    assert b("GET", "/api/screen/tenders")[1]["tenders"] == []


def test_the_tenders_follow_the_products(server):
    scan = account(server, "scan@example.com", sells="barcode scanners")
    assert files(scan) == {"GEM-2026-B-8193201.pdf"}
    pcs = account(server, "pc@example.com", sells="desktop computers, barcode scanner")
    assert files(pcs) == {"GEM-2026-B-8193201.pdf", "GEM-2026-B-8287271.pdf"}


def test_an_upload_belongs_to_the_account_that_made_it(server):
    a = account(server, "a@example.com", sells="barcode scanners")
    other = account(server, "b@example.com", sells="barcode scanners")
    raw = (ROOT / "data" / "tenders" / UPLOAD).read_bytes()
    name = upload(server, a, "mine.pdf", raw)
    assert name.startswith("mine-u") and name.endswith(".pdf")
    assert files(a) == {"GEM-2026-B-8193201.pdf", name}
    assert files(other) == {"GEM-2026-B-8193201.pdf"}
    # the other account cannot open it, its page pictures or its PDF, even knowing the name
    assert a("POST", "/api/tender", {"file": name, "profile": PROFILE})[0] == 200
    assert other("POST", "/api/tender", {"file": name, "profile": PROFILE})[0] == 404
    assert other("POST", "/api/locate", {"file": name, "page": 1})[1] == {"rects": [], "pages": 0}
    for path in (f"/pdf/{name}", f"/page/{name}/1.png"):
        assert get(server, other, path) == 404
        assert get(server, a, path) == 200


def upload(port, b, name, raw):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request("POST", f"/api/upload?name={name}", raw, {"Cookie": b.cookie})
    r = c.getresponse()
    body = r.read()
    assert r.status == 200, body
    import json
    return json.loads(body)["file"]


def get(port, b, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request("GET", path, headers={"Cookie": b.cookie})
    r = c.getresponse()
    r.read()
    return r.status


def test_two_firms_uploading_the_same_file_name_keep_their_own_tender(server):
    a = account(server, "a@example.com")
    b = account(server, "b@example.com")
    ra = (ROOT / "data" / "tenders" / UPLOAD).read_bytes()
    rb = (ROOT / "data" / "tenders" / POOL[2]).read_bytes()
    na, nb = upload(server, a, "tender.pdf", ra), upload(server, b, "tender.pdf", rb)
    assert na != nb
    bid = lambda who, n: who("POST", "/api/tender", {"file": n, "profile": PROFILE})[1]["parsed"]["bid_no"]
    assert bid(a, na) == "GEM/2026/B/8165973"
    assert bid(b, nb) == "GEM/2026/B/8287271"


def test_an_upload_named_like_a_real_bid_does_not_replace_it(server):
    a = account(server, "a@example.com")
    b = account(server, "b@example.com")
    fake = (ROOT / "data" / "tenders" / UPLOAD).read_bytes()
    name = upload(server, a, POOL[0], fake)  # someone else's tender, named as the barcode scanner bid
    assert name != POOL[0]
    for who in (a, b):
        status, t, _ = who("POST", "/api/tender", {"file": POOL[0], "profile": PROFILE})
        assert status == 200 and t["parsed"]["bid_no"] == "GEM/2026/B/8193201"


def test_upload_names_are_safe():
    import server as srv
    u = {"id": "abcdef123"}
    assert srv.upload_name("../../etc/My Tender (1).PDF", u) == "My-Tender-1-uabcdef.pdf"
    assert srv.upload_name("", u) == "tender-uabcdef.pdf"
    assert srv.upload_name("...", u) == "tender-uabcdef.pdf"
    assert srv.upload_name("x" * 300 + ".pdf", u) == "x" * 80 + "-uabcdef.pdf"


def test_two_kinds_of_account(server):
    bidder = account(server, "firm@example.com")
    assert bidder("GET", "/api/me")[1]["user"]["role"] == "bidder"
    buyer = account(server, "office@example.com", role="buyer")
    assert buyer("GET", "/api/me")[1]["user"]["role"] == "buyer"
    status, me, _ = buyer("POST", "/api/role", {"role": "bidder"})
    assert status == 200 and me["user"]["role"] == "bidder"
    assert buyer("POST", "/api/role", {"role": "admin"})[0] == 400
    assert Browser(server)("POST", "/api/role", {"role": "buyer"})[0] == 401


def test_both_demo_accounts_log_in(server):
    import server as srv
    srv.ACCOUNTS.seed_demo(PROFILE)
    for email, role in (("demo@tenderbid.local", "bidder"), ("buyer-demo@tenderbid.local", "buyer")):
        b = Browser(server)
        status, me, _ = b("POST", "/api/login", {"email": email, "password": "demo1234"})
        assert status == 200 and me["user"]["role"] == role
    assert srv.ACCOUNTS.data["users"]["demo@tenderbid.local"]["profile"]["sells"]


def test_the_sync_fetches_the_pdfs_of_bids_for_what_firms_sell(server):
    import server as srv
    account(server, "chairs@example.com", sells="Office chairs, steel almirah")
    account(server, "gym@example.com", sells="Gym equipment")
    want = srv.sync_want("office chairs")
    assert want({"items": "Office Chair", "title": ""})
    assert want({"items": "Steel Almirah; Revolving Chair", "title": ""})  # the firm's other products count too
    assert not want({"items": "Cleaning; Sanitation and Disinfection Service - Outcome Based - Office/Commercial", "title": ""})
    assert not want({"items": "Windows 11 Pro; MS Office Pro Plus 2024", "title": ""})
    gym = srv.sync_want("gym equipment")
    assert gym({"items": "Cable Cross Over; High Lat and Rowing Pulley; Leg Curl and Leg Extension", "title": ""})
    assert not gym({"items": "Manpower Outsourcing Services - Minimum wage - Unskilled", "title": ""})


def test_a_closed_bid_leaves_the_list_unless_the_firm_brought_it(server, monkeypatch):
    import server as srv
    profile = {"sells": "desktop computer, barcode scanner", "products": []}
    mine = {"email": "x@y.in", "files": []}
    names = lambda u: {n for n, _ in srv.account_tenders(u, profile)}  # noqa: E731
    open_now = names(mine)
    assert "GEM-2026-B-8287271.pdf" in open_now
    monkeypatch.setenv("PAKKABID_NOW", "2030-01-01T00:00:00")  # every bid has closed
    assert names(mine) == set()
    assert names({**mine, "files": ["GEM-2026-B-8287271.pdf"]}) == {"GEM-2026-B-8287271.pdf"}  # brought in: kept


def test_two_different_uploads_under_one_name_are_both_kept(server):
    a = account(server, "a@example.com")
    ra = (ROOT / "data" / "tenders" / UPLOAD).read_bytes()
    rb = (ROOT / "data" / "tenders" / POOL[2]).read_bytes()
    # a Hindi file name has no letter the server keeps, so both would be "tender"
    first = upload(server, a, "%E0%A4%A8%E0%A4%BF%E0%A4%B5%E0%A4%BF%E0%A4%A6%E0%A4%BE.pdf", ra)
    second = upload(server, a, "%E0%A4%AC%E0%A5%8B%E0%A4%B2%E0%A5%80.pdf", rb)
    assert first != second and first.startswith("tender-u") and second.startswith("tender-u")
    assert upload(server, a, "tender.pdf", ra) == first  # the same file again: the same name
    bid = lambda n: a("POST", "/api/tender", {"file": n, "profile": PROFILE})[1]["parsed"]["bid_no"]
    assert bid(first) == "GEM/2026/B/8165973" and bid(second) == "GEM/2026/B/8287271"


def test_an_over_long_name_is_not_found_and_shows_no_folder(server):
    a = account(server, "a@example.com")
    for path in ("/pack/" + "a" * 300 + ".pdf", "/pack/" + "a" * 300 + ".docx", "/pdf/" + "a" * 300 + ".pdf"):
        c = http.client.HTTPConnection("127.0.0.1", server, timeout=60)
        c.request("GET", path, headers={"Cookie": a.cookie})
        r = c.getresponse()
        body = r.read().decode()
        assert r.status == 404, path
        assert "/Users" not in body and "tender-bid-agent" not in body and "Errno" not in body


def test_a_bid_looked_up_by_number_stays_on_the_account(server, tmp_path, monkeypatch):
    import server as srv
    a = account(server, "a@example.com")
    live = tmp_path / "gem_live"
    live.mkdir()
    (live / "GEM-2026-B-7000001.pdf").write_bytes(b"%PDF-")
    monkeypatch.setattr(srv, "GEM_LIVE", live)
    found = {"file": "GEM-2026-B-7000001.pdf"}
    done = lambda **kw: {"state": "done", **kw}
    srv.keep_found({"owner": "a@example.com", "state": "stopped", "options": {"keyword": "GEM/2026/B/7000001"}, "results": [found]})
    assert srv.kept_files() == set()  # closed part-way: not kept
    srv.keep_found(done(owner="a@example.com", options={"keyword": "GEM/2026/B/7000001"}, results=[found]))
    user = srv.ACCOUNTS.data["users"]["a@example.com"]
    assert srv.ACCOUNTS.files(user) == ["GEM-2026-B-7000001.pdf"] and srv.kept_files() == {"GEM-2026-B-7000001.pdf"}
    # an ordinary word search is not kept (it can bring a thousand bids), nor a file that never arrived
    srv.keep_found(done(owner="a@example.com", options={"keyword": "chairs"}, results=[{"file": "GEM-2026-B-7000002.pdf"}]))
    srv.keep_found(done(owner="a@example.com", options={"keyword": "GEM/2026/B/7000003"}, results=[{"file": "GEM-2026-B-7000003.pdf"}]))
    srv.keep_found(done(owner="nobody@example.com", options={"keyword": "GEM/2026/B/7000001"}, results=[found]))
    assert srv.ACCOUNTS.files(user) == ["GEM-2026-B-7000001.pdf"]


def test_keeping_a_bid_already_in_the_list(server):
    import server as srv
    a = account(server, "a@example.com", sells="laptops, desktop computers, printers, furniture, chairs")
    mine = sorted(files(a))[0]
    status, got = a("POST", "/api/gem/keep", {"file": mine})[:2]
    assert status == 200 and got == {"file": mine}
    assert srv.ACCOUNTS.files(srv.ACCOUNTS.data["users"]["a@example.com"]) == [mine]
    # only a tender this account can already see: never a way to pin other files
    for name in ("nope.pdf", "../accounts.json", ""):
        assert a("POST", "/api/gem/keep", {"file": name})[0] == 404
    assert srv.ACCOUNTS.files(srv.ACCOUNTS.data["users"]["a@example.com"]) == [mine]
