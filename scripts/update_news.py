from datetime import datetime
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

# 可依需求替換為你確認可存取的公開 RSS 來源（預設為範例清單）
from urllib.parse import quote

def google_news_rss(query: str) -> str:
    q = quote(query)
    return f"https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"

RSS_SOURCES = [
    {
        "url": google_news_rss("台股 OR 加權指數 OR 台積電"),
        "category": "台股市場",
        "source": "Google 新聞 RSS",
        "limit": 2,
    },
    {
        "url": google_news_rss("美股 OR 標普500 OR 輝達"),
        "category": "美股與全球",
        "source": "Google 新聞 RSS",
        "limit": 2,
    },
    {
        "url": google_news_rss("央行 利率 OR 通膨 OR 匯率"),
        "category": "總體經濟",
        "source": "Google 新聞 RSS",
        "limit": 2,
    },
    {
        "url": "https://feeds.feedburner.com/rsscna/finance",
        "category": "總體經濟",
        "source": "中央社財經 RSS",
        "limit": 2,
    },
]

# 可選：若要串接公開 JSON 財經 API，可在此填寫端點（留空則跳過）
OPTIONAL_JSON_API_URL = ""
REQUEST_TIMEOUT_SECONDS = 8
USER_AGENT = "DailyFinanceNewsBot/1.0 (+https://richart6.github.io/news/)"


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", raw)
    unescaped = html.unescape(no_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


def fetch_url_text(url: str, timeout: int = REQUEST_TIMEOUT_SECONDS) -> str | None:
    req = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, application/json, text/xml;q=0.9, */*;q=0.8",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if status < 200 or status >= 300:
                return None
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")
    except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError) as exc:
        print(f"[WARN] Fetch failed for {url}: {exc}")
        return None


def parse_rss_items(xml_text: str, category: str, source: str, time_part: str, limit: int) -> list[dict]:
    items: list[dict] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        print(f"[WARN] RSS XML parse error ({source}): {exc}")
        return items

    # 支援 RSS 2.0 (<item>) 與 Atom (<entry>)
    nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")

    for node in nodes[:limit]:
        title_el = node.find("title")
        if title_el is None:
            title_el = node.find("{http://www.w3.org/2005/Atom}title")

        desc_el = node.find("description")
        if desc_el is None:
            desc_el = node.find("summary")
        if desc_el is None:
            desc_el = node.find("{http://www.w3.org/2005/Atom}summary")

        link_el = node.find("link")
        link_text = ""
        if link_el is not None:
            link_text = (link_el.text or link_el.attrib.get("href") or "").strip()

        title = clean_text(title_el.text if title_el is not None else "")
        summary = clean_text(desc_el.text if desc_el is not None else "")
        if not title:
            continue

        digest = hashlib.sha256(f"{source}|{title}|{link_text}".encode("utf-8")).hexdigest()[:10]
        body_lines = [summary] if summary else [f"來源：{source}（已於 {time_part} 抓取）"]
        if link_text:
            body_lines.append(f"原文連結：{link_text}")

        items.append(
            {
                "id": f"rss-{digest}",
                "category": category,
                "title": title,
                "time": time_part,
                "source": source,
                "isMorningBatch": True,
                "isNew": True,
                "summary": summary or f"來自 {source} 的晨間快訊。",
                "body": body_lines,
                "watch": "留意市場對該消息的後續解讀、成交量變化與跨市場連動。",
                "keywords": [category, source, "RSS"],
            }
        )
    return items


def fetch_optional_json_api(date_part: str, time_part: str) -> dict | None:
    if not OPTIONAL_JSON_API_URL:
        return None
    raw = fetch_url_text(OPTIONAL_JSON_API_URL)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"[WARN] Optional JSON API parse error: {exc}")
        return None

    # 範例：若 API 回傳 {"rates": {"USD": 1, "TWD": 32.5}} 可依實際結構調整
    rates = data.get("rates") if isinstance(data, dict) else None
    if not isinstance(rates, dict) or not rates:
        return None

    sample_pairs = ", ".join(f"{k}:{v}" for k, v in list(rates.items())[:4])
    return {
        "id": f"api-{date_part.replace('/', '-')}",
        "category": "總體經濟",
        "title": f"【{date_part} 08:00 匯率／API 快照】{sample_pairs}",
        "time": time_part,
        "source": "公開財經 API",
        "isMorningBatch": True,
        "isNew": True,
        "summary": f"已從外部 API 取得最新快照（{sample_pairs}）。",
        "body": [f"快照明細：{sample_pairs}"],
        "watch": "對照開盤後實際報價與匯差變化。",
        "keywords": ["API", "匯率", "總體經濟"],
    }


def build_fallback_items(date_part: str, iso_date: str, time_part: str) -> list[dict]:
    return [
        {
            "id": f"tw-{iso_date}",
            "category": "台股市場",
            "title": f"【{date_part} 08:00 晨間快報】台股量能、外資籌碼與零股新制觀察",
            "time": time_part,
            "source": "備援晨報 (Python)",
            "isMorningBatch": True,
            "isNew": True,
            "summary": "外部來源未回傳時啟用備援：聚焦權值股承接力道、年底作帳與零股交易量價。",
            "body": [
                f"今日（{date_part}）08:00 晨間排程更新：外部 RSS/API 暫時無法取得，已自動改用內建晨間觀察架構。",
                "開盤後建議先觀察前 30 分鐘成交量、匯率波動與防禦型標的抗跌度。",
            ],
            "watch": "留意開盤量能、外資期現貨動向與權值股撐盤力道。",
            "keywords": ["台股", "備援快報", "成交量"],
        },
        {
            "id": f"us-{iso_date}",
            "category": "美股與全球",
            "title": f"【{date_part} 08:00 晨間快報】美股跨時段交易與 AI 獲利兌現檢視",
            "time": time_part,
            "source": "備援晨報 (Python)",
            "isMorningBatch": True,
            "isNew": True,
            "summary": "外部來源未回傳時啟用備援：持續追蹤 AI 資本支出轉化為營收的速度與估值分化。",
            "body": [
                "全球股市呈現結構性分化，資金對具備明確獲利指引的企業相對青睞。",
                "建議對照盤前報價與公債殖利率再評估部位風險。",
            ],
            "watch": "追蹤美股期貨、公債殖利率與大型科技股指引。",
            "keywords": ["美股", "AI 獲利", "備援快報"],
        },
    ]


def load_existing_items(news_path: Path) -> list[dict]:
    if not news_path.exists():
        return []
    try:
        raw = json.loads(news_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    items = raw if isinstance(raw, list) else raw.get("items", [])
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and item.get("id")]


def main() -> None:
    tz = ZoneInfo("Asia/Taipei")
    now = datetime.now(tz)
    date_part = now.strftime("%Y/%m/%d")
    iso_date = now.strftime("%Y-%m-%d")
    time_part = "08:00"

    fetched_items: list[dict] = []

    for src in RSS_SOURCES:
        xml_text = fetch_url_text(src["url"])
        if xml_text:
            parsed = parse_rss_items(
                xml_text=xml_text,
                category=src["category"],
                source=src["source"],
                time_part=time_part,
                limit=int(src.get("limit", 2)),
            )
            fetched_items.extend(parsed)

    api_item = fetch_optional_json_api(date_part, time_part)
    if api_item:
        fetched_items.append(api_item)

    if fetched_items:
        fresh_items = fetched_items
        status_note = f"{date_part} {time_part}（RSS/API 更新）"
    else:
        fresh_items = build_fallback_items(date_part, iso_date, time_part)
        status_note = f"{date_part} {time_part}（備援快報）"

    fresh_ids = {item["id"] for item in fresh_items}
    existing_items = [
        item for item in load_existing_items(Path("news.json")) if item.get("id") not in fresh_ids
    ]

    payload = {
        "lastUpdated": status_note,
        "items": [*fresh_items, *existing_items][:24],
    }

    Path("news.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Updated news.json ({len(payload['items'])} items) -> {status_note}")


if __name__ == "__main__":
    main()
