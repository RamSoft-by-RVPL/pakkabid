"""The buyer's side: screen the vendors who offer for one tender.

A buyer (an institute's purchase office, say) picks a tender and lists its vendors, either
as a CSV in the template's columns or in plain words, one vendor to a paragraph:

    Shree Steel Industries
    We make stainless steel vessels in Ludhiana, about 1,000 units a month.
    Turnover 2 crore, since 2017, Udyam registered.

Each vendor is read into a company profile (tender_agent.products for the plain words) and
run through the same rules the sellers' side uses. The result is a grid: one row per vendor,
one column per condition of the tender, each cell with its reason, so the buyer sees who
qualifies and why the others do not.
"""
import csv
import io
import re

from tender_agent import products

TEMPLATE = ["name", "sells", "about", "avg_turnover_lakh", "experience_years", "max_similar_qty_one_year",
            "is_mse", "is_startup", "is_oem", "local_content_pct", "has_bis", "capacity_units", "capacity_per"]
NUMBERS = {"avg_turnover_lakh", "experience_years", "max_similar_qty_one_year", "local_content_pct",
           "oem_turnover_lakh", "oem_experience_years", "oem_max_similar_qty_one_year"}
FLAGS = {"is_mse", "is_startup", "is_oem", "has_bis", "is_govt_seller"}
MAX_VENDORS = 200
# the bid's closing date is the buyer's own business, not the vendor's
NOT_ABOUT_THE_VENDOR = {"deadline"}


class VendorError(ValueError):
    pass


def template_csv():
    rows = [TEMPLATE,
            ["Shree Steel Industries", "stainless steel vessels", "", "200", "9", "", "yes", "no", "yes", "", "",
             "1000", "month"],
            ["Kumar Traders", "", "We are dealers of steel utensils and pressure cookers. Turnover 40 lakh, 3 years.",
             "", "", "", "", "", "", "", "", "", ""]]
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue()


def _yes(v):
    v = str(v or "").strip().lower()
    if v in ("yes", "y", "true", "1", "held", "x"):
        return True
    if v in ("no", "n", "false", "0", "not held"):
        return False
    return None


def _num(v):
    v = str(v or "").replace(",", "").strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        raise VendorError(f"'{v}' is not a number")


def from_words(name, text):
    """A vendor described in plain words: what was understood, and the words it came from."""
    d = products.describe(text)
    prof = {"name": name, "about": text, **d["figures"]}
    if d["products"]:
        prof["products"] = [{"name": p["name"], "role": p["role"]} for p in d["products"]]
        prof["sells"] = products.sells_text(d["products"])
    if d["capacity"]:
        prof["capacity"] = {k: d["capacity"][k] for k in ("units", "per", "per_year", "unit")}
    return prof, d["said"]


def parse_text(text):
    """Paragraphs: the first line is the vendor's name, the rest describes it. A one-line vendor may
    be written 'Name: description' or 'Name - description'."""
    out = []
    for block in re.split(r"\n\s*\n", str(text or "").strip()):
        lines = [l.strip() for l in block.strip().splitlines() if l.strip()]
        if not lines:
            continue
        name, rest = lines[0], " ".join(lines[1:])
        if not rest:
            m = re.match(r"^(.{2,80}?)\s*(?::|\s-\s|–|—)\s*(.+)$", name)
            if m:
                name, rest = m.group(1), m.group(2)
        name = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", name)[:120]
        out.append(from_words(name, rest))
    return out


def parse_csv(text):
    """Rows in the template's columns; an 'about' cell is read like plain words, and the other
    columns, when filled, win over what the words said."""
    rows = list(csv.DictReader(io.StringIO(str(text or "").lstrip("﻿"))))
    if rows and "name" not in {(k or "").strip().lower() for k in rows[0]}:
        raise VendorError("The CSV needs a 'name' column. Download the template to see the columns.")
    out = []
    for i, raw in enumerate(rows, 2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        if not r.get("name"):
            continue
        try:
            prof, said = from_words(r["name"][:120], r.get("about", ""))
            if r.get("sells"):
                prof["sells"] = r["sells"][:400]
            for k in NUMBERS:
                if r.get(k):
                    prof[k] = _num(r[k])
            for k in FLAGS:
                if _yes(r.get(k)) is not None:
                    prof[k] = _yes(r[k])
            if r.get("capacity_units"):
                word = re.sub(r"[^a-z]", "", (r.get("capacity_per") or "").lower())
                per = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year", "annually": "year",
                       "annual": "year", "annum": "year", "perannum": "year", "pa": "year", "pm": "month"}.get(word, word)
                per = per if per in products.PER_YEAR else None
                units = _num(r["capacity_units"])
                prof["capacity"] = {"units": units, "per": per, "unit": "units",
                                    "per_year": units * products.PER_YEAR[per] if per else None}
        except VendorError as e:
            raise VendorError(f"Row {i} ({r['name']}): {e}")
        out.append((prof, said))
    return out


# the rules speak to the firm itself ("you", "the profile"); on the buyer's screen they are about the vendor
_FOR_BUYER = [
    (r"\bthe profile cannot answer\b", "the vendor's details do not answer"),
    (r"\b[Tt]he profile does not (give|say|show)\b", lambda m: f"{'T' if m.group(0)[0] == 'T' else 't'}he vendor did not {m.group(1)}"),
    (r"\bthe profile has\b", "the vendor says it has"),
    (r"^not in the profile$", "not given"),
    (r"^not on file: ", "not said: "),
    (r"\b[Tt]he profile\b", lambda m: f"{'T' if m.group(0)[0] == 'T' else 't'}he vendor's details"),
    (r"\bnothing you listed\b", "nothing the vendor listed"),
    (r"\bYou listed\b", "The vendor listed"),
    (r"\bwhich you listed\b", "which the vendor listed"),
    (r"\bYou are a reseller: the manufacturer you sell for\b", "The vendor is a reseller: the manufacturer it sells for"),
    (r"\bcheck you can quote\b", "check the vendor can quote"),
    (r"\bBid only if you make it or hold that maker's authorisation\b", "Ask for proof that the vendor makes it or holds that maker's authorisation"),
    (r"\bIf the firm does deal in it, add it to what the firm sells\.?", "If the vendor does deal in it, ask for proof."),
]


def for_buyer(reason):
    for pat, to in _FOR_BUYER:
        reason = re.sub(pat, to, reason)
    return reason


def _verdict(checks):
    statuses = {c["status"] for c in checks}
    if "fail" in statuses:
        return "not_eligible"
    if "review" in statuses:
        return "needs_review"
    if "exempt" in statuses:
        return "eligible_with_exemption"
    return "eligible"


def screen(parsed, vendors, evaluate):
    """vendors: [(profile, said)]. evaluate(parsed, profile) is the rules engine's.
    Returns the grid: columns (the tender's conditions, in order) and one row per vendor."""
    if not vendors:
        raise VendorError("Add at least one vendor")
    if len(vendors) > MAX_VENDORS:
        raise VendorError(f"At most {MAX_VENDORS} vendors at a time")
    columns, rows = [], []
    for prof, said in vendors:
        r = evaluate(parsed, {"avg_turnover_lakh": None, "experience_years": None, **prof})
        checks = [c for c in r["checks"] if c["id"] not in NOT_ABOUT_THE_VENDOR]
        cells = {}
        for c in checks:
            if c["name"] not in columns:
                columns.append(c["name"])
            cells[c["name"]] = {"status": c["status"], "reason": for_buyer(c["reason"] or ""), "company": for_buyer(str(c["company"])) if c.get("company") else c.get("company"),
                                "required": c.get("required"), "page": c.get("page")}
        rows.append({"name": prof.get("name"), "verdict": _verdict(checks), "cells": cells,
                     "sells": prof.get("sells") or "", "said": said,
                     "failed": [c["name"] for c in checks if c["status"] == "fail"],
                     "review": [c["name"] for c in checks if c["status"] == "review"]})
    order = ["eligible", "eligible_with_exemption", "needs_review", "not_eligible"]
    rows.sort(key=lambda x: (order.index(x["verdict"]), len(x["failed"]), len(x["review"])))
    f = parsed["fields"]
    counts = {k: sum(r["verdict"] == k for r in rows) for k in order}
    return {"tender": {"file": parsed.get("file"), "bid_no": parsed.get("bid_no"), "item": f.get("item_category"),
                       "buyer": f.get("organisation") or f.get("department") or f.get("ministry"),
                       "quantity": f.get("quantity"), "delivery_days": f.get("delivery_days")},
            "columns": columns, "rows": rows, "counts": counts}


def to_csv(result):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Vendor", "Verdict", *result["columns"], "Reasons"])
    words = {"eligible": "Qualifies", "eligible_with_exemption": "Qualifies (relaxation)",
             "needs_review": "Check papers", "not_eligible": "Does not qualify"}
    for r in result["rows"]:
        cells = [r["cells"].get(c, {}).get("status", "") for c in result["columns"]]
        reasons = " | ".join(f"{c}: {r['cells'][c]['reason']}" for c in result["columns"]
                             if c in r["cells"] and r["cells"][c]["status"] in ("fail", "review"))
        w.writerow([r["name"], words[r["verdict"]], *cells, reasons])
    return "﻿" + out.getvalue()
