from __future__ import annotations

import datetime
import hashlib
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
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
    "輝達", "nvidia", "台積電", "環球晶", "晶圓", "ai", "晶片", "半導體",
    "雲端", "neocloud", "csp", "算力", "伺服器", "網通", "資安", "封裝", "asic",
)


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
    if current == "總體經濟" and any(kw in hay for kw in TECH_KEYWORDS):
        return "科技與產業"
    return current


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
                    "summary": desc,
                    "body": body,
                    "watch": "留意市場對該消息的後續解讀、成交量變化與跨市場連動。",
                    "keywords": [feed["default_category"], feed["source"], "RSS"],
                }
            )
    return fetched


def load_existing_items(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
    except Exception as exc:
        print(f"[WARN] 讀取既有 news.json 失敗: {exc}")
    return []


def merge_and_clean_news(existing_items: list[dict], incoming_items: list[dict]) -> list[dict]:
    now_taipei = datetime.datetime.now(TZ_TAIPEI)
    today_iso = now_taipei.strftime("%Y-%m-%d")
    cutoff_date = (now_taipei - datetime.timedelta(days=RETENTION_DAYS)).date()

    merged_by_key: dict[str, dict] = {}

    for raw in incoming_items:
        item = dict(raw)
        item_date = extract_date_from_item(item, today_iso)
        item["date"] = item_date
        item["isNew"] = item_date == today_iso
        item["isMorningBatch"] = item_date == today_iso
        item["category"] = reclassify_category(item)

        dedup_key = normalize_title(item.get("title", "")) or str(item.get("id", ""))
        if dedup_key and dedup_key not in merged_by_key:
            merged_by_key[dedup_key] = item

    for raw in existing_items:
        item = dict(raw)
        item_date = extract_date_from_item(item, today_iso)
        try:
            parsed_date = datetime.date.fromisoformat(item_date)
        except ValueError:
            parsed_date = now_taipei.date()

        if parsed_date < cutoff_date:
            continue

        item["date"] = item_date
        item["isNew"] = item_date == today_iso
        item["isMorningBatch"] = item_date == today_iso
        item["category"] = reclassify_category(item)

        dedup_key = normalize_title(item.get("title", "")) or str(item.get("id", ""))
        if dedup_key and dedup_key not in merged_by_key:
            merged_by_key[dedup_key] = item

    result = list(merged_by_key.values())
    result.sort(
        key=lambda x: (x.get("date", ""), bool(x.get("isNew")), x.get("time", "")),
        reverse=True,
    )
    return result


def main() -> None:
    now_taipei = datetime.datetime.now(TZ_TAIPEI)
    today_iso = now_taipei.strftime("%Y-%m-%d")

    existing = load_existing_items(NEWS_JSON_PATH)
    incoming = fetch_rss_items(today_iso)
    cleaned = merge_and_clean_news(existing, incoming)

    payload = {
        "lastUpdated": f"{now_taipei.strftime('%Y/%m/%d %H:%M')}（RSS/API 更新）",
        "items": cleaned,
    }
    NEWS_JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"完成更新：共 {len(cleaned)} 則（今日 {sum(1 for x in cleaned if x.get('isNew'))} 則）")


if __name__ == "__main__":
    main()
