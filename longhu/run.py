# -*- coding: utf-8 -*-
"""龙湖天街自动签到 · 引擎入口（GitHub Actions 调用）

用法：
  python longhu/run.py                 # 续期 + 小程序/App 双入口签到 + 刷新资料
  python longhu/run.py --app-mode off  # 只签小程序入口
  python longhu/run.py --data-dir docs/data
  LONGFOR_CAPTCHA="<captcha_token>:<指纹>" python longhu/run.py   # 一次性滑块凭证

环境变量（GitHub Secrets）：
  LONGFOR_TOKEN     龙湖会员登录 token（32 位，每次运行前自动滚动续期 30 天）
  LONGFOR_DX_TOKEN  该账号自己的顶象设备指纹（一账号一份，签到时必须带）
  LONGFOR_NAME      可选，面板显示名（默认用资料里的脱敏手机号）
  LONGFOR_APP_MODE  可选，App 入口模式：auto（默认）/ manual / off
"""

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from longhu import client  # noqa: E402

CST = timezone(timedelta(hours=8))
FILE_NAME = "longhu.json"

STATUS_TEXT = {
    "ok": "已签到",
    "already": "今日已签",
    "risk": "风控拦截",
    "fail": "失败",
    "skipped": "未执行",
    "todo": "需手动",
}

# 同一天多次执行（早间场/晚间场/手动）合并时，状态的“保留优先级”
_RANK = {"ok": 5, "already": 4, "todo": 3, "risk": 2, "fail": 1, "skipped": 0}


def _captcha_attempts():
    """风控时最多重试几轮滑块（每轮都是一张新题）。默认 3，可用 LONGFOR_CAPTCHA_ATTEMPTS 调。"""
    try:
        return max(1, min(5, int(os.environ.get("LONGFOR_CAPTCHA_ATTEMPTS") or 3)))
    except ValueError:
        return 3


def now_cst():
    return datetime.now(CST)


def day_of(ts=None):
    return datetime.fromtimestamp(ts if ts is not None else time.time(), CST).strftime("%Y-%m-%d")


def acct_id_of(token):
    return hashlib.sha1(token.encode("utf-8")).hexdigest()[:10]


def load_doc(data_dir):
    path = os.path.join(data_dir, FILE_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if isinstance(doc, dict) and isinstance(doc.get("accounts"), list):
            return doc
    except Exception:
        pass
    return {"updated_at": "", "day": "", "accounts": []}


def save_doc(data_dir, doc):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, FILE_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _merge_day(history, entry):
    """把当天结果合并进历史（按天一条，同一天多次运行取更“成功”的状态）。"""
    day = entry["day"]
    old = next((h for h in history if h.get("day") == day), None)
    if old is None:
        history.append(entry)
    else:
        for k in ("mini", "app"):
            new_st, old_st = entry.get(k), old.get(k)
            if new_st and _RANK.get(new_st, 0) >= _RANK.get(old_st or "", 0):
                old[k] = new_st
                if entry.get(k + "_msg"):
                    old[k + "_msg"] = entry[k + "_msg"]
        old["reward"] = max(int(old.get("reward") or 0), int(entry.get("reward") or 0))
        old["growth_value"] = entry.get("growth_value") or old.get("growth_value")
        old["balance"] = entry.get("balance") if entry.get("balance") is not None else old.get("balance")
        old["updated_at"] = entry.get("updated_at")
    history.sort(key=lambda h: h.get("day") or "")
    # 只保留最近 90 天
    if len(history) > 90:
        del history[:-90]
    return history


def _auto_captcha(account):
    """风控要求人机验证时，自动用当前指纹过一次滑块；未开启返回 ("", "off")。"""
    try:
        from longhu import captcha
    except Exception as exc:  # noqa: BLE001
        return "", "滑块模块不可用：%s" % exc
    mode = captcha.mode_from_env()
    if mode == "off":
        return "", "off"
    device = (account.get("dx_token") or "").strip()
    if not device:
        return "", "缺少设备指纹"
    token, why = captcha.solve(device, mode=mode)
    if token:
        return "%s:%s" % (token, device), "ok"
    return "", why


def _app_mode_of(raw):
    mode = (raw or "auto").strip().lower()
    return mode if mode in ("auto", "manual", "off") else "auto"


def run_account(account, app_mode="auto", captcha="", tag=""):
    """执行一个龙湖账号的完整流程，返回可直接落盘+展示的结果。"""
    result = {
        "id": acct_id_of(account["token"]),
        "name": account.get("name") or "龙湖会员",
        "refreshed": False,
        "token": account["token"],
        "token_note": "",
        "entrances": {},
        "reward": 0,
        "profile": {},
        "error": "",
    }
    if not (account.get("dx_token") or "").strip():
        result["error"] = "未配置设备指纹 LONGFOR_DX_TOKEN，无法签到（请用登录工具重新登录获取）"

    # ---- 1. 续期（滑动 30 天） ----
    try:
        ok, payload = client.refresh_token(account)
    except Exception as exc:  # noqa: BLE001
        ok, payload = False, str(exc)
    if ok:
        result["refreshed"] = True
        if payload != account["token"]:
            result["token"] = payload
            result["token_note"] = "服务端返回了新 token：请把 LONGFOR_TOKEN 更新为本次的新值"
            account["token"] = payload
        print("  续期：成功（有效期重置为 30 天）")
    else:
        result["token_note"] = "续期失败：%s" % payload
        result["error"] = result["error"] or ("续期失败：%s" % payload)
        print("  续期：失败 — %s" % payload)

    # ---- 2. 双入口签到 ----
    pending_captcha = (captcha or "").strip()
    for item in client.ACTIVITIES:
        key, label = item["key"], item["name"] + " "
        if key == "app":
            if app_mode == "off":
                result["entrances"][key] = {"status": "skipped", "message": "App 入口已关闭", "reward": 0}
                continue
            if app_mode == "manual":
                if not (account.get("dx_token") or "").strip():
                    st, msg = "todo", "未配置设备指纹，跳过；请到龙湖 App 内手动签到"
                else:
                    state = client.sign_state(account, item["activity_no"])
                    if state is True:
                        st, msg = "already", "今日已签到"
                    elif state is False:
                        st, msg = "todo", "未签到（App 入口设为手动），请到龙湖 App 内签到"
                    else:
                        st, msg = "todo", "状态未知，请到龙湖 App 内确认"
                result["entrances"][key] = {"status": st, "message": msg, "reward": 0}
                print("  %s：%s — %s" % (label.strip(), STATUS_TEXT.get(st, st), msg))
                continue
        if result["error"].startswith("未配置设备指纹"):
            result["entrances"][key] = {"status": "skipped", "message": "缺少设备指纹", "reward": 0}
            continue

        st, msg, reward = client.checkin(account, item["activity_no"], "")
        if st == "risk" and pending_captcha:
            print("  %s：命中风控，使用提供的滑块凭证重试一次..." % label.strip())
            st, msg, reward = client.checkin(account, item["activity_no"], "", captcha_token=pending_captcha)
        elif st == "risk":
            # 单张图识别可能失准（服务端回 POSITION_MISMATCH），而每轮都是一道新题，
            # 所以失败就换一张图再来，最多 _captcha_attempts() 轮；通过后若仍被判风险也继续下一轮。
            total = _captcha_attempts()
            for attempt in range(1, total + 1):
                solved, why = _auto_captcha(account)
                if not solved:
                    if why == "off":
                        break
                    print("  %s：命中风控，第 %d/%d 轮自动过滑块未通过 — %s"
                          % (label.strip(), attempt, total, why))
                    continue
                print("  %s：命中风控，自动过滑块后重试（第 %d/%d 轮）..." % (label.strip(), attempt, total))
                st, msg, reward = client.checkin(account, item["activity_no"], "", captcha_token=solved)
                if st != "risk":
                    break
        result["entrances"][key] = {"status": st, "message": msg, "reward": reward}
        result["reward"] += reward
        print("  %s：%s — %s" % (label.strip(), STATUS_TEXT.get(st, st), msg))

    # ---- 3. 刷新资料（成长值 / 等级 / 珑珠） ----
    try:
        profile = client.fetch_profile({"token": account["token"], "user_agent": account.get("user_agent")})
        result["profile"] = profile
    except Exception as exc:  # noqa: BLE001
        print("  资料查询失败：%s" % exc)
        result["error"] = result["error"] or ("资料查询失败：%s" % exc)

    if not result["name"] or result["name"] == "龙湖会员":
        phone = (result["profile"] or {}).get("phone") or ""
        if phone:
            result["name"] = "龙湖会员 " + phone
    return result


def update_doc(doc, res, day):
    """把单账号结果写入 longhu.json 的数据结构。"""
    prof = res.get("profile") or {}
    acc = next((a for a in doc["accounts"] if a.get("id") == res["id"]), None)
    if acc is None:
        acc = {"id": res["id"], "history": []}
        doc["accounts"].append(acc)

    ent = res.get("entrances") or {}
    mini = ent.get("mini") or {}
    app = ent.get("app") or {}

    acc["name"] = res.get("name") or acc.get("name") or "龙湖会员"
    if prof:
        acc["growth_value"] = prof.get("growth_value", acc.get("growth_value"))
        acc["level_name"] = prof.get("level_name") or acc.get("level_name") or ""
        acc["balance"] = prof.get("balance", acc.get("balance"))
        acc["expiring_lz"] = prof.get("expiring_lz", acc.get("expiring_lz"))
        acc["phone"] = prof.get("phone") or acc.get("phone") or ""
    acc["token_exp"] = client.expire_at() if res.get("refreshed") else acc.get("token_exp", "")
    acc["token_days_left"] = client.THIRTY_DAYS if res.get("refreshed") else acc.get("token_days_left")
    acc["token_note"] = res.get("token_note") or ""
    acc["error"] = res.get("error") or ""
    acc["updated_at"] = now_cst().strftime("%Y-%m-%d %H:%M")
    acc["today"] = {"day": day, "mini": mini, "app": app, "reward": res.get("reward") or 0}

    entry = {
        "day": day,
        "mini": mini.get("status") or "skipped",
        "app": app.get("status") or "skipped",
        "mini_msg": mini.get("message") or "",
        "app_msg": app.get("message") or "",
        "reward": res.get("reward") or 0,
        "growth_value": acc.get("growth_value"),
        "balance": acc.get("balance"),
        "updated_at": acc["updated_at"],
    }
    _merge_day(acc.setdefault("history", []), entry)

    doc["updated_at"] = now_cst().strftime("%Y-%m-%d %H:%M")
    doc["day"] = day
    return doc


def digest_lines(data_dir, day):
    """供极氪日报合并使用的龙湖摘要行（没有龙湖数据时返回空列表）。"""
    doc = load_doc(data_dir)
    accs = doc.get("accounts") or []
    if not accs:
        return []
    lines = ["### 🏬 龙湖天街", ""]
    for a in accs:
        t = a.get("today") or {}
        if t.get("day") != day:
            # 当天还没有跑过（例如龙湖步骤失败）：只给资产与提醒
            lines.append("⚠️ %s 今日尚未执行龙湖签到" % (a.get("name") or "龙湖会员"))
        else:
            mini = (t.get("mini") or {})
            app = (t.get("app") or {})
            lines.append("- %s 小程序：%s" % (_icon(mini.get("status")), _label(mini)))
            lines.append("- %s App 入口：%s" % (_icon(app.get("status")), _label(app)))
        assets = []
        if a.get("balance") is not None:
            assets.append("珑珠 %s" % _num(a.get("balance")))
        if a.get("growth_value") is not None:
            assets.append("成长值 %s%s" % (a.get("growth_value"), ("（%s）" % a["level_name"]) if a.get("level_name") else ""))
        if assets:
            lines.append("- 账户：" + " · ".join(assets))
        dl = a.get("token_days_left")
        if dl is not None and dl < 7:
            lines.append("- ⚠️ 龙湖 token 剩余 %s 天，请尽快重新登录" % dl)
    return lines


def _num(v):
    try:
        f = float(v)
        return str(int(f)) if f == int(f) else ("%.2f" % f)
    except (TypeError, ValueError):
        return str(v)


def _label(ent):
    st = ent.get("status") or "skipped"
    text = STATUS_TEXT.get(st, st)
    if st == "ok" and ent.get("reward"):
        text += "（+%s 成长值）" % ent["reward"]
    return text


def _icon(status):
    if status in ("ok", "already"):
        return "✅"
    if status in ("risk", "fail"):
        return "❌"
    if status == "todo":
        return "⚠️"
    return "➖"


def collect_accounts():
    """从环境变量读取龙湖账号（当前支持单账号）。"""
    token = (os.environ.get("LONGFOR_TOKEN") or "").strip()
    if not token:
        return []
    return [{
        "token": token,
        "dx_token": (os.environ.get("LONGFOR_DX_TOKEN") or "").strip(),
        "name": (os.environ.get("LONGFOR_NAME") or "").strip(),
        "user_agent": (os.environ.get("LONGFOR_UA") or "").strip() or None,
    }]


def main(argv=None):
    ap = argparse.ArgumentParser(description="龙湖天街自动签到")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", os.path.join(ROOT, "docs", "data")))
    ap.add_argument("--app-mode", default=os.environ.get("LONGFOR_APP_MODE", "auto"))
    ap.add_argument("--captcha", default=os.environ.get("LONGFOR_CAPTCHA", ""),
                    help="一次性滑块凭证，格式 <captcha_token>:<指纹>")
    ap.add_argument("--tag", default="")
    args = ap.parse_args(argv)

    accounts = collect_accounts()
    if not accounts:
        print("未配置 LONGFOR_TOKEN，跳过龙湖签到（不影响极氪签到）")
        return 0

    app_mode = _app_mode_of(args.app_mode)
    day = day_of()
    doc = load_doc(args.data_dir)
    print("开始执行龙湖签到：账号数=%d App入口=%s 北京时间=%s"
          % (len(accounts), app_mode, now_cst().strftime("%Y-%m-%d %H:%M:%S")))

    for i, account in enumerate(accounts, 1):
        print("\n[%d/%d] 龙湖账号 %s..." % (i, len(accounts), acct_id_of(account["token"])))
        try:
            res = run_account(account, app_mode=app_mode, captcha=args.captcha, tag=args.tag)
        except Exception as exc:  # noqa: BLE001
            print("  ⛔ 执行异常：%s" % exc)
            res = {
                "id": acct_id_of(account["token"]),
                "name": account.get("name") or "龙湖会员",
                "refreshed": False,
                "token": account["token"],
                "token_note": "",
                "entrances": {"mini": {"status": "fail", "message": str(exc), "reward": 0}},
                "reward": 0,
                "profile": {},
                "error": str(exc),
            }
        doc = update_doc(doc, res, day)
        if res.get("error"):
            print("  ⚠️ %s" % res["error"])

    save_doc(args.data_dir, doc)
    print("\n龙湖数据已更新：%s（更新于 %s）" % (os.path.join(args.data_dir, FILE_NAME), doc["updated_at"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
