"""Shared state for the end-to-end lead graph (phase 1; plan section 7, protocol Appendix A).

One `LeadState` per lead. Its `lead_key` is also the checkpoint thread_id. Every value is plain JSON (str, int, None,
list, dict), so a checkpoint needs no pickle and no type allowlist.

Every source field (name, address, phone, website, ...) is a `SourceField`: the value plus where it came from, when
it was read and the text it was read from. A delivered value without that provenance cannot pass the protocol's
field evidence check (section 6).

`validate_qualify()` holds the Appendix A combinations and the open_not_proven label (C19). The qualify stage is
src/qualify_stage.py.
"""
import operator
from typing import Annotated, Literal, NotRequired, TypedDict, get_args

# ---- source fields -----------------------------------------------------------------------------------------

# hand_list: the hand list's own cells, in the contact dev set's database only (eval/make_contact_leads.py). e2e.db refuses it.
FieldSource = Literal["overture", "option_c_site", "google_place_id", "fixture", "hand_list"]


class SourceField(TypedDict):
    """A value plus its provenance."""
    value: str | None
    source: FieldSource | None
    source_url: str | None
    retrieved_at: str | None           # ISO date
    source_text: str | None            # the text the value was read from


SOURCE_FIELDS = ("business_name", "address", "city", "region", "postal_code", "phone", "website", "email")


def source_field(value=None, source=None, source_url=None, retrieved_at=None, source_text=None) -> SourceField:
    """A SourceField; with no arguments, an empty one (every key None)."""
    if source is not None and source not in get_args(FieldSource):
        raise ValueError(f"unknown field source {source!r}")
    return {"value": value, "source": source, "source_url": source_url, "retrieved_at": retrieved_at,
            "source_text": source_text}


# ---- qualify (Appendix A) ----------------------------------------------------------------------------------

# open_not_proven (C19): tests 1 to 3 pass, test 4 has no proof and no closing sign. Under Appendix A2 such a lead is unsure
# on test 4; it is never called qualified or open.
QualifyDecision = Literal["qualified", "not_qualified", "unsure", "open_not_proven"]
QualifyReason = Literal["NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING",
                        "DUPLICATE_ADDRESS", "UNSURE", "OPEN_NOT_PROVEN"]
QualifyTest = Literal["barbershop", "storefront", "independent", "operating"]
OperatingValue = Literal["closed", "unclear", "confirmed_open", "not_checked", "no_closing_signs"]      # C19(a)

QUALIFY_DECISIONS = get_args(QualifyDecision)
QUALIFY_REASONS = get_args(QualifyReason)
QUALIFY_TESTS = get_args(QualifyTest)          # in Appendix A order: the first failed test is the reason code
OPERATING_VALUES = get_args(OperatingValue)
FAIL_CODES = tuple(r for r in QUALIFY_REASONS if r not in ("UNSURE", "OPEN_NOT_PROVEN"))     # the five not_qualified codes


class QualifyResult(TypedDict):
    decision: QualifyDecision | None
    reason_code: QualifyReason | None  # qualified -> None; not_qualified -> one of the 5 fail codes; unsure -> "UNSURE";
    #                                    open_not_proven -> "OPEN_NOT_PROVEN"
    unsure_test: QualifyTest | None    # set only when reason_code == "UNSURE"
    evidence: list[dict]               # {url, retrieved_at, source_text, test, claim, quote}
    # Phase 3 (src/qualify_stage.py to_result): what the decision rests on. validate_qualify does not look at these.
    tests: NotRequired[dict[str, dict]]          # test -> {result: pass|fail|undecided, note}
    operating: NotRequired[OperatingValue]       # C19(a)
    site: NotRequired[str]                       # own | none | not_permitted
    reads: NotRequired[list[dict]]               # one per page: page_id, kind, url, final_url, outcome, detail,
    #                                              retrieved_at, sha256, matches_lead (C2; None when it was not read)
    chars_cut: NotRequired[int]
    read_failed: NotRequired[bool]               # C9, the model call included
    model_error: NotRequired[str | None]         # a fixed code
    usage: NotRequired[dict | None]              # model, input_tokens, output_tokens, usd (None: not known), prompt_version
    address_differs: NotRequired[bool | None]    # C6: recorded, used by no rule
    dropped: NotRequired[dict[str, int]]         # C7: drop reason -> count
    dropped_claims: NotRequired[list[dict]]      # C21: type, status, person, page_id, quote, reason; never evidence, never shown


def validate_qualify(result) -> None:
    """Raise ValueError unless `result` is an allowed Appendix A combination:

      qualified      reason None,               unsure_test None
      not_qualified  one of the five fail codes, unsure_test None
      unsure         reason "UNSURE",            unsure_test = the test that could not be decided
      open_not_proven  reason "OPEN_NOT_PROVEN", unsure_test None (C19)
      None           (not decided yet) reason None, unsure_test None

    evidence must be a list of dicts."""
    if not isinstance(result, dict):
        raise ValueError("qualify result must be a dict")
    missing = {"decision", "reason_code", "unsure_test", "evidence"} - set(result)
    if missing:
        raise ValueError(f"qualify result is missing {sorted(missing)}")
    d, r, t, ev = result["decision"], result["reason_code"], result["unsure_test"], result["evidence"]
    if not isinstance(ev, list) or not all(isinstance(e, dict) for e in ev):
        raise ValueError("qualify evidence must be a list of dicts")
    if d is None:
        ok = r is None and t is None
    elif d == "qualified":
        ok = r is None and t is None
    elif d == "not_qualified":
        ok = r in FAIL_CODES and t is None
    elif d == "unsure":
        ok = r == "UNSURE" and t in QUALIFY_TESTS
    elif d == "open_not_proven":
        ok = r == "OPEN_NOT_PROVEN" and t is None
    else:
        raise ValueError(f"unknown qualify decision {d!r}")
    if not ok:
        raise ValueError(f"not an Appendix A combination: decision={d!r} reason_code={r!r} unsure_test={t!r}")


# ---- owner -------------------------------------------------------------------------------------------------

class OwnerOutput(TypedDict):
    """Filled by the owner wrapper (src/owner_node.py) from the Get Persons final state."""
    first: str | None
    last: str | None
    goes_by: str | None
    title: str | None
    confidence: str | None             # delivered_confidence (or confidence) when a name is delivered; None on a blank
    evidence_url: str | None
    evidence_domain: str | None
    evidence_source: str | None
    evidence_url_kind: str | None
    other_evidence_urls: str | None
    source_tier: str | None
    source_text: str | None
    retrieved_at: str | None
    gp_status: str | None
    gp_error_detail: str | None
    reconcile_case: str | None
    review_candidates: list | None
    gemini_status: str | None
    socials: dict
    cost: dict                         # LeadCost flattened to numbers


# ---- the lead ----------------------------------------------------------------------------------------------

STAGES = ("intake", "qualify", "owner", "contact", "score_route", "crm_sync")     # graph order

StageStatus = Literal["pending", "placeholder", "ok", "skipped", "error", "timeout"]
STAGE_STATUSES = get_args(StageStatus)

LeadSource = Literal["overture", "option_c", "fixture", "hand_list"]
LeadStatus = Literal["running", "ok", "needs_review", "error"]

# The routes of protocol section 6. The fourth, not_a_fit, is named in Appendix E (E2): route_rules.ROUTES holds all four.
ROUTES = ("email_ready", "phone_or_visit", "needs_review")

LEAD_KEY_PREFIXES = {"overture": ("ovt:",), "option_c": ("gpl:",), "fixture": ("ovt:", "gpl:"),
                     "hand_list": ("gpl:",)}

# Intake codes (phase 2 plan section 7; the Appendix A code each maps to is in the comment). Under protocol B12 only
# INTAKE_CLOSED and INTAKE_BRAND skip a lead (they go in intake["reasons"] and reason_codes); the other four are
# flag-only (intake["flags"], never reason_codes; a flag never skips, sets a route or decides qualification). Runs
# before B12 stored all six as skip reasons, with no "flags" key. INTAKE_REASONS holds all six, skip and flag codes,
# in the fixed rule order.
INTAKE_AT_NAME = "INTAKE_AT_NAME"                       # flag  "@" in the name (intake.skip_reason)    NOT_INDEPENDENT
INTAKE_DENYLIST = "INTAKE_DENYLIST"                     # flag  Place ID denylist (intake.skip_reason)  NOT_INDEPENDENT
INTAKE_CLOSED = "INTAKE_CLOSED"                         # skip  operating_status = permanently_closed  NOT_OPERATING
INTAKE_BRAND = "INTAKE_BRAND"                           # skip  brand name or wikidata present         NOT_INDEPENDENT
INTAKE_SHARED_DOMAIN = "INTAKE_SHARED_DOMAIN"           # flag  key domain at 3 or more locations      NOT_INDEPENDENT
INTAKE_DUPLICATE_ADDRESS = "INTAKE_DUPLICATE_ADDRESS"   # flag  B6 address group member                DUPLICATE_ADDRESS
INTAKE_REASONS = (INTAKE_AT_NAME, INTAKE_DENYLIST, INTAKE_CLOSED, INTAKE_BRAND, INTAKE_SHARED_DOMAIN,
                  INTAKE_DUPLICATE_ADDRESS)


def merge_dicts(left: dict | None, right: dict | None) -> dict:
    """Reducer: a node's dict update is merged into the stored dict (right wins per key)."""
    out = dict(left or {})
    out.update(right or {})
    return out


class LeadState(TypedDict):
    lead_key: str                      # "ovt:<overture id>" | "gpl:<place id>"; also the thread_id
    source: LeadSource
    business_name: SourceField
    address: SourceField
    city: SourceField
    region: SourceField
    postal_code: SourceField
    phone: SourceField
    website: SourceField
    email: SourceField                # phase 4: the first address of the Overture record; its source text holds them all
    socials: dict[str, SourceField]
    place_id: str | None
    overture_id: str | None
    overture_release: str | None
    source_license: str | None
    source_attrs: dict                 # operating_status, overture_confidence, taxonomy_primary, basic_category,
    #                                    brand_name, brand_wikidata, venue, address_group (phase 2)
    intake: dict | None                # {decision: keep|skip, reasons: [skip codes], flags: [flag codes]} (B12)
    qualify: QualifyResult | None
    owner: OwnerOutput | None
    contact: dict | None               # phase 4: src/contact_stage.py lists its keys
    route: str | None
    routed: dict | None                # phase 5: what goes with the route (src/route_stage.py lists its keys); None
    #                                    without the route rule
    reason_codes: Annotated[list[str], operator.add]
    stage_status: Annotated[dict[str, StageStatus], merge_dicts]
    errors: Annotated[list[dict], operator.add]     # {node, kind, type, message[:300]}; never printed
    status: LeadStatus
    run_id: str | None
    code_commit: str | None


def check_lead_key(lead_key, source) -> None:
    """Raise ValueError unless lead_key is '<prefix><id>' with the prefix that matches the source."""
    if source not in LEAD_KEY_PREFIXES:
        raise ValueError(f"unknown lead source {source!r}")
    if not isinstance(lead_key, str) or not any(
            lead_key.startswith(p) and len(lead_key) > len(p) for p in LEAD_KEY_PREFIXES[source]):
        raise ValueError(f"lead_key must start with {' or '.join(LEAD_KEY_PREFIXES[source])} "
                         f"followed by an id for source {source!r}")


def initial_state(lead_key, source, fields=None, socials=None, place_id=None, overture_id=None,
                  overture_release=None, source_license=None, run_id=None, code_commit=None,
                  source_attrs=None) -> LeadState:
    """A new lead before any stage has run.

    fields: {name: SourceField} for any of SOURCE_FIELDS; the rest start empty.
    socials: {platform: SourceField}.
    source_attrs: source attributes the intake rules read (a dict; empty when not given)."""
    check_lead_key(lead_key, source)
    fields = dict(fields or {})
    unknown = set(fields) - set(SOURCE_FIELDS)
    if unknown:
        raise ValueError(f"unknown source fields {sorted(unknown)}")
    state = {"lead_key": lead_key, "source": source}
    for name in SOURCE_FIELDS:
        state[name] = {**source_field(), **fields.get(name, {})}
    state.update({
        "socials": {k: {**source_field(), **v} for k, v in (socials or {}).items()},
        "place_id": place_id, "overture_id": overture_id, "overture_release": overture_release,
        "source_license": source_license, "source_attrs": dict(source_attrs or {}),
        "intake": None, "qualify": None, "owner": None, "contact": None, "route": None, "routed": None,
        "reason_codes": [], "stage_status": {s: "pending" for s in STAGES}, "errors": [],
        "status": "running", "run_id": run_id, "code_commit": code_commit,
    })
    return state
