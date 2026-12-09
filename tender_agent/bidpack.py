"""bidpack.py: turn the PakkaBid JSON into the "bid pack": three files.

  1. The report, for the firm only (out_path): summary, eligibility checks,
     document checklist, warnings, the buyer's extra terms and the list of
     letters, each line with the page of the tender behind it.
  2. The letters to sign and upload (<out>-letters.pdf): a covering letter and
     the declarations in the standard government wording, on the firm's own
     letterhead, pre-filled from the company profile. No PakkaBid name on them.
  3. The same letters as a Word file (<out>-letters.docx), to paste on the
     firm's printed letterhead or edit.

Usage as a module:
    from bidpack import build_pack
    info = build_pack(parsed, profile, result, "out.pdf")

Usage from the command line:
    python bidpack.py samples/exempt_mse.json out.pdf

Only the standard library and reportlab are used. No network, no AI call.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    HRFlowable,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

try:
    from . import docx_lite
except ImportError:  # run as a plain script
    import docx_lite  # type: ignore

__all__ = ["build_pack"]

# --------------------------------------------------------------------------
# Look: colours, fonts, page geometry
# --------------------------------------------------------------------------

INK = HexColor("#15181c")
SECONDARY = HexColor("#454c55")
MUTED = HexColor("#6b737d")
HAIR = HexColor("#d9dbde")
ACCENT = HexColor("#123c69")

_GREEN = (HexColor("#00560d"), HexColor("#e8f6ea"))
_RED = (HexColor("#94181a"), HexColor("#fbebeb"))
_AMBER = (HexColor("#5e4100"), HexColor("#fdf3d9"))
_BLUE = (HexColor("#123c69"), HexColor("#e6eef8"))

FONT = "Helvetica"
BOLD = "Helvetica-Bold"

PAGE_W, PAGE_H = A4
MARGIN = 18 * mm
CONTENT_W = PAGE_W - 2 * MARGIN
BLANK_W = 50 * mm  # width of a ruled blank for a missing value
BRAND = "PakkaBid"  # product name, printed at the left of every footer
BRAND_GAP = 8  # points between the product name and the rest of the footer

PREPARED_LINE = (
    "Prepared by PakkaBid for review. Check every line against the "
    "tender before you sign. Nothing here has been submitted."
)

VERDICTS = {
    "eligible": ("Eligible", "Pass", _GREEN),
    "eligible_with_exemption": (
        "Eligible under the MSE or startup relaxation",
        "Exempt",
        _AMBER,
    ),
    "not_eligible": ("Not eligible", "Fail", _RED),
    "needs_review": ("Needs a human check", "Review", _BLUE),
}

CHECK_STATUS = {
    "pass": ("Pass", _GREEN),
    "fail": ("Fail", _RED),
    "exempt": ("Exempt", _AMBER),
    "review": ("Review", _BLUE),
}

WARNING_LEVEL = {
    "high": ("High", _RED, 0),
    "medium": ("Medium", _AMBER, 1),
    "info": ("Info", _BLUE, 2),
}

T_BLACKLIST = "Undertaking of non-blacklisting"
T_LAND_BORDER = (
    "Declaration under Rule 144 (xi) of the General Financial Rules (land border)"
)
T_ACCEPT = "Acceptance of bid terms (no deviation)"
T_MSE = "Declaration of MSE status"
T_STARTUP = "Declaration of startup status"
T_LOCAL = "Self-certification of local content (Make in India)"
T_EMD = "Request for exemption from the deposit (EMD)"
T_COVER = "Submission of bid documents"

LT_FONT = "Times-Roman"  # the letters use a plain serif face, as official letters do
LT_BOLD = "Times-Bold"
LT_SIZE = 11

BLANK_LABELS = {
    "name": "Firm name", "address": "Registered address", "gstin": "GSTIN", "pan": "PAN",
    "signatory_name": "Signatory's name", "signatory_designation": "Signatory's designation",
    "place": "Place of signing", "udyam_no": "Udyam number", "dpiit_no": "DPIIT number",
    "local_content_pct": "Local content (percent)",
    "works_address": "Place where the goods are made", "oem_name": "Name of the manufacturer (OEM)",
    "service_place": "Place the services are provided from",
}
HAND_ONLY = ("works_address", "oem_name", "service_place")  # blanks the company profile has no box for
_MONTHS_LONG = ("January", "February", "March", "April", "May", "June", "July", "August",
                "September", "October", "November", "December")
_NOT_INITIALS = {"m/s", "m/s.", "pvt", "pvt.", "private", "ltd", "ltd.", "limited", "and", "&", "of", "the", "llp", "co", "co."}

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_IST = timezone(timedelta(hours=5, minutes=30))


def _is_service(item):
    """A bid for work (guards, cleaning, AMC): it has no count of units. Read from the item's own heading,
    so the pack still runs on its own."""
    head = re.split(r"\s-\s|\(", str(item or ""))[0].lower()
    # A BOQ bid joins its item names with " , ": only the first one says what the bid is for, so a goods list
    # that ends in "AMC" or holds a "Maintenance Box" stays a goods bid. "Supply of goods for maintenance" too.
    # Keep rules._service_bid the same, or the report and the letters disagree.
    first = re.split(r"\s,\s", head)[0]
    if re.match(r"\s*supply\b", first) and not re.search(r"\b(?:manpower|services?)\b", first):
        return False
    return bool(re.search(r"\b(?:services?|manpower|outsourcing|hiring|amc|cmc|maintenance|repair|housekeeping)\b", first))


def _now() -> datetime:
    """Current time in India (GeM bid times are IST), as a naive datetime.

    Kept as one small function so a test can replace it.
    """
    return datetime.now(_IST).replace(tzinfo=None)


# --------------------------------------------------------------------------
# Text and number helpers. Every string that reaches the PDF goes through
# _text() first, so nothing un-drawable or unescaped can get in.
# --------------------------------------------------------------------------

# Typographic characters outside Latin-1 that have a plain equivalent.
_PLAIN = {
    0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2013: "-", 0x2014: "-", 0x2015: "-",
    0x2212: "-", 0x2018: "'", 0x2019: "'", 0x201A: "'", 0x201B: "'",
    0x201C: '"', 0x201D: '"', 0x201E: '"', 0x2026: "...", 0x2022: "-",
    0x20B9: "Rs ", 0x00AD: "",
}
_NULL_WORDS = {"none", "null", "nan", "undefined"}
_PLACEHOLDER = re.compile(r"^(n\s*/?\s*a\.?|nil|not applicable|[-*._\s]+)$", re.I)


def _text(value, limit: int = 0) -> str:
    """Any value to a clean one-line string that Helvetica can draw.

    None, lists, dicts and null-like words give "". Characters outside
    Latin-1 are dropped, spaces are collapsed. With limit, long text is cut
    at a word and ends with three dots.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        value = str(value)
    elif isinstance(value, float):
        value = _plain_number(value)
    if not isinstance(value, str):
        return ""
    s = unicodedata.normalize("NFC", value).translate(_PLAIN)
    s = "".join(_drawable(ch) for ch in s)
    s = " ".join(s.split())
    if s.lower() in _NULL_WORDS:
        return ""
    if limit and len(s) > limit:
        s = _cut(s, limit)
    return s


def _drawable(ch: str) -> str:
    """One character as Helvetica can draw it: itself, a space, or nothing."""
    code = ord(ch)
    if 0x20 < code <= 0x7E or 0xA1 <= code <= 0xFF:
        return ch
    if ch.isspace() or code < 0x20 or 0x7F <= code <= 0xA0:
        return " "  # any white space or control character
    return ""  # outside Latin-1: dropped, as Helvetica has no glyph for it


def _cut(s: str, limit: int) -> str:
    head = s[:limit]
    space = head.rfind(" ")
    if space >= int(limit * 0.6):
        head = head[:space]
    return head.rstrip(" ,;:-.") + "..."


def _value(value, limit: int = 0) -> str:
    """Like _text, but placeholder values such as "N/a" or "*****" count as empty."""
    s = _text(value, limit)
    return "" if _PLACEHOLDER.match(s) else s


def _esc(s: str) -> str:
    """Escape text for a reportlab Paragraph."""
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _num(value):
    """A finite number from an int, float or numeric string, else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = re.sub(r"(?i)rs\.?|inr|[,\s%]|\u20b9", "", value)[:400]
    elif not isinstance(value, (int, float)):
        return None
    try:
        x = float(value)
    except (ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def _group(n: int) -> str:
    """Indian digit grouping: 358800 gives 3,58,800."""
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
        s = head + "," + tail
    return ("-" if n < 0 else "") + s


def _plain_number(x) -> str:
    """A number as text, no grouping: 5.0 gives 5, 2.50 gives 2.5."""
    x = _num(x)
    if x is None:
        return ""
    if x == int(x):
        return str(int(x))
    return ("%.2f" % x).rstrip("0").rstrip(".")


def _count(x) -> str:
    """A quantity with Indian grouping."""
    x = _num(x)
    if x is None:
        return ""
    x = round(x, 2)
    if x == int(x):
        return _group(int(x))
    whole = int(abs(x))
    frac = ("%.2f" % (abs(x) - whole))[1:].rstrip("0").rstrip(".")
    return ("-" if x < 0 else "") + _group(whole) + frac


def _rs(x) -> str:
    """Money as "Rs 3,58,800". Never the rupee sign."""
    x = _num(x)
    if x is None:
        return ""
    if abs(x) >= 1e15:  # too large to carry paise
        whole, frac = int(abs(x)), 0
    else:
        whole, frac = divmod(int(round(abs(x) * 100)), 100)
    s = _group(whole) + (".%02d" % frac if frac else "")
    return ("Rs -" if x < 0 else "Rs ") + s


def _positive(x):
    x = _num(x)
    return x if x is not None and x > 0 else None


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, float):
        return value != 0 and math.isfinite(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "y", "1"}
    return False


def _relaxation(value) -> str:
    """The relaxation kind in lower case, or "" when there is none."""
    s = _value(value).lower()
    return "" if s in {"", "none", "no", "false", "0"} else s


def _page(value):
    """A page number as a positive int, else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        n = int(value)
    elif isinstance(value, str):
        m = re.search(r"\d+", value)
        if not m or len(m.group()) > 6:
            return None
        n = int(m.group())
    else:
        return None
    return n if 0 < n < 100000 else None


def _pref(value) -> str:
    n = _page(value)
    return "p. %d" % n if n else ""


def _plural(n: int, one: str, many: str | None = None) -> str:
    return "%d %s" % (n, one if n == 1 else (many or one + "s"))


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(value) -> list:
    """A list of dicts from anything: other shapes and items are dropped."""
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, dict)]


def _parse_datetime(value):
    """(datetime, has_time) from an ISO or dd-mm-yyyy string, else (None, False)."""
    if not isinstance(value, str):
        return None, False
    s = value.strip()
    if not s:
        return None, False
    has_time = bool(re.search(r"\d:\d", s))
    dt = None
    try:
        dt = datetime.fromisoformat(s)
        has_time = len(s) > 10  # ISO date-only forms are 8 or 10 characters
    except ValueError:
        for fmt in (
            "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
            "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
        ):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None, False
    if dt.tzinfo is not None:
        try:
            dt = dt.astimezone(_IST).replace(tzinfo=None)
        except (OverflowError, ValueError):
            return None, False
    return dt, has_time


def _fmt_date(dt: datetime) -> str:
    return "%d %s %d" % (dt.day, _MONTHS[dt.month - 1], dt.year)


def _fmt_datetime(dt: datetime, has_time: bool = True) -> str:
    if not has_time:
        return _fmt_date(dt)
    return "%s, %02d:%02d" % (_fmt_date(dt), dt.hour, dt.minute)


def _days_left(end, has_time: bool, now: datetime) -> str:
    if end is None:
        return "No end date read"
    cutoff = end if has_time else end.replace(hour=23, minute=59, second=59)
    if cutoff < now:
        return "Closed"
    days = (cutoff.date() - now.date()).days
    if days == 0:
        return "Closes today"
    return "%s left" % _plural(days, "day")


# --------------------------------------------------------------------------
# Small drawing pieces
# --------------------------------------------------------------------------


class _Tag(Flowable):
    """A status word on a coloured wash with rounded corners."""

    def __init__(self, text: str, colours, size: float = 7.5):
        super().__init__()
        self.text = text
        self.fg, self.bg = colours
        self.size = size
        self.pad = 5
        self.width = stringWidth(text, BOLD, size) + 2 * self.pad
        self.height = size + 6.5

    def wrap(self, avail_w, avail_h):
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setFillColor(self.bg)
        c.roundRect(0, 0, self.width, self.height, 2.5, stroke=0, fill=1)
        c.setFillColor(self.fg)
        c.setFont(BOLD, self.size)
        c.drawString(self.pad, (self.height - self.size) / 2 + 1.3, self.text)


class _TickBox(Flowable):
    """An empty square for the owner to tick by hand."""

    def __init__(self, side: float = 9):
        super().__init__()
        self.side = side

    def wrap(self, avail_w, avail_h):
        return self.side, self.side + 2

    def draw(self):
        c = self.canv
        c.setStrokeColor(MUTED)
        c.setLineWidth(0.8)
        c.rect(0, 1, self.side, self.side, stroke=1, fill=0)


class _SignBox(Flowable):
    """An empty box with a caption under it ("Seal of the firm")."""

    def __init__(self, width: float, height: float, caption: str = "Seal of the firm", font: str = FONT):
        super().__init__()
        self.width = width
        self.box_h = height
        self.height = height + 12
        self.caption, self.font = caption, font

    def wrap(self, avail_w, avail_h):
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setStrokeColor(MUTED)
        c.setLineWidth(0.6)
        c.rect(0, 12, self.width, self.box_h, stroke=1, fill=0)
        c.setFillColor(MUTED)
        c.setFont(self.font, 8.5)
        c.drawString(0, 2, self.caption)


def _numbered_canvas(footer_left: str, state: dict, brand: bool = True):
    """A canvas class that writes the footer once the page total is known."""

    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_pages = []

        def showPage(self):
            self._saved_pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved_pages)
            for saved in self._saved_pages:
                self.__dict__.update(saved)
                self._footer(total)
                super().showPage()
            state["pages"] = total
            super().save()

        def _footer(self, total):
            y = 10 * mm
            self.saveState()
            self.setStrokeColor(HAIR)
            self.setLineWidth(0.6)
            self.line(MARGIN, y + 9, PAGE_W - MARGIN, y + 9)
            if brand:
                self.setFillColor(INK)
                self.setFont(BOLD, 8)
                self.drawString(MARGIN, y, BRAND)
                self.setFillColor(MUTED)
                self.setFont(FONT, 8)
                self.drawString(MARGIN + stringWidth(BRAND, BOLD, 8) + BRAND_GAP, y, footer_left)
            else:  # the letters go to the buyer: the firm's papers, not the tool's
                self.setFillColor(MUTED)
                self.setFont(LT_FONT, 8.5)
                self.drawString(MARGIN, y, footer_left)
            if brand:  # each letter is uploaded on its own: a count of the whole file would mislead
                self.drawRightString(
                    PAGE_W - MARGIN, y, "Page %d of %d" % (self._pageNumber, total)
                )
            self.restoreState()

    return NumberedCanvas


def _styles() -> dict:
    def ps(name, font=FONT, size=9.5, lead=None, colour=INK, **kw):
        return ParagraphStyle(
            name, fontName=font, fontSize=size, leading=lead or size * 1.42,
            textColor=colour, splitLongWords=1, **kw
        )

    return {
        "body": ps("body"),
        "small": ps("small", size=8.5, colour=SECONDARY),
        "intro": ps("intro", size=9, colour=SECONDARY, spaceAfter=6),
        "clause": ps("clause", size=7.5, colour=MUTED, lead=10.3),
        "label": ps("label", font=BOLD, size=7.5, lead=10, colour=ACCENT, spaceAfter=2),
        "sec_label": ps("sec_label", font=BOLD, size=7.5, lead=10, colour=ACCENT, spaceBefore=14, spaceAfter=2),
        "h1": ps("h1", font=BOLD, size=28, lead=32),
        "bidno": ps("bidno", size=13, lead=17, colour=SECONDARY),
        "h2": ps("h2", font=BOLD, size=15, lead=19, spaceAfter=3),
        "h3": ps("h3", font=BOLD, size=11, lead=14, spaceAfter=4),
        "th": ps("th", font=BOLD, size=8, lead=10.5, colour=SECONDARY),
        "th_r": ps("th_r", font=BOLD, size=8, lead=10.5, colour=SECONDARY, alignment=TA_RIGHT),
        "cell": ps("cell", size=9, lead=12.5),
        "cell_b": ps("cell_b", font=BOLD, size=9, lead=12.5),
        "cell_s": ps("cell_s", size=8.5, lead=12, colour=SECONDARY),
        "page": ps("page", size=8.5, lead=12.5, colour=MUTED, alignment=TA_RIGHT),
        "fact_l": ps("fact_l", size=8.5, lead=13, colour=MUTED),
        "fact_v": ps("fact_v", size=10, lead=13.5),
        "verdict": ps("verdict", font=BOLD, size=15, lead=19),
        "card_l": ps("card_l", size=8, lead=11, colour=MUTED),
        "card_v": ps("card_v", font=BOLD, size=12.5, lead=16),
        "card_p": ps("card_p", size=8, lead=11, colour=MUTED),
        "lh_name": ps("lh_name", font=BOLD, size=13, lead=17),
        "lh": ps("lh", size=9.5, lead=13.5, colour=SECONDARY),
        "letter": ps("letter", size=10.5, lead=15.5),
        "letter_b": ps("letter_b", font=BOLD, size=10.5, lead=15.5),
        "sign_l": ps("sign_l", size=9, lead=15.5, colour=MUTED),
        # the letters: black on white, a serif face, nothing that looks like an app
        "lh_firm": ps("lh_firm", font=LT_BOLD, size=17, lead=21, alignment=TA_CENTER),
        "lh_line": ps("lh_line", font=LT_FONT, size=9.5, lead=12.5, alignment=TA_CENTER),
        "lt": ps("lt", font=LT_FONT, size=LT_SIZE, lead=15),
        "lt_r": ps("lt_r", font=LT_FONT, size=LT_SIZE, lead=15, alignment=TA_RIGHT),
        "lt_j": ps("lt_j", font=LT_FONT, size=LT_SIZE, lead=15, alignment=TA_JUSTIFY),
        "lt_n": ps("lt_n", font=LT_FONT, size=LT_SIZE, lead=15, alignment=TA_JUSTIFY, leftIndent=8 * mm, bulletIndent=0, bulletFontName=LT_FONT, bulletFontSize=LT_SIZE),
        "lt_e": ps("lt_e", font=LT_FONT, size=LT_SIZE, lead=13.5, leftIndent=16 * mm, bulletIndent=8 * mm, bulletFontName=LT_FONT, bulletFontSize=LT_SIZE),
        "lt_s": ps("lt_s", font=LT_FONT, size=10, lead=13.5),
    }


# --------------------------------------------------------------------------
# The builder: one object holds the cleaned input and writes each section
# --------------------------------------------------------------------------


class _Pack:
    def __init__(self, parsed, profile, result):
        self.parsed = _dict(parsed)
        self.profile = _dict(profile)
        self.result = _dict(result)
        self.fields = _dict(self.parsed.get("fields"))
        self.sources = _dict(self.parsed.get("sources"))
        self.clauses = _dict(self.parsed.get("clauses"))
        self.st = _styles()
        self.blanks: list[str] = []
        self.now = _now()
        self.today = _fmt_date(self.now)

        self.bid_no = _value(self.parsed.get("bid_no"), 80)
        self.item = _value(self.fields.get("item_category"), 300)
        self.buyer, self.buyer_key = "", ""
        for key in ("organisation", "department", "ministry"):
            name = _value(self.fields.get(key), 200)
            if name:
                self.buyer, self.buyer_key = name, key
                break
        self.office = _value(self.fields.get("office"), 200)
        self.emd = _positive(self.fields.get("emd_amount"))
        # The summary is part 1. The extra terms part is left out when the list is empty.
        self.section_no = 1
        self.section_total = 5 if _rows(self.parsed.get("atc")) else 4

    # ---- lookups ----------------------------------------------------------

    def source_page(self, key):
        return _page(_dict(self.sources.get(key)).get("page"))

    def clause_page(self, key):
        return _page(_dict(self.clauses.get(key)).get("page"))

    def tender_page(self, *keys):
        """First page found for these fields: the clause page, else where it was read."""
        for key in keys:
            n = self.clause_page(key) or self.source_page(key)
            if n:
                return n
        return None

    # ---- profile values and blanks -----------------------------------------

    def blank(self, key: str, size: float) -> str:
        """Markup for a ruled blank about 50 mm wide. Records the profile key."""
        if key not in self.blanks:
            self.blanks.append(key)
        n = max(8, int(round(BLANK_W / (0.278 * size))))
        return '<u color="#6b737d" width="0.6" offset="-2">' + "\u00a0" * n + "</u>"

    def fill(self, key: str, size: float = 10.5, limit: int = 120) -> str:
        """The escaped profile value, or a ruled blank when it is missing."""
        raw = self.profile.get(key)
        if isinstance(raw, bool):
            raw = None
        s = _value(raw, limit)
        return _esc(s) if s else self.blank(key, size)

    def captioned(self, caption: str, key: str, size: float, limit: int = 120) -> str:
        """Like fill, but a blank gets a caption so the owner knows what to write on it."""
        s = self.fill(key, size, limit)
        return "%s: %s" % (caption, s) if s.startswith("<u") else s

    # ---- shared pieces ------------------------------------------------------

    def p(self, text: str, style: str) -> Paragraph:
        return Paragraph(text, self.st[style])

    def section(self, title: str, intro: str = "") -> list:
        """The tiny label and the heading of a report section."""
        self.section_no += 1
        label = "REPORT, PART %d OF %d" % (self.section_no, self.section_total)
        out = [self.p(label, "sec_label"), self.p(title, "h2")]
        if intro:
            out.append(self.p(_esc(intro), "intro"))
        return out

    def guarded(self, flow: list, rows: int = 2) -> list:
        """Keep a section heading with the start of its table.

        Measures the heading, the intro and the first rows of the table, and
        asks for a new page only when that much room is not left. The heading
        is never left alone at the foot of a page, and a long table is free to
        start right under its heading and run on.
        """
        if not flow:
            return flow
        frame_h = PAGE_H - 2 * MARGIN
        need = 14.0
        for item in flow[:-1]:
            need += item.wrap(CONTENT_W, frame_h)[1] + item.getSpaceAfter()
        last = flow[-1]
        height = last.wrap(CONTENT_W, frame_h)[1]
        if isinstance(last, Table):
            height = sum(last._rowHeights[:rows])
        need += height + 2
        return [CondPageBreak(min(need, 0.8 * frame_h))] + flow

    def table(self, data, widths, extra=(), header=True) -> Table:
        style = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        if header:
            style += [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, SECONDARY),
                ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
            ]
        style += list(extra)
        t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        t.setStyle(TableStyle(style))
        t.hAlign = "LEFT"
        return t

    # ---- 1. summary page ------------------------------------------------------

    def summary(self) -> list:
        f = self.fields
        out = [
            self.p("PAKKABID REPORT, PART 1 OF %d" % self.section_total, "label"),
            self.p("Bid pack", "h1"),
            self.p(_esc(self.bid_no) or "Bid number not read", "bidno"),
            Spacer(1, 8),
        ]

        not_read = "Not read from the tender"
        end, end_has_time = _parse_datetime(f.get("end_date"))
        if end is not None:
            end_text = _fmt_datetime(end, end_has_time)
        else:
            raw_end = f.get("end_date")
            end_text = (_value(raw_end, 60) if isinstance(raw_end, str) else "") or "No end date read"
        left = _days_left(end, end_has_time, self.now)
        if end is not None:
            left += " (counted from %s)" % self.today

        facts = [
            ("Item", self.item or not_read, self.source_page("item_category")),
            ("Buyer", self.buyer or not_read, self.source_page(self.buyer_key) if self.buyer_key else None),
            ("Quantity", _count(f.get("quantity")) or _value(f.get("quantity"), 60) or (
                "Not a count of units: this is a service" if _is_service(self.item) else not_read), self.source_page("quantity")),
            ("Bid end date", end_text, self.source_page("end_date")),
            ("Days left", left, None),
        ]
        opening, opening_has_time = _parse_datetime(f.get("opening_date"))
        if opening is not None:
            said = _fmt_datetime(opening, opening_has_time)
            if end is not None and opening < end:
                # GeM extended the bid: the PDF's opening date is older than the new closing date
                said = "After the bid closes on %s (the PDF says %s, before the extension)" % (end_text, said)
            facts.append(("Bid opening", said, self.source_page("opening_date")))
        validity = _positive(f.get("validity_days"))
        if validity:
            facts.append(("Offer validity", "%s from the bid end date" % _plural_num(validity, "day"), self.source_page("validity_days")))
        delivery = _positive(f.get("delivery_days"))
        if delivery:
            facts.append(("Delivery period", _plural_num(delivery, "day"), self.source_page("delivery_days")))
        bidder = _value(self.profile.get("name"), 200)
        if bidder:
            facts.append(("Bidder", bidder, None))

        rows = [
            [self.p(_esc(label), "fact_l"), self.p(_esc(value), "fact_v"), self.p(_pref(page), "page")]
            for label, value, page in facts
        ]
        out.append(
            self.table(
                rows,
                [34 * mm, CONTENT_W - 50 * mm, 16 * mm],
                extra=[
                    ("LINEABOVE", (0, 0), (-1, 0), 0.6, HAIR),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.6, HAIR),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ],
                header=False,
            )
        )

        # Verdict
        words, tag_word, colours = VERDICTS.get(
            _text(self.result.get("verdict")).lower(), VERDICTS["needs_review"]
        )
        tag = _Tag(tag_word, colours, size=9)
        verdict_row = Table(
            [[tag, self.p(words, "verdict")]],
            colWidths=[tag.width + 10, CONTENT_W - tag.width - 10],
        )
        verdict_row.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ])
        )
        verdict_row.hAlign = "LEFT"
        block = [Spacer(1, 16), self.p("Verdict", "h3"), verdict_row, Spacer(1, 5)]

        checks = _rows(self.result.get("checks"))
        if checks:
            tally = {}
            for c in checks:
                word = CHECK_STATUS.get(_text(c.get("status")).lower(), CHECK_STATUS["review"])[0].lower()
                tally[word] = tally.get(word, 0) + 1
            parts = ["%d %s" % (tally[w], w) for w in ("pass", "exempt", "fail", "review") if w in tally]
            block.append(self.p(_esc("%s run: %s." % (_plural(len(checks), "check"), ", ".join(parts))), "small"))
            lines = []
            for c in checks:
                status = _text(c.get("status")).lower()
                reason = _text(c.get("reason"), 160)
                if status == "pass" or not reason:
                    continue
                name = _text(c.get("name"), 80) or "Check"
                ref = _pref(c.get("page"))
                lines.append("<b>%s:</b> %s%s" % (_esc(name), _esc(reason), " (%s)" % ref if ref else ""))
            for line in lines[:5]:
                block.append(self.p(line, "small"))
            if len(lines) > 5:
                block.append(self.p("And %d more, listed under the eligibility checks." % (len(lines) - 5), "small"))
        out.append(KeepTogether(block))

        # Money at a glance
        cards = []
        if self.emd:
            cards.append(("Deposit (EMD)", _rs(self.emd), self.source_page("emd_amount")))
        pct = _positive(f.get("epbg_pct"))
        months = _positive(f.get("epbg_months"))
        if pct or months:
            value = ""
            if pct:
                value = "%s%%" % _plain_number(pct)
            if months:
                value = (value + " for " if value else "For ") + _plural_num(months, "month")
            cards.append(("Performance guarantee", value, self.source_page("epbg_pct") or self.source_page("epbg_months")))
        est = _positive(f.get("estimated_value"))
        if est:
            cards.append(("Estimated value", _rs(est), self.source_page("estimated_value")))

        money = [Spacer(1, 14), self.p("Money at a glance", "h3")]
        if cards:
            gap = 4 * mm
            card_w = (CONTENT_W - 2 * gap) / 3
            row, widths, style = [], [], [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
            for i, (label, value, page) in enumerate(cards):
                if i:
                    row.append("")
                    widths.append(gap)
                col = len(row)
                row.append([
                    self.p(_esc(label), "card_l"),
                    self.p(_esc(value), "card_v"),
                    self.p(_pref(page) or "&nbsp;", "card_p"),
                ])
                widths.append(card_w)
                style.append(("BOX", (col, 0), (col, 0), 0.6, HAIR))
            t = Table([row], colWidths=widths)
            t.setStyle(TableStyle(style))
            t.hAlign = "LEFT"
            money.append(t)
        else:
            money.append(self.p("No deposit, guarantee or estimated value was read from the tender.", "small"))
        out.append(KeepTogether(money))

        out += [Spacer(1, 16), HRFlowable(width="100%", thickness=0.6, color=HAIR, spaceAfter=6), self.p(PREPARED_LINE, "small")]
        return out

    # ---- 2. eligibility checks ---------------------------------------------------

    def checks(self) -> list:
        out = self.section(
            "Eligibility checks",
            "What the tender asks, what the firm has, and the page of the tender each check was read from.",
        )
        checks = _rows(self.result.get("checks"))
        if not checks:
            out.append(self.p("No eligibility checks were returned for this bid.", "body"))
            return out

        data = [[
            self.p("Condition", "th"), self.p("Tender asks", "th"), self.p("Firm has", "th"),
            self.p("Result", "th"), self.p("Page", "th_r"),
        ]]
        extra = []
        for c in checks:
            word, colours = CHECK_STATUS.get(_text(c.get("status")).lower(), CHECK_STATUS["review"])
            r = len(data)
            data.append([
                self.p(_esc(_text(c.get("name"), 160) or "Unnamed check"), "cell_b"),
                self.p(_esc(_text(c.get("required"), 200) or "Not stated"), "cell"),
                self.p(_esc(_text(c.get("company"), 200) or "Not stated"), "cell"),
                _Tag(word, colours),
                self.p(_pref(c.get("page")), "page"),
            ])
            under = []
            reason = _text(c.get("reason"), 300)
            if reason:
                under.append(self.p(_esc(reason), "cell_s"))
            clause = _text(c.get("clause"), 300)
            if clause:
                under.append(self.p("Tender text: " + _esc(clause), "clause"))
            if not under:
                under.append(self.p("No clause text was returned for this check.", "clause"))
            data.append([under, "", "", "", ""])
            extra += [
                ("SPAN", (0, r + 1), (-1, r + 1)),
                ("NOSPLIT", (0, r), (-1, r + 1)),
                ("BOTTOMPADDING", (0, r), (-1, r), 1),
                ("TOPPADDING", (0, r + 1), (-1, r + 1), 0),
                ("BOTTOMPADDING", (0, r + 1), (-1, r + 1), 7),
                ("LINEBELOW", (0, r + 1), (-1, r + 1), 0.6, HAIR),
            ]
        widths = [50 * mm, 40 * mm, 40 * mm, 28 * mm, CONTENT_W - 158 * mm]
        out.append(self.table(data, widths, extra))
        return out

    # ---- 3. document checklist ---------------------------------------------------

    def documents(self) -> list:
        out = self.section("Document checklist")
        docs = _rows(self.result.get("documents"))
        if not docs:
            out.append(self.p("No documents were listed for this bid.", "body"))
            return out

        def is_have(d):
            return _text(d.get("status")).lower() == "have"

        ready = sum(1 for d in docs if is_have(d))
        count_line = "%s asked, %d ready, %d to arrange" % (
            _plural(len(docs), "document"), ready, len(docs) - ready,
        )
        out.append(self.p("<b>%s</b>. Tick each box once the document is uploaded with the bid." % count_line, "intro"))

        data = [[self.p("", "th"), self.p("Document", "th"), self.p("Status", "th"), self.p("Page", "th_r")]]
        ordered = [d for d in docs if not is_have(d)] + [d for d in docs if is_have(d)]
        for d in ordered:
            have = is_have(d)
            data.append([
                _TickBox(),
                self.p(_esc(_text(d.get("name"), 300) or "Unnamed document"), "cell"),
                _Tag("Have" if have else "Missing", _GREEN if have else _RED),
                self.p(_pref(d.get("page")), "page"),
            ])
        widths = [8 * mm, CONTENT_W - 52 * mm, 28 * mm, 16 * mm]
        out.append(self.table(data, widths, [("LINEBELOW", (0, 1), (-1, -1), 0.6, HAIR)]))
        return out

    # ---- 4. warnings -------------------------------------------------------------

    def warnings(self) -> list:
        out = self.section("Warnings")
        items = []
        for i, w in enumerate(_rows(self.result.get("warnings"))):
            title = _text(w.get("title"), 300)
            detail = _text(w.get("detail"), 800)
            if not title:
                title, detail = detail, ""
            if not title:
                continue
            word, colours, rank = WARNING_LEVEL.get(_text(w.get("level")).lower(), ("Info", _BLUE, 3))
            items.append((rank, i, word, colours, title, detail, w))
        if not items:
            out.append(self.p("No warnings were raised for this bid.", "body"))
            return out

        items.sort(key=lambda t: (t[0], t[1]))
        data = [[self.p("Level", "th"), self.p("Warning", "th"), self.p("Page", "th_r")]]
        for _rank, _i, word, colours, title, detail, w in items:
            cell = [self.p(_esc(title), "cell_b")]
            if detail:
                cell.append(self.p(_esc(detail), "cell"))
            clause = _text(w.get("clause"), 300)
            if clause:
                cell.append(self.p("Tender text: " + _esc(clause), "clause"))
            data.append([_Tag(word, colours), cell, self.p(_pref(w.get("page")), "page")])
        widths = [24 * mm, CONTENT_W - 40 * mm, 16 * mm]
        out.append(self.table(data, widths, [("LINEBELOW", (0, 1), (-1, -1), 0.6, HAIR)]))
        return out

    # ---- 5. buyer's extra terms -----------------------------------------------------

    def extra_terms(self) -> list:
        atc = _rows(self.parsed.get("atc"))
        if not atc:
            return []
        out = self.section(
            "Buyer's extra terms",
            "Terms the buyer added to this bid, shortened. Read each in full on the page shown.",
        )
        data = [[self.p("No.", "th"), self.p("Term", "th"), self.p("Page", "th_r")]]
        last = 0
        for i, a in enumerate(atc, start=1):
            # The tender's own number, shown only while it rises. A number that
            # goes back is a piece the parser split off the term above it.
            n = _page(a.get("n")) or i
            number = "%d." % n if n > last else ""
            last = max(last, n)
            heading = _text(a.get("heading"), 160) or "Term"
            text = _text(a.get("text"), 400)
            cell = [self.p(_esc(heading), "cell_b")]
            if text:
                cell.append(self.p(_esc(text), "cell_s"))
            data.append([self.p(number, "cell"), cell, self.p(_pref(a.get("page")), "page")])
        widths = [10 * mm, CONTENT_W - 26 * mm, 16 * mm]
        out.append(self.table(data, widths, [("LINEBELOW", (0, 1), (-1, -1), 0.6, HAIR)]))
        return out

    # ---- 6. draft declarations --------------------------------------------------------

    def declaration_list(self) -> list:
        f, p = self.fields, self.profile
        is_mse = _truthy(p.get("is_mse"))
        is_startup = _truthy(p.get("is_startup"))
        chosen = [
            (T_BLACKLIST, self.body_blacklist),
            (T_LAND_BORDER, self.body_land_border),
            (T_ACCEPT, self.body_accept),
        ]
        # The MSE Policy leaves traders out: a reseller of goods can ask only for a relaxation the bid gives.
        covered = self.mse_maker()
        if is_mse and (
            _relaxation(f.get("mse_relaxation"))
            or (covered and (_truthy(f.get("mse_purchase_pref")) or self.emd))
        ):
            chosen.append((T_MSE, self.body_mse))
        if is_startup and _relaxation(f.get("startup_relaxation")):
            chosen.append((T_STARTUP, self.body_startup))
        if _truthy(f.get("mii_only_local")) or _truthy(f.get("mii_purchase_pref")):
            pct = _num(p.get("local_content_pct"))
            c2 = _positive(f.get("local_content_class2_pct")) or 20
            # Below the Class-II floor the firm is a non-local supplier: there is nothing it can certify.
            if pct is None or pct < 0 or pct >= c2:
                chosen.append((T_LOCAL, self.body_local))
        # Same rule as the engine's emd_exempt: an MSE asks when it makes the goods or provides the service,
        # as the standard GeM EMD clause leaves traders out. A startup always asks.
        if self.emd and (self.mse_maker() or is_startup):
            chosen.append((T_EMD, self.body_emd))
        return chosen

    def mse_maker(self) -> bool:
        """An MSE the Policy covers: it makes the goods it offers (profile is_oem), or the bid is for a service,
        where the bidder is the service provider. Only a reseller of goods is left out."""
        return _truthy(self.profile.get("is_mse")) and (
            _truthy(self.profile.get("is_oem")) or _is_service(self.fields.get("item_category")))

    def bid_ref(self) -> str:
        return "bid number %s" % _esc(self.bid_no) if self.bid_no else "this bid"

    def bid_link(self, word: str) -> str:
        """ " against bid number N" or " for bid number N", or nothing when no number was read."""
        return " %s bid number %s" % (word, _esc(self.bid_no)) if self.bid_no else ""

    def letter_item(self) -> str:
        """The item name for use inside a sentence. A very long name is left out, not cut."""
        item = _value(self.fields.get("item_category"))
        return _esc(item) if item and len(item) <= 160 else ""

    def item_ref(self) -> str:
        item = self.letter_item()
        return " for %s" % item if item else ""

    def on_page(self, n, prefix="as the tender provides") -> str:
        return "%s on page %d" % (prefix, n) if n else prefix

    def firm(self) -> str:
        return self.fill("name")

    # ---- the declarations, in the standard wording of government letters ----------

    def body_blacklist(self) -> list:
        return [
            "We, %s, hereby undertake that our firm is not blacklisted, debarred or suspended by any "
            "Ministry or Department of the Central Government or of any State Government, any Public Sector "
            "Undertaking, autonomous body or other public procurement organisation as on the date of submission "
            "of our bid%s%s."
            % (self.firm(), self.bid_link("against"), self.item_ref()),
            "We shall inform the buyer at once if this position changes before the bid is decided or while any "
            "resulting contract is in force.",
            "We understand that if this undertaking is found to be false at any stage, the buyer may reject our "
            "bid, cancel the contract and take such other action as is permissible under the terms of the bid "
            "and the applicable rules.",
        ]

    def body_land_border(self) -> list:
        service = _is_service(self.fields.get("item_category"))
        first = (
            "We have read the clause regarding restrictions on procurement from a bidder of a country which "
            "shares a land border with India%s, under Rule 144 (xi) of the General Financial Rules, 2017 and the "
            "Order (Public Procurement No. 4) of the Department of Expenditure dated 23 February 2023, as amended "
            "from time to time."
            % (" and on sub-contracting to contractors from such countries" if service else "")
        )
        second = "We certify that %s is not from such a country%s." % (
            self.firm(),
            " and will not sub-contract any work under this bid to a contractor from such a country unless such "
            "contractor is registered with the Competent Authority" if service else "",
        )
        return [
            first,
            second + " We hereby certify that this bidder fulfils all requirements in this regard and is "
            "eligible to be considered.",
            "We understand that if this certificate is found to be false, our bid is liable to be rejected and "
            "action may be taken against us under the terms of the bid and the applicable rules.",
        ]

    def body_accept(self) -> list:
        f = self.fields
        out = [
            "We, %s, have read and understood the bid document%s%s, including the General Terms and Conditions "
            "of GeM, the buyer's Additional Terms and Conditions (ATC) and the specifications."
            % (self.firm(), self.bid_link("for"), self.item_ref()),
            "We accept all the terms and conditions of the bid unconditionally and without any deviation. "
            "We have not attached any condition of our own to our bid.",
        ]
        validity = _positive(f.get("validity_days"))
        delivery = _positive(f.get("delivery_days"))
        more = []
        if validity:
            more.append(
                "Our offer shall remain valid for %s from the bid end date, %s."
                % (_plural_num(validity, "day"), self.on_page(self.source_page("validity_days"), "as the bid document asks"))
            )
        else:
            more.append("Our offer shall remain valid for the period the bid document asks.")
        if delivery:
            more.append("We shall complete delivery within %s, as stated in the bid document." % _plural_num(delivery, "day"))
        out.append(" ".join(more))
        return out

    def body_mse(self) -> list:
        f = self.fields
        role = ("the service provider for the services offered" if _is_service(f.get("item_category"))
                else "the manufacturer of the goods offered" if _truthy(self.profile.get("is_oem")) else "")
        first = (
            "We hereby declare that %s is a Micro or Small Enterprise registered on the Udyam Registration "
            "portal of the Ministry of Micro, Small and Medium Enterprises, with Udyam Registration Number %s, "
            "and that this registration is valid on the date of submission of our bid%s."
            % (self.firm(), self.fill("udyam_no"), "; we are %s" % role if role else "")
        )
        asks, pages = [], []
        kind = _relaxation(f.get("mse_relaxation"))
        if kind:
            asks.append("the relaxation in %s" % _relaxation_words(kind))
            pages.append(self.tender_page("mse_relaxation"))
        if role and _truthy(f.get("mse_purchase_pref")):  # the Policy leaves traders out
            asks.append("the purchase preference")
            pages.append(self.tender_page("mse_purchase_pref"))
        policy = "under the Public Procurement Policy for Micro and Small Enterprises Order, 2012" if role else ""
        if asks:
            ask = "We request that %s for Micro and Small Enterprises%s be applied to our bid, %s." % (
                " and ".join(asks), " " + policy if policy else "", _on_pages(pages))
        else:
            ask = "We request that the provisions for Micro and Small Enterprises in the bid document%s be applied to our bid." % (
                ", %s," % policy if policy else "")
        return [
            first,
            ask,
            "A self-attested copy of our Udyam Registration Certificate is enclosed. We shall inform the buyer "
            "of any change in this status while the bid or any resulting contract is open.",
        ]

    def body_startup(self) -> list:
        kind = _relaxation(self.fields.get("startup_relaxation"))
        return [
            "We hereby declare that %s is a startup recognised by the Department for Promotion of Industry and "
            "Internal Trade (DPIIT) under the Startup India initiative, with recognition number %s, and that this "
            "recognition is valid on the date of submission of our bid." % (self.firm(), self.fill("dpiit_no")),
            "We request that the relaxation in %s for startups be applied to our bid, %s."
            % (_relaxation_words(kind), self.on_page(self.tender_page("startup_relaxation"))),
            "A self-attested copy of our DPIIT recognition certificate is enclosed. We shall inform the buyer "
            "of any change in this status while the bid or any resulting contract is open.",
        ]

    def body_local(self) -> list:
        f = self.fields
        pct = _num(self.profile.get("local_content_pct"))
        c1 = _positive(f.get("local_content_class1_pct")) or 50
        c2 = _positive(f.get("local_content_class2_pct")) or 20
        if pct is not None and pct >= 0:
            pct_text = _plain_number(pct)
            # declaration_list makes no certificate for a figure below the Class-II floor
            kind = "a 'Class-I local supplier'" if pct >= c1 else "a 'Class-II local supplier'"
        else:
            pct_text = self.blank("local_content_pct", LT_SIZE)
            kind = "a 'Class-I local supplier' / 'Class-II local supplier' (strike out what does not apply)"
        item = self.letter_item()
        goods = "the %s offered by %s against %s" % ("item, %s," % item if item else "item(s)", self.firm(), self.bid_ref())
        first = ("We hereby certify that %s %s the minimum local content requirement for %s, as defined in the "
                 "Public Procurement (Preference to Make in India) Order, 2017 and its revisions. The local "
                 "content of the offered item is %s percent." % (goods, "meets" if item else "meet", kind, pct_text))
        parts = []
        if _positive(f.get("local_content_class1_pct")):
            parts.append("%s percent for a Class-I local supplier" % _plain_number(c1))
        if _positive(f.get("local_content_class2_pct")):
            parts.append("%s percent for a Class-II local supplier" % _plain_number(c2))
        if parts:
            page = self.tender_page("local_content_class1_pct", "local_content_class2_pct")
            first += " The bid document sets a minimum of %s%s." % (" and ".join(parts), " (page %d)" % page if page else "")
        # Never the registered office: value is added where the goods are made, which only the firm can say.
        def written(key, what, limit=120):
            v = self.fill(key, LT_SIZE, limit)
            return "%s (%s)" % (v, what) if v.startswith("<u") else v
        if _is_service(f.get("item_category")):  # work, not goods: there is no manufacturer and no works
            where = ("The services are provided by us, and the local value addition is made at %s."
                     % written("service_place", "place the services are provided from", 240))
        elif _truthy(self.profile.get("is_oem")):
            where = "The local value addition is made at our works at %s." % written("works_address", "address of the works", 240)
        else:  # a reseller: GeM asks for the maker's own certificate of the percentage and the place
            where = ("The item is manufactured by %s. The local value addition is made at the manufacturer's works "
                     "at %s. The manufacturer's certificate of the percentage of local content and of this location "
                     "is enclosed." % (written("oem_name", "name of the manufacturer"),
                                       written("works_address", "address of the works", 240)))
        return [
            first,
            where,
            "We shall give the buyer the details and the records that support this certificate if asked. We "
            "understand that a false declaration is a breach of the Code of Integrity under Rule 175 (1)(i)(h) of "
            "the General Financial Rules, for which a bidder can be debarred for up to two years under Rule "
            "151 (iii), along with any other action permissible under law.",
        ]

    def body_emd(self) -> list:
        p = self.profile
        src = self.source_page("emd_amount")
        kinds = []
        if self.mse_maker():
            role = ("the service provider for the services offered" if _is_service(self.fields.get("item_category"))
                    else "the manufacturer of the goods offered")
            kinds.append("a Micro or Small Enterprise with Udyam Registration Number %s and %s" % (self.fill("udyam_no"), role))
        if _truthy(p.get("is_startup")):
            kinds.append("a startup recognised by DPIIT with recognition number %s" % self.fill("dpiit_no"))
        return [
            "The bid document for %s asks for an Earnest Money Deposit (EMD) of %s%s."
            % (self.bid_ref(), _rs(self.emd), ", stated on page %d" % src if src else ""),
            "%s is %s." % (self.firm(), " and ".join(kinds)),
            "We request exemption from submission of the EMD, %s and in the General Terms and Conditions of "
            "GeM. A copy of the supporting certificate is enclosed. We understand that the buyer will decide on "
            "this request under the terms of the bid." % self.on_page(self.tender_page("emd_amount")),
        ]

    def body_cover(self, titles) -> list:
        docs = []
        if T_MSE in titles or (T_EMD in titles and self.mse_maker()):
            docs.append("Udyam Registration Certificate (self-attested copy)")
        if T_STARTUP in titles or (T_EMD in titles and _truthy(self.profile.get("is_startup"))):
            docs.append("DPIIT recognition certificate (self-attested copy)")
        if (T_LOCAL in titles and not _truthy(self.profile.get("is_oem"))
                and not _is_service(self.fields.get("item_category"))):
            docs.append("Manufacturer's certificate of local content")
        for d in _rows(self.result.get("documents")):
            d = _dict(d)
            name = _value(d.get("name"), 120)
            # Only a paper the firm holds and uploads under this name: not a missing one, not a criterion
            # relaxed for it (the certificate above stands in), not one GeM reads from the profile.
            if (not name or _value(d.get("status")).lower() != "have"
                    or re.match(r"additional doc|udyam|dpiit", name, re.I)
                    # the local content letter, or the maker's certificate listed above, is this paper
                    or (T_LOCAL in titles and re.match(r"local content certificate", name, re.I))
                    or re.match(r"relaxed", _value(d.get("note")), re.I)
                    or re.match(r"nothing to upload", _value(d.get("proof")), re.I)):
                continue
            name = re.sub(r"\s*\(requested in atc\)", " (as asked in the ATC)", name, flags=re.I)
            if name not in docs:
                docs.append(name)
        enclosed = [_esc(t) for t in titles] + [_esc(d) for d in docs]
        return [
            "With reference to the above bid, we, %s, have submitted our bid on the GeM portal%s, in accordance "
            "with the terms and conditions of the bid." % (self.firm(), self.item_ref()),
            ("We enclose the following documents in support of our bid:", enclosed),
            "We confirm that the information given in our bid and in these documents is true and correct. We "
            "understand that our bid is liable to be rejected if any of it is found to be false.",
            "We request you to kindly consider our bid.",
        ]

    # ---- one letter, as a model both the PDF and the Word file are drawn from ----------

    def ref_no(self, n: int) -> str:
        name = _value(self.profile.get("name"), 120)
        words = [w for w in re.split(r"[\s,]+", name) if w and w.lower() not in _NOT_INITIALS]
        initials = "".join(w[0] for w in words if w[0].isalnum()).upper()[:5]
        tail = re.sub(r"\D", "", self.bid_no)[-7:] if self.bid_no else ""
        return "/".join(x for x in (initials or "REF", "GeM", tail, "%02d" % n) if x)

    def bid_date(self) -> str:
        dt, _ = _parse_datetime(self.fields.get("dated"))
        return _fmt_long(dt) if dt else ""

    def heads(self) -> dict:
        """The parts every letter shares, as markup. Asked once, in this order, so blanks are listed in it."""
        name = _value(self.profile.get("name"), 120)
        firm = _esc(name.upper()) if name else self.captioned("Firm name", "name", 17)
        address = self.captioned("Address", "address", 9.5, 240)
        ids = "GSTIN: %s &nbsp;|&nbsp; PAN: %s" % (self.fill("gstin", 9.5, 40), self.fill("pan", 9.5, 40))
        udyam = _value(self.profile.get("udyam_no"), 40)
        if udyam:
            ids += " &nbsp;|&nbsp; Udyam: %s" % _esc(udyam)
        contact = []
        for key, word in (("phone", "Phone"), ("email", "Email"), ("website", "Web")):
            v = _value(self.profile.get(key), 80)
            if v:
                contact.append("%s: %s" % (word, _esc(v)))
        to = []
        for v in (self.office, *(_value(self.fields.get(k), 200) for k in ("organisation", "department", "ministry"))):
            if v and v not in to:
                to.append(v)
        return {
            "firm": firm, "address": address, "ids": ids, "contact": " &nbsp;|&nbsp; ".join(contact),
            "to": ["The Buyer"] + [_esc(_text(v, 120)) for v in to],
            "signatory": self.fill("signatory_name", LT_SIZE, 80),
            "designation": self.fill("signatory_designation", LT_SIZE, 80),
            "place": self.fill("place", LT_SIZE, 60),
            "for_firm": _esc(name.upper()) if name else self.fill("name", LT_SIZE),
        }

    def letter_model(self, n: int, title: str, paragraphs: list) -> dict:
        ref = "<b>Reference:</b> %s%s%s." % (
            "GeM Bid No. %s" % _esc(self.bid_no) if self.bid_no else "Our bid on GeM",
            " dated %s" % self.bid_date() if self.bid_date() else "", self.item_ref())
        return {"title": title, "ref_no": self.ref_no(n), "reference": ref, "paras": paragraphs}

    def letter_flow(self, h: dict, m: dict) -> list:
        st = self.st
        firm_style = self.st["lh_firm"]
        if len(re.sub(r"<[^>]+>|&\w+;", "x", h["firm"])) > 48:
            firm_style = ParagraphStyle("lh_firm_s", parent=firm_style, fontSize=12.5, leading=15.5)
        out = [Paragraph(h["firm"], firm_style), Spacer(1, 2), self.p(h["address"], "lh_line"), self.p(h["ids"], "lh_line")]
        if h["contact"]:
            out.append(self.p(h["contact"], "lh_line"))
        out += [HRFlowable(width="100%", thickness=1.4, color=INK, spaceBefore=6, spaceAfter=1.2),
                HRFlowable(width="100%", thickness=0.5, color=INK, spaceAfter=12)]
        refrow = Table([[Paragraph("Ref. No.: %s" % _esc(m["ref_no"]), st["lt"]), Paragraph("Date: %s" % _fmt_long(self.now), st["lt_r"])]],
                       colWidths=[CONTENT_W * 0.6, CONTENT_W * 0.4])
        refrow.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), LT_FONT), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                    ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        out += [refrow, Spacer(1, 9), self.p("To,", "lt")]
        to = h["to"]
        for i, line in enumerate(to):
            out.append(self.p(line + ("," if i < len(to) - 1 else "."), "lt"))
        out += [Spacer(1, 9), self.p("<b>Subject: %s</b>" % _esc(m["title"]), "lt"), Spacer(1, 2),
                self.p(m["reference"], "lt_j"), Spacer(1, 8), self.p("Sir/Madam,", "lt")]
        numbered = len(m["paras"]) > 1
        last = len(out)
        for i, para in enumerate(m["paras"], start=1):
            text, items = (para if isinstance(para, tuple) else (para, []))
            last = len(out)
            out.append(Spacer(1, 5))
            out.append(Paragraph(text, st["lt_n"], bulletText="%d." % i) if numbered else self.p(text, "lt_j"))
            for k, item in enumerate(items):
                out.append(Paragraph(item, st["lt_e"], bulletText="(%s)" % _letter_no(k)))
        right = [self.p("Yours faithfully,", "lt"), self.p("For <b>%s</b>" % h["for_firm"], "lt"), Spacer(1, 14 * mm),
                 self.p("(Signature of the Authorised Signatory)", "lt_s"),
                 self.p("Name: %s" % h["signatory"], "lt"), self.p("Designation: %s" % h["designation"], "lt")]
        left = [Spacer(1, 22), self.p("Place: %s" % h["place"], "lt"), self.p("Date: %s" % _fmt_long(self.now), "lt"),
                Spacer(1, 6), _SignBox(34 * mm, 20 * mm, "Seal of the firm", LT_FONT)]
        sign = Table([[left, right]], colWidths=[CONTENT_W * 0.42, CONTENT_W * 0.58])
        sign.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), LT_FONT), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        # the last paragraph stays with the signature, so no page holds a signature and seal with no text
        tail = out[last:]
        del out[last:]
        out.append(KeepTogether(tail + [Spacer(1, 12), sign]))
        return out

    def letter_docx(self, h: dict, m: dict, first: bool) -> list:
        D = docx_lite
        long_name = len(re.sub(r"<[^>]+>|&\w+;", "x", h["firm"])) > 48  # same rule as letter_flow
        out = [D.para(h["firm"], size=12.5 if long_name else 17, bold=True, align="center", after=2, page_break=not first),
               D.para(h["address"], size=9.5, align="center", after=0), D.para(h["ids"], size=9.5, align="center", after=0)]
        if h["contact"]:
            out.append(D.para(h["contact"], size=9.5, align="center", after=0))
        out += [D.para("", double_rule=True, after=10, size=4, line=1),
                D.para("Ref. No.: %s\tDate: %s" % (_esc(m["ref_no"]), _fmt_long(self.now)), right_tab=True, after=9),
                D.para("To,", after=0)]
        to = h["to"]
        out += [D.para(line + ("," if i < len(to) - 1 else "."), after=0) for i, line in enumerate(to)]
        out += [D.para("Subject: %s" % _esc(m["title"]), bold=True, before=9, after=2),
                D.para(m["reference"], align="justify", after=8), D.para("Sir/Madam,", after=5)]
        numbered = len(m["paras"]) > 1
        for i, para in enumerate(m["paras"], start=1):
            text, items = (para if isinstance(para, tuple) else (para, []))
            out.append(D.para(("%d.\t" % i if numbered else "") + text, align="justify", left=8 if numbered else 0,
                              hanging=8 if numbered else 0, after=0 if items else 5, keep_next=i == len(m["paras"])))
            out += [D.para("(%s)\t%s" % (_letter_no(k), item), left=16, hanging=8, line=1,
                           after=5 if k == len(items) - 1 else 0) for k, item in enumerate(items)]
        # The closing starts at 42% of the width as in the PDF, with Place, Date and Seal to its left: one tab
        # stop there, so no table is needed.
        col = 0.42 * D.TEXT_W / 56.7  # mm
        # A hanging indent as wide as the tab: the first line still starts at the margin, and a long firm name,
        # signatory or designation wraps under the right column, not back at the margin under "Place:".
        hang = dict(tab=col, left=col, hanging=col)
        two = dict(keep_next=True, **hang)
        place = "Place: %s" % h["place"]
        typed = re.sub(r"&\w+;", "x", re.sub(r"<[^>]+>", "", place))
        # a typed place that would reach the tab stop gets a line of its own (a blank is 22 underscores: it fits)
        fits = h["place"].startswith("<u") or stringWidth(typed, LT_FONT, LT_SIZE) < 0.42 * D.TEXT_W / 20 - 12
        out += [D.para("\tYours faithfully,", before=12, after=0, **two),
                D.para("%s\tFor <b>%s</b>" % (place if fits else "", h["for_firm"]), after=0, **two)]
        if not fits:
            out.append(D.para(place, after=0, keep_next=True))
        out += [D.para("Date: %s" % _fmt_long(self.now), after=26, keep_next=True),  # this line + 26 pt: room to sign
                D.para("\t(Signature of the Authorised Signatory)", size=10, after=0, **two),
                D.para("Seal of the firm\tName: %s" % h["signatory"], after=0, **two),
                D.para("\tDesignation: %s" % h["designation"], after=0, **hang)]
        return out

    # ---- the list of letters, at the end of the report -----------------------------

    def letters_section(self, titles) -> list:
        out = self.section("Letters to sign", "They are in a separate file, with the firm's letterhead typed at the "
                           "top and no PakkaBid name on them. There is a Word copy too, to edit.")
        rows = [[self.p("No.", "th"), self.p("Letter", "th")]]
        for i, t in enumerate([T_COVER] + list(titles), start=1):
            rows.append([self.p(str(i), "cell"), self.p(_esc(t), "cell")])
        out.append(self.table(rows, [14 * mm, CONTENT_W - 14 * mm]))
        out.append(Spacer(1, 8))
        if self.blanks:
            text = "<b>Left blank to fill by hand:</b> %s." % ", ".join(BLANK_LABELS.get(b, b) for b in self.blanks)
            boxed = [BLANK_LABELS.get(b, b) for b in self.blanks if b not in HAND_ONLY]
            if len(boxed) == len(self.blanks):
                text += " Add them to the company profile and make the pack again to have them filled in."
            elif boxed:
                text += (" The company profile has a box for these: %s. Add them there and make the pack again to "
                         "have them filled in." % ", ".join(boxed))
            out.append(self.p(text, "body"))
            out.append(Spacer(1, 6))
        for i, step in enumerate((
            "Read every letter against the tender and the firm's own records.",
            "Print the PDF on plain paper, sign each letter and put the seal. For printed letterhead paper, use "
            "the Word copy and delete the typed letterhead lines at the top first.",
            "Scan and upload each one on GeM where the bid asks for it, with the documents listed in the covering "
            "letter. If you upload any other document, add it to that list in the Word copy.",
        ), start=1):
            out.append(self.p("%d. %s" % (i, step), "body"))
        return out

    # ---- put it together ------------------------------------------------------------

    def letters(self):
        """The covering letter and the declarations: (models, declaration titles, shared heads)."""
        h = self.heads()
        chosen = self.declaration_list()
        titles = [t for t, _ in chosen]
        models = [self.letter_model(1, T_COVER, self.body_cover(titles))]
        for i, (title, body) in enumerate(chosen, start=2):
            models.append(self.letter_model(i, title, body()))
        return models, titles, h

    def story(self, titles):
        self.section_total += 1  # the list of letters closes the report
        story = self.summary()
        story.append(PageBreak())
        story += self.guarded(self.checks(), rows=3)  # header row + one check (two rows)
        story += self.guarded(self.documents())
        story += self.guarded(self.warnings())
        story += self.guarded(self.extra_terms())
        story += self.guarded(self.letters_section(titles))
        return story

    def letters_story(self, models, h):
        story = []
        for i, m in enumerate(models):
            if i:
                story.append(PageBreak())
            story += self.letter_flow(h, m)
        return story


def _letter_no(k: int) -> str:
    return "abcdefghijklmnopqrstuvwxyz"[k] if k < 26 else str(k + 1)


def _fmt_long(dt: datetime) -> str:
    return "%02d %s %d" % (dt.day, _MONTHS_LONG[dt.month - 1], dt.year)


def _plural_num(x, unit: str) -> str:
    """A count with its unit: 1 day, 180 days, 2.5 days."""
    s = _plain_number(x)
    return "%s %s" % (s, unit if s == "1" else unit + "s")


def _relaxation_words(kind: str) -> str:
    return {
        "experience": "prior experience",
        "turnover": "turnover",
        "experience_and_turnover": "prior experience and turnover",
    }.get(kind, "the eligibility criteria")


def _on_pages(pages) -> str:
    seen = []
    for n in pages:
        if n and n not in seen:
            seen.append(n)
    seen.sort()
    if not seen:
        return "as the tender provides"
    if len(seen) == 1:
        return "as the tender provides on page %d" % seen[0]
    return "as the tender provides on pages %s and %d" % (
        ", ".join(str(n) for n in seen[:-1]), seen[-1],
    )


# --------------------------------------------------------------------------
# Public interface
# --------------------------------------------------------------------------


def _paths(out_path: str):
    stem = out_path[:-4] if out_path.lower().endswith(".pdf") else out_path
    return stem + "-letters.pdf", stem + "-letters.docx"


def build_pack(parsed: dict, profile: dict, result: dict, out_path: str) -> dict:
    """Writes the report to out_path, the letters to <out>-letters.pdf and <out>-letters.docx. Returns
    {"path", "pages", "declarations", "blanks", "letters_path", "letters_pages", "docx_path", "letters"}"""
    out_path = os.fspath(out_path)
    folder = os.path.dirname(out_path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    letters_path, docx_path = _paths(out_path)

    pack = _Pack(parsed, profile, result)
    models, titles, heads = pack.letters()  # first, so every blank is known for the report's last part
    story = pack.story(titles)

    footer = "Bid pack, bid number not read"
    if pack.bid_no:
        room = (CONTENT_W - stringWidth("Page 999 of 999", FONT, 8) - 12
                - stringWidth(BRAND, BOLD, 8) - BRAND_GAP)
        shown = pack.bid_no
        footer = "Bid pack, bid no. %s" % shown
        while stringWidth(footer, FONT, 8) > room and len(shown) > 1:
            shown = shown[:-1]
            footer = "Bid pack, bid no. %s..." % shown
    plain = dict(leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame = Frame(MARGIN, MARGIN, CONTENT_W, PAGE_H - 2 * MARGIN, id="page", **plain)

    state = {"pages": 0}
    doc = BaseDocTemplate(
        out_path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=MARGIN,
        title="Bid pack %s" % pack.bid_no if pack.bid_no else "Bid pack",
        author="PakkaBid", subject="Bid pack for review", creator="PakkaBid", invariant=1,
    )
    doc.addPageTemplates([PageTemplate(id="report", frames=[frame])])
    doc.build(story, canvasmaker=_numbered_canvas(footer, state))

    firm = _value(_dict(profile).get("name"), 120)
    lstate = {"pages": 0}
    ldoc = BaseDocTemplate(
        letters_path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=MARGIN + 4 * mm,
        title="Bid documents, GeM bid %s" % pack.bid_no if pack.bid_no else "Bid documents",
        author=firm, subject="Covering letter and declarations", creator=firm, invariant=1,
        initialFontName=LT_FONT,  # no stray Helvetica in the letters
    )
    lframe = Frame(MARGIN, MARGIN + 4 * mm, CONTENT_W, PAGE_H - 2 * MARGIN - 4 * mm, id="letter", **plain)
    ldoc.addPageTemplates([PageTemplate(id="letter", frames=[lframe])])
    ldoc.build(pack.letters_story(models, heads),
               canvasmaker=_numbered_canvas("GeM Bid No. %s" % _text(pack.bid_no, 40) if pack.bid_no else "", lstate, brand=False))

    paras = []
    for i, m in enumerate(models):
        paras += pack.letter_docx(heads, m, first=i == 0)
    docx_lite.write(docx_path, paras, title=ldoc.title, author=firm)

    return {
        "path": out_path,
        "pages": state["pages"],
        "declarations": titles,
        "blanks": list(pack.blanks),
        "letters_path": letters_path,
        "letters_pages": lstate["pages"],
        "docx_path": docx_path,
        "letters": [T_COVER] + list(titles),
    }


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 2:
        print("usage: python bidpack.py <input.json> <out.pdf>", file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        print('The JSON file must hold {"parsed": ..., "profile": ..., "result": ...}', file=sys.stderr)
        return 2
    info = build_pack(data.get("parsed"), data.get("profile"), data.get("result"), args[1])
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
