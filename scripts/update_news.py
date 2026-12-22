import datetime
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

TZ_TAIPEI = ZoneInfo("Asia/Taipei")
RETENTION_DAYS = 7

TECH_KEYWORDS = (
    "輝達", "nvidia", "台積電", "環球晶", "晶圓", "ai", "晶片", "半導體",
    "雲端", "neocloud", "csp", "算力", "伺服器", "網通", "資安", "封裝", "asic",
)


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"\s*[-–—|｜]\s*[^-–—|｜]+$", "", title or "").strip().lower()
    return re.sub(r"[\s\W_]+", "", cleaned)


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


def merge_and_clean_news(existing_items: list[dict], incoming_items: list[dict]) -> list[dict]:
    now_taipei = datetime.datetime.now(TZ_TAIPEI)
    today_iso = now_taipei.strftime("%Y-%m-%d")
    cutoff_date = (now_taipei - datetime.timedelta(days=RETENTION_DAYS)).date()

    merged_by_key: dict[str, dict] = {}

    # 先放新抓到的批次（優先保留最新資料與今日旗標）
    for raw in incoming_items:
        item = dict(raw)
        item_date = extract_date_from_item(item, today_iso)
        item["date"] = item_date
        item["isNew"] = item_date == today_iso
        item["category"] = reclassify_category(item)

        dedup_key = normalize_title(item.get("title", "")) or str(item.get("id", ""))
        if dedup_key and dedup_key not in merged_by_key:
            merged_by_key[dedup_key] = item

    # 再合併既有資料（做去重與近 7 天保留，非今日者 isNew 設為 False）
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
        item["category"] = reclassify_category(item)

        dedup_key = normalize_title(item.get("title", "")) or str(item.get("id", ""))
        if dedup_key and dedup_key not in merged_by_key:
            merged_by_key[dedup_key] = item

    result = list(merged_by_key.values())
    result.sort(key=lambda x: (x.get("date", ""), x.get("isNew", False), x.get("time", "")), reverse=True)
    return result


def save_news_json(path: Path, items: list[dict], source_label: str = "RSS/API 更新") -> None:
    now_taipei = datetime.datetime.now(TZ_TAIPEI)
    payload = {
        "lastUpdated": f"{now_taipei.strftime('%Y/%m/%d %H:%M')}（{source_label}）",
        "items": items,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
