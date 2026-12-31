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
        now = int(time.time())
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
