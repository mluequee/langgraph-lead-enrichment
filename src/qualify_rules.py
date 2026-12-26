"""Phase 3 pure rules for qualify (protocol eval/E2E_PROTOCOL.md, Appendix C, clauses C2 to C9, and C19 to C20).

decide(lead, site, claims, read_date) turns the pages page_fetch read and the claims the model returned into one
decision. No I/O, no network, no clock: the read date is passed in. The model only says what a quote is about; every
claim is checked here against the page (check_claim), and the four tests and the decision follow from the checked claims.
Nothing here prints or logs, and no error or note is built from a name, a URL or page text.

Rulings made after Appendix C was committed, each behind one name (they go into a dated amendment before the dev run):
   1  name_evidence      C2 name evidence is the title, site name, structured-data names and headings, never the text.
   2  page_phones        C2 phone match may use tel: link numbers. They are never a quote and never reach the evidence.
   3  ABSENCE_IGNORES    C5: a linked page that is "not permitted" does not block the pass by absence.
   4  was_read           A page cut to nothing by the character limit was not read. It is not a failed read either.
   5  post_date          C6: a quote with several dates counts only when every date gives the same result.
   6  RENTING_WORDS      C4(a).
   7  ACCEPTED_STATUS    C7: status and person come from the model; the word rules still apply to the quote.
   8  NEGATION_WORDS     C3 to C6: a phrase right after a negation does not count, for a pass or a fail. Only the words
                         of NEGATION_FILLERS may stand between. Drop reason "negated".
   9  (the word lists)   womens, styles, coloring, rented, rentals, leased, "home based"; MOVED_ADVERBS before "moved".
  10  SENTENCE_END_RE    C3(a): the women's word and the styling word stand in one sentence and on one line.
  11  NOT_WOMENS_COLOR   C3(a): a color word (COLOR_WORDS) right after one of these does not count.
  12  _in_name           C3(a), C5: a styling word, or "barbers", that is part of the business name does not count.
  13  NAME_TITLES        C3: "barber" right after Mr, Mrs, Ms or Dr is a surname.
  14  UNIT_NUMBER_RE     C4(a): suite, studio or room with a number is a unit number. RENTED_SEAT: a renting word right
                         beside booth or chair does not count. The two words need not share a sentence.
  15  HOME_TOWN_AFTER    C4(b): "our home" town, city or of. NOT_A_BOOTH: C5(d) "photo booth".
  16  STILL_OPEN_AFTER   C6: "no longer open" on, late, until, before, after or a weekday. NOT_THE_SHOP: "we moved" our
                         booking, website or phone. A MOVED claim with a person is dropped (drop reason "person").
  17  RANKING_BEFORE     C5(b): a count right after one of these leaves test 3 undecided, never a fail.
  18  _is_name_evidence  C2: a shown string of generic words only counts only when it equals the lead's name.
  19  _other_page_lists_locations   C5: a read page that fails C2 and shows 3 or more addresses leaves test 3 undecided.
  20  _other_location_effect   C6: a MOVED or CLOSED claim with status other_location, when the quote holds the listed
                         address. FAIL when that address is clearly the one closed or left: the only street address in the
                         sentence and before the closing or moving words, or named as the place moved from. Dropped when
                         the shop moved to it. Else UNDECIDED. An address is not clearly the closed one when any other
                         word than the rest of the address and SAME_SHOP_WORDS stands between it and the closing or
                         moving words, or when a word before it says it is open or only near (NOT_THE_CLOSED).
                         Without the listed address, or with a person, the claim is dropped.

Rulings 8, 11 to 17 and 20 look at the page around the match (_Quoted), so cutting the quote cannot hide the words beside it.
"Right after" and "right beside" mean spaces only between the words, on the same line.

Limit of C19, recorded and not tuned around: an announced closing that has not happened yet (a CLOSED claim with status
future) is dropped for its status. C19(a) step 5 looks at claims dropped for wording or person only, so such a lead can still
get open_not_proven.

Word rules are applied as written: whole words, and no plural or spelling variant that a list does not hold.
eval/test_qualify_rules.py lists the answers that still look wrong.
"""
import datetime as _dt
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

import source_match
from lead_state import QUALIFY_TESTS, validate_qualify
from page_fetch import PageRead, SiteRead
from source_match import DIRECTIONS, STREET_SUFFIXES, UNIT_WORDS

CLAIM_TYPES = ("IS_BARBERSHOP", "SALON_SERVICES", "SCHOOL_OR_SUPPLY",                          # C3
               "OWN_SPACE", "SALON_SUITE", "HOME_OR_MOBILE",                                   # C4
               "SHOP_TEAM", "SINGLE_BARBER", "LOCATION", "LOCATION_COUNT", "FRANCHISE",        # C5
               "DATED_POST", "MOVED", "CLOSED")                                                # C6
CLAIM_STATUS = ("current", "future", "closed", "temporary", "other_location")                  # what the quote is about

# Ruling 7. The statuses with which a claim of each type counts; any other drops it.
_NOW = frozenset({"current"})
_GONE = frozenset({"current", "closed"})
ACCEPTED_STATUS: dict[str, frozenset[str]] = {
    "IS_BARBERSHOP": _NOW, "SALON_SERVICES": _NOW, "SCHOOL_OR_SUPPLY": _NOW,
    "OWN_SPACE": frozenset({"current", "other_location"}), "SALON_SUITE": _NOW, "HOME_OR_MOBILE": _NOW,
    "SHOP_TEAM": _NOW, "SINGLE_BARBER": _NOW, "FRANCHISE": _NOW,
    "LOCATION": frozenset(CLAIM_STATUS),                       # closed and future ones are taken out of the count
    "LOCATION_COUNT": frozenset({"current", "temporary", "other_location"}),
    "DATED_POST": frozenset(CLAIM_STATUS) - {"closed"},        # a post can be about anything but the shop's own end
    "MOVED": _GONE, "CLOSED": _GONE,
}

MAX_POST_AGE_DAYS = 365           # C6
CHAIN_MIN_LOCATIONS = 3           # C5(a)(b)
EXCERPT_CHARS = 600

NEGATION_WORDS = ("not", "no", "never", "without", "isn't", "aren't", "don't", "doesn't")      # ruling 8
NEGATION_FILLERS = ("a", "an", "the", "any", "permanently", "do", "offer")                     # ruling 8

WOMEN_WORDS = ("women", "woman", "ladies", "womens")                                           # C3(a), ruling 9
STYLING_WORDS = ("style", "styling", "blowout", "color", "highlights", "balayage",             # C3(a)
                 "styles", "coloring")                                                         # ruling 9
COLOR_WORDS = ("color", "coloring")                                                            # ruling 11
NOT_WOMENS_COLOR = ("beard", "men's", "mens")                                                  # ruling 11
SALON_PHRASES = ("hair salon", "beauty salon")                                                 # C3(b)
SCHOOL_SUPPLY_PHRASES = ("barber school", "barber college", "barber academy", "beauty school",
                         "cosmetology school", "barber supply", "beauty supply")               # C3(c)
BARBERSHOP_WORDS = ("barbershop", "barber shop", "barbers", "barbering")                       # C3 pass, anywhere
BARBER_ALONE = ("barber",)                                                                     # C3 pass, outside the name
NAME_TITLES = ("mr", "mr.", "mrs", "mrs.", "ms", "ms.", "dr", "dr.")                           # ruling 13

SUITE_WORDS = ("suites", "studios", "rooms", "suite", "studio", "room")                        # C4(a)
RENTING_WORDS = ("rent", "rents", "renting", "rental", "lease", "leases", "leasing",           # C4(a), ruling 6
                 "rented", "rentals", "leased")                                                # ruling 9
UNIT_NOUNS = ("suite", "studio", "room")                                                       # ruling 14
RENTED_SEAT = ("booth", "chair")                                                               # ruling 14
SALON_SUITE_PHRASES = ("salon suite", "salon suites")                                          # C4, undecided
HOME_PHRASES = ("home studio", "home-based", "my home", "our home", "home based")              # C4(b), ruling 9
HOME_TOWN_AFTER = ("town", "city", "of")                                                       # ruling 15
MOBILE_PHRASES = ("mobile barber", "we come to you", "house calls", "in-home")                 # C4(c)

RANKING_BEFORE = ("best of", "top", "out of", "among")                                         # ruling 17
LOCATION_NOUNS = ("locations", "shops", "stores", "barbershops", "barber shops")               # C5(b)
FRANCHISE_WORDS = ("franchise", "franchised", "franchisee")                                    # C5(c)
SINGLE_BARBER_PHRASES = ("independent barber", "booth", "my chair", "my clients", "book with me")      # C5(d)
NOT_A_BOOTH = ("photo",)                                                                       # ruling 15
TEAM_PHRASES = ("our barbers", "our team", "our staff", "barbers")                             # C5 pass
TEAM_ALONE = "barbers"                                                                         # ruling 12
ABSENCE_IGNORES = ("missing", "not_permitted")           # C5 pass by absence: outcomes that do not block it (ruling 3)

CLOSED_PHRASES = ("permanently closed", "closed permanently", "closed for good", "closed our doors",
                  "no longer open")                                                            # C6
STILL_OPEN_AFTER = ("on", "late", "until", "before", "after",                                  # ruling 16
                    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
                    "mondays", "tuesdays", "wednesdays", "thursdays", "fridays", "saturdays", "sundays")
MOVED_PHRASES = ("we have moved", "we've moved", "we moved", "relocated")                      # C6
MOVED_ADVERBS = ("since", "now", "recently", "officially")                                     # ruling 9
MOVED_FORMS = MOVED_PHRASES + tuple(p.replace(" moved", f" {a} moved") for p in MOVED_PHRASES if p.endswith(" moved")
                                    for a in MOVED_ADVERBS)
NOT_THE_SHOP = ("our booking", "our bookings", "our website", "our phone")                     # ruling 16
SAME_SHOP_WORDS = ("shop", "barbershop", "location", "store", "is", "are", "was", "has", "have", "been", "now")   # ruling 20
NOT_THE_CLOSED = ("visit", "find us", "see us", "join us", "open", "now at", "still",          # ruling 20
                  "near", "by", "next to", "close to", "from", "beside", "behind", "opposite")
NOT_A_WAY = ("next", "close", "across", "away", "far", "the street", "the road", "the corner", "short walk",      # ruling 20
             "short drive", "minutes", "miles", "mile", "blocks", "block", "steps", "doors")

FAIL_REASONS = {"barbershop": "NOT_BARBERSHOP", "storefront": "NO_STOREFRONT", "independent": "NOT_INDEPENDENT",
                "operating": "NOT_OPERATING"}


@dataclass(frozen=True)
class LeadFacts:
    """C1(a): the stored fields. They carry no flag, so a flag cannot reach a rule (C11)."""
    name: str
    phone: str | None
    address: str | None
    city: str | None
    postal_code: str | None


@dataclass(frozen=True)
class Place:
    """A location as C5 defines it."""
    street: str                   # normalized street name
    number: str
    zip5: str                     # "" when none is shown


@dataclass(frozen=True)
class Claim:
    """As the model returned it."""
    type: str
    page_id: str
    quote: str
    status: str
    person: str | None


@dataclass(frozen=True)
class CheckedClaim:
    claim: Claim
    effect: str                   # "pass" | "fail" | "undecided"
    #                               | "fail_if_no_address"  mobile wording (C4(c))
    #                               | "location" | "left_out"  counted, or a closed or future one (C5(a))
    #                               | "named"  a quote naming one barber (C5)
    #                               | "ranking"  a count of other people's shops (ruling 17)
    quote: str                    # the page's own characters, not the model's
    start: int                    # position in PageRead.text
    end: int
    places: tuple[Place, ...]     # every address in the quote
    date: _dt.date | None


@dataclass(frozen=True)
class TestResult:
    result: str                   # "pass" | "fail" | "undecided"
    support: tuple[CheckedClaim, ...]
    note: str                     # a short fixed code, never page text


@dataclass(frozen=True)
class Decision:
    result: dict                  # QualifyResult: decision, reason_code, unsure_test, evidence
    tests: dict[str, TestResult]
    dropped: dict[str, int]       # drop reason -> count
    address_differs: bool | None
    read_failed: bool
    dropped_claims: tuple[tuple[Claim, str], ...] = field(repr=False)      # each with its drop reason; never evidence
    operating: str                # C19(a), one of lead_state.OPERATING_VALUES


# ------------------------------------------------------------------------------------------- words and quotes

def _plain(text):
    """Lower case, with typographic apostrophes and hyphens as typed ones."""
    return re.sub("[‐‑–]", "-", re.sub("[’‘`]", "'", text)).lower()


@lru_cache(maxsize=256)
def _words_re(phrases):
    return re.compile(r"(?<!\w)(?:" + "|".join(r"\s+".join(map(re.escape, p.split())) for p in phrases) + r")(?!\w)")


def has_words(text: str, phrases: tuple[str, ...]) -> bool:
    """True when text holds one of the phrases as whole words. Case and repeated spaces do not count."""
    return _words_re(phrases).search(_plain(text)) is not None


def find_quote(quote: str, text: str) -> tuple[int, int] | None:
    """C7. (start, end) of the quote in text, ignoring case and repeated spaces. A quote that starts or ends inside a
    longer word or number ("3 locations" in "13 locations") is not on the page."""
    words = quote.split()
    if not words:
        return None
    before = r"(?<!\w)" if re.match(r"\w", words[0]) else ""
    after = r"(?!\w)" if re.search(r"\w$", words[-1]) else ""
    m = re.search(before + r"\s+".join(map(re.escape, words)) + after, text, re.IGNORECASE)
    return m.span() if m else None


_TOKEN_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)*")


def _in_name(words, i, name):
    """C3, C5 and ruling 12. True when words[i] is part of the business name: it stands next to the same word as in the
    name, so a shortened name counts as the name too."""
    n = _TOKEN_RE.findall(_plain(name))
    return any(n[j] == words[i] and (len(n) == 1 or (i and j and words[i - 1] == n[j - 1])
                                     or words[i + 1:i + 2] == n[j + 1:j + 2] != []) for j in range(len(n)))


CONTEXT_CHARS = 200               # page text kept on each side of a quote
_GAP = r"[^\S\n]+"                # "right after" and "right beside": spaces only, on the same line
SENTENCE_END_RE = re.compile(r"\n|[.!?][\"')\]]*\s")                                            # ruling 10
UNIT_NUMBER_RE = re.compile(r"[^\S\n]*#?[^\S\n]*\d")                                           # ruling 14
_NEGATED_RE = re.compile(r"(?<!\w)(?:" + "|".join(NEGATION_WORDS) + ")(?:" + _GAP + "(?:" + "|".join(NEGATION_FILLERS)
                         + "))*" + _GAP + r"\Z")


@lru_cache(maxsize=256)
def _beside_re(phrases, before):
    words = "(?:" + "|".join(_GAP.join(map(re.escape, p.split())) for p in phrases) + ")"
    return re.compile(r"(?<!\w)" + words + _GAP + r"\Z" if before else _GAP + words + r"(?!\w)")


class _Quoted:
    """A quote with the page text around it, in plain form. Matches are looked for in the quote only; the words beside a
    match are read from the page, so cutting the quote cannot hide them."""

    def __init__(self, before, quote, after):
        self.raw = before[-CONTEXT_CHARS:] + quote + after[:CONTEXT_CHARS]      # addresses need the capitals
        before, self.quote = _plain(before[-CONTEXT_CHARS:]), _plain(quote)
        self.text = before + self.quote + _plain(after[:CONTEXT_CHARS])
        self.start, self.end = len(before), len(before) + len(self.quote)
        self.negated = False                             # a phrase was left out by ruling 8
        self._words = self._ends = None

    def after_negation(self, pos):
        """Ruling 8, for a phrase that starts at pos."""
        found = _NEGATED_RE.search(self.text[max(0, pos - CONTEXT_CHARS):pos]) is not None
        self.negated = self.negated or found
        return found

    def follows(self, pos, phrases):
        """True when one of the phrases ends right before pos."""
        return _beside_re(phrases, True).search(self.text[max(0, pos - CONTEXT_CHARS):pos]) is not None

    def precedes(self, pos, phrases):
        """True when one of the phrases starts right after pos."""
        return _beside_re(phrases, False).match(self.text, pos) is not None

    def find(self, phrases, leave_out=lambda m: False):
        """The matches in the quote that count: not negated, and not left out by the ruling given."""
        return [m for m in _words_re(phrases).finditer(self.text, self.start, self.end)
                if not self.after_negation(m.start()) and not leave_out(m)]

    def in_name(self, m, name):
        """Ruling 12."""
        if self._words is None:
            found = list(_TOKEN_RE.finditer(self.text))
            self._words = [w.group() for w in found], {w.start(): i for i, w in enumerate(found)}
        words, index = self._words
        return m.start() in index and _in_name(words, index[m.start()], name)

    def sentences(self, matches):
        """Ruling 10. The numbers of the sentences the matches start in. A line end also ends a sentence."""
        if self._ends is None:
            self._ends = [e.end() for e in SENTENCE_END_RE.finditer(self.text)]
        return {bisect_left(self._ends, m.start() + 1) for m in matches}


def _barber_outside_name(q, name):
    """C3. True when "barber" stands in the quote outside the business name and not as a surname (ruling 13). The name is
    looked for on the page around the quote, so a quote cut to "Barber" out of the name does not count."""
    found = list(_TOKEN_RE.finditer(q.text, q.start, q.end))
    words = [w.group() for w in found]
    return any(word.split("'")[0] in BARBER_ALONE and not q.in_name(found[i], name)
               and not q.follows(found[i].start(), NAME_TITLES) and not q.after_negation(found[i].start())
               for i, word in enumerate(words))


# ------------------------------------------------------------------------------------------------ addresses

_STATE_NAMES = """Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho
|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri
|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon
|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia
|Wisconsin|Wyoming""".replace("\n", "")
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
          r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?")
_UNIT = r"(?i:\b(?:suite|ste|unit|apt|room|rm|studio|space|bldg|building|floor)\b\.?\s*#?|#)\s*(?:\d[\w-]*|[A-Za-z]\b)"

_HOUSE_NUMBER_RE = re.compile(r"(?<![\w$#.,/-])(?<!\d:)[1-9]\d{0,5}[A-Za-z]?(?:-(?:\d{1,6}[A-Za-z]?|[A-Za-z]))?"
                              r"(?=[ \t]+[A-Za-z0-9])")
_STREET_WORD_RE = re.compile(r"[ \t]+([A-Za-z0-9][\w.'’&-]*)")
_NOT_A_HOUSE_BEFORE_RE = re.compile(r"\b(?:suite|ste|unit|apt|room|bldg|building|floor|hwy|highway|route|rte)\b[.\s]*#?\s*$",
                                    re.I)
_YEAR_BEFORE_RE = re.compile(r"(?:\b(?:in|since|until|by|of|for|late|early|est|estd|established|copyright|spring|summer"
                             r"|fall|autumn|winter)\b\.?|©|\d,|\b" + _MONTH + r")\s*$", re.I)
_STATE_BEFORE_RE = re.compile(r"(?:\b[A-Z]{2}|" + _STATE_NAMES + r")[,.]?\s+$")
# What may follow the street line: a unit, a city, a state, a ZIP.
_TAIL_RE = re.compile(r"(?:[,.\s]*" + _UNIT + r")?(?:(?P<city>(?:[,.\s]+[A-Za-z][A-Za-z'’-]*){0,5}?)[,.\s]+"
                      r"(?:[A-Z]{2}|(?<=, )[a-z]{2}|" + _STATE_NAMES + r")\b\.?)?[,.\s]+(?P<zip>\d{5})(?:-\d{4})?(?!\d)")

_HIGHWAY_WORDS = frozenset({"hwy", "highway", "route", "rte"})
# Suffixes that are hardly ever anything else. The others ("place", "way", "plaza") need a capitalized street name.
_CLEAR_SUFFIXES = frozenset("st street ave avenue blvd boulevard rd road dr drive ln lane pkwy parkway hwy highway".split())
# A street name never holds one of these, so "2 barbers in one place" is not an address and "Main St in ..." ends.
_SENTENCE_WORDS = frozenset("""
in to into we the of with at for our is are was on from you your my by or as an and this that just all more than have has
barbers stylists chairs shops stores barbershops locations star stars people clients customers guests
year years month months week weeks day days hour hours hrs hr minute minutes mins min mile miles block blocks am pm
""".split())


def _street_line(text, pos):
    """(end, complete) of the street name that starts at pos, or None. complete is False for a name with no street
    suffix, which is an address only when city, state and ZIP follow."""
    words, closed = [], False                            # (word, start, end); closed: the last word ends the name
    while len(words) < 8:
        m = _STREET_WORD_RE.match(text, pos)
        word = re.sub(r"[.'’]", "", m.group(1)).lower() if m else ""
        if not word or (word in _SENTENCE_WORDS and (word != "the" or words)) or (words and word in UNIT_WORDS) \
                or (re.search(r"\d", word) and not re.fullmatch(r"\d+(?:st|nd|rd|th)|[a-z]{1,2}-\d+", word)
                    and not (words and words[-1][0] in _HIGHWAY_WORDS)):
            closed = True
            break
        words.append((word, m.start(1), m.end(1)))
        pos = m.end()
        if m.group(1).endswith(".") and len(word) > 2 and word not in STREET_SUFFIXES:
            closed = True                                # the end of a sentence
            break
    if not words:
        return None
    last = len(words) - 1
    capital = [not text[s].islower() for _, s, _ in words]
    ends = []                                            # index of the last word of each possible street name
    for i, (word, _, _) in enumerate(words):
        after_highway = i > 0 and words[i - 1][0] in _HIGHWAY_WORDS and word[0].isdigit()
        if not after_highway:
            if i == 0 or word not in STREET_SUFFIXES or not (word in _CLEAR_SUFFIXES or any(capital[:i])):
                continue
            if word in _HIGHWAY_WORDS and i < last and words[i + 1][0][0].isdigit():
                continue
        if i < last and words[i + 1][0] in DIRECTIONS and (len(words[i + 1][0]) <= 2 or (closed and i + 1 == last)):
            i += 1
        ends.append(i)
    if ends:
        end = ends[0]
        if closed and ends[-1] == last:
            end = last
        for e in ends:
            if e == end + 1:
                end = e
        return words[end][2], True
    return (words[last][2], False) if closed and len(words) <= 4 and any(capital) else None


def _find_places(text):
    """[(start, end, Place)] of the street addresses in text, in order. end is the end of the street line."""
    out, pos = [], 0
    while m := _HOUSE_NUMBER_RE.search(text, pos):
        pos = m.end()
        before = text[max(0, m.start() - 20):m.start()]
        if _NOT_A_HOUSE_BEFORE_RE.search(before) or re.fullmatch(r"\d{3}-\d{4}", m.group()) \
                or (re.fullmatch(r"(?:19|20)\d\d", m.group()) and _YEAR_BEFORE_RE.search(before)) \
                or (re.fullmatch(r"\d{5}", m.group()) and _STATE_BEFORE_RE.search(before)):
            continue
        line = _street_line(text, m.end())
        if line is None:
            continue
        end, complete = line
        tail = _TAIL_RE.match(text, end)
        if not complete and not (tail and tail["city"]):
            continue
        parsed = source_match.parse_street(text[m.start():end])
        street = source_match.norm_street_name(parsed["street"])
        if street and parsed["number"]:
            out.append((m.start(), end, Place(street, parsed["number"], tail["zip"] if tail else "")))
            pos = end
    return out


def extract_places(text: str) -> list[Place]:
    """The street addresses with a house number in text, in order. An address inside a sentence is cut out first,
    because source_match.parse_street reads a whole comma part as the street line."""
    return [p for _, _, p in _find_places(text)]


# C20(a). The words that join a street to its cross streets.
_CROSS_WORDS_RE = re.compile(r"(?<!\w)(?:(?P<between>between)|(?P<corner>(?:at[ \t]+)?(?:the[ \t]+)?corner[ \t]+of)|(?P<at>at))"
                             r"(?!\w)|(?<!\S)&(?!\S)", re.I)
_AND_RE = re.compile(r"[ \t]+(?:&|and)(?=[ \t])", re.I)
# The main street, right before those words: a name word, a street suffix and maybe a direction.
_MAIN_STREET_RE = re.compile(r"(?<![\w.'’-])(?P<name>[A-Za-z0-9][\w'’-]*)\.?[ \t]+(?P<suffix>" + "|".join(STREET_SUFFIXES)
                             + r")\b(?:\.?[ \t]+(?:" + "|".join(DIRECTIONS) + r")\b)?(?P<gap>\.?\s*[,(]?\s*)\Z", re.I)
_CLAUSE_END_RE = re.compile(r"[\n!?;,]|(?<=\w{3})\.\s")         # the dot of "St." or "Mt." ends no clause
_NOT_THERE = ("near", "nearby", "close to", "next to", "from", "between")      # before the main street: not the shop's place
_NOT_THERE_BESIDE = tuple(w + more for w in _NOT_THERE for more in ("", " the", " the corner of"))
_NOT_A_CROSS_STREET = frozenset(STILL_OPEN_AFTER) | frozenset("""
noon midnight january february march april may june july august september october november december
barber barbers barbershop shop salon
""".split())


def _cross_street(text, pos):
    """(end, has a suffix) of the street name that starts at pos, or None. With no suffix it is an ordinal ("5th") or
    starts with a capital, and holds no word for a time or a shop."""
    line = _street_line(text, pos)
    if line is None:
        return None
    name = re.sub(r"\Athe\s+", "", text[pos:line[0]].strip(), flags=re.I)
    words = set(_TOKEN_RE.findall(_plain(name)))
    if line[1]:
        return line if len(words) > 1 and "near" not in words else None
    return None if name[0].islower() or words & _NOT_A_CROSS_STREET else line


def _name_words(text):
    """The words of a business or street name: no first "the", no 's, a street suffix in its short form."""
    words = [STREET_SUFFIXES.get(w, w) for w in (w.removesuffix("'s") for w in _TOKEN_RE.findall(_plain(text)))]
    return words[1:] if words[:1] == ["the"] else words


def _is_own_name(text, pos, street, name):
    """True when the street found at pos is the lead's own name. With no suffix, one word of the name that is not generic
    is enough. With a suffix, the text must go on as the name does ("Oak Street Barbers"), or be the whole name."""
    own, length = _name_words(name), len(_name_words(text[pos:street[0]]))
    shown = _name_words(text[pos:pos + CONTEXT_CHARS])
    if not street[1]:
        return bool(set(shown[:length]) & (set(own) - source_match.GENERIC_WORDS))
    same = next((i for i, (a, b) in enumerate(zip(shown, own)) if a != b), min(len(shown), len(own)))
    return same > length or same == length == len(own)


def _is_crossing(text, m, name):
    """True when the cross words m join a main street, which has a suffix, to its cross streets."""
    before = text[max(0, m.start() - CONTEXT_CHARS):m.start()]
    clause = _CLAUSE_END_RE.split(before.rstrip(" \t\n,("))[-1]
    first = _cross_street(text, m.end())
    if first is None or has_words(clause, _NOT_THERE) or (m["at"] and _is_own_name(text, m.end(), first, name)):
        return False
    also = _AND_RE.match(text, first[0])
    second = _cross_street(text, also.end()) if also else None
    main = _MAIN_STREET_RE.search(before)
    if main and main["name"].lower() not in _SENTENCE_WORDS \
            and (main["suffix"].lower() in _CLEAR_SUFFIXES or not main["name"][0].islower()):
        if m["at"]:                                      # "... on Oak St. At our shop ..." starts a new sentence
            return "\n" not in main["gap"] and not ("." in main["gap"] and m.group() == "At")
        return second is not None or not m["between"]
    if m["corner"] and second:                           # either street may be the main one
        return first[1] or second[1]
    return False


def names_cross_streets(quote: str, name: str = "") -> bool:
    """C20(a). True when the quote names a street and its cross streets: "between A and B", "at", "corner of" or "&".
    This is an address for test 2 and C4(c) only, never a Place, so C2, C5 and C6 do not see it.
    name is the lead's name: after "at" it is not a cross street.

    Limits of C20 as built. Each one drops the claim, so the lead stays unsure:
      - Stricter than the clause: besides "near", the words "nearby", "close to", "next to", "from" and "between" also rule
        the place out when they stand before the main street in the same clause, whatever they are about ("near downtown
        on Main St at Oak").
      - The cross street comes first: "5th & Main St", "between A and B on Main St". Only "corner of" takes either order.
      - The main street is a numbered highway: "US Hwy 51 at Oak Rd".
      - The cross street is a bare word of the shop's name: "Main St at Oak" for a shop named "Oak Barbers"."""
    return any(_is_crossing(quote, m, name) for m in _CROSS_WORDS_RE.finditer(quote))


def same_place(a: Place, b: Place) -> bool:
    """C5, C6. Same normalized street name and number, and the same ZIP when both show one."""
    return (a.street, a.number) == (b.street, b.number) and (not a.zip5 or not b.zip5 or a.zip5 == b.zip5)


def listed_place(lead: LeadFacts) -> Place | None:
    """The stored address as a location, or None when it has no house number."""
    found = _find_places(lead.address or "")
    line = source_match.parse_street(lead.address)
    if not found and not line["number"]:
        return None
    place = found[0][2] if found else Place(source_match.norm_street_name(line["street"]), line["number"], "")
    return Place(place.street, place.number, source_match.zip5(lead.postal_code) or place.zip5)


def _count_places(places, left_out):
    """Number of distinct locations in places that are not one of left_out."""
    zips = defaultdict(set)
    for p in places:
        if not any(same_place(p, x) for x in left_out):
            zips[p.street, p.number].add(p.zip5)
    return sum(len(z - {""}) or 1 for z in zips.values())


_UNIT_AFTER_RE = re.compile(r"(?:\s*,[^,.;\n]{1,40}?)?[,\s]*(?P<unit>" + _UNIT + ")")
_UNIT_BEFORE_RE = re.compile(_UNIT + r"[,\s]*$")


def without_unit_numbers(quote: str) -> str:
    """C4. The quote without the suite or unit number of each street address in it."""
    spans = []
    for start, end, _ in _find_places(quote):
        after, before = _UNIT_AFTER_RE.match(quote, end), _UNIT_BEFORE_RE.search(quote, max(0, start - 30), start)
        spans += [after.span("unit")] if after else []
        spans += [before.span()] if before else []
    for s, e in sorted(spans, reverse=True):
        quote = quote[:s] + " " + quote[e:]
    return quote


_WAY_RE = re.compile(r"\b(?:(?P<to>to|into)|from|out of|old|former|formerly|previous|previously|left|leaving)\b", re.I)


def moved_to_listed(quote: str, listed: Place | None, pos: int) -> bool:
    """C6. True when the statement says the shop moved to the listed address: the first address after the moving words,
    which end at pos, that is not given as the place it left."""
    if listed is None:
        return False
    for start, end, place in _find_places(quote):
        if start < pos:
            continue
        ways = list(_WAY_RE.finditer(quote, pos, start))
        if not ways or ways[-1]["to"]:
            return same_place(place, listed)
        pos = end
    return False


# ---------------------------------------------------------------------------------------------- counts, dates

_NUMBER_WORDS = {w: n for n, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
    "nineteen twenty".split(), 1)} | {"dozen": 12}
_ANY_LOCATION_NOUN = LOCATION_NOUNS + ("location", "shop", "store", "barbershop")
_COUNT_RE = re.compile(r"(?<![\w$.,-])(\d{1,3}(?:,\d{3})+|\d{1,6}|" + "|".join(_NUMBER_WORDS) + r")\+?\s+"
                       r"(?=(?P<gap>(?:[a-z'&-]+\s+){0,2}?)(?:" + "|".join(_ANY_LOCATION_NOUN) + r")(?!\w))")


def _counts(plain):
    """[(start, number)] of the locations, shops or stores a text states. A year is not a count."""
    return [(m.start(), _NUMBER_WORDS.get(m[1]) or int(m[1].replace(",", ""))) for m in _COUNT_RE.finditer(plain)
            if not _SENTENCE_WORDS & set(m["gap"].split()) and not re.fullmatch(r"(?:19|20)\d\d", m[1])]


def stated_count(quote: str) -> int | None:
    """C5(b). The largest number of locations, shops or stores the quote states."""
    return max((n for _, n in _counts(_plain(quote))), default=None)


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_YEAR, _DAY = r"(?:19|20)\d\d", r"\d{1,2}(?:st|nd|rd|th)?"
_DATE_RE = re.compile("|".join((
    rf"(?<![\w/.-])(?P<y1>{_YEAR})[-/.](?P<m1>\d{{1,2}})[-/.](?P<d1>\d{{1,2}})(?!\d)",          # 2026-12-03
    rf"(?<![\w/.-])(?P<m2>\d{{1,2}})[-/.](?P<d2>\d{{1,2}})[-/.](?P<y2>{_YEAR}|\d\d)(?![\w/-])",  # 12/3/2026
    rf"\b(?P<m3>{_MONTH})\s*(?P<d3>{_DAY})\b[\s,]*(?P<y3>{_YEAR})\b",                          # December 3, 2026
    rf"\b(?P<d4>{_DAY})\s+(?:of\s+)?(?P<m4>{_MONTH})[\s,]*(?P<y4>{_YEAR})\b",                  # 3 December 2026
    rf"\b(?P<m5>{_MONTH})[\s,]*(?P<y5>{_YEAR})\b",                                             # December 2026
    rf"\b(?P<m6>{_MONTH})\s*(?P<d6>{_DAY})\b",                                                 # December 3
    rf"\b(?P<d7>{_DAY})\s+(?:of\s+)?(?P<m7>{_MONTH})",                                         # 3 December
)), re.I)


def _dates(quote):
    """Each date in the quote, in order: a date, or None for one with no year or an impossible day."""
    out = []
    for m in _DATE_RE.finditer(quote):
        g = {k[0]: v for k, v in m.groupdict().items() if v is not None}
        month = int(g["m"]) if g["m"].isdigit() else _MONTHS.index(g["m"][:3].lower()) + 1
        try:
            year = int(g["y"]) + (2000 if len(g["y"]) == 2 else 0)
            out.append(_dt.date(year, month, int(re.match(r"\d+", g.get("d", "1")).group())))
        except (KeyError, ValueError):
            out.append(None)
    return out


def parse_dates(quote: str) -> list[_dt.date]:
    """C6. The dates with a year in the quote, in order. A month with no day is the first of that month."""
    return [d for d in _dates(quote) if d is not None]


def post_date(quote: str, read_date: _dt.date) -> _dt.date | None:
    """C6 and ruling 5. The date that proves the post recent, or None. A date with no year or in the future is not proof,
    and with several dates every one must be proof."""
    dates = _dates(quote)
    good = [d is not None and 0 <= (read_date - d).days <= MAX_POST_AGE_DAYS for d in dates]
    if dates and all(good):
        return max(d for d, ok in zip(dates, good) if ok)
    return None


# -------------------------------------------------------------------------------------------- page identity

def was_read(page: PageRead) -> bool:
    """Ruling 4. A page cut to nothing by the character limit was not read."""
    return page.outcome == "read" and bool(page.text)


def name_evidence(page: PageRead) -> tuple[str, ...]:
    """Ruling 1. Where C2 looks for the business name: short name fields, never the whole text."""
    return (page.page.title, page.page.site_name, *page.page.sd_names, *page.page.headings)


_PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[\s.-]{0,2})?\(?[2-9]\d{2}\)?[\s./-]{0,3}\d{3}[\s.-]{0,3}\d{4}(?!\d)")


def page_phones(page: PageRead) -> set[str]:
    """Ruling 2. The page's phone numbers in E.164. Used by page_matches_lead only: they reach no claim and no evidence."""
    raw = (*_PHONE_RE.findall(page.text), *page.page.sd_phones, *page.page.tel_phones)
    return {n for n in map(source_match.norm_phone, raw) if n}


def _is_name_evidence(shown, name):
    """Ruling 18. A string of generic words only ("Barbershop") names no shop, unless it is the lead's whole name."""
    return bool(source_match.name_tokens(shown)) \
        or source_match.raw_name_tokens(shown) == source_match.raw_name_tokens(name)


def page_matches_lead(page: PageRead, lead: LeadFacts) -> bool:
    """C2. The page shows the business name with a score of 60 or more and the lead's phone or street address, or with a
    score of 90 or more and the lead's city. The unstripped-name fallback needs 90 in every case."""
    if not was_read(page) or page.page is None:
        return False
    best = 0.0
    for shown in name_evidence(page):
        if not _is_name_evidence(shown, lead.name):
            continue
        score, fallback = source_match.compare_names(lead.name, shown)
        if score >= source_match.key_min(fallback):
            best = max(best, score)
    if not best:
        return False
    phone, listed = source_match.norm_phone(lead.phone), listed_place(lead)
    if phone and phone in page_phones(page):
        return True
    if listed and any(same_place(listed, p) for p in extract_places(page.text)):
        return True
    return best >= source_match.NAME_ADDR_MIN and bool((lead.city or "").strip()) \
        and has_words(page.text, (_plain(lead.city),))


# --------------------------------------------------------------------------------------- one claim (C3 to C7)

def _moving(q):
    """C6. The moving words in the quote that count."""
    return q.find(MOVED_FORMS, lambda m: m.group().endswith("moved") and q.precedes(m.end(), NOT_THE_SHOP))


def _closing(q):
    """C6. The closing words in the quote that count."""
    return q.find(CLOSED_PHRASES, lambda m: m.group().endswith("open") and q.precedes(m.end(), STILL_OPEN_AFTER))


# Ruling 20. A dot before a small letter or a digit may belong to "Rd.", so it does not end the sentence here.
_CLEAR_END_RE = re.compile(r"\n|[.!?][\"')\]]*\s(?!\s*[a-z0-9])")
_WAY_BESIDE_RE = re.compile(r"(?<!\w)(?:(?P<to>to|into)|from|out of)(?:\s+(?:a|an|the|our|new|newer|old|former|previous"
                            r"|original|first|bigger|larger|shop|barbershop|location|store|home|spot|space|place|address"
                            r"|at|on|in))*[\s:]+\Z")


def _way_to(q, pos):
    """Ruling 20. "to" or "from" when the address at pos is named as the place moved to or from, else ""."""
    cut = max(0, pos - CONTEXT_CHARS)
    m = _WAY_BESIDE_RE.search(q.text[cut:pos])
    return "" if m is None or q.follows(cut + m.start(), NOT_A_WAY) else "to" if m["to"] else "from"


_STATE_RE = re.compile(r"\b(?:[A-Z]\.?[A-Z]\b\.?|" + _STATE_NAMES + r")")


def _same_shop(gap, lead):
    """Ruling 20. True when gap, the text between the listed address and the closing or moving words, names nothing else:
    it holds the rest of the address and SAME_SHOP_WORDS only, or just "we"."""
    if len(gap) > CONTEXT_CHARS:
        return False
    if tail := _TAIL_RE.match(gap):
        gap = gap[tail.end():]
    words = _TOKEN_RE.findall(_plain(_STATE_RE.sub(" ", re.sub(_UNIT, " ", gap))))
    return gap.strip() == "we" or set(words) <= {*SAME_SHOP_WORDS, *_TOKEN_RE.findall(_plain(lead.city or ""))}


def _other_location_effect(claim, q, lead):
    """Ruling 20, for a MOVED or CLOSED claim with status other_location. Returns what _effect returns."""
    found, listed = _find_places(q.raw), listed_place(lead)
    here = [(s, e) for s, e, p in found if listed and same_place(p, listed) and q.start <= s and e <= q.end]
    if not here:
        return "status"
    if claim.person:
        return "person"                                       # ruling 20
    moving, closing = _moving(q), _closing(q)
    hits = sorted(moving + closing, key=lambda m: m.start())
    if not hits:
        return "negated" if q.negated else "wording"
    ends = [m.end() for m in _CLEAR_END_RE.finditer(q.raw)]
    starts, by_sentence = [0, *ends], defaultdict(list)

    def sentence(pos):
        return bisect_right(ends, pos)

    for place in found:
        by_sentence[sentence(place[1] - 1)].append(place)
    alone = {n for n in by_sentence if all(same_place(p, listed) for _, _, p in by_sentence[n])}
    ways = {s: _way_to(q, s) for s, _ in here}
    moved_in, closed_in = ({sentence(m.start()) for m in ms} for ms in (moving, closing))
    if moving and not any(sentence(e - 1) in closed_in for _, e in here) and any(
            ways[s] == "to" and s >= moving[-1].end() and sentence(e - 1) == sentence(moving[-1].start()) for s, e in here):
        return "moved_to_listed"                              # ruling 20.2
    if "to" not in ways.values() and any(ways[s] == "from" and sentence(e - 1) in moved_in for s, e in here):
        return "fail", None
    at = [m.start() for m in hits]
    for s, e in here:
        n, i = sentence(e - 1), bisect_left(at, e)
        hit = hits[i] if i < len(hits) else None              # the first closing or moving words after the address
        if hit and n in alone and sentence(hit.start()) == n and ways[s] != "to" \
                and _same_shop(q.raw[e:hit.start()], lead) \
                and not has_words(q.raw[max(0, s - CONTEXT_CHARS, starts[n]):s], NOT_THE_CLOSED):
            return "fail", None
    return "undecided", None                             # ruling 20.2


def _effect(claim, q, quote, places, lead, read_date):
    """(effect, date) of a claim whose quote is on the page, or the drop reason as a str. q is the quote on its page."""
    t = claim.type
    if t == "IS_BARBERSHOP":
        if q.find(BARBERSHOP_WORDS) or _barber_outside_name(q, lead.name):
            return "pass", None
    elif t == "SALON_SERVICES":
        women = q.find(WOMEN_WORDS)
        styling = q.find(STYLING_WORDS, lambda m: q.in_name(m, lead.name) or (
            m.group() in COLOR_WORDS and q.follows(m.start(), NOT_WOMENS_COLOR)))
        if q.find(SALON_PHRASES) or q.sentences(women) & q.sentences(styling):
            return "fail", None
        if women:                                        # a women's haircut with no styling or color
            return "undecided", None
    elif t == "SCHOOL_OR_SUPPLY":
        if q.find(SCHOOL_SUPPLY_PHRASES):
            return "fail", None
    elif t == "OWN_SPACE":
        crossing = names_cross_streets(quote, lead.name) and not q.follows(q.start, _NOT_THERE_BESIDE)     # C20(a)
        return ("pass", None) if places or crossing else "address"
    elif t == "SALON_SUITE":
        suites = q.find(SUITE_WORDS, lambda m: m.group() in UNIT_NOUNS and UNIT_NUMBER_RE.match(q.text, m.end()))
        renting = q.find(RENTING_WORDS, lambda m: q.follows(m.start(), RENTED_SEAT) or q.precedes(m.end(), RENTED_SEAT))
        if suites and renting:
            return "fail", None
        if q.find(SALON_SUITE_PHRASES):
            return "undecided", None
    elif t == "HOME_OR_MOBILE":
        if q.find(HOME_PHRASES, lambda m: m.group().split() == ["our", "home"] and q.precedes(m.end(), HOME_TOWN_AFTER)):
            return "fail", None
        if q.find(MOBILE_PHRASES):
            return "fail_if_no_address", None
    elif t == "SHOP_TEAM":
        if q.find(TEAM_PHRASES, lambda m: m.group() == TEAM_ALONE and q.in_name(m, lead.name)):
            return "pass", None
        if claim.person and find_quote(claim.person, quote):
            return "named", None
    elif t == "SINGLE_BARBER":
        if q.find(SINGLE_BARBER_PHRASES, lambda m: m.group() == "booth" and q.follows(m.start(), NOT_A_BOOTH)):
            return "fail", None
    elif t == "LOCATION":
        if claim.status in ("closed", "future"):
            return "left_out", None
        return ("location" if places else "undecided"), None
    elif t == "LOCATION_COUNT":
        counts = [(q.start + at, n) for at, n in _counts(q.quote)]
        ranked = [at for at, _ in counts if q.follows(at, RANKING_BEFORE)]
        if any(n >= CHAIN_MIN_LOCATIONS and at not in ranked and not q.after_negation(at) for at, n in counts):
            return "fail", None
        if ranked:
            return "ranking", None
        if stated_count(quote) != 1 and q.find(_ANY_LOCATION_NOUN):
            return "undecided", None                     # several locations mentioned
    elif t == "FRANCHISE":
        if q.find(FRANCHISE_WORDS):
            return "fail", None
    elif t == "DATED_POST":
        date = post_date(quote, read_date)
        return ("pass", date) if date else "date"
    elif t == "MOVED" and claim.person:                  # ruling 16: one barber moved, not the shop
        return "person"
    else:                                                # MOVED or CLOSED: one list of statements in C6
        moved = _moving(q)
        if moved:
            to_listed = moved_to_listed(quote, listed_place(lead), moved[0].end() - q.start)
            return "moved_to_listed" if to_listed else ("fail", None)
        if _closing(q):
            return "fail", None
    return "negated" if q.negated else "wording"


def check_claim(claim: Claim, pages: Mapping[str, PageRead], lead: LeadFacts,
                read_date: _dt.date) -> CheckedClaim | str:
    """C7. The claim with its effect, or the reason it is dropped: "type", "status", "page", "not_this_site", "quote",
    "wording", "negated", "address", "date", "person" or "moved_to_listed"."""
    if claim.type not in CLAIM_TYPES:
        return "type"
    elsewhere = False
    if claim.type in ("MOVED", "CLOSED") and claim.status == "other_location":
        elsewhere = True                                 # ruling 20
    elif claim.status not in ACCEPTED_STATUS[claim.type]:
        return "status"
    page = pages.get(claim.page_id)
    if page is None or not was_read(page):
        return "page"
    if not page_matches_lead(page, lead):
        return "not_this_site"
    span = find_quote(claim.quote, page.text)
    if span is None:
        return "quote"
    quote = page.text[span[0]:span[1]]
    places = tuple(extract_places(quote))
    words = without_unit_numbers(quote) if claim.type == "SALON_SUITE" else quote
    q = _Quoted(page.text[:span[0]], words, page.text[span[1]:])
    effect = _other_location_effect(claim, q, lead) if elsewhere else \
        _effect(claim, q, quote, places, lead, read_date)
    if isinstance(effect, str):
        return effect
    return CheckedClaim(claim, effect[0], quote, *span, places, effect[1])


# ------------------------------------------------------------------------------------------- the four tests

def _of(cs, types, *effects):
    return tuple(c for c in cs if c.claim.type in types and c.effect in effects)


def _verdict(fails, holds, passes, note):
    """A fail outranks everything, and a quote that leaves the test undecided outranks a pass."""
    if fails:
        return TestResult("fail", fails, note)
    if holds:
        return TestResult("undecided", holds, note)
    if passes:
        return TestResult("pass", passes, note)
    return TestResult("undecided", (), "no_quote")


def test_barbershop(cs: Sequence[CheckedClaim]) -> TestResult:
    """C3."""
    types = ("IS_BARBERSHOP", "SALON_SERVICES", "SCHOOL_OR_SUPPLY")
    return _verdict(_of(cs, types, "fail"), _of(cs, types, "undecided"), _of(cs, types, "pass"), "quote")


def test_own_space(cs: Sequence[CheckedClaim], any_address_shown: bool) -> TestResult:
    """C4. any_address_shown: a page that was read shows a street address, or a kept OWN_SPACE claim gives cross streets
    (C20(a)), so mobile wording does not fail."""
    types = ("OWN_SPACE", "SALON_SUITE", "HOME_OR_MOBILE")
    fails = _of(cs, types, "fail") if any_address_shown else _of(cs, types, "fail", "fail_if_no_address")
    return _verdict(fails, _of(cs, types, "undecided"), _of(cs, types, "pass"), "quote")


def _two_barbers(named):
    """Two quotes naming two different barbers. A first name and a full name that holds it may be one person."""
    def words(c):
        return set(_TOKEN_RE.findall(_plain(c.claim.person)))
    for i, a in enumerate(named):
        for b in named[i + 1:]:
            if (a.claim.page_id, a.start, a.end) != (b.claim.page_id, b.start, b.end) \
                    and not words(a) <= words(b) and not words(b) <= words(a):
                return a, b
    return ()


def _other_page_lists_locations(lead, site):
    """Ruling 19. True when a page that was read but fails C2 shows 3 or more distinct street addresses."""
    return any(was_read(p) and not page_matches_lead(p, lead)
               and _count_places(extract_places(p.text), ()) >= CHAIN_MIN_LOCATIONS for p in site.pages)


def test_not_chain(cs: Sequence[CheckedClaim], site: SiteRead, other_page: bool = False) -> TestResult:
    """C5. other_page: what _other_page_lists_locations found."""
    if stated := _of(cs, ("FRANCHISE", "LOCATION_COUNT"), "fail"):
        return TestResult("fail", stated, "chain_stated")
    left_out = [p for c in _of(cs, ("LOCATION",), "left_out") for p in c.places]
    shown = _of(cs, ("LOCATION", "OWN_SPACE"), "location", "pass")
    count = _count_places([p for c in shown for p in c.places], left_out)
    if count >= CHAIN_MIN_LOCATIONS:
        return TestResult("fail", shown, "locations_counted")
    shop = _of(cs, ("SHOP_TEAM",), "pass") or _two_barbers(_of(cs, ("SHOP_TEAM",), "named"))
    if single := _of(cs, ("SINGLE_BARBER",), "fail"):
        return TestResult("undecided", single + shop, "single_barber_and_shop") if shop else \
            TestResult("fail", single, "single_barber")
    if not any(was_read(p) for p in site.pages):
        return TestResult("undecided", (), "no_site_read")
    if not shop:
        return TestResult("undecided", (), "no_shop_quote")
    if ranking := _of(cs, ("LOCATION_COUNT",), "ranking"):
        return TestResult("undecided", ranking, "count_is_a_ranking")
    if other_page:
        return TestResult("undecided", (), "other_page_lists_locations")
    mentions = _of(cs, ("LOCATION", "LOCATION_COUNT"), "undecided")
    several = len({_plain(c.quote) for c in mentions}) > 1 or any(
        c.claim.type == "LOCATION_COUNT" or has_words(c.quote, LOCATION_NOUNS) for c in mentions)
    if several and count < 2:
        return TestResult("undecided", mentions, "locations_not_countable")
    if not all(was_read(p) or p.outcome in ABSENCE_IGNORES for p in site.pages):
        return TestResult("undecided", shop, "page_not_read")
    return TestResult("pass", shop, "no_chain_sign")


def test_operating(cs: Sequence[CheckedClaim]) -> TestResult:
    """C6. The address on the page is not compared with the listed one here."""
    return _verdict(_of(cs, ("MOVED", "CLOSED"), "fail"), _of(cs, ("MOVED", "CLOSED"), "undecided"),
                    _of(cs, ("DATED_POST",), "pass"), "quote")


# ------------------------------------------------------------------------------------------------- decision

def excerpt(text: str, start: int, end: int, limit: int = EXCERPT_CHARS) -> str:
    """C12. Up to limit characters of text around text[start:end], and always the whole quote."""
    left = max(0, start - max(0, limit - (end - start)) // 2)
    right = min(len(text), max(end, left + limit))
    return text[min(left, max(0, right - limit)):right]


def _entry(test, c, pages):
    page = pages[c.claim.page_id]
    return {"url": page.final_url or page.url, "retrieved_at": page.retrieved_at,
            "source_text": excerpt(page.text, c.start, c.end), "test": test, "claim": c.claim.type, "quote": c.quote}


def _address_differs(lead, site):
    """True when the shop's pages show addresses and none is the listed one. Recorded (C6), used by no rule."""
    listed = listed_place(lead)
    shown = [p for page in site.pages if page_matches_lead(page, lead) for p in extract_places(page.text)]
    if listed is None or not shown:
        return None
    return not any(same_place(listed, p) for p in shown)


def operating_value(test4: TestResult, dropped_claims: Sequence[tuple[Claim, str]], shop_page_read: bool,
                    read_failed: bool) -> str:
    """C19(a), the first that applies. test4: the result of C6. shop_page_read: a page that passes C2 was read.
    read_failed: a required read or the model call failed."""
    if test4.result == "fail":
        return "closed"
    if test4.result == "undecided" and test4.support:       # only a closing or moving statement holds test 4
        return "unclear"
    if test4.result == "pass":
        return "confirmed_open"
    if read_failed or not shop_page_read:
        return "not_checked"
    if any(c.type in ("MOVED", "CLOSED") and why in ("wording", "person") for c, why in dropped_claims):
        return "unclear"
    return "no_closing_signs"


def decide(lead: LeadFacts, site: SiteRead, claims: Sequence[Claim] | None, read_date: _dt.date,
           model_failed: bool = False) -> Decision:
    """C8, C9 and C19(b). claims is None when the model gave no valid answer or was not called. That is a failed read only
    when there was a page to give it."""
    pages = {p.page_id: p for p in site.pages}
    read = [p for p in site.pages if was_read(p)]
    checked, dropped = [], []
    for claim in claims or ():
        c = check_claim(claim, pages, lead, read_date)
        if isinstance(c, str):
            dropped.append((claim, c))
        else:
            checked.append(c)
    differs = _address_differs(lead, site)
    address_shown = any(extract_places(p.text) for p in read) or bool(_of(checked, ("OWN_SPACE",), "pass"))
    read_failed = site.failed_required() or model_failed or (claims is None and bool(read))
    tests = {
        "barbershop": test_barbershop(checked),
        "storefront": test_own_space(checked, address_shown),
        "independent": test_not_chain(checked, site, _other_page_lists_locations(lead, site)),
        "operating": test_operating(checked),
    }
    failed = [t for t in QUALIFY_TESTS if tests[t].result == "fail"]
    undecided = [t for t in QUALIFY_TESTS if tests[t].result == "undecided"]
    operating = operating_value(tests["operating"], dropped, any(page_matches_lead(p, lead) for p in read), read_failed)
    decision, reason, unsure_test = "unsure", "UNSURE", "operating"
    if failed:
        decision, reason, unsure_test = "not_qualified", FAIL_REASONS[failed[0]], None
    elif undecided and undecided[0] != "operating":         # test 1, 2 or 3
        unsure_test = undecided[0]
    elif operating == "confirmed_open" and not read_failed:
        decision, reason, unsure_test = "qualified", None, None
    elif operating == "no_closing_signs":
        decision, reason, unsure_test = "open_not_proven", "OPEN_NOT_PROVEN", None
    result = {"decision": decision, "reason_code": reason, "unsure_test": unsure_test,
              "evidence": [_entry(t, c, pages) for t in QUALIFY_TESTS for c in tests[t].support]}
    validate_qualify(result)
    counts = dict(Counter(why for _, why in dropped))
    return Decision(result, tests, counts, differs, read_failed, tuple(dropped), operating)
