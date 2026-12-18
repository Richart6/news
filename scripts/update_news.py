from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo


def main() -> None:
    tz = ZoneInfo("Asia/Taipei")
    now = datetime.now(tz)

    date_part = now.strftime("%Y/%m/%d")
    iso_date = now.strftime("%Y-%m-%d")

    news_path = Path("news.json")
    daily_item = {
        "id": f"daily-{iso_date}",
        "category": "台股市場",
        "title": f"【{date_part} 08:00 晨間快報】台股與全球市場開盤前重點觀察",
        "time": "08:00",
        "source": "GitHub Actions (Python)",
        "isMorningBatch": True,
        "isNew": True,
        "summary": (
            "每日 08:00 自動更新的晨間財經重點摘要，"
            "聚焦開盤量能、利率與國際市場連動。"
        ),
        "body": [
            (
                f"今日（{date_part}）早上 08:00 自動更新晨間重點，"
                "建議開盤前先檢視國際股市收盤表現、匯率走勢與權值股盤前動態。"
            ),
            (
                "若需補充特定產業快訊或即時數據，可在 Python 腳本中串接資料來源，"
                "或手動編輯 news.json 後重新提交。"
            ),
        ],
        "watch": "留意早盤成交量變化、外資動向與重要經濟數據或法說會排程。",
        "keywords": ["晨間快報", "08:00 更新", "台股", "全球市場"],
    }

    existing_items: list[dict] = []
    if news_path.exists():
        try:
            raw = json.loads(news_path.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("items", [])
            if isinstance(items, list):
                existing_items = [
                    item
                    for item in items
                    if isinstance(item, dict) and item.get("id") != daily_item["id"]
                ]
        except (json.JSONDecodeError, OSError):
            existing_items = []

    payload = {
        "lastUpdated": f"{date_part} 08:00",
        "items": [daily_item, *existing_items][:20],
    }

    news_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Updated news.json for {payload['lastUpdated']}")


if __name__ == "__main__":
    main()
