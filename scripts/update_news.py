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
RETENTION_DAYS = 7          # 保留天數上限
DAILY_NEW_QUOTA = 6         # 每日最多新增筆數
MAX_TOTAL_ITEMS = 99        # 總量上限
MAX_PER_SOURCE_RATIO = 0.5  # 單一來源最多占總量比例
MIN_TITLE_LEN = 10          # 過濾過短快訊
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
    "輝達", "nvidia", "台積電", "tsmc", "環球晶", "晶圓", "ai", "晶片",
    "半導體", "雲端", "neocloud", "csp", "算力", "伺服器", "網通", "資安",
    "封裝", "asic", "蘋果", "apple", "微軟", "microsoft", "記憶體", "hbm",
    "矽光子", "cpo", "機器人", "自駕",
)

HIGH_WEIGHT_KEYWORDS = (
    "台積電", "輝達", "nvidia", "tsmc", "聯準會", "fed", "央行", "利率",
    "cpi", "非農", "油價", "費半", "adr", "降評", "關稅", "出口管制",
    "台股", "美股", "營收", "法說",
)

NOISE_PATTERNS = (
    r"^【?圖輯】?",
    r"^【?影音】?",
    r"^【?盤中速報】?",
    r"晚間新聞|午間新聞|晨間新聞",
)

CATEGORY_LABELS = {"台股市場", "美股與全球", "總體經濟", "科技與產業"}


def strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"\s*[-–—|｜]\s*[^-–—|｜]+$", "", title or "").strip().lower()
    return re.sub(r"[\s\W_]+", "", cleaned)


def collapse_repeated_text(text: str) -> str:
    """移除同一段摘要／內文中重複出現的句子或整段拼接。"""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return ""

    # 若整段剛好是「A + A」重複拼接
    half = len(cleaned) // 2
    if len(cleaned) % 2 == 0 and cleaned[:half].strip() == cleaned[half:].strip():
        cleaned = cleaned[:half].strip()

    # 依句號／驚嘆號／問號／分號切分去重（保留原順序）
    parts = re.split(r"(?<=[。！？；!?])\s*", cleaned)
    seen: set[str] = set()
    kept: list[str] = []
    for part in parts:
        p = part.strip()
        if not p:
            continue
        key = normalize_title(p)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        kept.append(p)
    return " ".join(kept) if kept else cleaned


def title_tokens(title: str) -> set[str]:
    norm = normalize_title(title)
    if len(norm) < 4:
        return {norm} if norm else set()
    grams = {norm[i : i + 2] for i in range(len(norm) - 1)}
    eng_words = set(re.findall(r"[a-z0-9]{2,}", (title or "").lower()))
    return grams | eng_words


def is_similar_to_seen(title: str, seen_token_sets: list[set[str]], threshold: float = 0.58) -> bool:
    tokens = title_tokens(title)
    if not tokens:
        return True
    for prev in seen_token_sets:
        union = len(tokens | prev)
        if union == 0:
            continue
        if len(tokens & prev) / union >= threshold:
            return True
    return False


def is_noise_item(title: str) -> bool:
    t = title.strip()
    if len(normalize_title(t)) < MIN_TITLE_LEN:
        return True
    return any(re.search(pat, t, flags=re.IGNORECASE) for pat in NOISE_PATTERNS)


def score_item(item: dict, today_iso: str) -> tuple:
    title = str(item.get("title") or "").lower()
    summary = str(item.get("summary") or "").lower()
    hay = f"{title} {summary}"
    kw_hits = sum(1 for kw in HIGH_WEIGHT_KEYWORDS if kw in hay)
    is_today = 1 if item.get("date") == today_iso else 0
    return (
        str(item.get("date") or ""),
        is_today,
        kw_hits,
        len(summary),
    )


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


def clean_body_with_summary(body: list[str] | None, summary: str) -> list[str]:
    """清理 body 段落重複，並保留原文連結。"""
    source_lines: list[str] = []
    seen_norms: set[str] = set()
    summary_norm = normalize_title(summary)
    if summary_norm:
        seen_norms.add(summary_norm)

    cleaned_lines: list[str] = []
    for raw_line in body or []:
        line = str(raw_line or "").strip()
        if not line:
            continue
        if line.startswith("原文連結："):
            if line not in source_lines:
                source_lines.append(line)
            continue
        deduped_line = collapse_repeated_text(line)
        norm = normalize_title(deduped_line)
        if norm and norm in seen_norms:
            continue
        if norm:
            seen_norms.add(norm)
        cleaned_lines.append(deduped_line)

    if not cleaned_lines and summary:
        cleaned_lines.append(summary)

    return [*cleaned_lines, *source_lines]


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
            raw_desc = strip_html(elem.findtext("description") or "") or title
            desc = collapse_repeated_text(raw_desc) or raw_desc
            if not title or is_noise_item(title):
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

    # 記錄既有已收錄的標題，用來區分「今日新增」與「歷史保留」
    existing_norm_titles = {
        normalize_title(str(item.get("title") or ""))
        for item in existing_items
        if str(item.get("title") or "").strip()
    }

    # 1. 先篩出今日新抓且尚未收錄的候選，依權重與近似去重挑出最多 DAILY_NEW_QUOTA 筆
    fresh_today_candidates: list[dict] = []
    seen_fresh_keys: set[str] = set()
    for item in fresh_items:
        title = str(item.get("title") or "").strip()
        if not title or is_noise_item(title):
            continue
        item_date = extract_date_from_item(item, today_iso)
        if item_date != today_iso:
            continue

        norm_title = normalize_title(title)
        exact_key = norm_title or str(item.get("id") or "")
        if exact_key in seen_fresh_keys or (norm_title and norm_title in existing_norm_titles):
            continue
        seen_fresh_keys.add(exact_key)

        entry = dict(item)
        summary_clean = collapse_repeated_text(str(entry.get("summary") or "")) or title
        entry["summary"] = summary_clean
        entry["body"] = clean_body_with_summary(entry.get("body"), summary_clean)
        entry["date"] = item_date
        entry["category"] = reclassify_category(entry)
        entry["keywords"] = sync_keywords_with_category(entry)
        entry["isMorningBatch"] = True
        entry["isNew"] = True
        fresh_today_candidates.append(entry)

    fresh_today_candidates.sort(key=lambda x: score_item(x, today_iso), reverse=True)

    existing_token_sets = [
        title_tokens(str(item.get("title") or ""))
        for item in existing_items
        if str(item.get("title") or "").strip()
    ]
    today_selected: list[dict] = []
    today_tokens: list[set[str]] = []

    for entry in fresh_today_candidates:
        if len(today_selected) >= DAILY_NEW_QUOTA:
            break
        title = str(entry.get("title") or "")
        if is_similar_to_seen(title, [*existing_token_sets, *today_tokens], threshold=0.58):
            continue
        today_tokens.append(title_tokens(title))
        today_selected.append(entry)

    # 2. 合併今日精選與既有資料，做日期門檻、精準去重與排序
    candidates: list[dict] = []
    seen_exact_keys: set[str] = set()

    for item in [*today_selected, *existing_items]:
        title = str(item.get("title") or "").strip()
        if not title or is_noise_item(title):
            continue

        item_date = extract_date_from_item(item, today_iso)
        try:
            parsed_date = datetime.date.fromisoformat(item_date)
            if parsed_date < cutoff_date:
                continue
        except ValueError:
            pass

        exact_key = normalize_title(title) or str(item.get("id") or "")
        if exact_key in seen_exact_keys:
            continue
        seen_exact_keys.add(exact_key)

        entry = dict(item)
        summary_clean = collapse_repeated_text(str(entry.get("summary") or "")) or title
        entry["summary"] = summary_clean
        entry["body"] = clean_body_with_summary(entry.get("body"), summary_clean)
        entry["date"] = item_date
        entry["category"] = reclassify_category(entry)
        entry["keywords"] = sync_keywords_with_category(entry)
        entry["isMorningBatch"] = item_date == today_iso
        entry["isNew"] = any(x.get("id") == entry.get("id") for x in today_selected)
        candidates.append(entry)

    candidates.sort(key=lambda x: score_item(x, today_iso), reverse=True)

    # 3. 近似去重 + 來源配額 + 總量上限（99 筆）
    max_per_source = max(1, int(MAX_TOTAL_ITEMS * MAX_PER_SOURCE_RATIO))
    source_counts: Counter[str] = Counter()
    seen_token_sets: list[set[str]] = []
    selected: list[dict] = []

    for entry in candidates:
        if len(selected) >= MAX_TOTAL_ITEMS:
            break
        title = str(entry.get("title") or "")
        if is_similar_to_seen(title, seen_token_sets, threshold=0.58):
            continue
        src = str(entry.get("source") or "RSS")
        if source_counts[src] >= max_per_source:
            continue

        seen_token_sets.append(title_tokens(title))
        source_counts[src] += 1
        selected.append(entry)

    selected.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("time") or "")), reverse=True)

    payload = {
        "lastUpdated": f"{now_taipei.strftime('%Y/%m/%d %H:%M')}（RSS/API 更新）",
        "items": selected,
    }
    NEWS_JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    counts = Counter(x.get("category") for x in selected)
    print(
        f"已更新 {NEWS_JSON_PATH}：今日新增 {len(today_selected)}/{DAILY_NEW_QUOTA} 則，"
        f"候選 {len(candidates)} 則 -> 保留 {len(selected)}/{MAX_TOTAL_ITEMS} 則"
        f"（RSS 抓取 {len(fresh_items)} 則），分類分布={dict(counts)}"
    )


if __name__ == "__main__":
    main()
