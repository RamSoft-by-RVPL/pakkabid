"""Conditions written in the buyer's own terms, checked against the profile. Each case is a tender
where an independent AI reading found the verdict too lenient (2026-12-07)."""
import json
import pathlib
from datetime import datetime

import pytest

from tender_agent import parse, rules

ROOT = pathlib.Path(__file__).resolve().parents[1]
MSE = json.loads((ROOT / "data/profiles/sample_mse_manufacturer.json").read_text())


@pytest.fixture(scope="module")
def tender():
    cache = {}

    def get(n):
        if n not in cache:
            cache[n] = parse.parse(str(ROOT / f"data/tenders/GEM-2026-B-{n}.pdf"))
        return cache[n]
    return get


def checks(parsed, profile=MSE):
    r = rules.evaluate(parsed, profile, today=datetime(2026, 12, 1))
    return {c["name"]: c for c in r["checks"]}


def test_years_of_experience_in_the_buyers_terms(tender):
    c = checks(tender(8327044))["Experience in the buyer's terms"]
    assert c["required"] == "10 years" and c["status"] == "fail"
    assert checks(tender(8327044), {**MSE, "experience_years": 12})["Experience in the buyer's terms"]["status"] == "pass"


def test_turnover_as_a_share_of_the_estimated_value(tender):
    c = checks(tender(8152969))["Turnover in the buyer's terms"]
    assert c["status"] == "pass" and c["required"] == "0.71 lakh"  # 50% of Rs 1,42,322


def test_a_proprietary_make_needs_a_look(tender):
    c = checks(tender(8339611))["Proprietary make and model"]
    assert c["status"] == "review"
    assert checks(tender(8339611), {**MSE, "sells": "BCS reaper binders"})["Proprietary make and model"]["status"] == "pass"


def test_bis_asked_in_the_terms_fails_a_firm_without_it(tender):
    cs = checks(tender(8330598))
    assert any(c["status"] == "fail" and "BIS" in c["reason"] for c in cs.values())


def test_licences_in_the_terms_are_a_review_until_on_file(tender):
    c = checks(tender(8281934))["Licences the buyer's terms ask for"]
    assert c["status"] == "review" and "manufacturing" in c["required"].lower()
    have = {**MSE, "documents": MSE["documents"] + ["Drug manufacturing licence"]}
    assert checks(tender(8281934), have)["Licences the buyer's terms ask for"]["status"] == "pass"


def test_an_iso_condition_is_met_by_the_certificate_on_file():
    from tender_agent import rules
    flag = {"kind": "eligibility", "level": "high", "title": "Buyer's condition: have ISO 9001 certification",
            "clause": "The bidder must have ISO 9001 certification.", "page": 7}
    checks = []
    rules._apply_buyer_terms(checks, [flag], {"fields": {}}, {"documents": ["ISO 9001 certificate"]})
    assert checks[0]["status"] == "pass" and checks[0]["id"] == "buyer_terms"
    checks = []
    rules._apply_buyer_terms(checks, [flag], {"fields": {}}, {"documents": ["ISO 14001 certificate"]})
    assert checks[0]["status"] == "review"


def test_a_clients_turnover_is_not_asked_of_the_bidder():
    """GEM/2026/B/8332884 and others: the experience certificate must come from a company "having annual turnover
    of Rs 500 crore". That is the client's size; small housekeeping firms were told they fail on 50000 lakh."""
    parsed = {"fields": {"estimated_value": 1104158}}
    prof = {"avg_turnover_lakh": 20}
    client = {"title": "Buyer's terms state their own turnover figure", "clause": (
        "Certificate from public listed com pany/private company/Trusts having annual turnover of Rs 500 crore and above "
        "subject to the same being issued from their Head office"), "page": 6}
    assert rules._figure_check(client, parsed, prof) is None
    bidder = {"title": "Buyer's terms state their own turnover figure", "clause": (
        "The bidder should have an average annual turnover of Rs 50 lakh, supported by a turnover certificate from a CA."),
        "page": 6}
    c = rules._figure_check(bidder, parsed, prof)
    assert c["required"] == "50 lakh" and c["status"] == "fail"
    firm = {"title": "", "clause": "Only a company having annual turnover of Rs 2 crore may bid; the bidder shall attach "
                                   "audited balance sheets.", "page": 6}
    assert rules._figure_check(firm, parsed, prof)["required"] == "200 lakh"


def test_a_turnover_ceiling_and_an_oems_turnover_are_read_as_such():
    parsed = {"fields": {"estimated_value": 500000}}
    prof = {"avg_turnover_lakh": 20, "oem_turnover_lakh": 20000}
    cap = {"title": "Buyer's terms state their own turnover figure", "clause": (
        "At the time of Invoicing, seller need to confirm that Annual Turnover of your firm is not more than INR 5 Cr "
        "in any Financial year"), "page": 5}
    assert rules._figure_check(cap, parsed, prof) is None
    oem = {"title": "Buyer's terms state their own turnover figure", "clause": (
        "Documents Required OEM must have a minimum average annual turnover of 125 Crores over the last three years"),
        "page": 5}
    c = rules._figure_check(oem, parsed, prof)
    assert c["name"] == "OEM turnover in the buyer's terms" and c["required"] == "12500 lakh" and c["status"] == "pass"
    both = {"title": "", "clause": ("Bid specific MAF 1.Compliance should be on OEM letter head 2.Bidders Turnover for "
                                    "last 3 years should have 5cr or more"), "page": 5}
    c = rules._figure_check(both, parsed, prof)
    assert c["name"] == "Turnover in the buyer's terms" and c["status"] == "fail"


def test_not_less_than_is_a_minimum_and_a_dealer_list_is_the_bidder():
    parsed = {"fields": {"estimated_value": 500000}}
    prof = {"avg_turnover_lakh": 20, "oem_turnover_lakh": 20000}
    floor = {"title": "", "clause": "The bidder's average annual turnover for the last three financial years should not "
                                    "be less than 55 lakhs.", "page": 5}
    c = rules._figure_check(floor, parsed, prof)
    assert c["required"] == "55 lakh" and c["status"] == "fail"
    dealers = {"title": "", "clause": "1) OEM OR MANUFACTURER , DEALER , DISTRIBUTOR OF BID ITEMS 2) TURNOVER MUST HAVE "
                                      "MORE THAN 3 LACS IN ANY ONE OF LAST THREE FINANCIAL YEARS", "page": 5}
    assert rules._figure_check(dealers, parsed, prof)["name"] == "Turnover in the buyer's terms"


def test_turnover_as_times_the_bid_value():
    parsed = {"fields": {"estimated_value": 1104158}}  # GEM/2026/B/8332884
    aggregate = {"title": "Buyer's condition: have an aggregate financial turnover not less than 1.5 times the advertised "
                          "bid value during the ...", "clause": (
        "(i) Financial Turnover: The bidder should have an aggregate financial turnover not less than 1.5 times the "
        "advertised bid value during the last three previous financial years and in the current financial year"), "page": 6}
    c = rules._figure_check(aggregate, parsed, {"avg_turnover_lakh": 20})
    assert c["required"] == "16.56 lakh in total over the years named" and c["status"] == "pass"
    c = rules._figure_check(aggregate, parsed, {"avg_turnover_lakh": 5})
    assert c["status"] == "review"  # 15 lakh over 3 years: short, but the years counted are the buyer's
    yearly = {"title": "", "clause": "The bidders must have minimum average annual financial turnover greater than or equal "
                                     "to 3 times of the annual bid value", "page": 6}
    c = rules._figure_check(yearly, parsed, {"avg_turnover_lakh": 20})
    assert c["required"] == "33.12 lakh" and c["status"] == "review"  # a year's value of the contract is not known
    yearly = {"title": "", "clause": "(i) T1: Annual Turnover: The bidder should have an annual financial turnover not less "
                                     "than 1.5 times the advertised Bid value during the last three years", "page": 6}
    c = rules._figure_check(yearly, parsed, {"avg_turnover_lakh": 10})
    assert c["required"] == "16.56 lakh" and c["status"] == "fail"


@pytest.mark.parametrize("clause,name,required,status", [
    ("Bidder should have annual turnover exceeding Rs 1 crore", "Turnover in the buyer's terms", "100 lakh", "fail"),
    ("turnover of no less than Rs 1 crore", "Turnover in the buyer's terms", "100 lakh", "fail"),
    ("Total annual turnover of the bidder should be at least 2 times the estimated bid value",
     "Turnover in the buyer's terms", "200 lakh", "fail"),
    ("Authorisation from OEM is mandatory. Annual turnover of Rs 1 crore is needed",
     "Turnover in the buyer's terms", "100 lakh", "fail"),
    ("Bidder/OEM should have average annual turnover of Rs 1 crore", "Turnover in the buyer's terms", "100 lakh", "fail"),
    ("The firm should be a registered company having annual turnover of Rs 1 crore",
     "Turnover in the buyer's terms", "100 lakh", "fail"),
    ("OEM must have a minimum average annual turnover of 125 Crores", "OEM turnover in the buyer's terms", "12500 lakh",
     "pass"),
])
def test_review_of_the_turnover_reading(clause, name, required, status):
    """Cases from a review of the night's turnover changes: each was read wrongly by the first version."""
    c = rules._figure_check({"title": "", "clause": clause, "page": 1}, {"fields": {"estimated_value": 10000000}},
                            {"avg_turnover_lakh": 40, "oem_turnover_lakh": 50000})
    assert (c["name"], c["required"], c["status"]) == (name, required, status)


def test_a_long_blank_does_not_stall_the_reading():
    import time
    t = time.time()
    rules._others_turnover("company " + "a" * 400 + " turnover")
    rules._others_turnover("Name of the company " + "_" * 150 + " turnover of Rs 5 crore")
    assert time.time() - t < 0.5
