# -*- coding: utf-8 -*-
"""龙湖天街 API 客户端（纯标准库，GitHub Actions 直接可用）。

功能：
1. refresh_token   —— token2key + key2token，把 token 有效期滚动重置为 30 天
2. sign_state      —— 查「今天是否已签到」（以服务端签到日历为准）
3. checkin         —— 每日签到，区分 成功 / 今日已签 / 风控 / 其他失败
4. fetch_profile   —— 成长值、等级、珑珠余额

两个签到入口共用同一登录态，只是活动编号不同：
- 小程序：「日日签 日日赚」  activity_no = ...0000
- App   ：「APP签到 奖励翻倍」activity_no = ...7000
同一天两个入口各签一次，成长值叠加。
"""

import base64
import hashlib
import json
import time
import urllib.error
import urllib.request
from datetime import datetime

BASE = "https://gw2c-hw-open.longfor.com"

# 小程序前端写死的签名密钥（来自 sign-in-prize 的 JS）
SIGN_SECRET_MICRO_APP = "Q74eKtH5LePYfSjIiflUbCL2gxjTa7rF"

API_KEY_MAIN = "c06753f1-3e68-437d-b592-b94656ea5517"
API_KEY_MEMBER = "98717e7a-a039-46af-8143-be7558a089c0"
API_KEY_WALLET = "f4a2290e-c382-45b7-949c-3253d07e9b5b"

# 小程序：日日签 日日赚
ACTIVITY_NO = "11111111111686241863606037740000"
# APP：APP签到 奖励翻倍
APP_ACTIVITY_NO = "11111111111736501868255956070000"

ACTIVITIES = (
    {"key": "mini", "name": "小程序", "activity_no": ACTIVITY_NO},
    {"key": "app", "name": "App", "activity_no": APP_ACTIVITY_NO},
)

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/144.0.0.0 Safari/537.36 MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI "
    "MiniProgramEnv/Mac MacWechat/WMPF MacWechat/3.8.7(0x13080712) "
    "UnifiedPCMacWechat(0xf2641d55) XWEB/25561"
)

THIRTY_DAYS = 30


class LonghuError(Exception):
    """业务层可读错误"""


# --------------------------------------------------------------------------
# 底层请求
# --------------------------------------------------------------------------

def _decode(text):
    """接口有时返回裸 JSON，有时返回 base64 包裹的 JSON，两种都兼容。"""
    text = text or ""
    try:
        return json.loads(text)
    except Exception:
        pass
    try:
        return json.loads(base64.b64decode(text).decode("utf-8"))
    except Exception:
        pass
    return {"code": "parse_error", "message": text[:200]}


def _request(method, url, headers, body=None, timeout=20):
    clean = {k: v for k, v in headers.items() if v not in (None, "")}
    data = None
    if method.upper() != "GET":
        data = json.dumps(body if body is not None else {}).encode("utf-8")
        clean.setdefault("Content-Type", "application/json;charset=UTF-8")
    req = urllib.request.Request(url, data=data, headers=clean, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "ignore")
    except Exception as exc:  # 网络层错误
        raise LonghuError("网络请求失败: %s" % exc)
    return _decode(text)


def sign_headers(body=None, ts=None):
    """复刻小程序签名：md5(排序参数用 | 连接 + '&' + 毫秒时间戳 + '&' + secret)。"""
    parts = []
    for key in sorted((body or {}).keys()):
        value = body[key]
        if isinstance(value, (dict, list)):
            continue
        text = str(value)
        if text.strip() and text != "null":
            parts.append("%s=%s" % (key, text))
    joined = "|".join(parts)
    ts = str(ts if ts is not None else int(time.time() * 1000))
    raw = (joined + "&" if joined else "") + ts + "&" + SIGN_SECRET_MICRO_APP
    return {
        "X-LONGZHU-TimeStamp": ts,
        "X-Client-Type": "microApp",
        "X-LONGZHU-Sign": hashlib.md5(raw.encode("utf-8")).hexdigest(),
    }


# --------------------------------------------------------------------------
# 业务接口
# --------------------------------------------------------------------------

def refresh_token(account):
    """滚动续期。成功返回 (True, 新token)，失败返回 (False, 原因)。

    token 本身通常不变，但服务端会把有效期重新算成 30 天。
    """
    token = account.get("token") or ""
    if not token:
        return False, "缺少 token"

    headers = {
        "lmToken": token,
        "X-LF-Bucode": account.get("bu_code", "C20400"),
        "X-LF-Api-Version": "v2_6_0",
        "X-LF-Channel": account.get("channel", "C2"),
        "X-LF-App-Version": "2.6.0",
        "User-Agent": account.get("user_agent") or DEFAULT_UA,
        "Origin": "https://longzhu.longfor.com",
        "Referer": "https://longzhu.longfor.com/",
    }
    headers.update(sign_headers({}))

    res = _request("POST", BASE + "/supera/mine/v2_6_0/token/token2key", headers, {})
    key = (res.get("data") or {}).get("key")
    if not key:
        return False, res.get("message") or "token2key 未返回 key（token 可能已失效）"

    wallet_headers = {
        "X-Gaia-Api-Key": API_KEY_WALLET,
        "systype": "WALLET",
        "User-Agent": account.get("user_agent") or DEFAULT_UA,
        "Origin": "https://longball.longhu.net",
        "Referer": "https://longball.longhu.net/",
    }
    res2 = _request(
        "POST",
        BASE + "/lmember-lpns-api-prod/api/lpns/auth/v1/key2token",
        wallet_headers,
        {"key": key, "buCode": account.get("bu_code", "C20400"), "channel": account.get("channel", "C2")},
    )
    data = res2.get("data") or {}
    if str(res2.get("code")) == "0000" and data.get("token"):
        return True, data["token"]
    return False, res2.get("message") or "key2token 未返回 token"


def _task_headers(account):
    """活动接口（page-info / clock）共用的请求头。"""
    headers = {
        "User-Agent": account.get("user_agent") or DEFAULT_UA,
        "Origin": "https://longzhu.longfor.com",
        "Referer": "https://longzhu.longfor.com/",
        "X-LF-DXRisk-Source": "5",
        "X-LF-Bu-Code": account.get("bu_code", "C20400"),
        "X-GAIA-API-KEY": API_KEY_MAIN,
        "X-LF-UserToken": account.get("token") or "",
        "X-LF-Channel": account.get("channel", "C2"),
        "X-LF-DXRisk-Captcha-Token": "undefined",
        "token": account.get("token") or "",
        "Content-Type": "application/json;charset=UTF-8",
    }
    fingerprint = (account.get("dx_token") or "").strip()
    if fingerprint:
        headers["X-LF-DXRisk-Token"] = fingerprint
    return headers


def _today_from(data):
    """用服务端时间判断「今天」，避免运行环境时区与龙湖不一致。"""
    raw = (data or {}).get("current_date_time")
    if raw:
        try:
            return datetime.fromtimestamp(int(raw) / 1000).date()
        except (TypeError, ValueError, OSError):
            pass
    return datetime.now().date()


def sign_state(account, activity_no=ACTIVITY_NO):
    """查询「今天是否已签到」。True=已签，False=未签，None=查不到。"""
    try:
        res = _request(
            "POST",
            BASE + "/lmarketing-task-api-mvc-prod/openapi/task/v1/signature/page-info",
            _task_headers(account),
            {"activity_no": activity_no},
        )
    except LonghuError:
        return None
    if str(res.get("code")) != "0000":
        return None

    data = res.get("data") or {}
    today = _today_from(data)
    for item in data.get("seven_days_signs") or []:
        try:
            day = (int(item.get("sign_year")), int(item.get("sign_month")), int(item.get("sign_day")))
        except (TypeError, ValueError):
            continue
        if day == (today.year, today.month, today.day):
            return int(item.get("sign_status") or 0) == 20
    return None


RISK_CODES = {"801810", "801811", "801812", "8040012", "8040016"}
CODE_HINT = {
    "801810": "风控拦截：当前(账号,设备指纹)评分偏低，需用同一指纹过一次滑块",
    "801811": "需要滑块验证：用同一指纹过一次滑块即可",
    "801812": "风控拦截：当前(账号,设备指纹)评分偏低，需用同一指纹过一次滑块",
    "8040012": "新(账号,指纹)组合需一次性人机验证，不是网络故障",
    "8040016": "新(账号,指纹)组合需一次性人机验证，不是网络故障",
}


def checkin(account, activity_no=ACTIVITY_NO, label="", captcha_token=""):
    """每日签到。返回 (status, message, reward)

    status: ok（签到成功）/ already（今日已签）/ risk（风控拒绝）/ fail（其他失败）
    """
    before = sign_state(account, activity_no)
    if before is True:
        return "already", "今日已签到", 0

    headers = _task_headers(account)
    if captcha_token:
        headers["X-LF-DXRisk-Captcha-Token"] = captcha_token
    try:
        res = _request(
            "POST",
            BASE + "/lmarketing-task-api-mvc-prod/openapi/task/v1/signature/clock",
            headers,
            {"activity_no": activity_no},
        )
    except LonghuError as exc:
        return "fail", "签到请求失败：%s" % exc, 0

    code = str(res.get("code") or "")
    data = res.get("data") or {}
    message = res.get("message") or ""

    if code == "0000":
        if data.get("is_popup") == 1:
            reward = 0
            for item in (data.get("reward_info") or []):
                try:
                    reward += int(item.get("reward_num") or 0)
                except (TypeError, ValueError):
                    pass
            return "ok", "签到成功，获得 %d 成长值" % reward, reward
        # is_popup=0 有两种可能：本来已签，或接口假成功。用日历复核。
        after = sign_state(account, activity_no)
        if after is False:
            return "fail", "签到接口返回成功但日历仍显示未签，请稍后重试", 0
        return "already", "今日已签到", 0

    if "未登录" in message or "登录已过期" in message or code == "801001":
        return "fail", "鉴权失败：token 已失效，需要重新登录", 0

    # 兜底：接口报错但可能实际上已经签上
    if sign_state(account, activity_no) is True:
        return "ok", "签到成功（接口返回 %s，已按日历确认）" % code, 0

    hint = CODE_HINT.get(code, "")
    detail = "%s（code=%s%s）" % (message or "未知错误", code or "无", "，" + hint if hint else "")
    if code in RISK_CODES:
        return "risk", detail, 0
    return "fail", "签到失败：%s" % detail, 0


def fetch_profile(account):
    """拉取成长值 / 等级 / 珑珠余额。token 无效时抛 LonghuError。"""
    headers = {
        "User-Agent": account.get("user_agent") or DEFAULT_UA,
        "lmToken": account.get("token") or "",
        "X-Gaia-Api-Key": API_KEY_MEMBER,
        "X-LF-Bucode": account.get("bu_code", "C20400"),
        "X-LF-Channel": account.get("channel", "C2"),
        "X-LF-Api-Version": "v2_6_0",
    }
    res = _request("GET", BASE + "/supera/member/api/bff/pages/v2_6_0/v1/user-info", headers)
    if str(res.get("code")) != "0000":
        raise LonghuError(res.get("message") or "用户信息查询失败")

    data = res.get("data") or {}
    profile = {
        "growth_value": int(data.get("growthValue") or 0),
        "level_name": data.get("levelName") or "",
        "nickname": data.get("nickName") or data.get("nickname") or "",
        "phone": data.get("desensitizePhone") or "",
    }

    try:
        res2 = _request("GET", BASE + "/supera/member/api/bff/pages/v2_6_0/v2/user-lz-balance", dict(headers))
        if str(res2.get("code")) == "0000":
            bdata = res2.get("data") or {}
            profile["balance"] = float(bdata.get("balance") or 0)
            profile["expiring_lz"] = float(bdata.get("expiringLz") or 0)
    except LonghuError:
        pass
    return profile


def expire_at(seconds=THIRTY_DAYS * 86400):
    """按当前时间推算 token 到期日（YYYY-MM-DD，北京时间）。"""
    from datetime import timedelta, timezone

    cst = timezone(timedelta(hours=8))
    return (datetime.now(cst) + timedelta(seconds=seconds)).strftime("%Y-%m-%d")
