"""Stage 1 - ingestion. Roles 2 (APIs) and 3 (scraper).
Outputs: raw files (+MANIFEST) and interim/listing.csv, wb_countries.csv, gho_countries.csv"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from urllib.parse import urljoin

import pandas as pd
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from . import utils as _utils
from .utils import ChangeLog, fetch_json, polite_get, update_stats

log = logging.getLogger(__name__)

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE_RE = re.compile(rf"\b\d{{1,2}}\s+(?:{MONTHS})\s+\d{{4}}\b")
ITEM_RE = re.compile(r"/disease-outbreak-news/item/([^/?#]+)")


# ---------------------------------------------------------------- scraping (HTML)
def parse_listing_html(html: str, base: str) -> list[dict]:
    """Find every link to a DON article on a rendered WHO listing page.

    Two DOM layouts exist on who.int and both are handled:
    1. ``a.sf-list-vertical__item`` cards - the anchor IS the card; the rendered title
       block contains the date as ``DD Month YYYY |`` before the trimmed title.
    2. Generic containers (``article``/``li``/``div``) - the date is only trusted when
       the container holds exactly one article link (otherwise it may be a neighbour's).
    """
    soup = BeautifulSoup(html, "lxml")
    items = {}

    def add(a, title: str, date_raw: str | None):
        url = urljoin(base, a["href"]).split("#")[0].split("?")[0]
        title = " ".join(title.split())
        prev = items.get(url)
        if prev is None or len(title) > len(prev["title"]):
            items[url] = dict(title=title, url=url, date_raw=date_raw)

    for a in soup.select("a.sf-list-vertical__item[href]"):
        if not ITEM_RE.search(a["href"]):
            continue
        m = DATE_RE.search(a.get_text(" ", strip=True))
        full = a.select_one(".full-title")
        title = (full.get_text(" ", strip=True) if full is not None else a.get_text(" ", strip=True))
        if m:
            title = title.replace(m.group(0), "").strip(" |-")
        add(a, title, m.group(0) if m else None)

    for a in soup.find_all("a", href=ITEM_RE):
        url = urljoin(base, a["href"]).split("#")[0].split("?")[0]
        if url in items:
            continue                                    # already parsed as a layout-1 card
        container = a.find_parent(["article", "li", "div"]) or a
        links = {urljoin(base, x["href"]).split("?")[0] for x in container.find_all("a", href=ITEM_RE)}
        ctext = " ".join(container.get_text(" ", strip=True).split())
        stamp = container.select_one("div.date span.timestamp, .timestamp")
        m = DATE_RE.search(stamp.get_text(strip=True)) if stamp is not None else None
        if m is None:
            m = DATE_RE.search(ctext) if len(links) == 1 else None
        title = " ".join(a.get_text(" ", strip=True).split())
        if m:
            title = title.replace(m.group(0), "").strip(" -–—|")
        add(a, title, m.group(0) if m else None)
    return list(items.values())


def extract_article_date(html: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    meta = soup.find("meta", attrs={"property": "article:published_time"})
    if meta and meta.get("content"):
        return meta["content"]
    t = soup.find("time")
    if t is not None:
        return t.get("datetime") or t.get_text(strip=True)
    # WHO renders the publication date inside <div class="date"><span class="timestamp">
    stamp = soup.select_one("div.date span.timestamp")
    if stamp is not None:
        return stamp.get_text(strip=True)
    m = DATE_RE.search(soup.get_text(" ", strip=True)[:6000])
    return m.group(0) if m else None


def fetch_rendered_page(cfg: dict, url: str, offline: bool = False) -> str:
    """Render a JS-driven page with Playwright Chromium and cache the resulting HTML.

    Respects robots.txt, uses the configured user-agent, and enforces
    delay_seconds between requests.  Returns the fully-rendered HTML.
    """
    cache = cfg["paths"]["pages"] / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    if offline:
        raise FileNotFoundError(f"offline mode and page not cached: {url}")
    if not _utils.robots_allows(url, cfg):
        raise PermissionError(f"robots.txt disallows {url}")
    _utils._wait_turn(cfg)
    html = None
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(user_agent=cfg["scraper"]["user_agent"])
            page = context.new_page()
            page.goto(url, timeout=60000)
            page.wait_for_timeout(8000)
            for _ in range(5):
                page.evaluate("window.scrollBy(0, 800)")
                page.wait_for_timeout(1500)
            try:
                page.wait_for_selector('a[href*="disease-outbreak-news/item/"]', timeout=15000)
            except Exception:
                pass
            html = page.content()
        finally:
            browser.close()  # closed exactly once, even on exception
    _utils._last_request = time.time()
    cache.write_text(html, encoding="utf-8")
    _utils.register_raw(cfg, cache, url, notes="playwright-rendered listing page")
    log.info("rendered %s", url)
    return html


def fetch_article_page(cfg: dict, url: str, offline: bool = False) -> str:
    """Fetch one article page and cache it under data/raw/pages/articles/.

    The cache is checked first (re-used on every later run, including offline).
    Raises on failure - callers must not silently skip articles.
    """
    articles_dir = cfg["paths"]["raw"] / "pages" / "articles"
    articles_dir.mkdir(parents=True, exist_ok=True)
    cache = articles_dir / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    if offline:
        raise FileNotFoundError(f"offline mode and article not cached: {url}")
    # polite_get downloads once (robots check, User-Agent, retries, 2s delay) and writes
    # the cache in the article directory ONLY - articles are never duplicated in pages/.
    # polite_get itself registers the file in MANIFEST.csv, so register_raw is only called
    # again here when the cache already existed BEFORE this call (restore path).
    if cache.exists():
        _utils.register_raw(cfg, cache, url, notes="article page")
        return cache.read_text(encoding="utf-8")
    html = polite_get(cfg, url, offline, cache_dir=articles_dir)
    if not cache.exists():                             # defensive: the cache must exist
        cache.write_text(html, encoding="utf-8")
        _utils.register_raw(cfg, cache, url, notes="article page")
    return html


def listing_page_url(s: dict, n: int) -> str:
    """URL of listing page n (page 1 = the bare base URL)."""
    return s["base_url"] if n == 1 else s["page_url_template"].format(base=s["base_url"], n=n)


def _is_js_shell(html: str) -> bool:
    """True when a fetched listing page carries no static article links (JS shell)."""
    return "disease-outbreak-news/item/" not in html


def scrape_listing_html(cfg: dict, offline: bool) -> pd.DataFrame:
    """Scrape the WHO DON listing: page 1 is rendered with Playwright (cached), and the
    remaining listing pages are fetched from the SAME JSON endpoint the site's own Kendo
    pager fires when the user clicks 'next page' (verified live:
    ``/api/emergencies/diseaseoutbreaknews...&$top=40&$skip=N``). Each article link is
    followed and its page cached. The legacy ``/api/news/diseaseoutbreaknews`` endpoint
    is used ONLY as a fallback when the page-1 render yields no articles."""
    s = cfg["scraper"]
    seen: dict[str, dict] = {}

    def ingest_items(items: list[dict], source_page: str) -> int:
        new = 0
        for i in items:
            if i["url"] in seen:
                continue
            i["source_page"] = source_page
            seen[i["url"]] = i
            new += 1
        return new

    # ---- page 1: real HTML render through the browser (the page a human sees)
    page_url = listing_page_url(s, 1)
    try:
        html = fetch_rendered_page(cfg, page_url, offline)
    except FileNotFoundError:
        log.info("page 1 not cached in offline mode - nothing to scrape in HTML mode")
        return scrape_listing_json(cfg, offline)
    items = [i for i in parse_listing_html(html, s["base_url"]) if i["url"] not in seen]
    n_new = ingest_items(items, page_url)
    log.info("page 1: %d new items (total %d)", n_new, len(seen))
    if not seen:
        log.warning("rendered listing page has no article cards - falling back to JSON endpoint")
        return scrape_listing_json(cfg, offline)

    # ---- remaining pages: the site's own pager requests $top=40&$skip=40k from
    #      /api/emergencies/diseaseoutbreaknews; we request the same pages it would.
    pager_api = s.get("pager_api_url") or s["json_api_url"].replace("/api/news/", "/api/emergencies/")
    per_page = 40
    for skip in range(per_page, s["max_pages"] * per_page, per_page):
        try:
            data = fetch_json(cfg, f"who_don_pager_{skip}", pager_api, offline=offline, polite=True, params={
                "sf_culture": "en", "$orderby": "PublicationDateAndTime desc",
                "$select": "Title,UrlName,PublicationDateAndTime", "$top": per_page,
                "$skip": skip, "$count": "true"})
        except FileNotFoundError:
            # Cached page not found in offline mode - incomplete data
            log.error("pager page skip=%d not cached in offline mode - aborting to prevent incomplete data", skip)
            raise RuntimeError(f"Listing pagination failed at skip={skip}: cache file missing")
        except RuntimeError as e:
            # Network/HTTP failure after all retries - this is NOT the end of pagination
            # Raise to prevent silently publishing incomplete data
            log.error("pager page skip=%d failed after retries (%s) - aborting to prevent incomplete data", skip, e)
            raise RuntimeError(f"Listing pagination failed at skip={skip}: {e}") from e
        batch = data.get("value", []) if isinstance(data, dict) else []
        if not batch:
            log.info("pager skip=%d empty -> last page reached", skip)
            break
        new = ingest_items([dict(title=b.get("Title"), url=s["item_base_url"] + b["UrlName"],
                                 date_raw=b.get("PublicationDateAndTime"),
                                 source_page=f"pager skip={skip}")
                            for b in batch if b.get("UrlName")], f"pager skip={skip}")
        log.info("pager skip=%d: %d new items (total %d)", skip, new, len(seen))
        if new == 0:
            break
    return pd.DataFrame(list(seen.values()))


def follow_all_articles(cfg: dict, urls: list[str], offline: bool) -> dict:
    """Visit EVERY discovered article URL (role 3: 'follow each article link').

    Each successfully fetched page is cached under data/raw/pages/articles/ and
    reused on every later run. Failures are NEVER silent: they are logged and
    returned in the report so the caller decides what to do.

    If any required article fails after all retries, the function raises
    RuntimeError to prevent silently publishing incomplete data.

    Returns a report dict:
        fetched   - urls successfully fetched (from cache or live)
        failed    - {url: error} for articles that could not be fetched
    """
    fetched, failed = [], {}
    for n, url in enumerate(sorted(set(urls)), 1):
        try:
            fetch_article_page(cfg, url, offline)
            fetched.append(url)
            if n % 50 == 0:
                log.info("articles fetched: %d/%d", n, len(set(urls)))
        except (FileNotFoundError, PermissionError, RuntimeError) as e:
            failed[url] = str(e)
            log.error("ARTICLE FETCH FAILED (%d/%d): %s -> %s", n, len(set(urls)), url, e)
    if failed:
        # Fail the ingestion stage explicitly - don't silently publish incomplete data
        error_details = "; ".join(f"{u}: {e}" for u, e in sorted(failed.items()))
        raise RuntimeError(f"{len(failed)} article(s) failed to fetch after retries: {error_details}")
    return dict(fetched=fetched, failed=failed)


def fill_missing_dates(cfg: dict, df: pd.DataFrame, offline: bool) -> pd.DataFrame:
    limit = cfg["scraper"]["max_article_fetches"]
    done = 0
    for idx in df.index[df["date_raw"].isna()]:
        if done >= limit:
            log.warning("article fetch cap (%d) reached", limit)
            break
        try:
            html = fetch_article_page(cfg, df.at[idx, "url"], offline)
            df.at[idx, "date_raw"] = extract_article_date(html)
            done += 1
        except (FileNotFoundError, PermissionError, RuntimeError) as e:
            log.warning("no date for %s: %s", df.at[idx, "url"], e)
    return df


# ---------------------------------------------------------------- scraping (JSON behind the page)
def scrape_listing_json(cfg: dict, offline: bool) -> pd.DataFrame:
    s, top, skip, rows = cfg["scraper"], 100, 0, []
    for _ in range(s["max_pages"]):
        data = fetch_json(cfg, f"who_don_api_{skip}", s["json_api_url"], offline=offline, polite=True, params={
            "sf_culture": "en", "$orderby": "PublicationDateAndTime desc",
            "$select": "Title,UrlName,PublicationDateAndTime", "$top": top, "$skip": skip})
        batch = data.get("value", [])
        if not batch:
            break
        rows += [dict(title=b.get("Title"), url=s["item_base_url"] + b["UrlName"],
                      date_raw=b.get("PublicationDateAndTime"), source_page=f"api skip={skip}")
                 for b in batch if b.get("UrlName")]
        if len(batch) < top:
            break
        skip += top
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- APIs
def fetch_wb_countries(cfg: dict, offline: bool) -> pd.DataFrame:
    """World Bank returns [metadata, records]; metadata['pages'] tells us when to stop."""
    w, recs, page = cfg["worldbank"], [], 1
    while True:
        data = fetch_json(cfg, f"wb_countries_p{page:02d}", w["url"], offline=offline,
                          params={"format": "json", "per_page": w["per_page"], "page": page})
        meta, batch = data[0], data[1]
        recs += batch
        if page >= int(meta["pages"]):
            break
        page += 1
    df = pd.DataFrame([dict(iso3=r["id"], iso2=r["iso2Code"], name=r["name"],
                            region=r["region"]["value"], income_level=r["incomeLevel"]["value"])
                       for r in recs])
    df["is_aggregate"] = df["region"].eq("Aggregates")   # "Arab World", "World", ... are NOT countries
    return df


def fetch_gho_countries(cfg: dict, offline: bool) -> pd.DataFrame:
    data = fetch_json(cfg, "gho_country_dimension", cfg["gho"]["countries_url"], offline=offline)
    return pd.DataFrame([dict(code=v["Code"], title=v["Title"], region_code=v.get("ParentCode"),
                              region_title=v.get("ParentTitle")) for v in data["value"]])


def fetch_gho_indicator(cfg: dict, offline: bool) -> pd.DataFrame:
    """A WHO GHO indicator queried with OData $filter on TimeDim and $select —
    demonstrating the GHO API beyond the Country Dimension (years + filtering syntax).

    Fetches one indicator per configured year, storing each year's raw response as its
    own cached file, so the full year span is visible in `data/raw/`.
    Uses MORT_100 (Number of deaths in children aged <5 years, by cause) which has
    fields: SpatialDim (country code), TimeDim (year), NumericValue, Value,
    Dim1 (sex), Dim2 (age group), Dim3 (cause).
    """
    g = cfg["gho"]
    years = list(range(int(g["indicator_year_from"]), int(g["indicator_year_to"]) + 1))
    rows = []
    for y in years:
        params = {
            "$filter": f"TimeDim eq {y}",
            "$select": "SpatialDim,TimeDim,NumericValue,Value,Dim1,Dim2,Dim3",
        }
        name = f"gho_indicator_{y}"
        try:
            data = fetch_json(cfg, name, g["indicator_url"], offline=offline, params=params)
        except FileNotFoundError:
            log.warning("gho_indicator_%d not cached offline - skipping", y)
            continue
        batch = data.get("value", [])
        rows += [dict(year=r.get("TimeDim"), country_code=r.get("SpatialDim"),
                      numeric_value=r.get("NumericValue"), value=r.get("Value"),
                      dim1=r.get("Dim1"), dim2=r.get("Dim2"), dim3=r.get("Dim3"))
                 for r in batch]
    return pd.DataFrame(rows)


def fetch_wb_population(cfg: dict, offline: bool) -> pd.DataFrame:
    """World Bank SP.POP.TOTL (total population) per country.
    Extracts the most recent available year for each country to guarantee a one-to-one mapping,
    returning both ``population`` and the year it was measured in (``population_year``)."""
    w = cfg["worldbank"]
    ind = w.get("population_indicator", "SP.POP.TOTL")
    page, recs = 1, []
    while True:
        data = fetch_json(cfg, f"wb_pop_p{page:02d}", f"{w['url']}/indicator/{ind}",
                          offline=offline,
                          params={"format": "json", "per_page": w["per_page"], "page": page})
        meta, batch = data[0], data[1]
        recs += batch
        if page >= int(meta["pages"]):
            break
        page += 1
    rows = []
    for r in recs:
        iso3 = r.get("countryiso3code") or (r.get("country") or {}).get("id")
        year = r.get("date")
        val = r.get("value")
        if iso3 and val is not None:
            rows.append(dict(iso3=iso3, year=int(year), population=val))
    df = pd.DataFrame(rows)
    if not df.empty:
        # Keep the latest year (and its value) for each country
        df = (df.sort_values("year")
              .drop_duplicates("iso3", keep="last")[["iso3", "year", "population"]]
              .rename(columns={"year": "population_year"}))
    return df


def run(cfg: dict, offline: bool = False) -> None:
    cl, interim, reports = ChangeLog(cfg, "ingest"), cfg["paths"]["interim"], cfg["paths"]["reports"]
    scrape = scrape_listing_json if cfg["scraper"]["mode"] == "json" else scrape_listing_html
    listing = scrape(cfg, offline)
    if listing.empty:
        raise RuntimeError("scraper found 0 articles - check page_url_template / selectors, or set scraper.mode: json")
    n0 = len(listing)
    listing = listing.drop_duplicates("url").reset_index(drop=True)
    cl.add("dedupe_listing", "url", "one row per article URL", n0 - len(listing))
    if cfg["scraper"]["mode"] == "html":
        # Role 3 requirement: follow EVERY article link, cache every page, never skip silently.
        try:
            crawl = follow_all_articles(cfg, listing["url"].tolist(), offline)
        except RuntimeError as e:
            # Extract failed URLs from the exception message
            fail_path = reports / "article_fetch_failures.csv"
            # The error message format is: "N article(s) failed to fetch after retries: url1: err1; url2: err2"
            failed_items = {}
            if "failed to fetch after retries: " in str(e):
                failed_str = str(e).split("failed to fetch after retries: ")[1]
                for item in failed_str.split("; "):
                    if ": " in item:
                        url, err = item.split(": ", 1)
                        failed_items[url] = err
            pd.DataFrame([dict(url=u, error=e) for u, e in sorted(failed_items.items())]
                         ).to_csv(fail_path, index=False)
            log.error("%d article pages could not be fetched - see %s", len(failed_items), fail_path)
            raise
        missing = int(listing["date_raw"].isna().sum())
        listing = fill_missing_dates(cfg, listing, offline)
        cl.add("fill_dates_from_article", "date_raw", "open article page when listing has no date",
               missing - int(listing["date_raw"].isna().sum()))
    listing.to_csv(interim / "listing.csv", index=False)
    wb, gho, pop = fetch_wb_countries(cfg, offline), fetch_gho_countries(cfg, offline), fetch_wb_population(cfg, offline)
    gho_ind = fetch_gho_indicator(cfg, offline)
    # Keep only population rows whose country code exists in the World Bank country master.
    # The population endpoint also returns regional aggregates (e.g. XM, XD, XN, XT) that
    # are not countries and are not present in the country dimension; they are excluded
    # here so `population_matches_wb` stays green.
    pop = pop[pop["iso3"].isin(set(wb["iso3"]))].reset_index(drop=True)
    wb.to_csv(interim / "wb_countries.csv", index=False)
    gho.to_csv(interim / "gho_countries.csv", index=False)
    pop.to_csv(interim / "wb_population.csv", index=False)
    gho_ind.to_csv(interim / "gho_indicator.csv", index=False)
    update_stats(cfg, n_listing_items=len(listing), n_wb=len(wb), n_gho=len(gho),
                 n_pop=len(pop), n_gho_ind=len(gho_ind))
    log.info("ingest done: %d articles, %d WB rows, %d GHO rows, %d GHO indicator rows",
             len(listing), len(wb), len(gho), len(gho_ind))
    cl.save()
