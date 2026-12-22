from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "validate_news.py"


def make_item(
    *,
    item_id: str = "rss-1",
    date: str = "2026-12-22",
    category: str = "台股市場",
    title: str = "台積電法說會釋出展望 - Yahoo股市",
    summary: str = "法說會重點摘要",
    body: list[str] | None = None,
    is_new: bool = True,
) -> dict:
    return {
        "id": item_id,
        "date": date,
        "category": category,
        "title": title,
        "time": "08:00",
        "source": "Google 新聞 RSS",
        "isNew": is_new,
        "summary": summary,
        "body": body
        if body is not None
        else [summary, "原文連結：https://example.com/news/1"],
        "watch": "觀察量能",
        "keywords": [category, "RSS"],
    }


class TestValidateNewsScript(unittest.TestCase):
    def run_validator(
        self,
        payload: dict,
        *,
        today: str = "2026-12-22",
        strict: bool = False,
        with_summary: bool = True,
    ) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            json_path = tmp_dir / "news.json"
            summary_path = tmp_dir / "summary.md"
            json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

            cmd = [sys.executable, str(SCRIPT_PATH), str(json_path), "--today", today]
            if strict:
                cmd.append("--strict")
            if with_summary:
                cmd.extend(["--summary-file", str(summary_path)])

            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
            summary_text = summary_path.read_text(encoding="utf-8") if summary_path.exists() else ""
            return proc.returncode, proc.stdout, summary_text

    def test_valid_news_passes_strict_and_writes_summary(self) -> None:
        payload = {
            "lastUpdated": "2026/12/22 08:00",
            "items": [
                make_item(item_id="rss-1", title="台積電法說會釋出展望 - Yahoo股市"),
                make_item(
                    item_id="rss-2",
                    category="科技與產業",
                    title="輝達 Rubin 晶片量產進度 - 鉅亨網",
                    body=["晶片進度說明", "原文連結：https://example.com/news/2"],
                ),
            ],
        }
        code, stdout, summary = self.run_validator(payload, strict=True)
        self.assertEqual(code, 0, stdout)
        self.assertIn("必填欄位皆完整", stdout)
        self.assertIn("原文連結格式皆正常", stdout)
        self.assertIn("無重複標題", stdout)
        self.assertIn("### News JSON 驗證摘要", summary)

    def test_missing_required_fields_detected(self) -> None:
        payload = {
            "lastUpdated": "2026/12/22 08:00",
            "items": [
                make_item(item_id="rss-1", summary="", body=[]),
            ],
        }
        code, stdout, summary = self.run_validator(payload, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("缺少必填欄位", stdout)
        self.assertIn("summary", stdout)
        self.assertIn("body", stdout)
        self.assertIn("缺少必填欄位的項目", summary)

    def test_invalid_source_links_detected(self) -> None:
        payload = {
            "lastUpdated": "2026/12/22 08:00",
            "items": [
                make_item(item_id="rss-1", body=["只有內文沒有連結"]),
                make_item(item_id="rss-2", body=["內文", "原文連結：javascript:alert(1)"]),
                make_item(item_id="rss-3", body=["內文", "原文連結：not-a-url"]),
            ],
        }
        code, stdout, summary = self.run_validator(payload, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("原文連結格式異常", stdout)
        self.assertIn("原文連結格式異常", summary)

    def test_duplicate_normalized_titles_detected(self) -> None:
        payload = {
            "lastUpdated": "2026/12/22 08:00",
            "items": [
                make_item(item_id="rss-a", title="【1222台股盤前】大盤暴漲千點 - Yahoo股市"),
                make_item(item_id="rss-b", title="【1222台股盤前】大盤暴漲千點｜豐雲學堂"),
            ],
        }
        code, stdout, summary = self.run_validator(payload, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("重複正規化標題", stdout)
        self.assertIn("重複正規化標題", summary)

    def test_missing_date_and_duplicate_id_detected(self) -> None:
        payload = {
            "lastUpdated": "2026/12/22 08:00",
            "items": [
                make_item(item_id="dup-1", date="", title="第一則新聞"),
                make_item(item_id="dup-1", date="2026-12-22", title="第二則新聞"),
            ],
        }
        code_non_strict, _, _ = self.run_validator(payload, strict=False)
        self.assertEqual(code_non_strict, 0)

        code_strict, stdout, _ = self.run_validator(payload, strict=True)
        self.assertEqual(code_strict, 1)
        self.assertIn("缺少明確 date", stdout)
        self.assertIn("重複 id", stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
