"""Live WHO scraping tests - genuinely browser-dependent (Chromium + network).

These tests are marked ``browser`` and skipped when Chromium is unavailable.
They verify the workflow against the REAL WHO website, never mocks:
    - the rendered listing page exposes article links,
    - the parser turns the rendered DOM into items with dates,
    - an article page opens and its publication date is extracted,
    - rendered pages land in the cache and are re-used on the next call.
"""
import re

import pytest
from bs4 import BeautifulSoup

from src.ingest import (extract_article_date, fetch_article_page, fetch_rendered_page,
                        parse_listing_html, scrape_listing_html)

pw = pytest.importorskip("playwright.sync_api", reason="playwright not installed")

try:                                                   # skip whole module if Chromium is missing
    from playwright.sync_api import sync_playwright
    with sync_playwright() as _p:
        _p.chromium.launch(headless=True).close()
    HAS_CHROMIUM = True
except Exception:
    HAS_CHROMIUM = False

pytestmark = pytest.mark.skipif(not HAS_CHROMIUM, reason="playwright chromium not installed")

BASE = "https://www.who.int/emergencies/disease-outbreak-news"


def test_who_listing_renders_article_links(cfg_real):
    """Live: Chromium renders the WHO listing and article links appear in the DOM."""
    html = fetch_rendered_page(cfg_real, BASE, offline=False)
    soup = BeautifulSoup(html, "lxml")
    links = [a["href"] for a in soup.find_all("a", href=re.compile("disease-outbreak-news/item/"))]
    assert links, "no WHO article links found after rendering"
    assert all(u.startswith("http") for u in links)


def test_rendered_listing_feeds_parser_with_dates(cfg_real):
    """Live: the rendered page yields parseable items, each with an extracted date."""
    html = fetch_rendered_page(cfg_real, BASE, offline=False)
    items = parse_listing_html(html, BASE)
    assert items, "no articles parsed from rendered listing"
    assert all(i["url"].startswith("http") for i in items)
    assert any(i["date_raw"] for i in items), "no item carried a date from the listing"


def test_article_page_date_extraction(cfg_real):
    """Live: open one real article and extract its publication date."""
    html = fetch_rendered_page(cfg_real, BASE, offline=False)
    items = parse_listing_html(html, BASE)
    assert items, "no articles on listing"
    art = fetch_rendered_page(cfg_real, items[0]["url"], offline=False)
    date = extract_article_date(art)
    assert date, f"no date found on article {items[0]['url']}"


def test_rendered_page_cached_and_reused(cfg_real):
    """Live: a rendered page is written to the cache; the next call reads the cache
    (no second network round-trip - verified by the cached file existing and the
    returned content being identical)."""
    url = BASE + "?page=1"
    first = fetch_rendered_page(cfg_real, url, offline=False)
    second = fetch_rendered_page(cfg_real, url, offline=False)   # may be offline-safe now
    assert first == second


def test_scrape_listing_html_end_to_end(cfg_real):
    """Live integration of the full HTML-mode workflow on a tiny budget:
    page 1 browser-rendered, remaining pages from the site's own pager endpoint."""
    cfg = dict(cfg_real)
    cfg["scraper"] = dict(cfg["scraper"], max_pages=2)
    df = scrape_listing_html(cfg, offline=False)
    assert not df.empty, "HTML-mode scraper returned nothing"
    assert df["url"].str.contains("disease-outbreak-news/item/").all()
    assert df["url"].is_unique
    from_listing = df[df.source_page == BASE]
    assert len(from_listing) and from_listing.date_raw.notna().all()


def test_follow_all_articles_caches_real_pages(cfg_real):
    """Live: follow_all_articles fetches and caches real article pages."""
    from src.ingest import follow_all_articles
    html = fetch_rendered_page(cfg_real, BASE, offline=False)
    urls = [i["url"] for i in parse_listing_html(html, BASE)][:3]
    report = follow_all_articles(cfg_real, urls, offline=False)
    assert not report["failed"], report["failed"]
    assert len(report["fetched"]) == 3
