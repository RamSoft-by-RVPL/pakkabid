"""Eligibility verdict for one parsed GeM bid against one company profile.

Plain arithmetic and lookups only, so every status can be traced to a number
in the bid and a number in the profile. Nothing here guesses: when the profile
lacks the fact a condition needs, the status is "review", never "pass".
"""
import math
import re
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
# a service bid proves past work, not deliveries: no CRAC is issued for guarding or cleaning
PROOF_SERVICE = {
    "Experience Criteria": "Past contracts for similar services, with work orders and completion or performance certificates",
    "Past Performance": "Work orders and completion certificates for similar services",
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
                      f"Below the figure asked, but this bid relaxes {name if name.startswith('OEM') else name.lower()} for {who}. Upload the certificate that proves it.",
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
    exp = _threshold(parsed, profile, "experience", "Past experience", "experience_years", "experience",
                     profile.get("experience_years"), "years")
    if exp and exp["status"] == "fail" and not profile.get("is_oem"):
        # The clause counts "the Bidder or its OEM", so a reseller can stand on the maker's record.
        need, theirs = f["experience_years"], profile.get("oem_experience_years")
        if theirs is None:
            exp.update(status="review", reason=f"Your own {profile['experience_years']:g} years are below the {need:g} asked, but the clause also counts your OEM's supply record. Ask the manufacturer for contracts covering {need:g} years.")
        elif theirs >= need:
            exp.update(status="pass", company=f"{theirs:g} years (your OEM)",
                       reason=f"Your own record is short, but your OEM's {theirs:g} years meet the {need:g} asked. Upload the OEM's contracts.")
        else:
            exp.update(company=f"{profile['experience_years']:g} years, OEM {theirs:g} years",
                       reason=f"The clause counts the bidder or its OEM. Your {profile['experience_years']:g} years and your OEM's {theirs:g} are both below the {need:g} asked, and no relaxation covers this firm.")
    out.append(exp)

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
        required = f"{need} {'unit' if need == 1 else 'units'} in one year ({pct:g}% of {qty})"
        if have is None:
            status, company = "review", "not given"
            reason = "The profile does not give the largest quantity of similar goods supplied to government in one year. The MSE and startup relaxation does not cover this condition."
        elif have >= need:
            status, company, reason = "pass", f"{have} units", f"{have} units supplied in one year meets the {need} asked."
        else:
            status, company = "fail", f"{have} units"
            reason = f"{have} units in the best year is below the {need} asked. The MSE and startup relaxation does not cover this condition."
            theirs = profile.get("oem_max_similar_qty_one_year")
            if not profile.get("is_oem") and (theirs is None or theirs >= need):
                # Same wording as experience: "the Bidder or its OEM".
                status = "review" if theirs is None else "pass"
                reason = (f"Your own {have} units are below the {need} asked, but the clause also counts your OEM's supplies. Ask the manufacturer for its contracts."
                          if theirs is None else f"Your OEM's {theirs} units in one year meet the {need} asked. Upload the OEM's contracts.")
        out.append(_check(parsed, "past_performance", "Past performance", "past_performance_pct",
                          required, company, status, reason))

    if f.get("pac_make_model"):
        make = f["pac_make_model"]
        said = " ".join([str(profile.get("sells") or "")] + [str(p.get("name")) for p in profile.get("products") or [] if isinstance(p, dict)]).lower()
        first = make.split()[0].lower() if make.split() else ""
        sells_it = len(first) > 1 and first not in ("the",) and re.search(r"\b%s\b" % re.escape(first), said)
        out.append(_check(parsed, "pac", "Proprietary make and model", "pac_make_model", make,
                          "named in your products" if sells_it else "not in the profile", "pass" if sells_it else "review",
                          "Your products name this make." if sells_it else
                          f"The buyer will take only {make} (a proprietary article). Bid only if you make it or hold that maker's authorisation for this bid."))

    if f.get("govt_sellers_only"):
        is_govt = bool(profile.get("is_govt_seller"))
        out.append(_check(parsed, "govt_seller", "Government sellers only", "govt_sellers_only",
                          "a Government seller", "yes" if is_govt else "a private firm",
                          "pass" if is_govt else "fail",
                          "The firm is a Government seller." if is_govt
                          else "This bid is reserved for Government sellers. A private firm cannot take part."))

    if f.get("mse_reserved"):
        ok = bool(profile.get("is_mse") and profile.get("is_oem"))
        reason = ("The firm is an MSE and makes the product." if ok
                  else "This bid is reserved for MSEs that make the product. Resellers are shut out even if they are MSEs."
                  if profile.get("is_mse") else "This bid is reserved for Micro and Small Enterprises.")
        out.append(_check(parsed, "mse_reserved", "Reserved for MSE manufacturers", "mse_reserved", "an MSE that makes the product",
                          "yes" if ok else "an MSE reseller" if profile.get("is_mse") else "not an MSE",
                          "pass" if ok else "fail", reason))

    if f.get("mii_reserved"):
        need = f.get("local_content_class1_pct") or 50
        have = profile.get("local_content_pct")
        if have is None:
            status, company, reason = "review", "not given", "The bid is reserved for Class 1 local suppliers. The profile does not give the local content share."
        elif have >= need:
            status, company, reason = "pass", f"{have:g}%", f"{have:g}% local content meets the {need}% asked of a Class 1 local supplier."
        elif profile.get("is_mse"):
            status, company, reason = "review", f"{have:g}%", f"{have:g}% is below the {need}% asked of a Class 1 local supplier, but the clause lets eligible MSEs take part. The buyer decides."
        else:
            status, company, reason = "fail", f"{have:g}%", f"The bid is reserved for Class 1 local suppliers and {have:g}% local content is below the {need}% asked."
        out.append(_check(parsed, "local_content", "Make in India local content", "mii_reserved",
                          f"at least {need}% (Class 1 only)", company, status, reason, "mii_only_local"))
    elif f.get("mii_only_local"):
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

    out.extend(_fit_checks(parsed, profile))
    return [c for c in out if c]


def _fit_checks(parsed, profile):
    """Does the firm deal in what is asked, and can it make enough in time? Read from what the
    firm said it sells, in its own words (tender_agent.products), not from a fixed list of categories."""
    from tender_agent import products as P
    f = parsed["fields"]
    mine, item = P.from_profile(profile), f.get("item_category")
    if not item or not (mine or isinstance(profile.get("capacity"), dict)):
        return []
    out, m = [], None
    if not mine:  # a capacity but no product list (a buyer's CSV row): the quantity can still be checked
        return _capacity_check(parsed, profile, mine, None)
    m = P.match(mine, item)
    names = P.sells_text(mine)
    short = names if len(names) <= 80 else names[:77] + "..."
    why = "; ".join(m["why"][:3])
    if m["status"] == P.MATCH:
        status, company = "pass", m["product"]
        reason = f"You listed {m['product']}. {why[:1].upper() + why[1:]}." if why else f"You listed {m['product']}."
        if m["items"] > 1 and m["matched"] < m["items"]:
            reason += f" It covers {m['matched']} of the {m['items']} items in this bid; check you can quote for the rest."
            status = "review"
    elif m["status"] == P.PARTLY:
        status, company = "review", m["product"]
        reason = f"Close to {m['product']}, which you listed: {why}. Check the specification."
    else:
        status, company = "fail", short
        reason = (f"The bid asks for {item if len(item) <= 90 else item[:87] + '...'}; nothing you listed ({short}) "
                  f"is that. If the firm does deal in it, add it to what the firm sells.")
    out = [_check(parsed, "product", "Deals in what is asked", "item_category",
                  item if len(item) <= 90 else item[:87] + "...", company, status, reason)]
    return out + _capacity_check(parsed, profile, mine, m)


def _capacity_check(parsed, profile, mine, m):
    from tender_agent import products as P
    f = parsed["fields"]
    out = []
    cap, qty, days = profile.get("capacity"), f.get("quantity"), f.get("delivery_days")
    if not isinstance(cap, dict) or not cap.get("units") or not qty or (m and (m["status"] == P.NONE or m["items"] > 1)):
        return out
    made = next((p for p in mine if isinstance(p, dict) and m and p.get("name") == m["product"]), {})
    if made.get("role") == "trade" and cap.get("per"):
        return out  # a making rate says nothing about goods the firm buys in
    unit = cap.get("unit") or "units"
    can = P.capacity_in(cap, days)
    if can is None:
        status, company = "review", f"{cap['units']:g} {unit} a {cap['per']}"
        reason = "The bid gives no delivery period, so the quantity you can make in time is not known."
    else:
        can = int(can)
        per = f"{cap['units']:g} {unit} a {cap['per']}" if cap.get("per") else f"at most {cap['units']:g} {unit}"
        company = f"about {can:,} in {days} days" if cap.get("per") else per
        if can >= qty:
            status = "pass"
            reason = (f"At {per} the firm makes about {can:,} in the {days} days given; the bid asks for {qty:,}."
                      if cap.get("per") else f"The firm said it can supply {per}; the bid asks for {qty:,}.")
        else:
            trades = made.get("role") == "trade"
            if not cap.get("per"):
                status = "fail"
                reason = f"The firm said it can supply {per}; the bid asks for {qty:,}."
            elif trades or can * 2 >= qty:
                status = "review"
                reason = (f"At {per} the firm makes about {can:,} in the {days} days given, short of the {qty:,} asked. "
                          f"Stock on hand or bought-in goods can cover the gap.")
            else:
                status = "fail"
                reason = (f"At {per} the firm makes about {can:,} in the {days} days given, well short of the "
                          f"{qty:,} asked.")
    out.append(_check(parsed, "capacity", "Can supply the quantity in time", "quantity",
                      f"{qty:,} in {days} days" if days else f"{qty:,}", company, status, reason))
    return out


def _held(profile):
    held = {d.strip().lower() for d in profile.get("documents") or []}
    if profile.get("is_mse") and profile.get("udyam_no"):
        held.add(UDYAM.lower())
    if profile.get("is_startup") and profile.get("dpiit_no"):
        held.add(DPIIT.lower())
    return held


def _service_bid(parsed):
    """A bid for work (guards, cleaning, AMC), read from the item's own heading. The same test as
    bidpack._is_service: keep the two alike, or the report and the letters disagree."""
    item = str(((parsed or {}).get("fields") or {}).get("item_category") or "")
    first = re.split(r"\s,\s", re.split(r"\s-\s|\(", item)[0].lower())[0]
    if re.match(r"\s*supply\b", first) and not re.search(r"\b(?:manpower|services?)\b", first):
        return False
    return bool(re.search(r"\b(?:services?|manpower|outsourcing|hiring|amc|cmc|maintenance|repair|housekeeping)\b", first))


def emd_exempt(profile, parsed=None):
    """The bid's own EMD clause exempts an MSE that makes the goods, or that provides the service on a bid
    for services; traders are excluded. Without the bid only the maker rule can be applied."""
    return bool(profile.get("is_mse") and (profile.get("is_oem") or (parsed is not None and _service_bid(parsed))))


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
        elif token == "Bidder Turnover" and (f.get("turnover_basis") or "").startswith("GeM verified"):
            out.append({"name": token, "status": "have", "page": page,
                        "proof": "Nothing to upload: GeM reads the turnover from your GeM profile",
                        "note": "The bid says no separate turnover document is needed."})
            seen.add(token)
        elif token == "OEM Authorization Certificate" and profile.get("is_oem"):
            add(token, "You are the manufacturer: upload a self-declaration on your letterhead", page)
        elif "ATC" in token or "BoQ" in token:
            add(token, "Named in the buyer's extra terms for this bid", page, "Specific to this bid, so it is never on file. Read the buyer's terms.")
        else:
            from tender_agent import products as P
            service = P.is_service(f.get("item_category") or "")
            add(token, (service and PROOF_SERVICE.get(token)) or PROOF.get(token, token), page)

    if f.get("emd_amount"):
        pg = parsed["sources"]["emd_amount"]["page"]
        if emd_waived:
            add(UDYAM, "Udyam registration certificate", pg, "Proves the EMD exemption for an MSE manufacturer.")
        else:
            add(EMD_PROOF, f"Proof of paying Rs {_rupees(f['emd_amount'])}", pg, "Paid for this bid, so it is never on file.")
    if f.get("excel_upload"):
        add("Buyer's Excel sheet, filled in", f"Download {f['excel_upload']} from the bid on GeM, fill it and upload it",
            parsed["sources"].get("excel_upload", {}).get("page"))
    if f.get("mii_reserved") or f.get("mii_only_local") or f.get("mii_purchase_pref"):
        src = next((parsed["sources"][k] for k in ("mii_reserved", "mii_only_local", "mii_purchase_pref")
                    if k in parsed["sources"]), {})
        must = f.get("mii_reserved") or f.get("mii_only_local")
        add(LOCAL_CONTENT, "OEM certificate of local content percentage and where the value is added",
            src.get("page"), "" if must else "Needed only to claim the Make in India purchase preference.")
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
                             "Closes today" if not left.days else "Closes tomorrow" if left.days == 1 else f"Closes in {left.days} days", detail, "end_date"))

    if f.get("emd_amount"):
        amount = _rupees(f["emd_amount"])
        override = next((x for x in flags if x["kind"] == "exemption_override" and _about_deposit(x)), None)
        if override:
            out.append({"level": "high", "title": f"EMD of Rs {amount} must be paid: the buyer's terms cancel the exemption",
                        "detail": override["title"] + ". " + override.get("detail", ""),
                        "page": override.get("page"), "clause": override.get("clause", "")})
        elif emd_exempt(profile, parsed):
            who = "MSE manufacturers" if profile.get("is_oem") else "MSE service providers"
            out.append(_warn(parsed, "info", f"EMD of Rs {amount} is waived for you",
                             who + " are exempt. The exemption fails without the Udyam certificate uploaded with the bid.",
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

    if f.get("pac_make_model"):
        out.append({"level": "high", "title": "Only one make and model is accepted",
                    "detail": f"The buyer holds a proprietary article certificate for {f['pac_make_model']}. Bid only if you sell exactly that.",
                    "page": None, "clause": ""})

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
        if f.get("mse_pref_buyer_state_only"):
            out.append(_warn(parsed, "info", "MSE purchase preference only for firms from the buyer's state",
                             "The preference goes to MSEs from the state of the buying office. A firm from another state bids without it.",
                             "mse_purchase_pref"))
        else:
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


def _buyer_terms(parsed):
    """The buyer's free-text terms read by the ATC reader, when it is installed: (flags, extra documents)."""
    try:
        from tender_agent.atc import read_atc
    except ImportError:
        return [], []
    r = read_atc(parsed)
    return r["flags"], r.get("extra_documents") or []


def _buyer_flags(parsed):
    return _buyer_terms(parsed)[0]


# papers only a licensing body can give: a firm cannot sign these itself, so a missing one is worth a look
LICENCE = (r"licen[cs]e|\bGMP\b|\bISO ?\d{4,5}|registration certificate|certificate of registration|\bBIS\b|FSSAI|"
           r"\bdrug|NABL|CDSCO|type test|test (?:report|certificate)|empanel\w*|malicious code|accreditation|"
           r"\bBEE\b|\bPESO\b|\bCPRI\b|\bRDSO\b|\bDGQA\b|approval certificate")
SIGNED_BY_FIRM = r"^(?:undertaking|declaration|affidavit|bid security|self[- ]declaration|letter)"


def _licence_check(docs, profile):
    """One check for the licences and certificates the buyer's terms ask for, against the papers on file."""
    norm = lambda t: re.sub(r"licen[cs]e", "licence", str(t).lower())
    on_file = [norm(d) for d in profile.get("documents") or []]
    plain = {"valid", "copy", "copies", "certificate", "certificates", "licence", "with", "from", "principal", "issued",
             "self", "attested", "bidder", "firm", "required", "should", "must", "submitted", "upload"}

    def held(name, tag):
        # the same kind of paper: its tag and, when the name says more, one of its other words ("manufacturing")
        want = set(re.findall(r"[a-z]{4,}", norm(name))) - plain - set(tag.split())
        return any(tag in d and (not want or want & set(re.findall(r"[a-z]{4,}", d))) for d in on_file)
    asked, missing = [], []
    for d in docs:
        name = re.sub(r"^\d{1,2}\s+", "", d.get("name") or "")
        m = re.search(LICENCE, name, re.I)
        # "BIS licence or type test certificates named in the specification" asks nothing when the specification names none
        if not m or re.match(SIGNED_BY_FIRM, name, re.I) or re.search(r"named in the specification", name, re.I):
            continue
        tag = norm(m.group(0))
        if tag == "bis" and profile.get("has_bis"):
            continue
        asked.append(name)
        if not held(name, tag):
            missing.append(name)
    if not asked:
        return None
    first = next((d for d in docs if re.sub(r"^\d{1,2}\s+", "", d.get("name") or "") in asked), {})
    return {"id": "buyer_terms", "name": "Licences the buyer's terms ask for", "required": "; ".join(asked),
            "company": "on file" if not missing else "not on file: " + "; ".join(missing),
            "status": "review" if missing else "pass",
            "reason": ("The buyer's extra terms ask for papers that only a licensing body or lab can give, and the "
                       "profile does not show them. Check that the firm (or its OEM) holds them before bidding."
                       if missing else "The papers the buyer's terms ask for are on file."),
            "page": first.get("page"), "clause": first.get("clause", ""), "clause_text": first.get("clause", ""),
            "clause_page": first.get("page")}


_YEARS = re.compile(r"(?:(\d{1,2})\s*\+?\s*(?:years?|yrs?)'?\s*(?:of\s+)?(?:experience|exp\b|in (?:the )?(?:similar|same) (?:supply|business|work|field))"
                    r"|experience\s+of\s+(?:minimum\s+|at least\s+|not less than\s+)?(\d{1,2})\s*(?:years?|yrs?))", re.I)
_TURN_PCT = re.compile(r"turn ?over[^.]{0,120}?(\d{1,3}(?:\.\d+)?)\s*%\s*(?:\(.*?\)\s*)?of\s+(?:the\s+)?(?:estimated|bid|tender|contract)", re.I)
_TURN_AMT = re.compile(r"turn ?over[^.]{0,80}?(?:rs\.?|₹|inr)?\s*(\d+(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?)", re.I)
# "turnover not less than 1.5 times the advertised bid value"
_TURN_TIMES = re.compile(r"turn ?over[^.]{0,160}?(\d+(?:\.\d+)?)\s*(?:times|x)\s+(?:of\s+)?(?:the\s+)?(?:advertised|estimated|bid|tender|"
                         r"contract|annual|project)", re.I)
# "Certificate from a company having annual turnover of Rs 500 crore": the turnover of whoever signs the
# experience certificate (a client), not a figure the bidder must reach
_OTHERS_TURNOVER = re.compile(r"(?:compan(?:y|ies)|trusts?|clients?|customers?|organi[sz]ations?|psus?|employers?)"
                              r"\W{1,3}(?:\w+\W{1,3}){0,4}?(?:having|with)\s+(?:an?\s+)?(?:annual\s+)?turn ?over", re.I)
_BIDDER_WORD = re.compile(r"\b(?:bidders?|tenderers?|vendors?|contractors?|agency|agencies|oems?|manufacturers?|sellers?|"
                          r"suppliers?|service providers?|dealers?|distributors?|resellers?|firms?)\b", re.I)


# "turnover ... not more than INR 5 Cr": a ceiling (often for MSE invoicing), not a minimum to reach
_CEILING = re.compile(r"(?:not\s+(?:be\s+)?(?:more|greater|higher)\s+than|not\s+(?:to\s+)?exceed\w*|less\s+than|below|"
                      r"up\s*to|upto|maximum|max\.?|at\s+most)\W*(?:of\s+)?(?:rs\.?|₹|inr)?\s*$", re.I)


def _is_ceiling(span):
    cap = _CEILING.search(span)
    return bool(cap) and not re.search(r"\bno[t]?\s+(?:be\s+)?$", span[:cap.start()], re.I)  # "not/no less than" is a minimum


_OEM_WORD = re.compile(r"\b(?:oems?|manufacturers?|principals?)\b", re.I)


def _of_the_oem(before):
    """"OEM must have a minimum average annual turnover of 125 Crores": the OEM is named in the same sentence and no
    bidder is ("Bidder/OEM should have ..." is the bidder's own figure)."""
    before = re.split(r"[.;:]\s+|\n|\b\d{1,2}\s*[.)]\s*(?=[A-Za-z])", before)[-1]
    return bool(_OEM_WORD.search(before)) and not any(not _OEM_WORD.fullmatch(m.group(0)) for m in _BIDDER_WORD.finditer(before))


def _others_turnover(window):
    return bool(_OTHERS_TURNOVER.search(window)) and not _BIDDER_WORD.search(window)


def _figure_check(flag, parsed, profile):
    """A buyer's term that states a figure (years of experience, turnover) is checked against the profile."""
    text = f'{flag.get("title", "")} {flag.get("clause", "")}'
    f = parsed["fields"]
    base = {"page": flag.get("page"), "clause": flag.get("clause", ""), "clause_text": flag.get("clause", ""),
            "clause_page": flag.get("page")}
    m = _YEARS.search(text)
    if m and not re.search(r"\b(?:brand|warranty|guarantee|shelf|life)\b", text[max(0, m.start() - 60):m.end()], re.I):
        need, have, what, unit = float(m.group(1) or m.group(2)), profile.get("experience_years"), "experience", "years"
        name, total, per_year = "Experience in the buyer's terms", False, False
    else:
        m = _TURN_PCT.search(text)
        need, total, per_year = None, False, False
        if m and f.get("estimated_value"):
            need = round(float(m.group(1)) * f["estimated_value"] / 100 / 1e5, 2)
        elif _TURN_TIMES.search(text) and f.get("estimated_value") and not _TURN_AMT.search(text):
            m = _TURN_TIMES.search(text)
            need = round(float(m.group(1)) * f["estimated_value"] / 1e5, 2)
            # "aggregate turnover ... during the last three years": a total over the years, not one year's figure
            total = bool(re.search(r"\baggregate\b|\bcumulative\b", text[max(0, m.start() - 80):m.end() + 80], re.I))
            # "3 times the annual bid value": the bid's value is for the whole contract, a year's share is not known here
            per_year = bool(re.search(r"annual|per annum|yearly", text[m.start(1):m.end()], re.I))
        else:
            m = _TURN_AMT.search(text)
            if (m and not _others_turnover(text[max(0, m.start() - 160):m.end() + 120])
                    and not _is_ceiling(text[m.start():m.start(1)])):
                need = float(m.group(1)) * (100 if m.group(2).lower().startswith("cr") else 1)
        if need is None:
            return None
        have, what, unit = profile.get("avg_turnover_lakh"), "turnover", "lakh"
        name = "Turnover in the buyer's terms"
        if _of_the_oem(text[max(0, m.start() - 60):m.start(1)]):
            have, what = profile.get("oem_turnover_lakh"), "oem_turnover"
            name = "OEM turnover in the buyer's terms"
    company = "not given" if have is None else f"{have:g} {unit}"
    if total:
        required = f"{need:g} {unit} in total over the years named"
        if have is None:
            status, reason = "review", "The company profile does not give the turnover."
        elif have * 3 >= need:
            status, reason = "pass", (f"{have:g} {unit} a year for 3 years is {have * 3:g} {unit}, which meets the {need:g} {unit} "
                                      "total the buyer's terms ask.")
        else:
            status, reason = "review", (f"{have:g} {unit} a year for 3 years is {have * 3:g} {unit}, below the {need:g} {unit} total "
                                        "the buyer's terms ask. Add up the firm's turnover for the exact years the clause names.")
        return {"id": "buyer_terms", "name": name, "required": required,
                "company": company if have is None else f"{have:g} {unit} a year", "status": status, "reason": reason, **base}
    if have is not None and have >= need:
        status, reason = "pass", f"{have:g} {unit} meets the {need:g} {unit} the buyer's terms ask."
    elif have is None:
        status, reason = "review", "The company profile does not give this figure."
    elif _relaxation(parsed, profile, what)[0]:
        status, reason = "review", (f"{have:g} {unit} is below the {need:g} {unit} in the buyer's terms. The Bid Details table "
                                    f"relaxes {what} for {_relaxation(parsed, profile, what)[0]}, but the buyer wrote this figure "
                                    "separately: ask the buyer which one holds.")
    elif per_year:
        status, reason = "review", (f"{have:g} {unit} is below {need:g} {unit}, worked out from the whole bid's value. The buyer's "
                                    "terms count a year's value of the contract: check the contract's length.")
    else:
        status, reason = "fail", f"{have:g} {unit} is below the {need:g} {unit} the buyer's terms ask, and no relaxation covers this firm."
    return {"id": "buyer_terms", "name": name, "required": f"{need:g} {unit}", "company": company,
            "status": status, "reason": reason, **base}


def _about_deposit(flag):
    text = (flag.get("title", "") + " " + flag.get("clause", "")).lower()
    return "deposit" in text or "emd" in text


def _where(flag):
    if flag.get("page"):
        return f"page {flag['page']}"
    if flag.get("file_page"):
        return f"attached terms file, page {flag['file_page']}"
    return "attached terms file"


def _standing_paper(flag, profile):
    """A buyer's condition that only asks for a standing certificate ("have ISO 9001 certification") is met
    when the profile has that certificate on file. Returns its name, or None."""
    if not profile:
        return None
    text = f'{flag.get("title", "")} {flag.get("clause", "")}'
    asked = set(re.findall(r"\bISO\s*[:-]?\s*(\d{4,5})", text, re.I))
    if not asked:
        return None
    on_file = {n: set(re.findall(r"\biso\s*(\d{4,5})", str(n).lower())) for n in profile.get("documents") or []}
    have = [n for n, nums in on_file.items() if nums & asked]
    # every ISO standard asked must be on file, and the clause must ask for nothing else of note
    if not have or not asked <= set().union(*on_file.values()) or re.search(r"\b(?:office|factory|facility|located|state|rating)\b", flag.get("title", ""), re.I):
        return None
    return " and ".join(have)


def _apply_buyer_terms(checks, flags, parsed=None, profile=None, docs=()):
    """The buyer's own clause outranks the standard table: an exemption it cancels
    drops to review, and a restriction the profile cannot answer becomes a review check."""
    for flag in flags:
        if flag["kind"] == "exemption_override" and not _about_deposit(flag):
            for c in checks:
                if c["status"] == "exempt":
                    c["status"] = "review"
                    c["reason"] = (f"The standard table relaxes this, but the buyer's extra terms ({_where(flag)}) "
                                   f"say otherwise: {flag['title']}. The buyer decides.")
        fig = _figure_check(flag, parsed, profile) if parsed is not None and (
            flag["kind"] == "eligibility" or "turnover" in flag.get("title", "").lower()) else None
        if fig and fig["name"] not in {c["name"] for c in checks}:
            checks.append(fig)
        elif flag["kind"] == "eligibility" and flag["level"] == "high" and not fig:
            held = _standing_paper(flag, profile)
            if held:
                checks.append({"id": "buyer_terms", "name": flag["title"], "required": flag.get("detail", ""),
                               "company": f"{held} on file", "status": "pass",
                               "reason": f"The buyer's extra terms ask for this, and the profile has {held} on file.",
                               "page": flag.get("page"), "clause": flag.get("clause", ""),
                               "clause_text": flag.get("clause", ""), "clause_page": flag.get("page")})
                continue
            no_bis = profile is not None and profile.get("has_bis") is False and re.search(
                r"\bBIS\b", f'{flag["title"]} {flag.get("clause", "")}') and not re.search(r"\bor\b[^.]{0,40}\b(?:type test|test report)", flag.get("clause", ""), re.I)
            checks.append({"id": "buyer_terms", "name": flag["title"], "required": flag.get("detail", ""),
                           "company": "no BIS licence" if no_bis else "not in the profile", "status": "fail" if no_bis else "review",
                           "reason": ("The buyer's extra terms ask for a BIS licence here, and the profile says the firm holds none."
                                      if no_bis else "A restriction from the buyer's extra terms that the profile cannot answer."),
                           "page": flag.get("page"), "clause": flag.get("clause", ""),
                           "clause_text": flag.get("clause", ""), "clause_page": flag.get("page")})


FIGURES = {"avg_turnover_lakh", "experience_years", "max_similar_qty_one_year", "oem_turnover_lakh",
           "oem_experience_years", "oem_max_similar_qty_one_year", "local_content_pct"}


def _figure(v):
    """The form sends numbers as text; an empty box means not given."""
    if isinstance(v, str):
        try:
            v = float(v.replace(",", ""))
        except ValueError:
            return None
    return int(v) if isinstance(v, float) and v == int(v) else v


# conditions that decide whether a firm may bid at all; the closing date and the buyer's terms are not among them
ELIGIBILITY = {"turnover", "experience", "oem_turnover", "past_performance", "govt_seller", "mse_reserved",
               "local_content", "bis"}
PROOF_ONLY = {"Bidder Turnover": "turnover", "Experience Criteria": "experience", "Past Performance": "past supply"}


def _join(items):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _no_condition(parsed, checks):
    """A plain line for a bid whose Bid Details table sets no eligibility condition at all."""
    if not parsed.get("recognised", True) or any(c["id"] in ELIGIBILITY | {"document"} for c in checks):
        return None
    asked = [word for d, word in PROOF_ONLY.items() if d in (parsed["fields"].get("documents_required") or [])]
    if asked:
        return _warn(parsed, "medium", f"The buyer asks for {_join(asked)} papers but sets no figure",
                     "The Bid Details table states no minimum turnover, years of experience or past supply, so there "
                     "is nothing to fall short of. Upload the papers anyway: a missing document can still get the bid "
                     "rejected.", "documents_required")
    return _warn(parsed, "info", "This tender sets no eligibility condition",
                 "The Bid Details table states no minimum turnover, experience, past performance, local content or "
                 "BIS licence, so any seller registered on GeM for this item can bid. The buyer can still reject a "
                 "bid on the specification or the documents.", "item_category")


def evaluate(parsed, profile, today=None):
    today = today or datetime.now()
    profile = {k: _figure(v) if k in FIGURES else v for k, v in profile.items()}
    flags, extra_docs = _buyer_terms(parsed)
    checks = _checks(parsed, profile, today) if parsed.get("recognised", True) else []
    if not checks:
        checks = [_check(parsed, "document", "Not a GeM bid document", "", "a GeM bid PDF", "not recognised", "review",
                         "No Bid Details table was found, so nothing was checked.")]
    _apply_buyer_terms(checks, flags, parsed, profile)
    lic = _licence_check(extra_docs, profile) if parsed.get("recognised", True) else None
    if lic:
        checks.append(lic)
    emd_waived = emd_exempt(profile, parsed) and not any(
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
    warnings = _warnings(parsed, profile, documents, today, flags)
    plain = _no_condition(parsed, checks)
    if plain:
        warnings.insert(0, plain)
    warnings[:0] = _scan_warnings(parsed)
    return {
        "verdict": verdict,
        "checks": checks,
        "documents": documents,
        "warnings": warnings,
        "evaluated_at": today.isoformat(timespec="minutes"),
    }


def _pages(ns):
    ns = list(ns)
    return f"page {ns[0]}" if len(ns) == 1 else f"all {len(ns)} pages" if ns == list(range(1, ns[-1] + 1)) and len(ns) > 2 \
        else "pages " + _join([str(n) for n in ns])


def _scan_warnings(parsed):
    """A scanned bid was read by OCR, which can misread a figure; or could not be read at all."""
    out = []
    if parsed.get("unread_pages"):
        out.append({"level": "high", "kind": "scan", "title": "Scanned pages could not be read",
                    "detail": f"{_pages(parsed['unread_pages']).capitalize()} of this PDF are pictures and no OCR is "
                              "installed on the server (Tesseract). Conditions on those pages were not checked.",
                    "page": parsed["unread_pages"][0], "clause": ""})
    if parsed.get("ocr_pages"):
        out.append({"level": "medium", "kind": "scan", "title": "Read from a scanned PDF",
                    "detail": f"{_pages(parsed['ocr_pages']).capitalize()} of this PDF are pictures, read by OCR. "
                              "OCR can misread a figure: check the amounts and dates against the PDF.",
                    "page": parsed["ocr_pages"][0], "clause": ""})
    return out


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
            "emd_amount": f.get("emd_amount"), "emd_exempt": bool(f.get("emd_amount")) and emd_exempt(profile, parsed),
            "missing_documents": sum(d["status"] == "missing" for d in result["documents"]),
        })
    return {"rows": rows, "verdicts": verdicts,
            "knockouts": dict(sorted(knockouts.items(), key=lambda kv: -kv[1]))}
