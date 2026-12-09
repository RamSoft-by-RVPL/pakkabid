"""Runs GeM searches for the app in the background, like Apify runs, plus a scheduled sync.

One worker thread owns one headless Chrome on GeM and keeps it open between searches
(opening it costs a few seconds), closing it after IDLE_CLOSE seconds with nothing to do.
Work waits in one queue: people's searches and single-PDF fetches go first; the sync's
searches go last and step aside (and start again later) when someone is waiting.

The sync searches GeM every SYNC_HOURS for what each firm sells (the company profile's
"What you sell" and its products) and pulls in every open bid GeM lists for it, whatever
its dates, reading each PDF once (a PDF already saved is kept, not fetched again). So All
tenders keeps filling up with nobody pressing a button. A changed "What you sell" is
synced at once. A sync search that steps aside for a person carries on from its page.

A person's run is saved to data/gem_runs/<id>.json as it goes, so its results survive the
server restarting itself. Bid PDFs go to data/gem_live, where the tender list finds them.
"""
import io
import itertools
import json
import re
import secrets
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path

from tender_agent import gem_fetch

KEEP_RUNS = 30  # newest finished runs kept on disk for each person
USER_MAX_TENDERS, USER_MAX_PAGES = 1000, 500  # the most one person's search may ask for; the sync has gem_fetch's own limits
IDLE_CLOSE = 600  # seconds before an unused Chrome is closed
SYNC_HOURS = 3
SYNC_FIRST_DELAY = 90  # seconds after the server starts
# every open bid for the word: newest first, so a search carried on from its page skips none
SYNC_OPTIONS = {"max_tenders": gem_fetch.MAX_TENDERS, "max_pages": gem_fetch.MAX_PAGES, "pdfs": True, "sort": "start_latest"}
MAX_WORDS = 30  # "what you sell" words used per firm
DROP_CLOSED_DAYS = 2  # fetched PDFs of bids closed this long ago are deleted
SYNC_RETRIES = 3  # a sync search GeM broke off is tried again this many times ...
SYNC_RETRY_WAIT = 60  # ... this many seconds later, from the page it reached
USER, PDF, FRESH, SYNC = 0, 0, 0.5, 1  # queue order, lower first: FRESH is a firm's new "what you sell" word


class Busy(Exception):
    pass


def sell_words(text):
    """'Printer, toner; CCTV' -> ['printer', 'toner', 'cctv'] (at most MAX_WORDS, repeats dropped)."""
    out = []
    for w in re.split(r"[,;\n]+", str(text or "")):
        w = re.sub(r"\s+", " ", w).strip().lower()[:60]
        # "stationary" typed for stationery: GeM's search for it brings fixed machines, and misses the stationery bids
        w = re.sub(r"^stationary(?=\s*(?:items?|goods|products?|supplies|materials?|stores?)?$)", "stationery", w)
        if len(w) >= 2 and w not in out:
            out.append(w)
    return out[:MAX_WORDS]


def firm_words(profile):
    """The words a firm's bids are pulled from GeM for: its "What you sell" line, then the
    names of the products on its profile that the line leaves out."""
    profile = profile or {}
    names = [p.get("name") for p in profile.get("products") or [] if isinstance(p, dict)]
    return sell_words(",".join([str(profile.get("sells") or "")] + [str(n) for n in names if n]))


class GemJobs:
    def __init__(self, runs_dir, pdf_dir, cached=None, on_parsed=None, workers=3,
                 client_factory=gem_fetch.GemClient, parse_fn=gem_fetch.parse_file, wanted=None,
                 on_done=None, keep=None):
        self.runs_dir, self.pdf_dir = Path(runs_dir), Path(pdf_dir)
        self.cached, self.on_parsed, self.workers = cached, on_parsed, workers
        self.client_factory, self.parse_fn = client_factory, parse_fn
        # wanted(word) -> want(row) or None: which of GeM's bids for a sync word are for something a firm
        # sells (GeM's word search is loose: "office chairs" also brings cleaning and software bids)
        self.wanted = wanted
        # on_done(run): a person's search has ended. keep() -> names of fetched PDFs that accounts hold as
        # their own; drop_closed leaves those alone.
        self.on_done, self.keep = on_done, keep
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._cv = threading.Condition()
        self._queue = []  # (order, seq, task)
        self._seq = itertools.count()
        self._runs, self._stop = {}, set()
        self._current = None
        self._worker = None
        self.sync = {"every_hours": SYNC_HOURS, "words": [], "last_started": None, "last_finished": None,
                     "next_at": None, "added_last": 0, "added_total": 0, "running": False, "errors": [], "now": None}
        self._sync_file = self.runs_dir / "sync.json"
        # GeM's listing for every fetched PDF, by file name, in the shape of data/bids_index.json:
        # a bid extended after its PDF was made still has the old closing date inside the PDF
        self._listing_file = self.runs_dir / "listing.json"
        try:
            self.listing = json.loads(self._listing_file.read_text())
        except (OSError, ValueError):
            self.listing = {}
        try:
            self.sync.update(json.loads(self._sync_file.read_text()), running=False, now=None)
        except (OSError, ValueError):
            pass
        for f in sorted(self.runs_dir.glob("*.json")):
            if f in (self._sync_file, self._listing_file):
                continue
            try:
                run = json.loads(f.read_text())
            except ValueError:
                continue
            if run.get("state") in ("running", "queued"):  # the server restarted under it
                run.update(state="stopped", message="Stopped when the server restarted. The bids found so far are kept.")
                for r in run.get("results") or []:
                    r.pop("reading", None)
            self._runs[run["id"]] = run

    # ---- reading -------------------------------------------------------------
    def get(self, run_id, owner):
        run = self._runs.get(run_id)
        if not run or run.get("owner") != owner:
            raise KeyError("No such run")
        if run["state"] == "queued":
            run["ahead"] = self._ahead(run_id)
        return run

    def recent(self, owner, n=10):
        mine = [r for r in self._runs.values() if r.get("owner") == owner]
        mine.sort(key=lambda r: (r["started"], r.get("n", 0)), reverse=True)
        return [{k: r.get(k) for k in ("id", "state", "started", "finished", "options", "found", "scanned", "total_on_gem")}
                for r in mine[:n]]

    def files_of(self, owner):
        """Every bid PDF this person's own searches brought in."""
        return {r["file"] for run in list(self._runs.values()) if run.get("owner") == owner
                for r in run.get("results") or [] if r.get("file")}

    def running(self):
        return next((r for r in self._runs.values() if r.get("state") == "running"), None)

    def _ahead(self, run_id):
        with self._cv:
            order = sorted(self._queue, key=lambda q: q[:2])
            for i, (_, _, task) in enumerate(order):
                if task.get("run", {}).get("id") == run_id:
                    return i + (1 if self._current else 0)
        return 0

    @staticmethod
    def csv_text(run):
        buf = io.StringIO()
        gem_fetch.write_csv(run.get("results") or [], buf)
        return buf.getvalue()

    # ---- asking for work -------------------------------------------------------
    def start(self, options, owner):
        opts = gem_fetch.clean_options(options)  # GemError for bad input, before anything is queued
        opts["max_tenders"] = min(opts["max_tenders"], USER_MAX_TENDERS)
        opts["max_pages"] = min(opts["max_pages"], USER_MAX_PAGES)
        # a run already told to stop is only winding up: the next one waits in line behind it
        if any(r.get("owner") == owner and r["state"] in ("queued", "running") and r["id"] not in self._stop
               for r in list(self._runs.values())):
            raise Busy("Your last GeM search is still going. Wait for it, or stop it, before starting another.")
        run = {"id": time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3), "owner": owner, "state": "queued",
               "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "finished": None, "options": opts,
               "page": 0, "scanned": 0, "found": 0, "total_on_gem": None, "results": [], "errors": [],
               "new": 0, "message": "", "n": next(self._seq)}
        self._runs[run["id"]] = run
        self._save(run)
        self._put(USER, {"kind": "run", "run": run})
        run["ahead"] = self._ahead(run["id"])
        return run

    def stop(self, run_id, owner):
        run = self.get(run_id, owner)
        with self._cv:
            waiting = [q for q in self._queue if q[2].get("run") is run]
            if waiting:  # not begun yet: out of the line at once, so the person can search again
                self._queue = [q for q in self._queue if q[2].get("run") is not run]
                run.update(state="stopped", finished=time.strftime("%Y-%m-%dT%H:%M:%S"))
                run.pop("ahead", None)
            elif run["state"] in ("running", "queued"):
                self._stop.add(run_id)
            self._cv.notify_all()
        if waiting:
            self._save(run)
        return run

    def fetch_pdf(self, bid_id, bid_number, owner, timeout=120):
        """Download one bid's PDF (for a row fetched without PDFs). Returns its file name.
        Only a pair GeM itself listed in one of this person's searches: the file name comes from the
        number and the PDF from the id, and the folder is shared by every firm."""
        if not re.fullmatch(r"\d{1,12}", str(bid_id)) or not re.fullmatch(r"GEM/\d{4}/[A-Z]/\d{1,12}", bid_number or ""):
            raise gem_fetch.GemError("That is not a GeM bid")
        if not any(str(r.get("check_bid_id")) == str(bid_id) and r.get("check_bid_number") == bid_number
                   for run in list(self._runs.values()) if run.get("owner") == owner
                   for r in list(run.get("results") or [])):
            raise gem_fetch.GemError("That bid is not in your searches. Search for it again.")
        name = gem_fetch.file_name(bid_number)
        if (self.pdf_dir / name).is_file():
            return name
        done = Future()
        self._put(PDF, {"kind": "pdf", "bid_id": int(bid_id), "name": name, "future": done})
        return done.result(timeout=timeout)

    def sync_now(self, words, fresh=False):
        """Queue a sync search for each word not already waiting. Returns the words queued.

        fresh: words a firm has just added. They go ahead of the routine sync (which steps aside and
        carries on later), so a new firm sees its first bids in a minute, not after every other word."""
        words = [w for w in words if w]
        order = FRESH if fresh else SYNC
        with self._cv:
            if fresh:  # a word already waiting in the routine sync moves up
                self._queue = [(order if t["kind"] == "sync" and t["run"]["options"]["keyword"] in words and o > order else o, n, t)
                               for o, n, t in self._queue]
                for o, _, t in self._queue:
                    if t["kind"] == "sync":
                        t["run"]["order"] = o
                self._queue.sort(key=lambda q: q[:2])
                self._cv.notify_all()
            waiting = {t["run"]["options"]["keyword"] for _, _, t in self._queue if t["kind"] == "sync"}
            if self._current and self._current.get("kind") == "sync":
                waiting.add(self._current["run"]["options"]["keyword"])
        todo = [w for w in words if w not in waiting]
        if todo:
            self.sync.update(last_started=time.strftime("%Y-%m-%dT%H:%M:%S"), running=True, added_last=0, errors=[])
        for w in todo:
            run = {"id": "sync-" + secrets.token_hex(3), "owner": None, "state": "queued", "order": order,
                   "options": gem_fetch.clean_options({**SYNC_OPTIONS, "keyword": w}), "results": []}
            self._put(order, {"kind": "sync", "run": run})
        return todo

    def schedule(self, words_fn, every_hours=SYNC_HOURS, first_delay=SYNC_FIRST_DELAY):
        """Sync words_fn() now (after first_delay) and every every_hours after that."""
        self.sync["every_hours"] = every_hours

        def loop():
            wait = first_delay
            while True:
                self.sync["next_at"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + wait))
                time.sleep(wait)
                try:
                    words = words_fn()
                    self.sync["words"] = words
                    self.drop_closed()
                    self.sync_now(words)
                except Exception as e:  # never let the schedule die
                    sys.stderr.write(f"GeM sync could not start: {e!r}\n")
                wait = every_hours * 3600
        threading.Thread(target=loop, daemon=True, name="gem-sync-clock").start()

    def drop_closed(self):
        """Delete fetched PDFs of bids that closed DROP_CLOSED_DAYS ago, so the folder stays small."""
        if not self.cached and not self.listing:
            return 0
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - DROP_CLOSED_DAYS * 86400))
        n = 0
        kept = set(self.keep()) if self.keep else set()
        for p in self.pdf_dir.glob("*.pdf"):
            if p.name in kept:
                continue
            end = (self.listing.get(p.name) or {}).get("end")
            if not end:
                try:
                    end = ((self.cached(p) or {}).get("fields") or {}).get("end_date")
                except Exception:
                    end = None
            if end and end < cutoff:
                p.unlink(missing_ok=True)
                self.listing.pop(p.name, None)
                n += 1
        return n

    # ---- the worker -----------------------------------------------------------
    def _put(self, order, task):
        with self._cv:
            self._queue.append((order, next(self._seq), task))
            self._queue.sort(key=lambda q: q[:2])
            if not self._worker or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._work, daemon=True, name="gem-worker")
                self._worker.start()
            self._cv.notify_all()

    def _someone_waiting(self, than=SYNC):
        """Is anything waiting that goes before work of this order?"""
        with self._cv:
            return any(order < than for order, _, _ in self._queue)

    def _work(self):
        client = None
        try:
            while True:
                with self._cv:
                    if not self._queue:
                        self._cv.wait(timeout=IDLE_CLOSE)
                    if not self._queue:
                        if client:  # idle: close Chrome, keep the thread
                            self._close(client)
                            client = None
                        continue
                    _, _, task = self._queue.pop(0)
                    self._current = task
                try:
                    if client is None:
                        client = self.client_factory()
                        client.__enter__()
                    self._do(task, client)
                except Exception as e:
                    sys.stderr.write(f"GeM work failed: {e!r}\n")
                    self._fail(task, e)
                    if client:  # a broken session is opened again for the next task
                        self._close(client)
                        client = None
                finally:
                    self._current = None
                    if task["kind"] == "sync":
                        self._sync_check_done()
        finally:
            if client:
                self._close(client)

    @staticmethod
    def _close(client):
        try:
            client.__exit__(None, None, None)
        except Exception:
            pass

    def _fail(self, task, e):
        # only GemError words are the app's own: anything else (Chrome, the disk) can hold folder paths
        why = str(e) if isinstance(e, gem_fetch.GemError) else "GeM could not be opened just now. Try again in a minute."
        if task["kind"] == "pdf":
            task["future"].set_exception(e)
        elif task["kind"] == "run":
            run = task["run"]
            run.update(state="failed", message=f"The search stopped: {why}", finished=time.strftime("%Y-%m-%dT%H:%M:%S"))
            self._save(run)
        else:
            run = task["run"]
            if run.get("tries", 0) < SYNC_RETRIES:  # GeM often fails for a moment: try again soon, not hours later
                run.update(state="queued", tries=run.get("tries", 0) + 1, results=[],
                           from_page=max(1, (run.get("page") or 1) - 1), wait_until=time.time() + SYNC_RETRY_WAIT)
                self._put(run.get("order", SYNC), {"kind": "sync", "run": run})
                return
            self.sync["errors"] = (self.sync.get("errors") or [])[-4:] + [f'{run["options"]["keyword"]}: {why}']

    def _do(self, task, client):
        if task["kind"] == "pdf":
            dest = self.pdf_dir / task["name"]
            if not dest.is_file():
                client.download(task["bid_id"], dest)
            task["future"].set_result(task["name"])
            return
        run = task["run"]
        rid = run["id"]
        if rid in self._stop:
            self._stop.discard(rid)
            run.update(state="stopped", finished=time.strftime("%Y-%m-%dT%H:%M:%S"))
            if task["kind"] == "run":
                self._save(run)
            return
        is_sync = task["kind"] == "sync"
        mine = run.get("order", SYNC) if is_sync else USER
        if is_sync and run.get("wait_until", 0) > time.time():  # a retry waits a little, but never holds up a person
            with self._cv:
                while (run.get("wait_until", 0) > time.time() and rid not in self._stop
                       and not any(order < mine for order, _, _ in self._queue)):
                    self._cv.wait(timeout=min(5, max(0.01, run["wait_until"] - time.time())))
            if run.get("wait_until", 0) > time.time() and rid not in self._stop:
                self._put(mine, task)  # someone is waiting: back in line
                return
        run["state"] = "running"
        yielded = {"yes": False}
        last_save = [0.0]

        def stop():
            if rid in self._stop:
                return True
            if is_sync and self._someone_waiting(mine):
                yielded["yes"] = True
                return True
            return False

        def progress(d):
            self._note_listing(d["results"])
            if is_sync:
                self.sync["now"] = {"word": run["options"]["keyword"], "scanned": d["scanned"], "total": d["total_on_gem"]}
            run.update(page=d["page"], scanned=d["scanned"], found=d["found"], total_on_gem=d["total_on_gem"],
                       results=d["results"])
            if not is_sync and time.monotonic() - last_save[0] > 1.5:
                last_save[0] = time.monotonic()
                self._save(run)

        want = self.wanted(run["options"]["keyword"]) if is_sync and self.wanted else None
        res = gem_fetch.fetch(run["options"], self.pdf_dir, progress=progress, parse_fn=self.parse_fn, client=client,
                              stop=stop, workers=self.workers, cached=self.cached, on_parsed=self.on_parsed,
                              **({"reuse_hours": None, "first_page": run.get("from_page") or 1, "want": want} if is_sync else {}))
        self._note_listing(res["results"], save=True)
        run.update(results=res["results"], errors=res["errors"], scanned=res["scanned"], found=len(res["results"]),
                   total_on_gem=res["total_on_gem"], new=len(res["new_files"]),
                   state="stopped" if rid in self._stop else "done", finished=time.strftime("%Y-%m-%dT%H:%M:%S"))
        self._stop.discard(rid)
        if is_sync:
            self.sync["added_last"] = self.sync.get("added_last", 0) + run["new"]
            self.sync["added_total"] = self.sync.get("added_total", 0) + run["new"]
            if yielded["yes"]:  # a person was waiting: carry on with this word afterwards, a page back to be safe
                run.update(state="queued", results=[], from_page=max(1, (run.get("page") or 1) - 1))
                self._put(run.get("order", SYNC), {"kind": "sync", "run": run})
        else:
            self._save(run)
            if self.on_done:
                try:
                    self.on_done(run)
                except Exception as e:  # keeping the bid must never break the search itself
                    sys.stderr.write(f"gem on_done failed: {e!r}\n")
            self._prune()

    def _sync_check_done(self):
        with self._cv:
            left = any(t["kind"] == "sync" for _, _, t in self._queue)
        if not left and self.sync.get("running"):
            self.sync.update(running=False, now=None, last_finished=time.strftime("%Y-%m-%dT%H:%M:%S"))
            try:
                self._sync_file.write_text(json.dumps({k: v for k, v in self.sync.items() if k not in ("running", "now")}))
            except OSError:
                pass

    # ---- storage -------------------------------------------------------------
    def _note_listing(self, rows, save=False):
        for r in rows:
            if r.get("file") and r.get("end_date"):
                self.listing[r["file"]] = {"no": r.get("check_bid_number") or r.get("bid_number"),
                                           "end": r["end_date"].replace(" ", "T") + ":00",
                                           "dept": r.get("department"), "min": r.get("ministry")}
        if save:
            tmp = self._listing_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.listing))
            tmp.replace(self._listing_file)

    def _save(self, run):
        path = self.runs_dir / f'{run["id"]}.json'
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v for k, v in run.items() if k != "ahead"}, ensure_ascii=False))
        tmp.replace(path)

    def _prune(self):
        by_owner = {}
        for r in list(self._runs.values()):
            if r["state"] not in ("running", "queued"):
                by_owner.setdefault(r.get("owner"), []).append(r)
        for done in by_owner.values():  # each person's newest runs: one busy account must not clear another's
            done.sort(key=lambda r: (r["started"], r.get("n", 0)))
            for r in done[:-KEEP_RUNS]:
                self._runs.pop(r["id"], None)
                (self.runs_dir / f'{r["id"]}.json').unlink(missing_ok=True)


def csv_name(run):
    words = re.sub(r"[^A-Za-z0-9]+", "-", run["options"].get("keyword") or run["options"].get("category") or "all").strip("-")
    return f"gem-bids-{words or 'all'}-{run['id']}.csv"
