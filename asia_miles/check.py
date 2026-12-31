#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""亚洲万里通（Asia Miles）里数到期检测（GitHub Actions / 本地均可运行）

用法：
  python asia_miles/check.py                 # 只读网易邮箱，解析国泰账户概要邮件，写 docs/data/asia_miles.json
  python asia_miles/check.py --scan 600      # 最多扫描收件箱最近 N 封邮件头（默认 400）
  python asia_miles/check.py --dry-run       # 只打印结果，不写文件

环境变量（GitHub Secrets）：
  NETEASE_EMAIL       网易邮箱地址（例如 yourname@163.com）
  NETEASE_AUTH_CODE   网易邮箱 IMAP 授权码（不是登录密码）

说明：
  - 国泰官网登录有短信验证码/Passkey，不做自动登录；本脚本只读官方发来的邮件。
  - 全程只读（IMAP readonly + BODY.PEEK），不会把邮件标为已读，也不会修改或删除邮件。
  - 里数余额只写脱敏值到公开的 docs/data/asia_miles.json（例如 359,***）。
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
# 只处理国泰/亚洲万里通官方发件域名（子域名一并匹配）
FROM_DOMAINS = ("cathaypacific.com", "asiamiles.com")
# 主题优先候选：账户概要/账单/到期提醒等（繁体一并覆盖）
SUBJECT_HINT = re.compile(
    r"账户概要|賬戶概要|账户资讯|賬戶資訊|account\s*summary|月结单|月結單|月结|到期|expir",
    re.I,
)
# 提醒阈值：距到期 ≤90 天标注意，≤30 天重点提醒
WARN_DAYS = 90
URGENT_DAYS = 30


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
    """把 HTML 邮件正文粗略转成纯文本。"""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|tr|table|h[1-6]|li)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return html_lib.unescape(text)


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


def _to_date(y, m, d):
    try:
        return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return ""


_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _en_date(day, mon, year):
    key = str(mon).lower()[:3]
    if key in _MONTHS:
        return _to_date(year, _MONTHS[key], day)
    return ""


def _clean_number(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else 0


def mask_balance(value):
    """余额脱敏：保留千位以上，末三位变 *（例如 359261 -> 359,***）。"""
    if value <= 0:
        return "0"
    if value < 1000:
        return "***"
    return "{:,},***".format(value // 1000)


def parse_summary_text(text):
    """从账户概要邮件正文解析里数、有效期、结算日。解析失败返回 None。"""
    if not text:
        return None
    norm = text.replace("\u00a0", " ").replace("\u3000", " ")
    flat = re.sub(r"[ \t]+", " ", norm)

    # 有效期（中文，优先）：有效期至2027年9月30日
    expiry = ""
    m = re.search(r"有效期至\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", flat)
    if m:
        expiry = _to_date(m.group(1), m.group(2), m.group(3))
    if not expiry:
        m = re.search(r"有效期至\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", flat)
        if m:
            expiry = _to_date(m.group(1), m.group(2), m.group(3))
    if not expiry:
        m = re.search(
            r"(?:Valid\s+until|Valid\s+through|Expir(?:es|y|e)(?:\s+on)?)\s*[:\-]?\s*"
            r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})",
            flat,
            re.I,
        )
        if m:
            expiry = _en_date(m.group(1), m.group(2), m.group(3))
    if not expiry:
        return None

    # 里数余额：中文「亚洲万里通」里数 359,261 / 英文 Asia Miles 359,261
    balance = 0
    m = re.search(r"「?(?:亚洲万里通|亞洲萬里通)」?\s*里数\s*[:：]?\s*([\d][\d,]*)", flat)
    if not m:
        m = re.search(r"Asia\s+Miles\s*(?:balance)?\s*[:：]?\s*([\d][\d,]*)", flat, re.I)
    if m:
        balance = _clean_number(m.group(1))
    if balance <= 0:
        return None

    # 结算截至日（数据截至）
    as_of = ""
    m = re.search(r"结算截至\s*[:：]?\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", flat)
    if not m:
        m = re.search(r"结算截至\s*[:：]?\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", flat)
    if not m:
        m = re.search(
            r"(?:Statement\s+as\s+of|As\s+at|as\s+of)\s*[:\-]?\s*(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})",
            flat,
            re.I,
        )
        if m:
            as_of = _en_date(m.group(1), m.group(2), m.group(3))
    else:
        as_of = _to_date(m.group(1), m.group(2), m.group(3))

    # 会员编号（脱敏保存）
    member = ""
    m = re.search(r"会员编号\s*[:：]\s*([0-9Xx*\s]{6,})", flat)
    if m:
        member = re.sub(r"\s+", " ", m.group(1)).strip()

    return {
        "balance": balance,
        "expiry": expiry,
        "as_of": as_of,
        "member": member,
    }


# --------------------------------------------------------------------------- #
# IMAP 读取（只读）
# --------------------------------------------------------------------------- #
def connect(user, auth_code, host=IMAP_HOST, port=IMAP_PORT, timeout=30):
    M = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)
    # 网易邮箱要求客户端先发送 ID 命令，否则可能拒绝登录
    try:
        M.xatom("ID", '("name" "wbcheck" "version" "1.0" "vendor" "wbcheck")')
    except Exception:  # noqa: BLE001
        pass
    M.login(user, auth_code)
    return M


def _is_cathay(from_header):
    low = (from_header or "").lower()
    return any(d in low for d in FROM_DOMAINS)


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


def scan_mailbox(M, scan_limit=400, max_parse=6, log=print):
    """在收件箱里找国泰邮件，返回解析成功的最新一封（含邮件元信息）。"""
    typ, d = M.select("INBOX", readonly=True)
    if typ != "OK":
        raise RuntimeError("打开收件箱失败：%s" % (d,))
    typ, d = M.uid("search", None, "ALL")
    uids = (d[0].split() if d and d[0] else [])
    if not uids:
        log("收件箱为空")
        return None
    # 取最近 scan_limit 封
    uids = uids[-scan_limit:]
    headers = _fetch_headers(M, uids)
    log("收件箱共 %d 封，本次扫描 %d 封邮件头" % (len(uids), len(headers)))

    candidates = []  # (uid, from, subject, date)
    for uid in sorted(headers, reverse=True):  # 新的在前
        msg = email.message_from_bytes(headers[uid])
        frm = _header_decode(msg.get("From", ""))
        if not _is_cathay(frm):
            continue
        subj = _header_decode(msg.get("Subject", ""))
        candidates.append((uid, frm, subj, msg.get("Date", "")))

    log("其中来自国泰/亚洲万里通的邮件 %d 封" % len(candidates))
    if not candidates:
        return None
    # 主题命中「账户概要/账单/到期」的优先，其余国泰邮件作为兜底（防止主题格式变化）
    hinted = [c for c in candidates if SUBJECT_HINT.search(c[2])]
    fallback = [c for c in candidates if not SUBJECT_HINT.search(c[2])][:3]
    order = hinted + fallback
    tried = 0
    for uid, frm, subj, date_str in order:
        if tried >= max_parse:
            break
        tried += 1
        full = fetch_message(M, uid)
        if full is None:
            continue
        parsed = parse_summary_text(message_text(full))
        if not parsed:
            continue
        try:
            sent_day = parsedate_to_datetime(date_str).astimezone(CST).date().isoformat()
        except Exception:  # noqa: BLE001
            sent_day = ""
        parsed.update({"uid": uid, "subject": subj, "from": frm, "mail_date": sent_day})
        log("解析成功：UID %s｜%s｜主题：%s" % (uid, sent_day, subj))
        return parsed
    return None


# --------------------------------------------------------------------------- #
# 结果文件 / 摘要
# --------------------------------------------------------------------------- #
def _today_str(today=None):
    if today:
        return today
    return datetime.now(CST).date().isoformat()


def build_doc(parsed, today=None, now=None):
    """把解析结果转成对外公开的数据文档（余额脱敏）。"""
    today = _today_str(today)
    d0 = date.fromisoformat(today)
    expiry = date.fromisoformat(parsed["expiry"])
    days_left = (expiry - d0).days
    if days_left < 0:
        level = "expired"
    elif days_left <= URGENT_DAYS:
        level = "urgent"
    elif days_left <= WARN_DAYS:
        level = "warn"
    else:
        level = "normal"
    return {
        "updated_at": (now or datetime.now(CST)).strftime("%Y-%m-%d %H:%M:%S"),
        "as_of": parsed.get("as_of") or parsed.get("mail_date") or "",
        "expiry": expiry.isoformat(),
        "days_left": days_left,
        "warn_level": level,
        "warn_days": WARN_DAYS,
        "urgent_days": URGENT_DAYS,
        "balance_masked": mask_balance(parsed.get("balance") or 0),
        "member_masked": parsed.get("member") or "",
        "source_subject": parsed.get("subject") or "",
        "source_date": parsed.get("mail_date") or "",
    }


def save_doc(data_dir, doc):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "asia_miles.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return path


def load_doc(data_dir):
    path = os.path.join(data_dir, "asia_miles.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def _stale_days(doc, today):
    """数据截至日至今天数（用于提示多久没见过新邮件）。"""
    src = doc.get("as_of") or doc.get("source_date") or ""
    try:
        return (date.fromisoformat(today) - date.fromisoformat(src)).days
    except Exception:  # noqa: BLE001
        return None


def digest_lines(data_dir, day=None, stale_after=45):
    """供每日日报合并使用的亚洲万里通摘要行（没有数据时返回空列表）。"""
    doc = load_doc(data_dir)
    if not doc or not doc.get("expiry"):
        return []
    today = day or _today_str()
    try:
        d0 = date.fromisoformat(today)
        expiry = date.fromisoformat(doc["expiry"])
        days = (expiry - d0).days
    except Exception:  # noqa: BLE001
        return []
    lines = ["### ✈️ 亚洲万里通", ""]
    bal = doc.get("balance_masked") or ""
    suffix = "（里数 %s）" % bal if bal else ""
    if days < 0:
        lines.append("- 🚨 里数已过期 %d 天%s；有需求请联系国泰客服咨询" % (-days, suffix))
    elif days <= URGENT_DAYS:
        lines.append(
            "- 🚨 里数 %d 天内到期：有效期至 %s，还剩 %d 天%s。尽快赚取或兑换 1 次里数，即可续期 18 个月"
            % (URGENT_DAYS, doc["expiry"], days, suffix)
        )
    elif days <= WARN_DAYS:
        lines.append(
            "- ⚠️ 里数 %d 天内到期：有效期至 %s，还剩 %d 天%s。赚取或兑换 1 次里数即可续期 18 个月"
            % (WARN_DAYS, doc["expiry"], days, suffix)
        )
    else:
        lines.append("- 里数 %s · 有效期至 %s（还剩 %d 天）" % (bal or "-", doc["expiry"], days))
    stale = _stale_days(doc, today)
    if stale is not None and stale > stale_after:
        lines.append("- ⚠️ 已 %d 天没收到新的账户概要邮件，数据截至 %s，建议登录国泰官网核对" % (stale, doc.get("as_of") or doc.get("source_date")))
    return lines


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="亚洲万里通里数到期检测（只读网易邮箱）")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", DEFAULT_DATA_DIR))
    ap.add_argument("--scan", type=int, default=400, help="最多扫描收件箱最近 N 封邮件头（默认 400）")
    ap.add_argument("--dry-run", action="store_true", help="只打印结果，不写文件")
    args = ap.parse_args(argv)

    user = (os.environ.get("NETEASE_EMAIL") or "").strip()
    auth_code = (os.environ.get("NETEASE_AUTH_CODE") or "").strip()
    if not user or not auth_code:
        print("未配置 NETEASE_EMAIL / NETEASE_AUTH_CODE，跳过亚洲万里通检查")
        return 0

    M = None
    try:
        M = connect(user, auth_code)
        parsed = scan_mailbox(M, scan_limit=args.scan)
    except Exception as exc:  # noqa: BLE001
        print("亚洲万里通检查失败：%s: %s" % (type(exc).__name__, exc))
        return 1
    finally:
        if M is not None:
            try:
                M.logout()
            except Exception:  # noqa: BLE001
                pass

    if not parsed:
        print("未在收件箱中找到可解析里数有效期的国泰账户概要邮件")
        return 1

    doc = build_doc(parsed)
    if args.dry_run:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        path = save_doc(args.data_dir, doc)
        print("已写入 %s" % path)
    print(
        "亚洲万里通：里数 %s，有效期至 %s（还剩 %d 天，数据截至 %s）"
        % (doc["balance_masked"], doc["expiry"], doc["days_left"], doc["as_of"] or "-")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
