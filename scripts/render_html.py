import html
import json
import re
from pathlib import Path
from urllib.parse import urlparse

BASE_URL = "https://richart6.github.io/news/"
SOURCE_PREFIX = "原文連結："


def normalize_text(text: str) -> str:
    """移除空白、標點與常見分隔符，用來比對標題／摘要是否重複。"""
    cleaned = re.sub(r"[\s\-–—|｜]+", "", text or "").strip()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", cleaned).lower()


def collapse_repeated_text(text: str) -> str:
    """移除同一段文字內重複出現的句子或段落。"""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return ""
    # 若整段剛好是「A + A」重複拼接
    half = len(cleaned) // 2
    if len(cleaned) % 2 == 0 and cleaned[:half].strip() == cleaned[half:].strip():
        return cleaned[:half].strip()
    # 依句號／驚嘆號／問號／分號切分去重（保留原順序）
    parts = re.split(r"(?<=[。！？；!?])\s*", cleaned)
    seen: set[str] = set()
    kept: list[str] = []
    for part in parts:
        p = part.strip()
        if not p:
            continue
        key = normalize_text(p)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        kept.append(p)
    return " ".join(kept) if kept else cleaned


def safe_http_url(url: str) -> str:
    """僅允許 http/https 連結，避免輸出不安全的 href。"""
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    return ""


def deduplicate_items(items: list[dict]) -> list[dict]:
    """依 id 去重；若同一則新聞跨多個分類，則合併分類名稱。"""
    deduped = []
    by_id = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id", "")).strip()
        category = str(item.get("category", "")).strip()
        if item_id and item_id in by_id:
            existing = by_id[item_id]
            if category and category not in existing["_categories"]:
                existing["_categories"].append(category)
            continue
        entry = dict(item)
        entry["_categories"] = [category] if category else []
        deduped.append(entry)
        if item_id:
            by_id[item_id] = entry
    return deduped


def main() -> None:
    news_path = Path("news.json")
    template_path = Path("index.template.html")
    output_path = Path("index.html")

    data = json.loads(news_path.read_text(encoding="utf-8"))
    template = template_path.read_text(encoding="utf-8")

    if (
        "<!--OG_META_PLACEHOLDER-->" not in template
        or "<!--NEWS_LIST_PLACEHOLDER-->" not in template
    ):
        raise ValueError("index.template.html 缺少必要的 PLACEHOLDER 標記")

    raw_updated = str(data.get("lastUpdated", "")).strip()
    # 例如 "2026/12/22 08:00（RSS/API 更新）" -> "2026/12/22 08:00"
    short_updated = re.sub(r"（.*?）|\(.*?\)", "", raw_updated).strip()
    items = deduplicate_items(data.get("items") or [])

    # 1. 組裝 <title>、OG / Twitter Meta 與 JSON-LD
    page_title_raw = (
        f"每日重點財經新聞（{short_updated}）"
        if short_updated
        else "每日重點財經新聞 | 晨間 08:00 財經情報站"
    )
    headlines = "；".join(
        str(x.get("title", "")).strip()
        for x in items[:2]
        if str(x.get("title", "")).strip()
    )
    if headlines:
        desc_raw = f"共 {len(items)} 則重點新聞：{headlines}"
    else:
        desc_raw = "每日 08:00（Asia/Taipei）自動彙整台股、美股與總體經濟重點新聞。"
    if len(desc_raw) > 160:
        desc_raw = desc_raw[:157].rstrip() + "..."

    page_title = html.escape(page_title_raw, quote=True)
    desc_safe = html.escape(desc_raw, quote=True)
    base_url_safe = html.escape(BASE_URL, quote=True)

    ld_items = []
    for idx, item in enumerate(items, start=1):
        title_text = str(item.get("title", "")).strip()
        if not title_text:
            continue
        ld_entry = {
            "@type": "ListItem",
            "position": idx,
            "name": title_text,
        }
        for line in item.get("body") or []:
            line_str = str(line).strip()
            if line_str.startswith(SOURCE_PREFIX):
                link = safe_http_url(line_str[len(SOURCE_PREFIX):])
                if link:
                    ld_entry["url"] = link
                    break
        ld_items.append(ld_entry)

    json_ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": page_title_raw,
            "description": desc_raw,
            "url": BASE_URL,
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(ld_items),
                "itemListElement": ld_items,
            },
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    og_meta = "\n".join([
        f"<title>{page_title}</title>",
        f'<meta name="description" content="{desc_safe}">',
        '<meta property="og:type" content="website">',
        '<meta property="og:locale" content="zh_TW">',
        '<meta property="og:site_name" content="每日重點財經新聞">',
        f'<meta property="og:url" content="{base_url_safe}">',
        f'<meta property="og:title" content="{page_title}">',
        f'<meta property="og:description" content="{desc_safe}">',
        '<meta name="twitter:card" content="summary">',
        f'<meta name="twitter:title" content="{page_title}">',
        f'<meta name="twitter:description" content="{desc_safe}">',
        f'<script type="application/ld+json">{json_ld}</script>',
    ])

    # 2. 組裝可被爬蟲與 AI 工具直接讀到的靜態新聞 HTML
    cards = []
    if raw_updated or items:
        meta_status = f"最後更新：{html.escape(raw_updated or '--')} · 共 {len(items)} 則"
        cards.append(f'<p class="static-status">{meta_status}</p>')

    for item in items:
        item_id = html.escape(str(item.get("id", "")).strip(), quote=True)
        title_raw = str(item.get("title", "")).strip()
        title = html.escape(title_raw)
        title_norm = normalize_text(title_raw)

        category_text = " / ".join(item.get("_categories", []))
        source = str(item.get("source", "")).strip()
        pub_time = str(item.get("time", "")).strip()
        meta_parts = [html.escape(p) for p in (category_text, source, pub_time) if p]
        meta_line = " · ".join(meta_parts)

        summary_raw = collapse_repeated_text(str(item.get("summary", "")).strip())
        summary_norm = normalize_text(summary_raw)
        seen_norms = {title_norm} if title_norm else set()

        parts = [
            f"<h3>{title}</h3>",
            f'<p class="meta">{meta_line}</p>' if meta_line else "",
        ]

        if summary_raw and summary_norm not in seen_norms:
            seen_norms.add(summary_norm)
            parts.append(f'<p class="summary">{html.escape(summary_raw)}</p>')

        orig_url = ""
        for line in item.get("body") or []:
            line_str = str(line).strip()
            if not line_str:
                continue
            if line_str.startswith(SOURCE_PREFIX):
                orig_url = safe_http_url(line_str[len(SOURCE_PREFIX):])
                continue
            line_clean = collapse_repeated_text(line_str)
            line_norm = normalize_text(line_clean)
            if line_norm and line_norm not in seen_norms:
                seen_norms.add(line_norm)
                parts.append(f"<p>{html.escape(line_clean)}</p>")

        watch_raw = collapse_repeated_text(str(item.get("watch", "")).strip())
        if watch_raw:
            parts.append(f'<p class="watch">觀察重點：{html.escape(watch_raw)}</p>')

        if orig_url:
            url_safe = html.escape(orig_url, quote=True)
            parts.append(
                f'<p><a href="{url_safe}" target="_blank" rel="noopener noreferrer">閱讀原文</a></p>'
            )

        id_attr = f' data-id="{item_id}"' if item_id else ""
        inner_html = "".join(p for p in parts if p)
        cards.append(f'<article class="news-card"{id_attr}>{inner_html}</article>')

    news_html = "\n".join(cards) if cards else "<p>目前尚無今日新聞資料。</p>"

    output = (
        template
        .replace("<!--OG_META_PLACEHOLDER-->", og_meta, 1)
        .replace("<!--NEWS_LIST_PLACEHOLDER-->", news_html, 1)
    )
    output_path.write_text(output, encoding="utf-8")
    print(f"已產生 {output_path}（共 {len(items)} 則新聞）")


if __name__ == "__main__":
    main()
