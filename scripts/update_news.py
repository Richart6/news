from __future__ import annotations

import datetime
import hashlib
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ_TAIPEI = ZoneInfo("Asia/Taipei")
RETENTION_DAYS = 7
NEWS_JSON_PATH = Path("news.json")

RSS_FEEDS = [
    {
        "source": "Google 新聞 RSS",
        "default_category": "台股市場",
        "url": "https://news.google.com/rss/search?q=%E5%8F%B0%E8%82%A1+OR+%E5%8F%B0%E7%A9%8D%E9%9B%BB&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
    },
    {
        "source": "Google 新聞 RSS",
        "default_category": "美股與全球",
        "url": "https://news.google.com/rss/search?q=%E7%BE%8E%E8%82%A1+OR+%E8%B2%BB%E5%8D%8A+OR+AI&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
    },
    {
        "source": "中央社財經 RSS",
        "default_category": "總體經濟",
        "url": "https://feeds.feedburner.com/rsscna/finance",
    },
]

TECH_KEYWORDS = (
    "輝達",
    "nvidia",
    "台積電",
    "tsmc",
    "環球晶",
    "晶圓",
    "ai",
    "晶片",
    "半導體",
    "雲端",
    "neocloud",
    "csp",
    "算力",
    "伺服器",
    "網通",
    "資安",
    "封裝",
    "asic",
    "蘋果",
    "apple",
    "微軟",
    "microsoft",
    "記憶體",
    "hbm",
    "矽光子",
    "cpo",
    "機器人",
    "自駕",
)

CATEGORY_LABELS = {"台股市場", "美股與全球", "總體經濟", "科技與產業"}


def strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"\s*[-–—|｜]\s*[^-–—|｜]+$", "", title or "").strip().lower()
    return re.sub(r"[\s\W_]+", "", cleaned)


def parse_rss_date_to_iso(raw_date: str, fallback_today: str) -> str:
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.astimezone(TZ_TAIPEI).strftime("%Y-%m-%d")
        except Exception:
            pass
    m = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", raw_date or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return fallback_today


def extract_date_from_item(item: dict, fallback_today: str) -> str:
    for key in ("date", "publishedAt", "published"):
        val = str(item.get(key) or "")
        m = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", val)
        if m:
            return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    body_text = " ".join(item.get("body") or [])
    m_cna = re.search(r"cna\.com\.tw/news/[^/]+/(\d{4})(\d{2})(\d{2})\d+\.aspx", body_text)
    if m_cna:
        return f"{m_cna.group(1)}-{m_cna.group(2)}-{m_cna.group(3)}"

    title = str(item.get("title") or "")
    m_prefix = re.match(r"^【(\d{2})(\d{2})", title)
    if m_prefix:
        year = datetime.datetime.now(TZ_TAIPEI).year
        return f"{year}-{m_prefix.group(1)}-{m_prefix.group(2)}"

    return fallback_today


def reclassify_category(item: dict) -> str:
    current = str(item.get("category") or "台股市場")
    hay = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    if any(kw in hay for kw in TECH_KEYWORDS):
        return "科技與產業"
    return current


def sync_keywords_with_category(item: dict) -> list[str]:
    category = str(item.get("category") or "台股市場")
    source = str(item.get("source") or "RSS")
    existing = [str(k) for k in (item.get("keywords") or []) if k]
    filtered = [k for k in existing if k not in CATEGORY_LABELS]
    merged = [category, source, *filtered]
    seen: list[str] = []
    for k in merged:
        if k not in seen:
            seen.append(k)
    return seen


def fetch_rss_items(today_iso: str) -> list[dict]:
    fetched: list[dict] = []
    for feed in RSS_FEEDS:
        req = urllib.request.Request(
            feed["url"],
            headers={"User-Agent": "Mozilla/5.0 (compatible; NewsUpdater/1.0)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_bytes = resp.read()
        except Exception as exc:
            print(f"[WARN] RSS 抓取失敗 ({feed['source']}): {exc}")
            continue

        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            print(f"[WARN] RSS XML 解析失敗 ({feed['source']}): {exc}")
            continue

        for elem in root.findall(".//item"):
            title = strip_html(elem.findtext("title") or "")
            link = (elem.findtext("link") or "").strip()
            pub_date = (elem.findtext("pubDate") or "").strip()
            desc = strip_html(elem.findtext("description") or "") or title
            if not title:
                continue

            item_date = parse_rss_date_to_iso(pub_date, today_iso)
            digest = hashlib.sha1(f"{title}|{link}".encode("utf-8")).hexdigest()[:10]
            body = [desc]
            if link:
                body.append(f"原文連結：{link}")

            entry = {
                "id": f"rss-{digest}",
                "date": item_date,
                "category": feed["default_category"],
                "title": title,
                "time": "08:00",
                "source": feed["source"],
                "isMorningBatch": item_date == today_iso,
                "isNew": item_date == today_iso,
                "summary": desc,
                "body": body,
                "watch": "留意市場對該消息的後續解讀、成交量變化與跨市場連動。",
                "keywords": [],
            }
            entry["category"] = reclassify_category(entry)
            entry["keywords"] = sync_keywords_with_category(entry)
            fetched.append(entry)

    return fetched


def load_existing_items() -> list[dict]:
    if not NEWS_JSON_PATH.exists():
        return []
    try:
        data = json.loads(NEWS_JSON_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] 讀取既有 news.json 失敗: {exc}")
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return [x for x in data["items"] if isinstance(x, dict)]
    return []


def main() -> None:
    now_taipei = datetime.datetime.now(TZ_TAIPEI)
    today_iso = now_taipei.strftime("%Y-%m-%d")
    cutoff_date = (now_taipei - datetime.timedelta(days=RETENTION_DAYS)).date()

    fresh_items = fetch_rss_items(today_iso)
    existing_items = load_existing_items()

    merged: list[dict] = []
    seen_keys: set[str] = set()

    for item in [*fresh_items, *existing_items]:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        item_date = extract_date_from_item(item, today_iso)
        try:
            parsed_date = datetime.date.fromisoformat(item_date)
            if parsed_date < cutoff_date:
                continue
        except ValueError:
            pass

        norm_key = normalize_title(title) or str(item.get("id") or "")
        if norm_key in seen_keys:
            continue
        seen_keys.add(norm_key)

        entry = dict(item)
        entry["date"] = item_date
        entry["category"] = reclassify_category(entry)
        entry["keywords"] = sync_keywords_with_category(entry)
        entry["isMorningBatch"] = item_date == today_iso
        entry["isNew"] = item_date == today_iso
        merged.append(entry)

    merged.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("time") or "")), reverse=True)

    payload = {
        "lastUpdated": f"{now_taipei.strftime('%Y/%m/%d %H:%M')}（RSS/API 更新）",
        "items": merged,
    }
    NEWS_JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    counts = Counter(x.get("category") for x in merged)
    print(f"已更新 {NEWS_JSON_PATH}：共 {len(merged)} 則（新增抓取 {len(fresh_items)} 則），分類分布={dict(counts)}")


if __name__ == "__main__":
    main()
