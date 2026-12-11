 # Global Disease Outbreak Tracker (Project 6)

## 1. Question
Which countries had WHO-reported Disease Outbreak News (cholera, measles, dengue, mpox and other diseases)
in which ISO week between 2020-01-01 and today (UTC), and how does that relate to the country's
World Bank income group? The dataset has one row per country × ISO week, with separate columns for each focus disease (cholera, measles, dengue, mpox) plus `other`, enriched with country name, region and income level.

**Personal twist (set by instructor):** date window **2020-01-01 → today (UTC)**,
focus diseases **cholera, measles, dengue, mpox** (all other diseases are aggregated as `other`).

## 2. Sources
1. **WHO Disease Outbreak News** (scraped like a human visit: listing page 1 rendered in headless Chromium
   (Playwright) — a plain GET returns a JS shell with 0 article links, verified live; the remaining listing
   pages come from the site's own pager endpoint (`$top=40&$skip=40k`), i.e. the exact request the page fires
   when a user clicks "next"; the legacy `/api/news/` endpoint is kept only as a last-resort fallback.
   **Every discovered article URL is then opened and its page cached** in `data/raw/pages/articles/`):
   free-text titles and dates. Defects: the country only exists inside a free-text title,
   61 of the 382 in-window titles (~16%) name no usable country, several date styles.
2. **WHO GHO OData API** (country dimension, 234 rows, actually used for name matching and code validation): WHO's own country names and codes. A second GHO endpoint (indicator **MORT_100**, 10,270 rows, 2020–2024) is fetched and cached to demonstrate the GHO API beyond the country dimension (OData `$filter` on `TimeDim`, `$select`, per-year raw files).
   **The MORT_100 indicator is additional demonstration data only: it is NOT part of the Final Dataset and is NOT used in any figure.** It lives in `data/interim/gho_indicator.csv` (cached raw: `data/raw/gho_indicator_<year>_<date>.json`).
3. **World Bank country API** (296 rows over 3 pages): income level, region and population; 79 of the country
   rows are regional aggregates ("Arab World", "World") mixed with real countries and are removed before merging.

Full evaluation (reliability / readability / cleanliness / longevity, robots.txt, ethics notes and the live
render-verification evidence) is in `reports/source_evaluation.md`.

## 3. How to run
```
pip install -r requirements.txt
# edit config.yaml: user_agent (your email!), window, twist
python -m src.pipeline            # downloads (once) + runs everything
python -m src.pipeline --offline  # re-run from saved raw data, no network
python -m src.pipeline --stage clean --stage dates   # re-run chosen stages from saved interim files
python -m src.pipeline --verify   # re-hash raw files against MANIFEST.csv
```
pytest                            # unit + end-to-end tests (see below for collected vs executed)
```

**Tests.** **116 tests are collected** (`pytest -q --co`): 48 text, 32 manifest, 13 HTML parsing,
8 fix verification, 6 live Playwright, 6 cleaning, 2 dates, 1 pipeline smoke. How many of them
execute depends on the environment:

- **With Playwright Chromium installed** (this machine, after `python -m playwright install chromium`):
  all 116 execute and **116 passed, 0 failed, 0 skipped** (`pytest -q -rs`).
- **Without Chromium**: the 6 live tests in `tests/test_playwright_scraping.py` are **skipped** with
  reason `playwright chromium not installed`, giving **110 passed + 6 skipped = 116** — every
  collected test is accounted for. The other 110 tests need neither the browser nor the network
  (verified with `pytest -q -rs --ignore=tests/test_playwright_scraping.py`).

The 6 Playwright tests drive a real headless browser against the live WHO website and are the only
tests that touch the network. Skipped tests are reported as skipped, never as passed.
```
No API keys needed. One command (`python -m src.pipeline --offline`) reproduces the whole dataset from the
saved raw files; the final row count and columns match section 4.

### Fresh-environment setup (Playwright)
`playwright` (the Python package) is in `requirements.txt`, but the **Chromium browser binary** must be
installed separately once per machine:
```
python -m playwright install chromium
```
Without it the 6 tests in `tests/test_playwright_scraping.py` (which drive a real headless browser
against the live WHO site) are skipped, and `python -m src.pipeline` in HTML mode cannot render listing
page 1. Everything else (the other 110 tests, the offline pipeline, the JSON fallback mode) works without
Chromium. The tests skip honestly with `playwright chromium not installed` — they are never counted as passed.

## 4. Row counts

| item | rows |
|---|---|
| WHO DON listing (raw articles) | 3200 |
| rejected at dates (articles: outside window / invalid / future) | 2818 |
| rejected at parse (articles whose title gives no country row) | 61 |
| + rows added by splitting multi-country titles | +27 |
| rejected at clean (country name not matched / duplicate) | 10 |
| final report-country rows | 338 |
| final country-week rows (dataset) | 332 |
| final columns | 18 |

Reconciliation: 3200 + 27 = 2818 + 61 + 10 + 338 = **3227 = 3227 → OK** (see `reports/validation_report.md`).

## 5. Key cleaning decisions
1. **Counts = distinct reports, not countries** — a 3-country report counts once in global totals but once in
   each named country's row (`transform.py`); keeps the weekly table honest about publication counts.
2. **Titles that cannot be split are rejected with a reason, never guessed** — 61 in-window titles are in
   `data/rejected/rejected_parse.csv` and `reports/known_failures.csv` (27 non-country, 18 multi-country
   without naming one, 16 no separator).
3. **Country matching order: exception table → exact → fuzzy (threshold 90) → reject** — every fuzzy and
   unmatched candidate is written to `reports/country_match_review.csv` for manual review.
4. **World Bank regional aggregates removed before merging** (79 rows) — otherwise "World" would appear as a country.
5. **ISO year + ISO week used together** — 30 December can belong to week 1 of the next ISO year
   (`dates.add_iso_week`); the `iso_year_week_consistent` check proves it.
6. **Missing income level is labelled, not imputed** — countries not in the World Bank list get
   `income_level = "Not in World Bank country list"` instead of NaN.
7. **Explicit date formats only** (`%d %B %Y` and ISO8601) — anything unparseable becomes a rejected row, never a guess.

## 6. Figures
Six pandas figures, produced by the pipeline into `reports/figures/`; one finding each (full notes in
`reports/visualization_notes.md`):
1. **Reports per week (line):** WHO DON is sporadic — median week has 1 report, 158 of 362 weeks have none, max 6 (week of 2022-04-25).
2. **Top 10 diseases (barh):** Ebola virus disease leads (64 reports); counts are reports, not affected people.
3. **Reports by income group (bar):** low-income countries have the most reports (116).
4. **Missing values before/after cleaning (barh):** Before cleaning `country_code` is missing in 2.9% of rows at country-row level; after cleaning those rows are rejected; the final dataset has missing values in `country_name`, `iso2`, `region`, `population`, `population_year` for countries the World Bank does not list (French Guiana, Mayotte, Réunion).
5. **Reports per week before/after (histogram):** over the same 362 weeks the mean falls 1.06 → 0.87 and
   empty weeks rise 130 → 158; the gap is reports whose title names no usable country.
6. **Merge outcome (bar):** 326 weekly rows matched a World Bank country, 6 did not, 134 countries never appear.

## 7. Limitations
- The data measures **WHO's publishing activity, not disease burden**: reports ≠ cases, deaths are not counted,
  and a long outbreak produces many sequential update reports.
- WHO publishes DON items selectively — absence of a report is not absence of an outbreak.
- Titles are the only structured source of country and disease; 61 of the 382 in-window titles (~16%)
  cannot be split into a country row (kept as rejected with reasons, not guessed).
- Scraping depends on WHO's undocumented pager endpoint (`/api/emergencies/diseaseoutbreaknews` with `$skip`)
  and on the rendered DOM of page 1; a redesign could break both. Raw snapshots + manifest hashes make the
  dataset reproducible offline regardless.
- Page-1 rendering needs Playwright Chromium (~headless browser); plain HTTP requests see only a JS shell
  with zero article links (verified and documented in `reports/source_evaluation.md`).
- Income group is the *current* World Bank classification, not the one in force when each report was published.
- French Guiana, Mayotte and Réunion are WHO GHO codes but not World Bank "countries" — they stay in the data
  with `country_in_wb = False`.

## 8. Team Roles

| Role | Member | Responsibilities |
|---|---|---|
| **1. Files & Profiling Lead** | Yossief Mamdouh | Source evaluation, raw snapshots, manifest, reading downloaded files, data quality report |
| **2. API & Integration Lead** | Mohamed Zakaria | API fetching (WHO, World Bank), pagination, timeouts, retries, merging sources, integration report |
| **3. Scraping & Text Lead** | Yossief Mamdouh | Ethical scraper with cached pages, Arabic normalization, keywords, regex |
| **4. Cleaning Lead** | Mohamed Nasser | Missing-value policy, deduplication, fuzzy matching, change log, rejected rows |
| **5. Dates & Transformation Lead** | Shorouk Hany | Dates and time zones, ISO week calculation, reshaping, aggregation, figure generation |
| **6. Validation & Publishing Lead** | Saif Eldin Sayed | Validation checks, logging, config, one-command pipeline, schedule plan, README, final dataset |
