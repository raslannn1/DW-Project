# Data quality report (before cleaning)

## WHO Disease Outbreak News (scraped listing)

- articles: **3200**; duplicate URLs: **0**; duplicate titles: **1028**
- dates the explicit formats cannot read: **0** of 3200
- date range: 1996-02-19 00:00:00+00:00 -> 2026-12-04 00:00:00+00:00

| column | missing | missing_% |
|---|---|---|
| title | 0 | 0.0 |
| url | 0 | 0.0 |
| date_raw | 0 | 0.0 |
| source_page | 0 | 0.0 |

### Title parsing

- articles inside the window split into disease + country rows: 321 articles -> 348 rows
- in-window titles that could not be split (known failures): 61

| reason | titles |
|---|---|
| non_country | 27 |
| multi_country_unspecified | 18 |
| no_separator | 16 |

## World Bank country API

- rows: 296 (countries: 217, regional aggregates: 79)
| column | missing | missing_% |
|---|---|---|
| iso3 | 0 | 0.0 |
| iso2 | 0 | 0.0 |
| name | 0 | 0.0 |
| region | 0 | 0.0 |
| income_level | 0 | 0.0 |
| is_aggregate | 0 | 0.0 |

## WHO GHO country dimension

- rows: 234
| column | missing | missing_% |
|---|---|---|
| code | 0 | 0.0 |
| title | 0 | 0.0 |
| region_code | 6 | 2.56 |
| region_title | 6 | 2.56 |

## Numerical Statistics (Final Dataset & Interim)

Summary statistics for key numerical columns across project datasets:

- **outbreaks_country_week.csv** (`total_reports`): min = 1, max = 2, mean = 1.02, median = 1.00, std = 0.13
- **outbreaks_country_week.csv** (`population`): min = 240254, max = 1.46387e+09, mean = 147244257.59, median = 68720337.00, std = 296590806.60
- **cleaned.csv** (`n_countries_in_title`): min = 1, max = 3, mean = 1.15, median = 1.00, std = 0.42
- **gho_indicator.csv** (`numeric_value`): min = 0, max = 940748, mean = 4326.65, median = 31.00, std = 38478.43

Figures: see `reports/figures/` (missing values before/after, distribution before/after).