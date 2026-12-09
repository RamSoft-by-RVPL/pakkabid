"""Parse every PDF in data/tenders once and cache the result at data/parsed.json."""
import json
import pathlib

from tender_agent.parse import parse

ROOT = pathlib.Path(__file__).parent
parsed = [parse(p) for p in sorted((ROOT / "data/tenders").glob("*.pdf"))]

# The listing's end date is live; the PDF keeps the original date after an extension.
index = json.loads((ROOT / "data/bids_index.json").read_text())
live = {b["no"]: b for b in index["bids"]}
for p in parsed:
    row = live.get(p["bid_no"])
    p["live"] = {"end_date": row["end"].rstrip("Z"), "source": "GeM bid listing, fetched 6 Dec 2026"} if row else None
(ROOT / "data/parsed.json").write_text(json.dumps(parsed, ensure_ascii=False, indent=1))
print(f"parsed {len(parsed)} tenders -> data/parsed.json")
