#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇丰 Pulse 信用卡邮件流水 + 返现活动进度（只读网易邮箱）

用法：
  python hsbc/check.py                # 读邮箱里的汇丰信用卡交易通知，写 docs/data/hsbc.json
  python hsbc/check.py --dry-run      # 只打印结果，不写文件
  python hsbc/check.py --list         # 额外打印本月每笔交易（本地查看用，不写入公开数据）
  python hsbc/check.py --data-dir DIR # 指定数据目录（默认 docs/data）

环境变量（GitHub Secrets，与亚洲万里通/海航金鹏共用）：
  NETEASE_EMAIL       网易邮箱地址
  NETEASE_AUTH_CODE   网易邮箱 IMAP 授权码（不是登录密码）

口径（来自 2027 年 Reward+ Pulse 活动摘要，金额单位人民币元）：
  - 邮件里的交易全部是「无卡交易（card-not-present）」；按用户口径再打标签（可多标签）：
      商户含 MEITUAN / 美团          → dining + applepay（既算餐饮，也算 Apple Pay 合资格移动支付）
      商户含 PINDUODUO / 拼多多      → applepay（Apple Pay 合资格移动支付）
      其余（Alipay/Tenpay/其他商户） → other（其他无卡，不计入上述两项加码）
    注意：餐饮与 Apple Pay 两类的金额因此会重叠（美团两边都算），分类合计可大于总流水。
  - Pulse 特别奖赏 2.6%：每月合资格移动支付先满 ¥3,000，达标那笔不计，之后交易才计 2.6%，每月上限 100 RC。
  - 最红签账奖赏-中国内地 3%：当月内地签账满 ¥1,200 后，合资格餐饮交易计 3%，每月上限 80 RC。
  - 最红自主奖赏 5X（赏世界 2.4%）：全年首 HK$100,000 合资格签账；本工具只看到邮件里的无卡部分，按约 1.08 折算港币估算。

说明：
  - 全程只读（IMAP readonly + BODY.PEEK），不会把邮件标为已读，也不会修改或删除邮件。
  - docs/data/hsbc.json 是公开文件：只存按月/按类别的汇总金额与进度，不存单笔交易、
    不存完整卡号/商户原文/姓名/邮箱。
"""
import argparse
import email
import email.header
import html as html_lib
import imaplib
import json
import os
import re
import ssl
import sys
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_DATA_DIR = os.path.join(ROOT, "docs", "data")
CST = timezone(timedelta(hours=8))

IMAP_HOST = "imap.163.com"
IMAP_PORT = 993
SCAN_FOLDERS = ("INBOX", "订阅邮件", "广告邮件", "垃圾邮件")
FROM_HINTS = ("hsbc_cnp", "hsbc.cnp")
SUBJECT_HINTS = ("credit card transaction notification", "信用卡交易通知", "信用卡交易通知")

# 活动规则（2027 上半年，来源：Reward+ 活动摘要；官方条款更新时改这里即可）
PULSE_MOBILE_TARGET = 3000.0     # 每月合资格移动支付门槛（元）
PULSE_MOBILE_RATE = 0.026        # 超出部分 2.6%
PULSE_MOBILE_CAP_RC = 100.0      # 每月上限 100 RC
INLAND_DINING_TARGET = 1200.0    # 当月内地签账门槛（元）
INLAND_DINING_RATE = 0.03        # 达标后餐饮额外 3%
INLAND_DINING_CAP_RC = 80.0      # 每月上限 80 RC
ANNUAL_5X_CAP_HKD = 100000.0     # 年度首 HK$100,000 合资格签账
ANNUAL_5X_RATE = 0.024           # 2.4%
CNY_TO_HKD = 1.08                # 粗估汇率（人民币 → 港币），实际以汇丰入账汇率为准

# 交易分类：按用户口径归类（只影响统计与活动进度，不改邮件）
CATEGORIES = ("dining", "applepay", "other")
CATEGORY_LABELS = {
    "dining": "餐饮（美团）",
    "applepay": "Apple Pay（拼多多 / 美团）",
    "other": "其他无卡",
}
# 商户关键词 → 标签（一笔交易可命中多个标签）
MERCHANT_TAGS = (
    ("dining", ("meituan", "美团")),
    ("applepay", ("pinduoduo", "拼多多", "meituan", "美团")),
)

MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH_NUM = {m.lower(): i + 1 for i, m in enumerate(MONTH_ABBR)}

# 邮件发送日期超过这么多天没刷新就提示
STALE_AFTER = 3


# --------------------------------------------------------------------------- #
# 文本解析
# --------------------------------------------------------------------------- #
def _header_decode(value):
    if not value:
        return ""
    try:
        return str(email.header.make_header(email.header.decode_header(value)))
    except Exception:  # noqa: BLE001
        return str(value)


def strip_html(raw):
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|tr|table|h[1-6]|li|td)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return text.replace("\u00a0", " ").replace("\u3000", " ")


def message_text(msg):
    """取邮件正文（text/plain 与 text/html 都读，HTML 转纯文本）。"""
    chunks = []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        raw = part.get_payload(decode=True) or b""
        charset = part.get_content_charset() or "utf-8"
        try:
            text = raw.decode(charset, "replace")
        except LookupError:
            text = raw.decode("utf-8", "replace")
        if ctype == "text/html":
            text = strip_html(text)
        chunks.append(html_lib.unescape(text))
    return "\n".join(chunks)


def _compact_lines(text):
    """把正文压成「一字段一行」的行列表（去掉空行与多余空白）。"""
    if not text:
        return []
    out = []
    for line in text.replace("\r", "\n").split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            out.append(line)
    return out


def _value_after(lines, labels, max_lookahead=3):
    """在行列表里找标签行，返回其后第一个非标签短行。"""
    for i, line in enumerate(lines):
        low = line.lower()
        for lab in labels:
            if low == lab.lower() or low.startswith(lab.lower() + " ") or low.startswith(lab.lower() + ":"):
                rest = line[len(lab):].lstrip(" :").strip()
                if rest:
                    return rest
                for j in range(i + 1, min(len(lines), i + 1 + max_lookahead)):
                    cand = lines[j].strip()
                    if cand and cand.lower() not in ALL_LABELS:
                        return cand
    return ""


ALL_LABELS = {
    "merchant", "date", "amount", "credit card number", "ending with",
    "商戶", "商户外", "商户", "日期", "金額", "金额", "信用卡號碼", "信用卡号码", "結尾數字", "结尾数字",
}


def parse_amount(value):
    """'CNY49.77' / 'CNY 1,234.56' / 'HKD123.45' → (currency, float) 或 None。"""
    if not value:
        return None
    m = re.search(r"\b([A-Z]{3})\s*([\d][\d,]*(?:\.\d+)?)", str(value))
    if not m:
        return None
    try:
        num = float(m.group(2).replace(",", ""))
    except ValueError:
        return None
    return m.group(1).upper(), num


def parse_tx_date(value):
    """'31 Dec' / '12月31日' / '31/12' → (month, day) 或 None。"""
    if not value:
        return None
    s = str(value).strip()
    m = re.search(r"(\d{1,2})\s*([A-Za-z]{3})", s)
    if m:
        mon = MONTH_NUM.get(m.group(2).lower())
        if mon:
            return mon, int(m.group(1))
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d{1,2})\s*[/-]\s*(\d{1,2})", s)
    if m:
        return int(m.group(2)), int(m.group(1))
    return None


def parse_tx_text(text):
    """从汇丰「信用卡交易通知」正文解析一笔交易；不是交易通知返回 None。

    英文版正文（压缩空白后）：
      We have recorded the following card-not-present* transaction:
      Credit card number / Ending with 1235 / Merchant / MEITUAN / Date / 31 Dec / Amount / CNY151.91
    中文版对应：信用卡號碼 / 結尾數字 1235 / 商戶 / ... / 日期 / 12月31日 / 金額 / CNY151.91
    """
    if not text:
        return None
    lines = _compact_lines(text)
    if not lines:
        return None
    joined = "\n".join(lines)
    is_cnp = bool(re.search(r"card-not-present|無卡|无卡", joined, re.I))
    if not is_cnp:
        return None

    merchant = _value_after(lines, ("Merchant", "商戶", "商户"))
    date_raw = _value_after(lines, ("Date", "日期"))
    amount_raw = _value_after(lines, ("Amount", "金額", "金额"))
    if not merchant or not date_raw or not amount_raw:
        return None
    md = parse_tx_date(date_raw)
    amt = parse_amount(amount_raw)
    if not md or not amt:
        return None

    card = ""
    for i, line in enumerate(lines):
        m = re.search(r"(?:ending with|結尾數字|结尾数字|ending in)\s*(\d{4})", line, re.I)
        if m:
            card = m.group(1)
            break
        if re.match(r"^(credit card number|信用卡號碼|信用卡号码)$", line, re.I):
            for j in range(i + 1, min(len(lines), i + 3)):
                m = re.search(r"(\d{4})\s*$", lines[j])
                if m:
                    card = m.group(1)
                    break
    return {
        "merchant": merchant,
        "month": md[0],
        "day": md[1],
        "currency": amt[0],
        "amount": round(amt[1], 2),
        "card_last4": card,
    }


def classify_tags(merchant):
    """按用户口径打标签（可多标签）：美团=餐饮+Apple Pay，拼多多=Apple Pay，其余=其他无卡。"""
    low = (merchant or "").lower()
    tags = [tag for tag, hints in MERCHANT_TAGS if any(h in low for h in hints)]
    return tags or ["other"]


def tx_tags(tx):
    """取一笔交易的标签列表；兼容只有 category 字段的旧数据。"""
    tags = tx.get("tags")
    if isinstance(tags, (list, tuple)) and tags:
        return [str(x) for x in tags]
    cat = tx.get("category")
    return [cat] if cat else ["other"]


def resolve_tx_date(month, day, mail_dt):
    """邮件里的日期没有年份：按邮件发送时间去推（跨年时回退一年）。"""
    year = mail_dt.year
    if month - mail_dt.month > 6:
        year -= 1
    elif mail_dt.month - month > 6:
        year += 1
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ""


# --------------------------------------------------------------------------- #
# IMAP 读取（只读）
# --------------------------------------------------------------------------- #
def connect(user, auth_code, host=IMAP_HOST, port=IMAP_PORT, timeout=30):
    M = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)
    try:
        M.xatom("ID", '("name" "wbcheck" "version" "1.0" "vendor" "wbcheck")')
    except Exception:  # noqa: BLE001
        pass
    M.login(user, auth_code)
    return M


def _decode_mutf7(s):
    import base64 as _b64

    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "&":
            j = s.find("-", i + 1)
            if j == -1:
                out.append(c)
                i += 1
                continue
            b64 = s[i + 1:j]
            if b64 == "":
                out.append("&")
            else:
                try:
                    raw = (b64 + "=" * ((4 - len(b64) % 4) % 4)).replace(",", "/")
                    out.append(_b64.b64decode(raw).decode("utf-16-be"))
                except Exception:  # noqa: BLE001
                    out.append(s[i:j + 1])
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def list_folders(M):
    """返回 [(原始 MUTF-7 名字, 解码后中文名)]。"""
    typ, data = M.list()
    out = []
    if typ != "OK" or not data:
        return out
    for raw in data:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        m = re.search(r'\s"[^"]*"\s+"?([^"]*)"?\s*$', line)
        if not m:
            continue
        raw_name = m.group(1)
        out.append((raw_name, _decode_mutf7(raw_name)))
    return out


def _is_hsbc_tx(from_header, subject):
    low = (from_header or "").lower()
    if any(h in low for h in FROM_HINTS):
        return True
    subj = (subject or "").lower()
    return any(h in subj for h in SUBJECT_HINTS)


def _fetch_headers(M, uids):
    """批量取邮件头（只 peek，不改已读状态）。返回 {uid: header_bytes}。"""
    out = {}
    for i in range(0, len(uids), 80):
        chunk = uids[i:i + 80]
        typ, data = M.uid("fetch", b",".join(chunk), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        if typ != "OK" or not data:
            continue
        for item in data:
            if not isinstance(item, tuple):
                continue
            m = re.search(rb"UID (\d+)", item[0])
            if m:
                out[int(m.group(1))] = item[1]
    return out


def fetch_message(M, uid):
    typ, data = M.uid("fetch", str(uid).encode(), "(BODY.PEEK[])")
    if typ != "OK" or not data:
        return None
    for item in data:
        if isinstance(item, tuple) and item[1]:
            return email.message_from_bytes(item[1])
    return None


def _imap_date(d):
    return "%02d-%s-%04d" % (d.day, MONTH_ABBR[d.month - 1], d.year)


def scan_transactions(M, today, log=print):
    """扫描邮箱里本月的汇丰信用卡交易通知，返回交易列表（按交易时间/邮件时间排序）。

    只搜 SINCE（本月 1 日 - 2 天）的邮件，避免全量扫描大邮箱。
    """
    since = date(today.year, today.month, 1) - timedelta(days=2)
    wanted = set(SCAN_FOLDERS)
    try:
        folders = [(raw, name) for raw, name in list_folders(M) if name in wanted]
    except Exception:  # noqa: BLE001
        folders = []
    if not folders:
        folders = [("INBOX", "INBOX")]

    candidates = []  # (ts, uid, raw, folder, subject, date_str)
    scanned = 0
    for raw_name, name in folders:
        try:
            typ, _ = M.select('"%s"' % raw_name, readonly=True)
            if typ != "OK":
                continue
            typ, d = M.uid("search", None, "SINCE", _imap_date(since))
            uids = (d[0].split() if d and d[0] else [])
            if not uids:
                continue
            headers = _fetch_headers(M, uids)
            scanned += len(headers)
            for uid in headers:
                hdr = email.message_from_bytes(headers[uid])
                frm = _header_decode(hdr.get("From", ""))
                subj = _header_decode(hdr.get("Subject", ""))
                if not _is_hsbc_tx(frm, subj):
                    continue
                date_str = hdr.get("Date", "")
                try:
                    ts = parsedate_to_datetime(date_str).timestamp()
                except Exception:  # noqa: BLE001
                    ts = 0.0
                candidates.append((ts, uid, raw_name, name, subj, date_str))
        except Exception as exc:  # noqa: BLE001
            log("扫描文件夹 %s 失败：%s" % (name, exc))

    # 同一封邮件可能同时出现在多个文件夹：按 (邮件的 Date 头, uid) 去重
    seen = set()
    uniq = []
    for c in sorted(candidates, key=lambda x: (x[0], x[1])):
        key = (c[5], c[1])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    log("本次扫描 %d 封邮件头，其中汇丰交易通知 %d 封" % (scanned, len(uniq)))

    txs = []
    for ts, uid, raw_name, name, subj, date_str in uniq:
        try:
            typ, _ = M.select('"%s"' % raw_name, readonly=True)
            if typ != "OK":
                continue
        except Exception:  # noqa: BLE001
            continue
        full = fetch_message(M, uid)
        if full is None:
            continue
        parsed = parse_tx_text(message_text(full))
        if not parsed:
            continue
        try:
            mail_dt = parsedate_to_datetime(date_str).astimezone(CST)
        except Exception:  # noqa: BLE001
            mail_dt = datetime.now(CST)
        tx_day = resolve_tx_date(parsed["month"], parsed["day"], mail_dt)
        if not tx_day:
            continue
        txs.append({
            "date": tx_day,
            "merchant": parsed["merchant"],
            "category": classify_tags(parsed["merchant"])[0],
            "tags": classify_tags(parsed["merchant"]),
            "currency": parsed["currency"],
            "amount": parsed["amount"],
            "card_last4": parsed["card_last4"],
            "mail_ts": ts,
            "mail_date": mail_dt.strftime("%Y-%m-%d %H:%M"),
            "uid": uid,
        })
    txs.sort(key=lambda t: (t["date"], t["mail_ts"], t["uid"]))
    return txs


# --------------------------------------------------------------------------- #
# 汇总与返现进度
# --------------------------------------------------------------------------- #
def _today_str(today=None):
    if today:
        return today
    return datetime.now(CST).date().isoformat()


def _now_str(now=None):
    return (now or datetime.now(CST)).strftime("%Y-%m-%d %H:%M:%S")


def _month_of(today):
    return (today or _today_str())[:7]


def _empty_cats():
    return {k: {"amount": 0.0, "count": 0} for k in CATEGORIES}


def summarize_month(txs, month):
    """统计某个月（YYYY-MM）按类别的笔数与金额（只统计 CNY）。"""
    cats = _empty_cats()
    count = 0
    total = 0.0
    for t in txs:
        if t.get("date", "")[:7] != month or t.get("currency") != "CNY":
            continue
        for tag in tx_tags(t):
            if tag not in cats:
                continue
            amt = float(t.get("amount") or 0)
            cats[tag]["amount"] = round(cats[tag]["amount"] + amt, 2)
            cats[tag]["count"] += 1
        amt = float(t.get("amount") or 0)
        count += 1
        total += amt
    return {"count": count, "total": round(total, 2), "categories": cats}


def compute_progress(txs, month, months):
    """按时间顺序模拟三条活动的累计与返现（元 → RC）。

    规则细节：
      - Pulse 特别奖赏：Apple Pay 累计先满 ¥3,000；「达标那笔」不计 2.6%，之后交易才计，月上限 100 RC。
      - 内地餐饮 3%：当月内地签账（所有 CNY 交易）满 ¥1,200；达标后的餐饮（美团）交易计 3%，月上限 80 RC。
      - 最红自主 5X：年度合资格签账首 HK$100,000 计 2.4%；这里只能看到邮件里的无卡部分。
    """
    month_txs = [t for t in txs if t.get("date", "")[:7] == month and t.get("currency") == "CNY"]
    month_txs = sorted(month_txs, key=lambda t: (t["date"], t.get("mail_ts") or 0, t.get("uid") or 0))

    # --- Pulse 特别奖赏（Apple Pay：拼多多 + 美团） ---
    mobile_spent = 0.0     # 本月 Apple Pay 合计（含达标后的交易）
    threshold_cum = 0.0    # 达标前累计（判断门槛是否达到）
    mobile_qualified = False
    mobile_rc = 0.0
    for t in month_txs:
        if "applepay" not in tx_tags(t):
            continue
        amt = float(t.get("amount") or 0)
        mobile_spent += amt
        if not mobile_qualified:
            threshold_cum += amt
            if threshold_cum >= PULSE_MOBILE_TARGET - 1e-9:
                mobile_qualified = True
            continue  # 达标那笔不计额外 2.6%
        room = PULSE_MOBILE_CAP_RC - mobile_rc
        if room > 0:
            mobile_rc += min(room, amt * PULSE_MOBILE_RATE)
    if mobile_qualified:
        mobile_remaining = 0.0
        mobile_to_cap = max(0.0, (PULSE_MOBILE_CAP_RC - mobile_rc) / PULSE_MOBILE_RATE)
        mobile_spend_to_cap = mobile_to_cap
    else:
        mobile_remaining = max(0.0, PULSE_MOBILE_TARGET - mobile_spent)
        mobile_to_cap = None
        # 还没过门槛：先补门槛差额，再刷满 2.6% 对应的月上限金额
        mobile_spend_to_cap = mobile_remaining + PULSE_MOBILE_CAP_RC / PULSE_MOBILE_RATE

    # --- 最红签账奖赏-中国内地（餐饮 3%） ---
    inland_spent = 0.0
    dining_spent = 0.0
    dining_qualified = False
    dining_rc = 0.0
    for t in month_txs:
        amt = float(t.get("amount") or 0)
        is_dining = "dining" in tx_tags(t)
        if is_dining:
            dining_spent += amt
        if is_dining and dining_qualified:
            room = INLAND_DINING_CAP_RC - dining_rc
            if room > 0:
                dining_rc += min(room, amt * INLAND_DINING_RATE)
        inland_spent += amt
        if not dining_qualified and inland_spent >= INLAND_DINING_TARGET - 1e-9:
            dining_qualified = True
    if dining_qualified:
        dining_remaining = 0.0
        dining_to_cap = max(0.0, (INLAND_DINING_CAP_RC - dining_rc) / INLAND_DINING_RATE)
        dining_spend_to_cap = dining_to_cap
    else:
        dining_remaining = max(0.0, INLAND_DINING_TARGET - inland_spent)
        dining_to_cap = None
        # 还没过门槛：先补门槛差额（任意内地签账），达标后再刷满 3% 对应的月上限餐饮
        dining_spend_to_cap = dining_remaining + INLAND_DINING_CAP_RC / INLAND_DINING_RATE

    # --- 最红自主奖赏 5X（年度首 HK$100,000） ---
    annual_cny = 0.0
    for m, info in (months or {}).items():
        try:
            annual_cny += float(info.get("total") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
    annual_hkd = annual_cny * CNY_TO_HKD
    annual_remaining = max(0.0, ANNUAL_5X_CAP_HKD - annual_hkd)

    return {
        "rules": {
            "pulse_mobile_target": PULSE_MOBILE_TARGET,
            "pulse_mobile_rate": PULSE_MOBILE_RATE,
            "pulse_mobile_cap_rc": PULSE_MOBILE_CAP_RC,
            "inland_dining_target": INLAND_DINING_TARGET,
            "inland_dining_rate": INLAND_DINING_RATE,
            "inland_dining_cap_rc": INLAND_DINING_CAP_RC,
            "annual_5x_cap_hkd": ANNUAL_5X_CAP_HKD,
            "annual_5x_rate": ANNUAL_5X_RATE,
            "cny_to_hkd": CNY_TO_HKD,
        },
        "pulse_mobile": {
            "spent": round(mobile_spent, 2),
            "qualified": bool(mobile_qualified),
            "remaining": round(mobile_remaining, 2),
            "earned_rc": round(mobile_rc, 2),
            "cap_rc": PULSE_MOBILE_CAP_RC,
            "remaining_to_cap": round(mobile_to_cap, 2) if mobile_to_cap is not None else None,
            "spend_to_cap": round(mobile_spend_to_cap, 2),
            "cap_total_spend": round(mobile_spent + mobile_spend_to_cap, 2),
            "cap_reward_spend": round(PULSE_MOBILE_CAP_RC / PULSE_MOBILE_RATE, 2),
        },
        "inland_dining": {
            "inland_spent": round(inland_spent, 2),
            "dining_spent": round(dining_spent, 2),
            "qualified": bool(dining_qualified),
            "remaining": round(dining_remaining, 2),
            "earned_rc": round(dining_rc, 2),
            "cap_rc": INLAND_DINING_CAP_RC,
            "remaining_dining_to_cap": round(dining_to_cap, 2) if dining_to_cap is not None else None,
            "spend_to_cap": round(dining_spend_to_cap, 2),
            "cap_total_spend": round(inland_spent + dining_spend_to_cap, 2),
            "cap_reward_spend": round(INLAND_DINING_CAP_RC / INLAND_DINING_RATE, 2),
        },
        "annual_5x": {
            "spent_cny": round(annual_cny, 2),
            "spent_hkd": round(annual_hkd, 0),
            "cap_hkd": ANNUAL_5X_CAP_HKD,
            "remaining_hkd": round(annual_remaining, 0),
            "earned_rc": round(min(annual_hkd, ANNUAL_5X_CAP_HKD) * ANNUAL_5X_RATE, 2),
        },
    }


def build_doc(txs, today=None, now=None, prev=None):
    """生成本月汇总文档（公开文件，只含汇总金额/进度，不含单笔流水与原文商户名）。"""
    today = _today_str(today)
    month = _month_of(today)
    prev = prev or {}
    stats = summarize_month(txs, month)

    months = {}
    for m, info in (prev.get("months") or {}).items():
        if isinstance(info, dict):
            months[m] = {"count": int(info.get("count") or 0), "total": round(float(info.get("total") or 0), 2)}
    months[month] = {"count": stats["count"], "total": stats["total"]}

    cards = [t.get("card_last4") for t in txs if t.get("date", "")[:7] == month and t.get("card_last4")]
    if not cards:
        cards = [t.get("card_last4") for t in txs if t.get("card_last4")]
    card_last4 = cards[-1] if cards else (prev.get("card_last4") or "")

    doc = {
        "updated_at": _now_str(now),
        "checked_at": _now_str(now),
        "source": "mail",
        "card_last4": card_last4,
        "month": month,
        "count": stats["count"],
        "total": stats["total"],
        "categories": stats["categories"],
        "months": months,
        "progress": compute_progress(txs, month, months),
    }
    return doc


def _fmt_money(v):
    try:
        return "{:,.2f}".format(float(v))
    except (TypeError, ValueError):
        return "-"


def _fmt_target(v):
    try:
        f = float(v)
        return "{:,.0f}".format(f) if f == int(f) else "{:,.2f}".format(f)
    except (TypeError, ValueError):
        return "-"


def _fmt_rc(v):
    try:
        f = float(v)
        return "{:.2f}".format(f).rstrip("0").rstrip(".") if f else "0"
    except (TypeError, ValueError):
        return "-"


def digest_lines(data_dir, day=None, stale_after=STALE_AFTER):
    """供日报合并使用的汇丰 Pulse 摘要行（没有数据时返回空列表）。"""
    doc = load_doc(data_dir)
    if not doc:
        return []
    today = day or _today_str()
    month = doc.get("month") or ""
    cats = doc.get("categories") or {}
    prog = doc.get("progress") or {}
    rs = prog.get("rules") or {}
    lines = ["### 💳 汇丰 Pulse 本月刷卡", ""]

    if month and month != today[:7]:
        lines.append("- ⚠️ 流水数据停在 %s（%s 更新），本月还没刷新" % (month, (doc.get("updated_at") or "")[:10]))
    c_dining = (cats.get("dining") or {}).get("amount") or 0
    c_apple = (cats.get("applepay") or {}).get("amount") or 0
    c_other = (cats.get("other") or {}).get("amount") or 0
    lines.append(
        "- %s 已记 %d 笔共 ¥%s（餐饮 ¥%s · Apple Pay ¥%s · 其他无卡 ¥%s；美团两边都算）"
        % (month or "-", int(doc.get("count") or 0), _fmt_money(doc.get("total") or 0),
           _fmt_money(c_dining), _fmt_money(c_apple), _fmt_money(c_other))
    )

    pm = prog.get("pulse_mobile") or {}
    pm_target = rs.get("pulse_mobile_target") or PULSE_MOBILE_TARGET
    pm_rate = rs.get("pulse_mobile_rate") or PULSE_MOBILE_RATE
    pm_cap = pm.get("cap_rc") or PULSE_MOBILE_CAP_RC
    if pm:
        pm_spent = pm.get("spent") or 0
        pm_gap = pm.get("remaining") or 0
        pm_reward_spend = pm.get("cap_reward_spend")
        if pm_reward_spend is None:
            pm_reward_spend = round(pm_cap / pm_rate, 2)
        if not pm.get("qualified"):
            pm_to_cap = pm.get("spend_to_cap")
            if pm_to_cap is None:
                pm_to_cap = pm_gap + pm_reward_spend
            pm_total = pm.get("cap_total_spend")
            if pm_total is None:
                pm_total = pm_spent + pm_to_cap
            lines.append(
                "- Pulse 特别奖赏 2.6%%：Apple Pay 已 ¥%s / 门槛 ¥%s，还差 ¥%s；月上限 %s RC 倒算共需刷 Apple Pay ¥%s，还需 ¥%s（过门槛 ¥%s + 计奖 ¥%s）"
                % (_fmt_money(pm_spent), _fmt_target(pm_target), _fmt_money(pm_gap),
                   _fmt_rc(pm_cap), _fmt_money(pm_total), _fmt_money(pm_to_cap),
                   _fmt_money(pm_gap), _fmt_money(pm_reward_spend))
            )
        else:
            line = "- Pulse 特别奖赏 2.6%%：Apple Pay 已 ¥%s，已满 ¥%s 门槛 ✅，已赚 %s RC" % (
                _fmt_money(pm_spent), _fmt_target(pm_target), _fmt_rc(pm.get("earned_rc") or 0))
            to_cap = pm.get("remaining_to_cap")
            if to_cap is not None and to_cap > 0.005:
                pm_total = pm.get("cap_total_spend")
                if pm_total is None:
                    pm_total = round(pm_spent + to_cap, 2)
                line += "；月上限 %s RC 倒算共需刷 Apple Pay ¥%s（已刷 ¥%s + 还可刷 ¥%s）" % (
                    _fmt_rc(pm_cap), _fmt_money(pm_total), _fmt_money(pm_spent), _fmt_money(to_cap))
            elif to_cap is not None:
                line += "（已到 %s RC 月上限）" % _fmt_rc(pm_cap)
            lines.append(line)

    din = prog.get("inland_dining") or {}
    din_target = rs.get("inland_dining_target") or INLAND_DINING_TARGET
    din_rate = rs.get("inland_dining_rate") or INLAND_DINING_RATE
    din_cap = din.get("cap_rc") or INLAND_DINING_CAP_RC
    if din:
        din_inland = din.get("inland_spent") or 0
        din_gap = din.get("remaining") or 0
        din_reward_spend = din.get("cap_reward_spend")
        if din_reward_spend is None:
            din_reward_spend = round(din_cap / din_rate, 2)
        if not din.get("qualified"):
            din_to_cap = din.get("spend_to_cap")
            if din_to_cap is None:
                din_to_cap = din_gap + din_reward_spend
            lines.append(
                "- 最红内地餐饮 3%%：内地签账已 ¥%s / 门槛 ¥%s，还差 ¥%s（餐饮已 ¥%s）；月上限 %s RC 倒算需达标后餐饮共 ¥%s，合计还需刷 ¥%s（过门槛 ¥%s + 餐饮 ¥%s）"
                % (_fmt_money(din_inland), _fmt_target(din_target), _fmt_money(din_gap),
                   _fmt_money(din.get("dining_spent") or 0), _fmt_rc(din_cap),
                   _fmt_money(din_reward_spend), _fmt_money(din_to_cap),
                   _fmt_money(din_gap), _fmt_money(din_reward_spend))
            )
        else:
            line = "- 最红内地餐饮 3%%：内地签账 ¥%s 已过 ¥%s 门槛 ✅，餐饮 ¥%s 已赚 %s RC" % (
                _fmt_money(din_inland), _fmt_target(din_target),
                _fmt_money(din.get("dining_spent") or 0), _fmt_rc(din.get("earned_rc") or 0))
            to_cap = din.get("remaining_dining_to_cap")
            if to_cap is not None and to_cap > 0.005:
                line += "；月上限 %s RC 倒算需达标后餐饮共 ¥%s，还可刷餐饮 ¥%s" % (
                    _fmt_rc(din_cap), _fmt_money(din_reward_spend), _fmt_money(to_cap))
            elif to_cap is not None:
                line += "（已到 %s RC 月上限）" % _fmt_rc(din_cap)
            lines.append(line)

    an = prog.get("annual_5x") or {}
    if an:
        lines.append(
            "- 最红自主 5X：全年邮件可见 ¥%s（约 HK$%s），距 HK$%s 还差约 HK$%s（仅无卡部分，不含线下）"
            % (_fmt_money(an.get("spent_cny") or 0), "{:,.0f}".format(float(an.get("spent_hkd") or 0)),
               "{:,.0f}".format(float(an.get("cap_hkd") or ANNUAL_5X_CAP_HKD)),
               "{:,.0f}".format(float(an.get("remaining_hkd") or 0)))
        )

    updated = doc.get("updated_at") or ""
    if updated:
        try:
            age = (date.fromisoformat(today) - date.fromisoformat(updated[:10])).days
        except ValueError:
            age = 0
        if age > stale_after:
            lines.append("- ⚠️ 已 %d 天没刷新汇丰流水（上次 %s）" % (age, updated[:16]))
        else:
            lines.append("- 更新于 %s（每日读邮件自动更新）" % updated[5:16])
    return lines


# --------------------------------------------------------------------------- #
# 文件
# --------------------------------------------------------------------------- #
def load_doc(data_dir):
    path = os.path.join(data_dir, "hsbc.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def save_doc(data_dir, doc):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "hsbc.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return path


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="汇丰 Pulse 邮件流水与返现进度")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", DEFAULT_DATA_DIR))
    ap.add_argument("--dry-run", action="store_true", help="只打印结果，不写文件")
    ap.add_argument("--list", action="store_true", help="打印本月每笔交易（仅终端输出）")
    args = ap.parse_args(argv)

    user = (os.environ.get("NETEASE_EMAIL") or "").strip()
    auth_code = (os.environ.get("NETEASE_AUTH_CODE") or "").strip()
    if not user or not auth_code:
        print("未配置 NETEASE_EMAIL / NETEASE_AUTH_CODE，跳过汇丰流水检查")
        return 0

    today = datetime.now(CST).date()
    try:
        M = connect(user, auth_code)
        try:
            txs = scan_transactions(M, today)
        finally:
            try:
                M.logout()
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001
        print("读取邮箱失败：%s: %s" % (type(exc).__name__, exc))
        return 1

    prev = load_doc(args.data_dir)
    doc = build_doc(txs, today=today.isoformat(), prev=prev)
    month = doc["month"]

    if args.list:
        for t in txs:
            if t["date"][:7] == month:
                print("  %s  %-22s %-20s %s%.2f" % (
                    t["date"], t["merchant"][:22], "/".join(tx_tags(t)), t["currency"], t["amount"]))

    if args.dry_run:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        path = save_doc(args.data_dir, doc)
        print("已写入 %s" % path)

    pm = doc["progress"]["pulse_mobile"]
    din = doc["progress"]["inland_dining"]
    print(
        "汇丰 %s：%d 笔 ¥%.2f（餐饮 ¥%.2f · Apple Pay ¥%.2f · 其他 ¥%.2f）"
        % (month, doc["count"], doc["total"],
           doc["categories"]["dining"]["amount"], doc["categories"]["applepay"]["amount"],
           doc["categories"]["other"]["amount"])
    )
    print(
        "  Pulse 特别奖赏：%s"
        % (("已过 ¥3,000 门槛，已赚 %.2f RC" % pm["earned_rc"]) if pm["qualified"]
           else ("还差 ¥%.2f 到 ¥3,000 门槛" % pm["remaining"]))
    )
    print(
        "  最红内地餐饮：%s"
        % (("已过 ¥1,200 门槛，已赚 %.2f RC" % din["earned_rc"]) if din["qualified"]
           else ("还差 ¥%.2f 到 ¥1,200 门槛" % din["remaining"]))
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
