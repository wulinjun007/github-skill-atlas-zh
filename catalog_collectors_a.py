"""Read-only collectors for the first group of user supplied Skill/AI directories.

Each collector returns a bounded, source-attributed index. It never downloads,
installs, or executes a listed Skill. ``fetch_html`` is supplied by the host
application and must return the response body as text or raise on failure.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup


SOURCES = [
    {
        "id": "skillhub",
        "name": "SkillHub（腾讯）",
        "url": "https://skillhub.cn/skills?sortBy=score",
        "inputUrls": ["https://skillhub.cn/skills?sortBy=score", "https://skillhub.cn/"],
        "kind": "skill",
    },
    {"id": "agent_skills", "name": "Agent Skills", "url": "https://agent-skills.cc/zh", "kind": "skill"},
    {"id": "ligen", "name": "AI 技能导航", "url": "https://skill.ligen.cn/", "kind": "skill"},
    {"id": "skill_cn", "name": "Skill Hub 中国", "url": "https://www.skill-cn.com/", "kind": "skill"},
    {"id": "skill36kr", "name": "小桔 Skill 商城", "url": "https://www.skill36kr.com/", "kind": "skill"},
    {"id": "ai_bot", "name": "AI 工具集", "url": "https://ai-bot.cn/", "kind": "tool"},
]


_SKILLHUB_FIELDS = {
    "pay-skill": "商业运营",
    "office-efficiency": "办公效率",
    "content-creation": "内容创作",
    "dev-programming": "编程开发",
    "data-analysis": "数据分析",
    "design-media": "设计创意",
    "ai-agent": "编程开发",
    "knowledge-management": "办公效率",
    "business-ops": "商业运营",
    "education": "教育科研",
    "professional": "其他",
    "it-ops-security": "安全运维",
    "life-service": "生活服务",
}


def _clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _has_chinese(value):
    return bool(re.search(r"[\u3400-\u9fff]", str(value or "")))


def _field(category, title="", description=""):
    """A browsing facet, not a claim about a source's own taxonomy."""
    checks = [
        ("安全运维", r"安全|运维|security|devops|testing|测试|审计|vuln|cyber"),
        ("电商跨境", r"电商|跨境|amazon|shopify|e.commerce"),
        ("教育科研", r"教育|学习|教学|研究|科研|research|education|science"),
        ("设计创意", r"设计|创意|图像|图片|视频|多媒体|design|ui/ux|frontend|image|video"),
        ("内容创作", r"内容|写作|文案|媒体|创作|writing|content|copywriting"),
        ("营销增长", r"营销|增长|广告|seo|marketing|growth"),
        ("商业运营", r"商业|企业|运营|财务|金融|business|finance|sales"),
        ("办公效率", r"办公|效率|生产力|文档|表格|ppt|notion|office|productivity"),
        ("数据分析", r"数据|分析|数据库|data|analytics|database"),
        ("模型平台", r"模型|大模型|model|llm|ai平台"),
        ("编程开发", r"开发|编程|代码|智能体|代理|agent|software|code|api|github|mcp|openclaw|助手框架"),
        ("生活服务", r"生活|旅行|健康|lifestyle|travel"),
    ]
    # A source's explicit category is stronger evidence than marketing copy.
    # The title is next; free-text descriptions are used only as a fallback.
    for fragment in (category, title, description):
        s = _clean(fragment).lower()
        for field, pattern in checks:
            if re.search(pattern, s):
                return field
    return "其他"


def _result(items, categories, coverage):
    return {"items": items, "categories": categories, "coverage": coverage}


def _skillhub(fetch_html):
    api = "https://api.skillhub.cn"
    category_doc = json.loads(fetch_html(api + "/api/v1/categories"))
    native_categories = [c for c in category_doc.get("items", []) if c.get("key") and c.get("active", True)]
    category_names = {c["key"]: _clean(c.get("name")) for c in native_categories}
    categories = [
        {
            "nameZh": _clean(c.get("name")) or c["key"],
            "url": "https://skillhub.cn/skills?category=" + quote(c["key"]) + "&sortBy=score",
        }
        for c in native_categories
    ]
    # One full score page plus a small page for every native field keeps the
    # index broad while respecting the public API's 100-row page limit.
    queries = [api + "/api/skills?sortBy=score&order=desc&page=1&pageSize=100"]
    queries += [
        api + "/api/skills?category=" + quote(c["key"]) + "&sortBy=score&order=desc&page=1&pageSize=30"
        for c in native_categories
    ]
    seen = set()
    items = []
    errors = 0
    for index, query in enumerate(queries):
        try:
            body = json.loads(fetch_html(query))
            if body.get("code") != 0:
                raise ValueError("SkillHub API returned nonzero code")
            rows = body.get("data", {}).get("skills", [])
        except Exception:
            if index == 0:
                raise
            errors += 1
            continue
        for row in rows:
            slug = _clean(row.get("slug"))
            namespace = row.get("namespace") or {}
            handle = _clean(namespace.get("handle"))
            public_slug = _clean(namespace.get("publicSlug"))
            if handle and public_slug:
                detail = "https://skillhub.cn/skills/" + quote(handle) + "/" + quote(public_slug)
            elif slug:
                detail = "https://skillhub.cn/skills/" + quote(slug)
            else:
                continue
            if detail in seen:
                continue
            seen.add(detail)
            category_key = _clean(row.get("category"))
            category_zh = category_names.get(category_key, category_key or "未分类")
            sub = next((x.get("name") for x in (row.get("subCategories") or []) if x.get("name")), None)
            original = _clean(row.get("description"))
            chinese = _clean(row.get("description_zh"))
            items.append(
                {
                    "title": _clean(row.get("name")) or slug,
                    "descriptionOriginal": original,
                    "descriptionZh": chinese if _has_chinese(chinese) else "",
                    "type": "skill",
                    "url": detail,
                    "sourceUrl": detail,
                    "sourceCategoryOriginal": category_key or "未分类",
                    "sourceCategoryZh": category_zh,
                    "field": _SKILLHUB_FIELDS.get(category_key, _field(category_zh)),
                    "subcategory": _clean(sub) or category_zh,
                    "sourceRank": len(items) + 1,
                }
            )
    suffix = f"；{errors} 个分类请求失败" if errors else ""
    return _result(items[:500], categories, f"官方公开 API：综合评分前 100，加每个一级分类前 30；去重后 {len(items[:500])} 条。评分是源站排序，不代表独立质量验证{suffix}。")


def _agent_skills(fetch_html):
    base = "https://agent-skills.cc"
    soup = BeautifulSoup(fetch_html(base + "/zh"), "html.parser")
    categories = []
    for a in soup.select('a[href^="/zh/claude-skills/"]'):
        href = a.get("href", "")
        if href.rsplit("/", 1)[-1] in {"top", "new", "hot"}:
            continue
        name = _clean(a.get_text(" ", strip=True))
        if name and not any(x["url"] == urljoin(base, href) for x in categories):
            categories.append({"nameZh": name, "url": urljoin(base, href)})
    items = []
    seen = set()
    for a in soup.select('a[href^="/zh/skills/"]'):
        href = a.get("href", "")
        if href in seen:
            continue
        heading = a.select_one("h3")
        summary = a.select_one("p.line-clamp-3")
        if not heading or not summary:
            continue
        seen.add(href)
        title = _clean(heading.get_text(" ", strip=True))
        description = _clean(summary.get_text(" ", strip=True))
        detail = urljoin(base, href)
        section = "热门 Skills" if len(items) < 12 else "最新 Skills"
        field = _field("", title, description)
        items.append(
            {
                "title": title,
                "descriptionOriginal": description,
                "descriptionZh": description if _has_chinese(description) else "",
                "type": "skill",
                "url": detail,
                "sourceUrl": detail,
                "sourceCategoryOriginal": section,
                "sourceCategoryZh": section,
                "field": field,
                "subcategory": "精选技能" if section == "热门 Skills" else "新收录技能",
                "sourceRank": len(items) + 1,
            }
        )
        if len(items) >= 24:
            break
    return _result(items, categories, f"只索引中文首页直接展示的 {len(items)} 条热门/最新技能及 {len(categories)} 个原站分类入口；目录搜索和 /api/* 受 robots 限制。")


def _ligen(fetch_html):
    base = "https://skill.ligen.cn/"
    home = BeautifulSoup(fetch_html(base), "html.parser")
    document = json.loads(fetch_html(base + "skills.json"))
    rows = document.get("skills", [])
    data_time = _clean((document.get("meta") or {}).get("lastUpdated"))[:10]
    categories = []
    for button in home.select("button.category-tab[data-category]"):
        name = re.sub(r"^[^\w\u3400-\u9fff]+", "", _clean(button.get_text(" ", strip=True)))
        if name and name != "全部":
            categories.append({"nameZh": name, "url": base + "#skillsGrid"})
    counts = Counter()
    items = []
    seen = set()
    for row in rows:
        target = _clean(row.get("url") or row.get("docUrl"))
        if not target.startswith(("https://", "http://")) or target in seen:
            continue
        raw_category = _clean(row.get("category")) or "未分类"
        category_zh = _clean(row.get("categoryCn") or row.get("categoryName")) or raw_category
        title = _clean(row.get("nameCn") or row.get("name"))
        original = _clean(row.get("description"))
        chinese = _clean(row.get("descriptionCn"))
        field = _field(category_zh, title, original)
        if counts[field] >= 40 or len(items) >= 480:
            continue
        seen.add(target)
        counts[field] += 1
        items.append(
            {
                "title": title,
                "descriptionOriginal": original,
                "descriptionZh": chinese if _has_chinese(chinese) else "",
                "type": "skill",
                "url": target,
                "sourceUrl": base,
                "sourceCategoryOriginal": raw_category,
                "sourceCategoryZh": category_zh,
                "field": field,
                "subcategory": category_zh,
                "sourceRank": len(items) + 1,
            }
        )
    return _result(items, categories, f"公开 skills.json 实有 {len(rows)} 条，按领域各取原文件顺序前 40、总计 {len(items)} 条；数据文件标注更新 {data_time or '未知'}，其 meta 总量和首页静态计数均与实际数组不一致；原站分类按钮没有独立链接。")


def _skill_cn(fetch_html):
    base = "https://www.skill-cn.com/"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    # Next.js sends a small featured list as an escaped JSON string in its
    # public page. Parse only its documented-looking scalar fields; fall back
    # to the page's real item links for all other records.
    metadata = {}
    decoder = json.JSONDecoder()
    for script in soup.select("script"):
        code = script.string or script.get_text()
        prefix = "self.__next_f.push("
        if not code.startswith(prefix):
            continue
        try:
            payload = json.loads(code[len(prefix) : -1])[1]
        except (ValueError, IndexError, TypeError):
            continue
        if not isinstance(payload, str):
            continue
        for match in re.finditer(r'\{"id":\d+,"name":', payload):
            try:
                row, _ = decoder.raw_decode(payload[match.start() :])
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("id") and row.get("source_url"):
                metadata[int(row["id"])] = row
    items = []
    seen = set()
    for a in soup.select('a[href^="/skill/"]'):
        path = a.get("href", "")
        match = re.fullmatch(r"/skill/(\d+)", path)
        if not match or path in seen:
            continue
        seen.add(path)
        row = metadata.get(int(match.group(1)), {})
        title = _clean(row.get("name")) or _clean(a.get_text(" ", strip=True))
        description = _clean(row.get("description"))
        category = _clean(row.get("tag")) or "未标注"
        detail = urljoin(base, path)
        target = _clean(row.get("source_url"))
        items.append(
            {
                "title": title,
                "descriptionOriginal": description,
                "descriptionZh": description if _has_chinese(description) else "",
                "type": "skill",
                "url": target if target.startswith(("https://", "http://")) else detail,
                "sourceUrl": detail,
                "sourceCategoryOriginal": category,
                "sourceCategoryZh": category,
                "field": _field(category, title, description) if row else "其他",
                "subcategory": category,
                "sourceRank": len(items) + 1,
            }
        )
    return _result(items, [], f"首页可验证 {len(items)} 个 Skill 详情链接，其中 {len(metadata)} 个首页公开完整元数据；其余仅有名称/链接，未推测简介或分类。站点 robots 禁止 /api/。")


def _skill36kr(fetch_html):
    base = "https://www.skill36kr.com"
    tasks = json.loads(fetch_html(base + "/api/skills/task-categories"))
    if not isinstance(tasks, list):
        raise ValueError("Skill36kr task categories response is invalid")
    categories = [
        {"nameZh": _clean(t.get("category")), "url": base + "/?task=" + quote(_clean(t.get("category")))}
        for t in tasks
        if t.get("category")
    ]
    items = []
    seen = set()
    errors = 0
    for task in tasks:
        name = _clean(task.get("category"))
        if not name:
            continue
        query = base + "/api/skills?page=1&page_size=50&task=" + quote(name)
        try:
            payload = json.loads(fetch_html(query))
            rows = payload.get("items", [])
        except Exception:
            errors += 1
            continue
        for row in rows:
            slug = _clean(row.get("slug"))
            if not slug or slug in seen:
                continue
            seen.add(slug)
            detail = base + "/detail.html?slug=" + quote(slug)
            target = _clean(row.get("github_url"))
            description = _clean(row.get("description"))
            task_category = _clean(row.get("task_category")) or name
            items.append(
                {
                    "title": _clean(row.get("name")) or slug,
                    "descriptionOriginal": description,
                    "descriptionZh": description if _has_chinese(description) else "",
                    "type": "skill",
                    "url": target if target.startswith(("https://", "http://")) else detail,
                    "sourceUrl": detail,
                    "sourceCategoryOriginal": _clean(row.get("category")) or task_category,
                    "sourceCategoryZh": task_category,
                    "field": _field(task_category),
                    "subcategory": task_category,
                    "sourceRank": len(items) + 1,
                }
            )
    if not items and errors:
        raise ValueError("Skill36kr task lists are unavailable")
    suffix = f"；{errors} 个分类请求失败" if errors else ""
    return _result(items[:500], categories, f"公开任务分类 API：每类按源站默认顺序前 50，去重后 {len(items[:500])} 条；并非站内全部技能{suffix}。")


def _ai_bot(fetch_html):
    base = "https://ai-bot.cn/"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    categories = []
    seen_cats = set()
    for a in soup.select('a[href^="#term-"]'):
        href = a.get("href", "")
        name = _clean(a.get_text(" ", strip=True))
        if href not in seen_cats and name:
            seen_cats.add(href)
            categories.append({"nameZh": name, "url": base + href})
    items = []
    seen = set()
    for a in soup.select('a.card[href*="/sites/"]'):
        detail = _clean(a.get("href"))
        if detail in seen:
            continue
        title_node = a.select_one("strong")
        desc_node = a.select_one("p")
        title = _clean(title_node.get_text(" ", strip=True)) if title_node else ""
        description = _clean(desc_node.get_text(" ", strip=True)) if desc_node else ""
        if not title or not detail.startswith(base):
            continue
        seen.add(detail)
        items.append(
            {
                "title": title,
                "descriptionOriginal": description,
                "descriptionZh": description if _has_chinese(description) else "",
                "type": "tool",
                "url": detail,
                "sourceUrl": detail,
                "sourceCategoryOriginal": "首页展示",
                "sourceCategoryZh": "首页展示",
                "field": _field("", title, description),
                "subcategory": "AI 工具",
                "sourceRank": len(items) + 1,
            }
        )
        if len(items) >= 40:
            break
    return _result(items, categories, f"只取首页公开的前 {len(items)} 个工具卡和 {len(categories)} 个分类锚点；按 robots 限制，不抓搜索页或全站详情。")


_COLLECTORS = {
    "skillhub": _skillhub,
    "agent_skills": _agent_skills,
    "ligen": _ligen,
    "skill_cn": _skill_cn,
    "skill36kr": _skill36kr,
    "ai_bot": _ai_bot,
}


def collect_source(source_id, fetch_html):
    """Return ``{items, categories, coverage}`` for one known directory."""
    try:
        collector = _COLLECTORS[source_id]
    except KeyError as exc:
        raise ValueError(f"Unsupported directory source: {source_id}") from exc
    return collector(fetch_html)
