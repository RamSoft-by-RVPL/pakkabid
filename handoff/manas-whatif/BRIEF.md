# Tender Bid Agent: build the "what would open more tenders" module

This is the second self-contained piece for Manas's Claude (the first was the bid pack PDF). It can
run at the same time as the bid pack agent: the two share no files. Your output gets dropped into
the main project unchanged, so follow the function signatures, file names and data shapes below
exactly. Do not redesign them.

## The project in five lines

Small firms skip government tenders because one bid means reading a 15 to 20 page GeM (Government
e-Marketplace) document and one missed clause gets the bid rejected. Our tool takes a real GeM bid PDF
(goods only) plus a company profile and returns an eligibility verdict with the page and clause
behind every check, a document checklist and warnings. The dashboard runs one profile against 60 live
tenders. A human reviews and submits. The tool never files a bid.

Already built by the others: the PDF parser, the eligibility rules, the buyer's terms reader, the web
app. You get a frozen copy of the rules and the 60 parsed tenders.

## Your piece

Today the dashboard tells a firm "you can bid on 21 of these 60". It does not say what would raise
that number. Your module answers that with the same rules engine, by re-running it on a changed copy
of the profile:

- If this firm registered on Udyam as an MSE, how many more tenders open, and how much deposit (EMD)
  would the standard clause waive ?
- Same for DPIIT startup recognition, and for a BIS licence
- Which tenders is the firm one condition away from (near misses) ?
- Which facts are missing from the profile, and how many tenders are stuck on each ?

Our pitch line is "You thought you couldn't bid. You can." This module puts a number on it, and the
number comes from live tenders, not from an estimate. No AI anywhere in it.

## Exact interface

File `whatif.py`. Standard library only. It must NOT import `tender_agent` at module level: the
engine functions are passed in, so the module keeps working while the rules keep changing.

```python
def what_if(parsed_list: list, profile: dict, evaluate, emd_exempt=None, today=None) -> dict:
    """evaluate(parsed, profile, today) -> result      (tender_agent.rules.evaluate)
       emd_exempt(profile) -> bool                      (tender_agent.rules.emd_exempt), may be None
       today: datetime, passed straight through to evaluate. None means now."""

def render_svg(report: dict, width: int = 720) -> str:
    """The ladder chart for `report` as one self-contained <svg> string."""

def render_text(report: dict) -> str:
    """The same story in 10 to 20 plain lines, for a terminal or a WhatsApp message."""
```

CLI: `python whatif.py samples/tenders.json samples/profile_unregistered_maker.json [--svg out.svg]`
prints the report as JSON, and with `--svg` also writes the chart. Only the CLI may import the engine
(`from tender_agent.rules import evaluate, emd_exempt`, with `engine_snapshot/` on `sys.path`, or the
real package when the file sits inside it).

Rules for `what_if`:
- Never change the `profile` or the `parsed_list` you were given. Work on copies.
- Same input gives the same output. No network, no files read, no randomness.
- Unknown keys in the profile, the tenders or the result will appear later. Ignore them, never crash.
- An empty `parsed_list` returns the same shape with zeros and empty lists.
- If `evaluate` raises on one tender, skip that tender and add its `bid_no` to `skipped`.

## What the report contains

"Can bid" means the verdict is `eligible` or `eligible_with_exemption`. Nothing else counts.

```python
{
  "tenders": 60,
  "base": {"can_bid": 21, "verdicts": {"eligible": 21, "not_eligible": 39}},
  "levers": [
    {"id": "bis", "title": "Get a BIS licence for the product",
     "change": {"has_bis": True},
     "can_bid_after": 29, "opens": 8, "opened": ["GEM/2026/B/...", ...], "closed": [],
     "emd_waived": 0, "emd_waived_on": 0,
     "caveat": "..."},
    ...
  ],
  "ladder": {"start": 21, "end": 35, "steps": [{"id": "bis", "adds": 8, "can_bid": 29}, ...]},
  "near_misses": [
    {"bid_no": "...", "item_category": "...", "organisation": "...", "end_date": "...",
     "check_id": "experience", "name": "Past experience", "required": "3 years",
     "company": "2 years", "reason": "...", "page": 2}
  ],
  "near_miss_counts": {"experience": 11, "bis": 8, ...},
  "facts_missing": [
    {"key": "oem_turnover_lakh", "question": "...", "tenders_waiting": 40, "bid_nos": [...]}
  ],
  "skipped": []
}
```

### Levers

Three levers, each one a single change to a copy of the profile. A lever is listed only when the
profile does not already have it (the value is anything other than `True`).

| id | change | title |
|---|---|---|
| `udyam` | `is_mse = True` | Register on Udyam as an MSE |
| `dpiit` | `is_startup = True` | Get DPIIT startup recognition |
| `bis` | `has_bis = True` | Get a BIS licence for the product |

For each lever, run `evaluate` on every tender with the changed profile:
- `can_bid_after`: tenders the firm can bid on after the change
- `opened`: bid numbers that were not "can bid" before and are after. `opens` is its length
- `closed`: bid numbers that were "can bid" before and are not after. Report it honestly even though
  we expect it to stay empty
- `emd_waived`: when `emd_exempt` is given, and it is false for the profile and true for the changed
  profile, the sum of `fields.emd_amount` over the tenders in "can bid after" that carry a deposit.
  `emd_waived_on` is how many tenders that was. Otherwise both are 0
- List every applicable lever, also when it opens nothing. Sort by `opens` (largest first), then
  `emd_waived` (largest first), then `id`

`caveat` is one fixed sentence per lever. Use these, word for word:
- udyam: "Only if the firm qualifies as a micro or small enterprise. This tool does not check that."
- dpiit: "Only if the firm qualifies for DPIIT recognition. This tool does not check that."
- bis: "A BIS licence is per product. This counts every tender that asks for one, whatever the product."

### Ladder

Apply the levers one on top of the other, in the order of the sorted `levers` list, and record the
running "can bid" count. `adds` is the gain of that step over the step before, so the steps sum to
`end - start`. Two levers can open the same tender, which is why the ladder is not the sum of the
single `opens` figures.

### Near misses

A tender is a near miss when its verdict is `not_eligible` and exactly one check has status `fail`.
Copy that check's `id`, `name`, `required`, `company`, `reason` and `page` as they are. Sort by
`check_id`, then `bid_no`. `near_miss_counts` counts them per `check_id`.

### Facts missing

A check with status `review` often means the profile does not hold the fact. Map check id to
profile key:

| check id | profile key | question |
|---|---|---|
| `turnover` | `avg_turnover_lakh` | What was your average yearly turnover over the last three years, in lakh ? |
| `experience` | `experience_years` | For how many years have you supplied these goods ? |
| `oem_turnover` | `oem_turnover_lakh` | What is the yearly turnover of the manufacturer you sell for, in lakh ? |
| `past_performance` | `max_similar_qty_one_year` | What is the largest quantity of similar goods you supplied to a government buyer in one year ? |
| `local_content` | `local_content_pct` | What share of the product's value is added in India, in percent ? |
| `bis` | `has_bis` | Do you hold a BIS licence for the product ? |

For each key that is absent or null in the profile, `tenders_waiting` is the number of tenders where
that check has status `review`. Leave out keys with zero. Sort by `tenders_waiting`, largest first.
Any other `review` check (for example id `buyer_terms`) is not a missing fact: ignore it here.

## The chart (`render_svg`)

One horizontal ladder, read left to right: where the firm stands today, what each step adds, where
it ends, out of how many.

- A single track as wide as all the tenders. The "today" segment first, then one segment per ladder
  step that adds at least 1, then the empty rest
- Above or below each segment: its number and a short label ("Today 21", "BIS licence +8",
  "Udyam +6"). A headline line on top: "21 of 60 today. 35 with these steps."
- Steps that add 0 are left out of the chart. If no step adds anything, draw the track with the
  today segment only and the headline "21 of 60 today."
- Labels must not overlap or run off the edge, also when a segment is 1 tender wide. Test with the
  five sample profiles and look at each one
- Self-contained: no external fonts, scripts, images or CSS. `font-family="Inter, Helvetica, Arial,
  sans-serif"`. Must scale with its container (`viewBox`, no fixed pixel height on the root needed)
- Colours, same as the app: page `#f4f2ec`, ink `#15181c`, secondary text `#454c55`, hairlines
  `#d9dbde`. Today segment deep blue `#123c69`. Step segments in green `#0aac23` at different
  strengths, or separated by a 2 px gap, so two steps side by side can be told apart. Empty rest
  `#e6e4dd`
- Sentence case. No emoji, no em dashes, no arrow characters. Escape `&`, `<`, `>` in any text

## Wording rules, for titles, captions and `render_text`

- Never say or imply that the firm qualifies for a registration, that an exemption is granted, or
  that it will win. The lever says "if", the caveat says what we did not check
- Do not state any fee, time, turnover ceiling, law or rule from memory. We have no source for them
  here. Only numbers that come out of `evaluate` and the tender fields
- Money as `Rs 3,91,640` with Indian digit grouping. Never the rupee sign
- Never print the text `None`

## What is in this zip

```
BRIEF.md
samples/tenders.json                 the 60 parsed live tenders, as the dashboard holds them
samples/profile_*.json               five example firms (none is a real company)
engine_snapshot/tender_agent/        rules.py and atc.py, frozen at 09:35 on 6 Dec. READ ONLY
```

Read `engine_snapshot/tender_agent/rules.py` once to see what `evaluate` returns. Do not edit it, do
not copy code out of it, and do not send it back.

## Tests

`test_whatif.py`, run with `pytest`. Put `engine_snapshot/` on `sys.path` inside the test file and
fix `today = datetime(2026, 12, 6, 10, 0)`.

With the snapshot engine, these must hold. We computed them separately, so a mismatch means the
module is wrong, not the table:

| profile | can bid | levers in order: opens | ladder | near misses | Udyam `emd_waived` |
|---|---|---|---|---|---|
| unregistered_maker | 21 | bis 8, udyam 4, dpiit 3 | 21, 29, 35, 35 | 23 | 391640 on 9 |
| small_mse_maker | 25 | bis 10, dpiit 0 | 25, 35, 35 | 24 | no udyam lever |
| startup | 19 | bis 7, udyam 1 | 19, 26, 28 | 17 | 174420 on 5 |
| mse_trader_gaps | 9 | bis 4, dpiit 0 | 9, 13, 13 | 1 | no udyam lever |
| established | 56 | udyam 0, dpiit 0 | 56, 56, 56 | 2 | 2306430 on 21 |

- unregistered_maker `near_miss_counts`: experience 11, bis 8, past_performance 3, oem_turnover 1
- mse_trader_gaps `facts_missing`, in order: `oem_turnover_lakh` 40, `max_similar_qty_one_year` 38,
  `has_bis` 14, `local_content_pct` 11. Empty for the other four profiles

Tests that do not use the snapshot, so we know nothing is hard-coded. Write small fake `evaluate`
functions for these:
- a fake that calls everything `eligible`: every lever opens 0, ladder is flat, no near misses
- a fake that says `eligible` only when `profile["is_mse"]` is true: the udyam lever opens every
  tender, the others open none
- a fake that raises on one tender: that `bid_no` is in `skipped`, the rest are counted
- `emd_exempt=None`: every `emd_waived` is 0
- the profile passed in is unchanged after the call (compare with a deep copy)
- an empty tender list returns zeros and empty lists, and `render_svg` and `render_text` still work
- for all five profiles: the SVG parses as XML (`xml.etree.ElementTree`), holds the headline numbers,
  and has no `None`, no rupee sign, no em dash

Then render each of the five SVGs to an image, look at it, and fix anything that overlaps or
overflows. A passing test is not enough: the chart goes on the demo screen and into the deck.

## What to send back

One zip named `manas-whatif.zip` containing exactly:

```
whatif.py
test_whatif.py
out/unregistered_maker.svg     (and .png)
out/small_mse_maker.svg
out/startup.svg
out/mse_trader_gaps.svg
out/established.svg
out/unregistered_maker.txt     render_text for the same profile
NOTES.md
```

`NOTES.md`, half a page: the pytest result line, anything in this brief you could not do and why,
and a ten line plain explanation of how `whatif.py` works that Manas can say out loud to a judge
(every team member has to be able to explain the build).

## Not your piece

Do not write a parser, eligibility rules, a web page or an API. Do not change the samples or the
snapshot. Do not add more levers than the three above, even if you see a good one: list it in
`NOTES.md` instead. If something in this brief looks wrong, build it as written and say so in
`NOTES.md`.
