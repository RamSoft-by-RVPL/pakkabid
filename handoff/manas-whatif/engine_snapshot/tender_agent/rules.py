"""Eligibility verdict for one parsed GeM bid against one company profile.

Plain arithmetic and lookups only, so every status can be traced to a number
in the bid and a number in the profile. Nothing here guesses: when the profile
lacks the fact a condition needs, the status is "review", never "pass".
"""
import math
from datetime import datetime

UDYAM = "Udyam (MSE) certificate"
DPIIT = "DPIIT startup certificate"
EMD_PROOF = "EMD payment proof"
LOCAL_CONTENT = "Local content certificate (Make in India)"
BIS = "BIS licence"

PROOF = {
    "Bidder Turnover": "Audited balance sheets for the last 3 years, or a CA certificate of turnover",
    "Experience Criteria": "Past government contracts with delivery acceptance certificates (CRAC)",
    "Past Performance": "Contracts proving the quantity supplied in one financial year",
    "OEM Authorization Certificate": "Authorisation letter from the manufacturer of the offered product",
    "OEM Annual Turnover": "The manufacturer's audited balance sheets or CA certificate",
}


def _relaxes(value, what):
    return value in (what, "experience_and_turnover")


def _rupees(n):
    """Indian digit grouping: 1234567 -> 12,34,567."""
    s = str(int(round(n)))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head] + groups + [tail])


def _clause(parsed, field):
    c = parsed.get("clauses", {}).get(field)
    return (c["text"], c["page"]) if c else ("", None)


def _check(parsed, cid, name, field, required, company, status, reason, clause_field=None):
    src = parsed["sources"].get(field, {})
    text, clause_page = _clause(parsed, clause_field or field)
    return {
        "id": cid, "name": name, "required": required, "company": company,
        "status": status, "reason": reason,
        "page": src.get("page"),
        "clause": f'{src.get("label", "")}: {src.get("text", "")}' if src else "",
        "clause_text": text, "clause_page": clause_page,
    }


def _end_date(parsed):
    """(end, extended). The GeM listing date wins over the PDF, which is not reissued on extension."""
    pdf = parsed["fields"].get("end_date")
    live = (parsed.get("live") or {}).get("end_date")
    if not (pdf or live):
        return None, False
    printed = parsed["fields"].get("pdf_end_date") or pdf
    return datetime.fromisoformat(live or pdf), (live or pdf) != printed


def _relaxation(parsed, profile, what):
    """Returns (who, field) when the bid relaxes `what` for this kind of firm."""
    f = parsed["fields"]
    if profile.get("is_mse") and _relaxes(f.get("mse_relaxation"), what):
        return "an MSE", "mse_relaxation"
    if profile.get("is_startup") and _relaxes(f.get("startup_relaxation"), what):
        return "a DPIIT startup", "startup_relaxation"
    return None, None


def _threshold(parsed, profile, cid, name, field, what, have, unit):
    need = parsed["fields"].get(field)
    if need is None:
        return None
    required = f"{need:g} {unit}"
    company = "not given" if have is None else f"{have:g} {unit}"
    if have is not None and have >= need:
        return _check(parsed, cid, name, field, required, company, "pass",
                      f"{have:g} {unit} meets the {need:g} {unit} asked.")
    who, relax_field = _relaxation(parsed, profile, what)
    if who:
        return _check(parsed, cid, name, field, required, company, "exempt",
                      f"Below the figure asked, but this bid relaxes {name.lower()} for {who}. Upload the certificate that proves it.",
                      relax_field)
    if have is None:
        return _check(parsed, cid, name, field, required, company, "review",
                      "The company profile does not give this figure.")
    return _check(parsed, cid, name, field, required, company, "fail",
                  f"{have:g} {unit} is below the {need:g} {unit} asked, and this bid gives no relaxation that covers this firm.")


def _checks(parsed, profile, today):
    f = parsed["fields"]
    out = []

    end, extended = _end_date(parsed)
    if end:
        left = end - today
        when = end.strftime("%d %b %Y, %H:%M")
        now = today.strftime("%d %b %Y")
        note = " Extended by corrigendum: the PDF still prints the old date." if extended else ""
        if left.total_seconds() > 0:
            out.append(_check(parsed, "deadline", "Bid still open", "end_date", when, now, "pass",
                              f"{left.days} days and {left.seconds // 3600} hours left.{note}"))
        elif parsed.get("live"):
            out.append(_check(parsed, "deadline", "Bid still open", "end_date", when, now, "fail",
                              "The bid has closed on GeM."))
        else:
            out.append(_check(parsed, "deadline", "Bid still open", "end_date", when, now, "review",
                              "The end date printed in this PDF has passed. Buyers often extend bids by corrigendum without reissuing the PDF, so check the live date on GeM."))

    out.append(_threshold(parsed, profile, "turnover", "Bidder turnover", "min_turnover_lakh", "turnover",
                          profile.get("avg_turnover_lakh"), "lakh"))
    out.append(_threshold(parsed, profile, "experience", "Past experience", "experience_years", "experience",
                          profile.get("experience_years"), "years"))

    if f.get("oem_turnover_lakh") is not None:
        need = f["oem_turnover_lakh"]
        if profile.get("is_oem"):
            # The relaxation clause extends to OEM turnover only when the bidder is itself the OEM.
            out.append(_threshold(parsed, profile, "oem_turnover", "OEM turnover", "oem_turnover_lakh", "turnover",
                                  profile.get("avg_turnover_lakh"), "lakh"))
        else:
            have = profile.get("oem_turnover_lakh")
            company = "not given" if have is None else f"{have:g} lakh (your OEM)"
            if have is None:
                status, reason = "review", "You are a reseller: the manufacturer you sell for must show this turnover. Ask it for a certificate."
            elif have >= need:
                status, reason = "pass", f"Your OEM's {have:g} lakh meets the {need:g} lakh asked."
            else:
                status, reason = "fail", f"Your OEM's {have:g} lakh is below the {need:g} lakh asked."
            out.append(_check(parsed, "oem_turnover", "OEM turnover", "oem_turnover_lakh",
                              f"{need:g} lakh", company, status, reason))

    pct, qty = f.get("past_performance_pct"), f.get("quantity")
    if pct is not None and qty:
        need = math.ceil(pct * qty / 100)
        have = profile.get("max_similar_qty_one_year")
        required = f"{need} units in one year ({pct:g}% of {qty})"
        if have is None:
            status, company = "review", "not given"
            reason = "The profile does not give the largest quantity of similar goods supplied to government in one year. The MSE and startup relaxation does not cover this condition."
        elif have >= need:
            status, company, reason = "pass", f"{have} units", f"{have} units supplied in one year meets the {need} asked."
        else:
            status, company = "fail", f"{have} units"
            reason = f"{have} units in the best year is below the {need} asked. The MSE and startup relaxation does not cover this condition."
        out.append(_check(parsed, "past_performance", "Past performance", "past_performance_pct",
                          required, company, status, reason))

    if f.get("mii_only_local"):
        need = f.get("local_content_class2_pct") or 20
        have = profile.get("local_content_pct")
        if have is None:
            status, company, reason = "review", "not given", "Only Class 1 and Class 2 local suppliers may bid. The profile does not give the local content share."
        elif have >= need:
            status, company, reason = "pass", f"{have:g}%", f"{have:g}% local content clears the {need}% floor for a Class 2 local supplier."
        elif profile.get("is_mse"):
            status, company, reason = "review", f"{have:g}%", f"{have:g}% is below the {need}% floor, but the clause lets eligible MSEs take part. The buyer decides."
        else:
            status, company, reason = "fail", f"{have:g}%", f"{have:g}% local content is below the {need}% floor for a Class 2 local supplier."
        out.append(_check(parsed, "local_content", "Make in India local content", "mii_only_local",
                          f"at least {need}%", company, status, reason))

    if f.get("bis_required"):
        have = profile.get("has_bis")
        if have is None:
            have = BIS in (profile.get("documents") or []) or None
        status = "review" if have is None else "pass" if have else "fail"
        reason = {"review": "The profile does not say whether the firm holds a BIS licence for this product.",
                  "pass": "The firm holds a BIS licence.",
                  "fail": "The product must carry the BIS Standard Mark and the firm has no licence."}[status]
        out.append(_check(parsed, "bis", "BIS licence", "bis_required", "BIS licence for the product",
                          "not given" if have is None else "held" if have else "not held", status, reason))

    return [c for c in out if c]


def _held(profile):
    held = {d.strip().lower() for d in profile.get("documents") or []}
    if profile.get("is_mse") and profile.get("udyam_no"):
        held.add(UDYAM.lower())
    if profile.get("is_startup") and profile.get("dpiit_no"):
        held.add(DPIIT.lower())
    return held


def emd_exempt(profile):
    """The bid's own EMD clause exempts MSEs only when they make the goods; traders are excluded."""
    return bool(profile.get("is_mse") and profile.get("is_oem"))


def _documents(parsed, profile, checks, emd_waived):
    f = parsed["fields"]
    held = _held(profile)
    status_of = {c["id"]: c["status"] for c in checks}
    page = parsed["sources"].get("documents_required", {}).get("page")
    out, seen = [], set()

    def add(name, proof, pg, note="", stands_in=None):
        if name in seen:
            return
        seen.add(name)
        have = name.lower() in held or (stands_in and stands_in.lower() in held)
        out.append({"name": name, "status": "have" if have else "missing", "page": pg, "proof": proof, "note": note})

    relaxed_by = {"Bidder Turnover": "turnover", "Experience Criteria": "experience", "OEM Annual Turnover": "oem_turnover"}
    for token in f.get("documents_required") or []:
        cid = relaxed_by.get(token)
        if cid and status_of.get(cid) == "exempt":
            cert = UDYAM if profile.get("is_mse") else DPIIT
            add(token, cert, page, f"Relaxed for this firm: upload the {cert} in place of this document.", stands_in=cert)
        elif token == "OEM Authorization Certificate" and profile.get("is_oem"):
            add(token, "You are the manufacturer: upload a self-declaration on your letterhead", page)
        elif "ATC" in token or "BoQ" in token:
            add(token, "Named in the buyer's extra terms for this bid", page, "Specific to this bid, so it is never on file. Read the buyer's terms.")
        else:
            add(token, PROOF.get(token, token), page)

    if f.get("emd_amount"):
        pg = parsed["sources"]["emd_amount"]["page"]
        if emd_waived:
            add(UDYAM, "Udyam registration certificate", pg, "Proves the EMD exemption for an MSE manufacturer.")
        else:
            add(EMD_PROOF, f"Proof of paying Rs {_rupees(f['emd_amount'])}", pg, "Paid for this bid, so it is never on file.")
    if f.get("mii_only_local") or f.get("mii_purchase_pref"):
        add(LOCAL_CONTENT, "OEM certificate of local content percentage and where the value is added",
            parsed["sources"].get("mii_only_local", parsed["sources"].get("mii_purchase_pref", {})).get("page"),
            "" if f.get("mii_only_local") else "Needed only to claim the Make in India purchase preference.")
    if f.get("bis_required"):
        add(BIS, "BIS licence for the offered product", parsed["sources"]["bis_required"]["page"])
    return out


def _warn(parsed, level, title, detail, field, clause_field=None):
    src = parsed["sources"].get(field, {})
    text, _ = _clause(parsed, clause_field or field)
    return {"level": level, "title": title, "detail": detail, "page": src.get("page"),
            "clause": text or (f'{src.get("label", "")}: {src.get("text", "")}' if src else "")}


def _warnings(parsed, profile, documents, today, flags):
    f = parsed["fields"]
    out = []

    end, extended = _end_date(parsed)
    if end:
        left = end - today
        if left.total_seconds() >= 0 and left.days <= 5:
            detail = f"Bid end: {end.strftime('%d %b %Y, %H:%M')}. GeM takes no late bids."
            if extended:
                detail += " The date was extended by corrigendum, so read the corrigendum too: it can change terms."
            out.append(_warn(parsed, "high" if left.days <= 2 else "medium",
                             f"Closes in {left.days} days" if left.days else "Closes today", detail, "end_date"))

    if f.get("emd_amount"):
        amount = _rupees(f["emd_amount"])
        override = next((x for x in flags if x["kind"] == "exemption_override" and _about_deposit(x)), None)
        if override:
            out.append({"level": "high", "title": f"EMD of Rs {amount} must be paid: the buyer's terms cancel the exemption",
                        "detail": override["title"] + ". " + override.get("detail", ""),
                        "page": override.get("page"), "clause": override.get("clause", "")})
        elif emd_exempt(profile):
            out.append(_warn(parsed, "info", f"EMD of Rs {amount} is waived for you",
                             "MSE manufacturers are exempt. The exemption fails without the Udyam certificate uploaded with the bid.",
                             "emd_amount"))
        else:
            why = ("You are an MSE but a trader, and the clause excludes traders from the exemption."
                   if profile.get("is_mse") else "A bid without the deposit or a valid exemption document is rejected.")
            out.append(_warn(parsed, "high", f"EMD of Rs {amount} must be paid with the bid", why, "emd_amount"))

    if f.get("epbg_pct"):
        detail = f"Bank guarantee due after award, held for {f.get('epbg_months') or '?'} months."
        if f.get("estimated_value"):
            detail += f" On the estimated value that is about Rs {_rupees(f['estimated_value'] * f['epbg_pct'] / 100)} blocked."
        out.append(_warn(parsed, "medium", f"Performance guarantee of {f['epbg_pct']:g}% if you win", detail, "epbg_pct"))

    turnover = profile.get("avg_turnover_lakh")
    if f.get("estimated_value") and turnover and f["estimated_value"] > turnover * 100000:
        out.append(_warn(parsed, "medium", "This order is larger than your yearly turnover",
                         f"Estimated value Rs {_rupees(f['estimated_value'])} against a turnover of Rs {_rupees(turnover * 100000)}. Check working capital before bidding.",
                         "estimated_value"))

    if f.get("delivery_days") and f["delivery_days"] <= 15:
        out.append(_warn(parsed, "medium", f"Delivery in {f['delivery_days']} days",
                         "Late delivery draws liquidated damages under GeM terms. Confirm stock before bidding.",
                         "delivery_days"))

    missing = [d["name"] for d in documents if d["status"] == "missing"]
    if missing:
        out.append(_warn(parsed, "high", f"{len(missing)} of {len(documents)} documents not on file",
                         "Missing: " + "; ".join(missing) + ". A bid with a document missing is rejected at technical evaluation.",
                         "documents_required"))

    if f.get("ra_enabled"):
        out.append(_warn(parsed, "info", "Reverse auction follows the bid",
                         "Qualified bidders can undercut each other after opening. Decide your floor price first.",
                         "ra_enabled"))
    if f.get("mse_purchase_pref") and profile.get("is_mse") and profile.get("is_oem"):
        out.append(_warn(parsed, "info", "MSE purchase preference applies to you",
                         "If your price is within the stated band of the lowest bid you may match it and take part of the order.",
                         "mse_purchase_pref"))
    if (f.get("turnover_basis") or "").startswith("GeM verified"):
        out.append(_warn(parsed, "info", "Turnover is read from your GeM profile",
                         "The buyer uses the GeM-verified figure, so the profile must be current before you bid.",
                         "turnover_basis"))
    attachment = next((x for x in flags if x["kind"] == "unread_attachment"), None)
    if attachment:
        out.append({"level": "high", "title": "The buyer linked a separate terms file that is not in this PDF",
                    "detail": "Nothing here has read it. It can add conditions that change this verdict, so open it on GeM before bidding.",
                    "page": attachment.get("page"), "clause": attachment.get("clause", "")})
    elif parsed.get("atc"):
        pages = sorted({c["page"] for c in parsed["atc"]})
        out.append({"level": "info", "title": f"The buyer added {len(parsed['atc'])} extra terms",
                    "detail": "Free-text terms can add certificates, penalties or rejection grounds beyond the table above.",
                    "page": pages[0], "clause": ""})
    return out


def _buyer_flags(parsed):
    """Flags from the buyer's free-text terms, when the ATC reader is installed."""
    try:
        from tender_agent.atc import read_atc
    except ImportError:
        return []
    return read_atc(parsed)["flags"]


def _about_deposit(flag):
    text = (flag.get("title", "") + " " + flag.get("clause", "")).lower()
    return "deposit" in text or "emd" in text


def _apply_buyer_terms(checks, flags):
    """The buyer's own clause outranks the standard table: an exemption it cancels
    drops to review, and a restriction the profile cannot answer becomes a review check."""
    for flag in flags:
        if flag["kind"] == "exemption_override" and not _about_deposit(flag):
            for c in checks:
                if c["status"] == "exempt":
                    c["status"] = "review"
                    c["reason"] = (f"The standard table relaxes this, but the buyer's extra terms on page {flag.get('page')} "
                                   f"say otherwise: {flag['title']}. The buyer decides.")
        if flag["kind"] == "eligibility" and flag["level"] == "high":
            checks.append({"id": "buyer_terms", "name": flag["title"], "required": flag.get("detail", ""),
                           "company": "not in the profile", "status": "review",
                           "reason": "A restriction from the buyer's extra terms that the profile cannot answer.",
                           "page": flag.get("page"), "clause": flag.get("clause", ""),
                           "clause_text": flag.get("clause", ""), "clause_page": flag.get("page")})


def evaluate(parsed, profile, today=None):
    today = today or datetime.now()
    flags = _buyer_flags(parsed)
    checks = _checks(parsed, profile, today)
    _apply_buyer_terms(checks, flags)
    emd_waived = emd_exempt(profile) and not any(
        x["kind"] == "exemption_override" and _about_deposit(x) for x in flags)
    documents = _documents(parsed, profile, checks, emd_waived)
    statuses = {c["status"] for c in checks}
    if "fail" in statuses:
        verdict = "not_eligible"
    elif "review" in statuses:
        verdict = "needs_review"
    elif "exempt" in statuses:
        verdict = "eligible_with_exemption"
    else:
        verdict = "eligible"
    return {
        "verdict": verdict,
        "checks": checks,
        "documents": documents,
        "warnings": _warnings(parsed, profile, documents, today, flags),
        "evaluated_at": today.isoformat(timespec="minutes"),
    }


def portfolio(parsed_list, profile, today=None):
    """One row per tender plus knock-out counts: the data behind the dashboard."""
    today = today or datetime.now()
    rows, knockouts, verdicts = [], {}, {}
    for parsed in parsed_list:
        result = evaluate(parsed, profile, today)
        failed = [c["name"] for c in result["checks"] if c["status"] == "fail"]
        for name in failed:
            knockouts[name] = knockouts.get(name, 0) + 1
        verdicts[result["verdict"]] = verdicts.get(result["verdict"], 0) + 1
        f = parsed["fields"]
        rows.append({
            "bid_no": parsed["bid_no"], "file": parsed["file"], "item_category": f.get("item_category"),
            "organisation": f.get("organisation"), "end_date": (parsed.get("live") or {}).get("end_date") or f.get("end_date"),
            "verdict": result["verdict"], "failed": failed,
            "exempt": [c["name"] for c in result["checks"] if c["status"] == "exempt"],
            "emd_amount": f.get("emd_amount"), "emd_exempt": bool(f.get("emd_amount")) and emd_exempt(profile),
            "missing_documents": sum(d["status"] == "missing" for d in result["documents"]),
        })
    return {"rows": rows, "verdicts": verdicts,
            "knockouts": dict(sorted(knockouts.items(), key=lambda kv: -kv[1]))}
