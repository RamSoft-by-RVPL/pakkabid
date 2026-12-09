"""What a buyer's sentence means for a bidder: read from its wording, not looked up by keyword.

No AI model. A clause is taken apart the way a person reads it:

    repair     PDF text splits words ("physi cal", "bi d") and buyers misspell them
               ("rejcted"); both are mended against a vocabulary first.
    affects    whose fate the sentence decides: the bid, the goods after delivery,
               a document, or the contract.
    outcome    what happens: rejected, not considered, penalised, waived, accepted.
    certainty  will / shall / must (certain) against may / can / reserves the right (possible).
    negation   which outcome a "not", "no", "never" or "nor" applies to, so
               "will be rejected" and "will not be rejected" come out opposite, and
               "will not be considered" comes out as a rejection.
    trigger    what sets it off: "without X", "failing which", "if ... not", "non-submission of X".
    demand     what the bidder must do or have, in the sentence's own words.
    impact     sentiment toward the bidder, -1 (against) to +1 (in favour), from a cue
               lexicon with the same negation and certainty applied.

Everything returned is cut from the sentence itself, so nothing is invented. A sentence
whose structure is not recognised is returned as kind "other", never guessed at.
"""
import functools
import re
import unicodedata
from pathlib import Path

VOCAB_FILE = Path(__file__).with_name("vocab.txt")
SHORT_WORDS = set("""a an as at be by do go he if in is it me my no of on or so to up us we all and any are but can
due for has its may nor not now off one our out per set the two use via was who why yet new own day few
let six ten get got had her him his how man men old see she too way yes""".split())
# words the clause reader turns on: a near miss of one of these is mended
KEY_WORDS = """reject rejected rejection rejecting disqualified disqualify disqualification mandatory compulsory
submit submitted submission considered consider accepted acceptable acceptance eligible eligibility ineligible
required requirement exempted exemption exempt penalty penalties forfeited forfeit forfeiture blacklisted
debarred certificate certificates turnover experience manufacturer authorization authorisation registered
liable summarily cancelled cancellation terminated termination deducted deduction recovered compliance
documents document uploaded upload furnished furnish provided provide original attested""".split()


@functools.lru_cache(maxsize=1)
def vocab():
    try:
        words = set(VOCAB_FILE.read_text().split())
    except OSError:
        words = set()
    return words | set(KEY_WORDS) | SHORT_WORDS


def _known(w, extra=()):
    w = w.lower()
    if len(w) <= 3:
        return w in SHORT_WORDS or w in extra
    v = vocab()
    if w in v or w in extra:
        return True
    for suffix in ("s", "es", "ed", "d", "ing", "ly", "ion", "ions"):
        stem = w[: -len(suffix)]
        # "documentss" is not a form of "documents"
        if w.endswith(suffix) and len(stem) >= 3 and stem in v and not stem.endswith(suffix[0]):
            return True
    return False


def _edits1(a, b):
    """True when a and b differ by one insert, delete, change or swap of neighbours."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]


def _match_case(src, word):
    return word.upper() if src.isupper() and len(src) > 1 else word.capitalize() if src[:1].isupper() else word


def repair(text, extra=()):
    """Mend split and misspelt words. extra: words known from the same tender."""
    text = unicodedata.normalize("NFKC", text or "")
    text = re.sub(r"(\w)-\s+(\w)", r"\1\2", text)  # "rejec- ted" from a line break
    tokens = re.split(r"(\s+)", text)
    out, i = [], 0
    while i < len(tokens):
        tok = tokens[i]
        joined = False
        if tok.isalpha():
            # try three pieces, then two: "s ub mitted", "physi cal"
            for span in (5, 3):  # tokens list alternates word, space
                if i + span > len(tokens) or not all(tokens[j].isalpha() for j in range(i, i + span, 2)):
                    continue
                if any("\n" in tokens[j] for j in range(i + 1, i + span, 2)):
                    continue
                parts = [tokens[j] for j in range(i, i + span, 2)]
                word = "".join(parts)
                if _known(word, extra) and not all(_known(p, extra) for p in parts):
                    out.append(word)
                    i += span
                    joined = True
                    break
        if joined:
            continue
        if tok.isalpha() and len(tok) >= 6 and not _known(tok, extra):
            low = tok.lower()
            fix = next((k for k in KEY_WORDS if _edits1(low, k)), None)
            if fix:
                tok = _match_case(tok, fix)
        out.append(tok)
        i += 1
    return "".join(out)


def words_of(texts):
    """Whole words that occur in a document, to help mend that document's split words."""
    seen = {}
    for t in texts:
        for w in re.findall(r"[A-Za-z]{4,}", t or ""):
            seen[w.lower()] = seen.get(w.lower(), 0) + 1
    return {w for w, n in seen.items() if n >= 2}


# ---- the parts of a clause ---------------------------------------------------------
BID = (r"bids?|offers?|tenders?|quotations?|bidders?|sellers?|firms?|vendors?|participants?|applicants?|tenderers?|suppliers?|participation|"
       r"resellers?|traders?|dealers?|distributors?|agents?")
# nouns whose fate is not the bid's: the contract after award, people, agreements
OTHER = (r"contractors?|contracts?|employees?|staff|personnel|services|agreements?|pacts?|provisions?|orders?|payments?|"
         r"guarantees?|warranty|clauses?|invoices?|bills?|claims?")
# what a bidder is, not what the buyer does: "must not be blacklisted" is a condition
STATUS = r"black ?-?listed|debarr?ed|convicted|banned|suspended|ineligible"
FIRST_PERSON = r"^(?:\W*\d+\W*)?(?:i|we|i ?/ ?we)\b|\b(?:we|i) (?:hereby|do hereby|undertake|understand|agree|declare|certify|confirm)\b|\bhereby (?:declare|certify|undertake|confirm)|solemnly affirm"
GOODS = r"items?|goods|stores|supply|supplies|material|materials|consignments?|lots?|products?|equipments?|samples?|deliver(?:y|ies)"
DOC = (r"documents?|certificates?|certification|papers?|declarations?|undertakings?|affidavits?|copies|copy|receipts?|returns?|letters?|"
       r"authori[sz]ations?|credentials?|licen[cs]es?")
CERTAIN = r"will|shall|must|would|is|are|stands?|gets?|becomes?"
POSSIBLE = r"may|might|can|could"
NEG = r"not|never|no|nor|cannot|can't|won't|shan't|isn't|aren't"
# outcome words: True = bad for the bidder when it happens, False = good
OUTCOMES = [
    (r"(?:summarily )?reject(?:ed|ion)?|disqualifi(?:ed|cation)|debarr?(?:ed)?|black ?-?listed|cancell?ed|"
     r"forfeit(?:ed|ure)?|terminated|non[- ]?responsive|ineligible|treated as (?:invalid|non[- ]?responsive)|invalid", True),
    (r"considered|accepted|acceptable|entertained|allowed|permitted|eligible|valid|qualified|evaluated", False),
]
PENALTY = (r"penalt(?:y|ies)|liquidated damages?|LD (?:charges|clause|@|at)|deduct(?:ed|ion)|(?:be )?recovered from|recovery of (?:the )?(?:amount|cost|penalty|dues|ld)|levied|"
           r"liable to (?:pay|re-?i[mn]b[ue]rse|bear|compensate)|at (?:the |his |its |their )?(?:own )?(?:cost|risk|expense)")
BENEFIT = r"exempt(?:ed|ion)?|waived?|relax(?:ed|ation)|purchase preference|not mandatory for (?:the )?(?:bidder|seller|mse|startup)s?"
REQUIRE = r"must|shall|should|will have to|has to|have to|is required to|are required to|is to|are to|need to|needs to|required to"
ACT_DOC = r"submit\w*|upload\w*|furnish\w*|provid\w*|produc\w*|enclos\w*|attach\w*|send|sent|deposit\w*|sign\w*|stamp\w*"
ACT_ELIG = (r"have|has|possess\w*|hold|holds|be registered|be located|be empanelled|be an? (?:oem|manufacturer|authori[sz]ed)|"
            r"(?:an? |the )?(?:oem|original equipment manufacturer|manufacturer|authori[sz]ed)|established|registered|located|empanelled"
            r"|be (?:a )?(?:registered|listed|located|based)|belong|maintain|own|achieve|meet|qualify")
ELIG_TOPIC = (r"turn ?over|net worth|years?'? (?:of )?experience|experience of|experience in\b|established (?:in|for|since)\b|executed|supplied (?:same|similar)|registered office|"
              r"office (?:located|in|at)|located (?:in|within)|within the state|rating|stars?|blacklist|debarr|incident report|"
              r"(?:be|is|are) (?:an? )?(?:oem|original equipment manufacturer|manufacturer|authori[sz]ed dealer)|iso ?\d{4}|"
              r"bis licen[cs]e|licen[cs]e (?:no|number|to)|empanel\w*|solvency|similar (?:work|supply|order|categor)|"
              r"past performance|service (?:centre|center)|own (?:manufacturing|factory|plant)|manufacturing (?:unit|facility)")
WHO_BIDS = r"bidders?|sellers?|firms?|vendors?|oems?|manufacturers?|participants?|participating|tenderers?|suppliers?|contractors?|agency|agencies|company|companies|applicants?"
_UNTIL = r"(?=\s+(?:will|shall|must|may|would|can|could|should|is|are)\b|[,.;:]|$)"  # a trigger phrase ends where the main verb starts
TRIGGER = (r"without (?!assigning|any reason|prejudice|notice|delay)[^,.;]{3,90}?" + _UNTIL + "|failing (?:which|this|that)|otherwise|"
           r"in (?:the )?(?:absence|case) of [^,.;]{3,90}?" + _UNTIL + r"|non[- ]?(?:submission|compliance|production|availability|upload\w*) of [^,.;]{3,90}?" + _UNTIL + "|"
           r"if (?:the )?[^,.;]{0,60}?(?:not|fail\w*|does not|do not)[^,.;]{0,80}|unless [^,.;]{3,90}|"
           r"fail\w* to [^,.;]{3,90}|in case [^,.;]{0,60}?not [^,.;]{3,80}")
DISCRETION = r"reserves? the right|at (?:the|its|his) (?:sole )?discretion|without assigning any reason"


def _find(pat, s):
    return re.search(r"\b(?:" + pat + r")\b", s, re.I)


def _outcome(s):
    """(word, bad_for_bidder, negated, certain) for the first outcome in s, or None."""
    for m in re.finditer(r"\b(?:(?P<mod>%s|%s)\s+)?(?:(?P<neg1>%s)\s+)?(?:(?:be|been|get|got)\s+)?(?:(?P<neg2>%s)\s+)?"
                         r"(?:(?:liable (?:to be |for )|subject to |considered (?:for|as) )){0,2}(?P<out>%s)\b"
                         % (CERTAIN, POSSIBLE, NEG, NEG, "|".join(p for p, _ in OUTCOMES)), s, re.I):
        word = m.group("out")
        bad = next(b for p, b in OUTCOMES if re.fullmatch(p, word, re.I))
        mod = (m.group("mod") or "").lower()
        before = s[max(0, m.start() - 60):m.start()].lower()
        # a heading or a passing mention ("Bid Acceptance & Rejection") states no outcome
        stated = mod or re.search(r"(?:liable|subject|considered for)", m.group(0), re.I) or re.search(
            r"\b(?:lead|leads|result|results|ground|grounds|reason|cause|entail|invite|attract)s?\s+(?:in|to|for)?\s*(?:\w+\s+)?$", before) or re.search(
            r"\b(?:%s|%s)\s+(?:%s\s+)?(?:be\s+|been\s+)?(?:\w+\s+)?$" % (CERTAIN, POSSIBLE, NEG), before)
        if not stated:
            continue
        # inside an "if ..." part the outcome is the condition, not what happens
        lead = re.sub(r"\b(?:if|where|when) (?:any|applicable|required|needed|so|necessary)\b", " ", s[:m.start()], flags=re.I)
        if re.search(r"\b(?:if|unless|in case|where|whether|when)\b(?:(?!\b(?:then|than)\b)[^,;])*$", lead, re.I):
            continue
        # "no bid will be ...", "nor will it be ..." negate from the front
        lead_neg = bool(re.search(r"\b(?:no|nor|neither|none of the)\s+(?:\w+\s+){0,3}$", before))
        negated = bool(m.group("neg1") or m.group("neg2")) != lead_neg
        if not mod:
            m2 = re.search(r"\b(%s|%s)\b(?:\s+\w+){0,3}\s*$" % (CERTAIN, POSSIBLE), before)
            mod = m2.group(1).lower() if m2 else ""
            if not negated and re.search(r"\b(?:%s)\s+(?:\w+\s+){0,2}$" % NEG, before):
                negated = True
        possible = bool(re.fullmatch(POSSIBLE, mod)) or "liable" in m.group(0).lower() or bool(re.search(DISCRETION, s, re.I))
        return {"word": word, "bad": bad, "negated": negated, "certain": not possible, "start": m.start()}
    return None


def _who(s, at):
    """Whose outcome: the noun nearest before the outcome word, leaving out a trigger phrase
    ("bids without self-attested documents will not be considered" is about the bids)."""
    head = s[:at] if at else s
    bare = re.sub(TRIGGER, " ", head, flags=re.I)
    # the subject of the clause the outcome sits in comes first: "goods supplied by the bidder will be rejected"
    # is about the goods, "... and hence resellers offering products ... are not eligible" about the resellers
    part = re.split(r"[;:]|,|\s\d{1,2}[.)]\s|\b(?:and hence|hence|therefore|thus|so that)\b", bare)[-1]
    first, pos = None, None
    for kind, pat in (("bid", BID), ("goods", GOODS), ("document", DOC), ("other", OTHER)):
        m = re.search(r"(?<!-)\b(?:%s)\b(?!-)" % pat, part, re.I)
        if m and (pos is None or m.start() < pos):
            first, pos = kind, m.start()
    if first:
        return first
    if part.strip() != bare.strip():  # the outcome's own clause names nobody: the sentence's subject then
        for kind, pat in (("bid", BID), ("goods", GOODS), ("document", DOC), ("other", OTHER)):
            m = re.search(r"(?<!-)\b(?:%s)\b(?!-)" % pat, bare, re.I)
            if m and (pos is None or m.start() < pos):
                first, pos = kind, m.start()
        if first and pos < 40:
            return first
    for text in (bare, head):
        best, pos = None, -1
        for kind, pat in (("bid", BID), ("goods", GOODS), ("document", DOC), ("other", OTHER)):
            for m in re.finditer(r"\b(?:%s)\b" % pat, text, re.I):
                if m.start() > pos:
                    best, pos = kind, m.start()
        if best:
            return best
    return None


def _clip(s, width=110):
    s = re.sub(r"\s+", " ", s).strip(" ,;:.-")
    if len(s) <= width:
        return s
    cut = s[:width].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + " ..."


def _subject(s, at):
    """The words before the modal verb, from the last clause break."""
    head = re.split(r"[;:]|,\s+(?:and|but|or)\s+|\.\s+", s[:at])[-1]
    head = re.sub(r"^\W*(?:\(?[a-z0-9]{1,3}[.)]\s*)?(?:and|also|further|moreover|that|then|the)\s+", "", head.strip(), flags=re.I)
    return head.strip(" ,")


def _demand(s):
    """What the bidder must do or have, as the sentence words it, and its type."""
    m = re.search(r"\b(?:%s)\s+(?:also\s+)?(?:be\s+)?(?P<act>[a-z]\w*\b.*)" % REQUIRE, s, re.I)
    if m and not re.match(r"(?:%s)\b" % "|".join(p for p, _ in OUTCOMES) + r"|liable", m.group("act"), re.I):
        act, subj = m.group("act"), _subject(s, m.start())
        passive = bool(re.search(r"\bbe\s+$", s[:m.start("act")]))
        doc_subject = re.search(r"\b(?:%s)\b" % DOC, subj, re.I) and not re.search(r"\b(?:%s)\s*$" % BID, subj, re.I)
        if re.match(ACT_DOC, act, re.I) or doc_subject or re.match(r"reach|be (?:delivered|sent|received)", act, re.I):
            kind = "document"
        elif re.match(ACT_ELIG, act, re.I) and re.search(ELIG_TOPIC, act, re.I) and re.search(r"\b(?:%s)\b" % WHO_BIDS, subj, re.I):
            kind = "eligibility"
        else:
            kind = "obligation"
        words = f"{subj} ({_clip(act, 50)})" if (passive or doc_subject) and subj else act
        return kind, _clip(words)
    m = re.search(r"\b(?:minimum|at least|not less than)\b.*\b(?:required|necessary|mandatory)\b", s, re.I)
    if m:
        return ("eligibility" if re.search(ELIG_TOPIC, m.group(0), re.I) else "obligation"), _clip(m.group(0))
    m = re.search(r"(?P<what>[^.;:]{3,90}?)\s+(?:is|are)\s+(?:mandatory|compulsory|required|essential)\b", s, re.I)
    if m:
        what = re.sub(r"^.*\b(?:and|that|then|the)\s+", "", m.group("what"), flags=re.I) or m.group("what")
        return ("eligibility" if re.search(ELIG_TOPIC, what, re.I) else "document"), _clip(what + " is mandatory")
    return None, None


# ---- sentiment toward the bidder ----------------------------------------------------------
# (pattern, weight): negative = against the bidder
LEXICON = [
    (r"reject\w*|disqualif\w*|debar\w*|blacklist\w*|forfeit\w*|non[- ]?responsive|ineligible", -1.0),
    (r"penalt\w*|liquidated damages|deduct\w*|recover\w*|at (?:the )?(?:bidder|seller|supplier|vendor).s (?:own )?(?:cost|risk|expense)", -0.7),
    (r"mandatory|compulsory|must|essential|strictly|only|no (?:exemption|relaxation)|not exempt\w*|required|minimum|at least", -0.4),
    (r"terminat\w*|cancel\w*|breach|liable", -0.5),
    (r"exempt\w*|waive\w*|relax\w*|purchase preference|preference", 0.8),
    (r"accept\w*|consider\w*|allowed|permitted|eligible|optional|free of cost|extension", 0.4),
]
_LEX = [(re.compile(r"\b(?:%s)" % p, re.I), w) for p, w in LEXICON]


def impact(s):
    """Sentiment toward the bidder in [-1, 1] and its label. Negation within four words flips a cue;
    'may' halves it."""
    total, n = 0.0, 0
    for pat, w in _LEX:
        for m in pat.finditer(s):
            before = s[max(0, m.start() - 40):m.start()].lower()
            if re.search(r"\b(?:%s)\b(?:\s+\w+){0,3}\s*$" % NEG, before) and not re.search(r"\bnot only\b", before):
                w2 = -w
            else:
                w2 = w
            if re.search(r"\b(?:may|might|can|could)\b(?:\s+\w+){0,3}\s*$", before):
                w2 *= 0.5
            total += w2
            n += 1
    score = max(-1.0, min(1.0, total / max(1, n) * min(1.0, 0.6 + 0.2 * n))) if n else 0.0
    label = "against the bidder" if score <= -0.3 else "in the bidder's favour" if score >= 0.3 else "neutral"
    return round(score, 2), label


# ---- the whole reading ---------------------------------------------------------------
def read(sentence, extra=()):
    """The meaning of one sentence. Keys:

    kind      reject | may_reject | not_rejected | goods_rejected | document_rejected | penalty |
              benefit | benefit_withdrawn | requirement | discretion | other
    demand    (type, words) the bidder must meet: type is eligibility | document | obligation
    trigger   words that set the outcome off, or ""
    impact    sentiment toward the bidder, with label
    text      the repaired sentence; every other string is cut from it
    """
    s = repair(sentence, extra)
    low = s.lower()
    out = _outcome(s)
    dtype, dwords = _demand(s)
    trig = re.search(TRIGGER, s, re.I)
    score, label = impact(s)
    res = {"text": s, "kind": "other", "certain": None, "negated": None, "affects": None,
           "demand": (dtype, dwords) if dtype else None, "trigger": _clip(trig.group(0), 90) if trig else "",
           "impact": score, "impact_label": label}

    if re.search(FIRST_PERSON, s, re.I):
        res["kind"] = "declaration"  # the bidder's own declaration text, not the buyer's rule
        return res
    if re.search(DISCRETION, s, re.I) and re.search(r"reject|cancel|accept", low) and not trig:
        res.update(kind="discretion", certain=False)
        return res
    took = re.search(r"not (?:be )?(?:considered|treated|eligible|entitled|applicable)\s+(?:under|as|for|to)\s+[^.]{0,50}?"
                     r"(?:categor|benefit|preference|exemption|relaxation|msm?e|startup)", s, re.I)
    if took and not re.search(r"\b(?:if|unless|in case|where|whether)\b[^,;]*$", s[:took.start()], re.I):
        res["kind"] = "benefit_withdrawn"
        return res
    if out:
        who = _who(s, out["start"])
        if who in ("goods", "document"):
            # "the product is not acceptable and the firm shall be rejected": the later outcome is the bid's
            after = out["start"] + len(out["word"])
            nxt = _outcome(s[after:])
            if nxt and _who(s, after + nxt["start"]) == "bid":
                nxt["start"] += after
                out, who = nxt, "bid"
        if who is None and re.match(r"disqualifi|non[- ]?responsive", out["word"], re.I):
            who = "bid"  # "failure to do so will lead to disqualification": only a bidder is disqualified
        res.update(certain=out["certain"], negated=out["negated"], affects=who)
        # good outcome negated or bad outcome affirmed = bad for whoever it is about
        against = out["bad"] != out["negated"]
        if who == "goods":
            res["kind"] = "goods_rejected" if against else "other"
            return res
        if who == "document":
            res["kind"] = "document_rejected" if against else "other"
            return res
        if who in (None, "other"):
            res["kind"] = "other"
            return res
        if out["negated"] and re.fullmatch(STATUS, out["word"], re.I):
            m = re.search(r"\b(?:%s|should|shall)\s+(not\s+(?:have\s+)?(?:been\s+|be\s+)?\w+.*)" % REQUIRE, s, re.I)
            res.update(kind="requirement", demand=("eligibility", _clip(m.group(1) if m else s)))
            return res
        if against:
            res["kind"] = "reject" if out["certain"] else "may_reject"
            return res
        if out["bad"] and out["negated"]:
            res["kind"] = "not_rejected"
            return res
    if _find(BENEFIT, s) or re.search(r"\bexcluded from\b[^.]{0,60}(?:procurement policy|msm?e|preference)", s, re.I):
        neg = re.search(r"\b(?:%s)\s+(?:be\s+|been\s+)?(?:eligible for |entitled to |given |allowed |any |the )?(?:\w+\s+)?(?:%s)" % (NEG, BENEFIT), s, re.I) or re.search(
            r"\b(?:no|not)\s+(?:any\s+)?(?:%s)" % BENEFIT, s, re.I) or re.search(r"\bexcluded from\b", s, re.I)
        conditional = neg and re.search(r"\b(?:if|unless|in case|where|whether|claimed without)\b[^.]{0,80}$", s[:neg.start()], re.I)
        if conditional or re.search(r"\byes ?/ ?no\b", s, re.I):
            res["kind"] = "other"
        else:
            only = re.search(r"\b(?:only (?:to|for|be given to|be extended to)|restricted to|limited to|confined to)\s+(?:the\s+)?"
                             r"(?:manufacturers?|oems?|msm?es? (?:manufacturers?|registered)|those|bidders? (?:who|registered|from|of))", s, re.I)
            res["kind"] = "benefit_withdrawn" if neg or only or re.search(r"not (?:be )?applicable|shall not be (?:given|extended)", low) else "benefit"
        return res
    if _find(PENALTY, s):
        res["kind"] = "penalty"
        return res
    if dtype:
        res["kind"] = "requirement"
    return res
