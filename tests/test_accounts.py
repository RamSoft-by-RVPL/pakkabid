"""Accounts: the store on its own, then login, the profile and bid packs through the real server."""
import http.client
import json
import os
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import accounts  # noqa: E402
from accounts import AccountError, Accounts  # noqa: E402

PROFILE = json.loads((ROOT / "data" / "profiles" / "sample_mse_manufacturer.json").read_text())


@pytest.fixture
def store(tmp_path):
    return Accounts(tmp_path / "accounts.json")


# ---- the store ---------------------------------------------------------------

def test_signup_then_the_token_finds_the_user(store):
    user, token = store.signup("Asha", " Asha@Example.com ", "longenough")
    assert user["email"] == "asha@example.com"
    assert store.user_for(token)["id"] == user["id"]


def test_the_file_holds_neither_the_password_nor_the_token(store):
    _, token = store.signup("Asha", "asha@example.com", "longenough")
    text = store.path.read_text()
    assert "longenough" not in text and token not in text
    assert oct(os.stat(store.path).st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("name, email, password, words", [
    ("", "a@b.co", "longenough", "your name"),
    ("Asha", "not-an-email", "longenough", "email address"),
    ("Asha", "a@b.co", "short", "at least 8"),
])
def test_signup_refuses_bad_details(store, name, email, password, words):
    with pytest.raises(AccountError, match=words) as e:
        store.signup(name, email, password)
    assert e.value.status == 400


def test_one_account_per_email(store):
    store.signup("Asha", "asha@example.com", "longenough")
    with pytest.raises(AccountError) as e:
        store.signup("Other", "ASHA@example.com", "longenough")
    assert e.value.status == 409


def test_login_gives_the_same_answer_for_a_wrong_password_and_an_unknown_email(store):
    store.signup("Asha", "asha@example.com", "longenough")
    messages = []
    for email, pw in (("asha@example.com", "wrongpass"), ("nobody@example.com", "longenough")):
        with pytest.raises(AccountError) as e:
            store.login(email, pw)
        assert e.value.status == 401
        messages.append(str(e.value))
    assert messages[0] == messages[1]
    user, token = store.login("ASHA@example.com", "longenough")
    assert store.user_for(token)["id"] == user["id"]


def test_many_wrong_passwords_make_that_email_wait(store, monkeypatch):
    import accounts
    store.signup("Asha", "asha@example.com", "longenough")
    for email in ("asha@example.com", "nobody@example.com"):
        for _ in range(accounts.TRIES):
            with pytest.raises(AccountError) as e:
                store.login(email, "wrongpass")
            assert e.value.status == 401
        with pytest.raises(AccountError) as e:
            store.login(email, "longenough")  # even the right password waits
        assert e.value.status == 429
    store.signup("Ravi", "ravi@example.com", "longenough")
    store.login("ravi@example.com", "longenough")  # other emails are not held up
    later = __import__("time").time() + accounts.TRY_WINDOW + 1
    monkeypatch.setattr(accounts.time, "time", lambda: later)
    store.login("asha@example.com", "longenough")


def test_wrong_tries_never_lock_the_public_demo(store):
    import accounts
    store.seed_demo({})
    for _ in range(accounts.TRIES + 2):
        with pytest.raises(AccountError) as e:
            store.login(accounts.DEMO_EMAIL, "wrongpass")
        assert e.value.status == 401
    store.login(accounts.DEMO_EMAIL, accounts.DEMO_PASSWORD)


def test_a_right_password_clears_the_wrong_tries(store):
    import accounts
    store.signup("Asha", "asha@example.com", "longenough")
    for _ in range(3):
        for _ in range(accounts.TRIES - 1):
            with pytest.raises(AccountError):
                store.login("asha@example.com", "wrongpass")
        store.login("asha@example.com", "longenough")


def test_logout_and_expiry_end_a_session(store):
    _, token = store.signup("Asha", "asha@example.com", "longenough")
    store.logout(token)
    assert store.user_for(token) is None
    _, token = store.login("asha@example.com", "longenough")
    for s in store.data["sessions"].values():
        s["expires"] = time.time() - 1
    assert store.user_for(token) is None


def test_packs_are_kept_per_account_newest_first_and_capped(store):
    a, _ = store.signup("Asha", "asha@example.com", "longenough")
    b, _ = store.signup("Ravi", "ravi@example.com", "longenough")
    for i in range(accounts.MAX_PACKS + 5):
        store.add_pack(a, {"file": f"t{i}.pdf"})
    assert len(store.packs(a)) == accounts.MAX_PACKS
    assert store.packs(a)[0]["file"] == f"t{accounts.MAX_PACKS + 4}.pdf"
    assert store.packs(b) == []


def test_the_store_survives_a_restart(store):
    user, token = store.signup("Asha", "asha@example.com", "longenough")
    store.set_profile(user, {"name": "Asha Works"}, onboarded=True)
    again = Accounts(store.path)
    assert again.user_for(token)["profile"]["name"] == "Asha Works"
    assert again.user_for(token)["onboarded"] is True


def test_the_demo_account_logs_in_and_keeps_its_edits(store):
    store.seed_demo(PROFILE)
    user, _ = store.login(accounts.DEMO_EMAIL, accounts.DEMO_PASSWORD)
    store.set_profile(user, {**user["profile"], "name": "Edited"})
    store.seed_demo(PROFILE)
    assert store.data["users"][accounts.DEMO_EMAIL]["profile"]["name"] == "Edited"


def test_cookie_is_http_only_and_reads_back(store):
    value = accounts.cookie("abc")
    assert "HttpOnly" in value and "SameSite=Lax" in value
    assert accounts.token_from("x=1; " + value.split(";")[0]) == "abc"
    assert "Max-Age=0" in accounts.cookie("", clear=True)


# ---- through the server ------------------------------------------------------------

@pytest.fixture
def server(tmp_path, monkeypatch):
    import server as srv
    monkeypatch.setattr(srv, "ACCOUNTS", Accounts(tmp_path / "accounts.json"))
    monkeypatch.setattr(srv, "PACKS", tmp_path / "packs")
    # the parse cache stays the test's own: the live app's cache must never be overwritten by a test
    monkeypatch.setattr(srv, "CACHE", tmp_path / "parsed.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()


class Browser:
    """Keeps the session cookie between requests, as a browser does."""
    def __init__(self, port):
        self.port, self.cookie = port, None

    def __call__(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        headers = {"Cookie": self.cookie} if self.cookie else {}
        c.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        raw = r.read()
        set_cookie = r.getheader("Set-Cookie")
        if set_cookie:
            pair = set_cookie.split(";")[0]
            self.cookie = None if pair.endswith("=") else pair
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return r.status, data, r


def test_the_app_and_the_account_routes_need_a_login(server):
    b = Browser(server)
    status, _, r = b("GET", "/app")
    assert status in (302, 303) and r.getheader("Location").startswith("/login")
    for path in ("/api/me", "/api/profile", "/api/packs"):
        assert b("GET", path)[0] == 401, path


def test_signup_login_logout_round_trip(server):
    b = Browser(server)
    status, me, _ = b("POST", "/api/signup", {"name": "Asha", "email": "asha@example.com", "password": "longenough"})
    assert status == 201 and b.cookie
    assert b("GET", "/api/me")[1]["user"]["email"] == "asha@example.com"
    assert b("POST", "/api/logout", {})[0] == 200
    assert b.cookie is None and b("GET", "/api/me")[0] == 401
    assert b("POST", "/api/login", {"email": "asha@example.com", "password": "nope-nope"})[0] == 401
    assert b("POST", "/api/login", {"email": "asha@example.com", "password": "longenough"})[0] == 200
    assert b("GET", "/api/me")[0] == 200


def test_profile_is_saved_per_account(server):
    a, other = Browser(server), Browser(server)
    a("POST", "/api/signup", {"name": "Asha", "email": "asha@example.com", "password": "longenough"})
    other("POST", "/api/signup", {"name": "Ravi", "email": "ravi@example.com", "password": "longenough"})
    assert a("PUT", "/api/profile", {"profile": {"name": " "}})[0] == 400
    assert a("PUT", "/api/profile", {"profile": {**PROFILE, "name": "Asha Works"}, "onboarded": True})[0] == 200
    got = a("GET", "/api/profile")[1]
    assert got["profile"]["name"] == "Asha Works" and got["onboarded"] is True
    assert other("GET", "/api/profile")[1]["profile"] is None


def test_a_bid_pack_is_listed_only_for_the_account_that_made_it(server):
    a, other = Browser(server), Browser(server)
    a("POST", "/api/signup", {"name": "Asha", "email": "asha@example.com", "password": "longenough"})
    other("POST", "/api/signup", {"name": "Ravi", "email": "ravi@example.com", "password": "longenough"})
    a("PUT", "/api/profile", {"profile": PROFILE, "onboarded": True})
    status, pack, _ = a("POST", "/api/pack", {"file": "GEM-2026-B-8229197.pdf"})
    assert status == 200, pack
    packs = a("GET", "/api/packs")[1]["packs"]
    assert len(packs) == 1 and packs[0]["bid_no"] == "GEM/2026/B/8229197" and packs[0]["exists"]
    assert packs[0]["url"] == pack["url"]
    assert other("GET", "/api/packs")[1]["packs"] == []


# ---- found by the multi-account run (2026-12-07)

def test_the_working_routes_need_a_login_too(server):
    b = Browser(server)
    for path in ("/api/upload", "/api/tender", "/api/pack", "/api/portfolio", "/api/whatif", "/api/locate",
                 "/api/screen", "/api/describe"):
        assert b("POST", path, {"file": "GEM-2026-B-8229197.pdf", "text": "x"})[0] == 401, path
    for path in ("/pdf/GEM-2026-B-8229197.pdf", "/page/GEM-2026-B-8229197.pdf/1.png"):
        assert b("GET", path)[0] == 401, path


def test_a_bid_pack_file_is_served_only_to_its_account(server):
    a, other = Browser(server), Browser(server)
    a("POST", "/api/signup", {"name": "Asha", "email": "asha@example.com", "password": "longenough"})
    other("POST", "/api/signup", {"name": "Ravi", "email": "ravi@example.com", "password": "longenough"})
    a("PUT", "/api/profile", {"profile": PROFILE, "onboarded": True})
    url = a("POST", "/api/pack", {"file": "GEM-2026-B-8229197.pdf"})[1]["url"]
    assert a("GET", url)[0] == 200
    assert other("GET", url)[0] == 404
    assert Browser(server)("GET", url)[0] == 401


def test_the_pack_letters_and_word_copy_are_served_only_to_their_account(server):
    a, other = Browser(server), Browser(server)
    a("POST", "/api/signup", {"name": "Asha", "email": "asha@example.com", "password": "longenough"})
    other("POST", "/api/signup", {"name": "Ravi", "email": "ravi@example.com", "password": "longenough"})
    a("PUT", "/api/profile", {"profile": {**PROFILE, "phone": "98200 00000"}, "onboarded": True})
    status, pack, _ = a("POST", "/api/pack", {"file": "GEM-2026-B-8229197.pdf"})
    assert status == 200, pack
    assert pack["letters"][0] == "Submission of bid documents" and len(pack["letters"]) == len(pack["declarations"]) + 1
    assert not any(k.endswith("_path") or k == "path" for k in pack)  # server paths stay on the server
    record = a("GET", "/api/packs")[1]["packs"][0]
    for key, kind in (("letters_url", "application/pdf"), ("docx_url", "wordprocessingml")):
        url = pack[key]
        assert record[key] == url
        status, _, r = a("GET", url)
        assert status == 200 and kind in r.getheader("Content-Type")
        assert other("GET", url)[0] == 404
        assert Browser(server)("GET", url)[0] == 401
    _, _, r = a("GET", pack["docx_url"])
    assert r.getheader("Content-Disposition") == 'attachment; filename="GEM-2026-B-8229197-bid-pack-letters.docx"'


def test_bad_input_is_a_400_not_a_500(server):
    b = Browser(server)
    assert b("POST", "/api/signup", {"name": 5, "email": ["x"], "password": {"a": 1}})[0] == 400
    b("POST", "/api/signup", {"name": "Asha", "email": "asha@example.com", "password": "longenough"})
    b("PUT", "/api/profile", {"profile": PROFILE, "onboarded": True})
    assert b("POST", "/api/tender", {})[0] == 400
    assert b("POST", "/api/locate", {"file": "GEM-2026-B-8229197.pdf", "page": "abc"})[0] == 400
