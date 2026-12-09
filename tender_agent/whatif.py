"""What would open more tenders.

The dashboard says "you can bid on 21 of these 60". This module says what would
raise that number. It has no rules of its own: it runs the eligibility engine
again on changed copies of the company profile and counts what moved.

    what_if(parsed_list, profile, evaluate, emd_exempt=None, today=None) -> dict
    render_svg(report, width=720) -> str
    render_text(report) -> str

Standard library only. The engine functions are passed in, so nothing here
imports `tender_agent` except the command line at the bottom of the file.
"""
import copy
import itertools
import json
import sys
from pathlib import Path

CAN_BID = ("eligible", "eligible_with_exemption")

# One lever = one profile key set to True. Titles and caveats are fixed wording.
LEVERS = (
    {"id": "udyam", "key": "is_mse", "title": "Register on Udyam as an MSE", "short": "Udyam",
     "caveat": "Only if the firm qualifies as a micro or small enterprise. This tool does not check that."},
    {"id": "dpiit", "key": "is_startup", "title": "Get DPIIT startup recognition", "short": "DPIIT startup",
     "caveat": "Only if the firm qualifies for DPIIT recognition. This tool does not check that."},
    {"id": "bis", "key": "has_bis", "title": "Get a BIS licence for the product", "short": "BIS licence",
     "caveat": "A BIS licence is per product. This counts every tender that asks for one, whatever the product."},
)

# A check left at "review" usually waits on one of these profile facts.
FACTS = (
    ("turnover", "avg_turnover_lakh",
     "What was your average yearly turnover over the last three years, in lakh ?"),
    ("experience", "experience_years",
     "For how many years have you supplied these goods ?"),
    ("oem_turnover", "oem_turnover_lakh",
     "What is the yearly turnover of the manufacturer you sell for, in lakh ?"),
    ("past_performance", "max_similar_qty_one_year",
     "What is the largest quantity of similar goods you supplied to a government buyer in one year ?"),
    ("local_content", "local_content_pct",
     "What share of the product's value is added in India, in percent ?"),
    ("bis", "has_bis",
     "Do you hold a BIS licence for the product ?"),
)


# ---------------------------------------------------------------- the report

def _as_dict(value):
    return value if isinstance(value, dict) else {}


def _checks(result):
    checks = result.get("checks")
    return [c for c in checks if isinstance(c, dict)] if isinstance(checks, (list, tuple)) else []


def _bid_no(parsed, index):
    p = _as_dict(parsed)
    return str(p.get("bid_no") or p.get("file") or "tender %d" % (index + 1))


def _deposit(parsed):
    amount = _as_dict(_as_dict(parsed).get("fields")).get("emd_amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return 0
    return amount if amount > 0 else 0


def _changed(profile, lever_ids):
    """A fresh copy of the profile with the named levers switched on."""
    out = copy.deepcopy(profile)
    for lever in LEVERS:
        if lever["id"] in lever_ids:
            out[lever["key"]] = True
    return out


def what_if(parsed_list: list, profile: dict, evaluate, emd_exempt=None, today=None) -> dict:
    """evaluate(parsed, profile, today) -> result      (tender_agent.rules.evaluate)
       emd_exempt(profile) -> bool                      (tender_agent.rules.emd_exempt), may be None
       today: datetime, passed straight through to evaluate. None means now."""
    profile = copy.deepcopy(_as_dict(profile))
    tenders = list(parsed_list or [])
    levers = [lv for lv in LEVERS if profile.get(lv["key"]) is not True]
    try:  # the hand-off copy runs on its own, without the matcher
        from tender_agent import products as P
    except ImportError:
        P = None
    if P and tenders and all(P.is_service((_as_dict(t).get("fields") or {}).get("item_category") or "") for t in tenders):
        levers = [lv for lv in levers if lv["id"] != "bis"]  # a BIS licence is for goods: no use to a service firm
    ids = [lv["id"] for lv in levers]
    # Every on/off mix of the applicable levers: 8 runs at most. The report only
    # reads some of them, but running all means a tender that breaks the engine
    # in any run is left out of every figure, so the figures always agree.
    mixes = [frozenset(c) for n in range(len(ids) + 1) for c in itertools.combinations(ids, n)]
    nothing = frozenset()

    kept, skipped = [], []     # kept: (index, parsed, base result, {mix: can bid})
    for index, parsed in enumerate(tenders):
        try:
            base, can = None, {}
            for mix in mixes:
                result = evaluate(copy.deepcopy(parsed), _changed(profile, mix), today)
                if not isinstance(result, dict):
                    raise TypeError("evaluate did not return a result")
                can[mix] = result.get("verdict") in CAN_BID
                if mix == nothing:
                    base = result
            kept.append((index, parsed, base, can))
        except Exception:
            skipped.append(_bid_no(parsed, index))

    def bids(mix):
        return [_bid_no(parsed, index) for index, parsed, _, can in kept if can[mix]]

    def count(mix):
        return sum(1 for row in kept if row[3][mix])

    verdicts = {}
    for _, _, base, _ in kept:
        verdict = str(base.get("verdict") or "unknown")
        verdicts[verdict] = verdicts.get(verdict, 0) + 1
    start = count(nothing)

    lever_rows = []
    for lever in levers:
        mix = frozenset([lever["id"]])
        waives = False
        if emd_exempt is not None:
            try:
                waives = (not emd_exempt(_changed(profile, nothing))) and bool(emd_exempt(_changed(profile, mix)))
            except Exception:
                waives = False
        deposits = [_deposit(parsed) for _, parsed, _, can in kept if can[mix]] if waives else []
        deposits = [d for d in deposits if d]
        opened = [_bid_no(parsed, index) for index, parsed, _, can in kept if can[mix] and not can[nothing]]
        closed = [_bid_no(parsed, index) for index, parsed, _, can in kept if can[nothing] and not can[mix]]
        lever_rows.append({
            "id": lever["id"], "title": lever["title"], "change": {lever["key"]: True},
            "can_bid_after": count(mix), "opens": len(opened), "opened": opened, "closed": closed,
            "emd_waived": sum(deposits), "emd_waived_on": len(deposits),
            "caveat": lever["caveat"],
        })
    lever_rows.sort(key=lambda row: (-row["opens"], -row["emd_waived"], row["id"]))

    steps, applied, running = [], set(), start
    for row in lever_rows:
        applied.add(row["id"])
        now = count(frozenset(applied))
        steps.append({"id": row["id"], "adds": now - running, "can_bid": now})
        running = now

    near = []
    for index, parsed, base, _ in kept:
        failed = [c for c in _checks(base) if c.get("status") == "fail"]
        if base.get("verdict") != "not_eligible" or len(failed) != 1:
            continue
        check, p = failed[0], _as_dict(parsed)
        fields = _as_dict(p.get("fields"))
        near.append({
            "bid_no": _bid_no(parsed, index),
            "item_category": fields.get("item_category"),
            "organisation": fields.get("organisation"),
            "end_date": _as_dict(p.get("live")).get("end_date") or fields.get("end_date"),
            "check_id": check.get("id"), "name": check.get("name"),
            "required": check.get("required"), "company": check.get("company"),
            "reason": check.get("reason"), "page": check.get("page"),
        })
    near.sort(key=lambda row: (str(row["check_id"]), row["bid_no"]))
    tally = {}
    for row in near:
        tally[row["check_id"]] = tally.get(row["check_id"], 0) + 1
    near_counts = dict(sorted(tally.items(), key=lambda kv: (-kv[1], str(kv[0]))))

    facts = []
    for check_id, key, question in FACTS:
        if profile.get(key) is not None:
            continue
        waiting = [_bid_no(parsed, index) for index, parsed, base, _ in kept
                   if any(c.get("id") == check_id and c.get("status") == "review" for c in _checks(base))]
        if waiting:
            facts.append({"key": key, "question": question, "tenders_waiting": len(waiting), "bid_nos": waiting})
    facts.sort(key=lambda row: -row["tenders_waiting"])     # stable: ties stay in table order

    return {
        "tenders": len(tenders),
        "base": {"can_bid": start, "verdicts": dict(sorted(verdicts.items()))},
        "levers": lever_rows,
        "ladder": {"start": start, "end": running, "steps": steps},
        "near_misses": near,
        "near_miss_counts": near_counts,
        "facts_missing": facts,
        "skipped": skipped,
    }


# ------------------------------------------------------------ shared wording

def _int(value, default=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(value)


def _say(value, default=""):
    """Text for printing. A missing value becomes `default`, never the word None."""
    return default if value is None else str(value)


def _plural(n, word="tender"):
    return "%d %s" % (n, word if n == 1 else word + "s")


def _rupees(amount):
    """391640 -> 'Rs 3,91,640': last three digits, then groups of two."""
    digits = str(abs(int(round(amount))))
    groups = [digits[-3:]]
    digits = digits[:-3]
    while digits:
        groups.insert(0, digits[-2:])
        digits = digits[:-2]
    return ("-" if amount < 0 else "") + "Rs " + ",".join(groups)


def _figures(report):
    """The numbers both renderers need, read defensively from a report."""
    report = _as_dict(report)
    ladder = _as_dict(report.get("ladder"))
    total = max(_int(report.get("tenders")), 0)
    start = max(_int(ladder.get("start"), _int(_as_dict(report.get("base")).get("can_bid"))), 0)
    steps = [s for s in ladder.get("steps") or [] if isinstance(s, dict)]
    end = _int(ladder.get("end"), start)
    levers = [lv for lv in report.get("levers") or [] if isinstance(lv, dict)]
    return report, total, start, end, steps, levers


# ----------------------------------------------------------------- the text

def render_text(report: dict) -> str:
    """The same story in 10 to 20 plain lines, for a terminal or a WhatsApp message."""
    report, total, start, end, steps, levers = _figures(report)
    lines = ["What would open more tenders",
             "Can bid today: %d of %s." % (start, _plural(total))]

    if levers:
        lines.append("Each step below is counted on its own, and only if the firm gets it:")
    else:
        lines.append("Nothing left to try here: the profile already lists Udyam, DPIIT and BIS.")
    for number, lever in enumerate(levers, 1):
        opens, after = _int(lever.get("opens")), _int(lever.get("can_bid_after"))
        title = _say(lever.get("title"), _say(lever.get("id"), "Step"))
        if opens > 0:
            line = "%d. %s: %d more %s, %d of %d." % (
                number, title, opens, "tender" if opens == 1 else "tenders", after, total)
        else:
            line = "%d. %s: opens no further tender, %d of %d." % (number, title, after, total)
        closed = lever.get("closed") or []
        if closed:
            line += " It would also close %s." % _plural(len(closed))
        waived, waived_on = lever.get("emd_waived") or 0, _int(lever.get("emd_waived_on"))
        if waived and waived_on:
            line += " The standard deposit clause would then waive %s %s %d of them." % (
                _rupees(waived), "on" if waived_on == 1 else "across", waived_on)
        lines.append(line)
        if lever.get("caveat"):
            lines.append("   " + _say(lever.get("caveat")))
    if len(steps) > 1:
        lines.append("%s steps together: %s%d of %d." % (
            "Both" if len(steps) == 2 else "All %d" % len(steps), "still " if end == start else "", end, total))

    near = [n for n in report.get("near_misses") or [] if isinstance(n, dict)]
    if near:
        names, counts = {}, {}
        for row in near:
            cid = _say(row.get("check_id"), "other")
            names.setdefault(cid, _say(row.get("name"), cid))
            counts[cid] = counts.get(cid, 0) + 1
        ordered = sorted(counts, key=lambda cid: (-counts[cid], cid))
        lines.append("One condition away on %s: %s." % (
            _plural(len(near)), ", ".join("%s %d" % (names[cid], counts[cid]) for cid in ordered)))
    else:
        lines.append("No tender is exactly one condition away.")

    facts = [f for f in report.get("facts_missing") or [] if isinstance(f, dict)]
    if facts:
        lines.append("Missing from the profile, with the tenders waiting on each answer:")
        for fact in facts:
            lines.append("- %s (%s)" % (_say(fact.get("question"), _say(fact.get("key"), "A fact")),
                                        _plural(_int(fact.get("tenders_waiting")))))

    skipped = [_say(s) for s in report.get("skipped") or [] if s is not None]
    if skipped:
        shown = ", ".join(skipped[:3]) + (" and %d more" % (len(skipped) - 3) if len(skipped) > 3 else "")
        lines.append("%s could not be checked and %s left out: %s." % (
            _plural(len(skipped)), "is" if len(skipped) == 1 else "are", shown))

    lines.append("Counted by running the eligibility rules again on these tenders. "
                 "A person checks every bid before it is filed.")
    return "\n".join(lines)


# ---------------------------------------------------------------- the chart

PAGE, INK, SECOND, HAIRLINE = "#f4f2ec", "#15181c", "#454c55", "#d9dbde"
BLUE, GREEN, REST = "#123c69", "#0aac23", "#e6e4dd"
STRENGTHS = (1.0, 0.68, 0.44)          # step greens, strongest first
REACH = 60                             # how far a label may sit from its piece, in px
THIN = 3                               # the least width of a drawn piece, in px
FONT = "Inter, Helvetica, Arial, sans-serif"

_NARROW, _SLIM, _WIDE = set("iIjl.,:;|!' "), set("ftr()-/"), set("mwMW@%")


def _text_width(text, size, bold=False):
    """A safe over-estimate of rendered width. There are no font metrics here,
    so the layout leaves room for the widest font in the family list."""
    em = 0.0
    for ch in text:
        if ch in _NARROW:
            em += 0.30
        elif ch in _SLIM:
            em += 0.38
        elif ch in _WIDE:
            em += 0.92
        elif ch.isupper():
            em += 0.70
        elif ch.isdigit() or ch == "+":
            em += 0.64
        else:
            em += 0.57
    return em * size * (1.05 if bold else 1.0)


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _num(x):
    return ("%.1f" % x).rstrip("0").rstrip(".")


def _mix(colour, strength, base=PAGE):
    """`colour` at `strength` over the page colour, as a plain hex value."""
    a = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(base[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x * strength + y * (1 - strength)) for x, y in zip(a, b))


def _wrap(text, size, room):
    """Word wrap to `room`, then even the lines out so none ends on a lone word."""
    def greedy(limit):
        lines, line = [], ""
        for word in text.split():
            trial = (line + " " + word).strip()
            if line and _text_width(trial, size) > limit:
                lines.append(line)
                line = word
            else:
                line = trial
        return lines + [line] if line else lines

    best = greedy(room)
    limit = room
    while len(best) > 1 and limit > 40:
        limit -= 8
        tighter = greedy(limit)
        if len(tighter) > len(best):
            break
        best = tighter
    return best


def _spread(wanted, widths, spacing, lo, hi):
    """Left edges for labels in a row: each as close as it can be to where it
    wants to sit, in the same order, never overlapping, all inside lo..hi."""
    offsets, run = [], 0.0
    for w in widths:
        offsets.append(run)
        run += w + spacing
    total = run - spacing
    blocks = []                                   # [mean, count], merged while out of order
    for want, off in zip(wanted, offsets):
        blocks.append([want - off, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, n2 = blocks.pop()
            m1, n1 = blocks.pop()
            blocks.append([(m1 * n1 + m2 * n2) / (n1 + n2), n1 + n2])
    shifts = [min(max(m, lo), hi - total) for m, n in blocks for _ in range(n)]
    return [shift + off for shift, off in zip(shifts, offsets)]


def _text(x, y, text, size, fill=INK, weight=None, anchor=None):
    attrs = ' font-weight="%s"' % weight if weight else ""
    attrs += ' text-anchor="%s"' % anchor if anchor else ""
    return '<text x="%s" y="%s" font-size="%s" fill="%s"%s>%s</text>' % (
        _num(x), _num(y), _num(size), fill, attrs, _esc(text))


def render_svg(report: dict, width: int = 720) -> str:
    """The ladder chart for `report` as one self-contained <svg> string."""
    report, total, start, end, steps, levers = _figures(report)
    width = max(_int(width, 720), 160)
    pad = 24 if width >= 360 else 12
    left, right = pad, width - pad
    room = right - left

    names = {lv["id"]: lv["short"] for lv in LEVERS}
    for lever in levers:
        names.setdefault(lever.get("id"), _say(lever.get("title"), _say(lever.get("id"), "Step")))

    # Pieces of the track, left to right: today, each step that adds, the rest.
    start = min(start, total)
    pieces, used, green = [("Today %d" % start, start, BLUE)], start, 0
    closes = any(_int(step.get("adds")) < 0 for step in steps)
    for step in ([] if closes else steps):
        adds = min(_int(step.get("adds")), total - used)
        if adds < 1:
            continue
        label = "%s +%d" % (names.get(step.get("id")) or _say(step.get("id"), "Step"), adds)
        pieces.append((label, adds, _mix(GREEN, STRENGTHS[green % len(STRENGTHS)])))
        used, green = used + adds, green + 1
    has_steps = len(pieces) > 1

    headline = "%d of %d today." % (start, total)
    if has_steps:
        headline += " %d with these steps." % end

    out = []
    head_size, head_lines = 22.0, [headline]
    if has_steps and _text_width(headline, head_size, bold=True) > room:
        head_lines = [headline[:headline.index(".") + 1], headline[headline.index(".") + 2:]]
    wide = max(_text_width(line, head_size, bold=True) for line in head_lines)
    if wide > room:
        head_size = max(9.0, head_size * room / wide)
    y = pad
    for line in head_lines:
        y += head_size * (1.0 if line is head_lines[0] else 1.25)
        out.append(_text(left, y, line, head_size, weight=700))

    scale = _plural(total)
    y += 30
    out.append(_text(right, y, scale, 12, fill=SECOND, anchor="end"))

    # The track: today, the steps, the rest.
    track_y, track_h = y + 8, 28
    unit = room / total if total else 0
    bars, centres = [], []
    rest = total - used
    drawn = pieces + ([(None, rest, REST)] if rest > 0 or not total else [])
    widths = [n * unit if total else (room if colour == REST else 0) for _, n, colour in drawn]
    # With thousands of tenders one tender is thinner than a pixel. Keep every
    # piece that stands for at least one tender wide enough to see, and take
    # the difference from the widest piece.
    for i, (_, n, _) in enumerate(drawn):
        if n >= 1 and widths[i] < THIN:
            widest = widths.index(max(widths))
            if widths[widest] - (THIN - widths[i]) >= THIN:
                widths[widest] -= THIN - widths[i]
                widths[i] = THIN
    x0 = left
    for i, ((label, n, colour), w) in enumerate(zip(drawn, widths)):
        gap = 2 if w >= 5 and i < len(drawn) - 1 else 0     # a 2 px gap in the page colour
        if w - gap > 0:
            bars.append('<rect x="%s" y="%s" width="%s" height="%s" rx="2" fill="%s"/>' % (
                _num(x0), _num(track_y), _num(w - gap), track_h, colour))
        if label:
            centres.append(x0 + max(w - gap, 0) / 2)
        x0 += w
    out.extend(bars)

    # Labels under the track, one row, each tied to its piece by a thin line.
    size, spacing = 13, 14
    labels = [(label, _text_width(label, size, bold=True)) for label, _, _ in pieces]
    y = track_y + track_h
    lefts = None
    if sum(w for _, w in labels) + spacing * (len(labels) - 1) <= room:
        lefts = _spread([c - w / 2 for c, (_, w) in zip(centres, labels)],
                        [w for _, w in labels], spacing, left, right)
        # A label pushed far from its piece reads badly: use the key instead.
        if any(c < x - REACH or c > x + w + REACH for c, x, (_, w) in zip(centres, lefts, labels)):
            lefts = None
    if lefts:
        base = y + 36
        for (label, w), x, c in zip(labels, lefts, centres):
            aim = min(max(c, x + 6), x + w - 6) if x + 6 <= c <= x + w - 6 or c < x or c > x + w else c
            out.append('<path d="M%s %s V%s L%s %s" fill="none" stroke="%s" stroke-width="1"/>' % (
                _num(c), _num(y + 4), _num(y + 10), _num(aim), _num(base - size - 3), SECOND))
            out.append(_text(x + w / 2, base, label, size, weight=600, anchor="middle"))
        y = base
    else:
        # No room for one tidy row: a key with colour squares, wrapped line by line.
        x, base = left, y + 26
        for (label, w), (_, _, colour) in zip(labels, pieces):
            need = 16 + w
            if x > left and x + need > right:
                x, base = left, base + 22
            out.append('<rect x="%s" y="%s" width="10" height="10" rx="2" fill="%s"/>' % (
                _num(x), _num(base - 10), colour))
            out.append(_text(x + 16, base, label, size, weight=600))
            x += need + spacing
        y = base

    notes = []
    if has_steps:
        notes.append("Each step is counted on top of the one before, and only if the firm qualifies. "
                     "This tool does not check that.")
    elif closes:
        notes.append("A step checked here would also close tenders, so no ladder is drawn. "
                     "The report has the figures.")
    elif steps:
        notes.append("The steps checked here open no further tender.")
    skipped = len(report.get("skipped") or [])
    if skipped:
        notes.append("%s could not be checked and %s left out of the count." % (
            _plural(skipped), "is" if skipped == 1 else "are"))
    if notes:
        y += 18
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="1"/>' % (
            _num(left), _num(y), _num(right), _num(y), HAIRLINE))
        y += 4
        for note in notes:
            for line in _wrap(note, 12, room):
                y += 17
                out.append(_text(left, y, line, 12, fill=SECOND))

    height = y + pad
    head = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %s %s" role="img" font-family="%s">'
            % (_num(width), _num(height), FONT))
    frame = ['<title>%s</title>' % _esc(headline),
             '<rect width="%s" height="%s" fill="%s"/>' % (_num(width), _num(height), PAGE)]
    return "\n".join([head] + frame + out + ["</svg>"]) + "\n"


# --------------------------------------------------------------- command line

def _load_engine():
    """Only the command line touches the engine: the real package when this file
    sits inside it, else the frozen copy in engine_snapshot/ next to the file."""
    here = Path(__file__).resolve().parent
    if (here / "__init__.py").exists() and (here / "rules.py").exists():
        sys.path.insert(0, str(here.parent))
        package = here.name
    else:
        if (here / "engine_snapshot").is_dir():
            sys.path.insert(0, str(here / "engine_snapshot"))
        package = "tender_agent"
    rules = __import__(package + ".rules", fromlist=["evaluate"])
    return rules.evaluate, getattr(rules, "emd_exempt", None)


def main(argv=None):
    import argparse
    from datetime import datetime
    parser = argparse.ArgumentParser(description="What would open more tenders for this firm.")
    parser.add_argument("tenders", help="JSON file with the list of parsed tenders")
    parser.add_argument("profile", help="JSON file with the company profile")
    parser.add_argument("--svg", metavar="FILE", help="also write the ladder chart here")
    parser.add_argument("--today", metavar="ISO", help="evaluate as of this time, e.g. 2026-12-06T10:00")
    args = parser.parse_args(argv)

    evaluate, emd_exempt = _load_engine()
    parsed_list = json.loads(Path(args.tenders).read_text(encoding="utf-8"))
    profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    today = datetime.fromisoformat(args.today) if args.today else None
    report = what_if(parsed_list, profile, evaluate, emd_exempt, today)
    if args.svg:
        Path(args.svg).write_text(render_svg(report), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
