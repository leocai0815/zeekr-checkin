# -*- coding: utf-8 -*-
"""龙湖账号登录工具（本机一次性运行，用于换取 token 与设备指纹）

用法：
  python longhu/login.py prepare 180xxxxxxxx     # 1. 按手机号签一份独立设备指纹（存 .longhu_login.json）
  python longhu/login.py send [--risk-token X:Y] # 2. 发短信验证码；若返回 909001 需带滑块凭证重发
  python longhu/login.py verify 123456           # 3. 用验证码换 token（并打印结果）

说明：登录接口要求三步使用同一份设备指纹；验证码 5 分钟内有效。
      工具只在本机运行，状态文件 .longhu_login.json 已在 .gitignore 中排除。
"""

import argparse
import hashlib
import json
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from longhu import auth, client, dxrisk  # noqa: E402

STATE = os.path.join(ROOT, ".longhu_login.json")


def _load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(state):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


def pick_profile(mobile):
    keys = list(dxrisk.PROFILE_KEYS)
    digest = hashlib.sha256(("dx-profile:" + mobile).encode()).digest()
    return keys[digest[0] % len(keys)]


def cmd_prepare(args):
    mobile = args.mobile.strip()
    state = _load()
    if state.get("mobile") == mobile and state.get("fingerprint") and not args.refresh:
        print("沿用已有指纹（%s）：%s..." % (state.get("profile"), state["fingerprint"][:16]))
        return 0
    profile = pick_profile(mobile)
    res = dxrisk.issue("%s:%s" % (mobile, uuid.uuid4().hex), timeout=20, profile=profile)
    fp = (res.get("token") or "").strip()
    if not fp:
        print("设备指纹签发失败：%s" % res)
        return 1
    state = {"mobile": mobile, "profile": profile, "fingerprint": fp, "at": time.time(),
             "risk_token": "", "token": ""}
    _save(state)
    print("已签发设备指纹：profile=%s len=%d %s..." % (profile, len(fp), fp[:16]))
    return 0


def cmd_send(args):
    state = _load()
    if not state.get("fingerprint"):
        print("请先执行 prepare <手机号>")
        return 1
    risk = (args.risk_token or "").strip()
    if not risk and state.get("risk_token") and args.reuse_risk:
        risk = state["risk_token"]
    try:
        data = auth.send_sms_code(state["mobile"], state["fingerprint"], risk)
    except auth.LoginError as exc:
        payload = {"ok": False, "code": exc.extra_code or exc.code, "message": exc.message,
                   "need_captcha": exc.extra_code == "909001"}
        print(json.dumps(payload, ensure_ascii=False))
        return 2 if payload["need_captcha"] else 1
    state["risk_token"] = risk
    state["sent_at"] = time.time()
    _save(state)
    print(json.dumps({"ok": True, "message": "验证码已发送", "data": data}, ensure_ascii=False))
    return 0


def cmd_verify(args):
    state = _load()
    if not state.get("fingerprint"):
        print("请先执行 prepare <手机号>")
        return 1
    try:
        data = auth.login_by_code(state["mobile"], args.code.strip(), state["fingerprint"])
    except auth.LoginError as exc:
        print(json.dumps({"ok": False, "code": exc.extra_code or exc.code, "message": exc.message},
                         ensure_ascii=False))
        return 1
    token = (data.get("token") or "").strip()
    state["token"] = token
    state["lmid"] = data.get("lmid") or data.get("lmId") or ""
    state["token_at"] = time.time()
    _save(state)
    out = {"ok": bool(token), "token_len": len(token), "lmid": state["lmid"],
           "isNew": data.get("isNew")}
    if token:
        try:
            prof = client.fetch_profile({"token": token})
            out["profile"] = prof
        except Exception as exc:  # noqa: BLE001
            out["profile_error"] = str(exc)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if token else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="龙湖账号登录工具")
    sub = ap.add_subparsers(dest="cmd")

    p1 = sub.add_parser("prepare", help="签发设备指纹")
    p1.add_argument("mobile")
    p1.add_argument("--refresh", action="store_true", help="强制重新签发新指纹")
    p1.set_defaults(func=cmd_prepare)

    p2 = sub.add_parser("send", help="发送短信验证码")
    p2.add_argument("--risk-token", default="", help="顶象滑块凭证 <token>:<指纹>")
    p2.add_argument("--reuse-risk", action="store_true")
    p2.set_defaults(func=cmd_send)

    p3 = sub.add_parser("verify", help="提交验证码换 token")
    p3.add_argument("code")
    p3.set_defaults(func=cmd_verify)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
