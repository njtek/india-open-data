# india-open-data

Read [CODEQUALITY.md](CODEQUALITY.md) before you plan work. This repository is public.

- `indiaopendata/rbiregs/mirror.py`: mirrors RBI regulation pages (cache layout of `fetch.py`); `listed.json`, `status.json`.
- `indiaopendata/rbiregs/`: fetcher, list and page parsers and bank-scope tags, shared with RBIRegHelper (keep in step).
- `indiaopendata/liquidity/`: crawler, parsers and JSONL store, shared with LiquidityLens (keep in step); `finish.py` writes `status.json`.
- `indiaopendata/mandi/pull.py`: data.gov.in Agmarknet daily snapshot into `mandi/` (read by PricePulseIndia).
- `indiaopendata/fx/pull.py`: Frankfurter daily USD rates into `fx/` (for FXForecaster).
- `indiaopendata/filings/pull.py`: NSE filings into `filings/`, encrypted with `FILINGS_KEY` (read by CorpFXFlows).
- `indiaopendata/prune.py`: keeps only the newest copy of list pages.
- `scripts/data_branch.sh`: check out and publish the single-commit `data` branch; refuses a publish that loses files.
- Workflows: `rbi-regs.yml`, `liquidity.yml`, `mandi.yml`, `fx.yml`, `filings.yml` (share the `data-branch` concurrency group), `ci.yml`.

Test: `pip install -e ".[dev]" && ruff check . && ruff format --check . && pytest -q`
