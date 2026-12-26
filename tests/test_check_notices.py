#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_notices.py 회귀 테스트 (표준 라이브러리 unittest 만 사용).

실행:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import check_notices as bot  # noqa: E402

EMPTY_STATE = {"version": 1, "updated_at": None, "seen": {}, "sources": {}}


def make_config(sources=None):
    return {
        "settings": {
            "max_notifications_per_run": 8,
            "seen_limit": 200,
            "urgent_days": 3,
            "health_alert_threshold": 2,
            "timeout_seconds": 5,
            "retries": 0,
        },
        "filters": {"include_keywords": [], "exclude_keywords": []},
        "sources": sources or [{
            "id": "s1",
            "name": "테스트 소스",
            "type": "html",
            "url": "https://example.invalid/list",
            "row_selector": "li",
            "title_selector": "p",
        }],
    }


def make_items(n=6):
    return [{
        "uid": f"100{i}",
        "title": f"2027년 청년 창업 지원 모집 {i}",
        "link": f"https://example.invalid/view?id=100{i}",
        "org": "테스트기관",
        "date": "2026-12-26",
        "deadline": "2027-01-30",
        "source_id": "s1",
        "source_name": "테스트 소스",
    } for i in range(n)]


CLEAN_ENV = {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "", "DRY_RUN": ""}


class DryRunStateTest(unittest.TestCase):
    """DRY_RUN(--dry-run · DRY_RUN 환경변수 · 토큰 미설정)에서는 seen.json 을 변경하지 않는다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = os.path.join(self.tmp.name, "config.json")
        self.seen = os.path.join(self.tmp.name, "seen.json")
        with open(self.cfg, "w", encoding="utf-8") as fp:
            json.dump(make_config(), fp)
        self.initial = json.dumps(EMPTY_STATE, ensure_ascii=False, indent=2) + "\n"
        with open(self.seen, "w", encoding="utf-8") as fp:
            fp.write(self.initial)

    def _run_main(self, argv, env):
        out = []
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(bot, "collect_items", return_value=make_items(6)), \
             mock.patch("sys.stdout") as fake_stdout:
            fake_stdout.write.side_effect = lambda s: out.append(s)
            code = bot.main(argv)
        with open(self.seen, "r", encoding="utf-8") as fp:
            return code, fp.read(), "".join(out)

    def test_cli_dry_run_keeps_seen_json(self):
        code, after, out = self._run_main(["--config", self.cfg, "--state", self.seen, "--dry-run"],
                                          CLEAN_ENV)
        self.assertEqual(code, 0)
        self.assertEqual(after, self.initial)
        self.assertIn("DRY_RUN", out)
        self.assertIn("seen.json", out)

    def test_missing_token_and_chat_id_is_dry_run_and_keeps_seen_json(self):
        code, after, out = self._run_main(["--config", self.cfg, "--state", self.seen], CLEAN_ENV)
        self.assertEqual(code, 0)
        self.assertEqual(after, self.initial)
        self.assertIn("DRY_RUN", out)

    def test_dry_run_env_var_keeps_seen_json_even_with_token(self):
        env = {"TELEGRAM_BOT_TOKEN": "T", "TELEGRAM_CHAT_ID": "1", "DRY_RUN": "true"}
        code, after, _ = self._run_main(["--config", self.cfg, "--state", self.seen], env)
        self.assertEqual(code, 0)
        self.assertEqual(after, self.initial)

    def test_live_run_saves_seen_json(self):
        env = {"TELEGRAM_BOT_TOKEN": "T", "TELEGRAM_CHAT_ID": "1", "DRY_RUN": "false"}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(bot, "collect_items", return_value=make_items(6)), \
             mock.patch.object(bot, "send_message", return_value=True), \
             mock.patch("sys.stdout"):
            code = bot.main(["--config", self.cfg, "--state", self.seen])
        self.assertEqual(code, 0)
        with open(self.seen, encoding="utf-8") as fp:
            saved = json.load(fp)
        self.assertEqual(len(saved["seen"]), 6)
        self.assertIsNotNone(saved["updated_at"])


class HealthAlertSendConfirmationTest(unittest.TestCase):
    """[점검 필요] · [복구 완료] 상태 확정은 텔레그램 발송 성공 후에만."""

    def _run_live(self, state, collect, send_ok):
        env = {"TELEGRAM_BOT_TOKEN": "T", "TELEGRAM_CHAT_ID": "1", "DRY_RUN": "false"}
        sent = []

        def fake_send(token, chat_id, text, dry_run):
            sent.append(text)
            return send_ok[0]

        if isinstance(collect, Exception):
            collect_patch = mock.patch.object(bot, "collect_items", side_effect=collect)
        else:
            collect_patch = mock.patch.object(bot, "collect_items", return_value=collect)
        with mock.patch.dict(os.environ, env, clear=False), \
             collect_patch, \
             mock.patch.object(bot, "send_message", side_effect=fake_send), \
             mock.patch("sys.stdout"):
            bot.run_once(make_config(), state, dry_run=False)
        return sent

    def test_health_alert_retries_until_send_succeeds(self):
        state = {"version": 1, "seen": {}, "sources": {}}
        fail = bot.FetchError("HTTP 503")
        ok = [False]

        # 1회차: 연속 1회 실패 — 아직 알림 없음
        sent = self._run_live(state, fail, ok)
        self.assertEqual(sent, [])
        self.assertEqual(state["sources"]["s1"]["consecutive_failures"], 1)
        self.assertFalse(state["sources"]["s1"]["alerted"])

        # 2회차: 임계치(2) 도달, 하지만 발송 실패 → alerted 확정 금지
        sent = self._run_live(state, fail, ok)
        self.assertEqual(len(sent), 1)
        self.assertIn("[점검 필요]", sent[0])
        self.assertFalse(state["sources"]["s1"]["alerted"])
        self.assertEqual(state["sources"]["s1"]["consecutive_failures"], 2)

        # 3회차: 다시 [점검 필요] 재시도 → 발송 성공 → alerted=True 확정
        ok[0] = True
        sent = self._run_live(state, fail, ok)
        self.assertEqual(len(sent), 1)
        self.assertIn("[점검 필요]", sent[0])
        self.assertTrue(state["sources"]["s1"]["alerted"])
        self.assertEqual(state["sources"]["s1"]["consecutive_failures"], 3)

        # 4회차: 수집 성공하지만 [복구 완료] 발송 실패 → alerted·카운트 유지
        ok[0] = False
        sent = self._run_live(state, make_items(1), ok)
        self.assertTrue(any("[복구 완료]" in t for t in sent))
        self.assertTrue(state["sources"]["s1"]["alerted"])
        self.assertEqual(state["sources"]["s1"]["consecutive_failures"], 3)

        # 5회차: [복구 완료] 발송 성공 → alerted=False·카운트 0 확정
        ok[0] = True
        sent = self._run_live(state, make_items(1), ok)
        self.assertTrue(any("[복구 완료]" in t for t in sent))
        self.assertFalse(state["sources"]["s1"]["alerted"])
        self.assertEqual(state["sources"]["s1"]["consecutive_failures"], 0)


class OrgDedupTest(unittest.TestCase):
    def test_duplicate_org_prefix_shown_once(self):
        item = {
            "uid": "1",
            "title": "[강동구 청년해냄센터] [강동구 청년해냄센터] 2027년 청년 창업 지원 모집",
            "link": "https://example.invalid/1",
            "org": "강동구 청년해냄센터",
            "date": None,
            "deadline": None,
            "source_name": "테스트",
        }
        first = bot.format_notice(item, ["창업"], None, False).splitlines()[0]
        self.assertEqual(first, "🔔 [강동구 청년해냄센터] 2027년 청년 창업 지원 모집")
        self.assertEqual(first.count("강동구 청년해냄센터"), 1)

    def test_different_org_prefix_is_kept(self):
        item = {
            "uid": "2",
            "title": "[기관B] 2027년 지원 공고",
            "link": "https://example.invalid/2",
            "org": "기관A",
            "date": None,
            "deadline": None,
            "source_name": "테스트",
        }
        first = bot.format_notice(item, [], None, False).splitlines()[0]
        self.assertEqual(first, "🔔 [기관A] [기관B] 2027년 지원 공고")

    def test_plain_org_prefix_and_no_duplication(self):
        item = {
            "uid": "3",
            "title": "중소벤처기업부 2027년 창업 지원 공고",
            "link": "https://example.invalid/3",
            "org": "중소벤처기업부",
            "date": None,
            "deadline": None,
            "source_name": "테스트",
        }
        first = bot.format_notice(item, [], None, False).splitlines()[0]
        self.assertEqual(first, "🔔 [중소벤처기업부] 2027년 창업 지원 공고")
        self.assertEqual(first.count("중소벤처기업부"), 1)

    def test_title_not_starting_with_org_gets_org_prefixed(self):
        item = {
            "uid": "4",
            "title": "2027년 창업 지원 공고",
            "link": "https://example.invalid/4",
            "org": "기관A",
            "date": None,
            "deadline": None,
            "source_name": "테스트",
        }
        first = bot.format_notice(item, [], None, False).splitlines()[0]
        self.assertEqual(first, "🔔 [기관A] 2027년 창업 지원 공고")


class TestHealthAlertCliTest(unittest.TestCase):
    def test_test_health_alert_cli_leaves_seen_json_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, "config.json")
            seen = os.path.join(tmp, "seen.json")
            with open(cfg, "w", encoding="utf-8") as fp:
                json.dump(make_config(), fp)
            before = json.dumps(EMPTY_STATE, ensure_ascii=False, indent=2) + "\n"
            with open(seen, "w", encoding="utf-8") as fp:
                fp.write(before)
            env = dict(os.environ)
            env.update(CLEAN_ENV)
            proc = subprocess.run(
                [sys.executable, str(ROOT / "check_notices.py"),
                 "--config", cfg, "--state", seen, "--test-health-alert"],
                capture_output=True, text=True, env=env, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("[점검 필요]", proc.stdout)
            self.assertIn("(연속 2회)", proc.stdout)
            with open(seen, encoding="utf-8") as fp:
                self.assertEqual(fp.read(), before)


if __name__ == "__main__":
    unittest.main()
