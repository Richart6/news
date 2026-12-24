from __future__ import annotations

import json
import os
import urllib.request
from collections import Counter


def main() -> None:
    token = os.environ.get("LINE_TOKEN", "").strip()
    to = os.environ.get("LINE_TO", "").strip()
    if not token or not to:
        print("Skip LINE notification: secrets not set.")
        return

    status = os.environ.get("JOB_STATUS", "unknown")
    run_url = os.environ.get("RUN_URL", "")
    lines = [f"財經新聞更新：{status}"]

    try:
        with open("news.json", "r", encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            items = []
        counts = Counter(x.get("category") for x in items if isinstance(x, dict))
        lines.append(f"保留 {len(items)} 則｜{dict(counts)}")
        for item in items[:3]:
            if isinstance(item, dict):
                lines.append(f"・[{item.get('category', '')}] {item.get('title', '')}")
    except Exception as exc:
        lines.append(f"讀取 news.json 失敗：{exc}")

    lines.append("網頁：https://richart6.github.io/news/")
    if run_url:
        lines.append(f"紀錄：{run_url}")

    payload = {
        "to": to,
        "messages": [{"type": "text", "text": "\n".join(lines)[:4900]}],
    }
    req = urllib.request.Request(
        "https://api.line.me/v2/bot/message/push",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        print("LINE push status:", resp.status)


if __name__ == "__main__":
    main()
