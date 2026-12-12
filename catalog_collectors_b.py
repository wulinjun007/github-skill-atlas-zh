"""Read-only collectors for seven user-supplied Skill and AI-tool directories.

Each collector uses only public listing HTML (or the public README for carrot).
The local app owns caching and request pacing; this module never follows a tool's
outbound link or runs instructions found in a Skill.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from html import unescape
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo
import re

from bs4 import BeautifulSoup


SOURCES = [
    {"id": "skillsmp", "name": "SkillsMP", "url": "https://skillsmp.com/skills", "kind": "skills"},
    {"id": "amz123", "name": "AMZ123 AI 工具箱", "url": "https://www.amz123.com/ai", "kind": "directory"},
    {"id": "carrot", "name": "Carrot AI 工具清单", "url": "https://github.com/xx025/carrot", "kind": "repository"},
    {"id": "aigc", "name": "AIGC 工具导航", "url": "https://www.aigc.cn/", "kind": "directory"},
    {"id": "feizhuke", "name": "非猪 AI 导航", "url": "https://feizhuke.com/", "kind": "directory"},
    {"id": "uied", "name": "UIED AI 工具导航", "url": "https://hao.uied.cn/", "kind": "directory"},
    {"id": "uisdc", "name": "优设 AI 导航", "url": "https://hao.uisdc.com/ai/", "kind": "directory"},
]

MAX_ITEMS = 500
SOURCE_BY_ID = {source["id"]: source for source in SOURCES}


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", unescape(value or "")).strip()


def _url(value: str | None, base: str) -> str:
    if not value:
        return ""
    out = urljoin(base, value.strip())
    return out if urlsplit(out).scheme in {"http", "https"} else ""


def _has_chinese(value: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", value))


def _field(category: str, fallback: str = "其他") -> str:
    """Heuristic crosswalk. Keep the source's original category separately."""
    c = category.lower()
    checks = (
        (("跨境", "电商", "e-commerce", "ecommerce", "amazon"), "电商跨境"),
        (("安全", "检测", "运维", "security", "testing", "devops", "debug"), "安全运维"),
        (("营销", "销售", "流量", "广告", "marketing", "sales"), "营销增长"),
        (("编程", "代码", "开发", "frontend", "backend", "development", "coding", "cli", "框架", "github"), "编程开发"),
        (("数据", "分析", "database", "data analysis"), "数据分析"),
        (("模型", "算力", "api", "llm", "machine learning", "data-ai", "智能体", "agent"), "模型平台"),
        (("设计", "图像", "绘画", "图片", "3d", "视觉", "design", "image"), "设计创意"),
        (("视频", "音频", "音乐", "写作", "小说", "提示词", "内容", "media", "content", "创作"), "内容创作"),
        (("办公", "效率", "翻译", "搜索", "阅读", "知识库", "productivity", "automation"), "办公效率"),
        (("教育", "学习", "学术", "科研", "论文", "research", "education"), "教育科研"),
        (("商业", "企业", "财务", "项目管理", "business", "finance"), "商业运营"),
        (("生活", "健康", "娱乐", "lifestyle", "health"), "生活服务"),
    )
    for needles, result in checks:
        if any(needle in c for needle in needles):
            return result
    return fallback


def _item(title: str, description: str, item_type: str, url: str, source_url: str,
          category: str, category_zh: str, rank: int, field: str | None = None,
          subcategory: str | None = None) -> dict:
    title, description = _clean(title), _clean(description)
    item = {
        "title": title,
        "descriptionOriginal": description,
        "type": item_type,
        "url": url,
        "sourceUrl": source_url,
        "sourceCategoryOriginal": category,
        "sourceCategoryZh": category_zh,
        "field": field or _field(category_zh),
        "subcategory": subcategory or category_zh,
        "sourceRank": rank,
    }
    if _has_chinese(description):
        item["descriptionZh"] = description
    return item


def _balanced(groups: dict[str, list[dict]], cap: int = MAX_ITEMS) -> list[dict]:
    """Take the first entries of every native category before deeper entries."""
    output: list[dict] = []
    keys = list(groups)
    offset = 0
    while len(output) < cap:
        added = False
        for key in keys:
            values = groups[key]
            if offset < len(values):
                output.append(values[offset])
                added = True
                if len(output) >= cap:
                    break
        if not added:
            break
        offset += 1
    return output


def _coverage(scope: str, available: int, collected: int, categories: int,
              note: str = "", failures: list[str] | None = None) -> dict:
    return {
        "scope": scope,
        "availableOnReadPages": available,
        "collected": collected,
        "maxItems": MAX_ITEMS,
        "categoryCount": categories,
        "fetchedAt": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "note": note,
        "failures": failures or [],
    }


_SKILLSMP_CATEGORIES = (
    ("design", "设计", "设计创意"),
    ("content-creation", "内容创作", "内容创作"),
    ("sales-marketing", "销售与营销", "营销增长"),
    ("ecommerce", "电商", "电商跨境"),
    ("development", "开发", "编程开发"),
    ("data-ai", "数据与 AI", "模型平台"),
    ("security", "安全", "安全运维"),
    ("productivity-tools", "效率工具", "办公效率"),
)


def _collect_skillsmp(fetch_html) -> dict:
    base = "https://skillsmp.com"
    page = BeautifulSoup(fetch_html(base + "/skills"), "html.parser")
    groups: dict[str, list[dict]] = defaultdict(list)
    categories = [{"nameZh": "热门精选", "url": base + "/skills"}]
    failures: list[str] = []
    pages = [("Popular picks", "热门精选", "其他", base + "/skills", page)]
    for slug, name_zh, field in _SKILLSMP_CATEGORIES:
        category_url = base + "/categories/" + slug
        categories.append({"nameZh": name_zh, "url": category_url})
        try:
            pages.append((slug, name_zh, field, category_url,
                          BeautifulSoup(fetch_html(category_url), "html.parser")))
        except Exception as exc:
            failures.append(f"{slug}: {type(exc).__name__}")

    available = 0
    for original, name_zh, field, source_url, soup in pages:
        seen: set[str] = set()
        for anchor in soup.select('a[href^="/creators/"]'):
            detail_url = _url(anchor.get("href"), base)
            title_node = anchor.select_one("bdi[title]")
            if not detail_url or not title_node or detail_url in seen:
                continue
            title = _clean(title_node.get("title") or title_node.get_text(" ", strip=True))
            if not title:
                continue
            description_node = anchor.select_one(".line-clamp-3")
            description = _clean(description_node.get_text(" ", strip=True)) if description_node else ""
            rank = len(groups[original]) + 1
            groups[original].append(_item(title, description, "Skill", detail_url,
                                          detail_url, original, name_zh, rank,
                                          field=field, subcategory=name_zh))
            seen.add(detail_url)
            available += 1
    items = _balanced(groups)
    return {
        "items": items,
        "categories": categories,
        "coverage": _coverage("热门精选和 8 个已验证领域首页，非 SkillsMP 全库", available,
                              len(items), len(categories),
                              "页面顺序由原站决定；GitHub 星数属于仓库，不代表单个 Skill 质量。API 仅支持关键词检索且有匿名配额。",
                              failures),
    }


def _collect_amz123(fetch_html) -> dict:
    base = "https://www.amz123.com/ai"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    groups: dict[str, list[dict]] = defaultdict(list)
    for wrapper in soup.select(".amz-tab-wrapper"):
        tab = wrapper.select_one(".amz-tab-item")
        category = _clean(tab.get_text(" ", strip=True)) if tab else ""
        if not category:
            continue
        for row in wrapper.select(".amz-item"):
            anchor = row.select_one("a.amz-item-2[href]") or row.select_one("a[href]")
            title_node = row.select_one(".amz-item-title")
            if not anchor or not title_node:
                continue
            url = _url(anchor.get("href"), base)
            title = _clean(title_node.get_text(" ", strip=True))
            if not url or not title:
                continue
            description_node = row.select_one(".amz-item-intro")
            description = _clean((description_node.get("title") or description_node.get_text(" ", strip=True)) if description_node else "")
            item_type = "模型" if category == "训练模型" else "AI工具"
            groups[category].append(_item(title, description, item_type, url, base,
                                          category, category, len(groups[category]) + 1))
    available = sum(map(len, groups.values()))
    items = _balanced(groups)
    return {
        "items": items,
        "categories": [{"nameZh": "AI 工具箱（页内分类）", "url": base}],
        "coverage": _coverage("AI 工具箱首页的 16 个可见页内大类", available, len(items),
                              len(groups), "原站分类为 JavaScript 页内标签，没有独立分类 URL；均衡取各类前排条目，上限 500。"),
    }


_CARROT_RAW = "https://raw.githubusercontent.com/xx025/carrot/main/README.md"
_CARROT_PAGE = "https://github.com/xx025/carrot"


def _collect_carrot(fetch_html) -> dict:
    markdown = fetch_html(_CARROT_RAW)
    if "<tr>" not in markdown:
        raise ValueError("Carrot README is not a recognizable table listing")
    # The repository changed its table layout from Markdown headings with four
    # cells to HTML h2 headings with three cells. Support both published forms.
    if re.search(r"(?m)^<h2>", markdown):
        sections = re.split(r"(?m)^<h2>(.+?)</h2>\s*$", markdown)
        new_layout = True
    else:
        sections = re.split(r"(?m)^##\s+(.+?)\s*$", markdown)
        new_layout = False
    groups: dict[str, list[dict]] = defaultdict(list)
    categories: list[dict] = []
    for index in range(1, len(sections), 2):
        category = _clean(BeautifulSoup(sections[index], "html.parser").get_text(" ", strip=True))
        category = re.sub(r"\s*\(\d+\)\s*$", "", category).strip()
        section = sections[index + 1] if index + 1 < len(sections) else ""
        if not category or category == "分类导航":
            continue
        category_url = _CARROT_PAGE + (f"#category-{len(categories) + 1}" if new_layout else "")
        categories.append({"nameZh": category, "url": category_url})
        soup = BeautifulSoup(section, "html.parser")
        for row in soup.select("tr"):
            cols = row.find_all("td", recursive=False)
            if len(cols) < 3:
                continue
            anchor = cols[1].select_one("a[href]") if new_layout else cols[2].select_one("a[href]")
            if not anchor:
                continue
            title = _clean(anchor.get_text(" ", strip=True))
            url = _url(anchor.get("href"), _CARROT_PAGE)
            if not title or not url:
                continue
            description = _clean(cols[2 if new_layout else 3].get_text(" ", strip=True))
            rank_text = _clean(cols[0].get_text(" ", strip=True)) if not new_layout else ""
            rank = int(rank_text) if rank_text.isdigit() else len(groups[category]) + 1
            groups[category].append(_item(title, description, "AI工具", url, _CARROT_PAGE,
                                          category, category, rank))
    items = _balanced(groups)
    available = sum(map(len, groups.values()))
    if not items:
        raise ValueError("Carrot README no longer contains readable tool rows")
    return {
        "items": items,
        "categories": categories,
        "coverage": _coverage("GitHub 仓库 main 分支 README 表格的 12 个原生分组", available,
                              len(items), len(categories),
                              "README 是人工维护清单；站点价格、可用性和免费标记均未逐一验证。"),
    }


def _collect_aigc(fetch_html) -> dict:
    base = "https://www.aigc.cn/"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    current = "首页推荐"
    group_urls: dict[str, str] = {}
    groups: dict[str, list[dict]] = defaultdict(list)
    for node in soup.select('h4, a[href*="/favorites/"], .url-card'):
        if node.name == "h4":
            current = _clean(node.get_text(" ", strip=True)) or current
        elif node.name == "a":
            href = _url(node.get("href"), base)
            if href and "更多AI工具" in node.get_text(" ", strip=True):
                group_urls[current] = href
        elif "url-card" in (node.get("class") or []):
            anchor = node.select_one("a.card[href]")
            title_node = node.select_one(".url-info strong")
            if not anchor or not title_node:
                continue
            url = _url(anchor.get("href"), base)
            title = _clean(title_node.get_text(" ", strip=True))
            if not url or not title:
                continue
            description_node = node.select_one(".url-info p")
            description = _clean(description_node.get_text(" ", strip=True)) if description_node else ""
            groups[current].append(_item(title, description, "AI工具", url, base,
                                         current, current, len(groups[current]) + 1))
    categories = [{"nameZh": category, "url": group_urls.get(category, base)}
                  for category in groups]
    for item in [x for values in groups.values() for x in values]:
        item["sourceUrl"] = group_urls.get(item["sourceCategoryOriginal"], base)
    available = sum(map(len, groups.values()))
    items = _balanced(groups)
    return {
        "items": items,
        "categories": categories,
        "coverage": _coverage("首页静态可见的 AI 工具卡及原站更多工具分类入口", available,
                              len(items), len(categories),
                              "部分条目经目录方的外跳/推广域名；保留页面原始 URL 和分类，不推断产品官网。"),
    }


def _collect_feizhuke(fetch_html) -> dict:
    base = "https://feizhuke.com/"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    current_main, current_sub, current_url = "AI热门工具", "AI热门工具", base
    groups: dict[str, list[dict]] = defaultdict(list)
    categories: list[dict] = []
    seen_categories: set[tuple[str, str]] = set()
    for node in soup.select('h4.tab-title, article.posts-item.sites-item'):
        if node.name == "h4":
            current_main = _clean(node.get_text(" ", strip=True)) or current_main
            header = node.parent
            active = header.select_one("li.tab-item.active")
            current_sub = _clean(active.get_text(" ", strip=True)) if active else current_main
            link = (active.get("data-more-link") if active else None)
            if not link:
                more = header.select_one("a.btn-more[href]")
                link = more.get("href") if more else None
            current_url = _url(link, base) or base
            key = (current_sub, current_url)
            if key not in seen_categories:
                categories.append({"nameZh": current_sub, "url": current_url})
                seen_categories.add(key)
            for tab in header.select("li.tab-item[data-more-link]"):
                name = _clean(tab.get_text(" ", strip=True))
                url = _url(tab.get("data-more-link"), base)
                if name and url and (name, url) not in seen_categories:
                    categories.append({"nameZh": name, "url": url})
                    seen_categories.add((name, url))
        else:
            anchor = node.select_one("a.sites-body[href]")
            title_node = node.select_one("h3.item-title")
            if not anchor or not title_node:
                continue
            detail_url = _url(anchor.get("href"), base)
            title = _clean(title_node.get_text(" ", strip=True))
            if not detail_url or not title:
                continue
            description_node = node.select_one(".item-body .text-muted")
            description = _clean(description_node.get_text(" ", strip=True)) if description_node else ""
            category = current_main if current_sub == current_main else f"{current_main} / {current_sub}"
            groups[category].append(_item(title, description, "AI工具", detail_url,
                                          detail_url, category, category,
                                          len(groups[category]) + 1,
                                          field=_field(current_sub, _field(current_main)),
                                          subcategory=current_sub))
    available = sum(map(len, groups.values()))
    items = _balanced(groups)
    return {
        "items": items,
        "categories": categories,
        "coverage": _coverage("首页已渲染的工具卡；原站标签页的未加载内容不计入", available,
                              len(items), len(categories),
                              "条目 URL 是原站详情页。未调用 robots.txt 禁止的 /go/、搜索或分页路径，因此未解析部分产品官网。"),
    }


def _collect_uied(fetch_html) -> dict:
    base = "https://hao.uied.cn/"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    categories: list[dict] = []
    seen_categories: set[str] = set()
    for anchor in soup.select('a[href*="/category/"]'):
        href = _url(anchor.get("href"), base)
        name = _clean(anchor.get_text(" ", strip=True))
        name = re.sub(r"\s*[-|]\s*UIED AI工具导航\s*$", "", name).strip()
        name = re.sub(r"\s*分类\s*$", "", name).strip()
        if href and name and href not in seen_categories:
            categories.append({"nameZh": name, "url": href})
            seen_categories.add(href)
    items: list[dict] = []
    seen_items: set[str] = set()
    for anchor in soup.select('a[href*="/website/"]'):
        href = _url(anchor.get("href"), base)
        title = _clean(anchor.get_text(" ", strip=True))
        title = re.sub(r"\s*[-|]\s*UIED AI工具导航\s*$", "", title).strip()
        if not href or not title or href in seen_items:
            continue
        seen_items.add(href)
        items.append(_item(title, "", "AI工具", href, href, "相关内容", "相关内容",
                           len(items) + 1, field=_field(title)))
        if len(items) >= MAX_ITEMS:
            break
    return {
        "items": items,
        "categories": categories,
        "coverage": _coverage("JavaScript 首页中的 SEO 预渲染链接，不含客户端动态加载列表", len(seen_items),
                              len(items), len(categories),
                              "预渲染链接只有标题和详情 URL；简介及所属分类未在首页提供，因此留空并标为“相关内容”。"),
    }


def _collect_uisdc(fetch_html) -> dict:
    base = "https://hao.uisdc.com/ai/"
    soup = BeautifulSoup(fetch_html(base), "html.parser")
    current, current_url = "热门推荐", base
    groups: dict[str, list[dict]] = defaultdict(list)
    categories: list[dict] = []
    seen_categories: set[str] = set()
    for node in soup.select('h2[id], .part-item-website a.f-box[href]'):
        if node.name == "h2":
            current = _clean(node.get_text(" ", strip=True)) or current
            current_url = base + "#" + node.get("id", "") if node.get("id") else base
            if current_url not in seen_categories:
                categories.append({"nameZh": current, "url": current_url})
                seen_categories.add(current_url)
        else:
            title_node = node.select_one("h3.item-title strong.title") or node.select_one("h3.item-title")
            if not title_node:
                continue
            title = _clean(title_node.get_text(" ", strip=True))
            url = _url(node.get("href"), base)
            if not title or not url:
                continue
            description_node = node.select_one(".item-desc")
            description = _clean(description_node.get_text(" ", strip=True)) if description_node else ""
            groups[current].append(_item(title, description, "AI工具", url, current_url,
                                         current, current, len(groups[current]) + 1))
    available = sum(map(len, groups.values()))
    items = _balanced(groups)
    return {
        "items": items,
        "categories": categories,
        "coverage": _coverage("AI 导航页已渲染的工具卡和 h2 原生分类锚点", available,
                              len(items), len(categories),
                              "原站所称更新频率及推广文案未独立验证；条目链接与原站页面一致。"),
    }


_COLLECTORS = {
    "skillsmp": _collect_skillsmp,
    "amz123": _collect_amz123,
    "carrot": _collect_carrot,
    "aigc": _collect_aigc,
    "feizhuke": _collect_feizhuke,
    "uied": _collect_uied,
    "uisdc": _collect_uisdc,
}


def collect_source(source_id: str, fetch_html) -> dict:
    """Collect one source with a caller-supplied, paced HTML/text fetcher."""
    try:
        collector = _COLLECTORS[source_id]
    except KeyError as exc:
        raise ValueError(f"Unknown directory source: {source_id}") from exc
    return collector(fetch_html)
