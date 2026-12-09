"""Compare hand-written verdict labels with what the engine says for the same tender-firm pairs.

    .venv/bin/python tools/verdict_check.py [labels.csv] [tenders_dir] [profiles_dir]
"""
import contextlib
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tender_agent.parse import parse  # noqa: E402
from tender_agent.rules import evaluate  # noqa: E402

TODAY = datetime(2026, 12, 6, 10, 0)
HEADER = ["file", "profile", "check_id", "expected_status", "page", "note"]
CHECK_IDS = ["turnover", "experience", "oem_turnover", "oem_experience", "past_performance", "local_content", "bis"]
STATUSES = {"pass", "fail", "exempt", "review", "absent"}
VERDICTS = {"eligible", "eligible_with_exemption", "needs_review", "not_eligible"}
# the closing date and the buyer's own terms are out of scope: the app overlays the live date separately
SKIP = {"deadline", "buyer_terms", "document"}
WORST_FIRST = ["fail", "review", "exempt", "pass"]


def verdict_of(statuses):
    statuses = set(statuses)
    if "fail" in statuses:
        return "not_eligible"
    if "review" in statuses:
        return "needs_review"
    if "exempt" in statuses:
        return "eligible_with_exemption"
    return "eligible"


def load_labels(labels_csv):
    with open(labels_csv, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != HEADER:
            raise ValueError(f"header must be {','.join(HEADER)}")
        return list(reader)


def engine_statuses(pdf, profile):
    """{check_id: status} from the real engine, the worst status winning if an id comes twice."""
    out = {}
    for c in evaluate(parse(pdf), profile, TODAY)["checks"]:
        if c["id"] in SKIP:
            continue
        old = out.get(c["id"])
        if old is None or WORST_FIRST.index(c["status"]) < WORST_FIRST.index(old):
            out[c["id"]] = c["status"]
    return out


def run(labels_csv=str(ROOT / "data" / "verdict_labels.csv"), tenders_dir=str(ROOT / "data" / "tenders"),
        profiles_dir=str(ROOT / "data" / "profiles")) -> dict:
    """Returns {"pairs": int, "verdict_right": int, "checks": int, "checks_right": int,
               "misses": [{"file", "profile", "check_id", "expected", "engine", "page", "note"}]}

    A condition counts only where the label or the engine says it applies, so two "absent"s
    never pad the score. A condition the engine does not return counts as "absent".
    """
    pairs = {}
    for row in load_labels(labels_csv):
        pairs.setdefault((row["file"], row["profile"]), {})[row["check_id"]] = row

    out = {"pairs": 0, "verdict_right": 0, "checks": 0, "checks_right": 0, "misses": []}

    def miss(key, cid, expected, engine, row):
        out["misses"].append({"file": key[0], "profile": key[1], "check_id": cid, "expected": expected,
                              "engine": engine, "page": row.get("page", ""), "note": row.get("note", "")})

    for key in sorted(pairs):
        rows = pairs[key]
        profile = json.loads((Path(profiles_dir) / f"{key[1]}.json").read_text(encoding="utf-8"))
        engine = engine_statuses(Path(tenders_dir) / key[0], profile)

        for cid in CHECK_IDS:
            row = rows.get(cid, {})
            expected, got = row.get("expected_status", "absent"), engine.get(cid, "absent")
            if expected == got == "absent":
                continue
            out["checks"] += 1
            if expected == got:
                out["checks_right"] += 1
            else:
                miss(key, cid, expected, got, row)

        if "VERDICT" in rows:
            expected, got = rows["VERDICT"]["expected_status"], verdict_of(engine.values())
            out["pairs"] += 1
            if expected == got:
                out["verdict_right"] += 1
            else:
                miss(key, "VERDICT", expected, got, rows["VERDICT"])
    return out


def summary(result):
    return (f"verdict right on {result['verdict_right']} of {result['pairs']} pairs, "
            f"{result['checks_right']} of {result['checks']} checks")


if __name__ == "__main__":
    # the PDF library prints a notice on stdout; keep stdout for the JSON alone
    with contextlib.redirect_stdout(sys.stderr):
        result = run(*sys.argv[1:4])
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(summary(result), file=sys.stderr)
