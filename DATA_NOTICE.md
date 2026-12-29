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

## Exchange rates (`fx/`)

Source: European Central Bank euro reference rates, as served by Frankfurter (https://frankfurter.dev),
converted by it to a US dollar base. They are for information only, not for trading.
