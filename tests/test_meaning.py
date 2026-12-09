"""The clause reader (tender_agent/meaning.py): wording, not keywords.

Most sentences are taken from the buyers' terms in the 60 stored tenders, as the PDF text
gives them (split words and all). The rest are the cases the judges raised.
"""
import pytest

from tender_agent import meaning as M

# sentence -> (kind, affects or None to skip the check)
CASES = [
    # same keywords, opposite meaning
    ("Bid will be rejected if EMD is not submitted.", "reject", "bid"),
    ("Bid may not be rejected for minor deviations.", "not_rejected", "bid"),
    ("The bid will not be rejected merely because the MSE certificate is uploaded late.", "not_rejected", "bid"),
    ("No bid shall be rejected on the ground of non-submission of the brochure.", "not_rejected", "bid"),
    ("Bid liable to be rejcted if OEM authorisation is not uploaded.", "may_reject", "bid"),
    ("Failing which the bid will be summarily rejected.", "reject", "bid"),
    # a good word negated is a rejection
    ("Bids without self-attested documents will not be considered.", "reject", "bid"),
    ("Conditiona l bids are not acceptable.", "reject", "bid"),
    # whose fate: goods after delivery and documents are not the bid
    ("Supply will be rejected if found substandard.", "goods_rejected", "goods"),
    ("Item will not be accepted in non-standardized weights.", "goods_rejected", "goods"),
    ("Old date / without date certificate will not be accepted.", "document_rejected", "document"),
    # benefits
    ("MSEs are exempted from submission of EMD.", "benefit", None),
    ("Emd is mandatory for all bidders it is not exempted by any method.", "benefit_withdrawn", None),
    ("Any trader including authorized dealer of OEM submitting MSME certificate will not be considered under MSME "
     "category for this bid and these benefits will not be applicable to such firm.", "benefit_withdrawn", None),
    # a condition on the bidder, not leniency
    ("The bidder must not be blacklisted by any Government Department.", "requirement", None),
    # the bidder's own declaration text, and a benefit only asked about
    ("We hereby expressly waive all our rights to pursue legal remedies.", "declaration", None),
    ("If the bidder is not eligible for EMD exemption, valid details of the Demand Draft must be given.", "other", None),
    ("Traders are excluded from the purview of Public Procurement Policy for Micro and Small Enterprises.",
     "benefit_withdrawn", None),
    # after award, people and contracts are not the bid
    ("Even if a Vendor's employee leaves the job or his services are terminated, the Vendor shall keep it secret.",
     "requirement", None),
    ("If two vendors participate with same OEM in a bid than both will be consider invalid.", "reject", "bid"),
    # discretion is not a rule
    ("The undersigned reserves the right to reject any or all the bids without assigning any reason.", "discretion", None),
    # penalties
    ("Penalty of 0.5% per week will be levied for delayed delivery.", "penalty", None),
    ("Seller shall be liable to re-imberse the cost of such service / rectification to the Buyer.", "penalty", None),
    # requirements no fixed pattern covers
    ("Participating bidders must have a registered office located within the state of Kerala and hold an active GST number.",
     "requirement", None),
    ("A minimum rating of 4.5 stars or higher on the GeM portal is required.", "requirement", None),
    ("Self attested copy of last one year GST return must be submitted by bidder with bid.", "requirement", None),
    ("The sealed envelope containing the physi cal documents must reach the office on or before the closing date.",
     "requirement", None),
]


@pytest.mark.parametrize("sentence,kind,affects", CASES, ids=[c[0][:40] for c in CASES])
def test_reading(sentence, kind, affects):
    r = M.read(sentence)
    assert r["kind"] == kind, r
    if affects:
        assert r["affects"] == affects, r


def test_will_and_may_are_told_apart():
    assert M.read("The bid will be rejected.")["certain"] is True
    assert M.read("The bid may be rejected.")["certain"] is False
    assert M.read("The bid may be rejected.")["kind"] == "may_reject"


@pytest.mark.parametrize("sentence,kind,words", [
    ("Participating bidders must have a registered office located within the state of Kerala.", "eligibility",
     "have a registered office located within the state of Kerala"),
    ("A minimum rating of 4.5 stars or higher on the GeM portal is required.", "eligibility", "4.5 stars"),
    ("Self attested copy of last one year GST return must be submitted by bidder with bid.", "document",
     "Self attested copy of last one year GST return"),
    ("Bidders must comply with these terms.", "obligation", "comply with these terms"),
])
def test_demand_is_cut_from_the_sentence(sentence, kind, words):
    r = M.read(sentence)
    assert r["demand"][0] == kind and words in r["demand"][1]
    assert r["demand"][1].replace(" ...", "").split(" (")[0] in r["text"]  # never invented


def test_trigger():
    assert M.read("Bid will be rejected if EMD is not submitted.")["trigger"] == "if EMD is not submitted"
    assert M.read("Bids without self-attested documents will not be considered.")["trigger"] == "without self-attested documents"


@pytest.mark.parametrize("broken,mended", [
    ("physi cal samples", "physical samples"),
    ("Conditiona l bids", "Conditional bids"),
    ("liable to be rejcted", "liable to be rejected"),
    ("documents s ub mitted late", "documents submitted late"),
    ("rejec- ted", "rejected"),
])
def test_repair(broken, mended):
    assert M.repair(broken) == mended


def test_repair_leaves_real_word_pairs_alone():
    for text in ("in to the office", "bid on time", "any one of the following", "not be"):
        assert M.repair(text) == text


def test_words_from_the_same_tender_help_repair():
    assert M.repair("the empan elment letter", extra={"empanelment"}) == "the empanelment letter"


@pytest.mark.parametrize("sentence,label", [
    ("The bid will be rejected.", "against the bidder"),
    ("The bid will not be rejected.", "in the bidder's favour"),
    ("MSEs are exempted from EMD.", "in the bidder's favour"),
    ("EMD is not exempted for anyone.", "against the bidder"),
    ("Delivery address is given below.", "neutral"),
])
def test_impact(sentence, label):
    assert M.impact(sentence)[1] == label


# ---- misreadings found by comparing with an independent AI reading (2026-12-07)
@pytest.mark.parametrize("sentence,kind", [
    ("Failure to do the same will lead to disqualification.", "reject"),
    ("The firm failing to submit above documents with tech bid are liable to be considered for disqualification by TEC.", "may_reject"),
    ("Other bid if any submitted shall be considered as non responsive and shall be summarily rejected.", "reject"),
    ("Traders are excluded from the purview of the policy and hence resellers offering products manufactured by "
     "some other OEM are not eligible to participate in this bid.", "reject"),
    ("Documents sent via courier, hand delivery, or any other mode shall not be accepted.", "document_rejected"),
    ("General/non-tender-specific authorizations will not be accepted.", "document_rejected"),
    ("Goods supplied by the bidder will be rejected if not as per specification.", "goods_rejected"),
    ("As per GeM GTC benefit of EMD exemption and purchase preference to MSME will be given only to the "
     "manufacturers for the respective goods.", "benefit_withdrawn"),
])
def test_readings_checked_against_an_ai(sentence, kind):
    assert M.read(sentence)["kind"] == kind


def test_years_of_experience_with_an_apostrophe_is_a_condition():
    r = M.read("Bidder should be OEM or its Authorised Dealer with minimum 10 years' experience in similar supply.")
    assert r["demand"][0] == "eligibility"
