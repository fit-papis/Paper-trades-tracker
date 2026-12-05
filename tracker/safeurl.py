"""Every request the app sends out goes through check(): https only, to a short list of known hosts.
A bad symbol or a mistake in a URL can then never reach a local file (file://), this Mac's own services or an
unknown site (server-side request forgery, OWASP A01)."""
from __future__ import annotations

import urllib.error
import urllib.request
from urllib.parse import urlsplit

ALLOWED_HOSTS = frozenset({
    "query1.finance.yahoo.com", "query2.finance.yahoo.com", "fc.yahoo.com",   # prices and option chains
    "download.londonstrategicedge.com",                                       # LSE backup bars
    "api.schwabapi.com",                                                      # Schwab (parked)
    "api.osv.dev",                                                            # monthly package check
})


class UnsafeURL(ValueError):
    pass


def check(url: str) -> str:
    """Return the URL unchanged if it is https to an allowed host; raise UnsafeURL otherwise."""
    parts = urlsplit(str(url))
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in ALLOWED_HOSTS or parts.username or parts.password or parts.port not in (None, 443):
        raise UnsafeURL("refused outbound request to %s://%s" % (parts.scheme or "?", host or "?"))
    return url


# ---------------------------------------------------------------- redirects
# urllib follows 30x redirects on its own, to any host, and copies the request headers (an API key, a bearer
# token) onto the next hop. Every request out goes through an opener with this handler instead: each hop must
# pass check() too, and a hop to a different host goes without credentials.
SENSITIVE_HEADERS = frozenset({"authorization", "proxy-authorization", "cookie", "x-api-key"})


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            check(newurl)
        except UnsafeURL as e:
            raise urllib.error.HTTPError(req.full_url, code, "%s (redirect)" % e, headers, fp) from None
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None or _host(newurl) == _host(req.full_url):
            return new
        kept = {k: v for k, v in new.header_items() if k.lower() not in SENSITIVE_HEADERS}
        return urllib.request.Request(new.full_url, headers=kept, origin_req_host=new.origin_req_host,
                                      unverifiable=True, method=new.get_method())


def _host(url: str) -> str:
    return (urlsplit(str(url)).hostname or "").lower()


def build_opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
    """urllib's build_opener with SafeRedirectHandler in place of the stock redirect handler."""
    return urllib.request.build_opener(SafeRedirectHandler(), *handlers)


_OPENER = build_opener()


def urlopen(req, timeout: float):
    """urllib.request.urlopen for a URL that already passed check(), with every redirect hop checked as well."""
    if isinstance(req, str):
        req = urllib.request.Request(req)
    check(req.full_url)
    return _OPENER.open(req, timeout=timeout)
