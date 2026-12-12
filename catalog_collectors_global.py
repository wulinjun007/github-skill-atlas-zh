"""Bounded index from Best of AI's CC0 content directory.

Only frontmatter metadata is read. Original English descriptions are retained;
Chinese descriptions are left empty for the workbench's translator. The listed
product, Skill, and model URLs are never followed by this collector.

Upstream content license:
https://github.com/best-of-ai/best-of-ai/blob/main/LICENSE
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from http.client import IncompleteRead
from io import BytesIO
import json
import re
import subprocess
import tarfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


SOURCES = [{
    "id": "best_of_ai_global",
    "name": "Best of AI 全球资源（CC0）",
    "url": "https://github.com/best-of-ai/best-of-ai",
    "kind": "directory",
}]

ARCHIVE_URL = "https://codeload.github.com/best-of-ai/best-of-ai/tar.gz/refs/heads/main"
CONTENT_PREFIX = "best-of-ai-main/content/"
MAX_COMPRESSED_BYTES = 20_000_000
MAX_MARKDOWN_BYTES = 80_000
MAX_ITEMS_PER_TYPE = 60

TOOL_CATEGORIES = {
    "Code Assistant": ("编程开发", "代码助手"),
    "DevTools": ("编程开发", "开发工具"),
    "AI Agents": ("编程开发", "AI 智能体"),
    "Writing Assistants": ("内容创作", "写作助手"),
    "Video Generator": ("内容创作", "视频生成"),
    "Video Editor": ("内容创作", "视频剪辑"),
    "Image Generation": ("设计创意", "图像生成"),
    "Image Editing": ("设计创意", "图像编辑"),
    "Graphic Design": ("设计创意", "平面设计"),
    "Research Tools": ("教育科研", "研究工具"),
    "Learning Tools": ("教育科研", "学习工具"),
    "Marketing": ("营销增长", "营销工具"),
    "E-Commerce": ("电商跨境", "电商工具"),
    "Business Tools": ("商业运营", "商业工具"),
    "Data": ("数据分析", "数据工具"),
    "Meeting Assistants": ("办公效率", "会议助手"),
    "Social Media Tools": ("营销增长", "社交媒体"),
    "AI Directories": ("其他", "AI 资源导航"),
    "Music Generation": ("内容创作", "音乐生成"),
    "Audio": ("内容创作", "音频工具"),
}
MODEL_CATEGORIES = {
    "Language": "语言模型",
    "Multimodal": "多模态模型",
    "Reasoning": "推理模型",
    "Image Generation": "图像生成模型",
    "Audio Generation": "音频生成模型",
    "Code": "代码模型",
    "Embedding": "向量模型",
    "Video Generation": "视频生成模型",
    "Audio": "音频模型",
    "Image": "图像模型",
}
SKILL_CATEGORIES = {
    "Development & Engineering": ("编程开发", "开发与工程"),
    "Design & Creative": ("设计创意", "设计与创意"),
    "Workflow & Productivity": ("办公效率", "工作流与效率"),
    "Business & Finance": ("商业运营", "商业与财务"),
    "Communication & Writing": ("内容创作", "沟通与写作"),
    "Code Review & Quality": ("编程开发", "代码审查与质量"),
    "Browser & Agent Automation": ("编程开发", "浏览器与智能体自动化"),
    "Document Automation": ("办公效率", "文档自动化"),
    "Testing & Debugging": ("安全运维", "测试与调试"),
}


def _clean(value: object, limit: int = 1000) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _scalar(value: str) -> str:
    value = value.strip()
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if value.startswith('"') and value.endswith('"'):
        try:
            return str(json.loads(value))
        except ValueError:
            return value[1:-1]
    return value if value not in {"|", ">", "null", "~"} else ""


def _frontmatter(markdown: str) -> dict[str, str]:
    match = re.match(r"\A---\s*\n(.*?)\n---(?:\s*\n|\Z)", markdown, re.S)
    if not match:
        return {}
    result: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key):
            result[key] = _scalar(value)
    return result


def _public_url(raw: object) -> str:
    value = _clean(raw, 1500)
    parts = urlsplit(value)
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
        return ""
    return value


def _fetch_archive() -> bytes:
    request = Request(ARCHIVE_URL, headers={"User-Agent": "GitHubTrendingZH/1.0", "Accept": "application/gzip"})
    try:
        with urlopen(request, timeout=45) as response:
            if urlsplit(response.url).hostname != "codeload.github.com":
                raise ValueError("Best of AI 压缩包重定向到未知站点")
            payload = response.read(MAX_COMPRESSED_BYTES + 1)
    except (OSError, TimeoutError, IncompleteRead):
        # codeload occasionally closes a long chunked response mid-transfer.
        result = subprocess.run(
            ["curl", "--http1.1", "--silent", "--show-error", "--fail", "--location",
             "--retry", "2", "--retry-all-errors", "--max-time", "90",
             "--max-filesize", str(MAX_COMPRESSED_BYTES), ARCHIVE_URL],
            check=True, capture_output=True, timeout=120,
        )
        payload = result.stdout
    if len(payload) > MAX_COMPRESSED_BYTES:
        raise ValueError("Best of AI 压缩包超过 20 MB 读取限制")
    return payload


def _record(kind: str, member_name: str, meta: dict[str, str]) -> dict | None:
    if kind == "tools":
        category = _clean(meta.get("category_name"), 100)
        taxonomy = TOOL_CATEGORIES.get(category)
        target = _public_url(meta.get("website"))
        item_type = "AI工具"
    elif kind == "models":
        category = _clean(meta.get("model_type"), 100)
        taxonomy = ("模型平台", MODEL_CATEGORIES[category]) if category in MODEL_CATEGORIES else None
        target = _public_url(meta.get("product_url"))
        item_type = "模型"
    else:
        category = _clean(meta.get("skill_type"), 100)
        taxonomy = SKILL_CATEGORIES.get(category)
        target = _public_url(meta.get("source_url"))
        item_type = "技能"
    title = _clean(meta.get("name") or meta.get("title"), 180)
    description = _clean(meta.get("description"), 1000)
    if not taxonomy or not title or not target:
        return None
    path = member_name.removeprefix("best-of-ai-main/")
    source_url = "https://github.com/best-of-ai/best-of-ai/blob/main/" + path
    try:
        rank = int(meta.get("rank") or "")
    except ValueError:
        rank = 999999
    return {
        "title": title,
        "descriptionOriginal": description,
        "descriptionZh": "",
        "type": item_type,
        "url": target,
        "sourceUrl": source_url,
        "sourceCategoryOriginal": category,
        "sourceCategoryZh": taxonomy[1],
        "field": taxonomy[0],
        "subcategory": taxonomy[1],
        "classificationBasis": "原站分类映射",
        "_rank": rank,
    }


def _balanced(groups: dict[str, list[dict]], limit: int) -> list[dict]:
    groups = {name: sorted(rows, key=lambda row: (row["_rank"], row["title"].casefold()))
              for name, rows in groups.items()}
    categories = sorted(groups)
    indexes = {name: 0 for name in categories}
    result: list[dict] = []
    seen_urls: set[str] = set()
    while len(result) < limit:
        progressed = False
        for category in categories:
            rows = groups[category]
            index = indexes[category]
            if index >= len(rows):
                continue
            indexes[category] += 1
            progressed = True
            row = rows[index]
            if row["url"] in seen_urls:
                continue
            seen_urls.add(row["url"])
            row = {key: value for key, value in row.items() if key != "_rank"}
            row["sourceRank"] = len(result) + 1
            result.append(row)
            if len(result) >= limit:
                break
        if not progressed:
            break
    return result


def collect_source(source_id: str, fetch_html=None) -> dict:
    """Return at most 60 items each from tools, models and Skills."""
    if source_id != "best_of_ai_global":
        raise ValueError(f"Unknown global source: {source_id}")
    payload = _fetch_archive()
    groups: dict[str, dict[str, list[dict]]] = {kind: defaultdict(list) for kind in ("tools", "models", "skills")}
    seen_count = {kind: 0 for kind in groups}
    with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as archive:
        for member in archive:
            if not member.isfile() or member.size > MAX_MARKDOWN_BYTES:
                continue
            parts = member.name.removeprefix(CONTENT_PREFIX).split("/")
            if not member.name.startswith(CONTENT_PREFIX) or len(parts) != 2 or parts[0] not in groups or not parts[1].endswith(".md"):
                continue
            kind = parts[0]
            seen_count[kind] += 1
            handle = archive.extractfile(member)
            if handle is None:
                continue
            meta = _frontmatter(handle.read(MAX_MARKDOWN_BYTES + 1).decode("utf-8", errors="replace"))
            row = _record(kind, member.name, meta)
            if row:
                groups[kind][row["sourceCategoryOriginal"]].append(row)
    selected = {kind: _balanced(group, MAX_ITEMS_PER_TYPE) for kind, group in groups.items()}
    items = selected["tools"] + selected["models"] + selected["skills"]
    categories = []
    for kind, category_map in (("tools", TOOL_CATEGORIES), ("models", MODEL_CATEGORIES), ("skills", SKILL_CATEGORIES)):
        for original, value in category_map.items():
            if original not in groups[kind]:
                continue
            zh = value[1] if isinstance(value, tuple) else value
            categories.append({"nameZh": zh, "url": SOURCES[0]["url"]})
    return {
        "items": items,
        "categories": categories,
        "coverage": {
            "scope": "上游 CC0 内容库 tools / models / skills 三类各均衡取最多 60 条；不是全库或质量排名",
            "availableOnReadPages": sum(seen_count.values()),
            "collected": len(items),
            "byType": {kind: len(selected[kind]) for kind in selected},
            "archiveBytes": len(payload),
            "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "license": "https://github.com/best-of-ai/best-of-ai/blob/main/LICENSE",
            "note": "仅复用源仓库标明为 CC0 的内容字段；价格、模型能力、许可证等随时可能变化，未在本站独立核验。英文简介保留原文，中文简介需翻译后才显示。",
        },
    }
