"""Five of the 60 tenders set no eligibility condition; the engine says so in a plain line."""
import json
from datetime import datetime
from pathlib import Path

import pytest

from tender_agent.parse import parse
from tender_agent.rules import ELIGIBILITY, evaluate

ROOT = Path(__file__).resolve().parents[1]
TODAY = datetime(2026, 12, 6, 10, 0)
NONE_SET = ["8268422", "8288570", "8290414", "8330879"]
PAPERS_ONLY = "8328161"
PROFILES = ["sample_mse_manufacturer", "sample_trader"]


def result(n, profile="sample_mse_manufacturer"):
    p = json.loads((ROOT / "data" / "profiles" / f"{profile}.json").read_text())
    return evaluate(parse(ROOT / "data" / "tenders" / f"GEM-2026-B-{n}.pdf"), p, TODAY)


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("n", NONE_SET)
def test_no_condition_is_said_first(n, profile):
    r = result(n, profile)
    assert not {c["id"] for c in r["checks"]} & ELIGIBILITY
    w = r["warnings"][0]
    assert w["title"] == "This tender sets no eligibility condition"
    assert w["page"] == 1 and w["clause"]


@pytest.mark.parametrize("profile", PROFILES)
def test_papers_asked_without_a_figure(profile):
    w = result(PAPERS_ONLY, profile)["warnings"][0]
    assert w["title"] == "The buyer asks for turnover and experience papers but sets no figure"
    assert w["level"] == "medium" and w["page"] == 1


def test_a_tender_with_conditions_gets_no_such_line():
    titles = [w["title"] for w in result("8229197")["warnings"]]
    assert not any("no eligibility condition" in t or "sets no figure" in t for t in titles)


def test_exactly_five_of_the_sixty():
    hits = []
    for pdf in sorted((ROOT / "data" / "tenders").glob("*.pdf")):
        p = json.loads((ROOT / "data" / "profiles" / "sample_mse_manufacturer.json").read_text())
        titles = [w["title"] for w in evaluate(parse(pdf), p, TODAY)["warnings"]]
        if any(t == "This tender sets no eligibility condition" or t.endswith("sets no figure") for t in titles):
            hits.append(pdf.stem.rsplit("-", 1)[1])
    assert sorted(hits) == sorted(NONE_SET + [PAPERS_ONLY])
