"""Build tender_agent/vocab.txt: the words the clause reader may mend split words into.

Taken from every page of the stored bid PDFs and the buyers' attached terms files. A word is
kept when the system word list knows it, or when it occurs whole at least three times (that
lets in GeM words no dictionary has, such as "troubleshooting" or "empanelment").
Run again after adding tenders:  .venv/bin/python tools/build_vocab.py
"""
import collections
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
DICT = Path("/usr/share/dict/words")


def main():
    counts = collections.Counter()
    for folder in ("data/tenders", "data/atc_files"):
        for pdf in sorted((ROOT / folder).glob("*.pdf")):
            try:
                doc = pymupdf.open(pdf)
            except Exception:  # some attached "PDFs" are Word files or broken
                continue
            with doc:
                for page in doc:
                    counts.update(w.lower() for w in re.findall(r"[A-Za-z]{4,}", page.get_text()))
    english = {w.strip().lower() for w in DICT.read_text().split()} if DICT.is_file() else set()
    keep = sorted(w for w, n in counts.items() if len(w) <= 24 and (w in english or n >= 3))
    (ROOT / "tender_agent" / "vocab.txt").write_text("\n".join(keep) + "\n")
    print(f"{len(keep)} words from {sum(counts.values())} seen")


if __name__ == "__main__":
    main()
