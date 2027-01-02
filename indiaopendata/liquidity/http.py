"""Plain HTTPS backend for RBI's pages and the IMF's data API."""

from __future__ import annotations

import urllib.parse
import urllib.request

from indiaopendata.liquidity.sources import IMF_ACCEPT

USER_AGENT = "india-open-data/0.1 (open mirror of public RBI pages; one request every few seconds; +https://github.com/NishantJh/india-open-data)"


class HttpBackend:
    def get(self, url: str, timeout_s: float, form: dict[str, str] | None = None) -> str:
        data = urllib.parse.urlencode(form).encode("utf-8") if form is not None else None
        headers = {"User-Agent": USER_AGENT}
        if urllib.parse.urlsplit(url).hostname == "api.imf.org":
            headers["Accept"] = IMF_ACCEPT  # the IMF's data API answers in CSV only when asked
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - host checked by fetcher
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")
