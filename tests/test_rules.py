from datetime import datetime

from tender_agent.rules import UDYAM, EMD_PROOF, evaluate, portfolio

TODAY = datetime(2026, 12, 6, 10, 0)


def bid(**fields):
    base = {"end_date": "2026-12-11T13:00:00", "quantity": 100, "min_turnover_lakh": 55,
            "experience_years": 3, "mse_relaxation": "none", "startup_relaxation": "none",
            "documents_required": ["Bidder Turnover", "Experience Criteria"]}
    base.update(fields)
    sources = {k: {"page": 1, "label": k, "text": str(v)} for k, v in base.items()}
    return {"bid_no": "GEM/2026/B/0000001", "file": "x.pdf", "pages": 5, "fields": base,
            "sources": sources, "clauses": {}, "atc": []}


def firm(**kw):
    base = {"name": "t", "is_mse": False, "is_startup": False, "is_oem": True,
            "avg_turnover_lakh": 40, "experience_years": 2, "documents": []}
    base.update(kw)
    return base


def status(result, cid):
    return next(c["status"] for c in result["checks"] if c["id"] == cid)


def test_below_the_bar_with_no_relaxation_fails():
    r = evaluate(bid(), firm(is_mse=True, udyam_no="U"), TODAY)
    assert r["verdict"] == "not_eligible"
    assert status(r, "turnover") == "fail" and status(r, "experience") == "fail"


def test_mse_relaxation_turns_the_same_firm_eligible():
    r = evaluate(bid(mse_relaxation="experience_and_turnover"), firm(is_mse=True, udyam_no="U"), TODAY)
    assert r["verdict"] == "eligible_with_exemption"
    assert status(r, "turnover") == "exempt" and status(r, "experience") == "exempt"
    assert all(d["status"] == "have" for d in r["documents"])


def test_relaxation_does_not_reach_a_firm_that_is_not_an_mse():
    r = evaluate(bid(mse_relaxation="experience_and_turnover"), firm(), TODAY)
    assert r["verdict"] == "not_eligible"


def test_partial_relaxation_covers_only_what_it_names():
    r = evaluate(bid(mse_relaxation="turnover"), firm(is_mse=True), TODAY)
    assert status(r, "turnover") == "exempt" and status(r, "experience") == "fail"


def test_startup_relaxation_is_separate_from_mse():
    r = evaluate(bid(startup_relaxation="experience_and_turnover"), firm(is_startup=True), TODAY)
    assert r["verdict"] == "eligible_with_exemption"
    assert evaluate(bid(startup_relaxation="experience_and_turnover"), firm(is_mse=True), TODAY)["verdict"] == "not_eligible"


def test_meeting_the_bar_is_a_pass_even_when_a_relaxation_exists():
    r = evaluate(bid(mse_relaxation="experience_and_turnover"),
                 firm(is_mse=True, avg_turnover_lakh=80, experience_years=5), TODAY)
    assert r["verdict"] == "eligible" and status(r, "turnover") == "pass"


def test_a_missing_figure_is_review_never_pass():
    r = evaluate(bid(), firm(avg_turnover_lakh=None, experience_years=5), TODAY)
    assert status(r, "turnover") == "review" and r["verdict"] == "needs_review"


def test_fail_outranks_review():
    r = evaluate(bid(), firm(avg_turnover_lakh=None), TODAY)
    assert r["verdict"] == "not_eligible"


def test_oem_turnover_relaxation_needs_the_bidder_to_be_the_oem():
    b = bid(oem_turnover_lakh=400, mse_relaxation="experience_and_turnover")
    assert status(evaluate(b, firm(is_mse=True, is_oem=True), TODAY), "oem_turnover") == "exempt"
    assert status(evaluate(b, firm(is_mse=True, is_oem=False), TODAY), "oem_turnover") == "review"
    assert status(evaluate(b, firm(is_mse=True, is_oem=False, oem_turnover_lakh=100), TODAY), "oem_turnover") == "fail"


def test_past_performance_is_not_relaxed():
    b = bid(past_performance_pct=80, mse_relaxation="experience_and_turnover")
    r = evaluate(b, firm(is_mse=True, max_similar_qty_one_year=79), TODAY)
    assert status(r, "past_performance") == "fail"
    assert status(evaluate(b, firm(is_mse=True, max_similar_qty_one_year=80), TODAY), "past_performance") == "pass"


def test_emd_waived_for_mse_manufacturer_only():
    b = bid(emd_amount=220000)
    maker = evaluate(b, firm(is_mse=True, is_oem=True, udyam_no="U"), TODAY)
    trader = evaluate(b, firm(is_mse=True, is_oem=False, udyam_no="U"), TODAY)
    assert any("waived" in w["title"] for w in maker["warnings"])
    assert any(w["level"] == "high" and "2,20,000" in w["title"] for w in trader["warnings"])
    assert UDYAM in [d["name"] for d in maker["documents"]]
    assert EMD_PROOF in [d["name"] for d in trader["documents"]]


def test_closed_bid_fails_on_live_date_and_is_review_on_pdf_date_alone():
    b = bid(end_date="2026-12-03T11:00:00")
    assert status(evaluate(b, firm(), TODAY), "deadline") == "review"
    b["live"] = {"end_date": "2026-12-04T11:00:00"}
    assert status(evaluate(b, firm(), TODAY), "deadline") == "fail"
    b["live"] = {"end_date": "2026-12-09T11:00:00"}
    r = evaluate(b, firm(), TODAY)
    assert status(r, "deadline") == "pass" and "corrigendum" in r["checks"][0]["reason"]
    overlaid = bid(end_date="2026-12-09T11:00:00", pdf_end_date="2026-12-03T11:00:00")
    assert "corrigendum" in evaluate(overlaid, firm(), TODAY)["checks"][0]["reason"]


def test_bis_and_local_content():
    b = bid(bis_required=True, mii_only_local=True, local_content_class2_pct=20)
    r = evaluate(b, firm(has_bis=False, local_content_pct=10), TODAY)
    assert status(r, "bis") == "fail" and status(r, "local_content") == "fail"
    r = evaluate(b, firm(has_bis=True, local_content_pct=60), TODAY)
    assert status(r, "bis") == "pass" and status(r, "local_content") == "pass"


def test_documents_are_checked_against_what_the_firm_holds():
    r = evaluate(bid(), firm(documents=["Bidder Turnover"]), TODAY)
    got = {d["name"]: d["status"] for d in r["documents"]}
    assert got == {"Bidder Turnover": "have", "Experience Criteria": "missing"}
    assert any(w["level"] == "high" and "1 of 2 documents" in w["title"] for w in r["warnings"])


def test_portfolio_counts_add_up():
    bids = [bid(), bid(mse_relaxation="experience_and_turnover"), bid(min_turnover_lakh=10, experience_years=1)]
    p = portfolio(bids, firm(is_mse=True), TODAY)
    assert p["verdicts"] == {"not_eligible": 1, "eligible_with_exemption": 1, "eligible": 1}
    assert p["knockouts"] == {"Bidder turnover": 1, "Past experience": 1}


def atc(n, heading, text):
    return {"n": n, "heading": heading, "text": text, "page": 5}


def test_buyer_terms_cancel_the_emd_waiver():
    b = bid(emd_amount=220000)
    b["atc"] = [atc(1, "Buyer Added Bid Specific ATC", "Emd is mandatory for all bidders it is not exempted by any method")]
    r = evaluate(b, firm(is_mse=True, is_oem=True, udyam_no="U"), TODAY)
    assert not any("waived" in w["title"] for w in r["warnings"])
    assert any(w["level"] == "high" and "cancel the exemption" in w["title"] and w["page"] == 5 for w in r["warnings"])
    assert EMD_PROOF in [d["name"] for d in r["documents"]]


def test_state_reserved_bid_is_never_a_clean_eligible():
    b = bid(min_turnover_lakh=10, experience_years=1)
    assert evaluate(b, firm(), TODAY)["verdict"] == "eligible"
    b["atc"] = [atc(1, "Generic", "Bid reserved for MSE from the State of Bid Inviting Authority: Procurement under this bid is reserved for purchase from Micro and Small Enterprises from the State of Bid Inviting Authority having valid Udyam Registration.")]
    r = evaluate(b, firm(), TODAY)
    assert r["verdict"] == "needs_review" and status(r, "buyer_terms") == "review"


def test_unread_terms_file_is_flagged():
    b = bid()
    b["atc"] = [atc(1, "Buyer Added Bid Specific ATC", "Buyer uploaded ATC document Click here to view the file.")]
    r = evaluate(b, firm(), TODAY)
    assert any("separate terms file" in w["title"] for w in r["warnings"])


def test_government_sellers_only_shuts_out_a_private_firm():
    b = bid(min_turnover_lakh=10, experience_years=1, govt_sellers_only=True)
    r = evaluate(b, firm(), TODAY)
    assert r["verdict"] == "not_eligible" and status(r, "govt_seller") == "fail"
    assert status(evaluate(b, firm(is_govt_seller=True), TODAY), "govt_seller") == "pass"


def test_bid_reserved_for_class_1_uses_the_class_1_floor():
    b = bid(min_turnover_lakh=10, experience_years=1, mii_reserved=True, local_content_class1_pct=100)
    assert status(evaluate(b, firm(local_content_pct=60), TODAY), "local_content") == "fail"
    assert status(evaluate(b, firm(local_content_pct=60, is_mse=True), TODAY), "local_content") == "review"
    r = evaluate(b, firm(local_content_pct=100), TODAY)
    assert status(r, "local_content") == "pass"
    assert "Local content certificate (Make in India)" in [d["name"] for d in r["documents"]]


def test_gem_verified_turnover_needs_no_upload():
    r = evaluate(bid(turnover_basis="GeM verified turnover"), firm(), TODAY)
    doc = next(d for d in r["documents"] if d["name"] == "Bidder Turnover")
    assert doc["status"] == "have" and "Nothing to upload" in doc["proof"]


def test_state_only_mse_preference_is_not_promised():
    b = bid(mse_purchase_pref=True, mse_pref_buyer_state_only=True)
    titles = [w["title"] for w in evaluate(b, firm(is_mse=True), TODAY)["warnings"]]
    assert "MSE purchase preference applies to you" not in titles
    assert any("buyer's state" in t for t in titles)


def test_reseller_can_stand_on_its_oems_experience():
    b = bid(experience_years=3)
    assert status(evaluate(b, firm(experience_years=2, is_oem=False), TODAY), "experience") == "review"
    assert status(evaluate(b, firm(experience_years=2, is_oem=False, oem_experience_years=5), TODAY), "experience") == "pass"
    assert status(evaluate(b, firm(experience_years=2, is_oem=False, oem_experience_years=2), TODAY), "experience") == "fail"
    assert status(evaluate(b, firm(experience_years=2, is_oem=True), TODAY), "experience") == "fail"


def test_bid_reserved_for_mse_shuts_out_resellers():
    b = bid(mse_reserved=True)
    assert status(evaluate(b, firm(is_mse=True, is_oem=True), TODAY), "mse_reserved") == "pass"
    assert status(evaluate(b, firm(is_mse=True, is_oem=False), TODAY), "mse_reserved") == "fail"
    assert status(evaluate(b, firm(is_mse=False, is_oem=True), TODAY), "mse_reserved") == "fail"


def test_a_pdf_that_is_not_a_bid_is_never_eligible():
    r = evaluate({"bid_no": None, "recognised": False, "fields": {}, "sources": {}, "clauses": {}, "atc": []}, firm(), TODAY)
    assert r["verdict"] == "needs_review" and [c["id"] for c in r["checks"]] == ["document"]


def test_profile_figures_sent_as_text_are_read_as_numbers():
    b = bid(min_turnover_lakh=30)
    assert status(evaluate(b, firm(avg_turnover_lakh="40"), TODAY), "turnover") == "pass"
    assert status(evaluate(b, firm(avg_turnover_lakh=""), TODAY), "turnover") == "review"


def test_single_make_bid_is_flagged():
    titles = [w["title"] for w in evaluate(bid(pac_make_model="bcs 290is"), firm(), TODAY)["warnings"]]
    assert "Only one make and model is accepted" in titles


def test_buyers_excel_sheet_goes_on_the_checklist():
    r = evaluate(bid(excel_upload="indent - 1.xlsx"), firm(), TODAY)
    doc = next(d for d in r["documents"] if d["name"] == "Buyer's Excel sheet, filled in")
    assert doc["status"] == "missing" and "indent - 1.xlsx" in doc["proof"]
    assert all("Excel" not in d["name"] for d in evaluate(bid(), firm(), TODAY)["documents"])


def test_emd_waived_for_an_mse_that_provides_the_service():
    """On a bid for services the bidder is the service provider: GeM's EMD clause exempts it like a maker."""
    b = bid(emd_amount=220000, item_category="Manpower Outsourcing Services - Minimum wage - Unskilled; Others")
    provider = evaluate(b, firm(is_mse=True, is_oem=False, udyam_no="U"), TODAY)
    waived = [w for w in provider["warnings"] if "waived" in w["title"]]
    assert waived and "MSE service providers" in waived[0]["detail"]
    assert UDYAM in [d["name"] for d in provider["documents"]] and EMD_PROOF not in [d["name"] for d in provider["documents"]]
    # a goods list that only mentions AMC is still goods: the reseller pays
    goods = bid(emd_amount=220000, item_category="Model , Processor , RAM , SSD , Monitor , UPS , Warranty , AMC")
    trader = evaluate(goods, firm(is_mse=True, is_oem=False, udyam_no="U"), TODAY)
    assert any(w["level"] == "high" and "2,20,000" in w["title"] for w in trader["warnings"])
    # not an MSE: nothing is waived on a service bid either
    assert not any("waived" in w["title"] for w in evaluate(b, firm(is_mse=False), TODAY)["warnings"])
