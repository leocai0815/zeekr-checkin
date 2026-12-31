# -*- coding: utf-8 -*-
"""数据层：把每次签到结果写成面板可直接读取的 JSON。

目录（默认 docs/data，GitHub Pages 直接托管）：
  summary.json              面板首页要用的汇总
  records/YYYY-MM.json      按月存放的逐次执行记录
"""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))


def now_cst():
    return datetime.now(CST)


def day_of(ts):
    return datetime.fromtimestamp(ts, CST).strftime("%Y-%m-%d")


def mask_name(name):
    """昵称脱敏：Winence -> W****ce。仓库是公开的，面板只显示脱敏名。"""
    s = str(name or "").strip() or "极氪车友"
    if len(s) <= 2:
        return s[0] + "*"
    return s[0] + "*" * min(len(s) - 2, 4) + s[-1]


def account_key(account_id, token=""):
    """稳定的账号短 ID（不暴露真实 accountId）。"""
    seed = str(account_id or token or "")
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def records_path(data_dir, ym):
    return os.path.join(data_dir, "records", "%s.json" % ym)


def append_records(data_dir, recs):
    """按月份分组追加记录到对应月份文件。"""
    by_month = {}
    for r in recs:
        by_month.setdefault(r["day"][:7], []).append(r)
    for ym, items in by_month.items():
        p = records_path(data_dir, ym)
        doc = load_json(p, {"month": ym, "days": {}})
        days = doc.setdefault("days", {})
        for r in items:
            days.setdefault(r["day"], []).append(r)
        save_json(p, doc)


def load_all_records(data_dir):
    """读出全部月份的全部记录（按时间升序）。"""
    root = os.path.join(data_dir, "records")
    out = []
    if not os.path.isdir(root):
        return out
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".json"):
            continue
        doc = load_json(os.path.join(root, fn), {})
        for day, items in (doc.get("days") or {}).items():
            for r in items or []:
                out.append(r)
    out.sort(key=lambda r: r.get("ts") or 0)
    return out


def rebuild_summary(data_dir):
    """从全部记录重算 summary.json。"""
    recs = load_all_records(data_dir)
    now = now_cst()
    if recs:
        last_ts = max(r.get("ts") or 0 for r in recs)
        run_day = day_of(last_ts)
        updated_at = datetime.fromtimestamp(last_ts, CST).strftime("%Y-%m-%d %H:%M")
    else:
        run_day = now.strftime("%Y-%m-%d")
        updated_at = now.strftime("%Y-%m-%d %H:%M")
    ym = run_day[:7]

    accounts = {}
    history = {}  # day -> {debris, walk, integral}

    def acc(key):
        return accounts.setdefault(
            key,
            {
                "id": key,
                "name": "极氪车友",
                "platform": "",
                "token_exp": "",
                "token_days_left": None,
                "last_run": "",
                "last_status": "",
                "streak_days": 0,
                "signed_today": False,
                "signed_days": 0,
                "runs": 0,
                "ok_runs": 0,
                "assets": {"energy_total": None, "integral_total": None},
                "today": {"debris": 0, "walk": 0, "integral": 0, "lottery": 0},
                "month": {
                    "debris": 0,
                    "walk": 0,
                    "integral": 0,
                    "lottery": 0,
                    "signed_days": 0,
                    "runs": 0,
                },
                "all": {"debris": 0, "walk": 0, "integral": 0, "lottery": 0},
                "_signed_day_set": set(),
                "_month_signed_day_set": set(),
            },
        )

    for r in recs:
        key = r.get("acct") or "unknown"
        a = acc(key)
        a["runs"] += 1
        if r.get("ok"):
            a["ok_runs"] += 1
        a["last_run"] = r.get("day", "") + " " + r.get("t", "")
        a["last_status"] = r.get("title") or ("成功" if r.get("ok") else "失败")
        if r.get("name"):
            a["name"] = r["name"]
        if r.get("platform"):
            a["platform"] = r["platform"]
        if r.get("token_exp"):
            a["token_exp"] = r["token_exp"]
        if r.get("token_days_left") is not None:
            a["token_days_left"] = r["token_days_left"]

        sign = r.get("sign") or {}
        if sign.get("ok"):
            a["_signed_day_set"].add(r["day"])
            if r["day"].startswith(ym):
                a["_month_signed_day_set"].add(r["day"])
            if r["day"] == run_day:
                a["signed_today"] = True
        if sign.get("streak_days"):
            a["streak_days"] = int(sign["streak_days"])

        debris = int(r.get("debris") or 0)
        walk = int(r.get("walk") or 0)
        integral = int(r.get("integral") or 0)
        lottery = int(r.get("lottery") or 0)
        a["all"]["debris"] += debris
        a["all"]["walk"] += walk
        a["all"]["integral"] += integral
        a["all"]["lottery"] += lottery

        if r["day"].startswith(ym):
            m = a["month"]
            m["debris"] += debris
            m["walk"] += walk
            m["integral"] += integral
            m["lottery"] += lottery
            m["runs"] += 1
        if r["day"] == run_day:
            td = a["today"]
            td["debris"] += debris
            td["walk"] += walk
            td["integral"] += integral
            td["lottery"] += lottery

        assets = r.get("assets") or {}
        if assets.get("energy_total") is not None:
            a["assets"]["energy_total"] = assets.get("energy_total")
        if assets.get("integral_total") is not None:
            a["assets"]["integral_total"] = assets.get("integral_total")

        h = history.setdefault(r["day"], {"day": r["day"], "debris": 0, "walk": 0, "integral": 0, "runs": 0})
        h["debris"] += debris
        h["walk"] += walk
        h["integral"] += integral
        h["runs"] += 1

    for a in accounts.values():
        a["signed_days"] = len(a.pop("_signed_day_set"))
        a["month"]["signed_days"] = len(a.pop("_month_signed_day_set"))
        # 本月 / 今日字段按运行日计算，方便面板直接展示
        a["today_date"] = run_day

    # 近 14 天（以运行日为最后一天）
    try:
        base = datetime.strptime(run_day, "%Y-%m-%d")
    except ValueError:
        base = now.replace(tzinfo=None)
    hist = []
    for i in range(13, -1, -1):
        d = (base - timedelta(days=i)).strftime("%Y-%m-%d")
        h = history.get(d) or {"debris": 0, "walk": 0, "integral": 0, "runs": 0}
        hist.append({"day": d, **{k: h[k] for k in ("debris", "walk", "integral", "runs")}})

    # 今日总览：今日已签到账号数 / 总账号数
    acc_list = sorted(accounts.values(), key=lambda x: x["id"])
    signed_today = sum(1 for a in acc_list if a["signed_today"])

    summary = {
        "updated_at": updated_at,
        "run_day": run_day,
        "today": {
            "date": run_day,
            "signed": signed_today,
            "accounts": len(acc_list),
            "debris": sum(a["today"]["debris"] for a in acc_list),
            "walk": sum(a["today"]["walk"] for a in acc_list),
            "integral": sum(a["today"]["integral"] for a in acc_list),
        },
        "accounts": acc_list,
        "history": hist,
    }
    save_json(os.path.join(data_dir, "summary.json"), summary)
    return summary
