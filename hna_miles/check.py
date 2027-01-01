#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""海航金鹏俱乐部消费积分检测（只读，用登录后的 SESSION cookie）

用法：
  python hna_miles/check.py                # 查询账户概况 + 积分明细，写 docs/data/hna_miles.json
  python hna_miles/check.py --dry-run      # 只打印结果，不写文件

环境变量（GitHub Secrets）：
  HNA_SESSION   海航官网登录后的 SESSION cookie 值（会话级，过期后需重新登录更新）

说明：
  - 只发两个只读请求：账户概况页 + 积分明细查询接口，不签到、不改任何数据。
  - 全部用标准库 urllib，无第三方依赖。
  - docs/data/hna_miles.json 是公开文件：卡号、积分余额脱敏保存，不保存姓名、航班号等行程细节。
"""
import argparse
import html as html_lib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_DATA_DIR = os.path.join(ROOT, "docs", "data")
CST = timezone(timedelta(hours=8))

BASE = "https://ffp.hnair.com"
ACCOUNT_URL = BASE + "/FFPClub/member/user/accountInfo"
HISTORY_URL = BASE + "/FFPClub/mileage/user/member/collection/searchForMileManage"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/150.0.0.0"
)

# 明细查询窗口（官网限制最多 12 个月）
HISTORY_DAYS = 365
# 数据多久没更新算陈旧（每 5 天检查一次：连续漏掉两次 + 宽限）
STALE_AFTER = 12
# 积分有效期提醒阈值
WARN_DAYS = 90
URGENT_DAYS = 30
# 公开文件里保留最近几条变动
RECENT_N = 5


# --------------------------------------------------------------------------- #
# 文本解析
# --------------------------------------------------------------------------- #
def strip_html(raw):
    """把 HTML 粗略转成纯文本（去掉 script/style 与标签）。"""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return text.replace("\u00a0", " ").replace("\u3000", " ")


def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def parse_account(raw):
    """从账户概况页解析消费积分/有效期/会员信息；解析不到「消费积分」视为未登录。"""
    if not raw:
        return None
    flat = re.sub(r"\s+", " ", strip_html(raw))

    m = re.search(r"消费积分[：:]\s*([\d][\d,]*(?:\.\d+)?)", flat)
    if not m:
        return None
    balance = _num(m.group(1))
    if balance is None:
        return None

    expiry = ""
    m = re.search(r"积分有效期[：:]\s*(\d{4}-\d{2}-\d{2})", flat)
    if m:
        expiry = m.group(1)

    card = ""
    m = re.search(r"卡号是[：:]\s*(\d{6,})", flat)
    if m:
        card = m.group(1)

    level = ""
    m = re.search(r"会员等级[：:]\s*([^\s,，;；]{1,12})", flat)
    if m:
        level = m.group(1)

    years = None
    m = re.search(r"会龄[：:]\s*(\d+)", flat)
    if m:
        years = int(m.group(1))

    tier_points = None
    tier_segments = None
    m = re.search(r"近\s*12\s*个月累积定级积分/定级航段[：:]\s*([\d.]+)\s*/\s*([\d.]+)", flat)
    if m:
        tier_points = _num(m.group(1))
        tier_segments = _num(m.group(2))

    return {
        "balance": balance,
        "expiry": expiry,
        "card": card,
        "level": level,
        "member_years": years,
        "tier_points_12m": tier_points,
        "tier_segments_12m": tier_segments,
    }


def _us_date(s):
    """'11/29/2026 00:00:00' -> '2026-11-29'。"""
    s = (s or "").strip()
    if not s:
        return ""
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def parse_history(text):
    """解析积分明细接口返回的 JSON，返回按日期倒序的 [{date, label}]。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    rows = data.get("uQPTransaction") or []
    out, seen = [], set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        day = _us_date(r.get("date")) or _us_date(r.get("cDate"))
        if not day:
            continue
        label = (r.get("name") or r.get("pointType") or "").strip()
        key = (day, label)
        if key in seen:
            continue
        seen.add(key)
        out.append({"date": day, "label": label})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def mask_points(value):
    """积分余额脱敏：>=1000 时保留千位以上（46103.5 -> 46,***）。"""
    if value is None:
        return ""
    if value <= 0:
        return "0"
    if value < 1000:
        return "***"
    return "{:,},***".format(int(value) // 1000)


def mask_card(card):
    """卡号脱敏：前 4 后 2（3996305246 -> 3996****46）。"""
    card = re.sub(r"\D", "", card or "")
    if len(card) < 8:
        return ""
    return card[:4] + "****" + card[-2:]


# --------------------------------------------------------------------------- #
# HTTP（只读）
# --------------------------------------------------------------------------- #
def _request(url, session, data=None, referer=None, timeout=30):
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Cookie": "SESSION=" + session,
    }
    if referer:
        headers["Referer"] = referer
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        headers["X-Requested-With"] = "XMLHttpRequest"
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, "replace")


def fetch_account(session, timeout=30):
    return _request(ACCOUNT_URL, session, timeout=timeout)


def fetch_history(session, today=None, timeout=30):
    today = today or datetime.now(CST).date()
    start = today - timedelta(days=HISTORY_DAYS)
    payload = {
        "startDate": start.strftime("%Y%m%d"),
        "endDate": today.strftime("%Y%m%d"),
        "type": "",
    }
    text = _request(HISTORY_URL, session, data=payload, referer=ACCOUNT_URL, timeout=timeout)
    return parse_history(text)


# --------------------------------------------------------------------------- #
# 结果文件 / 摘要
# --------------------------------------------------------------------------- #
def _today_str(today=None):
    if today:
        return today
    return datetime.now(CST).date().isoformat()


def _now_str(now=None):
    return (now or datetime.now(CST)).strftime("%Y-%m-%d %H:%M:%S")


def build_doc(parsed, history=None, today=None, now=None):
    """把解析结果转成对外公开的数据文档（卡号、余额脱敏）。"""
    today = _today_str(today)
    d0 = date.fromisoformat(today)

    expiry = parsed.get("expiry") or ""
    days_left = None
    warn_level = "unknown"
    if expiry:
        try:
            days_left = (date.fromisoformat(expiry) - d0).days
        except ValueError:
            expiry = ""
    if days_left is not None:
        if days_left < 0:
            warn_level = "expired"
        elif days_left <= URGENT_DAYS:
            warn_level = "urgent"
        elif days_left <= WARN_DAYS:
            warn_level = "warn"
        else:
            warn_level = "normal"

    recent = (history or [])[:RECENT_N]
    return {
        "updated_at": _now_str(now),
        "card_masked": mask_card(parsed.get("card")),
        "level": parsed.get("level") or "",
        "member_years": parsed.get("member_years"),
        "balance_masked": mask_points(parsed.get("balance")),
        "expiry": expiry,
        "days_left": days_left,
        "warn_level": warn_level,
        "warn_days": WARN_DAYS,
        "urgent_days": URGENT_DAYS,
        "tier_points_12m": parsed.get("tier_points_12m"),
        "tier_segments_12m": parsed.get("tier_segments_12m"),
        "last_change_date": recent[0]["date"] if recent else "",
        "last_change_label": recent[0]["label"] if recent else "",
        "recent_changes": recent,
        "session_ok": True,
        "session_checked_at": _now_str(now),
    }


def load_doc(data_dir):
    path = os.path.join(data_dir, "hna_miles.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def save_doc(data_dir, doc):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "hna_miles.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return path


def mark_session_invalid(data_dir, now=None):
    """登录会话失效：保留上次余额，只把状态标成 session_ok=false。"""
    doc = load_doc(data_dir) or {"balance_masked": ""}
    doc["session_ok"] = False
    doc["session_checked_at"] = _now_str(now)
    return save_doc(data_dir, doc)


def digest_lines(data_dir, day=None, stale_after=STALE_AFTER):
    """供日报合并使用的海航金鹏摘要行（没有数据时返回空列表）。"""
    doc = load_doc(data_dir)
    if not doc:
        return []
    lines = ["### 🛫 海航金鹏", ""]
    today = day or _today_str()
    try:
        d0 = date.fromisoformat(today)
    except ValueError:
        d0 = None

    if doc.get("session_ok") is False:
        lines.append(
            "- ⚠️ 登录会话已失效（%s 检查），请重新登录海航官网更新 HNA_SESSION"
            % (doc.get("session_checked_at") or "-")
        )

    bal = doc.get("balance_masked")
    if bal:
        extra = []
        if doc.get("level"):
            extra.append(doc["level"])
        if doc.get("card_masked"):
            extra.append("卡号 " + doc["card_masked"])
        suffix = "（%s）" % " · ".join(extra) if extra else ""
        days = doc.get("days_left")
        if doc.get("expiry") and d0 is not None:
            try:
                days = (date.fromisoformat(doc["expiry"]) - d0).days
            except ValueError:
                pass
        if doc.get("expiry") and days is not None:
            if days < 0:
                lines.append("- 🚨 消费积分 %s 已过期 %d 天（原有效期 %s）" % (bal, -days, doc["expiry"]))
            elif days <= URGENT_DAYS:
                lines.append("- 🚨 消费积分 %s · 有效期至 %s，还剩 %d 天%s" % (bal, doc["expiry"], days, suffix))
            elif days <= WARN_DAYS:
                lines.append("- ⚠️ 消费积分 %s · 有效期至 %s，还剩 %d 天%s" % (bal, doc["expiry"], days, suffix))
            else:
                lines.append("- 消费积分 %s · 有效期至 %s（还剩 %d 天）%s" % (bal, doc["expiry"], days, suffix))
        else:
            lines.append("- 消费积分 %s%s" % (bal, suffix))

    if doc.get("last_change_date"):
        label = ("（%s）" % doc["last_change_label"]) if doc.get("last_change_label") else ""
        lines.append("- 最近变动：%s%s" % (doc["last_change_date"], label))

    stale = None
    if d0 is not None:
        try:
            upd = date.fromisoformat((doc.get("updated_at") or "")[:10])
            stale = (d0 - upd).days
        except ValueError:
            stale = None
    if stale is not None and stale > stale_after:
        lines.append("- ⚠️ 已 %d 天未更新海航数据（截至 %s）" % (stale, doc.get("updated_at") or "-"))
    return lines


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="海航金鹏消费积分检测（只读，SESSION cookie）")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", DEFAULT_DATA_DIR))
    ap.add_argument("--dry-run", action="store_true", help="只打印结果，不写文件")
    args = ap.parse_args(argv)

    session = (os.environ.get("HNA_SESSION") or "").strip()
    if session.lower().startswith("session="):
        session = session.split("=", 1)[1].strip()
    if not session:
        print("未配置 HNA_SESSION，跳过海航金鹏检查")
        return 0

    today = datetime.now(CST).date()
    try:
        raw = fetch_account(session)
    except Exception as exc:  # noqa: BLE001
        print("海航金鹏检查失败：%s: %s" % (type(exc).__name__, exc))
        return 1

    parsed = parse_account(raw)
    if not parsed:
        print("海航金鹏登录会话已失效（SESSION 过期或被风控），请重新登录后更新 HNA_SESSION")
        if not args.dry_run:
            mark_session_invalid(args.data_dir)
        return 1

    history = []
    try:
        history = fetch_history(session, today)
    except Exception as exc:  # noqa: BLE001
        print("积分明细查询失败（不影响余额）：%s: %s" % (type(exc).__name__, exc))

    doc = build_doc(parsed, history, today=today.isoformat())
    if args.dry_run:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        path = save_doc(args.data_dir, doc)
        print("已写入 %s" % path)
    print(
        "海航金鹏：消费积分 %s，有效期至 %s（还剩 %s 天），最近变动 %s%s"
        % (
            doc["balance_masked"],
            doc["expiry"] or "-",
            doc["days_left"] if doc["days_left"] is not None else "-",
            doc["last_change_date"] or "-",
            ("（%s）" % doc["last_change_label"]) if doc["last_change_label"] else "",
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
