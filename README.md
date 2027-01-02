# india-open-data

Open mirrors of public Reserve Bank of India pages, Agmarknet mandi prices and CAG's state accounts, and the
records parsed from them, refreshed by GitHub Actions. The code is MIT licensed. The data belongs to its sources:
see [DATA_NOTICE.md](DATA_NOTICE.md).

## Datasets

All live on the `data` branch, which holds only the newest copy (it is rebuilt as one commit on
every run, so the repository does not grow with each day's list pages).

| Folder | What | When (IST) |
|-|-|-|
| `rbi-regs/` | RBI notifications, Master Directions (groups 403 and 419), draft directions, drafts, FAQs and the withdrawn-circulars list, for commercial banks, from 2016 | 06:17 daily, backup 10:47 |
| `liquidity/` | Money Market Operations, T-bill and G-sec calendars, FX swaps, G-sec buybacks and switches, RBI's surplus transfer, WSS tables, Bulletin forward-book pages and the monthly reserves template (SDDS) from RBI, and CGA's monthly Union Government accounts, from April 2016 | 10:33 Monday to Saturday, backup 13:03 |
| `fx/` | Exchange rates per US dollar (Frankfurter, ECB reference rates), from November 2026 | 21:37 Monday to Friday, backup 06:37 next day |
| `inr/` | RBI's net forward position (IMF copy of RBI's reserves template, from 2007) and NSDL's monthly FPI net investment (from 2002), for FXForecaster's USD/INR models | 23:37 Sunday, backup 04:37 Monday |
| `mandi/` | Agmarknet daily wholesale (mandi) prices from data.gov.in, every market row, from December 2026 | 13:17 and 20:47 daily |
| `agri/` | ERA5-Land soil moisture at 22 points in the main growing areas of the CPI crops (Open-Meteo, from 2000), Brent crude in US dollars and rupees (FRED, from 2000), IMD June-September rainfall 1901-2019 and NOAA's Oceanic Nino Index from 1950, for PricePulseIndia's CPI forecast | 08:17 Saturday, backup 12:47 |
| `bullion/` | Gold and silver prices in India, from the NAVs of gold and silver ETFs (AMFI), from each ETF's start | 23:07 Monday to Friday, backup 07:37 next day |
| `agmarknet/` | Agmarknet's monthly state-wise wholesale price changes for food items without another daily feed (edible oils, sugar, atta, ghee, fish, eggs and others), from January 2023 | 13:37 daily |
| `agmarknet-arrivals/` | Agmarknet's monthly mandi arrivals (tonnes) for onion, potato and tomato in the main districts, from January 2018 | 15:07 daily |
| `mospi/` | MoSPI's CPI (2012=100 groups and items for 11 years, states for recent years, WPI back to 1994 on its old bases, 2024=100 series from 2025) and WPI (2022-23=100), as PricePulseIndia's forecast build asks for them | 09:47 on the 13th and 15th of each month |
| `mospi-nas/` | MoSPI's National Accounts: GDP, GVA by industry and 20 other national indicators, annual, on the 2022-23 base (current series and back series) and the old 2011-12 base; GDP and GVA by quarter on the 2022-23 base | 11:07 on the 5th of March, June, September and December |
| `cag-states/` | CAG's Monthly Key Indicators for 31 states and UTs (Budget Estimate and actual to date for receipts, spending and deficits), from 2009-10 | 09:50 on the 27th of each month (started by the njtek/app-job-trigger Worker) |

Each folder has a `status.json`: `finished_at` (UTC), and `ok`, which is true only when the run
read every list and page it meant to. Readers should check it before trusting the day's data.

Nothing a puller reads is thrown away. Besides its tidy tables, a folder keeps the answers they are computed
from, one gzipped file per distinct answer, so a revised figure keeps its earlier version
(`indiaopendata/raw.py`): `raw/` in `agmarknet/`, `agmarknet-arrivals/`, `fx/`, `inr/` and `agri/`;
`vintages/` in `mospi/`; `versions/` and `filter-versions/` in `mospi-nas/`; `revised/` in `mandi/`; and
`page-versions/` in `cag-states/`.

### `rbi-regs/`

- `pages/<key>/index.json` and one `.html` file per distinct version of the page, exactly as RBI served it.
  `<key>` is the first 32 hex digits of the SHA-256 of the page address (or, for a notifications
  year list, of `notifications:<year>:0`). The newest version is the last entry in `index.json`.
- `listed.json`: for each list, the dates each page has carried on it. A Master Direction is read
  again when its date changes, because RBI amends it in place.
- List pages keep their newest copy here; each earlier copy moves to the yearly `rbi-list-pages-<year>` release
  (one zip per dataset and run, with an `entries-*.jsonl` naming each file's page). Documents keep every version here.

### `liquidity/`

- `raw/<key>/`: the same page layout, for press releases, WSS, Bulletin and reserves template pages.
  Earlier copies of the press release lists go to the same `rbi-list-pages-<year>` release (`liquidity_*.zip`).
- `parsed/*.jsonl`: one JSON record per line (money market operations, auctions, calendars, swaps,
  WSS tables, forward books, G-sec outstanding). `gsec_buyback`, `gsec_switch` and `rbi_surplus`
  keep each notice's date, title, text, rupee amounts and dates, for the Centre's cash at RBI.
  `cga_accounts` holds CGA's Union Government Accounts at a Glance for each month: Budget Estimate,
  actual to date and share of the Budget Estimate for receipts, spending, the deficits, market
  borrowing and the cash balance. `sdds_forward_book` holds RBI's net forward position by maturity
  (up to 1 month, 1 to 3 months, 3 months to 1 year, and over 1 year from memo item 1(f), US$ million)
  from the reserves template, about four weeks before the same figures reach the Bulletin's `forward_book`.
  `money_balance_sheet`, `money_reserve_money` and `money_money_stock` hold every main line of three WSS tables
  (RBI's Liabilities and Assets, Reserve Money, Money Stock), with the figures a year earlier and, for the last
  two, two years earlier and on the last March 31. Money stock levels include the July 2023 merger of HDFC on every date. The first page RBI printed for a date is kept.
  `gsec_calendar` weeks also list the calendar's security-wise allocation (`parts`, such as `["3 Year", 9000]`).
  `sdl_calendar`, `sdl_notice` and `sdl_result` (from `sdl.yml`, 10:50 Monday to Saturday) hold State Government
  Securities: each quarterly calendar's auction dates with each State's or UT's tentative amount (and maturity
  bucket where given; from 2026-27 read from the PDF annexes, kept under `raw-pdf/`), the weekly notices of the
  last three weeks, and every weekly result since April 2016 with each loan's accepted amount and maturity date
  (a new loan: settlement on the next weekday plus its tenor; a re-issue: its first issue date in the year its
  name gives). `sdl_seen` lists the releases read. `sdl_outstanding` holds RBI's list of State Government Securities
  outstanding (every loan's ISIN, issue and maturity date and amount), read from CSV copies in `dataupload/sdl_outstanding/`
  (named by the list's date; RBI's own file is shown to GitHub's machines as a bot check). `market_borrowings` holds
  RBI's market borrowings table (WSS Table 14): the Centre's and States' gross and net borrowing so far in each fiscal
  year, week by week since 2011-12 (repaid = gross less net), read from CSV copies in `dataupload/market_borrowings/`.

### `fx/`

- `usd_daily.csv`: one row per business day, one column per currency (units per 1 USD). Each run adds
  only the newest days.

### `agri/`

- `soil_moisture.csv`: `month`, `state`, `sm_0_7cm`, `sm_7_28cm`, `model`: monthly mean volumetric soil moisture (m3/m3)
  of the top two ERA5-Land layers (one model for every year, as Open-Meteo advises for multi-decade data) at points in the main growing areas of wheat, gram, tur, mustard, onion, potato and tomato
  (`state` names the state and area, such as `maharashtra_marathwada`; 22 points across Punjab, Haryana, Uttar Pradesh,
  Madhya Pradesh, Rajasthan, Gujarat, Maharashtra, Karnataka, Telangana, Andhra Pradesh, Tamil Nadu, Bihar, West Bengal
  and Odisha). A new point reads its whole history from 2000. The last three months are re-read each run, because ERA5 lags and is revised.
  Data from Open-Meteo's archive, CC BY 4.0.
- `crude.csv`: `month`, `brent_usd` (IMF monthly Brent, US$/bbl), `usd_inr` (Federal Reserve H.10, Rs per US$) and
  `brent_inr` (their product, Rs/bbl). India's crude basket tracks Brent within a few dollars. Rewritten whole each run.
- `monsoon_jjas.csv`: `year`, `jun`, `jul`, `aug`, `sep`, `jun_sep`: IMD all-India area-weighted rainfall in mm,
  1901-2019 (data.gov.in). Read once; later years are in IMD's end-of-season statements.
- `oni.csv`: `season` (three-month season, `DJF` to `NDJ`), `year`, `total` and `anom` (degrees C): NOAA CPC's
  Oceanic Nino Index from 1950. Rewritten whole each run (NOAA revises recent seasons).

### `inr/`

- `forward_book.csv`: month end, US$ million, short positions negative. `short_1y`, `long_1y`, `net_1y`: forwards
  and futures due within a year (template section II); `over_1y`: due after a year (memorandum section, the
  same figure as `liquidity/parsed/sdds_forward_book.jsonl`'s `over_1y`); `net_total`: both. From the IMF's
  IRFCL dataset (api.imf.org, no key), rewritten whole each run because the IMF revises it.
- `fpi_monthly.csv`: net FPI investment by calendar month, INR crore: `equity`, `debt` (General Limit, VRR and FAR
  routes), `total` (every route, mutual funds and AIFs included). The current month is partial; `up_to` gives
  the last day it covers. From NSDL's calendar-year reports; later runs re-read this year and last.

### `mandi/`

- `raw/YYYY/YYYY-MM-DD.csv.gz`: every market row for that arrival date (state, district, market, commodity,
  variety, grade, min, max and modal price in Rs per quintal), as data.gov.in served it.
- `revised/YYYY/YYYY-MM-DD.csv.gz`: an earlier copy of a market row whose prices data.gov.in later changed,
  with `replaced_at`.
- `commodity_daily.csv`: per date and commodity, the number of markets and the median and mean modal price.
- data.gov.in serves only the current day, so history starts with the first run and grows daily.
  The workflow needs a free data.gov.in key in the `DATA_GOV_API_KEY` repository secret.

### `bullion/`

- `etf_daily.csv`: date, metal (`gold` or `silver`), AMFI scheme code and name, NAV (Rs per unit), for every
  ETF that holds the metal itself (funds of funds and savings funds are left out).
- `monthly.csv`: per month and metal, `change_pct`, the median over ETFs of the log-% change in the month's
  mean NAV on the previous month's, with the number of ETFs and trading days. The running month is month to date.
- Daily NAVs come from AMFI's `NAVAll.txt`. An ETF's history (first seen, or after a gap of more than five
  days) comes once from mfapi.in, a keyless copy of AMFI's NAV history.

### `mospi/`

- `pages/<endpoint>_<key>.json.gz`: every record of one MoSPI API request (api.mospi.gov.in), all pages joined,
  as MoSPI served it. `<key>` is the hash PricePulseIndia's MoSPI client gives that request in its disk cache,
  so its build can read these files as its cache and skip MoSPI.
- WPI includes the 2011-12=100 series from 2015 and the 2022-23=100 series from 2023, so the two can be linked.
- `index.json`: per file, the endpoint, query, record count and when it was read.
- `vintages/<endpoint>_<key>/<read time>.json.gz`: the earlier answer to a request, kept when MoSPI's answer changed.
- Years before last year are read once (the 2012=100 series is final); requests that include this year or last
  year are read again on every run.

### `mospi-nas/`

- `pages/nas_<base>_<series>_<frequency>_<indicator>.json.gz`: every record of one MoSPI NAS API request
  (`/api/nas/getNASData`), all pages joined, as MoSPI served it. Indicator codes follow MoSPI (1 GVA, 5 GDP,
  9 GFCF, 10 PFCE, 11 GFCE ...). A base and series MoSPI does not serve has no page; `status.json` notes it.
- `filters/<base>_<series>_<indicator>.json`: the years, industries and revision stages MoSPI lists for that request.
- `versions/`: an earlier copy of a page, kept when MoSPI's answer changed.
- `filter-versions/`: every distinct filter list.

### `agmarknet/`

- `changes.csv`: month, commodity, Agmarknet commodity id, `change_pct` (median over states priced in both
  months of the log-% change on the month before), `yoy_pct` (the same on a year earlier, as a %), `states`.
  The running month is month to date.
- From Agmarknet 2.0's monthly state-wise report (api.agmarknet.gov.in, no key). The first run reads every month
  from January 2023; later runs read the last two months again.
- `raw/`: every report as served (the state-wise prices behind `changes.csv`) and the filter list.

### `agmarknet-arrivals/`

- `monthly.csv`: month, commodity (onion, potato, tomato), `yoy_pct` (panel arrivals on a year earlier, over
  markets that reported both months), `districts`, `tonnes`. A month appears once every panel district is read.
- `district_months.csv`: the same per district (`now_t`, `ago_t`, `all_t` tonnes, `markets`).
- `districts.json`: the panel, the districts that held most arrivals in the newest month and a year before it
  (up to 15, until 80%).
- From Agmarknet 2.0's market-wise monthly arrivals report (api.agmarknet.gov.in, no key), which answers one
  district at a time. Requests go one a second (the report refuses bursts). The first runs fill January 2018 onwards within a
  45-minute budget each; later runs read
  the last two finished months again.
- `raw/`: every report as served (the market-wise tonnes behind the district sums), the panel's sample reports
  and district lists.

### `cag-states/`

- `documents.jsonl`: every document on CAG's State Accounts Report page, current and archive, for every state:
  tab (`mki` Monthly Key Indicators, `aag` Accounts at a Glance, `finance`, `appropriation`, `faaa`), fiscal year,
  label as printed, address. Monthly Key Indicators are fetched; the other tabs are listed only.
- The source files are kept byte for byte on the [`cag-states-raw`](../../releases/tag/cag-states-raw) release,
  one zip per state, tab and fiscal year (`asset` in `documents.jsonl`; `path` is the file inside the zip and
  under `<state>/<tab>/<fiscal year>/`). Their text is in `text/`, at the same path with `.txt.gz`.
- `parsed/mki.jsonl`: one record per state and report: `month`, `report` (`monthly`, `march_pre`, `march_sup`,
  `march`) and `items`, each line of the first table as `{"be", "actual"}` in rupees crore. Items: revenue
  receipts and their parts (tax revenue, GST, stamps, land revenue, sales tax, state excise, share of Union taxes,
  other taxes, non-tax revenue, grants), capital receipts (loan recoveries, other receipts, borrowings), revenue
  spending (interest, salaries, pension, subsidy, the rest), capital spending, spending by sector (general,
  social, economic; revenue and capital), loans and advances, and the revenue, fiscal and primary balances.
  Lines the parser does not name are kept under `other`.
- Each run fetches up to 2,000 new files, year-end reports first. States post a month's report about four weeks
  after it ends, mostly between the 13th and the 23rd, so the run on the 27th picks most of them up.
- These are CAG's monthly figures, before audit; the audited Finance Accounts can differ.

## Reading the data

One file over HTTPS, no token needed:

```bash
curl -fsSL https://raw.githubusercontent.com/NishantJh/india-open-data/data/liquidity/status.json
```

One folder, without downloading the rest:

```bash
git clone --depth 1 --filter=blob:none --sparse --branch data https://github.com/NishantJh/india-open-data
cd india-open-data && git sparse-checkout set liquidity/parsed
```

## Run it yourself

```bash
pip install -e ".[dev]"
python -m indiaopendata.rbiregs.mirror --out mirror/rbi-regs --back-to 2025 --docs 5
python -m indiaopendata.liquidity.crawl --data mirror/liquidity --max-releases 5
DATA_GOV_API_KEY=... python -m indiaopendata.mandi.pull --data mirror/mandi
python -m indiaopendata.cagstates.crawl --data mirror/cag-states --raw raw-new --states 64 --max-docs 5
python -m indiaopendata.cagstates.mki --data mirror/cag-states
pytest -q
```

The crawlers are polite: one request every 2.5 seconds, a clear user agent, retries with backoff,
and every page is fetched once unless RBI changes it.
