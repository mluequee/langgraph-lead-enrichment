"""Offline self-check for eval/overture_coverage.py. Free: synthetic fixtures only, no network,
no files read:
    python eval/test_overture_coverage.py

Covers phone normalisation, domain extraction with the shared-platform rule, generic-word
stripping, the auto-confirm conditions, and one-to-one claiming.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import overture_coverage as oc  # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


# ---- phone normalisation (E.164, region US)
check("formatted US phone -> E.164", oc.norm_phone("(704) 555-0142") == "+17045550142")
check("dashed phone -> E.164", oc.norm_phone("704-555-0142") == "+17045550142")
check("already E.164 passes through", oc.norm_phone("+17045550142") == "+17045550142")
check("11-digit with leading 1", oc.norm_phone("1 704 555 0142") == "+17045550142")
check("blank phone -> None", oc.norm_phone("") is None and oc.norm_phone(None) is None)
check("garbage phone -> None", oc.norm_phone("call us") is None)
check("too-short phone -> None", oc.norm_phone("555-0142") is None)

# ---- domain extraction and the shared-platform rule
check("registered domain strips www and path", oc.registered_domain("https://www.exampleshop.com/about") == "exampleshop.com")
check("registered domain handles bare host", oc.registered_domain("exampleshop.com") == "exampleshop.com")
check("registered domain handles co.uk suffix", oc.registered_domain("http://shop.example.co.uk/x") == "example.co.uk")
check("registered domain of blank is None", oc.registered_domain("") is None and oc.registered_domain(None) is None)
check("own domain is a usable key", oc.key_domain("https://www.exampleshop.com") == "exampleshop.com")
for url in ["https://www.facebook.com/someshop", "https://instagram.com/someshop", "https://someshop.business.site",
           "https://someshop.square.site/", "https://booksy.com/en-us/123_x", "https://www.vagaro.com/someshop",
           "https://someshop.wixsite.com/home", "https://someshop.squarespace.com", "https://linktr.ee/someshop",
           "https://thecut.co/someshop", "https://x.com/someshop"]:
    check(f"shared platform never a key: {oc.registered_domain(url)}", oc.key_domain(url) is None)
check("domain on >= 3 Overture rows is shared (passed in)", oc.key_domain("https://chainbarbers.com", {"chainbarbers.com"}) is None)
check("other domains stay usable when a shared set is given", oc.key_domain("https://exampleshop.com", {"chainbarbers.com"}) == "exampleshop.com")
check("all 29 listed platforms are in the set", len(oc.SHARED_PLATFORMS) == 29)

# ---- generic-word stripping and name score
check("generic words dropped", oc.name_tokens("The Barbers Hair & Salon Studio LLC") == [])
check("brand word survives", oc.name_tokens("Golden Roots Barbershop") == ["golden", "roots"])
check("possessive apostrophe joined", oc.name_tokens("Dre's Cuts") == ["dres"])
check("empty after stripping scores 0", oc.name_score("The Barbers Hair", "Golden Roots") == 0.0)
check("same brand, different generic words scores 100", oc.name_score("Golden Roots Barbershop", "Golden Roots Hair Studio") == 100.0)
check("different brands score low", oc.name_score("Golden Roots Barbershop", "Sunset Fades") < oc.NAME_CAND_MIN)
check("word order does not matter", oc.name_score("Roots Golden", "Golden Roots") == 100.0)

# ---- address helpers
a = oc.split_address("123 Main St, Charlotte, NC 28202, USA")
check("address split", a == {"street": "123 Main St", "city": "Charlotte", "state": "NC", "zip": "28202"})
check("street numbers match", oc.street_numbers_match("123 Main St", "123 Main Street Suite 4"))
check("street numbers differ", not oc.street_numbers_match("123 Main St", "125 Main St"))
check("missing street number never matches", not oc.street_numbers_match("Main St", "Main St"))

# ---- auto-confirm name/street half
check("score 60 confirms", oc.auto_confirm_ok(60, False))
check("score 59 alone does not", not oc.auto_confirm_ok(59, False))
check("street match alone confirms", oc.auto_confirm_ok(0, True))

# ---- wilson interval and closed-in-truth detection
lo, hi = oc.wilson(0, 0)
check("wilson of 0/0 is (0, 0)", (lo, hi) == (0.0, 0.0))
lo, hi = oc.wilson(50, 100)
check("wilson 50/100 brackets 0.5 and is ~[0.40, 0.60]", 0.39 < lo < 0.41 and 0.59 < hi < 0.61)
check("closed text detected", oc.closed_in_cells(["x", "Shop is permanently closed"]))
check("plain notes not flagged", not oc.closed_in_cells(["Owner on About page", None, 5]))


# ---- synthetic Overture rows and hand rows
def ov(id_, name, phones=(), websites=(), street="", city="Charlotte", zip_="28202", status="open",
       conf=0.9):
    return oc.ov_record({
        "id": id_, "name_primary": name, "phones": list(phones), "websites": list(websites),
        "addresses": [{"freeform": street, "locality": city, "postcode": zip_}],
        "operating_status": status, "confidence": conf, "emails": [], "socials": [],
        "keyword_hit": True, "basic_category": "personal_or_beauty_service"})


def hand(id_, name, phone=None, site="", street="", city="Charlotte", zip_="28202", shared=frozenset()):
    return {"id": id_, "name": name, "street": street, "city": city, "zip": zip_,
            "phone": oc.norm_phone(phone), "domain": oc.key_domain(site, shared) if site else None}


def run(hand_rows, ov_rows, shared=frozenset()):
    return oc.match_hand_rows(hand_rows, dict(enumerate(ov_rows)), set(shared))


def reasons(review, hid):
    return sorted(r["reason"] for r in review if r["hand_id"] == hid)


# phone-only hit, names agree -> auto
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="(704) 555-0101")],
                [ov("o1", "Golden Roots", phones=["+17045550101"])])
check("phone hit + name score >= 60 auto-confirms", 1 in auto and auto[1]["keys"] == {"phone"})

# domain-only hit
auto, rev = run([hand(1, "Golden Roots Barbershop", site="https://www.goldenroots.com")],
                [ov("o1", "Golden Roots Cuts", websites=["http://goldenroots.com/"])])
check("domain hit auto-confirms and records 'domain'", 1 in auto and auto[1]["keys"] == {"domain"})

# both keys, same row
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101", site="goldenroots.com")],
                [ov("o1", "Golden Roots", phones=["+17045550101"], websites=["https://goldenroots.com"])])
check("phone + domain on the same row records both", auto.get(1, {}).get("keys") == {"phone", "domain"})

# phone hit but names disagree and street differs -> review, not auto
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101", street="10 Oak St")],
                [ov("o1", "Sunset Fades", phones=["+17045550101"], street="99 Elm St")])
check("name mismatch without street match is not auto", 1 not in auto)
check("...and goes to review as NAME_AND_STREET_MISMATCH", reasons(rev, 1) == ["NAME_AND_STREET_MISMATCH"])

# same, but the street numbers match -> auto
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101", street="10 Oak St")],
                [ov("o1", "Sunset Fades", phones=["+17045550101"], street="10 Oak Street")])
check("street-number match rescues a low name score", 1 in auto and auto[1]["street_match"])

# key hits two Overture rows -> not auto, MULTI_HIT_PHONE
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101")],
                [ov("o1", "Golden Roots", phones=["+17045550101"]),
                 ov("o2", "Golden Roots #2", phones=["+17045550101"])])
check("phone hitting two Overture rows never auto-confirms", 1 not in auto)
check("...both rows go to review as MULTI_HIT_PHONE", reasons(rev, 1) == ["MULTI_HIT_PHONE", "MULTI_HIT_PHONE"])

# shared platform domain never auto-matches
auto, rev = run([hand(1, "Golden Roots Barbershop", site="https://www.instagram.com/goldenroots")],
                [ov("o1", "Golden Roots", websites=["https://www.instagram.com/goldenroots"])])
check("instagram domain never auto-matches", 1 not in auto)
auto, rev = run([hand(1, "Golden Roots Barbershop", site="https://goldenroots.square.site")],
                [ov("o1", "Golden Roots", websites=["https://goldenroots.square.site"])])
check("square.site never auto-matches", 1 not in auto)

# domain shared by >= 3 Overture rows (passed as shared) is not a key
auto, rev = run([hand(1, "Golden Roots Barbershop", site="https://goldenroots.com", shared={"goldenroots.com"})],
                [ov("o1", "Golden Roots", websites=["https://goldenroots.com"])], shared={"goldenroots.com"})
check("domain on 3+ rows is not a key", 1 not in auto)

# one-to-one claiming: two hand rows hit the same Overture row -> neither auto
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101"),
                 hand(2, "Golden Roots Hair Studio", site="https://goldenroots.com")],
                [ov("o1", "Golden Roots", phones=["+17045550101"], websites=["https://goldenroots.com"])])
check("two hand rows claiming one Overture row: neither auto-confirms", not auto)
check("...both go to review as CLAIMED_BY_OTHER_HAND_ROW",
      reasons(rev, 1) == ["CLAIMED_BY_OTHER_HAND_ROW"] and reasons(rev, 2) == ["CLAIMED_BY_OTHER_HAND_ROW"])

# a claim counts even if the claiming hand row's own key would not auto-confirm
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101"),
                 hand(2, "Totally Different Name", phone="704-555-0101")],
                [ov("o1", "Golden Roots", phones=["+17045550101"])])
check("a mismatched claimant still blocks the other hand row", 1 not in auto and 2 not in auto)

# separate hand rows, separate Overture rows -> both auto
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101"),
                 hand(2, "Sunset Fades", phone="704-555-0102")],
                [ov("o1", "Golden Roots", phones=["+17045550101"]),
                 ov("o2", "Sunset Fades Barbershop", phones=["+17045550102"])])
check("independent one-to-one matches both confirm", set(auto) == {1, 2} and auto[1]["ov"] != auto[2]["ov"])

# phone and domain point to different rows -> KEY_CONFLICT
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101", site="https://goldenroots.com")],
                [ov("o1", "Golden Roots", phones=["+17045550101"]),
                 ov("o2", "Golden Roots Too", websites=["https://goldenroots.com"])])
check("phone and domain on different rows -> KEY_CONFLICT, not auto",
      1 not in auto and set(reasons(rev, 1)) == {"KEY_CONFLICT"})

# permanently_closed -> review CLOSED, not counted
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101")],
                [ov("o1", "Golden Roots", phones=["+17045550101"], status="permanently_closed")])
check("permanently_closed is not auto-confirmed", 1 not in auto)
check("...it goes to review as CLOSED", reasons(rev, 1) == ["CLOSED"])
auto, rev = run([hand(1, "Golden Roots Barbershop", phone="704-555-0101")],
                [ov("o1", "Golden Roots", phones=["+17045550101"], status="temporarily_closed")])
check("temporarily_closed still auto-confirms (status is reported, not filtered)", 1 in auto)

# step d: no key hit; same city / zip candidates with score >= 50, at most 3
rows = [ov(f"c{i}", "Golden Roots Cuts", phones=[f"+170455500{i:02d}"]) for i in range(5)]
rows += [ov("far", "Golden Roots", city="Raleigh", zip_="27601"),
         ov("lowscore", "Sunset Fades"),
         ov("zipmatch", "Golden Roots", city="Elsewhere", zip_="28202")]
auto, rev = run([hand(1, "Golden Roots Barbershop")], rows)
check("no key hit -> never auto-confirmed", not auto)
check("step d returns at most 3 candidates", len(rev) == 3 and set(reasons(rev, 1)) == {"NAME_SAME_CITY_OR_ZIP"})
auto, rev = run([hand(1, "Golden Roots Barbershop")],
                [ov("far", "Golden Roots", city="Raleigh", zip_="27601"), ov("lowscore", "Sunset Fades"),
                 ov("zipmatch", "Golden Roots", city="Elsewhere", zip_="28202")])
ids = {rows_["ov"] for rows_ in rev}
check("same zip in another city is a candidate", ids == {2})
check("other city / other zip and low-score rows are not candidates", 0 not in ids and 1 not in ids)

# no candidate at all
auto, rev = run([hand(1, "Golden Roots Barbershop")], [ov("o1", "Sunset Fades")])
check("no key hit and no similar name -> nothing in review", not auto and not rev)

# a hand row with an empty-after-stripping name cannot be auto-confirmed on name alone
auto, rev = run([hand(1, "The Barbers Hair", phone="704-555-0101", street="1 A St")],
                [ov("o1", "Golden Roots", phones=["+17045550101"], street="2 B St")])
check("all-generic hand name: no name score, no auto without a street match", 1 not in auto)

print()
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
