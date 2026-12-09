"""Tests for whatif.py. Run with: pytest

Two halves. The first runs the frozen engine in engine_snapshot/ on the 60
sample tenders and checks the figures the brief gives. The second uses small
fake `evaluate` functions, so it proves nothing is hard-coded to the samples.
"""
import ast
import copy
import itertools
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pytest

import importlib
import importlib.util
import shutil

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT))
HERE = ROOT / "handoff" / "manas-whatif"  # brief, samples and the frozen engine
SNAPSHOT = HERE / "engine_snapshot" / "tender_agent"
MODULE = ROOT / "tender_agent" / "whatif.py"

from tender_agent import whatif  # noqa: E402


def _load_snapshot():
    """The frozen 09:35 engine, loaded as its own package so it never mixes with the live one."""
    spec = importlib.util.spec_from_file_location(
        "whatif_snapshot", SNAPSHOT / "__init__.py", submodule_search_locations=[str(SNAPSHOT)])
    package = importlib.util.module_from_spec(spec)
    sys.modules["whatif_snapshot"] = package
    spec.loader.exec_module(package)
    return package, importlib.import_module("whatif_snapshot.rules"), importlib.import_module("whatif_snapshot.atc")


_SNAP_PKG, _SNAP_RULES, _SNAP_ATC = _load_snapshot()


def evaluate(parsed, profile, today=None):
    """The snapshot's evaluate. Its rules import tender_agent.atc at call time, so the
    snapshot's own atc is put in that name for the length of the call."""
    names = ("tender_agent", "tender_agent.atc")
    saved = {k: sys.modules.get(k) for k in names}
    sys.modules["tender_agent"], sys.modules["tender_agent.atc"] = _SNAP_PKG, _SNAP_ATC
    try:
        return _SNAP_RULES.evaluate(parsed, profile, today)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


emd_exempt = _SNAP_RULES.emd_exempt


def _cli_copy(tmp_path):
    """whatif.py beside a copy of the snapshot, so its command line uses the frozen engine
    (inside the package it would use the live rules, whose numbers move)."""
    shutil.copy(MODULE, tmp_path / "whatif.py")
    shutil.copytree(HERE / "engine_snapshot", tmp_path / "engine_snapshot")
    return tmp_path / "whatif.py"

TODAY = datetime(2026, 12, 6, 10, 0)
PROFILES = ["unregistered_maker", "small_mse_maker", "startup", "mse_trader_gaps", "established"]
SVG = "{http://www.w3.org/2000/svg}"

# profile: can bid, levers in order with opens, ladder, near misses, udyam (emd_waived, on) or None
TABLE = {
    "unregistered_maker": (21, [("bis", 8), ("udyam", 4), ("dpiit", 3)], [21, 29, 35, 35], 23, (391640, 9)),
    "small_mse_maker": (25, [("bis", 10), ("dpiit", 0)], [25, 35, 35], 24, None),
    "startup": (19, [("bis", 7), ("udyam", 1)], [19, 26, 28], 17, (174420, 5)),
    "mse_trader_gaps": (9, [("bis", 4), ("dpiit", 0)], [9, 13, 13], 1, None),
    "established": (56, [("udyam", 0), ("dpiit", 0)], [56, 56, 56], 2, (2306430, 21)),
}


@pytest.fixture(scope="module")
def tenders():
    return json.loads((HERE / "samples" / "tenders.json").read_text(encoding="utf-8"))


def load_profile(name):
    return json.loads((HERE / "samples" / ("profile_%s.json" % name)).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def reports(tenders):
    return {name: whatif.what_if(tenders, load_profile(name), evaluate, emd_exempt, TODAY) for name in PROFILES}


# ------------------------------------------------- with the snapshot engine

@pytest.mark.parametrize("name", PROFILES)
def test_table_from_the_brief(reports, name):
    can_bid, levers, ladder, near, udyam = TABLE[name]
    r = reports[name]
    assert r["tenders"] == 60
    assert r["base"]["can_bid"] == can_bid
    assert [(lv["id"], lv["opens"]) for lv in r["levers"]] == levers
    assert [r["ladder"]["start"]] + [s["can_bid"] for s in r["ladder"]["steps"]] == ladder
    assert r["ladder"]["end"] == ladder[-1]
    assert len(r["near_misses"]) == near
    by_id = {lv["id"]: lv for lv in r["levers"]}
    if udyam is None:
        assert "udyam" not in by_id
    else:
        assert (by_id["udyam"]["emd_waived"], by_id["udyam"]["emd_waived_on"]) == udyam
    for lever_id in ("dpiit", "bis"):
        if lever_id in by_id:
            assert (by_id[lever_id]["emd_waived"], by_id[lever_id]["emd_waived_on"]) == (0, 0)
    assert r["skipped"] == []


def test_near_miss_counts_unregistered_maker(reports):
    assert reports["unregistered_maker"]["near_miss_counts"] == {
        "experience": 11, "bis": 8, "past_performance": 3, "oem_turnover": 1}


def test_facts_missing(reports):
    got = [(f["key"], f["tenders_waiting"]) for f in reports["mse_trader_gaps"]["facts_missing"]]
    assert got == [("oem_turnover_lakh", 40), ("max_similar_qty_one_year", 38),
                   ("has_bis", 14), ("local_content_pct", 11)]
    for fact in reports["mse_trader_gaps"]["facts_missing"]:
        assert len(fact["bid_nos"]) == fact["tenders_waiting"] and fact["question"].endswith(" ?")
    for name in PROFILES:
        if name != "mse_trader_gaps":
            assert reports[name]["facts_missing"] == []


@pytest.mark.parametrize("name", PROFILES)
def test_report_is_consistent(reports, tenders, name):
    r = reports[name]
    assert list(r) == ["tenders", "base", "levers", "ladder", "near_misses", "near_miss_counts",
                       "facts_missing", "skipped"]
    assert sum(r["base"]["verdicts"].values()) == r["tenders"] - len(r["skipped"])
    assert r["base"]["can_bid"] == sum(r["base"]["verdicts"].get(v, 0) for v in whatif.CAN_BID)
    known = {t["bid_no"] for t in tenders}
    for lv in r["levers"]:
        assert list(lv) == ["id", "title", "change", "can_bid_after", "opens", "opened", "closed",
                            "emd_waived", "emd_waived_on", "caveat"]
        assert lv["opens"] == len(lv["opened"]) and set(lv["opened"]) <= known
        assert lv["can_bid_after"] == r["base"]["can_bid"] + len(lv["opened"]) - len(lv["closed"])
        assert load_profile(name).get(next(iter(lv["change"]))) is not True
    order = [(-lv["opens"], -lv["emd_waived"], lv["id"]) for lv in r["levers"]]
    assert order == sorted(order)
    steps = r["ladder"]["steps"]
    assert [s["id"] for s in steps] == [lv["id"] for lv in r["levers"]]
    assert sum(s["adds"] for s in steps) == r["ladder"]["end"] - r["ladder"]["start"]
    if steps:
        assert steps[0]["can_bid"] == r["levers"][0]["can_bid_after"]
    keys = [(n["check_id"], n["bid_no"]) for n in r["near_misses"]]
    assert keys == sorted(keys)
    assert sum(r["near_miss_counts"].values()) == len(r["near_misses"])
    for n in r["near_misses"]:
        assert list(n) == ["bid_no", "item_category", "organisation", "end_date", "check_id", "name",
                           "required", "company", "reason", "page"]
    json.dumps(r)   # the whole report is plain JSON


def test_near_miss_copies_the_failed_check(reports, tenders):
    by_no = {t["bid_no"]: t for t in tenders}
    profile = load_profile("unregistered_maker")
    for n in reports["unregistered_maker"]["near_misses"]:
        result = evaluate(by_no[n["bid_no"]], profile, TODAY)
        failed = [c for c in result["checks"] if c["status"] == "fail"]
        assert result["verdict"] == "not_eligible" and len(failed) == 1
        for ours, theirs in (("check_id", "id"), ("name", "name"), ("required", "required"),
                             ("company", "company"), ("reason", "reason"), ("page", "page")):
            assert n[ours] == failed[0][theirs]


def test_same_input_same_output(tenders):
    profile = load_profile("startup")
    a = whatif.what_if(tenders, profile, evaluate, emd_exempt, TODAY)
    b = whatif.what_if(tenders, profile, evaluate, emd_exempt, TODAY)
    assert json.dumps(a) == json.dumps(b)
    assert whatif.render_svg(a) == whatif.render_svg(b) and whatif.render_text(a) == whatif.render_text(b)


def test_inputs_are_left_alone_with_the_real_engine(tenders):
    profile = load_profile("mse_trader_gaps")
    tenders_before, profile_before = copy.deepcopy(tenders), copy.deepcopy(profile)
    whatif.what_if(tenders, profile, evaluate, emd_exempt, TODAY)
    assert tenders == tenders_before and profile == profile_before


# --------------------------------------------------- with fake engines only

def fake_tenders(n=6):
    return [{"bid_no": "T/%d" % i, "fields": {"emd_amount": 1000 * i if i % 2 else None,
                                              "item_category": "Item %d" % i, "organisation": "Org"}}
            for i in range(1, n + 1)]


def always(verdict, checks=()):
    def evaluate_(parsed, profile, today=None):
        return {"verdict": verdict, "checks": [dict(c) for c in checks]}
    return evaluate_


def only_mse(parsed, profile, today=None):
    return {"verdict": "eligible" if profile.get("is_mse") else "not_eligible", "checks": []}


def test_everything_eligible():
    r = whatif.what_if(fake_tenders(), {}, always("eligible"))
    assert r["tenders"] == 6 and r["base"] == {"can_bid": 6, "verdicts": {"eligible": 6}}
    assert [lv["id"] for lv in r["levers"]] == ["bis", "dpiit", "udyam"]      # all tie, so by id
    assert all(lv["opens"] == 0 and lv["opened"] == [] and lv["closed"] == [] for lv in r["levers"])
    assert r["ladder"] == {"start": 6, "end": 6, "steps": [
        {"id": "bis", "adds": 0, "can_bid": 6}, {"id": "dpiit", "adds": 0, "can_bid": 6},
        {"id": "udyam", "adds": 0, "can_bid": 6}]}
    assert r["near_misses"] == [] and r["near_miss_counts"] == {} and r["facts_missing"] == []


def test_only_can_bid_verdicts_count():
    assert whatif.what_if(fake_tenders(), {}, always("eligible_with_exemption"))["base"]["can_bid"] == 6
    for verdict in ("needs_review", "not_eligible", "something_new"):
        r = whatif.what_if(fake_tenders(), {}, always(verdict))
        assert r["base"] == {"can_bid": 0, "verdicts": {verdict: 6}}


def test_udyam_opens_everything():
    r = whatif.what_if(fake_tenders(), {"is_mse": False}, only_mse)
    by_id = {lv["id"]: lv for lv in r["levers"]}
    assert r["base"]["can_bid"] == 0
    assert r["levers"][0]["id"] == "udyam"
    assert by_id["udyam"]["opens"] == 6 and by_id["udyam"]["can_bid_after"] == 6
    assert by_id["udyam"]["opened"] == ["T/%d" % i for i in range(1, 7)]
    assert by_id["dpiit"]["opens"] == 0 and by_id["bis"]["opens"] == 0
    assert [s["adds"] for s in r["ladder"]["steps"]] == [6, 0, 0] and r["ladder"]["end"] == 6


def test_lever_listed_only_when_not_already_true():
    r = whatif.what_if(fake_tenders(), {"is_mse": True, "is_startup": True, "has_bis": True}, only_mse)
    assert r["levers"] == [] and r["ladder"] == {"start": 6, "end": 6, "steps": []}
    r = whatif.what_if(fake_tenders(), {"is_mse": True, "is_startup": None, "has_bis": "yes"}, only_mse)
    assert sorted(lv["id"] for lv in r["levers"]) == ["bis", "dpiit"]


def test_closed_is_reported():
    def worse_with_bis(parsed, profile, today=None):
        return {"verdict": "not_eligible" if profile.get("has_bis") else "eligible", "checks": []}
    r = whatif.what_if(fake_tenders(3), {}, worse_with_bis)
    bis = next(lv for lv in r["levers"] if lv["id"] == "bis")
    assert bis["closed"] == ["T/1", "T/2", "T/3"] and bis["opens"] == 0 and bis["can_bid_after"] == 0
    assert sum(s["adds"] for s in r["ladder"]["steps"]) == r["ladder"]["end"] - r["ladder"]["start"] == -3
    whatif.render_svg(r), whatif.render_text(r)


def test_two_levers_opening_the_same_tender_are_not_added_twice():
    def either(parsed, profile, today=None):
        ok = profile.get("is_mse") or profile.get("is_startup")
        return {"verdict": "eligible" if ok else "not_eligible", "checks": []}
    r = whatif.what_if(fake_tenders(4), {}, either)
    assert sorted((lv["id"], lv["opens"]) for lv in r["levers"]) == [("bis", 0), ("dpiit", 4), ("udyam", 4)]
    assert [s["adds"] for s in r["ladder"]["steps"]] == [4, 0, 0] and r["ladder"]["end"] == 4


def test_a_tender_that_raises_is_skipped():
    def touchy(parsed, profile, today=None):
        if parsed["bid_no"] == "T/3":
            raise ValueError("broken tender")
        return {"verdict": "eligible", "checks": []}
    r = whatif.what_if(fake_tenders(), {}, touchy)
    assert r["skipped"] == ["T/3"]
    assert r["tenders"] == 6 and r["base"]["can_bid"] == 5 and r["ladder"]["end"] == 5
    assert "T/3" not in json.dumps(r["levers"])
    assert "1 tender could not be checked" in whatif.render_text(r)


def test_a_tender_that_raises_only_after_a_change_is_skipped_everywhere():
    def touchy(parsed, profile, today=None):
        if parsed["bid_no"] == "T/2" and profile.get("is_startup"):
            raise KeyError("only with the changed profile")
        return {"verdict": "eligible" if profile.get("is_mse") else "not_eligible", "checks": []}
    r = whatif.what_if(fake_tenders(), {}, touchy)
    assert r["skipped"] == ["T/2"]
    assert next(lv for lv in r["levers"] if lv["id"] == "udyam")["opens"] == 5


def test_no_emd_function_means_no_emd_waived():
    r = whatif.what_if(fake_tenders(), {}, only_mse, emd_exempt=None)
    assert [(lv["emd_waived"], lv["emd_waived_on"]) for lv in r["levers"]] == [(0, 0)] * 3


def test_emd_waived_sums_deposits_of_tenders_open_after():
    def odd_only(parsed, profile, today=None):
        n = int(parsed["bid_no"].split("/")[1])
        return {"verdict": "eligible" if profile.get("is_mse") and n != 5 else "not_eligible", "checks": []}
    r = whatif.what_if(fake_tenders(), {}, odd_only, emd_exempt=lambda p: bool(p.get("is_mse")))
    by_id = {lv["id"]: lv for lv in r["levers"]}
    # T/1 and T/3 carry a deposit and open; T/5 carries one but stays shut; even ones carry none
    assert (by_id["udyam"]["emd_waived"], by_id["udyam"]["emd_waived_on"]) == (4000, 2)
    assert (by_id["dpiit"]["emd_waived"], by_id["bis"]["emd_waived"]) == (0, 0)
    # already exempt before the change: nothing new is waived
    r = whatif.what_if(fake_tenders(), {}, odd_only, emd_exempt=lambda p: True)
    assert all(lv["emd_waived"] == 0 and lv["emd_waived_on"] == 0 for lv in r["levers"])


def test_profile_and_tenders_unchanged_even_when_the_engine_scribbles():
    def scribbler(parsed, profile, today=None):
        profile["is_mse"] = True
        profile.setdefault("documents", []).append("scribble")
        parsed["fields"]["emd_amount"] = 1
        parsed["bid_no"] = "changed"
        return {"verdict": "eligible", "checks": []}
    tenders, profile = fake_tenders(), {"name": "x", "documents": ["a"], "nested": {"k": [1, 2]}}
    tenders_before, profile_before = copy.deepcopy(tenders), copy.deepcopy(profile)
    r = whatif.what_if(tenders, profile, scribbler)
    assert profile == profile_before and tenders == tenders_before
    assert len(r["levers"]) == 3


def test_empty_list():
    r = whatif.what_if([], {"is_mse": False}, only_mse, emd_exempt=lambda p: True)
    assert r["tenders"] == 0 and r["base"] == {"can_bid": 0, "verdicts": {}}
    assert [(lv["opens"], lv["opened"], lv["closed"], lv["can_bid_after"], lv["emd_waived"], lv["emd_waived_on"])
            for lv in r["levers"]] == [(0, [], [], 0, 0, 0)] * 3
    assert r["ladder"]["start"] == r["ladder"]["end"] == 0
    assert [s["adds"] for s in r["ladder"]["steps"]] == [0, 0, 0]
    assert r["near_misses"] == [] and r["near_miss_counts"] == {}
    assert r["facts_missing"] == [] and r["skipped"] == []
    svg = whatif.render_svg(r)
    ET.fromstring(svg)
    assert "0 of 0 today." in svg
    assert "0 of 0" in whatif.render_text(r)


def test_near_miss_needs_exactly_one_fail_and_a_not_eligible_verdict():
    fail = {"id": "experience", "name": "Past experience", "required": "3 years", "company": "2 years",
            "status": "fail", "reason": "short", "page": 2, "extra": "ignored"}
    other = dict(fail, id="bis", name="BIS licence")
    review = dict(fail, id="turnover", status="review")

    def engine(parsed, profile, today=None):
        n = int(parsed["bid_no"].split("/")[1])
        checks = {1: [fail], 2: [fail, other], 3: [fail, review], 4: [review], 5: [other], 6: [fail]}[n]
        verdict = "needs_review" if n == 6 else "not_eligible"       # 6: one fail, wrong verdict
        return {"verdict": verdict, "checks": copy.deepcopy(checks), "new_key": 1}
    tenders = fake_tenders()
    tenders[0]["live"] = {"end_date": "2026-12-20T10:00:00"}
    tenders[0]["fields"]["end_date"] = "2026-12-01T10:00:00"
    tenders[2]["fields"]["end_date"] = "2026-12-02T10:00:00"
    r = whatif.what_if(tenders, {"experience_years": 2}, engine)
    assert [(n["check_id"], n["bid_no"]) for n in r["near_misses"]] == [
        ("bis", "T/5"), ("experience", "T/1"), ("experience", "T/3")]
    assert r["near_miss_counts"] == {"experience": 2, "bis": 1}
    first = r["near_misses"][1]
    assert first == {"bid_no": "T/1", "item_category": "Item 1", "organisation": "Org",
                     "end_date": "2026-12-20T10:00:00", "check_id": "experience", "name": "Past experience",
                     "required": "3 years", "company": "2 years", "reason": "short", "page": 2}
    assert r["near_misses"][2]["end_date"] == "2026-12-02T10:00:00"


def test_facts_missing_counts_review_checks_for_absent_or_null_keys_only():
    def engine(parsed, profile, today=None):
        n = int(parsed["bid_no"].split("/")[1])
        ids = ["turnover", "experience", "buyer_terms"] + (["local_content"] if n <= 2 else [])
        ids += ["bis"] if n <= 4 else []
        return {"verdict": "needs_review",
                "checks": [{"id": i, "name": i, "status": "review"} for i in ids]}
    profile = {"avg_turnover_lakh": 10, "experience_years": None, "has_bis": None}
    r = whatif.what_if(fake_tenders(), profile, engine)
    assert [(f["key"], f["tenders_waiting"]) for f in r["facts_missing"]] == [
        ("experience_years", 6), ("has_bis", 4), ("local_content_pct", 2)]
    assert r["facts_missing"][2]["bid_nos"] == ["T/1", "T/2"]
    assert r["facts_missing"][0]["question"] == "For how many years have you supplied these goods ?"


def test_unknown_and_missing_keys_never_crash():
    tenders = [{"bid_no": "A", "fields": {"emd_amount": "a lot"}, "surprise": [1, 2]},
               {"bid_no": "B"}, {"file": "c.pdf", "fields": None}, {}, "not a tender", None]

    def engine(parsed, profile, today=None):
        return {"verdict": "not_eligible", "future": {"x": 1},
                "checks": [{"status": "fail"}, "junk", None] if parsed else None}
    r = whatif.what_if(tenders, {"mystery": object, "is_mse": "maybe"}, engine, emd_exempt=lambda p: True)
    assert r["tenders"] == 6 and r["skipped"] == []
    assert [n["bid_no"] for n in r["near_misses"]] == ["A", "B", "c.pdf", "tender 5"]   # {} and None get no checks
    assert "None" not in whatif.render_text(r) and "None" not in whatif.render_svg(r)

    def odd_results(parsed, profile, today=None):
        return None if parsed.get("bid_no") == "B" else {"checks": "nope"}
    r = whatif.what_if(tenders[:3], {}, odd_results)
    assert r["skipped"] == ["B"] and r["base"]["can_bid"] == 0


def test_today_is_passed_straight_through():
    seen = []

    def spy(parsed, profile, today):
        seen.append(today)
        return {"verdict": "eligible", "checks": []}
    whatif.what_if(fake_tenders(2), {}, spy, today=TODAY)
    assert seen and all(t is TODAY for t in seen)
    del seen[:]
    whatif.what_if(fake_tenders(2), {}, spy)
    assert seen and all(t is None for t in seen)


def test_emd_exempt_that_raises_is_treated_as_no_waiver():
    def boom(profile):
        raise RuntimeError("no")
    r = whatif.what_if(fake_tenders(), {}, only_mse, emd_exempt=boom)
    assert all(lv["emd_waived"] == 0 for lv in r["levers"])


# ------------------------------------------------------------- the module

def test_module_is_standard_library_only_and_never_imports_the_engine_at_the_top():
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    top = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            top.add((node.module or "").split(".")[0])
    assert "tender_agent" not in top
    assert top <= set(sys.stdlib_module_names)


def test_fixed_wording():
    by_id = {lv["id"]: lv for lv in whatif.LEVERS}
    assert by_id["udyam"]["title"] == "Register on Udyam as an MSE"
    assert by_id["dpiit"]["title"] == "Get DPIIT startup recognition"
    assert by_id["bis"]["title"] == "Get a BIS licence for the product"
    assert by_id["udyam"]["caveat"] == ("Only if the firm qualifies as a micro or small enterprise. "
                                        "This tool does not check that.")
    assert by_id["dpiit"]["caveat"] == "Only if the firm qualifies for DPIIT recognition. This tool does not check that."
    assert by_id["bis"]["caveat"] == ("A BIS licence is per product. This counts every tender that asks for one, "
                                      "whatever the product.")
    assert [(lv["id"], lv["key"]) for lv in whatif.LEVERS] == [
        ("udyam", "is_mse"), ("dpiit", "is_startup"), ("bis", "has_bis")]


def test_rupees_use_indian_grouping():
    assert whatif._rupees(391640) == "Rs 3,91,640"
    assert whatif._rupees(2306430) == "Rs 23,06,430"
    assert whatif._rupees(999) == "Rs 999" and whatif._rupees(1000) == "Rs 1,000"
    assert whatif._rupees(123456789) == "Rs 12,34,56,789" and whatif._rupees(0) == "Rs 0"
    assert whatif._rupees(174420.0) == "Rs 1,74,420"


# --------------------------------------------------------------- the chart

BANNED = ("None", "₹", "—", "–", "→", "←", "↑", "↓", "⟶", "&#")


def boxes(svg, width):
    """Every <text> as (left, right, baseline, words), using the module's own width guess."""
    out = []
    for el in ET.fromstring(svg).iter(SVG + "text"):
        size = float(el.get("font-size"))
        w = whatif._text_width(el.text, size, bold=el.get("font-weight") is not None)
        x = float(el.get("x"))
        left = {"middle": x - w / 2, "end": x - w}.get(el.get("text-anchor"), x)
        out.append((left, left + w, float(el.get("y")), el.text))
    return out


def assert_tidy(svg, width):
    root = ET.fromstring(svg)
    view = [float(v) for v in root.get("viewBox").split()]
    assert view[:3] == [0, 0, width] and view[3] > 0
    assert root.get("height") is None
    found = boxes(svg, width)
    for left, right, base, words in found:
        assert left >= -0.01 and right <= width + 0.01, "runs off the edge: %r" % words
        assert base <= view[3]
    for a, b in itertools.combinations(found, 2):
        if abs(a[2] - b[2]) < 12:                                # same line of text
            assert a[1] <= b[0] + 0.01 or b[1] <= a[0] + 0.01, "overlap: %r and %r" % (a[3], b[3])
    for el in root.iter(SVG + "rect"):
        assert float(el.get("x", 0)) >= -0.01
        assert float(el.get("x", 0)) + float(el.get("width")) <= width + 0.01
    for word in BANNED:
        assert word not in svg
    assert "<script" not in svg and "<image" not in svg and "<style" not in svg and "@import" not in svg
    assert "href" not in svg and 'font-family="Inter, Helvetica, Arial, sans-serif"' in svg


@pytest.mark.parametrize("name", PROFILES)
def test_svg_for_each_sample_profile(reports, name):
    r = reports[name]
    svg = whatif.render_svg(r)
    assert_tidy(svg, 720)
    start, end, total = r["ladder"]["start"], r["ladder"]["end"], r["tenders"]
    words = [el.text for el in ET.fromstring(svg).iter(SVG + "text")]
    adding = [s for s in r["ladder"]["steps"] if s["adds"] >= 1]
    headline = "%d of %d today." % (start, total) + (" %d with these steps." % end if adding else "")
    assert headline in words
    assert "Today %d" % start in words
    short = {"bis": "BIS licence", "udyam": "Udyam", "dpiit": "DPIIT startup"}
    for step in r["ladder"]["steps"]:
        label = "%s +%d" % (short[step["id"]], step["adds"])
        assert (label in words) == (step["adds"] >= 1)
    colours = [el.get("fill") for el in ET.fromstring(svg).iter(SVG + "rect")]
    assert colours[0] == "#f4f2ec" and "#123c69" in colours
    assert len(set(colours) - {"#f4f2ec", "#123c69", "#e6e4dd"}) == len(adding)   # one green per step drawn
    assert whatif.render_svg(r, 360) != svg


def test_unregistered_maker_chart_says_what_the_brief_says(reports):
    svg = whatif.render_svg(reports["unregistered_maker"])
    for words in ("21 of 60 today. 35 with these steps.", "Today 21", "BIS licence +8", "Udyam +6"):
        assert ">%s<" % words in svg
    assert "DPIIT" not in svg                                    # a step that adds 0 is left out
    assert "56 of 60 today.<" in whatif.render_svg(reports["established"])


def synthetic(total, start, adds, skipped=0):
    steps, run = [], start
    for lever_id, add in zip(("bis", "udyam", "dpiit"), adds):
        run += add
        steps.append({"id": lever_id, "adds": add, "can_bid": run})
    return {"tenders": total, "ladder": {"start": start, "end": run, "steps": steps},
            "levers": [], "skipped": ["GEM/X"] * skipped}


def test_labels_never_overlap_or_overflow_across_many_shapes():
    shapes = [(60, 21, a) for a in itertools.product((0, 1, 2, 9), repeat=3)]
    shapes += [(60, s, (1, 1, 1)) for s in (0, 1, 30, 56, 57)] + [(60, 60, (0, 0, 0)), (60, 0, (60, 0, 0))]
    shapes += [(1, 0, (1, 0, 0)), (1, 1, ()), (7, 3, (1, 1, 1)), (600, 3, (2, 1, 4)), (2400, 1180, (220, 3, 150)),
               (0, 0, ()), (0, 0, (0, 0, 0)), (99999, 12345, (1, 54321, 1))]
    for total, start, adds in shapes:
        for width in (160, 200, 300, 360, 480, 720, 1200):
            report = synthetic(total, start, adds, skipped=total % 2)
            svg = whatif.render_svg(report, width)
            assert_tidy(svg, width)
            assert svg.count("<title>") == 1


def test_chart_draws_no_ladder_when_a_step_closes_tenders():
    report = synthetic(8, 6, (1, -3, -1))
    svg = whatif.render_svg(report)
    assert_tidy(svg, 720)
    words = [el.text for el in ET.fromstring(svg).iter(SVG + "text")]
    assert "6 of 8 today." in words and "Today 6" in words
    assert not any("with these steps" in w or "+1" in w for w in words)
    assert any("would also close tenders" in w for w in words)
    assert "Both steps" not in whatif.render_text(report) and "3 of 8" in whatif.render_text(report)


def test_every_drawn_piece_is_wide_enough_to_see():
    for total, start, adds, width in ((5000, 4997, (1, 1, 1), 720), (5000, 4997, (1, 1, 1), 240),
                                      (5000, 1, (1, 2, 1), 720), (600, 3, (2, 1, 4), 720)):
        svg = whatif.render_svg(synthetic(total, start, adds), width)
        assert_tidy(svg, width)
        rects = [el for el in ET.fromstring(svg).iter(SVG + "rect") if el.get("height") == "28"]
        coloured = [el for el in rects if el.get("fill") != "#e6e4dd"]
        assert len(coloured) == 4 and all(float(el.get("width")) >= 3 for el in coloured)
        pad = 24 if width >= 360 else 12
        ends = [float(el.get("x")) + float(el.get("width")) for el in rects]
        assert max(ends) <= width - pad + 0.11 and ends == sorted(ends)


def test_wording_for_one_and_two():
    def engine(parsed, profile, today=None):
        return {"verdict": "eligible" if profile.get("is_mse") and parsed["bid_no"] == "T/1" else "not_eligible"}
    report = whatif.what_if(fake_tenders(3), {"has_bis": True}, engine, emd_exempt=lambda p: bool(p.get("is_mse")))
    text = whatif.render_text(report)
    assert "Register on Udyam as an MSE: 1 more tender, 1 of 3." in text
    assert "would then waive Rs 1,000 on 1 of them." in text
    assert "Both steps together: 1 of 3." in text
    assert whatif.what_if(fake_tenders(2), {}, lambda *a: {"checks": []})["base"]["verdicts"] == {"unknown": 2}


def test_chart_copes_with_odd_reports():
    for report in ({}, {"tenders": 5}, {"tenders": 5, "ladder": {"start": 9, "end": 9, "steps": [{"adds": 4}]}},
                   {"tenders": 10, "ladder": {"start": 2, "end": 1, "steps": [{"id": "bis", "adds": -1}]}},
                   {"tenders": 10, "ladder": {"start": 2, "end": 5, "steps": "junk"}, "levers": None, "skipped": None},
                   {"tenders": 10, "ladder": {"start": 2, "end": 5, "steps": [{"id": "new <lever> & co", "adds": 3}]},
                    "levers": [{"id": "new <lever> & co", "title": "A <new> lever & more"}]}):
        svg = whatif.render_svg(report)
        assert_tidy(svg, 720)
        assert "None" not in whatif.render_text(report)
    assert "A &lt;new&gt; lever &amp; more +3" in svg


# ---------------------------------------------------------------- the text

@pytest.mark.parametrize("name", PROFILES)
def test_text_for_each_sample_profile(reports, name):
    r = reports[name]
    text = whatif.render_text(r)
    lines = text.split("\n")
    assert 10 <= len(lines) <= 20 and all(line.strip() for line in lines)
    for word in BANNED:
        assert word not in text
    assert "Can bid today: %d of 60 tenders." % r["base"]["can_bid"] in lines
    for lv in r["levers"]:
        assert any(lv["title"] in line and "%d of 60" % lv["can_bid_after"] in line for line in lines)
        assert "   " + lv["caveat"] in lines
    assert not re.search(r"\b(will win|you qualify|qualifies as an|is exempt|guarantee)", text, re.I)


def test_text_for_unregistered_maker(reports):
    text = whatif.render_text(reports["unregistered_maker"])
    assert "Get a BIS licence for the product: 8 more tenders, 29 of 60." in text
    assert "Rs 3,91,640 across 9 of them" in text
    assert "All 3 steps together: 35 of 60." in text
    assert "One condition away on 23 tenders: Past experience 11, BIS licence 8, Past performance 3, OEM turnover 1." in text
    out = TESTS / "out" / "unregistered_maker.txt"  # not shipped in the repo; checked when present
    if out.exists():
        assert out.read_text(encoding="utf-8").rstrip("\n") == text


def test_text_lists_missing_facts(reports):
    text = whatif.render_text(reports["mse_trader_gaps"])
    assert "- What is the yearly turnover of the manufacturer you sell for, in lakh ? (40 tenders)" in text
    assert text.count("\n- ") == 4


def test_text_stays_short_in_the_fullest_case():
    report = whatif.what_if(
        fake_tenders(40), {},
        lambda parsed, profile, today=None: {
            "verdict": "eligible" if profile.get("is_mse") else "not_eligible",
            "checks": [{"id": c, "name": c, "status": "review"} for c, _, _ in whatif.FACTS] + [
                {"id": "experience", "name": "Past experience", "status": "fail"}]},
        emd_exempt=lambda p: bool(p.get("is_mse")))
    report["skipped"] = ["GEM/1", "GEM/2", "GEM/3", "GEM/4", "GEM/5"]
    lines = whatif.render_text(report).split("\n")
    assert len(report["facts_missing"]) == 6 and 10 <= len(lines) <= 20
    assert "and 2 more" in lines[-2]


# ------------------------------------------------------------ command line

def test_command_line_prints_json_and_writes_the_chart(tmp_path, reports):
    svg = tmp_path / "chart.svg"
    done = subprocess.run(
        [sys.executable, str(_cli_copy(tmp_path)), str(HERE / "samples" / "tenders.json"),
         str(HERE / "samples" / "profile_unregistered_maker.json"), "--svg", str(svg),
         "--today", "2026-12-06T10:00"],
        capture_output=True, text=True, cwd=str(tmp_path), check=True)
    assert json.loads(done.stdout) == reports["unregistered_maker"]
    assert svg.read_text(encoding="utf-8") == whatif.render_svg(reports["unregistered_maker"])


def test_command_line_runs_without_the_extra_flags(tmp_path):
    done = subprocess.run(
        [sys.executable, str(_cli_copy(tmp_path)), str(HERE / "samples" / "tenders.json"),
         str(HERE / "samples" / "profile_established.json")],
        capture_output=True, text=True, cwd=str(tmp_path), check=True)
    report = json.loads(done.stdout)
    assert report["tenders"] == 60 and [lv["id"] for lv in report["levers"]] == ["udyam", "dpiit"]
