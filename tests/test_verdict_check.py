"""The verdict labels keep their shape, and VERDICT-CHECK.md quotes the numbers the check returns."""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import verdict_check as vc  # noqa: E402

LABELS = ROOT / "data" / "verdict_labels.csv"
DOC = ROOT / "VERDICT-CHECK.md"
PROFILES = {"sample_mse_manufacturer", "sample_trader"}
HEADLINE = re.compile(r"^Verdict right on (\d+) of (\d+) tender-firm pairs; conditions right on (\d+) of (\d+)\. "
                      r"Checked against the tender PDFs on 6 Dec 2026\.$", re.M)


def rows():
    with open(LABELS, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == vc.HEADER
        return list(reader)


def test_labels_have_the_agreed_shape():
    data = rows()
    assert sum(r["check_id"] == "VERDICT" for r in data) == 20
    pairs = {(r["file"], r["profile"]) for r in data}
    assert len(pairs) == 20 and len({f for f, _ in pairs}) == 10
    assert len({(r["file"], r["profile"], r["check_id"]) for r in data}) == len(data), "a condition is labelled twice"
    for r in data:
        where = f"{r['file']} {r['profile']} {r['check_id']}"
        assert r["profile"] in PROFILES, where
        assert (ROOT / "data" / "tenders" / r["file"]).exists(), where
        if r["check_id"] == "VERDICT":
            assert r["expected_status"] in vc.VERDICTS, where
            assert r["page"] == "", where
        else:
            assert r["check_id"] in vc.CHECK_IDS, where
            assert r["expected_status"] in vc.STATUSES, where
            if r["expected_status"] == "absent":
                assert r["page"] == "", where
            else:
                assert r["page"].isdigit() and int(r["page"]) >= 1, f"{where}: no page"


def test_each_verdict_label_follows_from_its_condition_labels():
    by_pair = {}
    for r in rows():
        by_pair.setdefault((r["file"], r["profile"]), {})[r["check_id"]] = r["expected_status"]
    for pair, labels in by_pair.items():
        verdict = labels.pop("VERDICT")
        derived = vc.verdict_of(s for s in labels.values() if s != "absent")
        # a label may only be stricter than its listed conditions (a reservation outside the seven ids)
        order = ["eligible", "eligible_with_exemption", "needs_review", "not_eligible"]
        assert order.index(verdict) >= order.index(derived), pair


def test_the_note_quotes_the_numbers_the_check_returns():
    result = vc.run(str(LABELS), str(ROOT / "data" / "tenders"), str(ROOT / "data" / "profiles"))
    found = HEADLINE.search(DOC.read_text(encoding="utf-8"))
    assert found, "VERDICT-CHECK.md has no headline line in the agreed form"
    quoted = tuple(int(n) for n in found.groups())
    assert quoted == (result["verdict_right"], result["pairs"], result["checks_right"], result["checks"])
    assert result["pairs"] == 20
    for m in result["misses"]:
        assert m["file"].removesuffix(".pdf").replace("GEM-2026-B-", "") in DOC.read_text(encoding="utf-8"), \
            f"miss not explained in the note: {m['file']} {m['profile']} {m['check_id']}"
