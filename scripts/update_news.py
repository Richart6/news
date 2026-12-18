from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo


def build_daily_items(date_part: str, iso_date: str, time_part: str) -> list[dict]:
    return [
        {
            "id": f"tw-{iso_date}",
            "category": "台股市場",
            "title": f"【{date_part} 08:00 晨間快報】台股量能、外資籌碼與零股新制觀察",
            "time": time_part,
            "source": "GitHub Actions (Python)",
            "isMorningBatch": True,
            "isNew": True,
            "summary": (
                "聚焦權值股承接力道、年底作帳與外資提款後的籌碼消化，"
                "並留意盤中零股提前開盤後的量價變化。"
            ),
            "body": [
                (
                    f"今日（{date_part}）08:00 晨間排程更新：台股短線焦點仍在大型權值股與"
                    "供應鏈拉貨節奏，資金更傾向檢視實質獲利與現金流能見度。"
                ),
                (
                    "開盤後建議先觀察前 30 分鐘成交量是否放大、匯率波動幅度，"
                    "以及高股息與防禦型標的在震盪時的抗跌表現。"
                ),
            ],
            "watch": "留意開盤量能、外資期現貨動向與權值股撐盤力道。",
            "keywords": ["台股", "08:00 晨報", "外資籌碼", "成交量"],
        },
        {
            "id": f"us-{iso_date}",
            "category": "美股與全球",
            "title": f"【{date_part} 08:00 晨間快報】美股跨時段交易與 AI 獲利兌現檢視",
            "time": time_part,
            "source": "GitHub Actions (Python)",
            "isMorningBatch": True,
            "isNew": True,
            "summary": (
                "市場持續評估 AI 資本支出轉化為營收的速度，跨時段報價與區域分化"
                "使短線跳空與估值修正風險提高。"
            ),
            "body": [
                (
                    "全球股市呈現結構性分化，資金對具備明確獲利指引的企業相對青睞，"
                    "對純題材或高估值標的則更為審慎。"
                ),
                (
                    "美股與亞太市場的連動節奏仍受債市殖利率與美元走勢影響，"
                    "建議對照盤前報價再評估部位風險。"
                ),
            ],
            "watch": "追蹤美股期貨、公債殖利率與大型科技股指引。",
            "keywords": ["美股", "全球市場", "AI 獲利", "估值"],
        },
        {
            "id": f"macro-{iso_date}",
            "category": "總體經濟",
            "title": f"【{date_part} 08:00 晨間快報】利率路徑、通膨黏性與年底政策動向",
            "time": time_part,
            "source": "GitHub Actions (Python)",
            "isMorningBatch": True,
            "isNew": True,
            "summary": (
                "長端殖利率與政策預期拉鋸，內需與紓困／補助措施並行，"
                "匯率與融資成本仍是資產配置核心變數。"
            ),
            "body": [
                (
                    "總體經濟面維持溫和但高波動格局，央行與市場對後續利率節奏仍以數據為依歸，"
                    "單一通膨或就業數據容易引發短線再定價。"
                ),
                (
                    "本地端則可同步留意年底資金調度、匯率變化對進出口成本的影響，"
                    "以及相關政策時程。"
                ),
            ],
            "watch": "留意最新物價／就業數據、匯率走勢與利率預期變化。",
            "keywords": ["總體經濟", "利率", "通膨", "匯率"],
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

    news_path = Path("news.json")
    fresh_items = build_daily_items(date_part, iso_date, time_part)
    fresh_ids = {item["id"] for item in fresh_items}

    existing_items = [
        item for item in load_existing_items(news_path) if item.get("id") not in fresh_ids
    ]

    payload = {
        "lastUpdated": f"{date_part} {time_part}",
        "items": [*fresh_items, *existing_items][:24],
    }

    news_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Updated news.json ({len(payload['items'])} items) for {payload['lastUpdated']}")


if __name__ == "__main__":
    main()
