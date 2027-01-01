#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""海航金鹏俱乐部消费积分检测（只读网易邮箱里的官方电子对账单）

用法：
  python hna_miles/check.py                # 读邮箱里最新一封金鹏电子对账单，写 docs/data/hna_miles.json
  python hna_miles/check.py --dry-run      # 只打印结果，不写文件
  python hna_miles/check.py --scan 600     # 每个文件夹最多扫描最近 N 封邮件头（默认 400）

环境变量（GitHub Secrets，与亚洲万里通共用）：
  NETEASE_EMAIL       网易邮箱地址
  NETEASE_AUTH_CODE   网易邮箱 IMAP 授权码（不是登录密码）

说明：
  - 金鹏俱乐部每月给会员发一封「电子对账单」邮件，内含消费积分余额、账单日期、
    当月累积/使用积分等。本脚本只读邮件，不登录官网（官网 SESSION 只有几小时寿命）。
  - 没读到新对账单 → 视为积分没有变动：保留上次余额与有效期（有效期只随积分变动而变）。
  - 全程只读（IMAP readonly + BODY.PEEK），不会把邮件标为已读，也不会修改或删除邮件。
  - docs/data/hna_miles.json 是公开文件：只存脱敏余额、脱敏卡号和月份级别等，
    不保存会员姓名、邮箱、完整卡号等个人信息。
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
# 需要扫描的文件夹（按解码后的名字匹配）
SCAN_FOLDERS = ("INBOX", "订阅邮件", "广告邮件", "垃圾邮件")
# 发件人/主题识别：只认「金鹏」相关，避免把银行电子对账单误判进来
# （转发来的对账单主题仍会保留「金鹏」字样）
FROM_HINTS = ("hnair", "金鹏", "fortune wings", "fortune club")
SUBJECT_HINTS = ("金鹏", "fortune wings")
# 每 10 天核对一次；超过这么多天没执行过一次检查才提示
STALE_AFTER = 30
# 积分有效期提醒阈值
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
    """把 HTML 粗略转成纯文本（去掉 script/style 与标签）。"""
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


def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _to_date(y, m, d):
    try:
        return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return ""


def parse_statement_text(text):
    """从金鹏电子对账单邮件正文解析积分信息；不是对账单则返回 None。

    对账单页面（HTML 转文本后）关键字段示例：
      会员级别： 红卡   账单日期： 2026-07-31
      消费积分余额 46103.50 积分 / 可用消费积分 46103.50 积分
      当月累积消费积分 0.00 积分 / 当月定级积分 0.00 / 当月定级航段 0.00 次
      当月使用消费积分 0.00 积分
    """
    if not text:
        return None
    norm = text.replace("\u00a0", " ").replace("\u3000", " ")
    flat = re.sub(r"[ \t]+", " ", norm)

    # 余额：优先「消费积分余额」，其次「可用消费积分」
    balance = None
    for pat in (
        r"消费积分余额\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)",
        r"可用消费积分\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)",
    ):
        m = re.search(pat, flat)
        if m:
            balance = _num(m.group(1))
            if balance is not None:
                break
    if balance is None:
        return None

    # 账单日期（没有就留空，后面用邮件发送日期兜底）
    statement_date = ""
    m = re.search(
        r"账单日期\s*[:：]?\s*(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", flat
    )
    if m:
        statement_date = _to_date(m.group(1), m.group(2), m.group(3))

    level = ""
    m = re.search(r"会员级别\s*[:：]?\s*([^\s，,;；|]{1,8})", flat)
    if m:
        level = m.group(1).strip()

    def grab(pat):
        m = re.search(pat, flat)
        return _num(m.group(1)) if m else None

    month_earned = grab(r"当月累积消费积分\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)")
    month_used = grab(r"当月使用消费积分\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)")
    tier_points = grab(r"当月定级积分\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)")
    tier_segments = grab(r"当月定级航段\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)")
    tier_earned = grab(r"当月累积积分\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)")

    # 有效期（对账单里不一定有；没有就用历史数据里的有效期）
    expiry = ""
    m = re.search(
        r"(?:积分)?有效期(?:至|到)?\s*[:：]?\s*(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})",
        flat,
    )
    if m:
        expiry = _to_date(m.group(1), m.group(2), m.group(3))

    return {
        "balance": balance,
        "statement_date": statement_date,
        "level": level,
        "month_earned": month_earned,
        "month_used": month_used,
        "tier_points": tier_points,
        "tier_segments": tier_segments,
        "tier_earned": tier_earned,
        "expiry": expiry,
    }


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


def _decode_mutf7(s):
    """把 IMAP 的 MUTF-7 文件夹名解成中文（仅用于匹配）。"""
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
        # 形如 (\HasNoChildren) "/" "&V4NXPpCuTvY-"
        m = re.search(r'\s"[^"]*"\s+"?([^"]*)"?\s*$', line)
        if not m:
            continue
        raw_name = m.group(1)
        out.append((raw_name, _decode_mutf7(raw_name)))
    return out


def _is_hna(from_header, subject):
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


def _sort_key(date_str):
    try:
        return parsedate_to_datetime(date_str).timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def scan_mailbox(M, scan_limit=400, max_parse=4, log=print):
    """在邮箱里找最新一封可解析的金鹏电子对账单，返回解析结果（含邮件元信息）。"""
    wanted = set(SCAN_FOLDERS)
    folders = [(raw, name) for raw, name in list_folders(M) if name in wanted]
    if not folders:
        folders = [("INBOX", "INBOX")]

    candidates = []  # (timestamp, uid, raw_folder, folder, subject, date_str)
    scanned = 0
    for raw_name, name in folders:
        try:
            typ, d = M.select('"%s"' % raw_name, readonly=True)
            if typ != "OK":
                continue
            typ, d = M.uid("search", None, "ALL")
            uids = (d[0].split() if d and d[0] else [])
            if not uids:
                continue
            uids = uids[-scan_limit:]
            headers = _fetch_headers(M, uids)
            scanned += len(headers)
            for uid in headers:
                msg = email.message_from_bytes(headers[uid])
                frm = _header_decode(msg.get("From", ""))
                subj = _header_decode(msg.get("Subject", ""))
                if not _is_hna(frm, subj):
                    continue
                date_str = msg.get("Date", "")
                candidates.append((_sort_key(date_str), uid, raw_name, name, subj, date_str))
        except Exception as exc:  # noqa: BLE001
            log("扫描文件夹 %s 失败：%s" % (name, exc))
    log("本次扫描 %d 封邮件头，其中金鹏相关 %d 封" % (scanned, len(candidates)))

    candidates.sort(reverse=True)  # 新的在前
    tried = 0
    for ts, uid, raw_name, name, subj, date_str in candidates:
        if tried >= max_parse:
            break
        tried += 1
        try:
            typ, d = M.select('"%s"' % raw_name, readonly=True)
            if typ != "OK":
                continue
        except Exception:  # noqa: BLE001
            continue
        full = fetch_message(M, uid)
        if full is None:
            continue
        parsed = parse_statement_text(message_text(full))
        if not parsed:
            continue
        try:
            sent_day = parsedate_to_datetime(date_str).astimezone(CST).date().isoformat()
        except Exception:  # noqa: BLE001
            sent_day = ""
        parsed.update({"uid": uid, "folder": name, "subject": subj, "mail_date": sent_day})
        log("解析成功：%s 文件夹 UID %s｜%s｜主题：%s" % (name, uid, sent_day, subj))
        return parsed
    return None


# --------------------------------------------------------------------------- #
# 结果文件 / 摘要
# --------------------------------------------------------------------------- #
def _today_str(today=None):
    if today:
        return today
    return datetime.now(CST).date().isoformat()


def _now_str(now=None):
    return (now or datetime.now(CST)).strftime("%Y-%m-%d %H:%M:%S")


def _warn_level(expiry, today):
    """返回 (days_left, warn_level)。"""
    days_left = None
    if expiry:
        try:
            days_left = (date.fromisoformat(expiry) - date.fromisoformat(today)).days
        except ValueError:
            pass
    if days_left is None:
        return None, "unknown"
    if days_left < 0:
        return days_left, "expired"
    if days_left <= URGENT_DAYS:
        return days_left, "urgent"
    if days_left <= WARN_DAYS:
        return days_left, "warn"
    return days_left, "normal"


def build_doc(parsed, prev=None, today=None, now=None):
    """把对账单解析结果合并历史数据，生成公开的数据文档（余额、卡号脱敏）。"""
    today = _today_str(today)
    prev = prev or {}

    # 有效期：对账单里有就用新的，没有就沿用上次已知的
    expiry = parsed.get("expiry") or prev.get("expiry") or ""
    days_left, warn_level = _warn_level(expiry, today)
    if not expiry:
        expiry = ""

    def masked(value, old_key):
        if value is None:
            return prev.get(old_key, "")
        return mask_points(value)

    return {
        "updated_at": _now_str(now),
        "checked_at": _now_str(now),
        "source": "mail",
        "card_masked": prev.get("card_masked") or mask_card(parsed.get("card", "")),
        "level": parsed.get("level") or prev.get("level") or "",
        "balance_masked": mask_points(parsed.get("balance")),
        "expiry": expiry,
        "days_left": days_left,
        "warn_level": warn_level,
        "warn_days": WARN_DAYS,
        "urgent_days": URGENT_DAYS,
        "statement_date": parsed.get("statement_date") or prev.get("statement_date") or "",
        "month_earned_masked": masked(parsed.get("month_earned"), "month_earned_masked"),
        "month_used_masked": masked(parsed.get("month_used"), "month_used_masked"),
        "month_tier_points_masked": masked(parsed.get("tier_points"), "month_tier_points_masked"),
        "month_tier_segments_masked": masked(parsed.get("tier_segments"), "month_tier_segments_masked"),
        "mail_subject": parsed.get("subject") or "",
        "mail_date": parsed.get("mail_date") or "",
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


def mark_checked_no_mail(data_dir, now=None):
    """没读到新对账单：保留上次余额与有效期，只更新核对时间。"""
    doc = load_doc(data_dir) or {}
    if not doc:
        return None
    doc["checked_at"] = _now_str(now)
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

    stmt = doc.get("statement_date")
    parts = []
    if stmt:
        parts.append("对账单 %s" % stmt)
        earned = doc.get("month_earned_masked")
        used = doc.get("month_used_masked")
        bits = []
        if earned not in (None, ""):
            bits.append("当月累积 %s" % earned)
        if used not in (None, ""):
            bits.append("当月使用 %s" % used)
        if bits:
            parts.append("，".join(bits))
    if parts:
        lines.append("- " + " · ".join(parts) + "（每月一封，未收到新账单＝无变动）")
    else:
        lines.append("- 对账单：尚未读到金鹏对账单邮件（没收到新账单＝无变动）")

    if doc.get("checked_at"):
        lines.append("- 上次核对邮件：%s（每 10 天一次）" % doc["checked_at"][:10])

    stale = None
    if d0 is not None and doc.get("checked_at"):
        try:
            ck = date.fromisoformat(doc["checked_at"][:10])
            stale = (d0 - ck).days
        except ValueError:
            stale = None
    if stale is not None and stale > stale_after:
        lines.append("- ⚠️ 已 %d 天没执行海航核对（上次 %s）" % (stale, doc.get("checked_at")))
    return lines


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="海航金鹏消费积分检测（只读邮件对账单）")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", DEFAULT_DATA_DIR))
    ap.add_argument("--scan", type=int, default=400, help="每个文件夹最多扫描最近 N 封邮件头")
    ap.add_argument("--dry-run", action="store_true", help="只打印结果，不写文件")
    args = ap.parse_args(argv)

    user = (os.environ.get("NETEASE_EMAIL") or "").strip()
    auth_code = (os.environ.get("NETEASE_AUTH_CODE") or "").strip()
    if not user or not auth_code:
        print("未配置 NETEASE_EMAIL / NETEASE_AUTH_CODE，跳过海航金鹏检查")
        return 0

    today = datetime.now(CST).date()
    try:
        M = connect(user, auth_code)
        try:
            parsed = scan_mailbox(M, scan_limit=args.scan)
        finally:
            try:
                M.logout()
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001
        print("读取邮箱失败：%s: %s" % (type(exc).__name__, exc))
        return 1

    if parsed is None:
        prev = load_doc(args.data_dir)
        if prev is None:
            print("邮箱里没找到金鹏对账单邮件，且没有历史数据，跳过")
            return 0
        print(
            "没读到新的金鹏对账单邮件，视为积分无变动；保留上次数据（余额 %s，有效期 %s）"
            % (prev.get("balance_masked") or "-", prev.get("expiry") or "-")
        )
        if not args.dry_run:
            mark_checked_no_mail(args.data_dir)
        return 0

    prev = load_doc(args.data_dir)
    doc = build_doc(parsed, prev, today=today.isoformat())
    if args.dry_run:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        path = save_doc(args.data_dir, doc)
        print("已写入 %s" % path)
    print(
        "海航金鹏：消费积分 %s，有效期至 %s（还剩 %s 天），对账单 %s"
        % (
            doc["balance_masked"],
            doc["expiry"] or "-",
            doc["days_left"] if doc["days_left"] is not None else "-",
            doc["statement_date"] or "-",
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
