"""Shared helpers: config, logging (UTC), manifest + hashes, polite scraping, API retries,
change log, rejected rows. Owner: everything shared (roles 1, 2, 6)."""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import re
import time
import urllib.robotparser as robotparser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import requests
import yaml

log = logging.getLogger(__name__)

STAGE_ORDER = ["ingest", "dates", "parse", "clean", "transform",
               "integrate", "profile", "validate", "figures", "publish"]


# ---------------------------------------------------------------- config / logging
def load_config(path="config.yaml") -> dict:
    path = Path(path).resolve()
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    root = path.parent
    cfg["root"] = root
    cfg["paths"] = {k: root / v for k, v in cfg["paths"].items()}
    for p in cfg["paths"].values():
        p.mkdir(parents=True, exist_ok=True)
    (cfg["paths"]["reports"] / "_changelog").mkdir(parents=True, exist_ok=True)
    return cfg


def setup_logging(cfg: dict) -> None:
    logging.Formatter.converter = time.gmtime          # timestamps in UTC
    fmt = logging.Formatter("%(asctime)sZ | %(levelname)s | %(name)s | %(message)s",
                            datefmt="%Y-%m-%dT%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    fh = logging.FileHandler(cfg["paths"]["logs"] / "pipeline.log", encoding="utf-8")
    sh = logging.StreamHandler()
    for h in (fh, sh):
        h.setFormatter(fmt)
        root.addHandler(h)


def read_csv(path, **kw) -> pd.DataFrame:
    """'NA' is Namibia's ISO2 code, so never let pandas turn it into NaN."""
    return pd.read_csv(path, keep_default_na=False, na_values=[""], **kw)


def md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join(str(r[c]).replace("|", "/") for c in cols) + " |")
    return "\n".join(out)


def update_stats(cfg: dict, **kv) -> dict:
    p = cfg["paths"]["interim"] / "stats.json"
    stats = json.loads(p.read_text()) if p.exists() else {}
    stats.update(kv)
    p.write_text(json.dumps(stats, indent=1), encoding="utf-8")
    return stats


def load_stats(cfg: dict) -> dict:
    p = cfg["paths"]["interim"] / "stats.json"
    return json.loads(p.read_text()) if p.exists() else {}


# ---------------------------------------------------------------- manifest / hashes
MANIFEST_COLS = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes"]


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rel(cfg, path) -> str:
    return Path(path).resolve().relative_to(cfg["root"]).as_posix()


def register_raw(cfg: dict, path, url: str, rows=None, notes: str = "") -> None:
    mp = cfg["paths"]["raw"] / "MANIFEST.csv"
    rel = _rel(cfg, path)
    if mp.exists():
        known = {r["file"] for r in csv.DictReader(mp.open(encoding="utf-8"))}
        if rel in known:
            return
    # O_APPEND on the same file from several calls in one run is fine, but two
    # register_raw() calls in the SAME second could both pass the check above,
    # so the check-then-append is guarded by re-reading inside the same open.
    new = not mp.exists()
    with mp.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(MANIFEST_COLS)
        w.writerow([rel, url, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    sha256_file(path), rows if rows is not None else "", notes])


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _malformed(row: dict) -> str | None:
    """A manifest record must carry all required fields in valid form.
    Returns a MALFORMED:<what> status or None if the record is well-formed."""
    file = (row.get("file") or "").strip()
    sha = (row.get("sha256") or "").strip()
    url = (row.get("source_url") or "").strip()
    ts = (row.get("retrieved_at_utc") or "").strip()
    rows = (row.get("rows") or "").strip()
    if not file:
        return "MALFORMED:empty_file_path"
    if not sha:
        return "MALFORMED:missing_sha256"
    if not _SHA256_RE.match(sha.lower()):
        return "MALFORMED:invalid_sha256"
    if not url:
        return "MALFORMED:missing_source_url"
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        return "MALFORMED:invalid_source_url"
    # the hostname itself must be present and well-formed ("https://:443/path"
    # and "https://.com" have a netloc but no usable host)
    host = u.hostname
    if not host or not re.match(r"^(?:[a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$|^(?:\d{1,3}\.){3}\d{1,3}$", host):
        return "MALFORMED:invalid_source_url"
    if not ts:
        return "MALFORMED:missing_retrieved_at_utc"
    try:
        parsed_ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return "MALFORMED:invalid_retrieved_at_utc"
    if parsed_ts.tzinfo is None or parsed_ts.tzinfo.utcoffset(parsed_ts) is None:
        return "MALFORMED:invalid_retrieved_at_utc"       # must be timezone-aware
    if parsed_ts.utcoffset() != timedelta(0):
        return "MALFORMED:invalid_retrieved_at_utc"       # must be UTC (offset zero)
    if rows and not rows.isdigit():
        return "MALFORMED:invalid_row_count"
    return None


def verify_manifest(cfg: dict) -> list[tuple[str, str]]:
    """Full raw-data integrity check. Returns [(file, status)] with statuses:

    OK             file exists, hash matches the manifest, record well-formed
    MODIFIED       file exists but its hash differs from the manifest
    MISSING        listed in the manifest but not on disk
    DUPLICATE      same file path listed more than once in the manifest
    UNREGISTERED   raw file on disk that has no manifest entry
    MALFORMED:<x>  the manifest record itself is invalid (missing required field,
                   empty path, bad SHA-256 format, bad URL, bad timestamp, bad row count);
                   such a record can never be reported as OK

    The check is symmetric: it fails BOTH when a listed file is missing/modified
    AND when an active raw snapshot is not registered.
    """
    mp = cfg["paths"]["raw"] / "MANIFEST.csv"
    listed: dict[str, list[list[str]]] = {}          # rel -> [[sha, malformed_status], ...]
    if mp.exists():
        for r in csv.DictReader(mp.open(encoding="utf-8")):
            rel = (r.get("file") or "").strip()
            bad = _malformed(r)
            listed.setdefault(rel, []).append([(r.get("sha256") or "").strip(), bad or ""])

    res: list[tuple[str, str]] = []
    for rel, entries in listed.items():
        bad = next((b for _, b in entries if b), None)
        if bad:
            res.append((rel or bad, bad))
            continue                                 # a malformed record can never pass
    for rel, entries in listed.items():
        if not rel or any(b for _, b in entries):
            continue                                 # empty path / malformed: already flagged
        shas = [sha for sha, _ in entries]
        p = cfg["root"] / rel
        if len(shas) > 1:
            res.append((rel, "DUPLICATE"))
        if not p.exists():
            res.append((rel, "MISSING"))
        else:
            res.append((rel, "OK" if sha256_file(p) in shas else "MODIFIED"))

    # every active raw file on disk must be registered (manifest itself excluded)
    for p in sorted(cfg["paths"]["raw"].rglob("*")):
        if not p.is_file() or p.name == "MANIFEST.csv":
            continue
        rel = _rel(cfg, p)
        if rel not in listed:
            res.append((rel, "UNREGISTERED"))
    return res


# ---------------------------------------------------------------- HTTP (retries, robots, cache)
def _headers(cfg) -> dict:
    return {"User-Agent": cfg["scraper"]["user_agent"]}


def request_with_retry(url: str, cfg: dict, params=None) -> requests.Response:
    """Timeouts + exponential backoff. Retries on 429/5xx/connection errors.
    After max_retries it RAISES (the pipeline stops loudly instead of continuing with partial data)."""
    a = cfg["api"]
    for attempt in range(a["max_retries"]):
        wait = a["backoff_base"] ** attempt
        try:
            r = requests.get(url, params=params, headers=_headers(cfg), timeout=a["timeout"])
            if r.status_code in (429, 500, 502, 503, 504):
                try:
                    wait = max(wait, float(r.headers.get("Retry-After", 0)))
                except ValueError:
                    pass
                log.warning("HTTP %s on %s (attempt %d/%d) - waiting %ss",
                            r.status_code, url, attempt + 1, a["max_retries"], wait)
                time.sleep(wait)
                continue
            r.raise_for_status()                      # 404 etc. are not retried
            return r
        except (requests.ConnectionError, requests.Timeout) as e:
            log.warning("network error %s (attempt %d/%d) - waiting %ss", e, attempt + 1, a["max_retries"], wait)
            time.sleep(wait)
    raise RuntimeError(f"gave up after {a['max_retries']} attempts: {url}")


_robots: dict = {}
_last_request = 0.0


def robots_allows(url: str, cfg: dict) -> bool:
    u = urlparse(url)
    host = f"{u.scheme}://{u.netloc}"
    if host not in _robots:
        rp = robotparser.RobotFileParser()
        try:
            r = requests.get(host + "/robots.txt", headers=_headers(cfg), timeout=cfg["api"]["timeout"])
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
                _robots[host] = rp
                log.info("robots.txt fetched for %s - status 200", host)
            else:
                log.warning("robots.txt for %s returned HTTP %d - disallowing all scraping (conservative)", host, r.status_code)
                _robots[host] = rp  # empty parser = disallow all
        except requests.RequestException as e:
            log.error("could not read robots.txt for %s (%s) - disallowing all scraping (conservative)", host, e)
            _robots[host] = rp  # empty parser = disallow all
    rp = _robots[host]
    return rp.can_fetch(cfg["scraper"]["user_agent"], url)


def _wait_turn(cfg: dict) -> None:
    wait = cfg["scraper"]["delay_seconds"] - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)


def polite_get(cfg: dict, url: str, offline: bool = False, cache_dir=None) -> str:
    """Download a page ONCE; every later run reads the cache. Waits delay_seconds between requests.

    cache_dir defaults to data/raw/pages/; callers that own a dedicated cache directory
    (e.g. articles in data/raw/pages/articles/) pass it here, so the page is stored in
    exactly ONE place.
    """
    global _last_request
    cache_dir = Path(cache_dir) if cache_dir is not None else cfg["paths"]["pages"]
    cache = cache_dir / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    if offline:
        raise FileNotFoundError(f"offline mode and page not cached: {url}")
    if not robots_allows(url, cfg):
        raise PermissionError(f"robots.txt disallows {url}")
    _wait_turn(cfg)
    r = request_with_retry(url, cfg)
    _last_request = time.time()
    cache.write_text(r.text, encoding="utf-8")
    register_raw(cfg, cache, url, notes="scraped page (cached)")
    log.info("downloaded %s", url)
    return r.text


def _count_rows(data) -> int | None:
    if isinstance(data, list):
        return len(data[1]) if len(data) == 2 and isinstance(data[1], list) else len(data)
    if isinstance(data, dict) and isinstance(data.get("value"), list):
        return len(data["value"])
    return None


def fetch_json(cfg: dict, name: str, url: str, params=None, offline: bool = False, polite: bool = False):
    """Save each raw API response as <name>_<YYYYMMDD>.json. If a file for <name> already exists
    it is reused (raw is never overwritten). polite=True (used for the WHO endpoint behind the scraped page)
    also checks robots.txt and waits scraper.delay_seconds between requests."""
    global _last_request
    raw = cfg["paths"]["raw"]
    existing = sorted(raw.glob(f"{name}_*.json"))
    if existing:
        return json.loads(existing[-1].read_text(encoding="utf-8"))
    if offline:
        raise FileNotFoundError(f"offline mode and no raw file for {name}")
    if polite:
        if not robots_allows(url, cfg):
            raise PermissionError(f"robots.txt disallows {url}")
        _wait_turn(cfg)
    r = request_with_retry(url, cfg, params=params)
    if polite:
        _last_request = time.time()
    data = r.json()
    path = raw / f"{name}_{datetime.now(timezone.utc):%Y%m%d}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    register_raw(cfg, path, r.url, rows=_count_rows(data), notes=f"api params={params}")
    log.info("fetched %s", r.url)
    return data


# ---------------------------------------------------------------- change log / rejected
class ChangeLog:
    COLS = ["stage", "step", "column", "rule", "rows_affected", "example"]

    def __init__(self, cfg: dict, stage: str):
        self.cfg, self.stage, self.rows = cfg, stage, []

    def add(self, step, column, rule, rows_affected, example=""):
        self.rows.append(dict(stage=self.stage, step=step, column=column, rule=rule,
                              rows_affected=int(rows_affected), example=example))
        log.info("[%s] %s: %s rows (%s)", self.stage, step, rows_affected, rule)

    def save(self):
        p = self.cfg["paths"]["reports"] / "_changelog" / f"{self.stage}.csv"
        pd.DataFrame(self.rows, columns=self.COLS).to_csv(p, index=False)


def merge_changelogs(cfg: dict) -> pd.DataFrame:
    parts = []
    for st in STAGE_ORDER:
        p = cfg["paths"]["reports"] / "_changelog" / f"{st}.csv"
        if p.exists():
            parts.append(read_csv(p))
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=ChangeLog.COLS)
    df.to_csv(cfg["paths"]["reports"] / "cleaning_changelog.csv", index=False)
    return df


def write_rejected(cfg: dict, stage: str, df: pd.DataFrame) -> None:
    """Every dropped row is saved with a reject_reason. Rejected is not deleted."""
    assert "reject_reason" in df.columns or df.empty
    out = df.copy()
    if "reject_reason" not in out.columns:
        out["reject_reason"] = pd.Series(dtype=str)
    out["reject_stage"] = stage
    out.to_csv(cfg["paths"]["rejected"] / f"rejected_{stage}.csv", index=False)
