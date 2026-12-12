"""Free checks for src/source_match.py (phase 2, Appendix B rules B2 and B4 to B7).

    python eval/test_source_match.py

Offline: dummy keys are set and the network guard is installed before any project or library import; the guard
tests itself. No file is read or written. Fixtures are invented: names, streets, ZIP 28299, phones as +1 plus
digits with no separators.

Covers: parity with eval/overture_coverage.py on the copied helpers (allowed differences listed below); plan
section 9 dedupe cases 1 to 10 and 15; phase 0 shapes #6, #25, #27, #29, #32, #44, #47 rebuilt with invented data;
the B2 option C rules for cases 11 to 14 at the function level; the "numbers differ" count including the blocked
no-number record; the 2026-12-10 rulings R2 to R6.

Allowed differences from eval/overture_coverage.py (everything else copied must behave identically):
  D1  Venue-first parsing (B4) is a new function, parse_street. split_address itself is unchanged, so its 'street'
      is still the first comma part, venue or not.
  D2  No street-number rescue. Phase 0's auto_confirm_ok let a street-number match confirm a low name score; B5 says a
      number match never rescues a name score, so it is not copied and no rule here uses it.
  D3  Unstripped-name fallback (B6, R4) is a new function, compare_names. name_score itself is unchanged (0 when
      stripping leaves a name empty).
  D4  Not copied: ov_record, build_indexes, match_hand_rows, auto_confirm_ok, street_numbers_match, norm_city,
      wilson, closed_in_cells, pull, keyword_summary, load_hand_rows, load_overture, run_match and the phase 0
      file/threshold constants other than the domain row limit.
  D5  Names: phase 0 NAME_AUTO_MIN is NAME_KEY_MIN here; DOMAIN_ROW_LIMIT keeps its name and value (3). Phase 0 used
      the 3-record shared list for matching only; here it also applies to dedupe (R5).
"""
import ast
import glob
import os
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")

# ---- dummy keys, before any import ------------------------------------------------------------------------
for _k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY"):
    os.environ[_k] = "test-key-not-real"


# ---- network guard, before any import ---------------------------------------------------------------------
class NetworkBlocked(Exception):
    pass


def _blocked(*a, **k):
    raise NetworkBlocked("network blocked in eval/test_source_match.py")


socket.socket.connect = _blocked
socket.create_connection = _blocked
socket.getaddrinfo = _blocked
import requests  # noqa: E402

requests.get = _blocked
requests.post = _blocked

failures = []
n_checks = 0


def check(label, ok):
    global n_checks
    n_checks += 1
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


def raises_blocked(fn):
    try:
        fn()
    except NetworkBlocked:
        return True
    except Exception:
        return False
    return False


def _sock_connect():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.connect(("192.0.2.1", 80))
    finally:
        s.close()


check("guard: socket.socket.connect raises", raises_blocked(_sock_connect))
check("guard: socket.create_connection raises", raises_blocked(lambda: socket.create_connection(("192.0.2.1", 80))))
check("guard: socket.getaddrinfo raises", raises_blocked(lambda: socket.getaddrinfo("example.invalid", 80)))
check("guard: requests.get raises", raises_blocked(lambda: requests.get("https://example.invalid/")))
check("guard: requests.post raises", raises_blocked(lambda: requests.post("https://example.invalid/", data={})))
check("guard: dummy keys set", all(os.environ[k] == "test-key-not-real"
                                   for k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY")))

sys.path.insert(0, SRC)
sys.path.insert(0, HERE)
import source_match as sm  # noqa: E402
import overture_coverage as oc  # noqa: E402

# ---- src never imports eval ---------------------------------------------------------------------------------
_eval_mods = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(HERE, "*.py"))}
_tree = ast.parse(open(os.path.join(SRC, "source_match.py"), encoding="utf-8").read())
_imported = set()
for node in ast.walk(_tree):
    if isinstance(node, ast.Import):
        _imported |= {a.name.split(".")[0] for a in node.names}
    elif isinstance(node, ast.ImportFrom) and node.module:
        _imported.add(node.module.split(".")[0])
check("src/source_match.py imports no eval/ module", not (_imported & _eval_mods))

# ================================================================== parity with overture_coverage
check("parity: SHARED_PLATFORMS identical", sm.SHARED_PLATFORMS == oc.SHARED_PLATFORMS)
check("parity: GENERIC_WORDS identical", sm.GENERIC_WORDS == oc.GENERIC_WORDS)
check("parity: NAME_KEY_MIN == phase 0 NAME_AUTO_MIN (60)", sm.NAME_KEY_MIN == oc.NAME_AUTO_MIN == 60)
check("parity: DOMAIN_ROW_LIMIT identical (3)", sm.DOMAIN_ROW_LIMIT == oc.DOMAIN_ROW_LIMIT == 3)
check("address-only threshold is 90", sm.NAME_ADDR_MIN == 90)

PHONES = ["(704) 555-0187", "704-555-0187", "+17045550187", "1 704 555 0187", "+1 704 555 0187", "17045550187",
          "7045550187", "", None, "phone below", "555-0187", "+447911123456", "+11045550187", "704.555.0187 ext 2"]
check("parity: norm_phone on %d inputs" % len(PHONES), all(sm.norm_phone(p) == oc.norm_phone(p) for p in PHONES))

URLS = ["https://www.tindlefadesexample.com/about", "tindlefadesexample.com", "http://shop.tindleexample.co.uk/x", "",
        None, "HTTPS://WWW.TindleFadesExample.COM/x", "https://www.facebook.com/tindlefades",
        "https://tindlefades.square.site/", "https://booksy.com/en-us/4471_tindle", "https://tindlefades.wixsite.com/home",
        "not a url", "localhost", "https://thecut.co/tindlefades", "zephyrcutsexample.com/book?x=1"]
check("parity: registered_domain on %d inputs" % len(URLS),
      all(sm.registered_domain(u) == oc.registered_domain(u) for u in URLS))
check("parity: key_domain on %d inputs, no shared set" % len(URLS),
      all(sm.key_domain(u) == oc.key_domain(u) for u in URLS))
_sh = {"tindlefadesexample.com"}
check("parity: key_domain on %d inputs, with a shared set" % len(URLS),
      all(sm.key_domain(u, _sh) == oc.key_domain(u, _sh) for u in URLS))

NAMES = ["Zephyr Cuts Barbershop", "The Barbers Hair", "Barbers Hair", "Orrin's Cuts", "Quill Fade Studio",
         "Zephyrine Cuts", "ZEPHYR  cuts, LLC", "", None, "Tindle Fades Hair Studio", "Café Zephyr", "Zeph’s Lounge"]
check("parity: name_tokens on %d inputs" % len(NAMES), all(sm.name_tokens(n) == oc.name_tokens(n) for n in NAMES))
check("parity: name_score on all %d ordered pairs" % (len(NAMES) ** 2),
      all(sm.name_score(a, b) == oc.name_score(a, b) for a in NAMES for b in NAMES))

STREETS = ["100 Example Ave", "100A Example Ave", "  42 Sample St", "Example Ave", "", None, "Suite 4",
           "Example Plaza, 100 Example Ave", "100-102 Example Ave"]
check("parity: street_number on %d inputs" % len(STREETS),
      all(sm.street_number(s) == oc.street_number(s) for s in STREETS))
ADDRS = ["100 Example Ave, Charlotte, NC 28299, USA", "Example Plaza, 100 Example Ave, Charlotte, NC 28299",
         "100 Example Ave", "", None, "100 Example Ave, NC 28299", "100 Example Ave, Charlotte, North Carolina"]
check("parity: split_address on %d inputs" % len(ADDRS),
      all(sm.split_address(a) == oc.split_address(a) for a in ADDRS))

# D1 venue-first is new; split_address unchanged
_ff = "Example Plaza, 100 Example Ave, Charlotte, NC 28299"
check("D1: phase 0 split_address takes the venue as the street",
      oc.split_address(_ff)["street"] == "Example Plaza" and sm.split_address(_ff)["street"] == "Example Plaza")
check("D1: parse_street takes the first part with a house number",
      sm.parse_street(_ff) == {"venue": "Example Plaza", "street": "100 Example Ave", "number": "100"})
# D2 no street-number rescue
check("D2: phase 0 rescued a low name score with a street-number match", oc.auto_confirm_ok(0, True))
check("D2: auto_confirm_ok and street_numbers_match not copied",
      not hasattr(sm, "auto_confirm_ok") and not hasattr(sm, "street_numbers_match"))
# D3 fallback is new; name_score unchanged
check("D3: name_score of two all-generic names stays 0", sm.name_score("The Barbers Hair", "Barbers Hair") == 0.0)
check("D3: compare_names falls back to unstripped names", sm.compare_names("The Barbers Hair", "Barbers Hair") == (100.0, True))
# D4 not copied
_not_copied = ["ov_record", "build_indexes", "match_hand_rows", "norm_city", "wilson", "closed_in_cells", "pull",
               "keyword_summary", "load_hand_rows", "load_overture", "run_match", "NAME_AUTO_MIN", "NAME_CAND_MIN"]
check("D4: phase 0 matcher, loaders and stats not copied", not any(hasattr(sm, x) for x in _not_copied))
check("tldextract reads the bundled list (no fetch configured)", sm._extractor().suffix_list_urls == ())

# ================================================================== B4 / B5 parsing and keys
P = sm.parse_street
check("B4: no part begins with a number -> first part, empty number",
      P("Example Plaza, Example Ave") == {"venue": "", "street": "Example Plaza", "number": ""})
check("B4: '100A Example Ave' number is the leading digit run", P("100A Example Ave")["number"] == "100")
check("B4: bare ZIP part is not a street line", P("Example Plaza, 28299")["street"] == "Example Plaza")
check("B4: empty freeform", P("") == {"venue": "", "street": "", "number": ""} and P(None)["street"] == "")
check("B4: two venue parts kept together",
      P("Example Plaza, Unit Hall, 100 Example Ave") == {"venue": "Example Plaza, Unit Hall",
                                                         "street": "100 Example Ave", "number": "100"})
K = sm.addr_key
check("B5: key leaves out the house number", K("100 Example Ave", "28299") == K("104 Example Ave", "28299"))
check("B5: suffix standardized", K("100 Example Avenue", "28299") == K("100 Example Ave.", "28299") == "example ave|28299")
check("B5: direction standardized, unit and suite dropped",
      K("100 N. Example Street, Suite 4", "28299-1234") == K("100 North Example St #4", "28299")
      == K("100 N Example St Ste B", "28299"))
check("B5: different ZIP -> different key", K("100 Example Ave", "28299") != K("100 Example Ave", "28298"))
check("B5: missing ZIP or street -> no key", K("100 Example Ave", "") is None and K("", "28299") is None)

# ================================================================== B6 dedupe, plan section 9 cases
ZIP = "28299"
BASE = "Zephyr Cuts Barbershop"
_ph = iter("+1704555%04d" % i for i in range(200, 400))      # distinct invented phones for "different phones"


def rec(key, number="100", name=BASE, street="Example Ave", phones=None, websites=(), freeform=None, zip_=ZIP):
    ff = freeform if freeform is not None else (f"{number} {street}" if number else street)
    return sm.make_record(key, name, phones=[next(_ph)] if phones is None else phones, websites=websites,
                          freeform=ff, postcode=zip_)


def dd(*records, **kw):
    return sm.dedupe(list(records), **kw)


def pair(res, k1, k2):
    return res["pairs"][tuple(sorted((k1, k2)))]


r = dd(rec("t:1", "100"), rec("t:2", "104"))
check("case 1: numbers 100/104, no link -> not merged", r["groups"] == [] and r["group_of"] == {})
check("case 1: numbers differ count = 1", len(r["numbers_differ_sets"]) == 1)

r = dd(rec("t:1", "100", phones=["+17045550101"]), rec("t:2", "104", phones=["+17045550101"]))
check("case 2: same phone -> merged by (b)", r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["b"]
      and not pair(r, "t:1", "t:2")["a"])
check("case 2: not in the numbers differ count", r["numbers_differ_sets"] == [])

r = dd(rec("t:1", "100"), rec("t:2", "100"))
check("case 3: numbers 100/100, no link -> merged by (a)", r["groups"] == [["t:1", "t:2"]]
      and pair(r, "t:1", "t:2")["a"] and not pair(r, "t:1", "t:2")["b"])

r = dd(rec("t:1", "100", websites=["https://zephyrcutsexample.com"]),
       rec("t:2", "104", websites=["http://www.zephyrcutsexample.com/book"]))
check("case 4: same own domain -> merged by (b)", r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["b"])
check("case 4: not in the numbers differ count", r["numbers_differ_sets"] == [])

r = dd(rec("t:1", "100"), rec("t:2", ""))
check("case 5: numbers 100/empty, no link -> merged by (a)", r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["a"])

r = dd(rec("t:1", "100", phones=["+17045550101"]), rec("t:2", "100", name="Quill Fade Studio", phones=["+17045550101"]))
check("case 6: names below 60 (score %.1f)" % pair(r, "t:1", "t:2")["score"], pair(r, "t:1", "t:2")["score"] < 60)
check("case 6: same number and phone, names disagree -> not merged (phone never confirms alone)", r["groups"] == [])

r = dd(rec("t:1", "100", websites=["https://booksy.com/en-us/1001_zephyr"]),
       rec("t:2", "104", websites=["https://booksy.com/en-us/1001_zephyr"]))
check("case 7: shared booksy.com page -> not merged", r["groups"] == [] and not pair(r, "t:1", "t:2")["links"])
check("case 7: numbers differ count = 1", len(r["numbers_differ_sets"]) == 1)

r = dd(rec("t:1", "100"), rec("t:2", "100", name="Zephyrine Cuts"))
_s8 = pair(r, "t:1", "t:2")["score"]
check("case 8: second name scores >= 60 and < 90 (score %.1f)" % _s8, 60 <= _s8 < 90)
check("case 8: below 90 with address-only evidence -> not merged", r["groups"] == [])

a9 = rec("t:1", freeform="Example Plaza, 100 Example Ave")
b9 = rec("t:2", freeform="100 Example Avenue")
r = dd(a9, b9)
check("case 9: venue parsed off, suffix normalized (same key, same number)",
      a9["venue"] == "Example Plaza" and a9["addr_key"] == b9["addr_key"] and a9["number"] == b9["number"] == "100")
check("case 9: merged by (a)", r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["a"])

a10, b10 = rec("t:1", "100A"), rec("t:2", "100")
r = dd(a10, b10)
check("case 10: '100A' and '100' have equal leading digit runs", a10["number"] == b10["number"] == "100")
check("case 10: merged by (a)", r["groups"] == [["t:1", "t:2"]])

r = dd(rec("t:1", "100"), rec("t:2", ""), rec("t:3", "104"))
check("case 15: 100 / empty / 104, no links -> none merged", r["groups"] == [] and r["group_of"] == {})
check("case 15: none marked DUPLICATE_ADDRESS, all three stay leads",
      not any(k in r["group_of"] for k in ("t:1", "t:2", "t:3")) and r["not_clique_sets"] == [])
check("case 15: the no-number record is blocked", r["blocked_no_number"] == ["t:2"])
check("case 15: the trio is counted once under numbers differ, blocked record included",
      r["numbers_differ_sets"] == [["t:1", "t:2", "t:3"]])

r = dd(rec("t:1", "100"), rec("t:2", "104"),
       rec("t:3", "100", street="Sample St", websites=["https://booksy.com/en-us/1002_zephyr"]),
       rec("t:4", "104", street="Sample St", websites=["https://booksy.com/en-us/1002_zephyr"]))
check("validator shape: case 1 pair + case 7 pair on another street -> numbers differ count = 2",
      r["numbers_differ_sets"] == [["t:1", "t:2"], ["t:3", "t:4"]] and r["groups"] == [])

# ================================================================== phase 0 shapes, invented data
O = sm.make_record


def oc_match(find, ovs, **kw):
    return sm.match_option_c(find, ovs, **kw)


# #6: names below 60, same phone, different addresses
f6 = O("gpl:f6", "Quill Fade Studio", phones=["+17045550101"], freeform="250 Sample St", postcode=ZIP)
o6 = O("ovt:o6", BASE, phones=["+17045550101"], freeform="100 Example Ave", postcode=ZIP)
check("#6: B2 not matched (shared phone alone never confirms)", oc_match(f6, [o6])["status"] == "none")
check("#6: B6 not merged", dd(f6, o6)["groups"] == [])

# #25: venue-first, merged by (a); variant same phone, names below 60
r = dd(O("t:1", BASE, freeform="Example Plaza, 100 Example Ave", postcode=ZIP),
       O("t:2", BASE, freeform="100 Example Avenue", postcode=ZIP))
check("#25: parsed venue-first and merged by B6(a)", r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["a"])
r = dd(O("t:1", BASE, phones=["+17045550101"], freeform="Example Plaza, 100 Example Ave", postcode=ZIP),
       O("t:2", "Quill Fade Studio", phones=["+17045550101"], freeform="100 Example Avenue", postcode=ZIP))
check("#25 variant: same phone, names below 60 -> not merged", r["groups"] == [])

# #27: same key, equal numbers, names >= 90, different phones -> (a); variant names below 60 with same phone
r = dd(rec("t:1", "100", phones=["+17045550111"]), rec("t:2", "100", phones=["+17045550112"]))
check("#27: merged by B6(a)", r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["a"])
r = dd(rec("t:1", "100", phones=["+17045550101"]), rec("t:2", "100", name="Quill Fade Studio", phones=["+17045550101"]))
check("#27 variant: same address, number and phone, names below 60 -> not merged", r["groups"] == [])

# #29: 100 vs 140, same phone, names >= 60 -> (b); variant no link
r = dd(rec("t:1", "100", phones=["+17045550101"]), rec("t:2", "140", phones=["+17045550101"]))
check("#29: number mismatch does not block a phone-backed merge (B6(b))",
      r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["b"] and not pair(r, "t:1", "t:2")["a"])
r = dd(rec("t:1", "100"), rec("t:2", "140"))
check("#29 variant: no link -> not merged, counted under numbers differ (names >= 90)",
      r["groups"] == [] and len(r["numbers_differ_sets"]) == 1)
r = dd(rec("t:1", "100"), rec("t:2", "140", name="Zephyrine Cuts"))
check("#29 variant: no link, names 60-89 -> not counted under numbers differ (R2)", r["numbers_differ_sets"] == [])

# #32: a different business at the same address, number, suite and phone
f32 = O("gpl:f32", "Quill Fade Studio", phones=["+17045550101"], freeform="100 Example Ave Suite 4", postcode=ZIP)
o32 = O("ovt:o32", BASE, phones=["+17045550101"], freeform="100 Example Ave Suite 4", postcode=ZIP)
check("#32: same key and number", f32["addr_key"] == o32["addr_key"] and f32["number"] == o32["number"] == "100")
check("#32: B2 not matched (name below 60; neither number nor phone rescues it)",
      oc_match(f32, [o32])["status"] == "none" and sm.option_c_rules(f32, o32) == ())
check("#32: B6 not merged", dd(f32, o32)["groups"] == [])

# #44: all-generic names, compared unstripped
r = dd(rec("t:1", "100", name="The Barbers Hair"), rec("t:2", "100", name="Barbers Hair"))
check("#44: all-generic names, same key, equal numbers -> merged by B6(a) on the unstripped names",
      r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["fallback"] and pair(r, "t:1", "t:2")["a"])
r = dd(rec("t:1", "100", name="The Barbers Hair"), rec("t:2", "250", name="Barbers Hair", street="Sample St"))
check("#44 variant: same names, different addresses, no link -> not merged", r["groups"] == [])
f44 = O("gpl:f44", "Barbers Hair", freeform="100 Example Ave", postcode=ZIP)
o44 = O("ovt:o44", "The Barbers Hair", freeform="100 Example Ave", postcode=ZIP)
check("#44 under B2 (R4): unstripped names, both numbers equal -> matched by (c)",
      oc_match(f44, [o44]) == {"status": "matched", "lead_key": "ovt:o44", "how": ("c",), "candidates": ["ovt:o44"]})

# #47: same name, 104 vs find at 100, different phones, no domain -> not matched; shared own domain -> (b)
f47 = O("gpl:f47", BASE, phones=["+17045550121"], freeform="100 Example Ave", postcode=ZIP)
o47 = O("ovt:o47", BASE, phones=["+17045550122"], freeform="104 Example Ave", postcode=ZIP)
m = oc_match(f47, [o47])
check("#47: not matched under B2(c); written as its own lead (status none)", m["status"] == "none" and m["lead_key"] is None)
f47d = O("gpl:f47", BASE, phones=["+17045550121"], websites=["https://zephyrcutsexample.com"],
         freeform="100 Example Ave", postcode=ZIP)
o47d = O("ovt:o47", BASE, phones=["+17045550122"], websites=["https://www.zephyrcutsexample.com/"],
         freeform="104 Example Ave", postcode=ZIP)
m = oc_match(f47d, [o47d])
check("#47 with a shared non-platform domain: matched by B2(b)",
      m["status"] == "matched" and m["lead_key"] == "ovt:o47" and m["how"] == ("b",))

# ================================================================== B2 option C rules, cases 11 to 14
OV = O("ovt:base", BASE, phones=["+17045550101"], freeform="100 Example Ave", postcode=ZIP)
m = oc_match(O("gpl:c11", BASE, freeform="100 Example Ave", postcode=ZIP), [OV])
check("case 11: 100 Example Ave, same name, no phone or domain -> matched by (c)",
      m["status"] == "matched" and m["lead_key"] == "ovt:base" and m["how"] == ("c",))
m = oc_match(O("gpl:c12", BASE, freeform="104 Example Ave", postcode=ZIP), [OV])
check("case 12: 104 Example Ave, same name, no link -> not matched (own lead, oc_match none)",
      m["status"] == "none" and m["lead_key"] is None)
f13 = O("gpl:c13", BASE, freeform="Example Ave", postcode=ZIP)
m = oc_match(f13, [OV])
check("case 13: no house number on the site -> not matched under (c)",
      f13["number"] == "" and "c" not in sm.option_c_rules(f13, OV) and m["status"] == "none")
m = oc_match(O("gpl:c14", BASE, phones=["+17045550101"], freeform="104 Example Ave", postcode=ZIP), [OV])
check("case 14: 104 Example Ave, same phone -> matched by (a)",
      m["status"] == "matched" and m["lead_key"] == "ovt:base" and m["how"] == ("a",))

# B2 ambiguity, Place ID holders, shared domains
OV2 = O("ovt:base2", BASE, phones=["+17045550101"], freeform="300 Other Rd", postcode=ZIP)
m = oc_match(O("gpl:x", BASE, phones=["+17045550101"], freeform="104 Example Ave", postcode=ZIP), [OV, OV2])
check("B2: two Overture leads qualify -> ambiguous", m["status"] == "ambiguous" and m["candidates"] == ["ovt:base", "ovt:base2"])
m = oc_match(O("gpl:x", BASE, freeform="100 Example Ave", postcode=ZIP), [OV], held={"ovt:base"})
check("B2: qualifying lead already holds a Place ID -> ambiguous", m["status"] == "ambiguous")
_dom = ["https://zephyrcutsexample.com"]
ovs3 = [O(f"ovt:d{i}", BASE, websites=_dom, freeform=f"{i}00 Other Rd", postcode=ZIP) for i in range(1, 4)]
m = oc_match(O("gpl:x", BASE, websites=_dom, freeform="900 Sample St", postcode=ZIP), ovs3)
check("B2(b): domain on 3 frame records is not a link", m["status"] == "none")
m = oc_match(O("gpl:x", BASE, websites=_dom, freeform="900 Sample St", postcode=ZIP), ovs3[:2])
check("B2(b): domain on 2 frame records is a link (both qualify -> ambiguous)",
      m["status"] == "ambiguous")
m = oc_match(O("gpl:x", BASE, websites=["https://zephyr.square.site"], freeform="900 Sample St", postcode=ZIP),
             [O("ovt:sq", BASE, websites=["https://zephyr.square.site"], freeform="100 Example Ave", postcode=ZIP)])
check("B2(b): shared platform is not a link", m["status"] == "none")
m = oc_match(O("gpl:x", "Zephyrine Cuts", freeform="100 Example Ave", postcode=ZIP), [OV])
check("B2(c): address-only needs 90 (name 60-89 -> none)", m["status"] == "none")

# ================================================================== B7: no key confirms alone
r = dd(rec("t:1", "100", websites=_dom), rec("t:2", "250", name="Quill Fade Studio", street="Sample St", websites=_dom))
check("B7: shared own domain, names disagree -> not merged", r["groups"] == [] and pair(r, "t:1", "t:2")["links"] == {"domain"})

# ================================================================== rulings R2 to R5
# R2: a record already in a DUPLICATE_ADDRESS group can also appear in a numbers-differ set
r = dd(rec("t:1", "100"), rec("t:2", "100"), rec("t:3", "104"))
check("R2: 100/100 merged, 104 alone -> group of two", r["groups"] == [["t:1", "t:2"]])
check("R2: group members also appear in the numbers differ set with the 104 record",
      r["numbers_differ_sets"] == [["t:1", "t:2", "t:3"]])
r = dd(rec("t:1", "100"), rec("t:2", "104"), rec("t:3", "108", name="Quill Fade Studio"))
check("R2: a record scoring below 90 against every other does not join the set", r["numbers_differ_sets"] == [["t:1", "t:2"]])

# R3: chaining
A = rec("t:a", "100", phones=["+17045550131"])
B = rec("t:b", "250", street="Sample St", phones=["+17045550131"], websites=_dom)
C = rec("t:c", "300", street="Other Rd", phones=["+17045550132"], websites=_dom)
r = dd(A, B, C)
check("R3: A-B phone, B-C domain, A-C nothing -> no group", r["groups"] == [] and r["group_of"] == {})
check("R3: linked but not a clique count = 1", r["not_clique_sets"] == [["t:a", "t:b", "t:c"]])
r = dd(rec("t:1", "100"), rec("t:2", "", phones=["+17045550141"]), rec("t:3", "104", phones=["+17045550141"]))
check("R3: blocked no-number record keeps its phone link -> merges with that one only",
      r["blocked_no_number"] == ["t:2"] and r["groups"] == [["t:2", "t:3"]] and r["not_clique_sets"] == [])
check("R3: ...and the trio is still one numbers differ set", r["numbers_differ_sets"] == [["t:1", "t:2", "t:3"]])

# R4: fallback + address only -> both numbers present and equal
r = dd(rec("t:1", "100", name="The Barbers Hair"), rec("t:2", "", name="Barbers Hair"))
check("R4: all-generic names, one number empty, address only -> not merged",
      r["groups"] == [] and pair(r, "t:1", "t:2")["fallback"])
r = dd(rec("t:1", "100", name="The Barbers Hair", phones=["+17045550151"]),
       rec("t:2", "", name="Barbers Hair", phones=["+17045550151"]))
check("R4: same names with a phone link -> merged by (b) (phone-backed links unchanged)",
      r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["b"])
r = dd(rec("t:1", "100"), rec("t:2", ""))
check("R4: branded names keep 'one number empty' under (a)", r["groups"] == [["t:1", "t:2"]])
m = oc_match(O("gpl:x", "Barbers Hair", freeform="Example Ave", postcode=ZIP),
             [O("ovt:y", "The Barbers Hair", freeform="100 Example Ave", postcode=ZIP)])
check("R4 under B2: fallback, no number on the find -> not matched", m["status"] == "none")

# R5: a domain on 3 or more frame records never links for dedupe
r = dd(*[rec(f"t:{i}", f"{i}00", street=s, websites=_dom) for i, s in ((1, "Example Ave"), (2, "Sample St"), (3, "Other Rd"))])
check("R5: same name and own domain on 3 records, different streets -> no group", r["groups"] == [])
r = dd(rec("t:1", "100", websites=_dom), rec("t:2", "200", street="Sample St", websites=_dom))
check("R5: the same domain on 2 records still merges by (b)", r["groups"] == [["t:1", "t:2"]])
r = dd(rec("t:1", "100", websites=_dom), rec("t:2", "200", street="Sample St", websites=_dom), shared_domains={"zephyrcutsexample.com"})
check("R5: a passed-in shared set is honored", r["groups"] == [])

# R6: under the unstripped fallback every rule needs 90, phone- and domain-backed ones included
GEN, GR = "The Barbers Hair", "Quartz Heron Barbershop"
_s, _fb = sm.compare_names(GEN, GR)
check("R6: '%s' vs '%s' uses the fallback and scores 60-89 (score %.1f)" % (GEN, GR, _s), _fb and 60 <= _s < 90)
check("R6: ...and its generic-stripped name_score is 0", sm.name_score(GEN, GR) == 0.0)
r = dd(rec("t:1", "100", name=GEN, phones=["+17045550101"]),
       rec("t:2", "250", name=GR, street="Sample St", phones=["+17045550101"]))
check("R6: that pair, shared phone, different addresses -> not merged under B6", r["groups"] == []
      and pair(r, "t:1", "t:2")["links"] == {"phone"} and not pair(r, "t:1", "t:2")["b"])
f = O("gpl:r6", GEN, phones=["+17045550101"], freeform="100 Example Ave", postcode=ZIP)
o = O("ovt:r6", GR, phones=["+17045550101"], freeform="250 Sample St", postcode=ZIP)
check("R6: ...and not matched under B2(a)", oc_match(f, [o])["status"] == "none" and sm.option_c_rules(f, o) == ())
_ld = ["https://larchbarberexample.com"]
r = dd(rec("t:1", "100", name=GEN, websites=_ld), rec("t:2", "250", name=GR, street="Sample St", websites=_ld))
check("R6: that pair, shared non-platform domain -> not merged under B6", r["groups"] == []
      and pair(r, "t:1", "t:2")["links"] == {"domain"} and not pair(r, "t:1", "t:2")["b"])
f = O("gpl:r6", GEN, websites=_ld, freeform="100 Example Ave", postcode=ZIP)
o = O("ovt:r6", GR, websites=_ld, freeform="250 Sample St", postcode=ZIP)
check("R6: ...and not matched under B2(b)", oc_match(f, [o])["status"] == "none" and sm.option_c_rules(f, o) == ())

_s, _fb = sm.compare_names(GEN, "Barbers Hair")
check("R6: '%s' vs 'Barbers Hair' uses the fallback and scores 100 (score %.1f)" % (GEN, _s), _fb and _s == 100.0)
r = dd(rec("t:1", "100", name=GEN, phones=["+17045550101"]),
       rec("t:2", "250", name="Barbers Hair", street="Sample St", phones=["+17045550101"]))
check("R6: that pair, shared phone, different addresses -> merged under B6(b)",
      r["groups"] == [["t:1", "t:2"]] and pair(r, "t:1", "t:2")["b"] and not pair(r, "t:1", "t:2")["a"])
m = oc_match(O("gpl:r6", GEN, phones=["+17045550101"], freeform="100 Example Ave", postcode=ZIP),
             [O("ovt:r6", "Barbers Hair", phones=["+17045550101"], freeform="250 Sample St", postcode=ZIP)])
check("R6: ...and matched under B2(a)", m["status"] == "matched" and m["how"] == ("a",))

_s, _fb = sm.compare_names("Barbers Hair", "The Barbers Hair LLC")
check("R6: another fallback pair scores >= 90 (score %.1f)" % _s, _fb and _s >= 90)
r = dd(rec("t:1", "100", name="Barbers Hair", phones=["+17045550161"]),
       rec("t:2", "250", name="The Barbers Hair LLC", street="Sample St", phones=["+17045550161"]))
check("R6: fallback >= 90 with a phone link keeps working (B6(b))", r["groups"] == [["t:1", "t:2"]])
_s, _fb = sm.compare_names("Barbers Umber Fennel", "Barbers Hair")
check("R6: a fallback pair scores 60-89 (score %.1f)" % _s, _fb and 60 <= _s < 90)
r = dd(rec("t:1", "100", name="Barbers Umber Fennel", phones=["+17045550162"]),
       rec("t:2", "250", name="Barbers Hair", street="Sample St", phones=["+17045550162"]))
check("R6: fallback 60-89 with a phone link does not merge (B6(b))", r["groups"] == [])
m = oc_match(O("gpl:r6", "Barbers Umber Fennel", phones=["+17045550162"], freeform="100 Example Ave", postcode=ZIP),
             [O("ovt:r6", "Barbers Hair", phones=["+17045550162"], freeform="250 Sample St", postcode=ZIP)])
check("R6: fallback 60-89 with a phone link does not match (B2(a))", m["status"] == "none")
_s, _fb = sm.compare_names(BASE, "Zephyrine Cuts")
r = dd(rec("t:1", "100", phones=["+17045550163"]),
       rec("t:2", "250", name="Zephyrine Cuts", street="Sample St", phones=["+17045550163"]))
check("R6: generic-stripped 60-89 (score %.1f) with a phone link still merges at 60" % _s,
      not _fb and 60 <= _s < 90 and r["groups"] == [["t:1", "t:2"]])

# ================================================================== misc
recs = [rec("t:1", "100"), rec("t:2", ""), rec("t:3", "104"), rec("t:4", "100", street="Sample St"),
        rec("t:5", "100", street="Sample St")]
r1, r2 = sm.dedupe(recs), sm.dedupe(list(reversed(recs)))
check("dedupe output does not depend on input order",
      all(r1[k] == r2[k] for k in ("groups", "group_of", "numbers_differ_sets", "not_clique_sets", "blocked_no_number")))
check("group id is stable and opaque", r1["group_of"]["t:4"] == sm.group_id(["t:5", "t:4"])
      and r1["group_of"]["t:4"].startswith("addr:") and "t:4" not in r1["group_of"]["t:4"][5:])
try:
    sm.dedupe([rec("t:1"), rec("t:1")])
    _dup = False
except ValueError:
    _dup = True
check("duplicate record keys are refused", _dup)
r = dd(rec("t:1", "100", zip_=""), rec("t:2", "100", zip_=""))
check("no ZIP -> no address key -> no (a) merge", r["groups"] == [])

print()
print(f"{n_checks} checks")
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
