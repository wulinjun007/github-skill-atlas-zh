#!/usr/bin/env python3
"""Local, source-attributed index of user-selected Skill and AI directories.

Source-specific parsers live in catalog_collectors_a/b.py. A failed refresh never
replaces the last successful snapshot, and the index never invents entries.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from http.client import RemoteDisconnected
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

import catalog_collectors_a
import catalog_collectors_b
import catalog_collectors_global
import catalog_collectors_github


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SOURCE_SNAPSHOTS = DATA / "catalog_sources"
META = DATA / "catalog_meta.json"
MAX_BYTES = 9_000_000
REFRESH_SECONDS = 6 * 60 * 60
MANUAL_COOLDOWN_SECONDS = 2 * 60
FIELDS = {
    "编程开发", "设计创意", "内容创作", "营销增长", "商业运营", "电商跨境",
    "办公效率", "数据分析", "教育科研", "安全运维", "生活服务", "模型平台", "其他",
}


def looks_chinese(value: str) -> bool:
    """Do not mistake a lone Han brand character inside English for a translation."""
    han = len(re.findall(r"[\u3400-\u9fff]", value or ""))
    latin = len(re.findall(r"[A-Za-z]", value or ""))
    return han >= 2 and han / max(1, han + latin) >= 0.15
MODULES = (catalog_collectors_a, catalog_collectors_b, catalog_collectors_global, catalog_collectors_github)
SOURCES = [dict(source) for module in MODULES for source in module.SOURCES]
SOURCE_BY_ID = {source["id"]: source for source in SOURCES}
if len(SOURCE_BY_ID) != len(SOURCES):
    raise ValueError("目录来源 ID 重复")

ALLOWED_HOSTS = {
    "skillhub.cn", "api.skillhub.cn", "agent-skills.cc", "skill.ligen.cn",
    "skill-cn.com", "skill36kr.com", "ai-bot.cn", "skillsmp.com",
    "amz123.com", "github.com", "raw.githubusercontent.com", "aigc.cn",
    "feizhuke.com", "hao.uied.cn", "hao.uisdc.com",
    "api.github.com",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def age_seconds(timestamp: str | None) -> float:
    try:
        then = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - then).total_seconds())
    except (ValueError, TypeError):
        return float("inf")


def read_json(path: Path) -> dict:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def allowed_url(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    bare = host[4:] if host.startswith("www.") else host
    return parts.scheme == "https" and not parts.username and not parts.password and (host in ALLOWED_HOSTS or bare in ALLOWED_HOSTS)


def fetch_html(url: str) -> str:
    """Fetch only selected public source hosts, with an HTTP/1.1 fallback."""
    if not allowed_url(url):
        raise ValueError(f"不允许抓取该地址：{url[:150]}")
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/127.0 Safari/537.36",
        "Accept": "text/html,application/json,text/plain;q=0.9",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
        "Cache-Control": "no-cache",
    })
    try:
        with urlopen(request, timeout=24) as response:
            if not allowed_url(response.url):
                raise ValueError("来源重定向到了未授权站点")
            payload = response.read(MAX_BYTES + 1)
            charset = response.headers.get_content_charset() or "utf-8"
    except HTTPError:
        raise
    except (RemoteDisconnected, URLError, TimeoutError, ConnectionError, OSError):
        try:
            result = subprocess.run(
                ["curl", "--http1.1", "--silent", "--show-error", "--fail", "--location",
                 "--compressed", "--max-time", "35", "--max-filesize", str(MAX_BYTES),
                 "--user-agent", "Mozilla/5.0 GitHubTrendingZH/1.0", url],
                capture_output=True, timeout=40, check=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr.decode("utf-8", errors="replace").strip().splitlines()
            message = detail[-1][:100] if detail else f"curl 退出码 {exc.returncode}"
            raise OSError(f"备用网络请求失败：{message}") from exc
        payload = result.stdout
        charset = "utf-8"
    if len(payload) > MAX_BYTES:
        raise ValueError(f"来源页面超过 {MAX_BYTES // 1_000_000} MB 读取限制")
    return payload.decode(charset, errors="replace")


def clean_url(raw: object) -> str:
    try:
        value = str(raw or "").strip()
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            return ""
        if parts.hostname in {"localhost", "127.0.0.1", "0.0.0.0"}:
            return ""
        try:
            if not ipaddress.ip_address(parts.hostname).is_global:
                return ""
        except ValueError:
            pass
        query = urlencode([(key, val) for key, val in parse_qsl(parts.query) if not key.lower().startswith("utm_")])
        path = parts.path.rstrip("/") or "/"
        return urlunsplit((parts.scheme, parts.netloc.lower(), path, query, ""))
    except ValueError:
        return ""


def source_snapshot_path(source_id: str) -> Path:
    return SOURCE_SNAPSHOTS / (source_id + ".json")


def normalize_item(raw: dict, source: dict, fetched_at: str) -> dict | None:
    title = re.sub(r"\s+", " ", str(raw.get("title") or "")).strip()[:180]
    url = clean_url(raw.get("url"))
    source_url = clean_url(raw.get("sourceUrl")) or clean_url(source["url"])
    if not title or not url:
        return None
    field = str(raw.get("field") or "其他").strip()
    if field not in FIELDS:
        field = "其他"
    subcategory = re.sub(r"\s+", " ", str(raw.get("subcategory") or "未细分")).strip()[:45]
    original_category = re.sub(r"\s+", " ", str(raw.get("sourceCategoryOriginal") or "")).strip()[:100]
    category_zh = re.sub(r"\s+", " ", str(raw.get("sourceCategoryZh") or original_category)).strip()[:100]
    original = re.sub(r"\s+", " ", str(raw.get("descriptionOriginal") or "")).strip()[:1000]
    zh = re.sub(r"\s+", " ", str(raw.get("descriptionZh") or "")).strip()[:1000]
    if zh and not looks_chinese(zh):
        zh = ""
    if not zh and looks_chinese(original):
        zh = original
    raw_type = str(raw.get("type") or source.get("kind") or "资源").strip().casefold()
    item_type = {
        "skill": "技能", "skills": "技能", "技能": "技能",
        "tool": "AI工具", "tools": "AI工具", "ai工具": "AI工具",
        "model": "模型", "models": "模型", "模型": "模型",
    }.get(raw_type, str(raw.get("type") or "资源")[:30])
    claimed_basis = str(raw.get("classificationBasis") or "").strip()
    generic_categories = {"", "未标注", "未分类", "首页展示", "热门 Skills", "最新 Skills", "首页", "其他"}
    classification_basis = claimed_basis or ("原站分类映射" if original_category not in generic_categories else "规则推断")
    return {
        "title": title,
        "descriptionOriginal": original,
        "descriptionZh": zh,
        "type": item_type,
        "url": url,
        "taxonomyPaths": [{"field": field, "subcategory": subcategory}],
        "sources": [{
            "id": source["id"], "name": source["name"], "url": source_url,
            "categoryOriginal": original_category, "categoryZh": category_zh,
        }],
        "sourceRank": raw.get("sourceRank"),
        "fetchedAt": fetched_at,
        "classificationBasis": classification_basis,
        "translationStatus": str(raw.get("translationStatus") or "")[:30],
    }


def merge_items(snapshots: dict[str, dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for source in SOURCES:
        snapshot = snapshots.get(source["id"], {})
        for raw in snapshot.get("items", [])[:500]:
            item = normalize_item(raw, source, snapshot.get("fetchedAt", ""))
            if not item:
                continue
            canonical = item["url"].casefold() if urlsplit(item["url"]).hostname == "github.com" else item["url"]
            identity = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
            item["id"] = identity
            existing = merged.get(identity)
            if not existing:
                merged[identity] = item
                continue
            known_sources = {entry["id"] for entry in existing["sources"]}
            for entry in item["sources"]:
                if entry["id"] not in known_sources:
                    existing["sources"].append(entry)
            known_paths = {(entry["field"], entry["subcategory"]) for entry in existing["taxonomyPaths"]}
            for entry in item["taxonomyPaths"]:
                if (entry["field"], entry["subcategory"]) not in known_paths:
                    existing["taxonomyPaths"].append(entry)
            if not existing["descriptionZh"] and item["descriptionZh"]:
                existing["descriptionZh"] = item["descriptionZh"]
                existing["descriptionOriginal"] = item["descriptionOriginal"]
                existing["translationStatus"] = item["translationStatus"]
            if age_seconds(item["fetchedAt"]) < age_seconds(existing["fetchedAt"]):
                existing["fetchedAt"] = item["fetchedAt"]
    for item in merged.values():
        item["fields"] = list(dict.fromkeys(path["field"] for path in item["taxonomyPaths"]))
        item["subcategories"] = list(dict.fromkeys(path["subcategory"] for path in item["taxonomyPaths"]))
    return list(merged.values())


class CatalogManager:
    def __init__(self, translation_workbench=None) -> None:
        SOURCE_SNAPSHOTS.mkdir(parents=True, exist_ok=True)
        self.translation_workbench = translation_workbench
        self.lock = threading.RLock()
        self.refreshing = False
        self.active_sources: set[str] = set()
        self.errors: dict[str, str] = {}
        self.last_attempt_monotonic = 0.0
        self.meta = read_json(META)

    def _collect_one(self, source: dict) -> tuple[str, dict]:
        module = next(module for module in MODULES if source["id"] in {entry["id"] for entry in module.SOURCES})
        result = module.collect_source(source["id"], fetch_html)
        if not isinstance(result, dict) or not isinstance(result.get("items"), list) or not isinstance(result.get("categories"), list):
            raise ValueError("来源解析器返回的数据格式不正确")
        previous = read_json(source_snapshot_path(source["id"]))
        if not result["items"] and previous.get("items"):
            raise ValueError("本次解析为零条，已保留上次成功快照")
        raw_coverage = result.get("coverage")
        coverage = raw_coverage if isinstance(raw_coverage, dict) else str(raw_coverage or "当前可读取页面")[:500]
        snapshot = {
            "fetchedAt": utc_now(), "sourceUrl": source["url"],
            "coverage": coverage,
            "items": result["items"][:500], "categories": result["categories"][:200],
        }
        atomic_json(source_snapshot_path(source["id"]), snapshot)
        return source["id"], snapshot

    def _run_refresh(self) -> None:
        try:
            with ThreadPoolExecutor(max_workers=3, thread_name_prefix="catalog-source") as pool:
                futures = {pool.submit(self._collect_one, source): source["id"] for source in SOURCES}
                for future in as_completed(futures):
                    source_id = futures[future]
                    try:
                        future.result()
                        with self.lock:
                            self.errors.pop(source_id, None)
                    except Exception as exc:
                        with self.lock:
                            self.errors[source_id] = f"更新失败：{str(exc)[:180]}"
                    finally:
                        with self.lock:
                            self.active_sources.discard(source_id)
        finally:
            with self.lock:
                self.refreshing = False
                self.meta = {"lastAttemptAt": utc_now(), "errors": self.errors.copy()}
                atomic_json(META, self.meta)

    def ensure_refresh(self, force: bool = False) -> bool:
        with self.lock:
            if self.refreshing:
                return False
            last_attempt = self.meta.get("lastAttemptAt")
            if not force and age_seconds(last_attempt) < REFRESH_SECONDS:
                return False
            if force and time.monotonic() - self.last_attempt_monotonic < MANUAL_COOLDOWN_SECONDS:
                return False
            self.last_attempt_monotonic = time.monotonic()
            self.refreshing = True
            self.active_sources = set(SOURCE_BY_ID)
            threading.Thread(target=self._run_refresh, name="catalog-refresh", daemon=True).start()
            return True

    def response(self) -> dict:
        snapshots = {source["id"]: read_json(source_snapshot_path(source["id"])) for source in SOURCES}
        items = merge_items(snapshots)
        if self.translation_workbench:
            pending = [item["descriptionOriginal"] for item in items if not item["descriptionZh"] and item["descriptionOriginal"]]
            if pending:
                self.translation_workbench.ensure_translation("catalog", {"items": [{"description": text} for text in pending]})
            with self.translation_workbench.lock:
                for item in items:
                    if item["descriptionZh"] or not item["descriptionOriginal"]:
                        item["translationStatus"] = (item.get("translationStatus") or "原站中文") if item["descriptionZh"] else "无简介"
                        continue
                    record = self.translation_workbench.translations.get(self.translation_workbench.translation_key(item["descriptionOriginal"]))
                    item["descriptionZh"] = record.get("zh", "") if record else ""
                    item["translationStatus"] = "本机翻译" if record else "待翻译"
        else:
            for item in items:
                item["translationStatus"] = (item.get("translationStatus") or "原站中文") if item["descriptionZh"] else ("待翻译" if item["descriptionOriginal"] else "无简介")
        with self.lock:
            source_rows = []
            for source in SOURCES:
                snap = snapshots[source["id"]]
                source_id = source["id"]
                error = self.errors.get(source_id) or self.meta.get("errors", {}).get(source_id)
                if source_id in self.active_sources:
                    status = "refreshing"
                elif snap and error:
                    status = "stale"
                elif snap and isinstance(snap.get("coverage"), dict) and snap["coverage"].get("failures"):
                    status = "partial"
                elif snap and snap.get("items"):
                    status = "ok"
                elif snap and snap.get("categories"):
                    status = "category_only"
                else:
                    status = "unavailable" if error else "pending"
                source_rows.append({
                    **source,
                    "status": status,
                    "itemCount": len(snap.get("items", [])),
                    "categoryCount": len(snap.get("categories", [])),
                    "categories": snap.get("categories", []),
                    "coverage": snap.get("coverage", "尚未成功读取"),
                    "fetchedAt": snap.get("fetchedAt"),
                    "error": error,
                })
            refreshing = self.refreshing
            attempted_at = self.meta.get("lastAttemptAt")
        return {
            "generatedAt": utc_now(), "lastAttemptAt": attempted_at,
            "refreshing": refreshing, "sources": source_rows,
            "items": items, "totalItems": len(items),
            "translation": {
                "done": sum(bool(item["descriptionZh"]) or not item["descriptionOriginal"] for item in items),
                "total": len(items),
            },
        }


if __name__ == "__main__":
    manager = CatalogManager()
    manager._run_refresh()
    report = manager.response()
    print(json.dumps({
        "items": report["totalItems"],
        "sources": [{"id": row["id"], "status": row["status"], "items": row["itemCount"], "categories": row["categoryCount"], "error": row["error"]} for row in report["sources"]],
    }, ensure_ascii=False, indent=2))
