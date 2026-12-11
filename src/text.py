"""Stage 3 - text features (role 3): split a DON title into disease + countries."""
from __future__ import annotations

import hashlib
import logging
import re

import pandas as pd

from .utils import ChangeLog, read_csv, update_stats, write_rejected

log = logging.getLogger(__name__)

# Separators. A hyphen surrounded by spaces always separates. A hyphen with a space on ONE side only separates
# when a capital letter follows ("virus- Democratic" yes, "mink- associated" no). En/em dashes and the look-alikes
# U+FF0D / U+FF70 / U+30FC seen in real WHO titles may be tight.
_CAP = r"(?=[A-Z\u00C0-\u00DE])"
SEP_RE = re.compile(r"\s+[-\u2010\u2011]\s+|\s+[-\u2010\u2011]" + _CAP + r"|[-\u2010\u2011]\s+" + _CAP
                    + r"|\s*[\u2012-\u2015\u2212\uff0d\uff70\u30fc]\s*")
# Fallback for titles like "Diphtheria-Guinea": a tight hyphen between a lowercase letter or ")" and a capital.
# (Not "SARS-CoV-2", "MERS-CoV", "vaccine-derived".) The LAST such hyphen is used; wrong guesses are rejected later
# as unmatched_country, never silently kept.
TIGHT_RE = re.compile(r"(?<=[a-z\)])-(?=[A-Z])")
UPDATE_RE = re.compile(r"\s*[\(\[]\s*(?:update[d]?|situation update|corrigendum)[^)\]]*[\)\]]\s*$", re.I)
PREFIX_RE = re.compile(r"^\s*disease outbreak news\s*[:;|]\s*", re.I)
MULTI_RE = re.compile(r"\b(multi[- ]?country|multiple countries|several countries|multi[- ]?region|multi[- ]?locations?)\b", re.I)
NONCOUNTRY_RE = re.compile(r"\b(global|worldwide|region|regions|regional)\b", re.I)
CONTINENTS = {"africa", "europe", "americas", "asia", "middle east", "south america", "north america"}
SPLIT_RE = re.compile(r"\s*(?:,|;|&|/|\band\b)\s*", re.I)
# country names that contain "and": must not be split
PROTECTED = ["Trinidad and Tobago", "Bosnia and Herzegovina", "Saint Kitts and Nevis",
             "Antigua and Barbuda", "Sao Tome and Principe", "Saint Vincent and the Grenadines",
             "Turks and Caicos Islands", "Saint Pierre and Miquelon", "Wallis and Futuna",
             "São Tomé and Príncipe", "United Kingdom of Great Britain and Northern Ireland"]
# trailing "ex-China" / "(ex Nigeria)" = where the case was imported from, not part of the country name
EX_RE = re.compile(r"\s+\(?\s*ex[\s-][^)]*\)?\s*$", re.I)
_MARK = "\u0001"


def clean_title(t: str) -> str:
    t = re.sub(r"\s+", " ", str(t).replace("\xa0", " ")).strip()
    t = PREFIX_RE.sub("", t)
    return UPDATE_RE.sub("", t).strip()


def _protect(s: str) -> str:
    for p in PROTECTED:
        s = re.sub(re.escape(p), lambda m: m.group(0).replace(" and ", _MARK), s, flags=re.I)
    return s


def parse_title(title) -> dict:
    """Returns {disease, places, status, method}. status is 'ok' or the reject reason.
    method: 'dash' (old style 'Disease - Country') or 'comma' (newer style 'Disease, Country, Country')."""
    if title is None or (isinstance(title, float) and pd.isna(title)) or not str(title).strip():
        return dict(disease=None, places=[], status="empty_title", method="none")
    t = clean_title(title)
    parts, method = SEP_RE.split(t, maxsplit=1), "dash"
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        if MULTI_RE.search(t):                            # e.g. "Multi-country monkeypox outbreak: situation update"
            return dict(disease=t, places=[], status="multi_country_unspecified", method="none")
        tight = list(TIGHT_RE.finditer(t))
        if tight:
            i = tight[-1].start()
            parts, method = [t[:i], t[i + 1:]], "tight_hyphen"
        else:
            parts, method = t.split(",", 1), "comma"      # fallback: split at the FIRST comma
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            return dict(disease=t, places=[], status="no_separator", method="none")
    disease, tail = parts[0].strip(), parts[1].strip()
    if MULTI_RE.search(tail) or MULTI_RE.fullmatch(disease):   # 'Disease - Multi-country' or 'Multi-Country - Disease'
        return dict(disease=disease, places=[], status="multi_country_unspecified", method=method)
    places = [EX_RE.sub("", p.replace(_MARK, " and ")).strip() for p in SPLIT_RE.split(_protect(tail)) if p.strip()]
    # drop regions, continents, and anything with a digit (dates / report numbers are never country names)
    places = [p for p in places if not NONCOUNTRY_RE.search(p) and p.casefold() not in CONTINENTS
              and not re.search(r"\d", p)]
    if not places:
        status = "multi_country_unspecified" if MULTI_RE.search(disease) else "non_country"
        return dict(disease=disease, places=[], status=status, method=method)
    return dict(disease=disease, places=places, status="ok", method=method)


def item_id_from_url(url: str) -> str:
    slug = str(url).rstrip("/").split("/")[-1]
    return slug if slug else hashlib.sha1(str(url).encode()).hexdigest()[:10]


def parse_titles(listing: pd.DataFrame):
    ok, rej = [], []
    for r in listing.to_dict("records"):
        p = parse_title(r.get("title"))
        carry = {k: r[k] for k in ("pub_date", "iso_year", "iso_week", "week_start_utc") if k in r}
        base = dict(item_id=item_id_from_url(r["url"]), url=r["url"], title=r.get("title"), **carry,
                    date_raw=r.get("date_raw"), source_page=r.get("source_page"), disease_raw=p["disease"],
                    split_method=p["method"])
        if p["status"] == "ok":
            for k, c in enumerate(p["places"]):
                ok.append(dict(base, row_id=f"{base['item_id']}#{k}", country_raw=c,
                               n_countries_in_title=len(p["places"])))
        else:
            rej.append(dict(base, row_id=f"{base['item_id']}#0", country_raw=None,
                            n_countries_in_title=0, reject_reason=p["status"]))
    return pd.DataFrame(ok), pd.DataFrame(rej)


def run(cfg: dict, offline: bool = False) -> None:
    cl, interim = ChangeLog(cfg, "parse"), cfg["paths"]["interim"]
    listing = read_csv(interim / "listing_dated.csv")
    ok, rej = parse_titles(listing)
    multi = ok[ok.n_countries_in_title > 1].item_id.nunique() if len(ok) else 0
    extra = len(ok) - ok.item_id.nunique() if len(ok) else 0
    cl.add("split_title", "title", "split on first dash -> disease | countries", len(listing),
           listing.title.iloc[0] if len(listing) else "")
    cl.add("explode_multi_country", "country_raw", "one row per country named in title", extra,
           f"{multi} titles name >1 country: {len(listing)} items -> {len(ok)} rows (+{extra})")
    by = ok.drop_duplicates("item_id").split_method.value_counts() if len(ok) else {}
    cl.add("tight_hyphen_fallback", "title", "no spaced dash -> split at tight hyphen 'Disease-Country'", int(by.get("tight_hyphen", 0)))
    cl.add("comma_fallback", "title", "no dash found -> split at first comma (newer WHO title style)", int(by.get("comma", 0)))
    for reason, n in (rej.reject_reason.value_counts().items() if len(rej) else []):
        cl.add("reject_title", "title", f"title could not be split: {reason}", n)
    ok.to_csv(interim / "parsed.csv", index=False)
    write_rejected(cfg, "parse", rej)
    rej.to_csv(cfg["paths"]["reports"] / "known_failures.csv", index=False)
    update_stats(cfg, n_titles_multi_country=int(multi), n_rows_after_explode=len(ok),
                 n_parse_rejected=len(rej))
    cl.save()
