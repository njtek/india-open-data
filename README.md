# india-open-data

Open mirrors of public Reserve Bank of India pages and Agmarknet mandi prices, and the records parsed
from them, refreshed every day by GitHub Actions. The code is MIT licensed. The data is RBI's: see [DATA_NOTICE.md](DATA_NOTICE.md).

## Datasets

All live on the `data` branch, which holds only the newest copy (it is rebuilt as one commit on
every run, so the repository does not grow with each day's list pages).

| Folder | What | When (IST) |
|-|-|-|
| `rbi-regs/` | RBI notifications, Master Directions (groups 403 and 419), draft directions, drafts, FAQs and the withdrawn-circulars list, for commercial banks, from 2016 | 06:17 daily, backup 10:47 |
| `liquidity/` | Money Market Operations, T-bill and G-sec calendars, FX swaps, G-sec buybacks and switches, RBI's surplus transfer, WSS tables, Bulletin forward-book pages and the monthly reserves template (SDDS) from RBI, and CGA's monthly Union Government accounts, from April 2016 | 10:33 Monday to Saturday, backup 13:03 |
| `fx/` | Exchange rates per US dollar (Frankfurter, ECB reference rates), from November 2026 | 21:37 Monday to Friday, backup 06:37 next day |
| `filings/` | Encrypted NSE filings that may move foreign currency, for a private study | 09:03 to 23:33 every 3 hours |
| `mandi/` | Agmarknet daily wholesale (mandi) prices from data.gov.in, every market row, from December 2026 | 13:17 and 20:47 daily |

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
  (up to 1 month, 1 to 3 months, 3 months to 1 year, US$ million) from the reserves template, about
  four weeks before the same figures reach the Bulletin's `forward_book`.

### `fx/`

- `usd_daily.csv`: one row per business day, one column per currency (units per 1 USD). Each run adds
  only the newest days.

### `filings/`

- `YYYY-MM.jsonl.gz.enc` and `holdings.json.gz.enc`: encrypted, because NSE's terms do not allow republishing.
  Only the holder of the `FILINGS_KEY` repository secret can read them.

### `mandi/`

- `raw/YYYY/YYYY-MM-DD.csv.gz`: every market row for that arrival date (state, district, market, commodity,
  variety, grade, min, max and modal price in Rs per quintal), as data.gov.in served it.
- `commodity_daily.csv`: per date and commodity, the number of markets and the median and mean modal price.
- data.gov.in serves only the current day, so history starts with the first run and grows daily.
  The workflow needs a free data.gov.in key in the `DATA_GOV_API_KEY` repository secret.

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
pytest -q
```

The crawlers are polite: one request every 2.5 seconds, a clear user agent, retries with backoff,
and every page is fetched once unless RBI changes it.
