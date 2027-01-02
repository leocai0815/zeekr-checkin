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
    SAMPLE_TEXT = (
        "金鹏俱乐部 7月电子对账单\n"
        "您的账户详情\n"
        "会员姓名： 某某先生\n"
        "会员级别： 红卡\n"
        "账单日期： 2026-07-31\n"
        "可用消费积分 46103.50 积分\n"
        "消费积分余额 46103.50 积分\n"
        "当月累积消费积分 0.00 积分\n"
        "当月定级积分 0.00\n"
        "当月定级航段 0.00 次\n"
        "当月使用消费积分 0.00 积分\n"
        "积分有效期至 2028-05-20\n"
    )

    def test_parse_statement(self):
        from hna_miles import check as hm

        p = hm.parse_statement_text(self.SAMPLE_TEXT)
        self.assertIsNotNone(p)
        self.assertEqual(p["balance"], 46103.5)
        self.assertEqual(p["statement_date"], "2026-07-31")
        self.assertEqual(p["level"], "红卡")
        self.assertEqual(p["month_earned"], 0.0)
        self.assertEqual(p["month_used"], 0.0)
        self.assertEqual(p["tier_points"], 0.0)
        self.assertEqual(p["tier_segments"], 0.0)
        self.assertEqual(p["expiry"], "2028-05-20")
        # 不是对账单的邮件解析不出来
        self.assertIsNone(hm.parse_statement_text("会员登录 会员卡号 3996"))
        self.assertIsNone(hm.parse_statement_text(""))

    def test_parse_statement_without_expiry(self):
        from hna_miles import check as hm

        p = hm.parse_statement_text("消费积分余额 46103.50 积分 账单日期：2026-07-31 会员级别：红卡")
        self.assertEqual(p["balance"], 46103.5)
        self.assertEqual(p["expiry"], "")

    def test_mask(self):
        from hna_miles import check as hm

        self.assertEqual(hm.mask_points(46103.5), "46,***")
        self.assertEqual(hm.mask_points(999), "***")
        self.assertEqual(hm.mask_points(0), "0")
        self.assertEqual(hm.mask_card("3996305246"), "3996****46")
        self.assertEqual(hm.mask_card("123"), "")

    def test_build_doc_and_digest(self):
        from hna_miles import check as hm
        from datetime import datetime

        parsed = hm.parse_statement_text(self.SAMPLE_TEXT)
        prev = {"expiry": "2028-05-20", "card_masked": "3996****46", "statement_date": "2026-06-30"}
        doc = hm.build_doc(parsed, prev, today="2027-01-01")
        # 有效期沿用上次已知值（对账单不含有效期也没关系）
        self.assertEqual(doc["expiry"], "2028-05-20")
        self.assertEqual(doc["days_left"], 505)
        self.assertEqual(doc["warn_level"], "normal")
        self.assertEqual(doc["balance_masked"], "46,***")
        self.assertEqual(doc["card_masked"], "3996****46")
        self.assertEqual(doc["statement_date"], "2026-07-31")
        self.assertEqual(doc["source"], "mail")
        # 公开文档里不能出现完整卡号或姓名
        blob = json.dumps(doc, ensure_ascii=False)
        self.assertNotIn("3996305246", blob)
        self.assertNotIn("某某", blob)

        d = tempfile.mkdtemp(prefix="hna-miles-")
        try:
            hm.save_doc(d, doc)
            text = "\n".join(hm.digest_lines(d, "2027-01-01"))
            self.assertIn("海航金鹏", text)
            self.assertIn("46,***", text)
            self.assertIn("2028-05-20", text)
            self.assertIn("还剩 505 天", text)
            self.assertIn("2026-07-31", text)
            self.assertIn("未收到新账单", text)
            self.assertNotIn("⚠️", text)
            # 90 天内提示
            text = "\n".join(hm.digest_lines(d, "2028-03-15"))
            self.assertIn("⚠️", text)
            self.assertIn("还剩 66 天", text)
            # 30 天内重点提示
            self.assertIn("🚨", "\n".join(hm.digest_lines(d, "2028-04-25")))
            # 已过期
            self.assertIn("已过期", "\n".join(hm.digest_lines(d, "2028-06-01")))
            # 很久没执行核对（每 10 天一次，30 天以上才提示）
            self.assertIn("天没执行海航核对", "\n".join(hm.digest_lines(d, "2027-03-01")))
            # 没读到新对账单：只刷新核对时间，余额/有效期不变
            hm.mark_checked_no_mail(d, now=datetime(2027, 1, 11, 8, 0, 0))
            fresh = hm.load_doc(d)
            self.assertEqual(fresh["checked_at"], "2027-01-11 08:00:00")
            self.assertEqual(fresh["balance_masked"], "46,***")
            self.assertEqual(fresh["expiry"], "2028-05-20")
            # 没有数据时不产出摘要
            empty = tempfile.mkdtemp(prefix="hna-miles-empty-")
            try:
                self.assertEqual(hm.digest_lines(empty, "2027-01-01"), [])
            finally:
                shutil.rmtree(empty, ignore_errors=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class HsbcTest(unittest.TestCase):
    EN_TX = (
        "HSBC Credit Card Transaction Notification\n"
        "Dear Customer\n"
        "We have recorded the following card-not-present* transaction:\n"
        "Credit card number\nEnding with 1235\n"
        "Merchant\nMEITUAN\n"
        "Date\n31 Dec\n"
        "Amount\nCNY151.91\n"
        "* Card-not-present transactions refer to credit card payments without presenting physical\n"
        "card or digital wallet.\n"
        "滙豐信用卡交易通知\n"
        "我們記錄到一筆無卡*交易，詳情如下：\n"
        "信用卡號碼\n結尾數字 1235\n"
        "商戶\n美團\n"
        "日期\n12月31日\n"
        "金額\nCNY151.91\n"
    )
    ZH_TX = (
        "我們記錄到一筆無卡*交易，詳情如下：\n"
        "信用卡號碼\n結尾數字 1235\n"
        "商戶\nPINDUODUO PLATFORM\n"
        "日期\n7 Dec\n"
        "金額\nCNY16.38\n"
    )

    def test_parse_tx(self):
        from hsbc import check as hc

        p = hc.parse_tx_text(self.EN_TX)
        self.assertIsNotNone(p)
        self.assertEqual(p["merchant"], "MEITUAN")
        self.assertEqual((p["month"], p["day"]), (12, 31))
        self.assertEqual(p["currency"], "CNY")
        self.assertEqual(p["amount"], 151.91)
        self.assertEqual(p["card_last4"], "1235")

        p = hc.parse_tx_text(self.ZH_TX)
        self.assertEqual(p["merchant"], "PINDUODUO PLATFORM")
        self.assertEqual(p["amount"], 16.38)

        # 中文日期写法
        self.assertEqual(hc.parse_tx_date("12月7日"), (12, 7))
        # 不是交易通知的邮件、缺字段的正文都解析不出来
        self.assertIsNone(hc.parse_tx_text("Fund transfer credit advice Ref: [DCV40812829]"))
        self.assertIsNone(hc.parse_tx_text("卡 not-present Merchant Date Amount"))
        self.assertIsNone(hc.parse_tx_text(""))

    def test_classify_and_year(self):
        from hsbc import check as hc
        from datetime import datetime

        self.assertEqual(hc.classify_tags("MEITUAN"), ["dining", "applepay"])
        self.assertEqual(hc.classify_tags("美团"), ["dining", "applepay"])
        self.assertEqual(hc.classify_tags("PINDUODUO PLATFORM"), ["applepay"])
        # 电子钱包按条款不计入返现
        self.assertEqual(hc.classify_tags("Alipay"), ["other", "ewallet"])
        self.assertEqual(hc.classify_tags("Tenpay Technology Co"), ["other", "ewallet"])
        self.assertEqual(hc.classify_tags("WeChat Pay"), ["other", "ewallet"])
        self.assertTrue(hc.is_ewallet({"merchant": "Alipay", "tags": ["other"]}))
        self.assertFalse(hc.is_ewallet({"merchant": "MEITUAN", "tags": ["dining", "applepay"]}))
        # 只有旧 category 字段的交易也能读
        self.assertEqual(hc.tx_tags({"category": "dining"}), ["dining"])
        # 12 月 31 日的交易，邮件 1 月 1 日才到 → 仍算上一年
        self.assertEqual(hc.resolve_tx_date(12, 31, datetime(2027, 1, 1, 0, 5)), "2026-12-31")
        self.assertEqual(hc.resolve_tx_date(1, 1, datetime(2027, 1, 1, 0, 5)), "2027-01-01")
        self.assertEqual(hc.resolve_tx_date(31, 12, datetime(2026, 12, 31, 23, 59)), "")

    def _txs(self):
        from hsbc import check as hc

        rows = [
            ("2027-01-01", "MEITUAN", "dining", 500.00),
            ("2027-01-02", "Alipay", "other", 800.00),
            ("2027-01-03", "PINDUODUO PLATFORM", "applepay", 1000.00),
            ("2027-01-04", "PINDUODUO PLATFORM", "applepay", 2500.00),
            ("2027-01-05", "MEITUAN", "dining", 300.00),
            ("2027-01-06", "PINDUODUO PLATFORM", "applepay", 500.00),
        ]
        out = []
        for i, (day, merchant, cat, amt) in enumerate(rows):
            out.append({
                "date": day, "merchant": merchant,
                "category": hc.classify_tags(merchant)[0], "tags": hc.classify_tags(merchant),
                "currency": "CNY",
                "amount": amt, "card_last4": "1235", "mail_ts": 1000 + i,
                "mail_date": day + " 12:00", "uid": i + 1,
            })
        return out

    def test_progress_simulation(self):
        from hsbc import check as hc

        txs = self._txs()
        months = {
            "2026-12": {"count": 1, "total": 1000.0},
            "2027-01": {"count": 6, "total": 5600.0, "eligible": 4800.0},
        }
        prog = hc.compute_progress(txs, "2027-01", months)
        pm = prog["pulse_mobile"]
        self.assertTrue(pm["qualified"])
        self.assertEqual(pm["spent"], 4800.0)  # Apple Pay 本月合计（两笔美团 + 三笔拼多多）
        self.assertEqual(pm["eligible_spent"], 4800.0)  # 合资格签账（剔除支付宝 800）
        self.assertEqual(pm["earned_rc"], 20.8)  # 达标后美团 300 + 拼多多 500，各 2.6%
        self.assertEqual(pm["remaining"], 0.0)
        self.assertEqual(pm["remaining_to_cap"], round((100 - 20.8) / 0.026, 2))
        # 按 100 RC 月上限倒算：计奖消费 = 100 / 2.6%，已刷 + 还可刷 = 共需刷
        self.assertEqual(pm["cap_reward_spend"], round(100 / hc.PULSE_MOBILE_RATE, 2))
        self.assertEqual(pm["spend_to_cap"], round((100 - 20.8) / 0.026, 2))
        self.assertEqual(pm["cap_total_spend"], round(4800.0 + (100 - 20.8) / 0.026, 2))

        din = prog["inland_dining"]
        self.assertTrue(din["qualified"])
        self.assertEqual(din["inland_spent"], 4800.0)  # 电子钱包 800 不计入门槛
        self.assertEqual(din["ewallet_spent"], 800.0)
        self.assertEqual(din["dining_spent"], 800.0)
        # 条款是「当月合资格签账满 1,200 后，当中的合资格餐饮签账享 3%」→ 当月全部餐饮都计
        self.assertEqual(din["earned_rc"], 24.0)  # 800 × 3%
        self.assertEqual(din["remaining_dining_to_cap"], round((80 - 24) / 0.03, 2))
        self.assertEqual(din["cap_reward_spend"], round(80 / hc.INLAND_DINING_RATE, 2))
        self.assertEqual(din["spend_to_cap"], round((80 - 24) / 0.03, 2))
        self.assertEqual(din["cap_total_spend"], round(4800.0 + (80 - 24) / 0.03, 2))

        # 基础奖赏 0.4%：全部 CNY 签账（含电子钱包）5,600 × 0.4% = 22.4
        self.assertEqual(prog["base_reward"]["spend"], 5600.0)
        self.assertEqual(prog["base_reward"]["earned_rc"], 22.4)
        self.assertEqual(prog["month_total_rc"], 67.2)  # 22.4 + 20.8 + 24

        an = prog["annual_5x"]
        self.assertEqual(an["spent_cny"], 5800.0)  # 2026-12 旧数据按 total 1000 + 本月 eligible 4800
        self.assertEqual(an["spent_hkd"], round(5800.0 * hc.CNY_TO_HKD, 0))
        self.assertEqual(an["remaining_hkd"], round(hc.ANNUAL_5X_CAP_HKD - 5800.0 * hc.CNY_TO_HKD, 0))
        self.assertEqual(an["earned_rc"], round(5800.0 * hc.CNY_TO_HKD * hc.ANNUAL_5X_RATE, 2))
        self.assertEqual(an["cap_rc"], 2000.0)  # 100,000 × 2%

        # 都没达标时：剩余额度 = 门槛 - 已刷
        only = hc.compute_progress(
            [{"date": "2027-01-01", "merchant": "MEITUAN", "category": "dining",
              "tags": ["dining", "applepay"], "currency": "CNY",
              "amount": 300.0, "card_last4": "1235", "mail_ts": 1, "uid": 1}],
            "2027-01", {},
        )
        self.assertFalse(only["pulse_mobile"]["qualified"])
        self.assertEqual(only["pulse_mobile"]["spent"], 300.0)      # 美团也算 Apple Pay
        self.assertEqual(only["pulse_mobile"]["remaining"], 2700.0)
        self.assertIsNone(only["pulse_mobile"]["remaining_to_cap"])
        # 未过门槛时倒算上限：门槛差额 + 100 RC 对应的计奖消费
        self.assertEqual(
            only["pulse_mobile"]["spend_to_cap"],
            round(2700.0 + 100 / hc.PULSE_MOBILE_RATE, 2),
        )
        self.assertEqual(
            only["pulse_mobile"]["cap_total_spend"],
            round(300.0 + 2700.0 + 100 / hc.PULSE_MOBILE_RATE, 2),
        )
        self.assertFalse(only["inland_dining"]["qualified"])
        self.assertEqual(only["inland_dining"]["remaining"], 900.0)
        self.assertIsNone(only["inland_dining"]["remaining_dining_to_cap"])
        self.assertEqual(
            only["inland_dining"]["spend_to_cap"],
            round(900.0 + 80 / hc.INLAND_DINING_RATE, 2),
        )
        self.assertEqual(only["inland_dining"]["earned_rc"], 0.0)

        # 电子钱包不算合资格签账：美团 500 + 支付宝 800 不满 1,200，不达标
        ewallet_only = hc.compute_progress(
            [
                {"date": "2027-01-01", "merchant": "MEITUAN", "tags": ["dining", "applepay"],
                 "currency": "CNY", "amount": 500.0, "mail_ts": 1, "uid": 1},
                {"date": "2027-01-02", "merchant": "Alipay", "tags": ["other", "ewallet"],
                 "currency": "CNY", "amount": 800.0, "mail_ts": 2, "uid": 2},
            ],
            "2027-01", {},
        )
        self.assertFalse(ewallet_only["inland_dining"]["qualified"])
        self.assertEqual(ewallet_only["inland_dining"]["inland_spent"], 500.0)
        self.assertEqual(ewallet_only["inland_dining"]["remaining"], 700.0)
        self.assertEqual(ewallet_only["inland_dining"]["earned_rc"], 0.0)
        self.assertEqual(ewallet_only["pulse_mobile"]["eligible_spent"], 500.0)
        self.assertEqual(ewallet_only["pulse_mobile"]["remaining"], 2500.0)

        # 餐饮 3% 是「当月达标后、当月合资格餐饮都计」：先餐饮 500 后其他达标 800 → 餐饮 500 计 3% = 15
        retro = hc.compute_progress(
            [
                {"date": "2027-01-01", "merchant": "MEITUAN", "tags": ["dining", "applepay"],
                 "currency": "CNY", "amount": 500.0, "mail_ts": 1, "uid": 1},
                {"date": "2027-01-02", "merchant": "HZSCZJ", "tags": ["other"],
                 "currency": "CNY", "amount": 800.0, "mail_ts": 2, "uid": 2},
            ],
            "2027-01", {},
        )
        self.assertTrue(retro["inland_dining"]["qualified"])
        self.assertEqual(retro["inland_dining"]["dining_spent"], 500.0)
        self.assertEqual(retro["inland_dining"]["earned_rc"], 15.0)

        # 外币交易不计入人民币汇总
        usd = hc.compute_progress(
            [{"date": "2027-01-01", "merchant": "MEITUAN", "category": "dining", "currency": "USD",
              "amount": 100.0, "card_last4": "1235", "mail_ts": 1, "uid": 1}],
            "2027-01", {},
        )
        self.assertEqual(usd["inland_dining"]["inland_spent"], 0.0)

    def test_build_doc_and_digest(self):
        from hsbc import check as hc

        txs = self._txs()
        prev = {"card_last4": "1235", "months": {"2026-12": {"count": 2, "total": 1000.0}}}
        from datetime import datetime

        doc = hc.build_doc(txs, today="2027-01-06", now=datetime(2027, 1, 6, 21, 0, 0), prev=prev)
        self.assertEqual(doc["month"], "2027-01")
        self.assertEqual(doc["count"], 6)
        self.assertEqual(doc["total"], 5600.0)
        self.assertEqual(doc["categories"]["dining"], {"amount": 800.0, "count": 2})
        self.assertEqual(doc["categories"]["applepay"], {"amount": 4800.0, "count": 5})  # 含两笔美团
        self.assertEqual(doc["categories"]["other"], {"amount": 800.0, "count": 1})
        self.assertEqual(doc["card_last4"], "1235")
        self.assertEqual(doc["eligible_total"], 4800.0)
        self.assertEqual(doc["ewallet_total"], 800.0)
        self.assertEqual(doc["months"]["2026-12"], {"count": 2, "total": 1000.0})
        self.assertEqual(doc["months"]["2027-01"], {"count": 6, "total": 5600.0, "eligible": 4800.0})
        self.assertEqual(doc["source"], "mail")
        # 公开文档不能出现单笔交易/原文商户名/完整卡号
        blob = json.dumps(doc, ensure_ascii=False)
        for bad in ("MEITUAN", "PINDUODUO", "Alipay", "merchant"):
            self.assertNotIn(bad, blob)

        d = tempfile.mkdtemp(prefix="hsbc-")
        try:
            hc.save_doc(d, doc)
            text = "\n".join(hc.digest_lines(d, "2027-01-06"))
            self.assertIn("汇丰 Pulse", text)
            self.assertIn("已记 6 笔共 ¥5,600.00", text)
            self.assertIn("餐饮 ¥800.00", text)
            self.assertIn("Apple Pay ¥4,800.00", text)
            self.assertIn("美团两边都算", text)
            self.assertIn("合资格签账 ¥4,800.00（已剔除电子钱包 ¥800.00", text)
            self.assertIn("基础奖赏 0.4%：约 22.4 RC", text)
            self.assertIn("已过 ¥3,000 门槛 ✅", text)
            self.assertIn("已过 ¥1,200 门槛 ✅", text)
            self.assertIn("已赚 20.8 RC", text)
            self.assertIn("已赚 24 RC", text)  # 800 × 3%（达标后当月餐饮全计）
            # 按每月上限倒算刷卡上限与剩余
            self.assertIn("月上限 100 RC 倒算共需合资格签账 ¥7,846.15", text)
            self.assertIn("达标后还可刷 Apple Pay ¥3,046.15", text)
            self.assertIn("月上限 80 RC 倒算需当月餐饮共 ¥2,666.67（达标后全计），还可刷餐饮 ¥1,866.67", text)
            self.assertIn("最红自主 5X（赏世界 2%）", text)
            self.assertIn("已赚 125.28 RC / 上限 2,000 RC", text)
            self.assertIn("本月预计返现约 67.2 RC（基础 22.4 + 特别奖赏 20.8 + 餐饮 24；年度 5X 另计）", text)
            self.assertIn("注意：三项优惠都须先在 Reward+ 登记", text)
            self.assertNotIn("⚠️", text)

            # 还没达标时的摘要：给出「还差多少」
            early_txs = [
                {"date": "2027-01-03", "merchant": "PINDUODUO PLATFORM", "category": "applepay",
                 "tags": ["applepay"],
                 "currency": "CNY", "amount": 1000.0, "card_last4": "1235", "mail_ts": 1, "uid": 1},
                {"date": "2027-01-03", "merchant": "Alipay", "category": "other", "tags": ["other"],
                 "currency": "CNY", "amount": 150.0, "card_last4": "1235", "mail_ts": 2, "uid": 2},
            ]
            early = hc.build_doc(
                early_txs, today="2027-01-03", now=datetime(2027, 1, 3, 21, 0, 0),
                prev={"card_last4": "1235", "months": {}},
            )
            hc.save_doc(d, early)
            text = "\n".join(hc.digest_lines(d, "2027-01-03"))
            self.assertIn("还差 ¥2,000.00", text)  # 合资格签账已 1000，门槛 3000
            self.assertIn("还差 ¥200.00", text)    # 合资格签账已 1000（支付宝 150 不计），门槛 1200
            self.assertIn("月上限 100 RC 倒算共需合资格签账 ¥6,846.15，还需 ¥5,846.15", text)
            self.assertIn("月上限 80 RC 倒算需当月餐饮共 ¥2,666.67（达标后全计），合计还需刷 ¥2,866.67", text)
            self.assertIn("本月预计返现约 4.6 RC（基础 4.6 + 特别奖赏 0 + 餐饮 0；年度 5X 另计）", text)
            self.assertNotIn("⚠️", text)

            # 跨月没刷新：提示数据停在旧月份
            text = "\n".join(hc.digest_lines(d, "2027-02-01"))
            self.assertIn("本月还没刷新", text)
            # 超过 3 天没刷新：提示
            text = "\n".join(hc.digest_lines(d, "2027-01-10"))
            self.assertIn("天没刷新汇丰流水", text)

            # 没有数据时不产出摘要
            empty = tempfile.mkdtemp(prefix="hsbc-empty-")
            try:
                self.assertEqual(hc.digest_lines(empty, "2027-01-01"), [])
            finally:
                shutil.rmtree(empty, ignore_errors=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class ZeekrAssetsTest(unittest.TestCase):
    """领取后余额刷新：快照不能停在「领之前」。"""

    def test_refresh_assets_overwrites_preclaim_snapshot(self):
        from unittest import mock
        from zeekr.core import API, OK_CODE, ZeekrCheckin

        eng = ZeekrCheckin("dummy-token")
        eng.account_id = "acc1"
        eng.assets_snapshot = {"energy_total": 100, "integral_total": 1498}

        def fake_post(path, body=None, timeout=20):
            if path == API["uncollected"]:
                return {"code": OK_CODE, "data": {"totalVal": 150, "integralTotalVal": 0}}
            if path == API["userHome"]:
                return {"code": OK_CODE, "data": {"zeekr": 1499}}
            return {"code": "x"}

        with mock.patch.object(eng, "post", side_effect=fake_post):
            eng.refresh_assets()
        self.assertEqual(eng.assets_snapshot, {"energy_total": 150, "integral_total": 1499})

    def test_refresh_assets_keeps_old_values_on_failure(self):
        from unittest import mock
        from zeekr.core import ZeekrCheckin

        eng = ZeekrCheckin("dummy-token")
        eng.account_id = "acc1"
        eng.assets_snapshot = {"energy_total": 100, "integral_total": 1498}
        with mock.patch.object(eng, "post", side_effect=RuntimeError("network")):
            eng.refresh_assets()
        self.assertEqual(eng.assets_snapshot, {"energy_total": 100, "integral_total": 1498})


class LonghuRetryTest(unittest.TestCase):
    """风控时滑块失败/重试仍被拦：应换新题继续，最多 3 轮。"""

    def test_risk_retries_until_captcha_passes(self):
        from unittest import mock
        from longhu import client, run as lr

        calls = []
        solved = [("", "POSITION_MISMATCH"), ("stale-token:dev", "ok"), ("fresh-token:dev", "ok")]

        def fake_checkin(account, activity_no=client.ACTIVITY_NO, label="", captcha_token=""):
            calls.append(captcha_token)
            if captcha_token == "fresh-token:dev":
                return "ok", "签到成功", 10
            return "risk", "网络故障，请稍后再试（code=8040012）", 0

        account = {"token": "t" * 32, "dx_token": "dev", "name": ""}
        with mock.patch.object(lr.client, "ACTIVITIES", (client.ACTIVITIES[1],)), \
                mock.patch.object(lr.client, "refresh_token", return_value=(True, account["token"])), \
                mock.patch.object(lr.client, "checkin", side_effect=fake_checkin), \
                mock.patch.object(lr.client, "fetch_profile", return_value={}), \
                mock.patch.object(lr, "_auto_captcha", side_effect=solved):
            res = lr.run_account(account)

        self.assertEqual(res["entrances"]["app"]["status"], "ok")
        self.assertEqual(calls, ["", "stale-token:dev", "fresh-token:dev"])

    def test_risk_gives_up_after_three_rounds(self):
        from unittest import mock
        from longhu import client, run as lr

        account = {"token": "t" * 32, "dx_token": "dev", "name": ""}
        with mock.patch.object(lr.client, "ACTIVITIES", (client.ACTIVITIES[1],)), \
                mock.patch.object(lr.client, "refresh_token", return_value=(True, account["token"])), \
                mock.patch.object(lr.client, "checkin", return_value=("risk", "code=8040012", 0)) as ck, \
                mock.patch.object(lr.client, "fetch_profile", return_value={}), \
                mock.patch.object(lr, "_auto_captcha", return_value=("", "POSITION_MISMATCH")) as ac:
            res = lr.run_account(account)

        self.assertEqual(res["entrances"]["app"]["status"], "risk")
        self.assertEqual(ck.call_count, 1)  # 一次也没拿到滑块 token，只发了一次签到
        self.assertEqual(ac.call_count, 3)  # 三轮换新题


if __name__ == "__main__":
    unittest.main(verbosity=2)
