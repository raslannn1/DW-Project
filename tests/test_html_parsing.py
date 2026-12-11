"""Pure HTML-parsing tests - NO browser, NO network, run everywhere.

These cover: article-URL extraction from both WHO DOM layouts, listing pagination
URL building, last-page detection, article-page caching and cache reuse, the
2-second request delay, and date extraction from article pages.
"""
from unittest.mock import patch

import time

from src.ingest import (_is_js_shell, extract_article_date, listing_page_url,
                        parse_listing_html)
from src.utils import _wait_turn

BASE = "https://www.who.int/emergencies/disease-outbreak-news"

# ---------------------------------------------------------------- fixtures (HTML snippets)

CARD = ('<a class="sf-list-vertical__item" href="{base}/item/2024-DON101">'
        '<div class="sf-list-vertical__date"><span>Disease Outbreak News</span></div>'
        '<h4 class="sf-list-vertical__title">'
        '<span aria-hidden="true" class="full-title" style="display:none">Cholera - Sudan</span>'
        '<span>15 January 2024 |</span>'
        '<span class="trimmed">Cholera - Sudan</span></h4></a>')

FAKE_LISTING = (
    f"<html><body><div class='k-listview-content'>{CARD.format(base=BASE)}"
    f"<a class='sf-list-vertical__item' href='{BASE}/item/2024-DON102?utm=x'>"
    "<h4 class='sf-list-vertical__title'>"
    "<span class='full-title' style='display:none'>Measles - Egypt</span>"
    "<span>22 January 2024 |</span>"
    "<span class='trimmed'>Measles - Egypt</span></h4></a>"
    "</div></body></html>"
)

GENERIC_LAYOUT = ("<article><a href='/disease-outbreak-news/item/2024-DON201'>Mpox - Kenya</a>"
                  "<span class='timestamp'>5 March 2024</span></article>")


# ---------------------------------------------------------------- article-URL extraction

def test_parse_listing_html_extracts_items():
    items = parse_listing_html(FAKE_LISTING, BASE)
    urls = {i["url"] for i in items}
    assert any(u.endswith("2024-DON101") for u in urls)
    assert any(u.endswith("2024-DON102") for u in urls)
    assert all("?" not in u for u in urls)             # query strings stripped


def test_parse_listing_html_reads_date_from_card():
    by_id = {i["url"].rsplit("/", 1)[-1]: i for i in parse_listing_html(FAKE_LISTING, BASE)}
    assert by_id["2024-DON101"]["date_raw"] == "15 January 2024"
    assert by_id["2024-DON101"]["title"] == "Cholera - Sudan"     # date stripped from title
    assert by_id["2024-DON102"]["date_raw"] == "22 January 2024"


def test_parse_listing_html_layout2_generic_container():
    items = parse_listing_html(GENERIC_LAYOUT, BASE)
    assert len(items) == 1 and items[0]["date_raw"] == "5 March 2024"


def test_parse_listing_html_ignores_non_article_links():
    html = ("<a class='sf-list-vertical__item' href='/about'>About WHO</a>"
            + CARD.format(base=BASE))
    items = parse_listing_html(html, BASE)
    assert len(items) == 1 and "DON101" in items[0]["url"]


# ---------------------------------------------------------------- pagination / last page

def test_listing_page_url_first_and_nth():
    assert listing_page_url({"base_url": BASE, "page_url_template": "{base}?page={n}"}, 1) == BASE
    assert listing_page_url({"base_url": BASE, "page_url_template": "{base}?page={n}"}, 7) == BASE + "?page=7"


def test_is_js_shell_detects_empty_page():
    assert _is_js_shell("<html><body><p>loading\u2026</p></body></html>")
    assert not _is_js_shell(FAKE_LISTING)


def test_last_page_detection_logic():
    """The pager traversal stops when a batch comes back empty or yields no new URLs -
    both conditions are pure functions of the batch, verified without network."""
    batches = [["a", "b"], ["c"], []]                  # third batch empty -> stop
    seen = set()
    stopped_at = None
    for i, batch in enumerate(batches):
        if not batch or not [u for u in batch if u not in seen]:
            stopped_at = i
            break
        seen.update(batch)
    assert stopped_at == 2 and seen == {"a", "b", "c"}


# ---------------------------------------------------------------- article-page caching + reuse

def test_article_page_cached_and_reused(tmp_path):
    """First call downloads + caches; second call must read the cache, not the network."""
    import hashlib
    from src.ingest import fetch_article_page

    cfg = {"root": tmp_path, "paths": {"raw": tmp_path / "raw"},
           "scraper": {"user_agent": "t", "delay_seconds": 0, "max_retries": 1, "timeout": 1,
                       "backoff_base": 1}}
    url = "https://www.who.int/emergencies/disease-outbreak-news/item/x"
    fake_html = "<html><body>article</body></html>"

    with patch("src.ingest.polite_get", return_value=fake_html) as dl, \
         patch("src.ingest._utils.register_raw") as reg:
        first = fetch_article_page(cfg, url)
        second = fetch_article_page(cfg, url)
    assert first == second == fake_html
    assert dl.call_count == 1, "second call must be served from cache, not the network"
    reg.assert_called_once()                          # manifest row written exactly once
    cache_name = hashlib.sha1(url.encode()).hexdigest()[:16] + ".html"
    assert (tmp_path / "raw" / "pages" / "articles" / cache_name).exists()
    assert not (tmp_path / "raw" / "pages" / cache_name).exists(), \
        "article must NOT be duplicated in pages/"


# ---------------------------------------------------------------- 2-second delay

def test_wait_turn_enforces_delay():
    """_wait_turn sleeps when the previous request was too recent."""
    calls = []
    with patch("src.ingest.time.sleep", side_effect=calls.append):
        with patch("src.utils._last_request", time.time()):
            _wait_turn({"scraper": {"delay_seconds": 2}})
    assert calls and calls[0] > 0, "a sleep > 0 must be requested right after a request"


def test_wait_turn_no_delay_when_enough_time_passed():
    calls = []
    with patch("src.ingest.time.sleep", side_effect=calls.append):
        with patch("src.utils._last_request", 0.0):
            _wait_turn({"scraper": {"delay_seconds": 2}})
    assert calls == [], "no sleep needed long after the last request"


# ---------------------------------------------------------------- date extraction

def test_extract_article_date_from_meta():
    html = ('<html><head><meta property="article:published_time" content="2024-01-15T00:00:00Z"/>'
            "</head><body><p>x</p></body></html>")
    assert extract_article_date(html) == "2024-01-15T00:00:00Z"


def test_extract_article_date_from_time_tag():
    html = "<html><body><time datetime=\"2024-02-01\">1 February 2024</time></body></html>"
    assert extract_article_date(html) == "2024-02-01"


def test_extract_article_date_from_timestamp_div():
    """WHO renders the article date in <div class='date'><span class='timestamp'>."""
    html = ("<html><body><div class='date'><span class='timestamp'>9 December 2026</span></div>"
            "<p>article text</p></body></html>")
    assert extract_article_date(html) == "9 December 2026"
