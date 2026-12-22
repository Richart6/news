from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

TZ_TAIPEI = ZoneInfo("Asia/Taipei")
EXPECTED_CATEGORIES = {"台股市場", "美股與全球", "總體經濟", "科技與產業"}
REQUIRED_FIELDS = ("id", "title", "category", "summary", "body")
SOURCE_LINK_PREFIX = "原文連結："


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"\s*[-–—|｜]\s*[^-–—|｜]+$", "", title or "").strip().lower()
    return re.sub(r"[\s\W_]+", "", cleaned)


def extract_date(item: dict) -> str:
    for key in ("date", "publishedAt", "published"):
        val = str(item.get(key) or "")
        m = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", val)
        if m:
            return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    body_text = " ".join(item.get("body") or [])
    m_cna = re.search(r"cna\.com\.tw/news/[^/]+/(\d{4})(\d{2})(\d{2})\d+\.aspx", body_text, re.I)
    if m_cna:
        return f"{m_cna.group(1)}-{m_cna.group(2)}-{m_cna.group(3)}"

    return ""


def check_required_fields(item: dict) -> list[str]:
    missing: list[str] = []
    for field in REQUIRED_FIELDS:
        val = item.get(field)
        if field == "body":
            if not isinstance(val, list) or not any(str(p).strip() for p in val):
                missing.append(field)
        elif not str(val or "").strip():
            missing.append(field)
    return missing


def check_source_links(item: dict) -> list[str]:
    issues: list[str] = []
    body = item.get("body")
    if not isinstance(body, list):
        return ["body 不是陣列，無法檢查原文連結"]

    link_entries = [str(p).strip() for p in body if str(p).strip().startswith(SOURCE_LINK_PREFIX)]
    if not link_entries:
        issues.append("缺少「原文連結：」")
        return issues

    for entry in link_entries:
        raw_url = entry[len(SOURCE_LINK_PREFIX):].strip()
        if not raw_url:
            issues.append("「原文連結：」為空")
            continue
        parsed = urlparse(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            issues.append(f"無效的原文連結：{raw_url}")

    return issues


def load_items(path: Path) -> tuple[str, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return "", data
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return str(data.get("lastUpdated") or ""), data["items"]
    raise ValueError("news.json 必須是 list 或包含 items 陣列的 dict")


def main() -> int:
    parser = argparse.ArgumentParser(description="驗證 news.json 的日期、去重、分類、必填欄位與原文連結")
    parser.add_argument("path", nargs="?", default="news.json", help="news.json 路徑")
    parser.add_argument("--today", default="", help="指定台北今日日期 (YYYY-MM-DD)，預設自動取 Asia/Taipei")
    parser.add_argument("--strict", action="store_true", help="有問題時回傳 exit code 1")
    parser.add_argument(
        "--summary-file",
        default="",
        help="輸出 Markdown 摘要的檔案路徑（例如 GitHub Actions 的 $GITHUB_STEP_SUMMARY）",
    )
    args = parser.parse_args()

    json_path = Path(args.path)
    if not json_path.exists():
        print(f"[ERROR] 找不到檔案：{json_path}")
        return 1

    today_iso = args.today or datetime.datetime.now(TZ_TAIPEI).strftime("%Y-%m-%d")
    last_updated, items = load_items(json_path)

    missing_date: list[tuple[int, str, str]] = []
    missing_fields: list[tuple[int, str, str, list[str]]] = []
    link_issues: list[tuple[int, str, str, list[str]]] = []
    date_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    is_new_true_count = 0

    by_norm_title: defaultdict[str, list[tuple[int, str, str]]] = defaultdict(list)
    by_id: defaultdict[str, list[tuple[int, str]]] = defaultdict(list)

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            missing_fields.append((idx, "", "<非物件>", ["item 不是 dict"]))
            continue

        item_id = str(item.get("id") or "")
        title = str(item.get("title") or "")
        category = str(item.get("category") or "未分類")
        is_new = bool(item.get("isNew"))

        category_counts[category] += 1
        if is_new:
            is_new_true_count += 1

        req_missing = check_required_fields(item)
        if req_missing:
            missing_fields.append((idx, item_id, title, req_missing))

        url_problems = check_source_links(item)
        if url_problems:
            link_issues.append((idx, item_id, title, url_problems))

        explicit_date = str(item.get("date") or "").strip()
        resolved_date = extract_date(item)
        if not explicit_date:
            missing_date.append((idx, item_id, title))
        date_counts[resolved_date or "(無日期)"] += 1

        norm_title = normalize_title(title)
        if norm_title:
            by_norm_title[norm_title].append((idx, item_id, title))
        if item_id:
            by_id[item_id].append((idx, title))

    dup_titles = {k: v for k, v in by_norm_title.items() if len(v) > 1}
    dup_ids = {k: v for k, v in by_id.items() if len(v) > 1}
    unknown_categories = sorted(c for c in category_counts if c not in EXPECTED_CATEGORIES)

    print(f"檔案：{json_path}（lastUpdated: {last_updated or '無'}）")
    print(f"基準日期（Asia/Taipei）：{today_iso}")
    print(f"總筆數：{len(items)}｜isNew=true：{is_new_true_count} 筆")
    print(f"分類分布：{dict(category_counts)}")
    print(f"日期分布：{dict(date_counts)}")

    if unknown_categories:
        print(f"[WARN] 非預期分類：{unknown_categories}")

    if missing_fields:
        print(f"\n[WARN] 缺少必填欄位（{len(missing_fields)} 筆）：")
        for idx, item_id, title, fields in missing_fields:
            print(f"  - #{idx} [{item_id}] {title} -> 缺: {', '.join(fields)}")
    else:
        print("\n[OK] 必填欄位皆完整")

    if link_issues:
        print(f"\n[WARN] 原文連結格式異常（{len(link_issues)} 筆）：")
        for idx, item_id, title, problems in link_issues:
            print(f"  - #{idx} [{item_id}] {title} -> {'；'.join(problems)}")
    else:
        print("[OK] 原文連結格式皆正常")

    if missing_date:
        print(f"\n[WARN] 缺少明確 date 欄位的項目（{len(missing_date)} 筆）：")
        for idx, item_id, title in missing_date:
            print(f"  - #{idx} [{item_id}] {title}")
    else:
        print("[OK] 所有項目皆有明確 date 欄位")

    if dup_titles:
        print(f"\n[WARN] 重複正規化標題（{len(dup_titles)} 組）：")
        for norm, entries in dup_titles.items():
            print(f"  - key={norm}")
            for idx, item_id, title in entries:
                print(f"      #{idx} [{item_id}] {title}")
    else:
        print("[OK] 無重複標題")

    if dup_ids:
        print(f"\n[WARN] 重複 id（{len(dup_ids)} 組）：")
        for item_id, entries in dup_ids.items():
            print(f"  - id={item_id} ({len(entries)} 筆)")
            for idx, title in entries:
                print(f"      #{idx} {title}")
    else:
        print("[OK] 無重複 id")

    summary_lines = [
        "### News JSON 驗證摘要",
        f"- 檔案：`{json_path}`（`lastUpdated`: {last_updated or '無'}）",
        f"- 基準日期（Asia/Taipei）：`{today_iso}`",
        f"- 總筆數：**{len(items)}**｜`isNew=true`：**{is_new_true_count}** 筆",
        (
            f"- 缺必填：**{len(missing_fields)}** 筆｜連結異常：**{len(link_issues)}** 筆｜"
            f"缺 `date`：**{len(missing_date)}** 筆｜重複標題：**{len(dup_titles)}** 組｜"
            f"重複 `id`：**{len(dup_ids)}** 組"
        ),
    ]

    if unknown_categories:
        summary_lines.append(f"- 非預期分類：`{', '.join(unknown_categories)}`")

    if missing_fields:
        summary_lines.append("\n<details><summary>缺少必填欄位的項目</summary>\n")
        for idx, item_id, title, fields in missing_fields[:30]:
            summary_lines.append(f"- `#{idx}` `[{item_id}]` {title}（缺：`{', '.join(fields)}`）")
        summary_lines.append("\n</details>")

    if link_issues:
        summary_lines.append("\n<details><summary>原文連結格式異常</summary>\n")
        for idx, item_id, title, problems in link_issues[:30]:
            summary_lines.append(f"- `#{idx}` `[{item_id}]` {title}（{'；'.join(problems)}）")
        summary_lines.append("\n</details>")

    if missing_date:
        summary_lines.append("\n<details><summary>缺少明確 date 的項目</summary>\n")
        for idx, item_id, title in missing_date[:30]:
            summary_lines.append(f"- `#{idx}` `[{item_id}]` {title}")
        summary_lines.append("\n</details>")

    if dup_titles:
        summary_lines.append("\n<details><summary>重複正規化標題</summary>\n")
        for norm, entries in list(dup_titles.items())[:20]:
            summary_lines.append(f"- `{norm}`（{len(entries)} 筆）：" + " / ".join(t for _, _, t in entries))
        summary_lines.append("\n</details>")

    if dup_ids:
        summary_lines.append("\n<details><summary>重複 id</summary>\n")
        for item_id, entries in list(dup_ids.items())[:20]:
            summary_lines.append(f"- `{item_id}`（{len(entries)} 筆）")
        summary_lines.append("\n</details>")

    summary_md = "\n".join(summary_lines) + "\n"
    if args.summary_file:
        summary_path = Path(args.summary_file)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        with summary_path.open("a", encoding="utf-8") as f:
            f.write(summary_md)

    has_issues = bool(missing_fields or link_issues or missing_date or dup_titles or dup_ids)
    if args.strict and has_issues:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
