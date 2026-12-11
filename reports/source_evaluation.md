# Source evaluation

Four criteria per source: **reliability** (who publishes it, can the numbers be trusted), **readability**
(how easy it is to parse), **cleanliness** (defects we met), **longevity** (will the access method keep working).
Numbers below come from this project's own runs (see `logs/pipeline.log`, `reports/data_quality_report.md`).

| Source | Reliability | Readability | Cleanliness | Longevity |
|---|---|---|---|---|
| WHO Disease Outbreak News (browser-rendered listing page 1 + the site's own pager endpoint for the rest) | High: official WHO publication | Medium: page 1 needs headless-browser rendering (Playwright); the pager endpoint gives clean JSON for pages 2+ | Low: free-text titles need parsing to extract country/disease; article dates render inside `div.date span.timestamp` | Medium: pager endpoint undocumented and can change; raw snapshots keep the dataset reproducible regardless |
| WHO GHO API (country dimension) | High | High: documented OData, clean JSON | High, but names follow WHO style | High: documented, versioned API |
| World Bank country API | High | Medium: paged, fields nested inside objects | Medium: aggregates mixed with countries | High: documented, stable v2 |

## 1. WHO Disease Outbreak News (main source, scraped)
- **Access.** The scraper works the way a human visit does, verified live against the real site:

  1. *Page 1 rendered in a headless browser (Playwright Chromium).* The listing page is JavaScript-driven: a plain HTTP GET returns a shell with **zero** article links (verified: 0 `disease-outbreak-news/item/` anchors in the static HTML). After Chromium renders it, the same page contains **40 article cards** (`a.sf-list-vertical__item`), each carrying its own written date inside the title block. The rendered page is cached once in `data/raw/pages/` with its SHA-256 in `MANIFEST.csv`; later runs read the cache. The parser handles both DOM layouts WHO uses and is tested against real rendered output (`tests/test_playwright_scraping.py`).

  2. *Pages 2+ come from the site's own pager.* We captured the XHR that the listing's Kendo pager fires when a user clicks "next page": a GET to `/api/emergencies/diseaseoutbreaknews` with `$orderby=PublicationDateAndTime desc&$top=40&$skip=40k&$count=true`. The scraper requests exactly these pages (`who_don_pager_<skip>_<date>.json`, cached raw with hashes), walking page after page until a batch comes back **empty or yields no new URLs - that is the actual last-page detection**. **All 3,200 articles were collected this way (40 from the rendered page 1 + 3,160 from 79 pager batches of 40).**

  3. *EVERY article link is then followed.* `follow_all_articles()` opens each of the discovered article URLs (not only the ones with missing dates) and caches each page under `data/raw/pages/articles/` (`<sha1-16>.html`, one file per article URL; article pages are never also written to `data/raw/pages/`, which holds only the rendered listing pages). Failures are never silent: they are logged at ERROR level and written to `reports/article_fetch_failures.csv`. Fetched pages are reused on every later run, including `--offline`.

  4. *Article dates.* `extract_article_date()` reads, in order: `<meta property="article:published_time">`, `<time datetime>`, the rendered `<div class="date"><span class="timestamp">` (verified live: "9 December 2026"), then a text-date regex fallback.

  *Fallback:* the legacy `/api/news/diseaseoutbreaknews` endpoint is kept only as a documented last resort if the rendered page yields no cards (e.g. a WHO redesign). It is not the primary source.

  All access is polite: robots.txt is checked before each new download, every request carries a descriptive User-Agent with a contact email, at least 2 seconds pass between requests (`_wait_turn`, enforced for both `polite_get` and pager batches), and every page/API response is saved once with its SHA-256 hash so later runs (including `--offline`) read the cache and never contact the site again.
- **Ethics.**
  - *robots.txt* (https://www.who.int/robots.txt, read on 2026-11-28): the file is a list of named bad bots
    (e.g. Scrapy, HTTrack, Nutch), each with `Disallow:/`. It has no `User-agent: *` section and no rule for
    `/api/` or `/emergencies/`. Our User-Agent (`CourseProject/1.0 (...)`) matches none of the blocked names,
    so fetching the listing endpoint is allowed. The pipeline checks robots.txt before every new download of
    WHO pages and stops with `PermissionError` if a path becomes disallowed.
  - *Identification:* every request carries a descriptive User-Agent with a contact email (`config.yaml`).
  - *Rate:* at least 2 seconds between WHO requests, enforced in `src/utils.py` (`_wait_turn`).
  - *Download once:* every page or API response is saved in `data/raw/` with its SHA-256 in `MANIFEST.csv`;
    later runs (including `--offline`) read these files and never contact the site again.
  - *Data:* only public WHO news titles and dates; no logins, no personal data.
  - *Disclosure:* an earlier experiment downloaded 33 listing batches through the older `/api/news/` endpoint at
    about 1 request/second, before the robots check and the 2-second delay were added to that path. robots.txt
    was read and confirmed afterwards; all later runs are polite. The retrieval times in `MANIFEST.csv` show both periods.
  - *Browser rendering:* Chromium is launched only for the one listing page; it waits 8 s, scrolls 5 times, and
    then reads the DOM - no clicking beyond what a visitor does, no logins, no personal data.
- **Defects (all handled and tested in `tests/test_text.py`).**
  - The country exists only inside a free-text title, written in at least five styles: `Disease - Country`,
    `Disease – Country` (en dash), tight `Disease-Country`, comma style `Disease, Country, Country`, and look-alike
    Unicode dashes (U+FF70 was found in a real title).
  - Several countries in one title (`Kenya and Nigeria`), country names that contain "and"
    (`Trinidad and Tobago`, `United Kingdom of Great Britain and Northern Ireland`), suffixes such as `(ex-China)`.
  - Title-splitting operates on the **382 articles inside the configured 2020-01-01 window** (2,818 of the 3,200
    archived articles are older and already rejected at the date stage). Of those 382, **61 (16.0% of the in-window
    titles)** cannot become a country row: they name no country (`Rabies`, `Measles`), name a region or "Global",
    or say "Multi-country" without naming one. The remaining **321 titles split successfully into 348 country rows
    (27 extra rows from multi-country titles)**. Rejected titles are saved with a reason in `data/rejected/` and
    `reports/known_failures.csv`.
  - Dates differ by access method: ISO timestamps in the JSON, `15 January 2024` in the HTML. Both formats are parsed
    with explicit formats, none failed.
  - The archive goes back to 1996, so the configured window removes most of it (`out_of_window` in the change log).
- **Longevity risk.** If WHO changes the endpoint the raw snapshots still reproduce the dataset offline; the manifest
  proves they were not altered.

## 2. WHO GHO API - country dimension (234 rows)
- Chosen because DON titles use WHO's own country names (`Türkiye`, `occupied Palestinian territory`), which the World
  Bank spells differently. It gives a second naming source for matching and a list of valid codes for validation.
- Defects: names that are not ISO short names; it contains territories the World Bank does not list as countries
  (French Guiana, Mayotte), which become `country_in_wb = False` rows in the final data.
- **Indicator endpoint (MORT_100 — Number of deaths in children aged <5 years, by cause).** Queried with OData `$filter` on `TimeDim` (year) and `$select` on `SpatialDim,TimeDim,NumericValue,Value,Dim1,Dim2,Dim3`, one year per call (2020–2024), stored as separate cached raw files `gho_indicator_<year>_<date>.json` in `data/raw/`. This demonstrates the GHO API beyond the Country Dimension: years, filtering syntax, and per-year caching. Offline runs skip uncached years without failing. Result: **10,270 indicator rows** across 5 years, cached in `data/interim/gho_indicator.csv`. **This indicator is additional demonstration data only — it is NOT merged into the final dataset and is NOT used in any figure**; the project's three data sources remain WHO DON (scraped), WHO GHO country dimension (integrated), and the World Bank country API (integrated).

## 3. World Bank country API (296 rows, 3 pages of 100)
- Used for income group and region.
- Defects: results split over several pages (the last page is detected from `pages` in the response metadata);
  income level and region are nested objects; **79 of 296 rows are regional aggregates** ("Arab World", "World") that
  are removed before any merge; names differ from WHO's (`Egypt, Arab Rep.`), handled by the exception table.
- Limitation: income group is the *current* classification, not the one in force when each report was published.

## Why these three
Together they cover the three required access types (scraped web data, two APIs) and answer the question: WHO DON says
what happened and when, GHO fixes the country names and codes, the World Bank adds the income group.
