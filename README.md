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
| `agri/` | ERA5 soil moisture at one point in each main rabi state (Open-Meteo, from 2000), Brent crude in US dollars and rupees (FRED, from 2000) and CWC weekly reservoir storage (from April 2026), for PricePulseIndia's CPI forecast | 08:17 Saturday, backup 12:47 |
| `bullion/` | Gold and silver prices in India, from the NAVs of gold and silver ETFs (AMFI), from each ETF's start | 23:07 Monday to Friday, backup 07:37 next day |
| `agmarknet/` | Agmarknet's monthly state-wise wholesale price changes for food items without another daily feed (edible oils, sugar, atta, ghee, fish, eggs and others), from January 2023 | 13:37 daily |
| `cag-states/` | CAG's Monthly Key Indicators for 31 states and UTs (Budget Estimate and actual to date for receipts, spending and deficits), from 2009-10, and each state's revenue forecast errors | 10:17 Monday |

Each folder has a `status.json`: `finished_at` (UTC), and `ok`, which is true only when the run
read every list and page it meant to. Readers should check it before trusting the day's data.

### `rbi-regs/`

- `pages/<key>/index.json` and one `.html` file per distinct version of the page, exactly as RBI served it.
  `<key>` is the first 32 hex digits of the SHA-256 of the page address (or, for a notifications
  year list, of `notifications:<year>:0`). The newest version is the last entry in `index.json`.
- `listed.json`: for each list, the dates each page has carried on it. A Master Direction is read
  again when its date changes, because RBI amends it in place.
- List pages keep only their newest copy. Documents keep every version.

### `liquidity/`

- `raw/<key>/`: the same page layout, for press releases, WSS, Bulletin and reserves template pages.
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

### `fx/`

- `usd_daily.csv`: one row per business day, one column per currency (units per 1 USD). Each run adds
  only the newest days.

### `agri/`

- `soil_moisture.csv`: `month`, `state`, `sm_0_7cm`, `sm_7_28cm`: monthly mean volumetric soil moisture (m3/m3) of the
  top two ERA5 layers at one point per state (Punjab, Haryana, west and east Uttar Pradesh, Madhya Pradesh, Rajasthan,
  Gujarat, Maharashtra, Bihar, West Bengal). The last three months are re-read each run, because ERA5 lags and is revised.
  Data from Open-Meteo's archive, CC BY 4.0.
- `crude.csv`: `month`, `brent_usd` (IMF monthly Brent, US$/bbl), `usd_inr` (Federal Reserve H.10, Rs per US$) and
  `brent_inr` (their product, Rs/bbl). India's crude basket tracks Brent within a few dollars. Rewritten whole each run.
- `reservoirs.csv`: one row per bulletin and region (`northern`, `eastern`, `western`, `central`, `southern`, `all_india`):
  number of reservoirs, live capacity, live storage now, a year ago and the 10-year normal, all in BCM, from Table-01
  of the Central Water Commission's weekly bulletin. Bulletin addresses end in a running number, so each run tries the
  days after the last bulletin kept with the next few numbers.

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

### `agmarknet/`

- `changes.csv`: month, commodity, Agmarknet commodity id, `change_pct` (median over states priced in both
  months of the log-% change on the month before), `yoy_pct` (the same on a year earlier, as a %), `states`.
  The running month is month to date.
- From Agmarknet 2.0's monthly state-wise report (api.agmarknet.gov.in, no key). The first run reads every month
  from January 2023; later runs read the last two months again.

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
- `derived/forecast_errors.csv`: per state, year and revenue line, Budget Estimate, full-year actual (latest
  March report: supplementary if issued, else preliminary) and `error_pct` = (actual - BE) / BE x 100.
- `derived/forecast_scores.csv`: per state and revenue line: years, bias (mean error), mean absolute error,
  spread (standard deviation) and worst miss, ranked by mean absolute error, without 2020-21.
- `derived/quality_by_year.csv`: per state and year, from the year-end actuals: own revenue share, grant share,
  tax spread (how evenly own tax comes from GST, stamps, land revenue, sales tax, excise and other taxes), capex
  share of spending, committed spending (salaries, pension, interest) and interest as shares of revenue receipts,
  subsidies as a share of revenue spending, capex over the fiscal deficit and capex actual over budget.
- `derived/quality_scores.csv`: per state, those measures averaged from 2018-19 (when CAG's reports start printing
  the line items), own tax growth over the same years, each as a percentile among states (100 = best), and a
  `revenue_score` and `spending_score` with ranks. Own revenue share carries half the revenue score.
- Each run fetches up to 1,300 new files, year-end reports first, so the first weeks fill in the history.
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
python -m indiaopendata.cagstates.mki --data mirror/cag-states && python -m indiaopendata.cagstates.score --data mirror/cag-states
pytest -q
```

The crawlers are polite: one request every 2.5 seconds, a clear user agent, retries with backoff,
and every page is fetched once unless RBI changes it.
