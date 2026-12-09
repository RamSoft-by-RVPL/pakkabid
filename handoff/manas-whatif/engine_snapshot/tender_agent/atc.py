"""Buyer-added terms (ATC) -> flags and extra documents, each with its page and sentence.

No AI here either. The buyer's terms are free text, but across the tenders we
pulled they keep to a small set of clause types. Each rule below is one type: a
pattern, a level and a plain title. A sentence nothing matches is left alone, and
summary["unflagged"] says how many clauses that was, so nothing is claimed as read
that was not.
"""
import re
import unicodedata

HIGH, MEDIUM, INFO = "high", "medium", "info"
ORDER = {HIGH: 0, MEDIUM: 1, INFO: 2}

# (kind, level, title, pattern, detail). {1}, {2} in a title take the pattern's groups.
# Within a kind the first rule to match a sentence wins, so narrow rules sit on top.
RULES = [
    ("unread_attachment", HIGH, "Buyer attached a separate terms file that is not in this PDF",
     r"Buyer uploaded ATC document",
     "The bid links to another file of conditions. It has not been read here. Open it on GeM before bidding."),

    ("exemption_override", HIGH, "Buyer says the deposit is compulsory for every bidder",
     r"EMD is (?:mandatory|compulsory)|EMD[^.]{0,60}not exempt|no (?:EMD )?exemption",
     "This overrides the usual MSE and startup deposit exemption for this bid."),
    ("exemption_override", HIGH, "MSE benefits are not given to traders in this bid",
     r"trader[^.]{0,120}(?:MSME|MSE)[^.]{0,80}not be considered|not be considered under (?:MSME|MSE)",
     "Only a maker can claim the MSE relaxation here. A reseller with an Udyam certificate cannot."),

    ("physical_submission", HIGH, "Deposit hard copy must reach the buyer within {1} days of bid end",
     r"delivery of hard ?copy to the Buyer within (\d+) days of Bid End",
     "Applies if the deposit is paid by demand draft, fixed deposit or banker's cheque."),
    ("physical_submission", HIGH, "Papers must also be sent to the buyer physically",
     r"submit hard copies|Speed Post|physical ?/ ?hard copy|hard copy of (?:the )?(?:technical|bid|tender)",
     "An online bid alone is not enough. Check the address and the last date in this clause."),
    ("physical_submission", INFO, "After award, the security instrument's hard copy is due within {1} days",
     r"hard copy[^.]{0,80}within (\d+) days of award", ""),

    ("sample", HIGH, "Physical sample needed before the bid closes",
     r"submit physical samples|samples? (?:must|should|shall|to) be (?:submitted|delivered|deposited)[^.]{0,80}(?:before|along with|prior)",
     "The sample goes to the buyer at the bidder's cost. A bid without it can be dropped."),
    ("sample", MEDIUM, "Sample must be approved after award, before bulk supply",
     r"advance sample|samples? for Buyer's approval", "Delivery time runs only after the sample is cleared."),
    ("sample", MEDIUM, "Buyer may ask for a demonstration", r"demonstration", ""),

    ("disqualifier", HIGH, "Any missing certificate or document gets the bid rejected",
     r"liable to be rejected if they don.t upload", "Every document in the checklist has to be uploaded."),
    ("disqualifier", HIGH, "A data sheet that does not match the offer gets the bid rejected",
     r"mi ?s ?match of technical", ""),
    ("penalty", MEDIUM, "Service delay penalty: {1} of unit price per {2}",
     r"penalty of ([\d.]+ ?%) of Unit Price[^.]*?each (week|day)", "Recovered from the performance guarantee if not paid."),
    ("penalty", MEDIUM, "Late delivery damages: {1} per week",
     r"(?:liquid\w+ Damages?|\bLD\b)[^.]{0,40}rate of ([\d.]+ ?%) per week", ""),
    ("penalty", MEDIUM, "Demurrage of {1} per day on rejected goods not lifted",
     r"demurrage charges at the rate of ([\d.]+ ?%)", ""),
    ("penalty", MEDIUM, "Penalty or forfeiture clause",
     r"penalty clause|penalty may be levied|forfeit|liquid\w+ damage|breach of the bid condition", ""),

    ("quantity", MEDIUM, "Buyer can raise or cut the quantity by up to {1}%",
     r"OPTION CLAUSE.*?up to (\d+) percent", "At the same price, at award and during the contract."),
    ("service", MEDIUM, "Service centre needed in the buyer's state",
     r"Functional Service Centre in the State", "If there is none, one has to be set up after award."),
    ("scope", MEDIUM, "Price must cover installation, testing and commissioning",
     r"Scope of supply ?\(Bid price to include all cost components\) ?: ?Supply,? (?:Installation|Testing)", ""),
    ("eligibility", MEDIUM, "Past project experience asked in the buyer's terms",
     r"should have executed project", "This is on top of the experience years in the main table."),
    ("eligibility", MEDIUM, "Positive net worth needed ({1})", r"Net Worth of the (OEM|bidder|Bidder) should be positive", ""),
    ("eligibility", MEDIUM, "Buyer's terms state their own turnover figure",
     r"turn ?over[^.]{0,80}?\d[\d.,]* ?(?:cr\b|crores?|lakhs?|lacs?)", "Check it against the turnover in the main table."),
    ("eligibility", MEDIUM, "OEM authorisation must name this bid",
     r"(?:bid|tender).specific (?:OEM )?(?:authori[sz]ation|MAF)|Bid Specific OEM Authori[sz]ation|specifically referring to this tender",
     "A general dealer letter is not accepted."),

    ("eligibility", HIGH, "Bid is reserved for MSEs of the buyer's state",
     r"reserved for purchase from Micro and Small Enterprises", "A firm from another state cannot win this bid."),
    ("eligibility", HIGH, "Only sellers registered with a named agency can be awarded",
     r"Registration ?/ ?Empanelment Requirement", "Check the agency named in this clause before spending time on the bid."),
    ("sample", MEDIUM, "Design drawings must be approved after award, before making the goods",
     r"Design Drawings approved", ""),
    ("warranty", INFO, "Warranty of {1} years", r"Warranty period of the supplied products shall be (\d+) years?", ""),
    ("warranty", INFO, "Goods must have at least {1} years of market life left", r"at least (\d+) years residual market life", ""),
    ("inspection", INFO, "Material test certificate must come with the supply, buyer's lab decides acceptance",
     r"Material Test Certificate Should Be Sent", ""),
    ("warranty", INFO, "Shelf life of at least {1} years", r"minimum (\d+) YEARS Shelf Life", ""),
    ("service", INFO, "Toll-free service number needed", r"toll Free Telephone", ""),
    ("service", INFO, "Imported goods: OEM or seller needs a registered office in India", r"IMPORTED PRODUCTS", ""),
    ("inspection", INFO, "Inspection by a nominated agency before acceptance",
     r"Nominated Inspection Agency|Pre-?dispatch Inspection", ""),
    ("deposit", INFO, "Deposit can also be paid by {1}",
     r"submit the EMD with (Fixed Deposit Receipt|Account Payee Demand Draft|Banker.s Cheque|Payment online)", ""),
    ("contract", INFO, "Buyer can end the contract for late delivery or defects", r"terminate the Contract", ""),
    ("contract", INFO, "No sub-contracting without the buyer's written consent", r"sub-contract the Contract", ""),
    ("contract", INFO, "Disputes fall under a named local jurisdiction", r"Jurisdiction", ""),
    ("contract", INFO, "Pre-bid meeting scheduled", r"Pre-?bid meeting", ""),
    ("scope", INFO, "Only supply of goods, no installation", r"Scope of supply.{0,60}Only supply of Goods", ""),

    ("disqualifier", HIGH, "Bid can be rejected under this clause",
     r"(?:liable|considered) (?:to be |for )(?:rejected|rejection|disqualification)|(?:will|shall) be (?:summarily )?rejected"
     r"|summarily rejected|non.?responsive|bid will be rejected",
     ""),
    ("disqualifier", MEDIUM, "Buyer will not accept this",
     r"(?:will|shall) not be (?:accepted|considered)|is not acceptable", ""),
]

# (name, pattern). A document the buyer's terms ask for beyond the main table.
DOCUMENTS = [
    ("ISO {1} certificate", r"ISO ?(\d{4,5})"),
    ("BIS licence or type test certificates named in the specification", r"BIS licen[cs]e|type test"),
    ("Manufacturer authorisation with OEM contact details", r"Manufacturer Authori[sz]ation|Authori[sz]ation Form"),
    ("Undertaking: not under liquidation or bankruptcy", r"not be under liquidation"),
    ("Malicious code certificate", r"Malicious Code Certificate"),
    ("Product data sheet", r"Data Sheet of the product"),
    ("PAN, GSTIN, cancelled cheque and EFT mandate (vendor code)", r"Vendor Code Creation"),
    ("GST returns, self-attested", r"GST return"),
    ("Income tax returns, last three years", r"income tax returns?|\bITR\b"),
    ("Non-blacklisting certificate", r"Non.?Blacklisting"),
    ("Anti-collusion certificate", r"Anti.?Collusion"),
    ("Bid security declaration on letterhead", r"Bid Security Declaration"),
    ("Land border declaration", r"Land Border"),
    ("No deviation certificate", r"No Deviation"),
    ("MSME (Udyam) certificate", r"MSME Certificate"),
    ("Aadhaar, PAN and GST copies", r"Aadha?ar"),
    ("Escalation matrix for service support", r"Escalation Matrix"),
    ("Type test report from an accredited lab", r"type test report"),
    ("Undertaking that uploaded documents are genuine", r"documents are 100% genuine"),
    ("Non-disclosure declaration on letterhead", r"NON.?DISCLOSURE DECLARATION"),
    ("Certificates and test reports listed by the buyer", r"must possess following Certificates"),
    ("Signed and stamped copy of the specification", r"SPECIFICATI ?ON WITH SIGN AND STAMP"),
]

# Sentences that read like a rejection of the bid but are about goods after delivery.
NOT_A_BID_REJECTION = re.compile(
    r"right to (?:accept or )?reject|rejected (?:or defective|items|material|goods|consignment)|reject the consignment"
    r"|substandard|defect\w* \w* will be rejected", re.I)
# Catch-all titles: raised only when no narrower rule has claimed the sentence.
FALLBACK = {"Bid can be rejected under this clause", "Buyer will not accept this"}

_RULES = [(k, lv, t, re.compile(p, re.I), d) for k, lv, t, p, d in RULES]
_DOCS = [(n, re.compile(p, re.I)) for n, p in DOCUMENTS]


def _clean(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s or "")).strip()


def _sentences(text):
    return [s for s in re.split(r"(?<=[.;])\s+(?=[A-Z(\d])", text) if len(s) > 3]


def _quote(s, m, width=320):
    """The sentence, or the part of a long one around the match."""
    if len(s) <= width:
        return s
    start = max(0, m.start() - width // 3)
    return ("... " if start else "") + s[start:start + width].strip()


def _fill(title, m):
    for i, g in enumerate(m.groups(), 1):
        title = title.replace("{%d}" % i, _clean(g or ""))
    return title


def read_atc(parsed):
    """parsed is parse()'s output. Returns {"flags", "extra_documents", "summary"}.

    flags carry the same keys as the rules engine's warnings, plus kind and n (the
    clause number), so they can be appended to result["warnings"] as they are.
    """
    flags, docs, seen, seen_docs, quiet = [], [], set(), set(), 0
    clauses = parsed.get("atc") or []
    for c in clauses:
        hit = False
        for s in _sentences(_clean(f'{c.get("heading", "")}. {c.get("text", "")}')):
            kinds = set()
            for kind, level, title, pat, detail in _RULES:
                m = pat.search(s)
                if not m or kind in kinds or (title in FALLBACK and kinds):
                    continue
                if kind == "disqualifier" and NOT_A_BID_REJECTION.search(s):
                    continue
                kinds.add(kind)
                hit = True
                title = _fill(title, m)
                if title in seen:
                    continue
                seen.add(title)
                flags.append({"level": level, "kind": kind, "title": title, "detail": detail,
                              "page": c.get("page"), "n": c.get("n"), "clause": _quote(s, m)})
            for name, pat in _DOCS:
                m = pat.search(s)
                # a sentence that withdraws a benefit names the certificate without asking for it
                if not m or "exemption_override" in kinds:
                    continue
                hit = True
                name = _fill(name, m)
                if name not in seen_docs:
                    seen_docs.add(name)
                    docs.append({"name": name, "page": c.get("page"), "n": c.get("n"), "clause": _quote(s, m)})
        quiet += not hit

    if docs:
        flags.append({"level": MEDIUM, "kind": "extra_document",
                      "title": f"{len(docs)} more document{'s' if len(docs) > 1 else ''} asked in the buyer's terms",
                      "detail": "; ".join(d["name"] for d in docs),
                      "page": docs[0]["page"], "n": docs[0]["n"], "clause": docs[0]["clause"]})
    flags.sort(key=lambda f: (ORDER[f["level"]], f["page"] or 0))
    return {"flags": flags, "extra_documents": docs,
            "summary": {"clauses": len(clauses), "unflagged": quiet,
                        "high": sum(f["level"] == HIGH for f in flags),
                        "unread_attachment": any(f["kind"] == "unread_attachment" for f in flags)}}


def count_by_kind(parsed_list):
    """Across many tenders: how many carry each flag title. For the dashboard."""
    counts = {}
    for p in parsed_list:
        keys = {(f["kind"], f["level"], "More documents asked in the buyer's terms" if f["kind"] == "extra_document"
                 else re.sub(r"\d[\d.]*", "N", f["title"])) for f in read_atc(p)["flags"]}
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
    return [{"kind": k, "level": lv, "title": t, "tenders": n}
            for (k, lv, t), n in sorted(counts.items(), key=lambda kv: (ORDER[kv[0][1]], -kv[1]))]


if __name__ == "__main__":
    import json
    import sys

    from tender_agent.parse import parse

    print(json.dumps(read_atc(parse(sys.argv[1])), indent=1, ensure_ascii=False))
