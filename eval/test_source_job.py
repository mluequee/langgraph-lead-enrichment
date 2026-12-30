"""Free checks for the phase 2 sourcing job: src/source_areas.py, src/source_overture.py and (Part 3, section 8)
src/source_job.py with src/e2e_db.py.

    python eval/test_source_job.py

Offline: dummy keys are set and the network guard is installed before any project or library import; the guard
tests itself. Every DuckDB connection comes from source_overture.offline_connection(); remote reads are tried only
against a connection whose settings were checked first, and https:// only at the loopback address. pull() is called
only to prove it refuses; no call in any eval/test_*.py passes allow_network=True (checked from the source).

Fixtures are invented: names, streets, ZIP 28299, phones as +1 plus digits (or bare digits) with no separators. The
synthetic parquet files are written to a temp folder with DuckDB COPY and removed at the end. The holdout area's
values are never written here: the registry check reads them from eval/E2E_PROTOCOL.md section 4.1 at run time.
"""
import ast
import contextlib
import glob
import inspect
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile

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
    raise NetworkBlocked("network blocked in eval/test_source_job.py")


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


def raises(fn, exc=Exception):
    """The exception fn raised if it is an `exc`, else None."""
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


# ---- the guard tests itself -------------------------------------------------------------------------------
check("guard: socket.create_connection raises", raises_blocked(lambda: socket.create_connection(("127.0.0.1", 9))))
check("guard: socket.getaddrinfo raises", raises_blocked(lambda: socket.getaddrinfo("localhost", 9)))
_s = socket.socket()
check("guard: socket.socket.connect raises", raises_blocked(lambda: _s.connect(("127.0.0.1", 9))))
_s.close()
check("guard: requests.get raises", raises_blocked(lambda: requests.get("https://127.0.0.1:9/")))
check("guard: requests.post raises", raises_blocked(lambda: requests.post("https://127.0.0.1:9/")))

sys.path.insert(0, SRC)
import duckdb  # noqa: E402
import lead_state  # noqa: E402
import paths  # noqa: E402
import source_areas as sa  # noqa: E402
import source_overture as so  # noqa: E402
from source_areas import AREAS, Area  # noqa: E402

RELEASE = "2026-11-18.0"
RETRIEVED = "2026-12-11"
TMP = tempfile.mkdtemp(prefix="test_source_job_")
_conns = []


def offline():
    con = so.offline_connection()
    _conns.append(con)
    return con


def setting(con, name):
    return con.execute("SELECT current_setting($n)", {"n": name}).fetchone()[0]


# Invented names (each checked against tracked files: none appears there). PLANTED is the converter fixture's name.
PLANTED = "Quillon Ashgrove Barbers"
INVENTED = [PLANTED, "Cobalt Fade Works", "Saffron Barber Studio", "Maplewick Barbershop", "Tamarind Nail Atelier",
            "Juniper Barber Hall", "Pewter Barber Lodge", "Lantern Quay Barber", "Thistle Barber Co"]

# ================================================================================== 1. offline_connection
con = offline()
check("offline: autoload_known_extensions is off", setting(con, "autoload_known_extensions") is False)
check("offline: autoinstall_known_extensions is off", setting(con, "autoinstall_known_extensions") is False)
check("offline: lock_configuration is on", setting(con, "lock_configuration") is True)
_safe = (setting(con, "autoload_known_extensions") is False and setting(con, "autoinstall_known_extensions") is False
         and setting(con, "lock_configuration") is True)
check("offline: httpfs not loaded on a new connection", not con.execute(
    "SELECT coalesce(bool_or(loaded), false) FROM duckdb_extensions() WHERE extension_name = 'httpfs'").fetchone()[0])

if _safe:   # remote reads are tried only once the settings above are known to be in place
    e = raises(lambda: con.execute("SELECT * FROM read_parquet($u)", {"u": "s3://invented-bucket-x/places/x.parquet"}),
               duckdb.Error)
    check("offline: an s3:// read raises", e is not None)
    e = raises(lambda: con.execute("SELECT * FROM read_parquet($u)", {"u": "https://127.0.0.1:9/x.parquet"}),
               duckdb.Error)
    check("offline: an https:// read raises", e is not None)
    e = raises(lambda: con.execute("SELECT * FROM read_csv($u)", {"u": "http://127.0.0.1:9/x.csv"}), duckdb.Error)
    check("offline: an http:// read raises", e is not None)
else:
    check("offline: remote read checks skipped because the settings were wrong", False)

for label, stmt in (("SET lock_configuration = false", "SET lock_configuration = false"),
                    ("RESET lock_configuration", "RESET lock_configuration"),
                    ("SET autoload_known_extensions = true", "SET autoload_known_extensions = true"),
                    ("SET autoinstall_known_extensions = true", "SET autoinstall_known_extensions = true"),
                    ("SET disabled_filesystems = ''", "SET disabled_filesystems = ''"),
                    ("RESET disabled_filesystems", "RESET disabled_filesystems"),
                    ("SET GLOBAL lock_configuration = false", "SET GLOBAL lock_configuration = false")):
    check(f"offline: configuration cannot be unlocked: {label} raises",
          raises(lambda s=stmt: con.execute(s), duckdb.Error) is not None)
check("offline: still locked, autoload still off after the attempts",
      setting(con, "lock_configuration") is True and setting(con, "autoload_known_extensions") is False)

# Even an explicit LOAD of a locally installed httpfs gives no remote read: the file systems are disabled.
con_l = offline()
if raises(lambda: con_l.execute("LOAD httpfs"), duckdb.Error) is None and _safe:
    e = raises(lambda: con_l.execute("SELECT * FROM read_parquet($u)", {"u": "https://127.0.0.1:9/x.parquet"}),
               duckdb.Error)
    check("offline: after LOAD httpfs an https:// read is refused by configuration",
          e is not None and "disabled by configuration" in str(e))
else:
    check("offline: httpfs not installed locally, so LOAD fails (no remote read possible)",
          raises(lambda: con_l.execute("SELECT * FROM read_parquet($u)", {"u": "https://127.0.0.1:9/x.parquet"}),
                 duckdb.Error) is not None)
check("offline: local file reads still work", offline().execute("SELECT 1").fetchone()[0] == 1)

# ================================================================================== 2. pull() refuses
area = AREAS["charlotte_dev"]
_called = []
_real_connect = duckdb.connect
duckdb.connect = lambda *a, **k: _called.append(1) or (_ for _ in ()).throw(AssertionError("connect called"))
try:
    _out = os.path.join(TMP, "never.parquet")
    for label, kw in (("default", {}), ("allow_network=False", {"allow_network": False}),
                      ("allow_network='yes'", {"allow_network": "yes"}), ("allow_network=1", {"allow_network": 1})):
        check(f"pull: refuses with {label}",
              isinstance(raises(lambda kw=kw: so.pull(area, RELEASE, _out, **kw), PermissionError), PermissionError))
    check("pull: refused before any DuckDB connection was made", _called == [])
    check("pull: refused before any file was written", not os.path.exists(_out))
finally:
    duckdb.connect = _real_connect
_sig = inspect.signature(so.pull)
check("pull: release is required (no default)", _sig.parameters["release"].default is inspect.Parameter.empty)
check("pull: allow_network defaults to False", _sig.parameters["allow_network"].default is False)
check("pull: 30 minute and 3 GB limits as overture_coverage.pull",
      so.PULL_MAX_SECONDS == 30 * 60 and so.PULL_MAX_BYTES == 3 * 1024 ** 3)


def _passes_network(call):
    for kw in call.keywords:
        if kw.arg == "allow_network" and not (isinstance(kw.value, ast.Constant) and kw.value.value is False):
            return True
    return len(call.args) >= 4


_bad = []
for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name == "pull" and _passes_network(node):
                _bad.append(os.path.basename(path))
check("pull: no eval/test_*.py passes allow_network (other than False) or a 4th positional argument", _bad == [])

# release checks
check("s3_glob: built from the release", so.s3_glob(RELEASE) ==
      "s3://overturemaps-us-west-2/release/2026-11-18.0/theme=places/type=place/*")
for bad in ("", None, "latest", "2026-11-18", "2026-11-18.0/../x", "2026-11-18.0 "):
    check(f"s3_glob: rejects release {bad!r}", isinstance(raises(lambda b=bad: so.s3_glob(b), ValueError), ValueError))

# ================================================================================== 3. SQL builder
GLOB = so.s3_glob(RELEASE)
RULE = "(taxonomy.primary = 'barber' OR names.primary ILIKE '%barber%')"
sql, params = so.build_query(area, GLOB)
check("sql: selects exactly the plan section 4 columns, in order",
      sql.splitlines()[0] == "SELECT " + ", ".join(so.SELECTED_COLUMNS)
      and so.SELECTED_COLUMNS == ("id", "names", "taxonomy", "basic_category", "brand", "sources", "phones",
                                  "websites", "socials", "emails", "addresses", "operating_status", "confidence",
                                  "bbox"))
check("sql: holds the section 3 rule exactly", RULE in sql)
check("sql: reads the glob as a bound parameter", "read_parquet($source_glob, hive_partitioning = true)" in sql)
check("sql: box clauses use bound parameters",
      "bbox.xmin BETWEEN $lon_lo AND $lon_hi" in sql and "bbox.ymin BETWEEN $lat_lo AND $lat_hi" in sql)
check("sql charlotte_dev: locality clause on addresses[1] (1-based), no region clause",
      "lower(addresses[1].locality) = lower($locality)" in sql and "$region" not in sql and "region" not in sql)
check("sql charlotte_dev: params are exactly the bound values",
      params == {"source_glob": GLOB, "lon_lo": -84.4, "lon_hi": -75.4, "lat_lo": 32.0, "lat_hi": 36.6,
                 "locality": "charlotte"})
check("sql charlotte_dev: no parameter value appears in the SQL text",
      all(str(v) not in sql for v in params.values()) and "-84" not in sql and "36.6" not in sql
      and "s3://" not in sql and "charlotte" not in sql.lower())

TEST_AREA = Area(name="test_region_area", lon_lo=-100.5, lon_hi=-99.5, lat_lo=40.0, lat_hi=41.0,
                 locality="Exampleton", region="QX", data_dir="data/e2e/test_region_area")
sql_r, params_r = so.build_query(TEST_AREA, "/tmp/never/read.parquet")
check("sql region area: region clause on addresses[1] with a bound value, both sides normalized (B10)",
      "\n  AND regexp_replace(upper(trim(addresses[1].region)), '^US-', '') = $region" in sql_r
      and params_r["region"] == "QX" and sql_r.count("$region") == 1)
check("sql charlotte_dev: query text unchanged by B10 (sha256 recorded for the Charlotte pull)",
      so.query_sha256(sql) == "a2babf7a87f573fdd43136a462b2dcf1558ca071b0ee1a998f698c216c59cd40"
      and so.query_sha256(so.build_query(area, "another-glob")[0]) == so.query_sha256(sql))
for _raw, _want in (("TN", "TN"), ("US-TN", "TN"), ("tn", "TN"), (" US-tn ", "TN"), ("us-tn", "TN"),
                    ("US-US-TN", "US-TN"), ("NC", "NC"), ("US-NC", "NC")):
    check(f"norm_region: {_raw!r} -> {_want!r}", so.norm_region(_raw) == _want)
check("norm_region: a non-string is refused", isinstance(raises(lambda: so.norm_region(None), TypeError), TypeError))
check("sql region area: locality clause too", "lower(addresses[1].locality) = lower($locality)" in sql_r
      and params_r["locality"] == "Exampleton")
check("sql region area: no parameter value appears in the SQL text",
      all(str(v) not in sql_r for v in params_r.values()) and "QX" not in sql_r and "Exampleton" not in sql_r
      and "-100.5" not in sql_r and "40.0" not in sql_r)
check("sql region area: same rule and columns as charlotte_dev",
      RULE in sql_r and sql_r.splitlines()[0] == sql.splitlines()[0])
check("sql region area: built in the test, never registered", "test_region_area" not in AREAS)
_bare = Area(name="test_box_only", lon_lo=-1.0, lon_hi=1.0, lat_lo=-1.0, lat_hi=1.0, data_dir="data/e2e/test_box")
sql_b, params_b = so.build_query(_bare, "x.parquet")
check("sql box-only area: no locality or region clause", "$locality" not in sql_b and "$region" not in sql_b
      and set(params_b) == {"source_glob", "lon_lo", "lon_hi", "lat_lo", "lat_hi"})
check("sql: a locality with a quote stays a bound value",
      "O'Example" not in so.build_query(Area(name="t_q", lon_lo=0, lon_hi=1, lat_lo=0, lat_hi=1,
                                             locality="O'Example", data_dir="data/e2e/t_q"), "x")[0])
check("sql: query_sha256 is the SHA-256 hex of the SQL text, stable",
      re.fullmatch(r"[0-9a-f]{64}", so.query_sha256(sql)) is not None
      and so.query_sha256(sql) == so.query_sha256(so.build_query(area, "another-glob")[0])
      and so.query_sha256(sql) != so.query_sha256(sql_r))
check("sql: build_query rejects a non-Area", isinstance(raises(lambda: so.build_query({"name": "x"}, GLOB), TypeError),
                                                        TypeError))

# ================================================================================== 4. area registry
check("areas: AREAS holds charlotte_dev only", set(AREAS) == {"charlotte_dev"})
check("areas: charlotte_dev is the phase 0 NC/SC box plus locality 'charlotte'",
      (area.lon_lo, area.lon_hi, area.lat_lo, area.lat_hi) == (-84.4, -75.4, 32.0, 36.6)
      and area.locality == "charlotte" and area.region is None and area.data_dir == "data/e2e/charlotte")
check("areas: charlotte_dev data folder passes paths.resolve_data_dir (inside <repo>/data/)",
      area.data_path() == paths.resolve_data_dir(os.path.join(ROOT, "data", "e2e", "charlotte")))
check("areas: get_area finds charlotte_dev, refuses others",
      sa.get_area("charlotte_dev") is area and isinstance(raises(lambda: sa.get_area("other"), KeyError), KeyError))
_base = dict(name="t_v", lon_lo=0.0, lon_hi=1.0, lat_lo=0.0, lat_hi=1.0, data_dir="data/e2e/t_v")
for label, change in (("region lowercase", {"region": "qx"}), ("region of 3 letters", {"region": "QXZ"}),
                      ("region of 1 letter", {"region": "Q"}), ("lon as a string", {"lon_lo": "0.0"}),
                      ("lat as a bool", {"lat_lo": True}), ("lon not finite", {"lon_hi": float("nan")}),
                      ("lon_lo >= lon_hi", {"lon_lo": 2.0}), ("lat out of range", {"lat_hi": 91.0}),
                      ("empty locality", {"locality": "  "}), ("data_dir = src", {"data_dir": "src"}),
                      ("data_dir = data itself", {"data_dir": "data"}),
                      ("data_dir climbing out", {"data_dir": "data/../src"}),
                      ("data_dir absolute", {"data_dir": os.path.join(ROOT, "data", "e2e", "x")}),
                      ("bad name", {"name": "Bad Name"})):
    check(f"areas: rejects {label}", isinstance(raises(lambda c=change: Area(**{**_base, **c}), ValueError), ValueError))
check("areas: ints are accepted and stored as floats", isinstance(Area(**{**_base, "lon_lo": 0}).lon_lo, float))
check("areas: an Area is immutable",
      raises(lambda: setattr(area, "locality", "x"), Exception) is not None and area.locality == "charlotte")

# The holdout area's values come from the protocol at run time, so they are never written in this file.
with open(os.path.join(HERE, "E2E_PROTOCOL.md"), encoding="utf-8") as fh:
    _proto = fh.read()
_m = re.search(r"Bounding box around .*?latitude (-?\d+\.\d+) to (-?\d+\.\d+), longitude (-?\d+\.\d+) to "
               r"(-?\d+\.\d+), plus address region = ([A-Z]{2})", _proto)
_h = re.search(r"^## 4\. (\w+) frame", _proto, re.M)
check("holdout values: read from protocol section 4.1 (4 box values, a region, a place word)",
      _m is not None and _h is not None)
if _m and _h:
    _vals = [_m.group(i) for i in range(1, 5)]
    _place = _h.group(1).lower()
    _files = [os.path.join(SRC, "source_areas.py"), os.path.join(SRC, "source_overture.py"), os.path.abspath(__file__)]
    _texts = {os.path.basename(p): open(p, encoding="utf-8").read() for p in _files}
    _hits = sorted(f for f, t in _texts.items() if any(v.lstrip("-") in t for v in _vals))
    check("holdout values: no source text holds a holdout box value", _hits == [])
    check("holdout values: no source text holds the holdout place word",
          not any(_place in t.lower() for t in _texts.values()))
    _boxes = {(a.lat_lo, a.lat_hi, a.lon_lo, a.lon_hi) for a in AREAS.values()}
    check("holdout values: no registered area has the holdout box or region",
          tuple(float(v) for v in _vals) not in _boxes and all(a.region != _m.group(5) for a in AREAS.values()))

# ================================================================================== 5. synthetic parquet
FX_COLUMNS = ("id VARCHAR, names STRUCT(\"primary\" VARCHAR), taxonomy STRUCT(\"primary\" VARCHAR, hierarchy VARCHAR[]), "
              "basic_category VARCHAR, brand STRUCT(wikidata VARCHAR, names STRUCT(\"primary\" VARCHAR)), "
              "sources STRUCT(property VARCHAR, dataset VARCHAR, license VARCHAR, record_id VARCHAR)[], "
              "phones VARCHAR[], websites VARCHAR[], socials VARCHAR[], emails VARCHAR[], "
              "addresses STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR, country VARCHAR)[], "
              "operating_status VARCHAR, confidence DOUBLE, bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)")
CLT_BOX = {"xmin": -80.8, "xmax": -80.79, "ymin": 35.2, "ymax": 35.21}      # inside charlotte_dev
TEST_BOX = {"xmin": -100.0, "xmax": -99.99, "ymin": 40.5, "ymax": 40.51}   # inside TEST_AREA only
SRC_REC = [{"property": "", "dataset": "invented", "license": "CDLA-Permissive-2.0", "record_id": "1"}]


def addr(street, locality="Charlotte", region="NC"):
    return [{"freeform": street, "locality": locality, "postcode": "28299", "region": region, "country": "US"}]


def fx(id_, name, tax, locality="Charlotte", region="NC", box=CLT_BOX, addresses="default", phone="+17045550181"):
    return (id_, {"primary": name}, {"primary": tax, "hierarchy": [tax]}, tax, None, SRC_REC,
            [phone], None, None, [], addr("100 Example Ave", locality, region) if addresses == "default" else addresses,
            "open", 0.9, box)


FIXTURE = [
    fx("fx-tax", "Cobalt Fade Works", "barber"),                                # taxonomy-only hit
    fx("fx-name", "Saffron Barber Studio", "hair_salon", locality="charlotte"),  # name-only hit
    fx("fx-upper", "MAPLEWICK BARBERSHOP", "beauty_salon", locality="CHARLOTTE"),  # case-insensitive name and locality
    fx("fx-noname", None, "barber"),                                              # no name, taxonomy hit
    fx("fx-nonbarber", "Tamarind Nail Atelier", "nail_salon"),                    # not a barber record
    fx("fx-otherloc", "Juniper Barber Hall", "barber", locality="Exampleton"),    # outside the locality
    fx("fx-outbox", "Pewter Barber Lodge", "barber", box={**CLT_BOX, "xmin": -90.0}),  # outside the box
    fx("fx-noaddr", "Juniper Barber Hall", "barber", addresses=None),             # no address, so no locality
    fx("fx-region-in", "Lantern Quay Barber", "barber", locality="Exampleton", region="QX", box=TEST_BOX),
    fx("fx-region-out", "Thistle Barber Co", "barber", locality="Exampleton", region="QY", box=TEST_BOX),
]
fcon = offline()
fcon.execute(f"CREATE TABLE fx ({FX_COLUMNS})")
fcon.executemany("INSERT INTO fx VALUES (" + ", ".join(["?"] * 14) + ")", FIXTURE)
FX_PATH = os.path.join(TMP, "places.parquet").replace("\\", "/")
NOBRAND_PATH = os.path.join(TMP, "places_nobrand.parquet").replace("\\", "/")
fcon.execute("COPY fx TO $p (FORMAT PARQUET)", {"p": FX_PATH})
fcon.execute("COPY (SELECT * EXCLUDE (brand) FROM fx) TO $p (FORMAT PARQUET)", {"p": NOBRAND_PATH})
check("fixture: two synthetic parquet files written with DuckDB COPY",
      os.path.isfile(FX_PATH) and os.path.isfile(NOBRAND_PATH))

qcon = offline()
check("describe: the full fixture has every selected column", so.missing_columns(qcon, FX_PATH) == [])
check("describe: a fixture without brand reports it missing", so.missing_columns(qcon, NOBRAND_PATH) == ["brand"])
e = raises(lambda: so.require_columns(qcon, NOBRAND_PATH), so.SourceSchemaError)
check("describe: require_columns stops on the missing column", e is not None and "brand" in str(e))
_nb_out = os.path.join(TMP, "out_nobrand.parquet")
e = raises(lambda: so.copy_frame(qcon, area, NOBRAND_PATH, _nb_out), so.SourceSchemaError)
check("describe: copy_frame stops before the COPY (no output, no partial file)",
      e is not None and not os.path.exists(_nb_out) and not glob.glob(_nb_out + "*"))

sql, params = so.build_query(area, FX_PATH)
rows = so.fetch_rows(qcon, sql, params)
ids = sorted(r["id"] for r in rows)
check("query charlotte_dev: selects exactly the expected keys",
      ids == ["fx-name", "fx-noname", "fx-tax", "fx-upper"])
check("query: a name-only 'barber' hit is kept", "fx-name" in ids and "fx-upper" in ids)
check("query: a taxonomy-only hit is kept (and one with no name)", "fx-tax" in ids and "fx-noname" in ids)
check("query: a non-barber record is excluded", "fx-nonbarber" not in ids)
check("query: a record outside the locality is excluded", "fx-otherloc" not in ids and "fx-noaddr" not in ids)
check("query: a record outside the box is excluded", "fx-outbox" not in ids)
check("query: rows carry exactly the selected columns", all(tuple(r) == so.SELECTED_COLUMNS for r in rows))
sql_r, params_r = so.build_query(TEST_AREA, FX_PATH)
check("query region area: selects only the record with the matching region",
      sorted(r["id"] for r in so.fetch_rows(qcon, sql_r, params_r)) == ["fx-region-in"])

# B10 on synthetic parquet: region formats, an area with region "TN" built here (never registered), no locality.
REGION_AREA = Area(name="test_region_tn", lon_lo=-100.5, lon_hi=-99.5, lat_lo=40.0, lat_hi=41.0, region="TN",
                   data_dir="data/e2e/test_region_tn")
_REGION_ROWS = {"rg-tn": "TN", "rg-us-tn": "US-TN", "rg-lower": "tn", "rg-padded": " US-tn ", "rg-nc": "NC",
                "rg-us-nc": "US-NC", "rg-null": None, "rg-double": "US-US-TN"}
rcon = offline()
rcon.execute(f"CREATE TABLE rg ({FX_COLUMNS})")
rcon.executemany("INSERT INTO rg VALUES (" + ", ".join(["?"] * 14) + ")",
                 [fx(k, None, "barber", locality="Exampleton", region=v, box=TEST_BOX) for k, v in _REGION_ROWS.items()])
REGION_PATH = os.path.join(TMP, "places_regions.parquet").replace("\\", "/")
rcon.execute("COPY rg TO $p (FORMAT PARQUET)", {"p": REGION_PATH})
_sql_tn, _params_tn = so.build_query(REGION_AREA, REGION_PATH)
_got_tn = sorted(r["id"] for r in so.fetch_rows(rcon, _sql_tn, _params_tn))
check("query B10: region 'TN' keeps exactly TN, US-TN, tn and ' US-tn ' (4 rows)",
      _got_tn == sorted(["rg-tn", "rg-us-tn", "rg-lower", "rg-padded"]))
check("query B10: NC, US-NC, NULL and a doubled 'US-US-TN' are excluded",
      not ({"rg-nc", "rg-us-nc", "rg-null", "rg-double"} & set(_got_tn)))
check("query B10: the region is a bound parameter, 'TN' never in the SQL text",
      _params_tn["region"] == "TN" and "TN" not in _sql_tn and "US-" in _sql_tn)
check("query B10: the TN area was built in the test, never registered", "test_region_tn" not in AREAS
      and set(AREAS) == {"charlotte_dev"})

_out = os.path.join(TMP, "frame", "charlotte_dev.parquet")
res = so.copy_frame(qcon, area, FX_PATH, _out)
check("copy_frame: offline COPY of the fixture writes the 4 selected rows",
      res["ok"] and res["rows"] == 4 and os.path.isfile(_out) and not os.path.exists(_out + ".partial"))
check("copy_frame: the written file holds the same keys",
      sorted(r[0] for r in qcon.execute("SELECT id FROM read_parquet($p)", {"p": _out.replace("\\", "/")}).fetchall())
      == ids)
check("copy_frame: records the SHA-256 of the query text", res["query_sha256"] == so.query_sha256(sql))

# ================================================================================== 6. converter
CONV_ROW = {
    "id": "fx-conv-1",
    "names": {"primary": PLANTED, "common": None},
    "taxonomy": {"primary": "barber", "hierarchy": ["services", "barber"]},
    "basic_category": "barber_shop",
    "brand": {"wikidata": "Q999999990", "names": {"primary": "Ashgrove Group Example"}},
    "sources": [{"property": "", "dataset": "a", "license": "CDLA-Permissive-2.0", "record_id": "1"},
                {"property": "", "dataset": "b", "license": "ODbL-1.0", "record_id": "2"},
                {"property": "", "dataset": "c", "license": "CDLA-Permissive-2.0", "record_id": "3"},
                {"property": "", "dataset": "d", "license": None, "record_id": "4"}],
    "phones": ["17045550171", "+17045550172", "+17045550171"],
    "websites": ["https://www.QuillonAshgroveExample.com/book", "http://quillonashgrove-example.net"],
    "socials": ["https://www.facebook.com/quillonashgroveexample", "https://www.instagram.com/quillonashgroveexample",
                "https://facebook.com/secondpageexample"],
    "emails": ["hello" + "@" + "quillonashgroveexample.com"],
    "addresses": [{"freeform": "Example Plaza, 100 Example Ave", "locality": "Charlotte", "postcode": "28299",
                   "region": "NC", "country": "US"}],
    "operating_status": "open",
    "confidence": 0.87,
    "bbox": dict(CLT_BOX),
}
lead = so.row_to_lead(CONV_ROW, RELEASE, RETRIEVED)
URL = "s3://overturemaps-us-west-2/release/2026-11-18.0/theme=places/type=place/#id=fx-conv-1"
check("convert: lead_key ovt:<id>, overture id and release",
      lead["lead_key"] == "ovt:fx-conv-1" and lead["overture_id"] == "fx-conv-1" and lead["overture_release"] == RELEASE)
check("convert: fields are business_name, address, city, region, postal_code, phone, website, email",
      set(lead["fields"]) == {"business_name", "address", "city", "region", "postal_code", "phone", "website", "email"})
check("convert: the email field is the record's address and stands nowhere else in the output (Appendix D, D2(b))",
      lead["fields"]["email"]["value"] == CONV_ROW["emails"][0] and CONV_ROW["emails"][0] not in json.dumps(
          {**lead, "fields": {k: v for k, v in lead["fields"].items() if k != "email"}}))
_all = list(lead["fields"].values()) + list(lead["socials"].values())
check("convert: every field has source 'overture', the decision 18 URL and the retrieval date",
      all(f["source"] == "overture" and f["source_url"] == URL and f["retrieved_at"] == RETRIEVED for f in _all))
check("convert: every value appears in its source_text", all(f["value"] in f["source_text"] for f in _all))
F = lead["fields"]
check("convert: business_name from names.primary, text = canonical JSON of names",
      F["business_name"]["value"] == PLANTED and F["business_name"]["source_text"] == so.canonical_json(CONV_ROW["names"]))
_a = CONV_ROW["addresses"][0]
check("convert: address = raw freeform; city, region, postal_code raw; text = canonical JSON of addresses[1]",
      (F["address"]["value"], F["city"]["value"], F["region"]["value"], F["postal_code"]["value"])
      == ("Example Plaza, 100 Example Ave", "Charlotte", "NC", "28299")
      and all(F[k]["source_text"] == so.canonical_json(_a) for k in ("address", "city", "region", "postal_code")))
check("convert: phone = element 0 as delivered (not normalized); text = the whole list, recoverable",
      F["phone"]["value"] == "17045550171" and json.loads(F["phone"]["source_text"]) == CONV_ROW["phones"])
check("convert: website = element 0 as delivered; text = the whole list, recoverable",
      F["website"]["value"] == "https://www.QuillonAshgroveExample.com/book"
      and json.loads(F["website"]["source_text"]) == CONV_ROW["websites"])
check("convert: phone_e164 keys from EVERY phone, distinct, in order",
      lead["keys"]["phone_e164"] == ["+17045550171", "+17045550172"])
check("convert: root_domain keys from EVERY website, via source_match",
      lead["keys"]["root_domain"] == ["quillonashgroveexample.com", "quillonashgrove-example.net"])
check("convert: socials by platform, first URL per platform, text = the whole socials list",
      {k: v["value"] for k, v in lead["socials"].items()} == {
          "facebook": "https://www.facebook.com/quillonashgroveexample",
          "instagram": "https://www.instagram.com/quillonashgroveexample"}
      and all(json.loads(v["source_text"]) == CONV_ROW["socials"] for v in lead["socials"].values()))
check("convert: source_license is ONE JSON string of the sorted distinct licenses",
      lead["source_license"] == '["CDLA-Permissive-2.0","ODbL-1.0"]')
check("convert: source_attrs", lead["source_attrs"] == {
    "operating_status": "open", "overture_confidence": 0.87, "taxonomy_primary": "barber",
    "basic_category": "barber_shop", "brand_name": "Ashgrove Group Example", "brand_wikidata": "Q999999990",
    "venue": "Example Plaza"})


def _reorder(o):
    if isinstance(o, dict):
        return {k: _reorder(o[k]) for k in reversed(list(o))}
    if isinstance(o, list):
        return [_reorder(x) for x in o]
    return o


check("convert: canonical JSON is stable across key order (whole output identical)",
      so.row_to_lead(_reorder(CONV_ROW), RELEASE, RETRIEVED) == lead)
check("convert: canonical_json sorts keys, is compact, keeps non-ASCII",
      so.canonical_json({"b": 1, "a": "Café"}) == '{"a":"Café","b":1}'
      == so.canonical_json({"a": "Café", "b": 1}))
_st = lead_state.initial_state(lead["lead_key"], "overture", fields=lead["fields"], socials=lead["socials"],
                               overture_id=lead["overture_id"], overture_release=lead["overture_release"],
                               source_license=lead["source_license"])
check("convert: output fits lead_state.initial_state", _st["phone"]["value"] == "17045550171"
      and _st["socials"]["instagram"]["source"] == "overture" and isinstance(_st["source_license"], str))
_min = so.row_to_lead({"id": "fx-min"}, RELEASE, RETRIEVED)
check("convert: a bare row gives no fields, no socials, '[]' licenses, empty keys, empty attrs",
      _min["fields"] == {} and _min["socials"] == {} and _min["source_license"] == "[]"
      and _min["keys"] == {"phone_e164": [], "root_domain": []} and set(_min["source_attrs"].values()) == {None})
check("convert: a row without id is refused",
      isinstance(raises(lambda: so.row_to_lead({"names": {"primary": "x"}}, RELEASE, RETRIEVED), ValueError), ValueError))
check("convert: a bad retrieved_at is refused",
      isinstance(raises(lambda: so.row_to_lead({"id": "x"}, RELEASE, "12/11/2026"), ValueError), ValueError))
check("convert: a bad release is refused",
      isinstance(raises(lambda: so.row_to_lead({"id": "x"}, "latest", RETRIEVED), ValueError), ValueError))
_conv = {r["id"]: so.row_to_lead(r, RELEASE, RETRIEVED) for r in rows}
check("convert: works on rows fetched from the parquet",
      sorted(v["lead_key"] for v in _conv.values()) == ["ovt:" + i for i in ids]
      and "business_name" not in _conv["fx-noname"]["fields"]
      and _conv["fx-tax"]["source_license"] == '["CDLA-Permissive-2.0"]'
      and _conv["fx-tax"]["fields"]["phone"]["value"] == "+17045550181")

# ================================================================================== 7. no names in output
_out_py, _err_py = io.StringIO(), io.StringIO()
_msgs = []
_fd_out = tempfile.TemporaryFile(mode="w+b")
_fd_err = tempfile.TemporaryFile(mode="w+b")
sys.stdout.flush()
sys.stderr.flush()
_saved = (os.dup(1), os.dup(2))
os.dup2(_fd_out.fileno(), 1)
os.dup2(_fd_err.fileno(), 2)
try:
    with contextlib.redirect_stdout(_out_py), contextlib.redirect_stderr(_err_py):
        c = so.offline_connection()
        for a_ in (area, TEST_AREA):
            s_, p_ = so.build_query(a_, FX_PATH)
            so.query_sha256(s_)
            for r in so.fetch_rows(c, s_, p_):
                so.row_to_lead(r, RELEASE, RETRIEVED)
        so.row_to_lead(CONV_ROW, RELEASE, RETRIEVED)
        so.missing_columns(c, FX_PATH)
        so.copy_frame(c, area, FX_PATH, os.path.join(TMP, "frame2", "x.parquet"))
        for fn in (lambda: so.copy_frame(c, area, NOBRAND_PATH, os.path.join(TMP, "frame3", "x.parquet")),
                   lambda: so.pull(area, RELEASE, os.path.join(TMP, "never2.parquet")),
                   lambda: so.row_to_lead({"names": CONV_ROW["names"]}, RELEASE, RETRIEVED),
                   lambda: so.row_to_lead(CONV_ROW, RELEASE, "bad"),
                   lambda: Area(**{**_base, "locality": PLANTED, "region": "bad"})):
            try:
                fn()
            except Exception as ex:   # the messages count as output too
                _msgs.append(f"{type(ex).__name__}: {ex}")
        c.close()
finally:
    sys.stdout.flush()
    sys.stderr.flush()
    os.dup2(_saved[0], 1)
    os.dup2(_saved[1], 2)
    os.close(_saved[0])
    os.close(_saved[1])
_fd_out.seek(0)
_fd_err.seek(0)
_captured = "\n".join([_out_py.getvalue(), _err_py.getvalue(), *_msgs,
                       _fd_out.read().decode("utf-8", "replace"), _fd_err.read().decode("utf-8", "replace")])
_fd_out.close()
_fd_err.close()
check("output: the capture saw the refusal and error messages (5 of them)", len(_msgs) == 5)
_lc = _captured.lower()
check("output: the planted name never appears in captured stdout, stderr or error messages",
      PLANTED.lower() not in _lc and "quillon" not in _lc)
check("output: no invented fixture name appears either", not any(n.lower() in _lc for n in INVENTED))

# ================================================================================== 8. Part 3: the job (load)
import datetime as _dt  # noqa: E402
import hashlib  # noqa: E402
import platform  # noqa: E402
import subprocess  # noqa: E402

import e2e_db  # noqa: E402
import source_job as sj  # noqa: E402
import source_match as sm  # noqa: E402

# Invented names for the job fixture (none appears in a tracked file). JOB_PLANTED is the numbers-differ pairs' name.
JOB_PLANTED = "Brindlecove Barbershop"
MERGE_NAME = "Orrinvale Barbers"
CLIQUE_NAME = "Wrenhollow Ostrevaine Barbers"
CLIQUE_NAME2 = "Wrenhollow Bravontik Barbers"     # 60-89 against CLIQUE_NAME
PLAIN_NAME = "Kestrelmoor Barber Den"
NOLIC_NAME = "Zinnfield Barber Room"
JOB_NAMES = [JOB_PLANTED, MERGE_NAME, CLIQUE_NAME, CLIQUE_NAME2, PLAIN_NAME, NOLIC_NAME,
             "Brindlecove", "Orrinvale", "Wrenhollow", "Kestrelmoor", "Zinnfield"]
ALL_OUT = []


def captured(fn):
    """(result, text, exception) of fn() with Python- and fd-level stdout and stderr captured; the text (plus the
    exception message) is kept in ALL_OUT for the name check at the end."""
    out_py, err_py = io.StringIO(), io.StringIO()
    fo, fe = tempfile.TemporaryFile(mode="w+b"), tempfile.TemporaryFile(mode="w+b")
    sys.stdout.flush()
    sys.stderr.flush()
    saved = (os.dup(1), os.dup(2))
    os.dup2(fo.fileno(), 1)
    os.dup2(fe.fileno(), 2)
    result, exc = None, None
    try:
        with contextlib.redirect_stdout(out_py), contextlib.redirect_stderr(err_py):
            try:
                result = fn()
            except Exception as e:  # reported to the caller
                exc = e
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        os.close(saved[0])
        os.close(saved[1])
    fo.seek(0)
    fe.seek(0)
    text = "\n".join([out_py.getvalue(), err_py.getvalue(), fo.read().decode("utf-8", "replace"),
                      fe.read().decode("utf-8", "replace")])
    fo.close()
    fe.close()
    if exc is not None:
        text += f"\n{type(exc).__name__}: {exc}"
    ALL_OUT.append(text)
    return result, text, exc


def jrow(id_, name, street, phones, websites=None, sources="default"):
    return (id_, {"primary": name}, {"primary": "barber", "hierarchy": ["barber"]}, "barber_shop", None,
            SRC_REC if sources == "default" else sources, phones, websites, None, [], addr(street), "open", 0.9,
            CLT_BOX)


JOB_ROWS = [
    jrow("j-nd1", JOB_PLANTED, "100 Example Ave", ["+17045550501"]),             # case 2 pair: numbers differ, one
    jrow("j-nd2", JOB_PLANTED, "104 Example Ave", ["+17045550501"]),             # phone: not merged, in a set (B11(a))
    jrow("j-bk1", JOB_PLANTED, "100 Sample St", ["+17045550503"], ["https://booksy.com/a-example"]),  # case 7 pair
    jrow("j-bk2", JOB_PLANTED, "104 Sample St", ["+17045550504"], ["https://booksy.com/b-example"]),
    jrow("j-m1", MERGE_NAME, "300 Harbor Rd", ["+17045550511"]),                 # planted merge: (a) and (b)
    jrow("j-m2", MERGE_NAME, "300 Harbor Road", ["+17045550511"]),
    jrow("j-c1", CLIQUE_NAME, "10 Alder Ln", ["+17045550521"]),                  # one location, linked chain: c1-c2 by
    jrow("j-c2", CLIQUE_NAME2, "10 Alder Ln", ["+17045550521"]),                 # phone, c2-c3 by name and address,
    jrow("j-c3", CLIQUE_NAME2, "10 Alder Ln", ["+17045550522"]),                 # c1-c3 nothing: not a clique
    jrow("j-plain", PLAIN_NAME, "500 Dogwood Dr", ["+17045550531"]),
    jrow("j-nolic", NOLIC_NAME, "600 Elm Ct", ["+17045550541"], sources=None),   # no license -> "[]"
    jrow("j-plain", PLAIN_NAME, "500 Dogwood Dr", ["+17045550531"]),             # repeated id -> rejected
    jrow(None, PLAIN_NAME, "700 Fir Pl", ["+17045550551"]),                      # no id -> rejected
]
JOB_KEYS = sorted({"ovt:" + r[0] for r in JOB_ROWS if r[0]})


def write_parquet(name, rows):
    c = offline()
    c.execute(f"CREATE TABLE t ({FX_COLUMNS})")
    c.executemany("INSERT INTO t VALUES (" + ", ".join(["?"] * 14) + ")", rows)
    p = os.path.join(TMP, name).replace("\\", "/")
    c.execute("COPY t TO $p (FORMAT PARQUET)", {"p": p})
    c.close()
    return p


P1 = write_parquet("job1.parquet", JOB_ROWS)
_rows2 = [r if r[0] != "j-plain" else jrow("j-plain", PLAIN_NAME, "500 Dogwood Dr", ["+17045550539"])
          for r in JOB_ROWS]
P2 = write_parquet("job2.parquet", _rows2)
P3 = write_parquet("job_nolicense.parquet", [jrow("j-x1", NOLIC_NAME, "800 Gum St", ["+17045550561"], sources=None),
                                             jrow("j-x2", PLAIN_NAME, "900 Holly St", ["+17045550571"], sources=[])])
D1 = os.path.join(TMP, "job_area")
LATER = "2027-01-20"


def job(argv, data_dir=D1):
    return captured(lambda: sj.main(argv, data_dir=data_dir))


def LOAD(frame, day=RETRIEVED):
    return ["load", "--area", "charlotte_dev", "--release", RELEASE, "--frame", frame, "--retrieved-at", day]


def dbc(data_dir=D1):
    c = e2e_db.connect(os.path.join(data_dir, "e2e.db"))
    _conns.append(c)
    return c


def nrows(c, table):
    return c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


# ---- pass 1
rc, out1, exc = job(LOAD(P1))
check("job load 1: exit 0, no exception", rc == 0 and exc is None)
check("job load 1: counts line (rows read 13, inserted 11, rejected 2)",
      "rows read 13   inserted 11   updated 0   unchanged 0   rejected 2   leads 11" in out1)
check("job load 1: validator-style line (groups 1, numbers differ 2, not a clique 1)",
      "groups 1   same street and ZIP, numbers differ: 2   linked but not a clique: 1" in out1)
check('job load 1: source_license "[]" count 1, evidence failures 0',
      'source_license "[]": 1   evidence failures: 0' in out1)
c1 = dbc()
check("job load 1: 11 leads in the database", nrows(c1, "leads") == 11
      and sorted(r[0] for r in c1.execute("SELECT lead_key FROM leads")) == JOB_KEYS)
_grp = dict(c1.execute("SELECT lead_key, address_group FROM leads").fetchall())
check("dedupe: the planted pair merges (same address_group, the source_match group id)",
      _grp["ovt:j-m1"] == _grp["ovt:j-m2"] == sm.group_id(["ovt:j-m1", "ovt:j-m2"]))
check("dedupe: the numbers-differ pairs and the not-a-clique trio stay ungrouped (address_group NULL)",
      all(_grp[k] is None for k in JOB_KEYS if k not in ("ovt:j-m1", "ovt:j-m2")))
check("dedupe: address_group never enters attrs_json",
      all("address_group" not in json.loads(r[0]) for r in c1.execute("SELECT attrs_json FROM leads")))
_runs1 = e2e_db.runs(c1)
_r = _runs1[0] if _runs1 else {}
_sql_q, _ = so.build_query(area, so.s3_glob(RELEASE))
_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
with open(P1, "rb") as _f:
    _p1_sha = hashlib.sha256(_f.read()).hexdigest()
check("source_runs: one row, kind overture, area and release",
      len(_runs1) == 1 and _r["kind"] == "overture" and _r["area"] == "charlotte_dev" and _r["release"] == RELEASE)
check("source_runs: frame file name and its SHA-256", _r.get("frame_file") == "job1.parquet"
      and _r.get("frame_file_sha256") == _p1_sha)
check("source_runs: query_sha256 of the area's source query", _r.get("query_sha256") == so.query_sha256(_sql_q))
check("source_runs: code_commit is git rev-parse HEAD", bool(_head) and _r.get("code_commit") == _head)
check("source_runs: python and duckdb versions",
      _r.get("python_version") == platform.python_version() and _r.get("duckdb_version") == duckdb.__version__)
check("source_runs: started_at, finished_at and the counts",
      bool(_r.get("started_at")) and bool(_r.get("finished_at"))
      and (_r.get("rows_read"), _r.get("inserted"), _r.get("updated"), _r.get("unchanged"), _r.get("rejected"))
      == (13, 11, 0, 0, 2))
check("source_runs: frame_sha256 of the 11 keys; frame_members hold them",
      _r.get("frame_sha256") == e2e_db.frame_sha256(JOB_KEYS)
      and e2e_db.frame_keys(c1, _r.get("run_id")) == JOB_KEYS)
check("fields: retrieved_at is the given date", {x[0] for x in c1.execute("SELECT retrieved_at FROM lead_fields")}
      == {RETRIEVED})
check("evidence: 0 failures on everything the job stored", e2e_db.evidence_check(c1, quiet=True) == 0)

_rdir = os.path.join(D1, "review")
_nd = os.path.join(_rdir, f"{_r.get('run_id')}_numbers_differ.json")
_nc = os.path.join(_rdir, f"{_r.get('run_id')}_not_clique.json")
_nd_doc = json.load(open(_nd, encoding="utf-8")) if os.path.isfile(_nd) else {}
_nc_doc = json.load(open(_nc, encoding="utf-8")) if os.path.isfile(_nc) else {}
check("review: the numbers-differ file holds both sets (lead_keys only)",
      _nd_doc.get("sets") == [["ovt:j-bk1", "ovt:j-bk2"], ["ovt:j-nd1", "ovt:j-nd2"]])
check("review: the not-a-clique file holds the trio", _nc_doc.get("sets") == [["ovt:j-c1", "ovt:j-c2", "ovt:j-c3"]])
_review_text = "".join(open(p, encoding="utf-8").read().lower() for p in (_nd, _nc) if os.path.isfile(p))
check("review: no invented name in the review files", bool(_review_text)
      and not any(n.lower() in _review_text for n in JOB_NAMES))
check("review: the folder sits under the area data folder", os.path.dirname(_nd) == os.path.join(D1, "review"))

# ---- pass 2: same file, same date
rc, out2, exc = job(LOAD(P1))
check("job load 2: inserted 0, updated 0, unchanged 11",
      rc == 0 and "rows read 13   inserted 0   updated 0   unchanged 11   rejected 2   leads 11" in out2)
_runs2 = e2e_db.runs(c1)
check("job load 2: same lead count, two runs with the same frame_sha256",
      nrows(c1, "leads") == 11 and len(_runs2) == 2 and _runs2[0]["frame_sha256"] == _runs2[1]["frame_sha256"])
check("job load 2: 0 groups on lower(lead_key), overture_id, place_id",
      e2e_db.duplicate_groups(c1) == {"lower_lead_key": 0, "overture_id": 0, "place_id": 0})

# ---- pass 3: same file on a later retrieved_at date
rc, out3, exc = job(LOAD(P1, LATER))
check("job load 3 (later date): inserted 0, updated 0, unchanged 11",
      rc == 0 and "inserted 0   updated 0   unchanged 11" in out3)
check("job load 3: stored retrieved_at unchanged, lead count unchanged",
      {x[0] for x in c1.execute("SELECT retrieved_at FROM lead_fields")} == {RETRIEVED} and nrows(c1, "leads") == 11)

# ---- pass 4: one phone changed
rc, out4, exc = job(LOAD(P2, LATER))
check("job load 4 (changed phone): updated 1, inserted 0, unchanged 10",
      rc == 0 and "inserted 0   updated 1   unchanged 10" in out4)
check("job load 4: the new phone is stored", c1.execute(
    "SELECT value FROM lead_fields WHERE lead_key = 'ovt:j-plain' AND field = 'phone'").fetchone()[0] == "+17045550539")
check("job load 4: four runs, four frames of the same 11 keys",
      len(e2e_db.runs(c1)) == 4 and nrows(c1, "frame_members") == 44 and nrows(c1, "leads") == 11)

# ---- default retrieved_at is today
D5 = os.path.join(TMP, "job_today")
rc, _o, exc = job(["load", "--area", "charlotte_dev", "--release", RELEASE, "--frame", P1], D5)
check("job load: retrieved_at defaults to today's date",
      rc == 0 and {x[0] for x in dbc(D5).execute("SELECT retrieved_at FROM lead_fields")}
      == {_dt.date.today().isoformat()})

# ---- crash mid-load leaves nothing
D2 = os.path.join(TMP, "job_crash")


class Boom(Exception):
    pass


_orig_groups = e2e_db.set_address_groups


def _boom(*a, **k):
    raise Boom("planted failure after the leads were written")


e2e_db.set_address_groups = _boom
try:
    rc, _o, exc = job(LOAD(P1), D2)
finally:
    e2e_db.set_address_groups = _orig_groups
c2 = dbc(D2)
check("crash: the failure propagates", isinstance(exc, Boom))
check("crash: nothing was written (leads, fields, frame, runs all 0; no review files)",
      [nrows(c2, t) for t in ("leads", "lead_fields", "frame_members", "source_runs")] == [0, 0, 0, 0]
      and not os.path.exists(os.path.join(D2, "review")))

# ---- every lead without a license: STOP, nothing written
D3 = os.path.join(TMP, "job_nolicense")
rc, out5, exc = job(LOAD(P3), D3)
c3 = dbc(D3)
check('license STOP: every lead "[]" -> STOP line, non-zero exit', rc not in (0, None) and exc is None
      and "STOP" in out5 and 'source_license "[]"' in out5)
check("license STOP: the load was rolled back (no leads, no run, no review files)",
      nrows(c3, "leads") == 0 and nrows(c3, "source_runs") == 0 and not os.path.exists(os.path.join(D3, "review")))

# ---- refusals and bad input
D4 = os.path.join(TMP, "job_pull")
_pull_calls = []
_orig_pull = so.pull
so.pull = lambda *a, **k: _pull_calls.append((a, k)) or {"ok": False}
try:
    rc_pull, outp, excp = job(["pull", "--area", "charlotte_dev", "--release", RELEASE], D4)
    rc_run, outr, excr = job(["run", "--area", "charlotte_dev", "--release", RELEASE], D4)
finally:
    so.pull = _orig_pull
check("pull: the subcommand refuses without the network flag (STOP, non-zero, pull never called)",
      rc_pull not in (0, None) and "STOP" in outp and _pull_calls == [] and excp is None)
check("run: refuses without the network flag too; no database written",
      rc_run not in (0, None) and "STOP" in outr and _pull_calls == [] and not os.path.exists(D4))
_parser = sj.build_parser()
_subs = next(a for a in _parser._actions if a.__class__.__name__ == "_SubParsersAction").choices
check("cli: pull and run carry an allow_network flag that defaults to False; load has none",
      all(_subs[n].parse_args(["--area", "x", "--release", RELEASE]).allow_network is False for n in ("pull", "run"))
      and not hasattr(_subs["load"].parse_args(["--area", "x", "--release", RELEASE]), "allow_network"))
_flag_hits = []
_FLAG = "allow" + "-network"     # built from two parts so this file holds no string constant with the flag
for _p in glob.glob(os.path.join(HERE, "test_*.py")):
    for _n in ast.walk(ast.parse(open(_p, encoding="utf-8").read())):
        if isinstance(_n, ast.Constant) and isinstance(_n.value, str) and _FLAG in _n.value:
            _flag_hits.append(os.path.basename(_p))
check("cli: no eval/test_*.py holds the network flag string", _flag_hits == [])
_sj_tree = ast.parse(open(os.path.join(SRC, "source_job.py"), encoding="utf-8").read())
check("cli: source_job makes no DuckDB connection of its own (offline_connection or pull only)",
      not any(isinstance(n, ast.Attribute) and n.attr == "connect" and isinstance(n.value, ast.Name)
              and n.value.id == "duckdb" for n in ast.walk(_sj_tree)))
rc, outm, _e = job(LOAD(os.path.join(TMP, "no_such_frame.parquet")), os.path.join(TMP, "job_missing"))
check("load: a missing frame file -> STOP, non-zero", rc not in (0, None) and "STOP" in outm)
rc, outd, _e = job(LOAD(P1, "2026-13-01"), os.path.join(TMP, "job_baddate"))
check("load: a bad --retrieved-at -> STOP, non-zero", rc not in (0, None) and "STOP" in outd)
rc, outa, _e = job(["load", "--area", "no_such_area", "--release", RELEASE, "--frame", P1],
                   os.path.join(TMP, "job_badarea"))
check("load: an unknown area -> STOP, non-zero", rc not in (0, None) and "STOP" in outa)

# ---- the load's B6 runs over the area frame: Overture leads plus every option_c run's gpl: leads
import source_option_c as oc  # noqa: E402

D6 = os.path.join(TMP, "job_union")
rc, _o, exc = job(LOAD(P1), D6)
c6 = dbc(D6)
c6.execute("INSERT INTO option_c_links(place_id, lead_key, how, run_id) VALUES ('fakepid-sj01', 'ovt:j-plain', "
           "'c', 'pre')")                                       # j-plain already holds a Place ID
_oc_site = "https://www.kestrelmoorden.com/"
_oc_page = ('<script type="application/ld+json">' + json.dumps(
    {"@type": "BarberShop", "name": PLAIN_NAME, "telephone": "+17045550539",
     "address": {"@type": "PostalAddress", "streetAddress": "500 Dogwood Drive", "postalCode": "28299"}})
    + "</script>")
_occ, _t, exc_oc = captured(lambda: oc.run_option_c(
    c6, "charlotte_dev", oc.FakeDiscovery([{"place_id": "fakepid-sj02", "website": _oc_site}]),
    oc.FakeFetcher({_oc_site: {"final_url": _oc_site, "text": _oc_page}}), run_id="oc-sj-1", today=RETRIEVED))
_g6 = dict(c6.execute("SELECT lead_key, address_group FROM leads").fetchall())
_pair = sm.group_id(["gpl:fakepid-sj02", "ovt:j-plain"])
check("union load: the option C find (held lead qualifies) is written and grouped with the Overture lead (B6)",
      rc == 0 and exc_oc is None and _occ["ambiguous"] == 1 and _g6.get("gpl:fakepid-sj02") == _pair
      and _g6.get("ovt:j-plain") == _pair)
rc, out6, exc = job(LOAD(P1), D6)
_g6b = dict(c6.execute("SELECT lead_key, address_group FROM leads").fetchall())
check("union load: a later Overture load keeps that group (its B6 covers the gpl: lead) and counts it",
      rc == 0 and _g6b == _g6 and "groups 2   " in out6
      and "inserted 0   updated 0   unchanged 11   rejected 2   leads 11" in out6)
check("union load: the overture run's own frame and frame hash stay the 11 Overture keys",
      e2e_db.runs(c6, kind="overture")[-1]["frame_sha256"] == e2e_db.frame_sha256(JOB_KEYS)
      and e2e_db.union_frame_keys(c6, "charlotte_dev") == sorted(JOB_KEYS + ["gpl:fakepid-sj02"]))

# ---- no names in any captured output
_all = "\n".join(ALL_OUT).lower()
check("output: captured output of every job call above was collected (14 job calls, 1 option C run)",
      len(ALL_OUT) == 15)
check("output: the planted name never appears in captured stdout or stderr of the job",
      JOB_PLANTED.lower() not in _all and "brindlecove" not in _all)
check("output: no invented fixture name appears in any captured job output",
      not any(n.lower() in _all for n in JOB_NAMES + INVENTED))
check("output: no Place ID appears in any captured output", "fakepid" not in _all)

# ---- cleanup ----------------------------------------------------------------------------------------------
for c in _conns:
    try:
        c.close()
    except Exception:
        pass
shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{n_checks} checks")
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
