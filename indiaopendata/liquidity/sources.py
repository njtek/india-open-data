"""Where RBI publishes the releases used for banking liquidity data."""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum

BASE = "https://www.rbi.org.in/Scripts"
ALLOWED_HOSTS = frozenset(
    {
        "rbi.org.in",
        "www.rbi.org.in",
        "rbidocs.rbi.org.in",
        "services.rbi.org.in",
        "cga.nic.in",
        "cga.gov.in",
        "api.imf.org",
    }
)
# On January 1, 2027 RBI moved to a new website: the old Scripts pages answer "Request Rejected". The new
# site's pages are built from a content API, which lists press releases by month and gives each one's text.
# Releases are listed there from December 31, 2026, the last day the old site was read; they have new ids
# (the API's node ids, far above the old prids), so the two never clash.
API = "https://services.rbi.org.in/content/api/v1"
NEW_SITE_FROM = date(2026, 12, 31)
NEW_SITE_IDS = 100_000  # old prids are below this, the new site's node ids above
LISTING_PER_PAGE = 50
GSEC_OUTSTANDING_URL = f"{API}/data-releases/government-india-securities-outstanding?lang=en"
_SLUG = re.compile(r"^press-releases/[a-z0-9]+(?:-[a-z0-9]+)*-(\d+)$")
PRESS_RELEASES_URL = f"{BASE}/BS_PressReleaseDisplay.aspx"
# "List of Government of India Securities outstanding" (Data Releases), updated about weekly. On the old site
# this was BS_ViewContent.aspx?Id=1956; on the new site GSEC_OUTSTANDING_URL (above) is its API page.


class ReleaseKind(StrEnum):
    MONEY_MARKET_OPERATIONS = "mmo"
    TBILL_CALENDAR = "tbill_calendar"
    DATED_SECURITIES_CALENDAR = "gsec_calendar"
    SDL_CALENDAR = "sdl_calendar"
    FX_SWAP = "fx_swap"
    OMO = "omo"
    CRR = "crr"
    GSEC_BUYBACK = "gsec_buyback"
    GSEC_SWITCH = "gsec_switch"
    RBI_SURPLUS = "rbi_surplus"


# Title patterns, checked in order. Titles are RBI's own; matching is case-insensitive.
_KINDS: tuple[tuple[ReleaseKind, re.Pattern[str]], ...] = (
    (ReleaseKind.MONEY_MARKET_OPERATIONS, re.compile(r"^money market operations as on", re.I)),
    (ReleaseKind.TBILL_CALENDAR, re.compile(r"calendar for auction of government of india treasury bills", re.I)),
    # State calendars first: "Indicative Calendar of Market borrowings by State Governments/ Union Territories".
    (ReleaseKind.SDL_CALENDAR, re.compile(r"calendar .*(state government securities|by state governments)", re.I)),
    (
        ReleaseKind.DATED_SECURITIES_CALENDAR,
        re.compile(r"(issuance|indicative) calendar (for|of) (marketable dated securities|market borrowings)", re.I),
    ),
    (ReleaseKind.FX_SWAP, re.compile(r"(usd|us dollar)\s*/?\s*inr .*swap", re.I)),
    # Government operations that move the Centre's cash at RBI. State Government switches are left out.
    (ReleaseKind.GSEC_BUYBACK, re.compile(r"buy\s*-?\s*back .*government of india", re.I)),
    (ReleaseKind.GSEC_SWITCH, re.compile(r"(switch|conversion) .*government of india", re.I)),
    (ReleaseKind.RBI_SURPLUS, re.compile(r"(transfer of )?surplus .*(central government|government of india)", re.I)),
    # OMO notices and results, G-SAP (the 2021 purchase programme) included, and the "measures to manage
    # liquidity" releases that set out several
    # OMOs. The cut-offs release of the same day repeats the detailed result, so it is left out.
    (
        ReleaseKind.OMO,
        re.compile(
            r"^(?!.*cut-?\s?offs?).*(open market (operations?|purchase|sale)|\bomo\b|g-?sap\b|acquisition programme"
            r"|measures .*liquidity|liquidity .*measures)",
            re.I,
        ),
    ),
    (ReleaseKind.CRR, re.compile(r"cash reserve ratio|\bcrr\b", re.I)),
)


def release_kind(title: str) -> ReleaseKind | None:
    """The kind of release a press release title names, or None when it is not read here."""
    text = " ".join(title.split())
    for kind, pattern in _KINDS:
        if pattern.search(text):
            return kind
    return None


def press_release_url(prid: int) -> str:
    if not isinstance(prid, int) or isinstance(prid, bool) or prid <= 0:
        raise ValueError(f"Press release ids are positive integers, got {prid!r}")
    return f"{PRESS_RELEASES_URL}?prid={prid}"


def listing_url(month: date, page: int) -> str:
    """One page of the new site's press release list for a month, newest first."""
    if page < 1:
        raise ValueError(f"Pages start at 1, got {page!r}")
    return (
        f"{API}/listing/items?page={page}&per_page={LISTING_PER_PAGE}&sort=newest&content_type=press_releases"
        f"&year={month.year}&month={month.month}&lang=en"
    )


def release_slug_id(slug: str) -> int | None:
    """The node id at the end of a new-site press release address such as press-releases/...-645759."""
    found = _SLUG.match(slug)
    return int(found.group(1)) if found else None


def release_api_url(slug: str) -> str:
    """A new-site press release's text, from the content API. Built from its checked address only."""
    if release_slug_id(slug) is None:
        raise ValueError(f"Not a press release address: {slug!r}")
    return f"{API}/{slug}?lang=en"


# WSS tables on the new site: one page per table per issue, listed by month with the issues.
WSS_PARENT = "publications/weekly-statistical-supplement/monthly-issues"
WSS_SERIES = 40067
_WSS_SLUG = re.compile(r"^publications/weekly-statistical-supplement/monthly-issues/[a-z0-9-]+/[a-z0-9-]+-(\d+)$")


def wss_listing_url(month: date, page: int) -> str:
    """One page of the new site's WSS list for a month: the issues and each of their tables, newest first."""
    if page < 1:
        raise ValueError(f"Pages start at 1, got {page!r}")
    return (
        f"{API}/listing/items?page={page}&per_page=100&sort=newest&content_type=weekly_statistical_supplement"
        f"&parent={WSS_PARENT}&series={WSS_SERIES}&year={month.year}&month={month.month}&lang=en"
    )


def wss_table_id(slug: str) -> int | None:
    """The node id at the end of a new-site WSS table address (an issue's address has no table part)."""
    found = _WSS_SLUG.match(slug)
    return int(found.group(1)) if found else None


def wss_table_api_url(slug: str) -> str:
    """A new-site WSS table, from the content API. Built from its checked address only."""
    if wss_table_id(slug) is None:
        raise ValueError(f"Not a WSS table address: {slug!r}")
    return f"{API}/{slug}?lang=en"


WSS_PAGE_URL = BASE + "/WSSView.aspx?Id={page_id}"
WSS_FIRST_KNOWN_ID = 28749  # Reserve Money table, WSS of October 2, 2026, read on RBI's site


def wss_page_url(page_id: int) -> str:
    return WSS_PAGE_URL.format(page_id=page_id)


BULLETIN_PAGE_URL = BASE + "/BS_ViewBulletin.aspx?Id={page_id}"
# Table 4A (forward book) of the RBI Bulletin of November 25, 2026, as on September 30, 2026, read on
# RBI's site. Each month's table sits about 64 to 68 page ids after the month before.
FORWARD_BOOK_KNOWN_ID = 24595

# Template on International Reserves and Foreign Currency Liquidity (SDDS): one release calendar page a
# fiscal year, linking each month's template. 285 is 2026-27, read on RBI's site; when a template is due
# and not on it, the crawl tries the next few ids, where RBI's 2027-28 page should appear.
SDDS_CALENDAR_URL = BASE + "/SDDS_ViewDetails.aspx?ID=7&SDDSID={sdds_id}"
SDDS_CALENDAR_KNOWN_ID = 285
SDDS_TEMPLATE_URL = BASE + "/Bs_sddsviewhtmldetails.aspx?pg={page}"
_SDDS_PAGE = re.compile(r"^IMF\d{6,8}\.html$")


def sdds_calendar_url(sdds_id: int) -> str:
    if not isinstance(sdds_id, int) or isinstance(sdds_id, bool) or sdds_id <= 0:
        raise ValueError(f"SDDS ids are positive integers, got {sdds_id!r}")
    return SDDS_CALENDAR_URL.format(sdds_id=sdds_id)


def sdds_template_url(page: str) -> str:
    """The template's address, built from its page name (never a link copied from a page)."""
    if not _SDDS_PAGE.match(page):
        raise ValueError(f"Not a reserves template page name: {page!r}")
    return SDDS_TEMPLATE_URL.format(page=page)


def bulletin_page_url(page_id: int) -> str:
    if not isinstance(page_id, int) or isinstance(page_id, bool) or page_id <= 0:
        raise ValueError(f"Bulletin page ids are positive integers, got {page_id!r}")
    return BULLETIN_PAGE_URL.format(page_id=page_id)


# Controller General of Accounts: "Union Government Accounts at a Glance", one page per month, for
# the fiscal year to date. July 2026 is MonthAccount/72026/DATA2627.htm (month, year, fiscal years).
CGA_ACCOUNTS_URL = "https://cga.nic.in/writereaddata/MonthAccount/{month}{year}/DATA{fy}.htm"


def cga_accounts_url(month: date) -> str:
    first = month.year if month.month >= 4 else month.year - 1
    return CGA_ACCOUNTS_URL.format(month=month.month, year=month.year, fy=f"{first % 100:02d}{(first + 1) % 100:02d}")


# The IMF's copy of the same reserves template (IRFCL), for the forward book's buckets: see parse/imf.py.
IMF_FORWARD_URL = (
    "https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/IRFCL/+/IND."
    "IRFCLDT2_IRFCL1_SUTM_SHP_USD+IRFCLDT2_IRFCL1_SUTM_IN_LP_USD+IRFCLDT2_IRFCL1_SM1MUT3M_SHP_USD+"
    "IRFCLDT2_IRFCL1_SM1MUT3M_LP_USD+IRFCLDT2_IRFCL1_SM3MUTY_SHP_USD+IRFCLDT2_IRFCL1_SM3MUTY_IN_LP_USD+"
    "IRFCLDT4_IRFCLU96_RMGT1Y_A_USD.*.M"
)
IMF_ACCEPT = "application/vnd.sdmx.data+csv;version=2.0.0"
