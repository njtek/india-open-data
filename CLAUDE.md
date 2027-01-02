# india-open-data

Read [CODEQUALITY.md](CODEQUALITY.md) before you plan work. This repository is public.

- `indiaopendata/rbiregs/mirror.py`: mirrors RBI regulation pages (cache layout of `fetch.py`); `listed.json`, `status.json`.
- `indiaopendata/rbiregs/`: fetcher, list and page parsers and bank-scope tags, shared with RBIRegHelper (keep in step).
- `indiaopendata/liquidity/`: crawler, parsers and JSONL store, shared with LiquidityLens (keep in step); `finish.py` writes `status.json`.
- `indiaopendata/liquidity/sdl.py`: State Government Securities calendar (PDF annexes from 2026-27), notices and results since 2016, and the SDL outstanding lists saved by hand in `dataupload/sdl_outstanding/` (RBI's file is behind a bot check for runners) and RBI's market borrowings table (WSS Table 14) saved by hand in `dataupload/market_borrowings/`, into `liquidity/parsed/sdl_*.jsonl` (`sdl.yml`, read by LiquidityLens's auction pages).
- `indiaopendata/mandi/pull.py`: data.gov.in Agmarknet daily snapshot into `mandi/` (read by PricePulseIndia).
- `indiaopendata/agmarknet/pull.py`: Agmarknet 2.0 monthly state-wise report for extra CPI food items into `agmarknet/` (read by PricePulseIndia).
- `indiaopendata/agmarknet/arrivals.py`: Agmarknet 2.0 monthly mandi arrivals for onion, potato, tomato (district panel) into `agmarknet-arrivals/` (read by PricePulseIndia).
- `indiaopendata/fx/pull.py`: Frankfurter daily USD rates into `fx/` (for FXForecaster).
- `indiaopendata/bullion/pull.py`: gold and silver ETF NAVs (AMFI, mfapi.in history) into `bullion/` (read by PricePulseIndia).
- `indiaopendata/mospi/pull.py`: MoSPI CPI and WPI API pages, keyed like PricePulseIndia's MoSPI cache, into `mospi/` (keep its request plan in step with PricePulseIndia's build).
- `indiaopendata/mospi/nas.py`: MoSPI National Accounts API (22 national indicators, 2022-23 base current and back series, old 2011-12 base) into `mospi-nas/` (read by BudgetAnalysis).
- `indiaopendata/inr/pull.py`: RBI forward book (IMF IRFCL) and NSDL monthly FPI flows into `inr/` (for FXForecaster).
- `indiaopendata/agri/pull.py`: ERA5-Land soil moisture (Open-Meteo), Brent in rupees (FRED), IMD monsoon 1901-2019 (data.gov.in) and ONI (NOAA) into `agri/`; no CWC reservoir figures (CWC does not allow republishing) (for PricePulseIndia).
- `indiaopendata/cagstates/`: CAG State Accounts Report into `cag-states/`: `crawl.py` (pages, documents, text), `mki.py` (Monthly Key Indicators table). Source files go to the `cag-states-raw` release via `scripts/cag_raw_release.sh`.
- `indiaopendata/raw.py`: `keep()` saves each distinct answer a puller reads (gzipped, versioned); use it in every new puller so nothing read is thrown away.
- `indiaopendata/prune.py`: moves old copies of list pages to an archive folder; `scripts/archive_release.sh` puts it on the yearly `rbi-list-pages-<year>` release before the data branch is published.
- `scripts/data_branch.sh`: check out and publish the single-commit `data` branch; refuses a publish that loses files.
- Workflows: `rbi-regs.yml`, `liquidity.yml`, `sdl.yml`, `mandi.yml`, `fx.yml`, `inr.yml`, `agri.yml`, `bullion.yml`, `agmarknet.yml`, `arrivals.yml`, `cag-states.yml`, `mospi.yml`, `mospi-nas.yml` (share the `data-branch` concurrency group; `mospi.yml` and `arrivals.yml` only for their publish jobs), `ci.yml`.

Test: `pip install -e ".[dev]" && ruff check . && ruff format --check . && pytest -q`
