#!/usr/bin/env python3
"""Build the public, static GitHub Pages data from public source snapshots.

This script has no cloud translation key. It preserves source descriptions,
uses already reviewed local Chinese translations when available, and marks
English-only entries as pending instead of inventing summaries.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from catalog import CatalogManager, ROOT, atomic_json, looks_chinese, read_json, utc_now


GITHUB = "https://github.com/trending"
SNAPSHOTS = ROOT / "data" / "snapshots"
TRANSLATIONS = ROOT / "data" / "translations.json"
PERIODS = ("daily", "weekly", "monthly")
TREND_RE = re.compile(r"([\d,]+)\s+stars?\s+(?:today|this week|this month)\b", re.I)
REPO_RE = re.compile(r"^/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?$")


def load_translations() -> dict:
    value = read_json(TRANSLATIONS)
    return value if isinstance(value, dict) else {}


def chinese_for(original: str, cache: dict) -> str:
    if looks_chinese(original):
        return original
    key = hashlib.sha256(original.encode("utf-8")).hexdigest()
    entry = cache.get(key)
    return str(entry.get("zh") or "") if isinstance(entry, dict) else ""


def reviewed_chinese_for(original: str, cache: dict) -> str:
    if not original:
        return ""
    key = hashlib.sha256(original.encode("utf-8")).hexdigest()
    entry = cache.get(key)
    if not isinstance(entry, dict) or not entry.get("reviewedAt"):
        return ""
    translated = str(entry.get("zh") or "")
    return translated if looks_chinese(translated) else ""


def cached_translation_status(original: str, translated: str, cache: dict) -> str:
    if not original or not translated or looks_chinese(original):
        return ""
    entry = cache.get(hashlib.sha256(original.encode("utf-8")).hexdigest())
    if not isinstance(entry, dict) or str(entry.get("zh") or "") != translated:
        return ""
    return "AI译文，已对照原文" if entry.get("reviewedAt") else "机器翻译，需核对"


def github_number(article, suffix: str) -> int | None:
    link = article.select_one(f'a[href$="/{suffix}"]')
    if link is None:
        return None
    match = re.search(r"[\d,]+", link.get_text(" ", strip=True))
    return int(match.group().replace(",", "")) if match else None


def fetch_trending(period: str) -> dict:
    url = GITHUB + "?since=" + period
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/127.0 Safari/537.36",
        "Accept": "text/html",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urlopen(request, timeout=25) as response:
        body = response.read(3_000_001)
    if len(body) > 3_000_000:
        raise ValueError("GitHub Trending page exceeds 3 MB")
    soup = BeautifulSoup(body, "html.parser")
    items: list[dict] = []
    for article in soup.select("article.Box-row"):
        link = article.select_one("h2 a[href]")
        href = link.get("href", "").strip() if link else ""
        if not REPO_RE.fullmatch(href):
            continue
        description = article.select_one("p")
        language = article.select_one('[itemprop="programmingLanguage"]')
        match = TREND_RE.search(article.get_text(" ", strip=True))
        name = href.strip("/")
        items.append({
            "rank": len(items) + 1,
            "name": name,
            "url": "https://github.com/" + name,
            "description": description.get_text(" ", strip=True) if description else "",
            "language": language.get_text(" ", strip=True) if language else "",
            "stars": github_number(article, "stargazers"),
            "forks": github_number(article, "forks"),
            "periodStars": int(match.group(1).replace(",", "")) if match else None,
        })
    if not items:
        raise ValueError("GitHub Trending page has no recognizable repositories")
    return {"sourceUrl": url, "fetchedAt": utc_now(), "items": items}


def build_trending(refresh: bool, translations: dict) -> dict:
    result = {"generatedAt": utc_now(), "periods": {}}
    for period in PERIODS:
        path = SNAPSHOTS / (period + "-all.json")
        previous = read_json(path)
        error = ""
        if refresh or not previous:
            try:
                snapshot = fetch_trending(period)
                atomic_json(path, snapshot)
            except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
                snapshot = previous
                error = f"本次抓取失败：{str(exc)[:160]}"
        else:
            snapshot = previous
        if not snapshot:
            result["periods"][period] = {
                "sourceUrl": GITHUB + "?since=" + period,
                "fetchedAt": None,
                "items": [],
                "stale": True,
                "error": error or "尚无成功快照",
            }
            continue
        enriched = []
        for raw in snapshot.get("items", []):
            item = dict(raw)
            original = str(item.get("description") or "")
            existing_zh = str(item.get("descriptionZh") or "")
            item["descriptionZh"] = reviewed_chinese_for(original, translations) or (
                existing_zh if looks_chinese(existing_zh) else (chinese_for(original, translations) if original else "")
            )
            item["translationStatus"] = cached_translation_status(original, item["descriptionZh"], translations)
            enriched.append(item)
        result["periods"][period] = {
            "sourceUrl": snapshot.get("sourceUrl", GITHUB + "?since=" + period),
            "fetchedAt": snapshot.get("fetchedAt"),
            "items": enriched,
            "stale": bool(error),
            "error": error or None,
        }
    return result


def build_catalog(refresh: bool, translations: dict) -> dict:
    manager = CatalogManager()
    if refresh:
        manager._run_refresh()
    result = manager.response()
    for item in result["items"]:
        original = item["descriptionOriginal"]
        if original and not item["descriptionZh"] and not any(character.isalnum() for character in original):
            item["descriptionZh"] = "原站未提供可读简介。"
            item["translationStatus"] = "原站简介不可读"
            continue
        reviewed = reviewed_chinese_for(original, translations)
        if reviewed or (not item["descriptionZh"] and original):
            translated = reviewed or chinese_for(original, translations)
            if translated:
                item["descriptionZh"] = translated
                item["translationStatus"] = cached_translation_status(original, translated, translations) or "原站中文"
        elif original and item["descriptionZh"]:
            status = cached_translation_status(original, item["descriptionZh"], translations)
            if status:
                item["translationStatus"] = status
    result["translation"] = {
        "done": sum(bool(item["descriptionZh"]) or not item["descriptionOriginal"] for item in result["items"]),
        "chinese": sum(bool(item["descriptionZh"]) for item in result["items"]),
        "noDescription": sum(not item["descriptionOriginal"] for item in result["items"]),
        "pending": sum(bool(item["descriptionOriginal"]) and not item["descriptionZh"] for item in result["items"]),
        "sourcePlaceholder": sum(item["translationStatus"] == "原站简介不可读" for item in result["items"]),
        "total": len(result["items"]),
    }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="构建公开静态站数据")
    parser.add_argument("--refresh", action="store_true", help="重新抓取所有公开源")
    parser.add_argument("--site-dir", type=Path, default=ROOT / "pages")
    args = parser.parse_args()
    translations = load_translations()
    catalog = build_catalog(args.refresh, translations)
    trending = build_trending(args.refresh, translations)
    output = args.site_dir / "data"
    output.mkdir(parents=True, exist_ok=True)
    atomic_json(output / "catalog.json", catalog)
    atomic_json(output / "trending.json", trending)
    print(json.dumps({
        "generatedAt": utc_now(),
        "catalogItems": len(catalog["items"]),
        "catalogChinese": sum(bool(item["descriptionZh"]) for item in catalog["items"]),
        "catalogMissingDescription": sum(not item["descriptionOriginal"] for item in catalog["items"]),
        "sources": {source["id"]: source["status"] for source in catalog["sources"]},
        "trending": {period: {
            "items": len(data["items"]), "fetchedAt": data["fetchedAt"], "stale": data["stale"],
        } for period, data in trending["periods"].items()},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
