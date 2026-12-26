"""One-off probe: print NSDL's 2026 calendar-year cells after October. Temporary."""

import urllib.request

from indiaopendata.inr.pull import NSDL_URL, USER_AGENT, _cells

req = urllib.request.Request(NSDL_URL, headers={"User-Agent": USER_AGENT})
with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
    text = r.read().decode("utf-8", "replace")
cells = _cells(text)
i = cells.index("October")
print(cells[i : i + 60])
j = text.find(">November<")
print(text[j - 200 : j + 2500])
