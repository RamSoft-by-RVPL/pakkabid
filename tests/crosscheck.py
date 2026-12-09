"""Second, independent read of each bid PDF (flat text + regex, no table finder) compared with parse()."""
import glob, json, re, sys, collections
from datetime import datetime
import pymupdf
sys.path.insert(0, ".")
from tender_agent.parse import parse

def lakh(n, unit): 
    n = float(n.replace(",", "")); n = n * 100 if unit.lower().startswith("crore") else n
    return int(n) if n == int(n) else n
def num(s):
    n = float(s.replace(",", "")); return int(n) if n == int(n) else n
RX = {
 "end_date": (r"Bid End Date/Time (\d\d-\d\d-\d{4} \d\d:\d\d:\d\d)", lambda m: datetime.strptime(m[1], "%d-%m-%Y %H:%M:%S").isoformat()),
 "opening_date": (r"Bid Opening Date/Time (\d\d-\d\d-\d{4} \d\d:\d\d:\d\d)", lambda m: datetime.strptime(m[1], "%d-%m-%Y %H:%M:%S").isoformat()),
 "validity_days": (r"Validity \(From End Date\) (\d+)", lambda m: num(m[1])),
 "quantity": (r"Total Quantity (\d[\d,]*)", lambda m: num(m[1])),
 "min_turnover_lakh": (r"Turnover of the bidder \(For the last 3 Financial Years\) ([\d.,]+) (Lakh|Crore)", lambda m: lakh(m[1], m[2])),
 "oem_turnover_lakh": (r"OEM Average Turnover \(Last 3 Years\) ([\d.,]+) (Lakh|Crore)", lambda m: lakh(m[1], m[2])),
 "experience_years": (r"Years of Past Experience Required for same/similar service (\d+) Year", lambda m: num(m[1])),
 "past_performance_pct": (r"Past Performance (\d+) ?%", lambda m: num(m[1])),
 "emd_amount": (r"EMD Amount (\d[\d,.]*)", lambda m: num(m[1])),
 "epbg_pct": (r"ePBG Percentage\(%\) ([\d.]+)", lambda m: num(m[1])),
 "epbg_months": (r"Duration of ePBG required \(Months\)\.? (\d+)", lambda m: num(m[1])),
 "estimated_value": (r"Estimated Bid Value (\d[\d,.]*)", lambda m: num(m[1])),
}
def relax(text, who):
    exp = turn = False
    for m in re.finditer(who + r" (?:Relaxation|Exemption) for (Years Of Experience and Turnover|Years Of Experience|Turnover) (Yes|No)", text, re.I):
        if m[2].lower() == "yes":
            exp |= "Experience" in m[1]; turn |= "Turnover" in m[1]
    return "experience_and_turnover" if exp and turn else "experience" if exp else "turnover" if turn else "none"

tally = collections.defaultdict(collections.Counter); diffs = []
files = sorted(glob.glob("data/tenders/*.pdf"))
for f in files:
    d = parse(f); fields = d["fields"]
    text = re.sub(r"\s+", " ", " ".join(p.get_text() for p in pymupdf.open(f)))
    second = {}
    for k, (rx, conv) in RX.items():
        m = re.search(rx, text); second[k] = conv(m) if m else None
    second["mse_relaxation"] = relax(text, "MSE"); second["startup_relaxation"] = relax(text, "Startup")
    for k, v2 in second.items():
        v1 = fields.get(k)
        if k.endswith("relaxation") and v1 is None: v1 = "none"
        if v1 == v2: tally[k]["agree" if v1 is not None else "both absent"] += 1
        else:
            tally[k]["DISAGREE"] += 1; diffs.append((f[-22:], k, v1, v2))
print(len(files), "PDFs")
tot = collections.Counter()
for k, c in tally.items():
    print(f"{k:22s} agree {c['agree']:3d}  both absent {c['both absent']:3d}  disagree {c['DISAGREE']:3d}"); tot.update(c)
print("TOTAL", dict(tot))
for d in diffs: print("DIFF", d)
