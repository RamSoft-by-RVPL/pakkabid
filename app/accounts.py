"""Accounts for the web app: sign up, log in, a company profile and a list of bid packs per account.

Stdlib only. Kept in one JSON file (app/accounts.json, not in git). Passwords are stored as salted
PBKDF2-SHA256 hashes; a session is a random token sent as an HttpOnly cookie, and only its SHA-256 is
kept on disk, so the file alone cannot be used to log in.
"""
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import threading
import time
from datetime import datetime

ROUNDS = 200_000
SESSION_DAYS = 30
COOKIE = "tba_session"
MAX_PACKS = 100
TRIES = 8  # wrong passwords for one email within TRY_WINDOW seconds before it has to wait
TRY_WINDOW = 600

DEMO_EMAIL = "demo@tenderbid.local"
DEMO_PASSWORD = "demo1234"
DEMO_NAME = "Demo user"
DEMO_BUYER_EMAIL = "buyer-demo@tenderbid.local"
DEMO_BUYER_NAME = "Demo buyer"
DEMO_BUYER_ORG = "Demo Purchase Office (fictional)"
# What the demo firm sells, so its tenders come from its products like any other account's.
DEMO_SELLS = "desktop computers, laptops, printer cartridges, LED lights, office chairs"
# Two kinds of account: a firm that bids on tenders, and a buyer who screens the vendors on its own tenders.
ROLES = ("bidder", "buyer")
# Details for the signed declarations of the demo firm. The firm is fictional, so are these.
DEMO_DETAILS = {
    "address": "Unit 1, Example Industrial Estate, Mumbai 400000 (example address)",
    "place": "Mumbai",
    "gstin": "27AAAAA0000A1Z5",
    "pan": "AAAAA0000A",
    "signatory_name": "A. Example",
    "signatory_designation": "Proprietor",
}

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,}$|^[^@\s]{1,64}@[a-z0-9-]{1,63}\.local$", re.I)


class AccountError(ValueError):
    """A request the account store refuses. status is the HTTP status to answer with."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _hash(password, salt, rounds=ROUNDS):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), rounds).hex()


def _token_key(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _now():
    return datetime.now().isoformat(timespec="seconds")


class Accounts:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.lock = threading.RLock()
        self._data = None
        self._wrong = {}  # email -> times of recent wrong passwords (kept in memory only)

    # ---- storage ----------------------------------------------------------
    @property
    def data(self):
        if self._data is None:
            try:
                self._data = json.loads(self.path.read_text())
            except (OSError, ValueError):
                self._data = {}
            self._data.setdefault("users", {})
            self._data.setdefault("sessions", {})
        return self._data

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    # ---- accounts ---------------------------------------------------------
    @staticmethod
    def public(user):
        return {"id": user["id"], "name": user["name"], "email": user["email"], "created": user["created"],
                "onboarded": bool(user.get("onboarded")), "company": (user.get("profile") or {}).get("name"),
                "role": user.get("role") if user.get("role") in ROLES else "bidder"}

    def set_role(self, user, role):
        if role not in ROLES:
            raise AccountError("The account type is either bidder or buyer")
        with self.lock:
            user["role"] = role
            self.save()

    def _new_session(self, email):
        token = secrets.token_urlsafe(32)
        now = time.time()
        sessions = self.data["sessions"]
        # forget expired sessions while we are here
        for k in [k for k, s in sessions.items() if s.get("expires", 0) < now]:
            del sessions[k]
        sessions[_token_key(token)] = {"email": email, "created": now, "expires": now + SESSION_DAYS * 86400}
        return token

    def signup(self, name, email, password, role="bidder"):
        name = name.strip() if isinstance(name, str) else ""
        email = email.strip().lower() if isinstance(email, str) else ""
        password = password if isinstance(password, str) else ""
        if not name:
            raise AccountError("Please give your name")
        if len(name) > 80:
            raise AccountError("The name is longer than 80 characters")
        if not EMAIL.match(email) or len(email) > 254:
            raise AccountError("That does not look like an email address")
        if len(password) < 8:
            raise AccountError("The password needs at least 8 characters")
        if len(password) > 200:
            raise AccountError("The password is longer than 200 characters")
        role = role if role in ROLES else "bidder"
        salt = secrets.token_hex(16)
        digest = _hash(password, salt)
        with self.lock:
            if email in self.data["users"]:
                raise AccountError("An account with this email already exists. Log in instead.", 409)
            user = {"id": secrets.token_hex(8), "name": name, "email": email, "salt": salt, "hash": digest,
                    "rounds": ROUNDS, "created": _now(), "onboarded": False, "profile": None, "packs": [], "role": role}
            self.data["users"][email] = user
            token = self._new_session(email)
            self.save()
            return user, token

    def login(self, email, password):
        email = email.strip().lower() if isinstance(email, str) else ""
        password = password if isinstance(password, str) else ""
        now = time.time()
        with self.lock:
            user = self.data["users"].get(email)
            recent = [t for t in self._wrong.get(email, []) if now - t < TRY_WINDOW]
        if email in (DEMO_EMAIL, DEMO_BUYER_EMAIL):
            recent = []  # the demo password is public: a wrong try must not lock the "Try the demo" button for everyone
        if len(recent) >= TRIES:  # the same answer for an email that has no account, so it says nothing
            raise AccountError("Too many wrong tries for this email. Wait 10 minutes and try again.", 429)
        if not user:
            _hash(password or "", "00" * 16)  # same work either way, so the answer time says nothing
            self._wrong_try(email, recent, now)
            raise AccountError("The email or the password is wrong", 401)
        digest = _hash(password or "", user["salt"], user.get("rounds", ROUNDS))
        if not hmac.compare_digest(digest, user["hash"]):
            self._wrong_try(email, recent, now)
            raise AccountError("The email or the password is wrong", 401)
        with self.lock:
            self._wrong.pop(email, None)
            token = self._new_session(email)
            self.save()
        return user, token

    def _wrong_try(self, email, recent, now):
        with self.lock:
            if len(self._wrong) > 5000:  # forget emails with no recent wrong try
                self._wrong = {k: v for k, v in self._wrong.items() if v and now - v[-1] < TRY_WINDOW}
            if email not in (DEMO_EMAIL, DEMO_BUYER_EMAIL):
                self._wrong[email] = recent + [now]

    def logout(self, token):
        if not token:
            return
        with self.lock:
            if self.data["sessions"].pop(_token_key(token), None):
                self.save()

    def user_for(self, token):
        if not token:
            return None
        with self.lock:
            s = self.data["sessions"].get(_token_key(token))
            if not s or s.get("expires", 0) < time.time():
                return None
            return self.data["users"].get(s["email"])

    # ---- what an account keeps ------------------------------------------------
    def set_profile(self, user, profile, onboarded=None):
        with self.lock:
            user["profile"] = profile
            if onboarded is not None:
                user["onboarded"] = bool(onboarded)
            self.save()

    def add_pack(self, user, record):
        with self.lock:
            record = {"id": secrets.token_hex(6), "created": _now(), **record}
            user.setdefault("packs", []).insert(0, record)
            del user["packs"][MAX_PACKS:]
            self.save()
            return record

    def add_file(self, user, name):
        """A tender this account brought in itself (an upload, a PDF fetched from GeM)."""
        if not user or not name:
            return
        with self.lock:
            files = user.setdefault("files", [])
            if name not in files:
                files.insert(0, name)
                del files[500:]
                self.save()

    def files(self, user):
        with self.lock:
            return list((user or {}).get("files") or [])

    def packs(self, user):
        with self.lock:
            return list(user.get("packs") or [])

    # ---- the demo account -------------------------------------------------------
    def seed_demo(self, profile):
        """Make sure the two demo accounts (a bidding firm and a buyer) exist, can log in with the known
        password and are onboarded. A profile is set only when there is none, so edits made during a
        session survive a restart. The demo firm gets a "what you sell" line if it has none: its tenders
        come from its products, like every account's."""
        with self.lock:
            user = self._demo(DEMO_EMAIL, DEMO_NAME, "bidder")
            if not user.get("profile"):
                user["profile"] = {**profile, **DEMO_DETAILS}
            if not user["profile"].get("sells"):
                user["profile"]["sells"] = DEMO_SELLS
            buyer = self._demo(DEMO_BUYER_EMAIL, DEMO_BUYER_NAME, "buyer")
            if not buyer.get("profile"):
                buyer["profile"] = {"name": DEMO_BUYER_ORG}
            self.save()
            return user

    def _demo(self, email, name, role):
        user = self.data["users"].get(email)
        if not user:
            salt = secrets.token_hex(16)
            user = {"id": secrets.token_hex(8), "name": name, "email": email, "salt": salt,
                    "hash": _hash(DEMO_PASSWORD, salt), "rounds": ROUNDS, "created": _now(),
                    "onboarded": True, "profile": None, "packs": [], "demo": True, "role": role}
            self.data["users"][email] = user
        elif not hmac.compare_digest(_hash(DEMO_PASSWORD, user["salt"], user.get("rounds", ROUNDS)), user["hash"]):
            user["salt"] = secrets.token_hex(16)
            user["hash"], user["rounds"] = _hash(DEMO_PASSWORD, user["salt"]), ROUNDS
        user["onboarded"] = True
        user["role"] = role  # a demo starts as its own kind of account, even if someone switched it last time
        return user


def token_from(cookie_header):
    """The session token from a Cookie header, or None."""
    from http.cookies import CookieError, SimpleCookie
    if not cookie_header:
        return None
    try:
        c = SimpleCookie(cookie_header)
    except CookieError:
        return None
    m = c.get(COOKIE)
    return m.value if m and m.value else None


def cookie(token, clear=False):
    """The Set-Cookie value for a session token (or one that clears it)."""
    if clear:
        return f"{COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
    return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_DAYS * 86400}"
