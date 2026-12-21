"""Phase 2 intake rules on pulled fields (protocol Appendix B8 as amended by B11(c) and B12; plan section 7,
decisions 8 to 10).

decide(state) reads only fields already on the lead state (business_name, place_id, source_attrs): no database, no
network, no model. Every rule is evaluated, in this fixed order:

  1. FLAG  intake.skip_reason(business_name, place_id), the unchanged frozen rule:
             "Place ID denylist: ..."  -> INTAKE_DENYLIST
             intake.AT_SIGN_REASON     -> INTAKE_AT_NAME
           (skip_reason returns one code at most; the denylist wins when both apply)
  2. SKIP  source_attrs operating_status == "permanently_closed"     -> INTAKE_CLOSED (temporarily_closed is kept)
  3. SKIP  source_attrs brand_name or brand_wikidata present        -> INTAKE_BRAND
  4. FLAG  source_attrs domain_frame_count >= SHARED_DOMAIN_MIN (3)  -> INTAKE_SHARED_DOMAIN
           (the count is distinct locations in the frame, not records: B11(c), e2e_db.domain_frame_count)
  5. FLAG  source_attrs address_group present (a B6 group member)    -> INTAKE_DUPLICATE_ADDRESS

B12(a): only rules 2 and 3 skip a lead; their codes go to "reasons" (the first is the primary). B12(b), B12(c): rules
1, 4 and 5 are flag-only; their codes go to "flags", for counts only. A flag never skips a lead, sets its route, adds a
reason code or decides its qualification. No reason -> keep, whatever the flags. A state with empty source_attrs
(fixture leads) can only be flagged by rule 1.

appendix_a_code(reason) gives the Appendix A code a reason maps to. Nothing here prints or logs; an error message
never holds a field value.
"""
import intake
import lead_state
from lead_state import (INTAKE_AT_NAME, INTAKE_BRAND, INTAKE_CLOSED, INTAKE_DENYLIST, INTAKE_DUPLICATE_ADDRESS,
                        INTAKE_SHARED_DOMAIN)

# B11(c): root domain at 3 or more distinct locations in the frame (Appendix A2 test 3). The B2(b)/B6(b) linking limit
# in source_match is also 3 but counts records; it is a separate rule.
SHARED_DOMAIN_MIN = 3
CLOSED_STATUS = "permanently_closed"
DENYLIST_PREFIX = "Place ID denylist"

APPENDIX_A = {
    INTAKE_AT_NAME: "NOT_INDEPENDENT",
    INTAKE_DENYLIST: "NOT_INDEPENDENT",
    INTAKE_BRAND: "NOT_INDEPENDENT",
    INTAKE_SHARED_DOMAIN: "NOT_INDEPENDENT",
    INTAKE_CLOSED: "NOT_OPERATING",
    INTAKE_DUPLICATE_ADDRESS: "DUPLICATE_ADDRESS",
}


def _present(v):
    """A value that is there: not None and not empty after strip."""
    return v is not None and str(v).strip() != ""


def _business_name(state):
    return (state.get("business_name") or {}).get("value")


# ---- the rules, one function each, in the fixed order ----------------------------------------------------------

def _rule_skip_reason(state, attrs):
    r = intake.skip_reason(_business_name(state), state.get("place_id") or "")
    if r is None:
        return None
    if r.startswith(DENYLIST_PREFIX):
        return INTAKE_DENYLIST
    if r == intake.AT_SIGN_REASON:
        return INTAKE_AT_NAME
    raise ValueError("intake.skip_reason returned a reason this module does not map")


def _rule_closed(state, attrs):
    return INTAKE_CLOSED if attrs.get("operating_status") == CLOSED_STATUS else None


def _rule_brand(state, attrs):
    return INTAKE_BRAND if _present(attrs.get("brand_name")) or _present(attrs.get("brand_wikidata")) else None


def _rule_shared_domain(state, attrs):
    n = attrs.get("domain_frame_count")
    if n is None:
        return None
    if isinstance(n, bool) or not isinstance(n, int):
        raise TypeError("domain_frame_count must be an int")
    return INTAKE_SHARED_DOMAIN if n >= SHARED_DOMAIN_MIN else None


def _rule_address_group(state, attrs):
    return INTAKE_DUPLICATE_ADDRESS if _present(attrs.get("address_group")) else None


RULES = (_rule_skip_reason, _rule_closed, _rule_brand, _rule_shared_domain, _rule_address_group)
# B12(b), B12(c): these rules do not go forward as skips; they are evaluated and recorded as flags only.
FLAG_ONLY_RULES = (_rule_skip_reason, _rule_shared_domain, _rule_address_group)


def decide(state):
    """{"decision": "keep" | "skip", "reasons": [skip reason codes, fixed order], "flags": [flag codes, fixed order]}
    for one lead state. Only a skip reason makes the decision "skip" (B12)."""
    attrs = state.get("source_attrs") or {}
    reasons, flags = [], []
    for rule in RULES:
        code = rule(state, attrs)
        if code is not None:
            (flags if rule in FLAG_ONLY_RULES else reasons).append(code)
    return {"decision": "skip" if reasons else "keep", "reasons": reasons, "flags": flags}


def appendix_a_code(reason):
    """The Appendix A code an intake reason or flag code maps to; ValueError for an unknown code. For a flag the
    mapping is informational only: a flag never decides qualification (B12(c))."""
    try:
        return APPENDIX_A[reason]
    except (KeyError, TypeError):
        raise ValueError("unknown intake reason code") from None


if set(APPENDIX_A) != set(lead_state.INTAKE_REASONS):     # every reason code has exactly one Appendix A code
    raise RuntimeError("APPENDIX_A does not cover lead_state.INTAKE_REASONS")
