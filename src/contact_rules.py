"""The contact rules (protocol Appendix D, D4 to D8 and D13). No request, no model: the mail-server lookup and the verifier are
passed in.

decide(finds, own, owner, mail) takes every address found for one lead and gives each one status:
  dropped    bad_syntax, placeholder, designer_or_platform, no_mail_server                            (D4(a))
  held       other_domain, lookup_failed: for review, not delivered                                   (D4(b))
  delivered  at most one per lead                                                                     (D5)
  alternate  passed the same checks but was not chosen; stored, not scored                            (D5)
  withheld   by verify_delivery: the verifier called it invalid or disposable                         (D7)
             claimed: its owner asked for their data not to be processed (HTTP 451)                   (D13)
The checks run in that order. An address is compared in lower case and trimmed (section 6), so one address found in several
places is one candidate with all its finds.

Readings of Appendix D made here, where its text leaves room:
- Own domain: the root domain of the website on file, when C1 calls it a site of its own. With no such website only a
  webmail address can be delivered.
- A lookup that fails is reported only when the domain itself is fine; another domain is held for that reason first.
- Conflict: the delivered address is not one that both sources give. An address held for review or withheld still counts as
  given; a dropped one does not.
- Owner name in the address: a whole word of the part before the @ equals the owner's first, last or goes-by name, or that
  part has one of the usual joined forms (first+last, initial+last, last+initial, first+initial). The domain is not looked
  at. "Beside it on the page": the full name within BESIDE_CHARS characters on the same line, or on the line right before
  or after.
- Opted out (D13): an address known to be claimed from an earlier check is withheld wherever it turns up again, also as an
  alternate, held for review or dropped, and also in a run that asks no verifier (withhold_claimed).
- Notice: a sentence that forbids sharing, collecting or copying the page's own addresses, putting them on a list or using
  them for marketing. A promise about the visitor's address ("we never share your email") is not a notice, and neither is
  ordinary text that happens to speak of e-mail and of giving or sharing something. When a sentence does not say whose
  addresses it means, it counts as a notice: the rule can only withhold "email-ready", never grant it.

The lists come from general knowledge and were not taken from the shops of any sample. A platform or designer on no list is
still held for review by the domain check, unless it writes from a webmail address: that one cannot be recognized.
"""
import datetime as _dt
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import page_fetch
import source_match

SITE, OVERTURE = "site", "overture"
BESIDE_CHARS = 100
CHECK_DAYS = 30                                  # D8

# ------------------------------------------------------------------------------------------------ the committed lists

# D4(b) and D7: mailbox providers, internet providers' mailboxes included. Matched by root domain.
WEBMAIL_DOMAINS: frozenset[str] = frozenset("""
gmail.com googlemail.com
yahoo.com ymail.com rocketmail.com yahoo.ca yahoo.co.uk
outlook.com hotmail.com live.com msn.com hotmail.co.uk
icloud.com me.com mac.com
aol.com aim.com netscape.net
proton.me protonmail.com pm.me tutanota.com tuta.com hushmail.com fastmail.com fastmail.fm hey.com
zoho.com zohomail.com gmx.com gmx.us gmx.net mail.com email.com usa.com inbox.com yandex.com
comcast.net att.net sbcglobal.net bellsouth.net verizon.net charter.net spectrum.net rr.com roadrunner.com cox.net
earthlink.net mindspring.com windstream.net centurylink.net embarqmail.com frontier.com frontiernet.net optonline.net
suddenlink.net mediacombb.net wowway.com tds.net juno.com netzero.net q.com
""".split())

# D4(a): domains that only stand in for a real one in templates and form fields.
PLACEHOLDER_DOMAINS: frozenset[str] = frozenset("""
example.com example.org example.net domain.com domainname.com mydomain.com yourdomain.com somedomain.com
site.com mysite.com yoursite.com sitename.com website.com mywebsite.com yourwebsite.com
company.com mycompany.com yourcompany.com companyname.com business.com yourbusiness.com businessname.com
yourshop.com yourstore.com yourname.com youremail.com emailaddress.com sample.com test.com
""".split())
# The part before the @, without dots, hyphens and underscores: at any domain.
PLACEHOLDER_NAMES: frozenset[str] = frozenset("""
yourname youremail yourmail youremailaddress youraddress yourusername yourcompany yourbusiness
johndoe janedoe firstnamelastname firstlast emailaddress exampleemail username
""".split())
# The same, but only at a webmail provider: at a shop's own domain these can be real.
PLACEHOLDER_NAMES_WEBMAIL: frozenset[str] = frozenset("email myemail name myname you user example sample test someone".split())

# D4(a): website builders, hosts, theme makers, web agencies and the error trackers built into their pages.
DESIGNER_DOMAINS: frozenset[str] = frozenset("""
wixpress.com editorx.com webflow.com webflow.io duda.co jimdo.com jimdosite.com strikingly.com webnode.com site123.com
godaddy.com secureserver.net websitebuilder.com web.com networksolutions.com homestead.com vistaprint.com carrd.co
bluehost.com hostgator.com siteground.com dreamhost.com namecheap.com ionos.com hostinger.com wpengine.com kinsta.com
wordpress.org automattic.com elementor.com elegantthemes.com themeforest.net envato.com templatemonster.com colorlib.com
shopify.com myshopify.com bigcommerce.com
thryv.com hibu.com scorpion.co reachlocal.com localiq.com
sentry.io
""".split())

# D4(a): platforms beyond the two committed lists of sites C1 does not read, which count here as well.
PLATFORM_DOMAINS: frozenset[str] = frozenset("""
square.com gettimely.com phorest.com appointy.com picktime.com bookedin.com treatwell.com nearcut.com waitwhile.com
paypal.com stripe.com cash.app venmo.com
mailchimp.com constantcontact.com klaviyo.com sendgrid.net
meta.com facebookmail.com whatsapp.com messenger.com apple.com microsoft.com cloudflare.com
eventbrite.com trustpilot.com angi.com thumbtack.com birdeye.com podium.com yext.com alignable.com
manta.com superpages.com whitepages.com chamberofcommerce.com hotfrog.com
""".split())
NO_SHOP_DOMAINS = DESIGNER_DOMAINS | PLATFORM_DOMAINS | source_match.SHARED_PLATFORMS | page_fetch.NOT_READ_DOMAINS


# ------------------------------------------------------------------------------------------------------------- types

@dataclass(frozen=True)
class Find:
    """One address in one place."""
    address: str                                 # as published
    source: str                                  # SITE | OVERTURE
    place: str                                   # "text" | "mailto" | "structured" | "field"
    url: str
    retrieved_at: str
    source_text: str
    beside: bool = False                         # D6: the owner's name stands beside it
    notice: bool = False                         # D8: this page carries a notice


@dataclass(frozen=True)
class Candidate:
    address: str                                 # lower case, trimmed
    finds: tuple[Find, ...]
    tag: str                                     # "owner" | "shop"
    status: str                                  # "delivered" | "alternate" | "withheld" | "held" | "dropped"
    reason: str                                  # "" unless withheld, held or dropped
    check: dict | None = None                    # D7: hunter_verify's record, when it was asked

    @property
    def sources(self) -> tuple[str, ...]:
        return tuple(s for s in (SITE, OVERTURE) if any(f.source == s for f in self.finds))

    @property
    def source(self) -> str:
        return self.sources[0]

    @property
    def evidence(self) -> Find:
        """The find to show for it: the site before Overture, and the page's own words before an excerpt that the code
        put together."""
        return min(self.finds, key=lambda f: (f.source != SITE, f.place != "text", f.place != "mailto"))


@dataclass(frozen=True)
class Decision:
    candidates: tuple[Candidate, ...]            # the delivered one, the alternates in delivery order, then the rest
    conflict: bool

    @property
    def delivered(self) -> Candidate | None:
        return next((c for c in self.candidates if c.status == "delivered"), None)


# ------------------------------------------------------------------------------------------------------ D4, the checks

_LOCAL_RE = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_LABEL_RE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")
_RUN_ON = frozenset({"com", "net", "org"})       # "shop.com.Call": the next word of the page stuck to the address


def _split(address):
    local, _, domain = address.strip().rpartition("@")
    return local, domain.lower()


def syntax_ok(address: str) -> bool:
    """Plain ASCII addresses only. The domain needs a real public ending."""
    local, domain = _split(address)
    root = source_match.registered_domain(domain) if domain.isascii() else None
    return (root is not None and len(local) <= 64 and len(domain) <= 253 and _LOCAL_RE.fullmatch(local) is not None
            and all(len(x) <= 63 and _LABEL_RE.fullmatch(x) for x in domain.split("."))
            and root.split(".")[0] not in _RUN_ON)


def is_webmail(address: str) -> bool:
    """D7's fixed list."""
    return source_match.registered_domain(_split(address)[1]) in WEBMAIL_DOMAINS


def _is_placeholder(address):
    local, domain = _split(address)
    name = re.sub(r"[._-]", "", local.lower())
    return (source_match.registered_domain(domain) in PLACEHOLDER_DOMAINS or name in PLACEHOLDER_NAMES
            or (name in PLACEHOLDER_NAMES_WEBMAIL and is_webmail(address)))


def own_domain(website: str | None) -> str | None:
    """The root domain of the shop's own website, or None when it has none (a platform or website builder page)."""
    domain = source_match.registered_domain(website) if page_fetch.is_own_site(website) else None
    return None if domain in NO_SHOP_DOMAINS else domain


def _check(address, own, mail):
    """(status, reason) by D4, in its order."""
    if not syntax_ok(address):
        return "dropped", "bad_syntax"
    if _is_placeholder(address):
        return "dropped", "placeholder"
    domain = _split(address)[1]
    root = source_match.registered_domain(domain)
    if root in NO_SHOP_DOMAINS:
        return "dropped", "designer_or_platform"
    answer = mail(domain)
    if answer not in ("yes", "no", "failed"):
        raise ValueError("unknown mail-server answer")
    if answer == "no":
        return "dropped", "no_mail_server"
    if root != own and root not in WEBMAIL_DOMAINS:
        return "held", "other_domain"
    if answer == "failed":
        return "held", "lookup_failed"
    return "deliverable", ""


# --------------------------------------------------------------------------------------------------------- D6, the tag

_WORD_RE = re.compile(r"[^\W\d_]+(?:['\u2019`][^\W\d_]+)*")
_NOT_A_NAME = frozenset({"jr", "sr", "ii", "iii", "iv"})


def _words(text):
    """Lower-case words without accents and apostrophes. A hyphen separates words."""
    out = []
    for m in _WORD_RE.finditer(text or ""):
        folded = unicodedata.normalize("NFKD", m.group()).encode("ascii", "ignore").decode().lower()
        out.append((re.sub(r"[^a-z]", "", folded), m.start(), m.end()))
    return out


def _names(owner):
    """(first and goes-by words, last-name words)."""
    owner = owner or {}

    def part(key, skip=frozenset()):
        return {w for w, _, _ in _words(owner.get(key)) if len(w) > 1 and w not in _NOT_A_NAME | skip}
    return part("first") | part("goes_by", source_match.GENERIC_WORDS), part("last")


def _name_in_address(address, owner):
    firsts, lasts = _names(owner)
    local = _split(address)[0].lower()
    words = {w.strip("0123456789") for w in re.split(r"[^a-z0-9]+", local)}
    if words & (firsts | lasts):
        return True
    joined = re.sub(r"[^a-z]", "", local)
    for f in firsts:
        for l in lasts:
            if len(f) > 2 and len(l) > 2 and (f + l in joined or l + f in joined
                                              or {joined, *words} & {f[0] + l, l + f[0], f + l[0]}):
                return True
    return False


def beside_owner(text: str, at: int, length: int, owner) -> bool:
    """D6: the owner's name stands beside text[at:at + length]. With a first and a last name held, both must stand there
    together, at most one word apart; a name with one part is looked for as that word."""
    firsts, lasts = _names(owner)
    if not firsts | lasts:
        return False
    end = at + length
    start = text.rfind("\n", 0, max(text.rfind("\n", 0, at), 0)) + 1         # the start of the line before
    line_end = text.find("\n", end)
    stop = text.find("\n", line_end + 1) if line_end >= 0 else -1              # the end of the line after
    stop = len(text) if stop < 0 else stop
    for a, b in ((start, at), (end, stop)):
        words = [w for w, s, e in _words(text[a:b]) if a + s >= at - BESIDE_CHARS and a + e <= end + BESIDE_CHARS]
        for i, w in enumerate(words):
            near = set(words[i + 1:i + 3])
            if (w in firsts and near & lasts) or (w in lasts and near & firsts) if firsts and lasts else w in firsts | lasts:
                return True
    return False


# ------------------------------------------------------------------------------------------------------ D8, the notice

# A sentence. A line that goes on in lower case, and "They may not ...", belong to what stands before them.
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?!(?:they|these|those|it)\s+(?:may|must|can|cannot|should|are|is|will)\b)|\n+(?![a-z])",
                          re.IGNORECASE)
_ADDRESS = r"(?:e-?mail(?:\s+address(?:es)?)?|e-?mails|address(?:es)?)"
# The page's addresses, as a thing: never the bare word "email", which is usually a verb or a way to write.
_OBJECT = (r"(?:e-?mail\s+address(?:es)?|addresses|e-?mails|(?:e-?mail|address)\s+list|contact\s+(?:details|info|information)|"
           r"(?:our|this|these|the|that|any)\s+(?:\w+\s+)?(?:e-?mail|address))\b")
_ACTION = (r"\b(?:shar(?:e|ing)|sell(?:ing)?|resell(?:ing)?|rent(?:ing)?|giv(?:e|ing)|transfer(?:ring)?|trad(?:e|ing)|"
           r"disclos(?:e|ing)|(?:re)?distribut(?:e|ing|ion)|collect(?:ing|ion)?|harvest(?:ing)?|scrap(?:e|ing)|gather(?:ing)?|"
           r"copy(?:ing)?|extract(?:ing|ion)?)\b")
_DONE = (r"\b(?:shared|sharing|sold|resold|sale|rented|transferred|traded|disclosed|(?:re)?distributed|distribution|collected|"
         r"collection|harvested|harvesting|scraped|scraping|gathered|copied|copying|extracted|(?:given|passed)\s+(?:to|on|out|away))\b")
# Up to six words between the action and the address, none of which starts another thought ("share it by email").
_GAP = (r"(?:\s+(?:with|to)\s+(?:anyone|others|(?:any\s+)?(?:third|other)\s+part(?:y|ies)))?"
        r"(?:[\s,/]+(?!(?:by|via|through|to|at|from|in|on|with|using|over|for|so|but|please|use|send|check|see|we|you|us)\b)"
        r"[\w'\u2019-]+){0,6}?[\s,/]+")
_MARKETING = r"\b(?:market|solicit|advertis|spam|unsolicited|bulk|commercial)"
_LIST = r"\b(?:lists?|databases?|newsletters?)\b"
_FORBIDS_RE = re.compile(
    r"\b(?:not|never|no\s+one|nobody|no\s+person|cannot|prohibit\w*|forbid\w*|illegal|unlawful|unauthori[sz]ed|refrain)\b|n['\u2019]t\b|"
    r"\bno\s+(?:sharing|selling|collect(?:ing|ion)|harvesting|scraping|copying|distribution)\b|"
    r"\b(?:without|only\s+with)\s+(?:\w+\s+){0,4}(?:permission|consent)\b", re.IGNORECASE)
_NEAR = r".{0,200}?"                            # a page can be hostile: no pattern may look further than this
_NOTICE_RE = re.compile("|".join((
    _ACTION + _GAP + _OBJECT,                                               # "do not collect the addresses shown here"
    _OBJECT + _NEAR + _DONE,                                                # "our addresses may not be shared"
    _ACTION + _NEAR + r"\bincluding\b" + _NEAR + _OBJECT,                               # "copy information, including addresses"
    r"\b(?:add|put)\b" + _GAP + r"(?:us\b|" + _OBJECT + r")" + _NEAR + _LIST,     # "do not add our address to a list"
    _OBJECT + _NEAR + r"\b(?:added|put)\b" + _NEAR + _LIST,
    _OBJECT + _NEAR + r"\bused\b" + _NEAR + _MARKETING, r"\buse" + _GAP + _OBJECT + _NEAR + _MARKETING)), re.IGNORECASE | re.DOTALL)
_OBJECT_RE = re.compile(_OBJECT, re.IGNORECASE)
# What is taken out of a sentence before it is read, so that it cannot make a notice.
_NOT_THE_PAGES = tuple((re.compile(p, re.IGNORECASE), r) for p, r in (
    # the visitor's address, alone or in a row: "your name, email address or phone number"
    (r"\b(?:your|(?:customer|client|guest|visitor|user|member|subscriber)(?:['\u2019]?s['\u2019]?)?)"
     r"(?:[\s,/&]+(?!(?:our|the|this|these|any|to|on|from|shown)\b)[\w-]+){0,6}?[\s,/&]+" + _ADDRESS + r"\b", " "),
    (r"\b(?:do\s+not|don['\u2019]t|never)\s+(?:hesitate|forget|worry|wait|be\s+(?:shy|afraid))\b", " "),
    # "we do not collect addresses" speaks of the visitors
    (r"\b(we\s+(?:do\s+not|don['\u2019]t|never|will\s+not|won['\u2019]t))\s+(?:collect|gather|store)\b", r"\1"),
    # "without an email address" asks for one
    (r"\b(?:without|need|have|leave|enter|provide|requires?|include)\s+(?:an?|another)\s+(?:\w+\s+)?" + _ADDRESS + r"\b", " ")))
_CONDITION_RE = re.compile(r"\b(?:if|when|because|since)\b[^,.;]*", re.IGNORECASE)


def _is_notice(sentence):
    for pattern, instead in _NOT_THE_PAGES:
        sentence = pattern.sub(instead, sentence)
    # "If you can't call, ...": what a condition denies is not forbidden, unless it is about the addresses themselves
    sentence = _CONDITION_RE.sub(lambda m: m.group() if _OBJECT_RE.search(m.group()) else " ", sentence)
    return bool(_FORBIDS_RE.search(sentence) and _NOTICE_RE.search(sentence))


def has_notice(text: str) -> bool:
    """D8: the page says that its own addresses may not be shared or collected."""
    return any(_is_notice(s) for s in _SENTENCE_RE.split(text or ""))


# ------------------------------------------------------------------------------------------------------ D5, the choice

def decide(finds: Sequence[Find], own: str | None, owner: dict | None, mail: Callable[[str], str]) -> Decision:
    """finds: in reading order, page by page, and Overture's in the record's order. own: own_domain(website on file).
    owner: {"first", "last", "goes_by"} as the lead holds it, or None. mail: domain -> "yes" | "no" | "failed"."""
    groups: dict[str, list[Find]] = {}
    for f in finds:
        groups.setdefault(f.address.strip().lower(), []).append(f)
    checked = []
    for address, fs in groups.items():
        tag = "owner" if any(f.beside for f in fs) or _name_in_address(address, owner) else "shop"
        checked.append(Candidate(address, tuple(fs), tag, *_check(address, own, mail)))

    def rank(c):
        in_site = 0
        if c.source == SITE and c.tag != "owner":
            in_site = 1 if source_match.registered_domain(_split(c.address)[1]) == own else 2
        return 0 if c.source == SITE else 1, in_site     # equal ranks keep the reading order
    good = sorted((c for c in checked if c.status == "deliverable"), key=rank)
    chosen = [Candidate(c.address, c.finds, c.tag, "alternate" if i else "delivered", "") for i, c in enumerate(good)]
    candidates = tuple(chosen + [c for c in checked if c.status != "deliverable"])

    return Decision(candidates, _conflict(candidates))


def _conflict(candidates):
    given = [c for c in candidates if c.status != "dropped"]
    site, overture = ({c.address for c in given if s in c.sources} for s in (SITE, OVERTURE))
    agreed = {c.address for c in candidates if c.status == "delivered"} or site
    conflict = bool(site and overture) and not agreed & site & overture
    return conflict


# ------------------------------------------------------------------------------------------------ D7, the verifier's answer

def verifier_result(address: str, check: dict) -> str:
    """The D7 table: "passes", "does_not_pass" (delivered in both cases) or "withheld". check: hunter_verify's record."""
    if check["outcome"] == "claimed":                    # D13
        return "withheld"
    status = check["status"] if check["outcome"] == "answered" else None
    if status in ("invalid", "disposable"):
        return "withheld"
    if status == "webmail" or check["webmail"] is True or is_webmail(address):
        passes = status in ("valid", "webmail") and check["smtp_check"] is True and check["block"] is False
    else:
        passes = status == "valid"
    return "passes" if passes else "does_not_pass"


def withhold_claimed(d: Decision, claimed: Callable[[str], dict | None]) -> Decision:
    """D13: every address known to be opted out is withheld before anything is asked; the next in delivery order takes its
    place. claimed: address -> hunter_verify's record of that answer, or None."""
    known = {c.address: check for c in d.candidates if (check := claimed(c.address))}
    if not known:
        return d
    rest = [c for c in d.candidates if c.address not in known]
    good = [replace(c, status="alternate" if i else "delivered")
            for i, c in enumerate(c for c in rest if c.status in ("delivered", "alternate"))]
    candidates = (*good, *(replace(c, status="withheld", reason="claimed", check=known[c.address])
                           for c in d.candidates if c.address in known),
                  *(c for c in rest if c.status not in ("delivered", "alternate")))
    return Decision(candidates, _conflict(candidates))


def verify_delivery(d: Decision, verify: Callable[[str], dict]) -> Decision:
    """D7: the address that would be delivered is checked. A withheld one is not delivered; the next in delivery order then
    would be, and is checked in its turn. An alternate is never checked."""
    good = [c for c in d.candidates if c.status in ("delivered", "alternate")]
    withheld = []
    for i, c in enumerate(good):
        check = verify(c.address)
        if verifier_result(c.address, check) != "withheld":
            good = [replace(c, status="delivered", check=check), *good[i + 1:]]
            break
        withheld.append(replace(c, status="withheld", reason=check["status"] or check["outcome"], check=check))
    else:
        good = []
    candidates = (*good, *withheld, *(c for c in d.candidates if c.status in ("withheld", "held", "dropped")))
    return Decision(candidates, _conflict(candidates))


def ready_blockers(d: Decision, today: _dt.date | None = None, evidence_ok: bool = True) -> list[str]:
    """D8: what keeps the delivered address from being email-ready on this day; empty means it is. A check counts for
    CHECK_DAYS days from the day Hunter made it: Hunter may answer with a check of its own that is up to a month old."""
    c = d.delivered
    if c is None:
        return ["nothing_delivered"]
    out = ["conflict"] if d.conflict else []
    if any(f.notice for f in c.finds):
        out.append("notice")
    if not evidence_ok:
        out.append("evidence")
    if c.check is None:
        return out + ["not_verified"]
    if verifier_result(c.address, c.check) != "passes":
        return out + ["not_passed"]
    day = min(x for x in (c.check["checked_on"], c.check["verified_on"]) if x)
    if ((today or _dt.date.today()) - _dt.date.fromisoformat(day)).days > CHECK_DAYS:
        out.append("check_too_old")
    return out
