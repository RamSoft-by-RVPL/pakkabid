# Verdict accuracy check

Verdict right on 20 of 20 tender-firm pairs; conditions right on 67 of 68. Checked against the tender PDFs on 6 Dec 2026.

10 tenders against 2 example firms. A condition is counted only where the label or the engine says it applies
(68 of the 140 tender-firm-condition slots), so two "not asked" answers never add to the score. The closing date
and the buyer's own terms are left out, as agreed. Verdicts in the 20 pairs: 14 not eligible, 2 to check,
2 eligible on a waiver, 2 eligible. Rerun with `.venv/bin/python tools/verdict_check.py`.

## Every miss

| Tender | Firm | Condition | What the tender says (page) | What the engine said | Whose mistake |
|---|---|---|---|---|---|
| 8193201, Barcode Scanner | Sample trader | BIS licence | "Bis Required: Yes" in the specification (p. 4). A reseller offers the maker's product, so the licence to look for is the maker's. The profile only says the trader holds none | fail | Engine gap. The label is "check" |

The verdict for that pair is not affected: it fails past experience either way.

## Engine and parser points found

1. Reseller BIS: for a firm that is not the maker, `has_bis: false` is read as a failed condition. It should ask for
   the maker's licence (status review) unless the profile says the maker has none.
2. 8338621 is also "Reserved for MSE" (p. 3). The engine reports it as `mse_reserved`, which is not one of the
   seven conditions labelled here, so it is outside the count. Both firms' verdicts agree with it in or out.
3. No parser miss showed up on these 10: every figure a status depends on (turnover, OEM turnover, years, past performance
   share, quantity, relaxation rows, the two reservation rows) led to the same status as the page.

## Limits

- 9 of the 20 pairs fail on one pattern (3 years of experience asked, 2 held). Two firms is a small spread.
- The labeller had read the engine's rules to learn what each condition means, then wrote every label from the
  PDF pages before the engine was run on these pairs.

## Who did the labelling

Claude (AI assistant), working for Harsh, wrote every label from the PDF pages, not from the engine's output,
then checked each one a second time against an image of the Bid Details rows (turnover, OEM turnover, years,
relaxation rows, past performance, quantity) of all 10 tenders. No label changed on the second pass. No person
has checked the labels by hand, so do not describe this as a hand check.
