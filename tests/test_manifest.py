"""Tests for the extended manifest verification (utils.verify_manifest).

verify_manifest() must detect, without ever returning "OK" for a problem:
    MODIFIED      file hash differs from the manifest
    MISSING       listed but not on disk
    DUPLICATE     same path listed more than once
    UNREGISTERED  raw file on disk with no manifest entry
The happy path returns exactly one OK per registered file.
"""
from __future__ import annotations

import csv
import hashlib

import pytest

from src.utils import MANIFEST_COLS, load_config, sha256_file, verify_manifest


@pytest.fixture()
def raw_env(tmp_path, monkeypatch):
    """A tiny fake project: config pointing at tmp_path with one raw file."""
    root = tmp_path
    raw = root / "data" / "raw"
    raw.mkdir(parents=True)
    for sub in ("interim", "final", "rejected", "reports", "logs", "figures"):
        (root / "data" / sub if sub.startswith(("interim", "final", "rejected")) else root / sub).mkdir(parents=True)
    (root / "data" / "interim").mkdir(exist_ok=True)

    cfg = load_config.__wrapped__(root / "config.yaml") if hasattr(load_config, "__wrapped__") else None
    # build a minimal config dict directly (no yaml needed)
    cfg = {
        "root": root,
        "paths": {
            "raw": raw,
            "interim": root / "data" / "interim",
            "final": root / "data" / "final",
            "rejected": root / "data" / "rejected",
            "reports": root / "reports",
            "figures": root / "reports" / "figures",
            "logs": root / "logs",
            "lookups": root / "lookups",
        },
    }
    for p in cfg["paths"].values():
        p.mkdir(parents=True, exist_ok=True)
    return cfg, raw


def _register(raw, rel: str, content: bytes, sha: str | None = None):
    p = raw / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    if sha is None:
        sha = sha256_file(p)
    with (raw / "MANIFEST.csv").open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if f.tell() == 0:
            w.writerow(MANIFEST_COLS)
        w.writerow([f"data/raw/{rel}", "https://example.com", "2026-01-01T00:00:00+00:00", sha, "", "test"])
    return p


def test_all_ok_returns_one_row_per_file(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1, 2]}')
    _register(raw, "pages_b.html", b"<html></html>")
    res = verify_manifest(cfg)
    assert sorted(s for _, s in res) == ["OK", "OK"]
    assert {f for f, _ in res} == {"data/raw/a.json", "data/raw/pages_b.html"}


def test_detects_modified_file(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}', sha=hashlib.sha256(b"something-else").hexdigest())
    assert [s for _, s in verify_manifest(cfg)] == ["MODIFIED"]


def test_detects_missing_file(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}')
    (raw / "a.json").unlink()
    assert [s for _, s in verify_manifest(cfg)] == ["MISSING"]


def test_detects_duplicate_manifest_entry(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}')
    # append the same path a second time (the historic fetch_article_page bug)
    sha = sha256_file(raw / "a.json")
    with (raw / "MANIFEST.csv").open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(["data/raw/a.json", "https://example.com",
                                "2026-01-01T00:00:00+00:00", sha, "", "dup"])
    res = verify_manifest(cfg)
    statuses = [s for _, s in res]
    assert "DUPLICATE" in statuses and "MISSING" not in statuses and "MODIFIED" not in statuses


def test_detects_unregistered_raw_file(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}')
    (raw / "forgotten_p01_20260101.json").write_text('{"value": []}', encoding="utf-8")
    res = verify_manifest(cfg)
    assert ("data/raw/forgotten_p01_20260101.json", "UNREGISTERED") in res


def test_manifest_itself_is_not_flagged(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}')
    res = verify_manifest(cfg)
    assert all(f != "data/raw/MANIFEST.csv" for f, _ in res)


def test_real_project_manifest_is_fully_consistent():
    """Integration: the actual project data must have zero problems."""
    cfg = load_config()
    problems = [r for r in verify_manifest(cfg) if r[1] != "OK"]
    assert problems == [], f"raw manifest problems: {problems}"

# --------------------------------------------------------------- malformed records
def _append_row(raw, file_path, url, ts, sha, rows, notes="test"):
    """Append an arbitrary (possibly invalid) manifest record."""
    with (raw / "MANIFEST.csv").open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([file_path, url, ts, sha, rows, notes])


def _write_valid_file(raw, name="a.json"):
    p = raw / name
    p.write_bytes(b'{"value": [1]}')
    return p


@pytest.mark.parametrize("row,url,ts,sha,rows,status", [
    # missing required fields
    ("", "https://e.com", "2026-01-01T00:00:00+00:00", "a" * 64, "", "MALFORMED:empty_file_path"),
    ("data/raw/a.json", "https://e.com", "2026-01-01T00:00:00+00:00", "", "", "MALFORMED:missing_sha256"),
    ("data/raw/a.json", "", "2026-01-01T00:00:00+00:00", "a" * 64, "", "MALFORMED:missing_source_url"),
    ("data/raw/a.json", "https://e.com", "", "a" * 64, "", "MALFORMED:missing_retrieved_at_utc"),
    # invalid formats
    ("data/raw/a.json", "https://e.com", "2026-01-01T00:00:00+00:00", "nothex", "", "MALFORMED:invalid_sha256"),
    ("data/raw/a.json", "https://e.com", "2026-01-01T00:00:00+00:00", "A" * 64 + "x", "", "MALFORMED:invalid_sha256"),
    ("data/raw/a.json", "not-a-url", "2026-01-01T00:00:00+00:00", "a" * 64, "", "MALFORMED:invalid_source_url"),
    ("data/raw/a.json", "https:///no-hostname", "2026-01-01T00:00:00+00:00", "a" * 64, "", "MALFORMED:invalid_source_url"),
    ("data/raw/a.json", "ftp://example.com", "2026-01-01T00:00:00+00:00", "a" * 64, "", "MALFORMED:invalid_source_url"),
    ("data/raw/a.json", "https://e.com", "yesterday", "a" * 64, "", "MALFORMED:invalid_retrieved_at_utc"),
    ("data/raw/a.json", "https://e.com", "2026-01-01T00:00:00", "a" * 64, "", "MALFORMED:invalid_retrieved_at_utc"),
    ("data/raw/a.json", "https://e.com", "2026-01-01T00:00:00+00:00", "a" * 64, "twelve", "MALFORMED:invalid_row_count"),
])
def test_detects_malformed_records(raw_env, row, url, ts, sha, rows, status):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}')      # one valid entry
    _append_row(raw, row, url, ts, sha, rows)        # the malformed entry
    res = verify_manifest(cfg)
    # the malformed record must be flagged and never reported OK; when the path is
    # empty the status itself is the key
    key = row if row else status
    assert (key, status) in res
    if row:
        assert "OK" not in [s for f, s in res if f == row]


def test_valid_record_still_ok_after_malformed_checks(raw_env):
    cfg, raw = raw_env
    _register(raw, "a.json", b'{"value": [1]}')
    res = verify_manifest(cfg)
    assert res == [("data/raw/a.json", "OK")]


def test_malformed_does_not_mask_missing(raw_env):
    cfg, raw = raw_env
    _write_valid_file(raw, "b.json")
    _register(raw, "b.json", b'{"value": [1]}')
    # delete the file -> MISSING, and add a malformed row -> both detected
    (raw / "b.json").unlink()
    _append_row(raw, "", "https://e.com", "2026-01-01T00:00:00+00:00", "a" * 64, "")
    statuses = {s for _, s in verify_manifest(cfg)}
    assert "MISSING" in statuses and any(s.startswith("MALFORMED") for s in statuses)


# --------------------------------------------------------------- URL / timestamp rules
def _row(url, ts):
    return {"file": "data/raw/a.json", "sha256": "a" * 64, "source_url": url,
            "retrieved_at_utc": ts, "rows": ""}


@pytest.mark.parametrize("url", [
    "https://:443/path",          # netloc but no hostname
    "https://.com",               # malformed hostname
    "https:///no-hostname",       # no netloc at all
    "ftp://example.com",          # scheme not allowed
    "not-a-url",                  # no scheme
])
def test_invalid_source_urls_rejected(url):
    from src.utils import _malformed
    assert _malformed(_row(url, "2026-01-01T00:00:00+00:00")) == "MALFORMED:invalid_source_url"


def test_valid_source_url_accepted():
    from src.utils import _malformed
    assert _malformed(_row("https://www.who.int/api/x", "2026-01-01T00:00:00+00:00")) is None


@pytest.mark.parametrize("ts", [
    "2026-12-07T20:45:00+00:00",   # explicit UTC offset
    "2026-12-07T20:45:00Z",        # Z suffix = UTC
])
def test_valid_utc_timestamps_accepted(ts):
    from src.utils import _malformed
    assert _malformed(_row("https://www.who.int/api/x", ts)) is None


@pytest.mark.parametrize("ts", [
    "2026-12-07T20:45:00",         # no timezone information
    "2026-12-07T20:45:00+02:00",   # timezone-aware but NOT UTC
    "yesterday",                   # not a timestamp at all
])
def test_invalid_timestamps_rejected(ts):
    from src.utils import _malformed
    assert _malformed(_row("https://www.who.int/api/x", ts)) == "MALFORMED:invalid_retrieved_at_utc"
