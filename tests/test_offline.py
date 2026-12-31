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


if __name__ == "__main__":
    unittest.main(verbosity=2)
