# Integration report

## Main merge: weekly table <- World Bank country master

- Key: `country_code` (ISO3). Left side: many rows per country (one per week). Right side: one row per country.
- Cardinality enforced with `validate='many_to_one'` (pandas raises if the master has a duplicated key).
- Regional aggregates removed before merging: **79** (e.g. 'Arab World', 'World').
- Rows before: **332**, rows after: **332** (must be equal).

| merge outcome | count |
|---|---|
| both (matched) | 326 |
| left_only (reports, no WB country) | 6 |
| right_only (WB countries with no reports) | 134 |

## Secondary merge: report-level rows <- master

- rows before 338, after 338, matched 332, left_only 6.

## Country codes that did not match the World Bank master

GUF, MYT, REU