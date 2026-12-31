#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极氪自动签到 · 引擎入口（GitHub Actions 调用）

用法：
  python run.py                      # 全流程（签到+步数+任务+领取）
  python run.py --mode claim         # 只领取（补领延迟入账奖励）
  python run.py --mode sign          # 只签到做任务
  python run.py --jitter-max 12      # 启动前随机等待 0~12 分钟（防固定时间特征）
  python run.py --tag 早间场          # 只影响通知/日志里的场次标签

环境变量（GitHub Secrets）：
  ZEEKR_TOKEN   单个账号的 Bearer Token
  ZEEKR_TOKENS  多个账号，一行一个（优先于 ZEEKR_TOKEN）
  WXPUSHER_SPT  WxPusher 推送 SPT（可选，不填则不推送）
"""

import argparse
import os
import random
import re
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from zeekr import notify, store  # noqa: E402
from zeekr.core import ZeekrCheckin  # noqa: E402
from zeekr.crypto import clean_token, parse_token  # noqa: E402


def collect_tokens():
    """收集要执行的所有 Token：ZEEKR_TOKENS > ZEEKR_TOKEN > ZEEKR_TOKEN_1..9。"""
    raw_items = []
    multi = os.environ.get("ZEEKR_TOKENS", "")
    if multi.strip():
        raw_items.extend(multi.split())
    single = os.environ.get("ZEEKR_TOKEN", "")
    if single.strip():
        raw_items.append(single)
    for i in range(1, 10):
        v = os.environ.get("ZEEKR_TOKEN_%d" % i, "")
        if v.strip():
            raw_items.append(v)
    tokens, seen = [], set()
    for raw in raw_items:
        t = clean_token(raw)
        if t and t not in seen:
            seen.add(t)
            tokens.append(t)
    return tokens


def streak_days_of(text):
    m = re.search(r"(\d+)", str(text or ""))
    return int(m.group(1)) if m else 0


def run_one(token, mode, tag=""):
    info = parse_token(token)
    acct = store.account_key(info.get("account_id") or "", token)

    def on_log(entry):
        print("  [%s] %s" % (entry.get("t", ""), entry.get("text", "")))

    print("\n===== 账号 %s（%s）=====" % (acct, "小程序身份" if str(info.get("source_platform")).upper() == "MINI" else "H5/App 身份"))
    engine = ZeekrCheckin(token, mode=mode, tag=tag, on_log=on_log)
    res = engine.run()

    now_ts = int(time.time())
    sign = res.get("sign") or {}
    claim = res.get("claim") or {}
    rec = {
        "ts": now_ts,
        "day": store.day_of(now_ts),
        "t": datetime.fromtimestamp(now_ts, store.CST).strftime("%H:%M"),
        "acct": acct,
        "name": store.mask_name(info.get("nickname") or res.get("nickname") or "极氪车友"),
        "platform": str(info.get("source_platform") or ""),
        "mode": mode,
        "tag": tag,
        "ok": bool(res.get("ok")),
        "title": res.get("title") or "",
        "error": res.get("error") or "",
        "sign": {
            "ok": bool(sign.get("ok")),
            "already": bool(sign.get("already")),
            "streak": sign.get("streak") or "",
            "streak_days": streak_days_of(sign.get("streak")),
        }
        if sign
        else None,
        "steps": res.get("steps") or 0,
        "debris": claim.get("debris") or 0,
        "walk": claim.get("walk") or 0,
        "integral": claim.get("integral") or 0,
        "lottery": claim.get("lottery") or 0,
        "tasks": res.get("tasks") or [],
        "conclusion": res.get("conclusion") or "",
        "assets": res.get("assets"),
        "token_exp": datetime.fromtimestamp(info["exp_ms"] / 1000, store.CST).strftime("%Y-%m-%d")
        if info.get("exp_ms")
        else "",
        "token_days_left": info.get("days_left"),
        "duration": res.get("duration") or 0,
    }
    return rec


def build_notify_text(records, mode, tag):
    mode_name = {"all": "全流程", "sign": "只签到", "claim": "只领取"}.get(mode, mode)
    ok_n = sum(1 for r in records if r["ok"])
    head = "极氪签到 · %s%s · %d/%d 成功" % (tag + " · " if tag else "", mode_name, ok_n, len(records))
    lines = [head]
    for r in records:
        status = "✅" if r["ok"] else "❌"
        extra = []
        if r["sign"] and r["sign"].get("ok"):
            extra.append("已签到" if r["sign"].get("already") else "签到成功")
            if r["sign"].get("streak_days"):
                extra.append("连签%d天" % r["sign"]["streak_days"])
        gains = []
        if r["debris"]:
            gains.append("碎片+%d" % r["debris"])
        if r["walk"]:
            gains.append("能量+%dg" % r["walk"])
        if r["integral"]:
            gains.append("极值+%d" % r["integral"])
        lines.append(
            "%s %s %s%s"
            % (status, r["name"], " ".join(extra), (" · " + " ".join(gains)) if gains else "")
        )
        if r["error"]:
            lines.append("   原因：%s" % r["error"])
        if r.get("token_days_left") is not None and r["token_days_left"] < 7:
            lines.append("   ⚠️ Token 剩余 %s 天，请尽快更新" % r["token_days_left"])
    lines.append("时间：%s" % datetime.now(store.CST).strftime("%m-%d %H:%M"))
    return head, "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default=os.environ.get("ZEEKR_MODE", "all"))
    ap.add_argument("--tag", default=os.environ.get("ZEEKR_TAG", ""))
    ap.add_argument("--jitter-max", type=float, default=float(os.environ.get("JITTER_MAX", "0") or 0))
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", os.path.join(HERE, "docs", "data")))
    args = ap.parse_args()

    mode = args.mode if args.mode in ("all", "sign", "claim") else "all"
    tokens = collect_tokens()
    if not tokens:
        print("未找到 Token：请在 GitHub 仓库 Settings → Secrets and variables → Actions 里添加 ZEEKR_TOKEN")
        return 1

    if args.jitter_max > 0:
        wait = random.uniform(0, args.jitter_max * 60)
        print("随机等待 %.0f 秒后开始（避免每天固定时刻）..." % wait)
        time.sleep(wait)

    print("开始执行：模式=%s 场次=%s 账号数=%d 北京时间=%s"
          % (mode, args.tag or "-", len(tokens), datetime.now(store.CST).strftime("%Y-%m-%d %H:%M:%S")))

    records = []
    for i, token in enumerate(tokens, 1):
        print("\n[%d/%d] 执行账号..." % (i, len(tokens)))
        try:
            records.append(run_one(token, mode, args.tag))
        except Exception as e:  # noqa: BLE001
            print("  ⛔ 账号执行异常: %s" % e)
            records.append(
                {
                    "ts": int(time.time()),
                    "day": store.day_of(time.time()),
                    "t": datetime.now(store.CST).strftime("%H:%M"),
                    "acct": store.account_key("", token),
                    "name": "极氪车友",
                    "platform": "",
                    "mode": mode,
                    "tag": args.tag,
                    "ok": False,
                    "title": "❌ 执行异常",
                    "error": str(e),
                    "sign": None,
                    "steps": 0,
                    "debris": 0,
                    "walk": 0,
                    "integral": 0,
                    "lottery": 0,
                    "tasks": [],
                    "conclusion": "",
                    "assets": None,
                    "token_exp": "",
                    "token_days_left": None,
                    "duration": 0,
                }
            )
        if i < len(tokens):
            time.sleep(random.uniform(3, 8))

    store.append_records(args.data_dir, records)
    summary = store.rebuild_summary(args.data_dir)
    print("\n数据已更新：%s（更新于 %s）" % (os.path.join(args.data_dir, "summary.json"), summary["updated_at"]))

    spt = os.environ.get("WXPUSHER_SPT", "").strip()
    if spt:
        head, text = build_notify_text(records, mode, args.tag)
        err = notify.send(spt, head, text)
        print("WxPusher 推送：%s" % ("成功" if not err else err))

    ok_n = sum(1 for r in records if r["ok"])
    print("\n执行完毕：%d/%d 成功" % (ok_n, len(records)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
