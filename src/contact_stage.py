"""Phase 4 contact stage (protocol eval/E2E_PROTOCOL.md, Appendix D): the addresses a shop publishes on its own website and
the email field of its Overture record are checked, tagged, and at most one is chosen. This module ties page_fetch,
mail_lookup and contact_rules together and shapes what is stored (D3). It holds no rule of its own.

LiveContactRunner is what the graph's contact node calls. For one lead: read the site (C1), keep the pages that show this
shop (C2), collect their addresses, add Overture's, decide. No model and no paid call; the only requests are the shop's own
pages and one mail-server question per domain. The verifier (D7) is not part of it yet, so no address is email-ready.

Stored, in graph_results.contact_json and the run's checkpoint only (git-ignored files):
  delivered          the delivered address or None
  conflict           D5
  not_ready          contact_rules.ready_blockers: what keeps the lead from being email-ready
  candidates         address, status, reason, tag, source, sources, webmail, finds; the delivered one first. finds: published,
                     source, place, url, retrieved_at, source_text, and beside and notice for a page, release and license for
                     Overture. The first find is the one to show.
  site, reads        as in the qualify result: the pages asked for, never their text
  hidden_emails      D4: addresses hidden from automated readers, on this shop's pages
  other_shop_emails  addresses on pages that do not show this shop; not used

Limits
- For a mail link and for structured data the stored excerpt is written by the code (address and link text, or the fields
  put together). There the field evidence check (section 6) rests on the page reader's own check that the address is in the
  page source. For an address in the page's text the excerpt is the page's own words.
- With qualify live too, the site is read twice: qualify stores no page (C12), so there is nothing to hand over.
- A read that hangs cannot be cancelled and runs into the node's timeout.
No exception of this module holds an address or page text.
"""
import asyncio
import datetime as _dt
import json

import contact_rules
import evidence
import mail_lookup
import page_fetch
import qualify_rules
import qualify_stage
from contact_rules import OVERTURE, SITE, Find


class ContactStageError(Exception):
    """The stage failed. The message is the error's type only."""


def owner_name(state) -> dict | None:
    """The owner name the lead holds (D6), blanks as None."""
    o = state.get("owner") or {}
    name = {k: evidence.none_if_empty(o.get(k)) for k in ("first", "last", "goes_by")}
    return name if any(name.values()) else None


def site_finds(site, lead, owner) -> tuple[list[Find], int]:
    """(the addresses on this shop's pages in reading order, how many stand on pages that do not show the shop)."""
    finds, other = [], 0
    for page in site.pages:
        emails = page_fetch.page_emails(page)
        if not emails:
            continue
        if not qualify_rules.page_matches_lead(page, lead):
            other += len(emails)
            continue
        text = page.page.visible
        notice = contact_rules.has_notice(text)
        for e in emails:                                 # `at` of a mail link is where its link text starts
            beside = e.at is not None and contact_rules.beside_owner(
                text, e.at, len(e.address) if e.place == "text" else 0, owner)
            finds.append(Find(e.address, SITE, e.place, page.final_url or page.url, page.retrieved_at, e.source_text,
                              beside, notice))
    return finds, other


def overture_finds(state) -> list[Find]:
    """Every address of the lead's Overture record, in the record's order. The stored field holds the first one; its source
    text is the record's whole list."""
    f = state.get("email") or {}
    if f.get("source") != "overture" or not f.get("value"):
        return []
    return [Find(a, OVERTURE, "field", f["source_url"], f["retrieved_at"], f["source_text"])
            for a in json.loads(f["source_text"]) if isinstance(a, str) and a.strip()]


def _find_record(f, state):
    out = {"published": f.address, "source": f.source, "place": f.place, "url": f.url, "retrieved_at": f.retrieved_at,
           "source_text": f.source_text}
    if f.source == OVERTURE:
        return {**out, "release": state["overture_release"], "license": state["source_license"]}
    return {**out, "beside": f.beside, "notice": f.notice}


def to_result(d, site, lead, state, other) -> dict:
    ours = [p for p in site.pages if qualify_rules.was_read(p) and qualify_rules.page_matches_lead(p, lead)]
    return {"delivered": d.delivered.address if d.delivered else None, "conflict": d.conflict,
            "not_ready": contact_rules.ready_blockers(d),
            "candidates": [{"address": c.address, "status": c.status, "reason": c.reason, "tag": c.tag, "source": c.source,
                            "sources": list(c.sources), "webmail": contact_rules.is_webmail(c.address),
                            "finds": [_find_record(f, state)
                                      for f in (c.evidence, *(x for x in c.finds if x is not c.evidence))]}
                           for c in d.candidates],
            "site": site.site, "reads": [qualify_stage._page_record(p, lead) for p in site.pages],
            "hidden_emails": sum(p.page.hidden_emails for p in ours), "other_shop_emails": other}


class StubContactRunner:
    """The default: no request, nothing decided."""
    mode = "stub"
    is_stub = True

    async def __call__(self, state):
        return None


class LiveContactRunner:
    """Reads the lead's website and asks for the mail servers of the domains found. Costs nothing."""
    mode = "live"
    is_stub = False

    def __init__(self, transport=None, today: _dt.date | None = None, resolve=None, make_mail=mail_lookup.MailLookup):
        self.transport, self.resolve = transport or page_fetch.http_get, resolve
        self.today, self.make_mail = today, make_mail

    async def __call__(self, state) -> dict:
        try:
            return await qualify_stage._in_thread(self._run, state)
        except Exception as e:
            raise ContactStageError(type(e).__name__) from None

    def _run(self, state):
        website, lead, owner = qualify_stage._value(state, "website"), qualify_stage.lead_facts(state), owner_name(state)
        site = page_fetch.read_site(website, (self.today or _dt.date.today()).isoformat(), self.transport,
                                    resolve=self.resolve)
        finds, other = site_finds(site, lead, owner)
        d = contact_rules.decide(finds + overture_finds(state), contact_rules.own_domain(website), owner, self.make_mail())
        return to_result(d, site, lead, state, other)
