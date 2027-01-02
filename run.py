#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极氪自动签到 · 引擎入口（GitHub Actions 调用）

用法：
  python run.py                      # 全流程（签到+步数+任务+领取）
  python run.py --mode claim         # 只领取（补领延迟入账奖励）
  python run.py --mode sign          # 只签到做任务
  python run.py --jitter-max 12      # 启动前随机等待 0~12 分钟（防固定时间特征）
  python run.py --tag 早间场          # 只影响通知/日志里的场次标签
  python run.py --push               # 强制立即推送当日整合日报（否则只在晚间补领/手动触发时推）

环境变量（GitHub Secrets）：
  ZEEKR_TOKEN   单个账号的 Bearer Token
  ZEEKR_TOKENS  多个账号，一行一个（优先于 ZEEKR_TOKEN）
  SERVERCHAN_SENDKEY  Server酱 Turbo SendKey（可选，微信服务号接收，优先使用）
  WXPUSHER_SPT        WxPusher 推送 SPT（可选，APP 接收，二者只配一个即可）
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


def build_daily_text(summary, today_records, day, extra_blocks=None):
    """把当天所有场次的结果整合成一条 Markdown 日报（每天只推这一条）。

    Server酱 Turbo 的正文按 markdown 渲染：段落之间要留空行、列表用 `- `、
    分块用 `---`，否则所有行会被挤成一段。extra_blocks 是龙湖/亚洲万里通各自的段落列表。
    """
    accs = summary.get("accounts") or []
    signed_n = sum(1 for a in accs if a.get("signed_today"))
    short_day = day[5:] if len(day) >= 10 else day
    head = "签到日报 %s 极氪已签%d/%d" % (short_day, signed_n, len(accs))

    blocks = []
    z = ["### 🚗 极氪签到"]
    for a in accs:
        if a.get("signed_today"):
            title = "✅ %s 已签到" % (a.get("name") or "极氪车友")
            if a.get("streak_days"):
                title += "（连签 %d 天）" % a["streak_days"]
        else:
            title = "❌ %s 今日未签到" % (a.get("name") or "极氪车友")
        z.append("")
        z.append(title)
        z.append("")
        t = a.get("today") or {}
        z.append("- 今日：碎片 %d · 能量 %dg · 极值 %d" % (t.get("debris") or 0, t.get("walk") or 0, t.get("integral") or 0))
        m = a.get("month") or {}
        z.append("- 本月：签到 %d 天 · 碎片 %d · 能量 %dg" % (m.get("signed_days") or 0, m.get("debris") or 0, m.get("walk") or 0))
        assets = a.get("assets") or {}
        parts = []
        if assets.get("energy_total") is not None:
            parts.append("总能量 %sg" % assets["energy_total"])
        if assets.get("integral_total") is not None:
            parts.append("当前极值 %s" % assets["integral_total"])
        if parts:
            z.append("- 账户：" + " · ".join(parts))
        dl = a.get("token_days_left")
        if dl is not None and dl < 7:
            z.append("- ⚠️ Token 剩余 %s 天，请尽快更新" % dl)
    blocks.append("\n".join(z))

    for extra in extra_blocks or []:
        if extra:
            blocks.append("\n".join(extra).strip())

    errs = [r for r in today_records if not r.get("ok") and r.get("error")]
    if errs:
        e = ["### ⚠️ 异常"]
        for r in errs[-3:]:
            e.append("- %s %s：%s" % (r.get("t") or "", r.get("name") or "", str(r.get("error"))[:60]))
        blocks.append("\n".join(e))

    blocks.append("🕐 %s" % datetime.now(store.CST).strftime("%m-%d %H:%M"))
    return head, "\n\n---\n\n".join(blocks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default=os.environ.get("ZEEKR_MODE", "all"))
    ap.add_argument("--tag", default=os.environ.get("ZEEKR_TAG", ""))
    ap.add_argument("--jitter-max", type=float, default=float(os.environ.get("JITTER_MAX", "0") or 0))
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", os.path.join(HERE, "docs", "data")))
    ap.add_argument("--push", action="store_true", help="强制立即推送日报（默认只在当日最后一场/手动触发时推送）")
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

    sckey = os.environ.get("SERVERCHAN_SENDKEY", "").strip()
    spt = os.environ.get("WXPUSHER_SPT", "").strip()
    # 每天只推一条整合日报：只在当日最后一场（晚间补领）或手动触发时推送
    push_now = bool(args.push) or args.tag in ("晚间补领", "手动触发") or os.environ.get("EVENT_NAME") == "workflow_dispatch"
    if not (sckey or spt):
        pass
    elif not push_now:
        print("\n场次「%s」不推送：每天只在晚间补领后推送一条整合日报" % (args.tag or "-"))
    else:
        all_recs = store.load_all_records(args.data_dir)
        day = summary.get("run_day") or store.day_of(int(time.time()))
        today_records = [r for r in all_recs if r.get("day") == day]
        extra_blocks = []
        try:
            from longhu import run as longhu_run
            extra_blocks.append(longhu_run.digest_lines(args.data_dir, day))
        except Exception as exc:  # noqa: BLE001
            print("龙湖摘要读取失败：%s" % exc)
        try:
            from asia_miles import check as asia_miles
            extra_blocks.append(asia_miles.digest_lines(args.data_dir, day))
        except Exception as exc:  # noqa: BLE001
            print("亚洲万里通摘要读取失败：%s" % exc)
        try:
            from hna_miles import check as hna_miles
            extra_blocks.append(hna_miles.digest_lines(args.data_dir, day))
        except Exception as exc:  # noqa: BLE001
            print("海航金鹏摘要读取失败：%s" % exc)
        try:
            from hsbc import check as hsbc_check
            extra_blocks.append(hsbc_check.digest_lines(args.data_dir, day))
        except Exception as exc:  # noqa: BLE001
            print("汇丰流水摘要读取失败：%s" % exc)
        head, text = build_daily_text(summary, today_records, day, extra_blocks)
        channel = "Server酱" if sckey else "WxPusher"
        err = notify.send(head, text, sendkey=sckey, spt=spt)
        print("\n%s 日报推送：%s" % (channel, "成功" if not err else err))

    ok_n = sum(1 for r in records if r["ok"])
    print("\n执行完毕：%d/%d 成功" % (ok_n, len(records)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
