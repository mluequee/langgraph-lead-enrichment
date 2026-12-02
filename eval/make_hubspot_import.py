"""Turn a Clay owner-finding export into two HubSpot import CSVs.

Usage (PowerShell, from the repo root):
    python eval\\make_hubspot_import.py "$env:USERPROFILE\\Downloads\\Atlanta_Clay_Run.csv"

Writes (outside the repo, because they contain owner names):
    %USERPROFILE%\\Downloads\\hubspot_import\\hubspot_companies.csv  (every row)
    %USERPROFILE%\\Downloads\\hubspot_import\\hubspot_contacts.csv   (named rows only)

Prints counts and column headers only. Never prints owner names.
Owner names are unverified Clay output and are labeled that way in HubSpot.
"""
import csv
import os
import re
import sys
from urllib.parse import urlparse

STATUS_VALUE = "Unverified Clay output"
ROW_ID_PREFIX = "ATL-"
NOT_FOUND_TOKENS = {"", "NOT FOUND", "NONE", "N/A", "NA", "UNKNOWN", "NOT DETERMINED", "NULL"}
HONORIFICS = {"dr", "dr.", "mr", "mr.", "mrs", "mrs.", "ms", "ms.", "miss"}
OWNER_RE = re.compile(r"Owner\s*:\s*(.*?)(?:\s*Source\s*:\s*(\S*)|\s*$)", re.I | re.S)


def find_col(headers, *keywords, exclude=()):
    for h in headers:
        low = h.lower()
        if any(k in low for k in keywords) and not any(x in low for x in exclude):
            return h
    return None


def parse_owner_cell(cell):
    """Return (owner_text, source_url). owner_text '' means not found."""
    if not cell:
        return "", ""
    m = OWNER_RE.search(cell)
    if not m:
        return "", ""
    owner = " ".join(m.group(1).split()).strip().strip('"')
    source = (m.group(2) or "").strip()
    if owner.upper().rstrip(".") in NOT_FOUND_TOKENS or "NOT FOUND" in owner.upper():
        owner = ""
    return owner, source


def split_owner(owner):
    """First listed person only. Returns (first, last, was_multi)."""
    parts = re.split(r"\s+and\s+|\s*&\s*|\s*/\s*|\s*;\s*|,\s+(?=[A-Z][a-z]+\s+[A-Z])", owner)
    multi = len([p for p in parts if p.strip()]) > 1
    tokens = parts[0].split()
    while tokens and tokens[0].lower() in HONORIFICS:
        tokens = tokens[1:]
    if not tokens:
        return "", "", multi
    if len(tokens) == 1:
        return tokens[0], "", multi
    return tokens[0], " ".join(tokens[1:]), multi


def domain_of(url):
    url = (url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    host = urlparse(url).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def split_address(addr):
    """'123 Main St, Atlanta, GA 30303, USA' -> (street, city, state, zip)."""
    parts = [p.strip() for p in (addr or "").split(",") if p.strip()]
    if parts and parts[-1].upper() in {"USA", "US", "UNITED STATES"}:
        parts = parts[:-1]
    street = city = state = zipc = ""
    if parts:
        m = re.match(r"^([A-Za-z]{2})\s*(\d{5}(?:-\d{4})?)?$", parts[-1])
        if m:
            state, zipc = m.group(1).upper(), m.group(2) or ""
            parts = parts[:-1]
    if len(parts) >= 2:
        city = parts[-1]
        street = ", ".join(parts[:-1])
    elif parts:
        street = parts[0]
    return street, city, state, zipc


def main():
    if len(sys.argv) < 2:
        sys.exit("Give the path to the Clay export CSV.")
    src = sys.argv[1]
    out_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.expanduser("~"), "Downloads", "hubspot_import")
    os.makedirs(out_dir, exist_ok=True)

    with open(src, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        rows = list(reader)

    owner_col = None
    for h in headers:
        if any("Owner:" in (r.get(h) or "") for r in rows):
            owner_col = h
            break
    name_col = find_col(headers, "business", "company", "name", exclude=("owner", "first", "last"))
    web_col = find_col(headers, "website", "domain", "url", exclude=("source",))
    addr_col = find_col(headers, "address")
    phone_col = find_col(headers, "phone")

    print("Columns in file:", headers)
    print("Detected -> name:", name_col, "| website:", web_col, "| address:", addr_col,
          "| phone:", phone_col, "| owner cell:", owner_col)
    if not (name_col and owner_col):
        sys.exit("STOP: could not find the business name or the Owner:/Source: column.")

    comp_fields = ["Clay Row ID", "Company name", "Website URL", "Phone Number",
                   "Street Address", "City", "State/Region", "Postal Code"]
    cont_fields = ["First Name", "Last Name", "Clay Row ID", "Company Name",
                   "Owner Source URL", "Owner Name Status"]
    companies, contacts = [], []
    c = dict(named=0, not_found=0, multi=0, single_word=0, with_source=0,
             blank_domain=0, no_city=0)
    domains = []

    for i, r in enumerate(rows, 1):
        rid = f"{ROW_ID_PREFIX}{i:02d}"
        name = (r.get(name_col) or "").strip()
        web = (r.get(web_col) or "").strip() if web_col else ""
        street, city, state, zipc = split_address(r.get(addr_col) if addr_col else "")
        dom = domain_of(web)
        if dom:
            domains.append(dom)
        else:
            c["blank_domain"] += 1
        if not city:
            c["no_city"] += 1
        companies.append({
            "Clay Row ID": rid, "Company name": name, "Website URL": web,
            "Phone Number": (r.get(phone_col) or "").strip() if phone_col else "",
            "Street Address": street, "City": city, "State/Region": state, "Postal Code": zipc,
        })
        owner, source = parse_owner_cell(r.get(owner_col))
        if not owner:
            c["not_found"] += 1
            continue
        first, last, multi = split_owner(owner)
        if not first:
            c["not_found"] += 1
            continue
        c["named"] += 1
        c["multi"] += multi
        c["single_word"] += (last == "")
        c["with_source"] += bool(source)
        contacts.append({
            "First Name": first, "Last Name": last, "Clay Row ID": rid, "Company Name": name,
            "Owner Source URL": source, "Owner Name Status": STATUS_VALUE,
        })

    for fname, fields, data in (("hubspot_companies.csv", comp_fields, companies),
                                ("hubspot_contacts.csv", cont_fields, contacts)):
        with open(os.path.join(out_dir, fname), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(data)

    dup_domain_rows = len(domains) - len(set(domains))
    print("---- counts (no names) ----")
    print("rows in export:            ", len(rows))
    print("companies written:         ", len(companies))
    print("contacts written (named):  ", c["named"])
    print("skipped NOT FOUND/blank:   ", c["not_found"])
    print("named with source URL:     ", c["with_source"])
    print("named, first-listed only (multi-owner cell):", c["multi"])
    print("named, one-word name (no last name):", c["single_word"])
    print("rows with blank website:   ", c["blank_domain"])
    print("distinct domains:          ", len(set(domains)))
    print("rows sharing a domain with an earlier row:", dup_domain_rows)
    print("rows with no city parsed:  ", c["no_city"])
    print("output folder:", out_dir)


if __name__ == "__main__":
    main()
