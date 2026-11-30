"""Every request the app sends out goes through check(): https only, to a short list of known hosts.
A bad symbol or a mistake in a URL can then never reach a local file (file://), this Mac's own services or an
unknown site (server-side request forgery, OWASP A01)."""
from __future__ import annotations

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
