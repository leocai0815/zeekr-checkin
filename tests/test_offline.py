# -*- coding: utf-8 -*-
"""离线自测：不联网、不碰真实账号。运行：python tests/test_offline.py"""

import base64
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from zeekr import store  # noqa: E402
from zeekr.core import encode_step_secret, resolve_steps  # noqa: E402
from zeekr.crypto import b64_decode, clean_token, parse_token, sign  # noqa: E402


def make_jwt(account_id="1234567890123456789", nickname="Winen**", platform="MINI", days=300):
    def b64(obj):
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    payload = {
        "exp": int(time.time()) + days * 86400,
        "sub": json.dumps(
            {
                "accountInfoDTO": {"accountId": account_id, "nickname": nickname},
                "accountLoginInfoDTO": {"lastLoginDeviceId": "dev-abc-123", "platform": platform},
            },
            ensure_ascii=False,
        ),
    }
    return "Bearer " + b64({"alg": "HS256"}) + "." + b64(payload) + ".sig123"


class CryptoTest(unittest.TestCase):
    def test_sign_stable(self):
        self.assertEqual(sign("abc", "1700000000000"), sign("abc", "1700000000000"))
        self.assertEqual(len(sign("abc", "1")), 40)

    def test_step_secret_six_layers(self):
        enc = encode_step_secret(12345)
        cur = enc
        for _ in range(6):
            cur = b64_decode(cur)
        self.assertEqual(cur, "12345_salt")

    def test_resolve_steps(self):
        self.assertEqual(resolve_steps("off"), 0)
        self.assertEqual(resolve_steps("18000"), 18000)
        lo, hi = 15000, 25000
        v = resolve_steps("")
        self.assertTrue(lo <= v <= hi)

    def test_clean_and_parse_token(self):
        t = make_jwt()
        self.assertEqual(clean_token("  " + t + "  "), t)
        self.assertEqual(clean_token(t.replace("Bearer ", "")), t)
        self.assertEqual(clean_token("not-a-token"), "")
        info = parse_token(t)
        self.assertTrue(info["valid"])
        self.assertEqual(info["account_id"], "1234567890123456789")
        self.assertEqual(info["device_id"], "dev-abc-123")
        self.assertEqual(info["source_platform"], "MINI")
        self.assertEqual(info["days_left"], 299)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="zeekr-data-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _rec(self, ts, **kw):
        base = {
            "ts": ts,
            "day": store.day_of(ts),
            "t": "08:20",
            "acct": "acc1",
            "name": "W****ce",
            "ok": True,
            "title": "✅ 极氪签到完成",
            "error": "",
            "sign": {"ok": True, "already": False, "streak": "连续签到 7 天", "streak_days": 7},
            "debris": 3,
            "walk": 2811,
            "integral": 0,
            "lottery": 0,
            "tasks": [{"name": "阅读文章", "done": True}],
            "assets": {"energy_total": 811998, "integral_total": 1319},
            "token_exp": "2027-12-22",
            "token_days_left": 300,
        }
        base.update(kw)
        return base

    def test_rebuild_summary_aggregation(self):
        # 固定基准时间（2026-12-30 12:00 CST），避免在跨月/跨年当天运行时上月记录被算进本月
        now = 1798603200
        records = [
            self._rec(now - 86400 * 1, debris=2, walk=1000),
            self._rec(now, debris=3, walk=2811),
            self._rec(now + 60, debris=1, walk=500, sign={"ok": False, "already": False, "streak": "", "streak_days": 0}),
        ]
        store.append_records(self.dir, records)
        s = store.rebuild_summary(self.dir)
        self.assertEqual(len(s["accounts"]), 1)
        a = s["accounts"][0]
        self.assertEqual(a["runs"], 3)
        self.assertEqual(a["signed_days"], 2)
        self.assertEqual(a["month"]["debris"], 6)
        self.assertEqual(a["month"]["walk"], 4311)
        self.assertEqual(a["today"]["debris"], 4)
        self.assertEqual(a["assets"]["energy_total"], 811998)
        self.assertEqual(a["streak_days"], 7)
        self.assertEqual(len(s["history"]), 14)
        self.assertTrue(a["signed_today"])

    def test_mask_name(self):
        self.assertEqual(store.mask_name("Winence"), "W****e")
        self.assertEqual(store.mask_name("李"), "李*")

    def test_empty_data(self):
        s = store.rebuild_summary(self.dir)
        self.assertEqual(s["accounts"], [])
        self.assertEqual(len(s["history"]), 14)


class DailyReportTest(unittest.TestCase):
    """日报 Markdown 排版：分块标题、空行、列表、分隔线，以及 WxPusher 纯文本降级。"""

    SUMMARY = {
        "accounts": [
            {
                "name": "十****）",
                "signed_today": True,
                "streak_days": 7,
                "today": {"debris": 4, "walk": 11804, "integral": 0},
                "month": {"signed_days": 1, "debris": 4, "walk": 11804},
                "assets": {"energy_total": 2113391, "integral_total": 1498},
                "token_days_left": 364,
            }
        ]
    }

    def test_markdown_blocks(self):
        from run import build_daily_text

        extra = [["### 🏬 龙湖天街", "", "- ✅ 小程序：今日已签", "- 账户：珑珠 39"],
                 ["### ✈️ 亚洲万里通", "", "- 里数 359,*** · 有效期至 2027-09-30（还剩 272 天）"]]
        head, text = build_daily_text(self.SUMMARY, [], "2027-01-01", extra)
        self.assertEqual(head, "签到日报 01-01 极氪已签1/1")
        # 三个分块各自成段，用分隔线隔开
        self.assertEqual(text.count("### "), 3)
        self.assertEqual(text.count("\n\n---\n\n"), 3)
        # 小块内部：标题行后必须空一行，列表项单独成行
        self.assertIn("### 🚗 极氪签到\n\n", text)
        self.assertIn("\n- 今日：碎片 4 · 能量 11804g · 极值 0\n- 本月：签到 1 天", text)
        self.assertIn("- 账户：总能量 2113391g · 当前极值 1498", text)
        # 名字里的星号原样保留，整行不加粗（避免与掩码星号冲突）
        self.assertIn("✅ 十****） 已签到（连签 7 天）", text)
        self.assertNotIn("**✅", text)

    def test_plain_fallback(self):
        from zeekr import notify

        md = "### 🚗 极氪签到\n\n✅ 十****） 已签到\n\n- 今日：碎片 4\n\n---\n\n🕐 01-01 07:11"
        plain = notify.to_plain(md)
        self.assertNotIn("###", plain)
        self.assertNotIn("---", plain)
        self.assertIn("🚗 极氪签到", plain)
        self.assertIn("✅ 十****） 已签到", plain)
        self.assertIn("• 今日：碎片 4", plain)


class LonghuTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="longhu-data-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_sign_headers_stable(self):
        from longhu import auth, client

        h = client.sign_headers({})
        self.assertEqual(h["X-Client-Type"], "microApp")
        self.assertEqual(len(h["X-LONGZHU-Sign"]), 32)
        h2 = client.sign_headers({"b": "2", "a": "1", "c": None}, ts="1700000000000")
        self.assertEqual(len(h2["X-LONGZHU-Sign"]), 32)
        self.assertEqual(auth._normalize({"b": "2", "a": "1", "c": None}), "a=1|b=2")
        ah = auth.sign_headers({"buCode": "L00602"}, ts="1")
        self.assertEqual(ah["X-Client-Type"], "app")

    def test_checkin_flow(self):
        from longhu import client

        orig_req, orig_state = client._request, client.sign_state
        try:
            client.sign_state = lambda account, activity_no=client.ACTIVITY_NO: False
            client._request = lambda method, url, headers, body=None, timeout=20: {
                "code": "0000", "data": {"is_popup": 1, "reward_info": [{"reward_num": 5}]}}
            st, msg, reward = client.checkin({"token": "t", "dx_token": "d"})
            self.assertEqual((st, reward), ("ok", 5))

            client._request = lambda *a, **k: {"code": "8040012", "message": "网络故障"}
            st, msg, _ = client.checkin({"token": "t", "dx_token": "d"})
            self.assertEqual(st, "risk")

            client._request = lambda *a, **k: {"code": "0000", "data": {"is_popup": 0}}
            st, msg, _ = client.checkin({"token": "t", "dx_token": "d"})
            self.assertEqual(st, "fail")

            client.sign_state = lambda account, activity_no=client.ACTIVITY_NO: True
            st, msg, _ = client.checkin({"token": "t", "dx_token": "d"})
            self.assertEqual(st, "already")
        finally:
            client._request, client.sign_state = orig_req, orig_state

    def test_update_doc_and_digest(self):
        from longhu import run as lr

        res = {
            "id": "abc1234567", "name": "龙湖会员 138****0000", "refreshed": True,
            "token": "x", "token_note": "",
            "entrances": {"mini": {"status": "ok", "message": "签到成功", "reward": 5},
                          "app": {"status": "risk", "message": "需滑块", "reward": 0}},
            "reward": 5, "profile": {"growth_value": 1200, "level_name": "V2", "balance": 88.5,
                                     "expiring_lz": 0, "phone": "138****0000"},
            "error": "",
        }
        doc = lr.load_doc(self.dir)
        doc = lr.update_doc(doc, res, "2026-12-31")
        lr.save_doc(self.dir, doc)
        # 同日再次运行：已签成功的结果不能被后来的 already 覆盖
        res2 = json.loads(json.dumps(res))
        res2["entrances"]["mini"] = {"status": "already", "message": "今日已签到", "reward": 0}
        res2["reward"] = 0
        doc = lr.update_doc(doc, res2, "2026-12-31")
        lr.save_doc(self.dir, doc)
        d = lr.load_doc(self.dir)
        self.assertEqual(len(d["accounts"]), 1)
        a = d["accounts"][0]
        self.assertEqual(a["history"][0]["mini"], "ok")
        self.assertEqual(a["history"][0]["reward"], 5)
        self.assertEqual(a["balance"], 88.5)
        lines = lr.digest_lines(self.dir, "2026-12-31")
        text = "\n".join(lines)
        self.assertIn("龙湖天街", text)
        self.assertIn("小程序", text)
        self.assertIn("风控拦截", text)
        self.assertIn("珑珠 88.5", text)
        # 没有数据时不产出摘要
        empty = tempfile.mkdtemp(prefix="longhu-empty-")
        try:
            self.assertEqual(lr.digest_lines(empty, "2026-12-31"), [])
        finally:
            shutil.rmtree(empty, ignore_errors=True)


class AsiaMilesTest(unittest.TestCase):
    SAMPLE = (
        "尊敬的 Cai 先生\r\n 会员编号 : 156 XXXX 391\r\n\r\n"
        "您的账户概要\r\n结算截至: 2026年12月23日请按以下的查阅账户资讯\r\n"
        "账户余额\r\n「亚洲万里通」里数\r\n 123,456\r\n"
        "有效期至2027年9月30日 \r\n 于里数到期前累积或兑换里数以延长有效期18个月。\r\n"
    )

    def test_parse_summary_text(self):
        from asia_miles import check as am

        p = am.parse_summary_text(self.SAMPLE)
        self.assertIsNotNone(p)
        self.assertEqual(p["balance"], 123456)
        self.assertEqual(p["expiry"], "2027-09-30")
        self.assertEqual(p["as_of"], "2026-12-23")
        self.assertIn("156", p["member"])
        # 没有有效期或余额的文本不解析
        self.assertIsNone(am.parse_summary_text("您的账户概要 里数 123,456"))

    def test_parse_english_and_missing_as_of(self):
        from asia_miles import check as am

        text = "Account summary\nAsia Miles balance: 88,000\nValid until 30 Sep 2027\n"
        p = am.parse_summary_text(text)
        self.assertIsNotNone(p)
        self.assertEqual(p["balance"], 88000)
        self.assertEqual(p["expiry"], "2027-09-30")
        self.assertEqual(p["as_of"], "")

    def test_mask_balance(self):
        from asia_miles import check as am

        self.assertEqual(am.mask_balance(123456), "123,***")
        self.assertEqual(am.mask_balance(999), "***")
        self.assertEqual(am.mask_balance(0), "0")

    def test_build_doc_and_digest_levels(self):
        from asia_miles import check as am

        parsed = {"balance": 123456, "expiry": "2027-09-30", "as_of": "2026-12-23",
                  "member": "156 XXXX 391", "subject": "您的26年12月账户概要", "mail_date": "2026-12-23"}
        d = tempfile.mkdtemp(prefix="asia-miles-")
        try:
            doc = am.build_doc(parsed, today="2027-01-01")
            self.assertEqual(doc["days_left"], 272)
            self.assertEqual(doc["warn_level"], "normal")
            self.assertEqual(doc["balance_masked"], "123,***")
            am.save_doc(d, doc)
            # 普通：还有 272 天
            lines = am.digest_lines(d, "2027-01-01")
            text = "\n".join(lines)
            self.assertIn("亚洲万里通", text)
            self.assertIn("2027-09-30", text)
            self.assertIn("还剩 272 天", text)
            self.assertNotIn("⚠️", text)
            # 90 天内：标 ⚠️
            lines = am.digest_lines(d, "2027-07-10")
            text = "\n".join(lines)
            self.assertIn("90 天内到期", text)
            self.assertIn("还剩 82 天", text)
            self.assertIn("续期 18 个月", text)
            # 30 天内：标 🚨
            lines = am.digest_lines(d, "2027-09-10")
            self.assertIn("🚨", "\n".join(lines))
            # 已过期
            lines = am.digest_lines(d, "2027-10-05")
            self.assertIn("已过期 5 天", "\n".join(lines))
            # 长期没有新邮件：提示数据陈旧
            lines = am.digest_lines(d, "2027-03-01")
            self.assertIn("没收到新的账户概要邮件", "\n".join(lines))
            # 没有数据时不产出摘要
            empty = tempfile.mkdtemp(prefix="asia-miles-empty-")
            try:
                self.assertEqual(am.digest_lines(empty, "2027-01-01"), [])
            finally:
                shutil.rmtree(empty, ignore_errors=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class HnaMilesTest(unittest.TestCase):
    SAMPLE_HTML = (
        '<div class="myacc_lc"><ul>'
        '<li>消费积分：<font class="red">46103.5</font> <span class="ml10">'
        '已透支积分/透支余额：<font class="red">0/0</font></span></li>'
        '<li>积分有效期：<font class="red">2028-05-20</font></li>'
        '<li>近12个月累积定级积分/定级航段：<font class="red">0.0/0.0</font></li>'
        "</ul></div>"
        '<div><span>您的卡号是：<font class="red">3996305246</font></span>'
        '<span class="ml10">会员等级：<font class="red">金鹏卡</font></span>'
        '<span class="ml10">会龄：<font class="red">11</font>年</span></div>'
    )
    SAMPLE_HISTORY = json.dumps(
        {
            "cid": "3996305246",
            "uQPTransaction": [
                {"date": "11/29/2026 00:00:00", "cDate": "11/29/2026 21:20:02", "name": "乘机", "pointType": "消费积分"},
                {"date": "05/20/2026 16:12:02", "name": "非航产品", "pointType": "消费积分"},
                {"date": "11/29/2026 00:00:00", "name": "乘机", "pointType": "消费积分"},
                {"date": "01/10/2026 00:00:00", "name": "乘机", "pointType": "消费积分"},
            ],
        },
        ensure_ascii=False,
    )

    def test_parse_account(self):
        from hna_miles import check as hm

        p = hm.parse_account(self.SAMPLE_HTML)
        self.assertIsNotNone(p)
        self.assertEqual(p["balance"], 46103.5)
        self.assertEqual(p["expiry"], "2028-05-20")
        self.assertEqual(p["card"], "3996305246")
        self.assertEqual(p["level"], "金鹏卡")
        self.assertEqual(p["member_years"], 11)
        self.assertEqual(p["tier_points_12m"], 0.0)
        # 未登录的页面（只有登录表单）解析不出消费积分
        self.assertIsNone(hm.parse_account("<html><body>会员登录 会员卡号</body></html>"))
        self.assertIsNone(hm.parse_account(""))

    def test_parse_history(self):
        from hna_miles import check as hm

        rows = hm.parse_history(self.SAMPLE_HISTORY)
        # 去重 + 日期倒序
        self.assertEqual([r["date"] for r in rows], ["2026-11-29", "2026-05-20", "2026-01-10"])
        self.assertEqual(rows[0]["label"], "乘机")
        self.assertEqual(rows[1]["label"], "非航产品")
        self.assertEqual(hm.parse_history("not json"), [])
        self.assertEqual(hm.parse_history('{"uQPTransaction": []}'), [])

    def test_mask(self):
        from hna_miles import check as hm

        self.assertEqual(hm.mask_points(46103.5), "46,***")
        self.assertEqual(hm.mask_points(999), "***")
        self.assertEqual(hm.mask_points(0), "0")
        self.assertEqual(hm.mask_card("3996305246"), "3996****46")
        self.assertEqual(hm.mask_card("123"), "")

    def test_build_doc_and_digest(self):
        from hna_miles import check as hm

        parsed = {"balance": 46103.5, "expiry": "2028-05-20", "card": "3996305246",
                  "level": "金鹏卡", "member_years": 11, "tier_points_12m": 0.0, "tier_segments_12m": 0.0}
        hist = hm.parse_history(self.SAMPLE_HISTORY)
        doc = hm.build_doc(parsed, hist, today="2027-01-01")
        self.assertEqual(doc["days_left"], 505)
        self.assertEqual(doc["warn_level"], "normal")
        self.assertEqual(doc["balance_masked"], "46,***")
        self.assertEqual(doc["card_masked"], "3996****46")
        self.assertTrue(doc["session_ok"])
        self.assertEqual(doc["last_change_date"], "2026-11-29")
        self.assertEqual(doc["last_change_label"], "乘机")
        # 公开文档里不能出现完整卡号或姓名
        blob = json.dumps(doc, ensure_ascii=False)
        self.assertNotIn("3996305246", blob)

        d = tempfile.mkdtemp(prefix="hna-miles-")
        try:
            hm.save_doc(d, doc)
            text = "\n".join(hm.digest_lines(d, "2027-01-01"))
            self.assertIn("海航金鹏", text)
            self.assertIn("46,***", text)
            self.assertIn("2028-05-20", text)
            self.assertIn("还剩 505 天", text)
            self.assertIn("2026-11-29", text)
            self.assertNotIn("⚠️", text)
            # 90 天内提示
            text = "\n".join(hm.digest_lines(d, "2028-03-15"))
            self.assertIn("⚠️", text)
            self.assertIn("还剩 66 天", text)
            # 30 天内重点提示
            self.assertIn("🚨", "\n".join(hm.digest_lines(d, "2028-04-25")))
            # 已过期
            self.assertIn("已过期", "\n".join(hm.digest_lines(d, "2028-06-01")))
            # 长期没更新
            self.assertIn("天未更新海航数据", "\n".join(hm.digest_lines(d, "2027-03-01")))
            # 会话失效：保留旧余额并提示
            hm.mark_session_invalid(d)
            text = "\n".join(hm.digest_lines(d, "2027-01-02"))
            self.assertIn("登录会话已失效", text)
            self.assertIn("46,***", text)
            self.assertFalse(hm.load_doc(d)["session_ok"])
            # 没有数据时不产出摘要
            empty = tempfile.mkdtemp(prefix="hna-miles-empty-")
            try:
                self.assertEqual(hm.digest_lines(empty, "2027-01-01"), [])
            finally:
                shutil.rmtree(empty, ignore_errors=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
