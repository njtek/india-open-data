# Data notice

The pages and figures on the `data` branch come from the Reserve Bank of India (https://www.rbi.org.in).
Source: Reserve Bank of India.

RBI's website disclaimer allows its material to be reproduced accurately and without modification,
with appropriate acknowledgement of RBI as the source. Its permission does not cover material marked
as a third party's copyright; such material needs the copyright holder's own permission.

So the `rbi-regs/` and `liquidity/raw/` pages are kept byte for byte as RBI served them. The
`liquidity/parsed/` records are figures read from those pages, with the page each came from.
Nothing here is official: for any decision, read the original on RBI's website.

This project is not affiliated with or endorsed by the Reserve Bank of India.

## Agmarknet mandi prices (`mandi/`)

Source: Agmarknet, Directorate of Marketing and Inspection, Ministry of Agriculture and Farmers Welfare,
published on the Open Government Data Platform India (https://data.gov.in) under the Government Open
Data License - India. Rows are kept as served; `commodity_daily.csv` is computed from them.

## Agmarknet monthly report (`agmarknet/`)

Source: Agmarknet, Directorate of Marketing and Inspection, Ministry of Agriculture and Farmers Welfare
(https://agmarknet.gov.in). `changes.csv` holds changes computed from its state-wise monthly prices.

## Agmarknet arrivals (`agmarknet-arrivals/`)

Source: Agmarknet, Directorate of Marketing and Inspection, Ministry of Agriculture and Farmers Welfare
(https://agmarknet.gov.in). Tonnes are summed from its market-wise monthly arrivals report.

## Exchange rates (`fx/`)

Source: European Central Bank euro reference rates, as served by Frankfurter (https://frankfurter.dev),
converted by it to a US dollar base. They are for information only, not for trading.

## Farm and fuel signals (`agri/`)

- Soil moisture: Copernicus ERA5-Land reanalysis, as served by Open-Meteo (https://open-meteo.com) under
  CC BY 4.0. Monthly means are computed from its daily means.
- Crude oil: Brent from the IMF's Primary Commodity Prices and the rupee from the Federal Reserve's H.10
  release, both as served by FRED, Federal Reserve Bank of St. Louis (https://fred.stlouisfed.org).
  `brent_inr` is computed from them.
- Monsoon rainfall: India Meteorological Department, as published on data.gov.in under the Government
  Open Data License - India.
- Oceanic Nino Index: NOAA Climate Prediction Center (https://www.cpc.ncep.noaa.gov), public domain.

## Gold and silver ETF NAVs (`bullion/`)

Source: Association of Mutual Funds in India (https://www.amfiindia.com), the daily NAVs that each mutual fund
publishes there, with past NAVs as served by mfapi.in (https://www.mfapi.in). They are for information only,
not for trading or for valuing an investment.

## MoSPI CPI and WPI (`mospi/`)

Source: Ministry of Statistics and Programme Implementation, Government of India, eSankhyiki API
(https://api.mospi.gov.in), Consumer Price Index and Wholesale Price Index. The records are kept as MoSPI served
them. Nothing here is official: for any decision, use MoSPI's own releases.

## CAG state accounts (`cag-states/` and the `cag-states-raw` release)

Source: Office of the Comptroller and Auditor General of India and the State Accountants General
(https://cag.gov.in/en/state-accounts-report). CAG's copyright policy allows its material to be reproduced
free of charge, accurately and not in a misleading context, with the source prominently acknowledged; it
does not cover material marked as a third party's copyright. The documents on the release are kept byte for
byte as CAG served them; `text/` is their text and `parsed/` the figures read from it. Nothing here is official: for any decision, read the original on CAG's website.
