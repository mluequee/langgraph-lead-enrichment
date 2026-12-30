"""Does a domain take mail? One DNS question per domain (protocol Appendix D, D4).

MailLookup()(domain) -> "yes", "no" or "failed". Only a definite answer is "no": the domain does not exist, it publishes a
null MX record (RFC 7505), or it has neither a mail server nor an address record (mail goes to the address record when
there is no MX record, RFC 5321 section 5.1). Everything else that goes wrong (time-out, refused, a broken name server, no
name server set up on this computer, the time budget used up) is "failed", which D4 holds for review and never drops.

Only the domain is sent, to the name servers this computer is set up with; never the part before the @. Nothing here prints
or logs. Use one MailLookup per lead: the time budget starts when it is made.

Limit: a name server that answers for domains that do not exist, as some providers' do, turns a "no" into a "yes".
"""
import time

import dns.exception
import dns.resolver

LOOKUP_S = 5.0        # one question, the resolver's own retries included
BUDGET_S = 30.0       # all questions of one lead


class MailLookup:
    def __init__(self, resolver=None, *, budget_s=BUDGET_S, clock=time.monotonic, make_resolver=dns.resolver.Resolver):
        self._resolver, self._make = resolver, make_resolver
        self._clock, self._end = clock, clock() + budget_s
        self._known = {}

    def __call__(self, domain: str) -> str:
        if domain not in self._known:
            try:
                answer = self._ask(domain.rstrip(".") + ".")
            except (dns.exception.DNSException, OSError):
                return "failed"
            self._known[domain] = answer
        return self._known[domain]

    def _records(self, name, rdtype):
        """The records, or [] for a definite "there are none of this type"."""
        left = self._end - self._clock()
        if left <= 0:
            raise dns.exception.Timeout
        if self._resolver is None:
            self._resolver = self._make()
        try:
            return list(self._resolver.resolve(name, rdtype, lifetime=min(LOOKUP_S, left), search=False))
        except dns.resolver.NoAnswer:
            return []

    def _ask(self, name):
        try:
            servers = self._records(name, "MX")
            if servers:
                return "yes" if any(r.exchange.to_text() != "." for r in servers) else "no"
            failure = None
            for rdtype in ("A", "AAAA"):
                try:
                    if self._records(name, rdtype):
                        return "yes"
                except dns.resolver.NXDOMAIN:
                    raise
                except (dns.exception.DNSException, OSError) as e:
                    failure = e
            if failure is not None:
                raise failure
            return "no"
        except dns.resolver.NXDOMAIN:
            return "no"
