"""The one seam between the web app and the parser/rules engine.

The app only ever calls engine_name(), parse() and evaluate() from here.
The real engine is the tender_agent package. Whatever part of it is missing is
replaced by the stand-ins below, and the screen says so.
"""
import importlib
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"

_found = {}


def _get(module, name):
    """Look the function up on every call until it exists, so a module that lands mid-run is picked up."""
    key = (module, name)
    if key not in _found:
        try:
            _found[key] = getattr(importlib.import_module(module), name)
        except Exception:
            importlib.invalidate_caches()
            return None
    return _found[key]


def _rules():
    return _get("tender_agent.rules", "evaluate") or _get("tender_agent.evaluate", "evaluate")


def capabilities():
    return {
        "parser": bool(_get("tender_agent.parse", "parse")),
        "rules": bool(_rules()),
        "atc": bool(_get("tender_agent.atc", "read_atc")),
        "pack": bool(_get("tender_agent.bidpack", "build_pack")),
        "whatif": bool(_get("tender_agent.whatif", "what_if") and _rules()),
    }


def engine_name():
    """'tender_agent' = real parser and rules; 'parser-only' = real parser, stand-in rules; 'sample' = neither."""
    c = capabilities()
    if c["parser"] and c["rules"]:
        return "tender_agent"
    return "parser-only" if c["parser"] else "sample"


def parse(pdf_path):
    fn = _get("tender_agent.parse", "parse")
    if fn:
        return fn(pdf_path)
    fx = FIXTURES / (pathlib.Path(pdf_path).stem + ".json")
    if not fx.exists():
        raise LookupError("no sample data for this tender")
    return json.loads(fx.read_text())


def extra_terms(parsed):
    """The buyer's free-text terms, read by tender_agent.atc. None until that module exists."""
    fn = _get("tender_agent.atc", "read_atc")
    return fn(parsed) if fn else None


def build_pack(parsed, profile, result, out_path):
    fn = _get("tender_agent.bidpack", "build_pack")
    if not fn:
        raise LookupError("The bid pack builder is not connected yet")
    return fn(parsed, profile, result, out_path)


def what_if(parsed_list, profile):
    """What would open more tenders: tender_agent.whatif re-running the real rules on a changed profile."""
    fn = _get("tender_agent.whatif", "what_if")
    evaluate_fn = _rules()
    if not fn or not evaluate_fn:
        raise LookupError("The what-if module is not connected yet")
    return fn(parsed_list, profile, evaluate_fn, _get("tender_agent.rules", "emd_exempt"))


def waives(value):
    return value is True or str(value or "none").strip().lower() not in ("none", "no", "false")


def _src(parsed, key):
    s = parsed["sources"].get(key) or {}
    return {"page": s.get("page"), "clause": f'{s.get("label", "")}: {s.get("text", "")}' if s else ""}


def _sample_evaluate(parsed, profile):
    f = parsed["fields"]
    relaxed = (profile.get("is_mse") and waives(f.get("mse_relaxation"))) or (
        profile.get("is_startup") and waives(f.get("startup_relaxation")))
    checks = []

    def add(cid, name, need, have, key, unit):
        if need is None:
            return
        if have is not None and have >= need:
            status, reason = "pass", f"{have} {unit} meets the {need} {unit} asked"
        elif relaxed:
            status, reason = "exempt", "Waived for this firm under the MSE or startup relaxation"
        else:
            status, reason = "fail", f"{have} {unit} is below the {need} {unit} asked"
        checks.append({"id": cid, "name": name, "required": f"{need} {unit}", "company": f"{have} {unit}",
                       "status": status, "reason": reason, **_src(parsed, key)})

    add("turnover", "Bidder turnover", f.get("min_turnover_lakh"), profile.get("avg_turnover_lakh"), "min_turnover_lakh", "lakh")
    add("experience", "Past experience", f.get("experience_years"), profile.get("experience_years"), "experience_years", "years")
    held = set(profile.get("documents") or [])
    docs = [{"name": d, "status": "have" if d in held else "missing", "page": _src(parsed, "documents_required")["page"]}
            for d in f.get("documents_required") or []]
    warnings = []
    if f.get("emd_amount"):
        warnings.append({"level": "high", "title": f'EMD of Rs {f["emd_amount"]:,} must be paid with the bid',
                         "detail": "A bid without the deposit is rejected.", **_src(parsed, "emd_amount")})
    if f.get("epbg_pct"):
        warnings.append({"level": "medium", "title": f'Performance guarantee of {f["epbg_pct"]}% for {f.get("epbg_months")} months',
                         "detail": "Due after award, before the contract starts.", **_src(parsed, "epbg_pct")})
    statuses = {c["status"] for c in checks}
    verdict = "not_eligible" if "fail" in statuses else "eligible_with_exemption" if "exempt" in statuses else "eligible"
    return {"verdict": verdict, "checks": checks, "documents": docs, "warnings": warnings}


def evaluate(parsed, profile):
    fn = _rules()
    return fn(parsed, profile) if fn else _sample_evaluate(parsed, profile)
