"""Buyer-added terms (ATC) -> flags and extra documents, each with its page and sentence.

No AI model here either. Two readers work together:

1. The rules below: across the tenders we pulled, buyers keep to a set of clause types,
   each a pattern, a level and a plain title.
2. The wording reader (tender_agent.meaning) for every sentence: it mends split words
   first, then works out whose fate the sentence decides, will or may, and what a "not"
   applies to. It keeps the rules honest ("bid will NOT be rejected" no longer raises a
   rejection, "may be rejected" is not a certain one, goods rejected after delivery are not
   a bid rejection) and it flags the rule-setting sentences no pattern covers, using the
   sentence's own words, marked how="wording".

summary["unflagged"] counts the clauses neither reader found anything in, so nothing is
claimed as read that was not.
"""
import copy
import hashlib
import json
import os
import re
import threading
from pathlib import Path
import unicodedata

from tender_agent import meaning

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
    r"|substandard|defect\w* \w* will be rejected|(?:supply|lot|stores|consignment) will be rejected", re.I)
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


def _attached(parsed):
    """Clause-shaped text of the buyer's separate terms file, if it has been fetched."""
    try:
        from tender_agent import attachments
        return attachments.clauses(parsed["file"]) if parsed.get("file") else ([], [])
    except Exception:
        return [], []


def _attachment_flag(flag, files):
    """Rewrite the 'separate terms file' flag to say what was done with the file."""
    pages = sum(f["pages"] for f in files)
    unread = sum(f["unread"] for f in files)
    ocr = sum(f["ocr"] for f in files)
    if unread == pages:
        return flag
    if unread:
        return {**flag, "title": f"Buyer's attached terms file: {unread} of {pages} pages could not be read",
                "detail": "The readable pages were checked. Open the file on GeM for the rest."}
    how = f"{ocr} of them scanned and read by OCR, so check those against the file" if ocr else "typed text"
    return {**flag, "level": MEDIUM if ocr else INFO, "kind": "attachment_read",
            "title": f"Buyer's attached terms file was read ({pages} page{'s' if pages > 1 else ''})",
            "detail": f"Fetched from the link in the bid; {how}. Its flags are marked 'attached file'."}


def _by_wording(sense, s, shown, where, seen, docs, seen_docs, read):
    """A flag for a sentence no pattern caught, built only from its own words. None when it sets no rule."""
    k, trig = sense["kind"], sense["trigger"]
    dtype, words = sense["demand"] or (None, None)
    # a heading ("1.1.13 Penalty for Delay in Supply") or a spec line sets no rule by itself
    if len(s.split()) < 6 or re.match(r"^\(?\d+(?:[.\s]\d+)*\)?\s+[A-Z][^.:]{0,60}(?::\s*[.\s]*)?$", s):
        return None
    if k == "requirement" and dtype == "document" and not re.search(
            r"certificate|copy|copies|document|letter|declaration|undertaking|statement|balance sheet|return|report|"
            r"licen[cs]e|authori[sz]ation|registration|proof|receipt|affidavit|purchase order|work order|data ?sheet|"
            r"brochure|catalogue|specification|sample|drawing|pan|gst|itr|audited|invoice|test", words or "", re.I):
        dtype = "obligation"  # "furnished along with the bid": no document named
    quote = s if len(s) <= 320 else s[:317] + "..."
    clip = meaning._clip
    if k in ("benefit", "benefit_withdrawn", "penalty"):
        # a numbered list run together ("7 Affidavit ... 10 As per GeM GTC benefit of EMD ..."): name the item that says it
        items = re.split(r"\s(?=\d{1,2}\s+[A-Z])", s)
        pick = next((x for x in items if re.search(meaning.BENEFIT if k != "penalty" else meaning.PENALTY, x, re.I)), None)
        if pick and len(items) > 1:
            s = re.sub(r"^\d{1,2}\s+", "", pick.strip())
    if k == "requirement" and dtype == "document":
        name = clip(words, 90)
        if name.lower() not in seen_docs:
            seen_docs.add(name.lower())
            docs.append({"name": name, **where, "clause": quote, "how": "wording"})
        read["wording"] += 1
        return None
    if k == "requirement" and dtype == "obligation" or k in ("goods_rejected", "discretion", "declaration"):
        read["routine"] += 1
        return None
    if k == "not_rejected":
        read["lenient"] += 1
        level, kind, title = INFO, "lenient", "Buyer says a bid will not be rejected for this"
        detail = "In the bidder's favour. Read from the sentence's wording."
    elif k in ("reject", "may_reject"):
        verb = "will" if k == "reject" else "may"
        level, kind = (HIGH if k == "reject" else MEDIUM), "disqualifier"
        title = f"Bid {verb} be rejected {trig}" if trig else f"Bid {verb} be rejected: {clip(s, 80)}"
        detail = "Read from the sentence's wording, not a fixed pattern."
    elif k == "document_rejected":
        level, kind, title = MEDIUM, "disqualifier", f"Buyer will not accept: {clip(s, 90)}"
        detail = "A rule about the form of a document. Read from the sentence's wording."
    elif k == "requirement" and dtype == "eligibility":
        level, kind, title = HIGH, "eligibility", f"Buyer's condition: {clip(words, 100)}"
        detail = "A condition on who may bid, found by reading the sentence. Check that the firm meets it."
    elif k == "benefit_withdrawn":
        # a warning only: unlike the exemption_override patterns, it does not change the checks or the deposit
        level, kind, title = MEDIUM, "benefit_withdrawn", f"Buyer's terms may take back a benefit: {clip(s, 90)}"
        detail = "A relaxation the standard table gives may not apply here. Read from the sentence's wording; check it."
    elif k == "benefit":
        level, kind, title = INFO, "benefit", f"In the bidder's favour: {clip(s, 90)}"
        detail = "Read from the sentence's wording."
    elif k == "penalty":
        level, kind, title = MEDIUM, "penalty", f"Cost or penalty on the seller: {clip(s, 90)}"
        detail = "Read from the sentence's wording, not a fixed pattern."
    else:
        return None
    read["wording"] += 1
    if title in seen:
        return None
    seen.add(title)
    return {"level": level, "kind": kind, "title": title, "detail": detail, **where,
            "clause": shown if len(shown) <= 320 else shown[-320:], "how": "wording",
            "impact": sense["impact"], "impact_label": sense["impact_label"]}


_memo = {}


def read_atc(parsed):
    """Memoised front of _read: the dashboard asks for all 60 tenders on every profile change,
    and the attached files run to hundreds of pages."""
    try:
        from tender_agent import attachments
        files = tuple((p.name, p.stat().st_mtime) for p in attachments.stored(parsed.get("file") or "-"))
    except Exception:
        files = ()
    atc = parsed.get("atc") or []
    texts = hashlib.md5(json.dumps([c.get("text") for c in atc]).encode()).hexdigest()
    key = f'{parsed.get("file")}|{len(atc)}|{texts}|{files}'
    if key not in _memo:
        _memo[key] = _read(parsed)
    return copy.deepcopy(_memo[key])


def _code_stamp():
    """Changes when the code that reads clauses changes, so a reading kept on disk is not used after it."""
    h = hashlib.md5()
    for f in ("atc.py", "meaning.py"):
        h.update(Path(__file__).with_name(f).read_bytes())
    return h.hexdigest()[:12]


def load_memo(path):
    """Readings kept from the last run, so a restart does not read every tender's clauses again."""
    try:
        d = json.loads(Path(path).read_text())
        if d.get("stamp") == _code_stamp():
            _memo.update(d.get("memo") or {})
    except (OSError, ValueError, AttributeError):
        pass


def save_memo(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")  # two saves at once must not mix
    tmp.write_text(json.dumps({"stamp": _code_stamp(), "memo": dict(_memo)}))
    tmp.replace(path)


def _read(parsed):
    """parsed is parse()'s output. Returns {"flags", "extra_documents", "summary"}.

    flags carry the same keys as the rules engine's warnings, plus kind and n (the
    clause number), so they can be appended to result["warnings"] as they are.
    A flag found in the buyer's attached file has page None and carries file and
    file_page instead, since its page is not a page of the bid PDF.
    """
    flags, docs, seen, seen_docs, quiet = [], [], set(), set(), 0
    read = {"wording": 0, "lenient": 0, "routine": 0}
    clauses = parsed.get("atc") or []
    attached, files = _attached(parsed)
    extra = meaning.words_of(f'{c.get("heading", "")} {c.get("text", "")}' for c in clauses + attached)
    for c in clauses + attached:
        hit = False
        where = {"page": c.get("page"), "n": c.get("n")}
        if c.get("file"):
            where.update(file=c["file"], file_page=c["file_page"], source="attached file")
        prev = ""
        for raw in _sentences(_clean(f'{c.get("heading", "")}. {c.get("text", "")}'.lstrip(". "))):
            sense = meaning.read(raw, extra)
            s = _clean(sense["text"])  # split words mended, so the patterns see "physical", not "physi cal"
            kinds = set()
            # "Failure to do so ..." says nothing alone, so a short sentence is quoted with the one before it
            shown, prev = (f"{prev} {s}" if prev and len(s) < 100 else s), s
            for kind, level, title, pat, detail in _RULES:
                m = pat.search(s)
                if not m or kind in kinds or (title in FALLBACK and kinds):
                    continue
                if kind == "disqualifier" and NOT_A_BID_REJECTION.search(s):
                    continue
                if kind == "disqualifier" and sense["kind"] in ("not_rejected", "discretion", "goods_rejected"):
                    continue  # the words are there but the sentence says the opposite, or is about goods
                if kind == "disqualifier" and sense["kind"] == "may_reject" and level == HIGH:
                    # "liable to be rejected" is how GeM terms state a hard rule; "may/can be rejected" leaves it
                    # to the buyer, so that wording is one step softer
                    if re.search(r"\b(?:may|might|can|could)\b(?:\s+\w+){0,3}\s+(?:be\s+)?reject", s, re.I):
                        level = MEDIUM
                        detail = f"{detail} Worded as 'may be rejected': the buyer can choose."
                kinds.add(kind)
                hit = True
                title = _fill(title, m)
                if title in seen:
                    continue
                seen.add(title)
                flags.append({"level": level, "kind": kind, "title": title, "detail": detail,
                              **where, "clause": _quote(shown, m) if shown is s else shown[-320:],
                              "impact": sense["impact"], "impact_label": sense["impact_label"]})
            named = False
            for name, pat in _DOCS:
                m = pat.search(s)
                # a sentence that withdraws a benefit names the certificate without asking for it
                if not m or "exemption_override" in kinds:
                    continue
                hit = named = True
                name = _fill(name, m)
                if name not in seen_docs:
                    seen_docs.add(name)
                    docs.append({"name": name, **where, "clause": _quote(s, m)})
            if not kinds:
                before = dict(read)
                # a document a fixed pattern already named is not listed a second time in other words
                got = _by_wording(sense, s, shown, where, seen, [] if named else docs, seen_docs, read)
                if got:
                    flags.append(got)
                hit = hit or bool(got) or read != before
        quiet += not hit and not c.get("file")

    if files:
        flags = [_attachment_flag(f, files) if f["kind"] == "unread_attachment" else f for f in flags]
    if docs:
        first = docs[0]
        flags.append({"level": MEDIUM, "kind": "extra_document",
                      "title": f"{len(docs)} more document{'s' if len(docs) > 1 else ''} asked in the buyer's terms",
                      "detail": "; ".join(d["name"] for d in docs),
                      **{k: v for k, v in first.items() if k != "name"}})
    flags.sort(key=lambda f: (ORDER[f["level"]], f["page"] or 999, f.get("file_page") or 0))
    return {"flags": flags, "extra_documents": docs,
            "summary": {"clauses": len(clauses), "unflagged": quiet, "by_wording": read["wording"],
                        "not_rejected": read["lenient"], "routine": read["routine"],
                        "high": sum(f["level"] == HIGH for f in flags),
                        "unread_attachment": any(f["kind"] == "unread_attachment" for f in flags),
                        "attachments": files}}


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
