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

## Exchange rates (`fx/`)

Source: European Central Bank euro reference rates, as served by Frankfurter (https://frankfurter.dev),
converted by it to a US dollar base. They are for information only, not for trading.

## CAG state accounts (`cag-states/` and the `cag-states-raw` release)

Source: Office of the Comptroller and Auditor General of India and the State Accountants General
(https://cag.gov.in/en/state-accounts-report). CAG's copyright policy allows its material to be reproduced
free of charge, accurately and not in a misleading context, with the source prominently acknowledged; it
does not cover material marked as a third party's copyright. The documents on the release are kept byte for
byte as CAG served them; `text/` is their text, `parsed/` the figures read from it and `derived/` figures
computed from those. Nothing here is official: for any decision, read the original on CAG's website.
