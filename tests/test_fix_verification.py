
import pytest
from unittest.mock import patch, MagicMock
import pandas as pd
import requests
from src.ingest import scrape_listing_html, follow_all_articles
from src.utils import robots_allows, _robots

from pathlib import Path

@pytest.fixture
def base_cfg(tmp_path):
    return {
        "paths": {"pages": tmp_path / "pages"},
        "scraper": {
            "max_pages": 5,
            "base_url": "http://x",
            "page_url_template": "http://x?p={n}",
            "item_base_url": "http://x/",
            "pager_api_url": "http://x/api",
            "json_api_url": "http://x/api/json"
        }
    }

# --- Pagination Tests ---

def test_scrape_listing_html_pagination_success(base_cfg):
    with patch("src.ingest.fetch_rendered_page", return_value="<html></html>"), \
         patch("src.ingest.parse_listing_html", return_value=[{"title": "Item 1", "url": "http://x/1"}]), \
         patch("src.ingest.fetch_json") as mock_fetch:
        mock_fetch.side_effect = [{"value": []}]
        df = scrape_listing_html(base_cfg, offline=False)
    assert len(df) == 1
    assert df.iloc[0]["title"] == "Item 1"

def test_scrape_listing_html_network_failure(base_cfg):
    with patch("src.ingest.fetch_rendered_page", return_value="<html></html>"), \
         patch("src.ingest.parse_listing_html", return_value=[{"title": "Item 1", "url": "http://x/1"}]), \
         patch("src.ingest.fetch_json") as mock_fetch:
        mock_fetch.side_effect = RuntimeError("network fail")
        with pytest.raises(RuntimeError, match="Listing pagination failed"):
            scrape_listing_html(base_cfg, offline=False)

def test_scrape_listing_html_offline_missing_cache(base_cfg):
    with patch("src.ingest.fetch_rendered_page", return_value="<html></html>"), \
         patch("src.ingest.parse_listing_html", return_value=[{"title": "Item 1", "url": "http://x/1"}]), \
         patch("src.ingest.fetch_json") as mock_fetch:
        mock_fetch.side_effect = FileNotFoundError()
        with pytest.raises(RuntimeError, match="cache file missing"):
            scrape_listing_html(base_cfg, offline=True)

# --- Article Fetching Tests ---

def test_follow_all_articles_failure_raises_runtime():
    cfg = {"scraper": {"max_retries": 0}}
    urls = ["http://a", "http://b"]
    with patch("src.ingest.fetch_article_page") as mock_fetch:
        mock_fetch.side_effect = RuntimeError("fetch fail")
        with pytest.raises(RuntimeError, match=r"2 article\(s\) failed to fetch"):
            follow_all_articles(cfg, urls, offline=False)

@pytest.fixture(autouse=True)
def clear_robots_cache():
    _robots.clear()

# --- Robots.txt Tests ---

def test_robots_allows_http_error():
    cfg = {"api": {"timeout": 1}, "scraper": {"user_agent": "test"}}
    with patch("src.utils.requests.get") as mock_get:
        mock_get.return_value.status_code = 404
        assert robots_allows("http://example.com/item", cfg) is False

def test_robots_allows_network_error():
    cfg = {"api": {"timeout": 1}, "scraper": {"user_agent": "test"}}
    with patch("src.utils.requests.get", side_effect=requests.RequestException()):
        assert robots_allows("http://example.com/item", cfg) is False

def test_robots_allows_explicit_disallow():
    cfg = {"api": {"timeout": 1}, "scraper": {"user_agent": "my-bot"}}
    with patch("src.utils.requests.get") as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.text = "User-agent: *\nDisallow: /"
        assert robots_allows("http://example.com/item", cfg) is False

def test_robots_allows_explicit_allow():
    cfg = {"api": {"timeout": 1}, "scraper": {"user_agent": "my-bot"}}
    with patch("src.utils.requests.get") as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.text = "User-agent: *\nAllow: /"
        assert robots_allows("http://example.com/item", cfg) is True
