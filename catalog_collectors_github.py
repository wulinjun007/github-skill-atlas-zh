"""A bounded, source-attributed list of related public GitHub repositories.

GitHub repository search ranks these by total Stars. They are candidate links,
not GitHub Trending entries or independent quality recommendations.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode, urlsplit


QUERY = "topic:ai-tools-directory"
SEARCH_URL = "https://github.com/search?" + urlencode({"q": QUERY, "type": "repositories", "s": "stars", "o": "desc"})
API_URL = "https://api.github.com/search/repositories?" + urlencode({"q": QUERY, "sort": "stars", "order": "desc", "per_page": 40})
SOURCES = [{
    "id": "github_ai_directories",
    "name": "GitHub · AI 资源目录项目",
    "url": SEARCH_URL,
    "kind": "repository",
}]


def collect_source(source_id: str, fetch_html) -> dict:
    if source_id != "github_ai_directories":
        raise ValueError(f"Unknown GitHub source: {source_id}")
    payload = json.loads(fetch_html(API_URL))
    if not isinstance(payload.get("items"), list):
        raise ValueError("GitHub repository search returned no item list")
    items = []
    for row in payload["items"]:
        name = str(row.get("full_name") or "").strip()
        url = str(row.get("html_url") or "")
        parts = urlsplit(url)
        if not name or parts.scheme != "https" or parts.hostname != "github.com" or parts.path.strip("/") != name:
            continue
        items.append({
            "title": name,
            "descriptionOriginal": str(row.get("description") or "").strip(),
            "descriptionZh": "",
            "type": "GitHub项目",
            "url": url,
            "sourceUrl": url,
            "sourceCategoryOriginal": QUERY,
            "sourceCategoryZh": "AI 资源目录项目",
            "field": "编程开发",
            "subcategory": "AI 资源目录开源项目",
            "sourceRank": len(items) + 1,
            "classificationBasis": "GitHub topic 标签",
        })
    if not items:
        raise ValueError("GitHub repository search returned no recognizable repositories")
    return {
        "items": items,
        "categories": [{"nameZh": "AI 资源目录项目（按 Star 数）", "url": SEARCH_URL}],
        "coverage": {
            "scope": "GitHub repository search: topic:ai-tools-directory，按总 Star 数降序取前 40；不是 Trending 热榜或质量排名",
            "availableOnReadPages": payload.get("total_count"),
            "collected": len(items),
            "categoryCount": 1,
            "note": "Star 数可变，项目许可证与实际维护状况需点原仓库核对。",
        },
    }
