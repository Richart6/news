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

            fetched.append(
                {
                    "id": f"rss-{digest}",
                    "date": item_date,
                    "category": feed["default_category"],
                    "title": title,
                    "time": "08:00",
                    "source": feed["source"],
                    "isMorningBatch": item_date == today_iso,
                    "isNew": item_date == today_iso,
