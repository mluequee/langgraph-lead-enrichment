"""Synthetic area for the phase 2 part 5B tests (test_e2e_filter_counts, test_score_e2e_source_intake,
test_make_e2e_g6_review, test_e2e_run_resume). Builds on eval/e2e_fixtures.py (scratch folders, the flat NC/SC-shaped
parquet writer); e2e_fixtures itself is unchanged.

Invented names only: every name word below is coined (git grep -c: 0 tracked files each when added). Phones are +1
plus digits with no separators. Nothing here prints; source_job.load prints counts only.

The frame (18 Overture leads, loaded twice through the real source_job.load, so G1 has two runs and the review files
are the real writer's). Under protocol B12 only INTAKE_CLOSED and INTAKE_BRAND skip; the other four codes are flags
and those leads are kept:
  k1, k2, k3      kept (k3 temporarily_closed, kept by B8)
  at              "@" name                         INTAKE_AT_NAME
  deny            denylisted Place ID (a link)     INTAKE_DENYLIST
  closed          permanently_closed               INTAKE_CLOSED
  brand           brand name present               INTAKE_BRAND
  sh1..sh4        one root domain at 4 locations   INTAKE_SHARED_DOMAIN (B11(c): 3 or more)
  dup1, dup2      one B6 group (same street, same number)          INTAKE_DUPLICATE_ADDRESS
  nd1, nd2        a numbers-differ set (same street, numbers differ, no phone or domain link)   kept
  ncA, ncB, ncC   a linked-but-not-a-clique set at one location (B11(a): nothing links across locations): A-B share a
                  phone with names scoring 60-89, B-C have the same name, A-C have neither      kept
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import intake                                     # noqa: E402
import source_areas                               # noqa: E402
import source_job                                 # noqa: E402
import source_overture                            # noqa: E402

AREA = fx.AREA
RELEASE = fx.RELEASE
RETRIEVED = "2026-12-14"
RUN_IDS = ("overture-r1", "overture-r2")           # explicit, so runs() order never depends on a random suffix
DENY = sorted(intake.PLACE_ID_DENYLIST)[0]         # a real entry of the frozen intake.py; never printed

# Coined words (0 tracked files each, checked with git grep -c before use).
W = ["Vexmorandi", "Trulpeskow", "Ombrazique", "Glistrovant", "Kervolund", "Snappelquor", "Druvessant", "Yomblarix",
     "Fezzitrane", "Wirrolanth", "Belquistor", "Zunnafrel", "Crovimbre", "Hastelquin", "Pobrintask", "Quillavorne",
     "Corvandrix", "Lumbretosk"]
PLANTED = f"{W[0]} Barber"                        # checked against every captured output

NESTED_COLUMNS = (
    "id VARCHAR, names STRUCT(\"primary\" VARCHAR), taxonomy STRUCT(\"primary\" VARCHAR, hierarchy VARCHAR[]), "
    "basic_category VARCHAR, brand STRUCT(wikidata VARCHAR, names STRUCT(\"primary\" VARCHAR)), "
    "sources STRUCT(property VARCHAR, dataset VARCHAR, license VARCHAR, record_id VARCHAR)[], "
    "phones VARCHAR[], websites VARCHAR[], socials VARCHAR[], emails VARCHAR[], "
    "addresses STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR, country VARCHAR)[], "
    "operating_status VARCHAR, confidence DOUBLE, bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)")
CLT_BOX = {"xmin": -80.8, "xmax": -80.79, "ymin": 35.2, "ymax": 35.21}      # inside charlotte_dev
SRC_REC = [{"property": "", "dataset": "invented", "license": "CDLA-Permissive-2.0", "record_id": "1"}]
SHARED_SITE = f"https://www.{W[8].lower()}-example.com/"

# role -> (id, name, street, phone, website, status, brand, region)
SPEC = {
    "k1": ("sc-k1", PLANTED, "101 Alder Ln", "+17045550701", f"https://{W[0].lower()}-example.com/", "open", None, "NC"),
    "k2": ("sc-k2", f"{W[1]} Barbers", "102 Birch Ln", "+17045550702", None, "open", None, "US-NC"),
    "k3": ("sc-k3", f"{W[2]} Barbershop", "103 Cedar Ln", "+17045550703", None, "temporarily_closed", None, "NC"),
    "at": ("sc-at", f"{W[3]} Barber @ {W[4]}", "104 Dogwood Dr", "+17045550704", None, "open", None, "NC"),
    "deny": ("sc-deny", f"{W[5]} Barbers", "105 Elm Ct", "+17045550705", None, "open", None, "NC"),
    "closed": ("sc-closed", f"{W[6]} Barbers", "106 Fir Pl", "+17045550706", None, "permanently_closed", None, "NC"),
    "brand": ("sc-brand", f"{W[7]} Barber", "107 Gum St", "+17045550707", None, "open",
              {"wikidata": None, "names": {"primary": f"{W[7]} Group"}}, "NC"),
    **{f"sh{i}": (f"sc-sh{i}", f"{W[8]} Barbers", f"20{i} {st} St", f"+1704555071{i}", SHARED_SITE, "open", None,
                  "NC") for i, st in ((1, "Holly"), (2, "Ivy"), (3, "Laurel"), (4, "Maple"))},
    "dup1": ("sc-dup1", f"{W[9]} Barbershop", "300 Harbor Rd", "+17045550721", None, "open", None, "NC"),
    "dup2": ("sc-dup2", f"{W[9]} Barbershop", "300 Harbor Road", "+17045550722", None, "open", None, "NC"),
    "nd1": ("sc-nd1", f"{W[10]} Barbers", "400 Kestrel Rd", "+17045550731", None, "open", None, "NC"),
    "nd2": ("sc-nd2", f"{W[10]} Barbers", "402 Kestrel Rd", "+17045550732", None, "open", None, "NC"),
    "ncA": ("sc-nca", f"{W[11]} {W[16]} Barber", "600 Osprey Rd", "+17045550741", None, "open", None, "NC"),
    "ncB": ("sc-ncb", f"{W[11]} {W[17]} Barber", "600 Osprey Rd", "+17045550741", None, "open", None, "NC"),
    "ncC": ("sc-ncc", f"{W[11]} {W[17]} Barber", "600 Osprey Rd", "+17045550742", None, "open", None, "SOUTHCAROLINA"),
}
KEY = {role: "ovt:" + s[0] for role, s in SPEC.items()}
ROLE = {k: r for r, k in KEY.items()}
ALL_KEYS = sorted(KEY.values())
NAMES = sorted({s[1] for s in SPEC.values()} | {f"{W[7]} Group"} | set(W))


def nested_row(spec):
    id_, name, street, phone, website, status, brand, region = spec
    return (id_, {"primary": name}, {"primary": "barber", "hierarchy": ["barber"]}, "barber_shop", brand, SRC_REC,
            [phone], [website] if website else None, None, [],
            [{"freeform": street, "locality": "Charlotte", "postcode": "28299", "region": region, "country": "US"}],
            status, 0.9, CLT_BOX)


def write_nested(path, roles=None):
    """The source-shaped parquet source_job.load reads (only the given roles, default all)."""
    con = source_overture.offline_connection()
    try:
        con.execute(f"CREATE TABLE t ({NESTED_COLUMNS})")
        con.executemany("INSERT INTO t VALUES (" + ", ".join(["?"] * 14) + ")",
                        [nested_row(SPEC[r]) for r in (roles or SPEC)])
        con.execute("COPY t TO $p (FORMAT PARQUET)", {"p": os.path.abspath(path).replace("\\", "/")})
    finally:
        con.close()
    return path


def write_literal(path, drop=()):
    """The flat NC/SC-pull-shaped parquet (e2e_fixtures.write_parquet) with the same ids, for G2 / the draw."""
    specs = []
    for role, (id_, name, street, phone, website, _st, _br, _rg) in SPEC.items():
        if role in drop:
            continue
        specs.append({"id": id_, "name": name, "street": street, "taxonomy": "barber", "locality": "Charlotte",
                      "phone": phone, "website": website, "socials": []})
    fx.write_parquet(path, specs)
    return path


def build_area(data_dir, tmp, loads=2):
    """Write the nested parquet, load it `loads` times through source_job.load (explicit run ids), link the
    denylisted Place ID to the deny lead, write the literal parquet. Returns paths and the load summaries."""
    nested = write_nested(os.path.join(tmp, "frame_nested.parquet"))
    area = source_areas.get_area(AREA)
    summaries = [source_job.load(area, RELEASE, frame=nested, data_dir=data_dir, retrieved_at=RETRIEVED,
                                 run_id=RUN_IDS[i]) for i in range(loads)]
    db = os.path.join(data_dir, "e2e.db")
    conn = e2e_db.connect(db)
    try:
        with e2e_db.transaction(conn):
            conn.execute("INSERT INTO option_c_links(place_id, lead_key, how, run_id) VALUES (?, ?, 'c', 'test-oc')",
                         (DENY, KEY["deny"]))
    finally:
        conn.close()
    literal = write_literal(os.path.join(tmp, "literal.parquet"))
    return {"db": db, "nested": nested, "literal": literal, "summaries": summaries,
            "review_dir": source_job.review_dir(data_dir)}
