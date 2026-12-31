# -*- coding: utf-8 -*-
"""龙湖 App 端「手机号 + 短信验证码」登录（纯标准库）。

来源：JunedQQ/longhu-checkin 的 app/login.py（MIT）。
签名算法（App 内嵌 H5 的 getSignHeader）：
    params_str = 按 key 排序的 "k=v" 用 "|" 连接（跳过空值 / null）
    sign = md5( [params_str + "&"] + 毫秒时间戳 + "&" + SIGN_SECRET_APP )
注意：App 端（X-Client-Type: app）必须用 SIGN_SECRET_APP，
      小程序密钥 SIGN_SECRET_MICRO_APP 只用于签到接口。
"""

import base64
import hashlib
import json
import time
import urllib.error
import urllib.request

BASE = "https://gw2c-hw-open.longfor.com"
API_VERSION = "v1_30_2"
BU_CODE = "L00602"
CHANNEL = "L0"
APP_VERSION = "1.30.2"

SIGN_SECRET_APP = "20jtGtg5TQ9V1A3Q4RsxBzJqb@^WUS%m"

SEND_SMS_PATH = "/supera/mine/%s/publicApi/login/sendSmsCodeSecret" % API_VERSION
LOGIN_PATH = "/supera/mine/%s/publicApi/login/smsCodeSecret" % API_VERSION


class LoginError(Exception):
    """登录接口返回了业务错误。"""

    def __init__(self, code, message, extra_code=""):
        self.code = str(code)
        self.message = message
        self.extra_code = str(extra_code or "")
        super(LoginError, self).__init__("[%s] %s" % (self.extra_code or self.code, self.message))


def _js_str(value):
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def _normalize(params):
    """对齐前端 n$3()：排序后 k=v 用 '|' 连接，跳过空值/null。"""
    parts = []
    for key in sorted(params.keys()):
        value = params[key]
        if isinstance(value, list):
            chunks = ["["]
            if not value:
                chunks.append("]")
            else:
                for i, item in enumerate(value):
                    if isinstance(item, list):
                        chunks.append(json.dumps(item, separators=(",", ":")))
                    elif isinstance(item, dict):
                        chunks.append("{" + _normalize(item) + "}")
                    else:
                        chunks.append(_js_str(item))
                    chunks.append("," if i < len(value) - 1 else "]")
            value = "".join(chunks)
        elif isinstance(value, dict):
            value = "{" + _normalize(value) + "}"
        text = _js_str(value)
        if text.strip() and text != "null":
            parts.append("%s=%s" % (key, text))
    return "|".join(parts)


def sign_headers(body, client="app", ts=None):
    secrets = {
        "app": SIGN_SECRET_APP,
        "microApp": "Q74eKtH5LePYfSjIiflUbCL2gxjTa7rF",
    }
    joined = _normalize(body)
    stamp = str(ts if ts is not None else int(time.time() * 1000))
    raw = (joined + "&" if joined else "") + stamp + "&" + secrets[client]
    return {
        "X-LONGZHU-TimeStamp": stamp,
        "X-Client-Type": client,
        "X-LONGZHU-Sign": hashlib.md5(raw.encode("utf-8")).hexdigest(),
    }


def _common_headers():
    return {
        "X-LF-Bucode": BU_CODE,
        "Accept": "*/*",
        "X-LF-Api-Version": API_VERSION,
        "X-LF-App-Version": APP_VERSION,
        "X-LF-Stage": "RELEASE",
        "X-Gaia-Api-Key": "98717e7a-a039-46af-8143-be7558a089c0",
        "X-LF-Channel": CHANNEL,
        "Accept-Language": "zh-Hans-CN;q=1.0",
        "User-Agent": "com.longfor.supera/%s iOS/26.6" % APP_VERSION,
        "X-LF-Bundle-id": "com.longfor.supera",
        "Content-Type": "application/json",
    }


def _post(path, body, timeout=20):
    headers = _common_headers()
    headers.update(sign_headers(body))
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "ignore")
    except Exception as exc:
        raise LoginError("network", "网络请求失败: %s" % exc)
    try:
        data = json.loads(text)
    except ValueError:
        raise LoginError("parse", "响应不是 JSON: %s" % text[:120])
    code = str(data.get("code", ""))
    extra = str(data.get("extraCode", "") or "")
    if code != "200":
        raise LoginError(code, data.get("message") or data.get("extraMessage") or "请求失败", extra)
    return data.get("data") or {}


def b64_mobile(mobile):
    """手机号 base64（App 的请求体格式）。"""
    return base64.b64encode(str(mobile).strip().encode()).decode()


def send_sms_code(mobile, fingerprint, risk_token="", prefix="+86"):
    """发送短信验证码。risk_token 为顶象滑块凭证，格式 "<token>:<指纹>"。"""
    body = {
        "channel": CHANNEL,
        "buCode": BU_CODE,
        "mobile": b64_mobile(mobile),
        "prefix": prefix,
        "fingerprint": fingerprint,
    }
    if risk_token:
        body["riskToken"] = risk_token
    return _post(SEND_SMS_PATH, body)


def login_by_code(mobile, code, fingerprint, prefix="+86"):
    """用短信验证码登录，成功返回 {"token": ..., "lmid": ..., "isNew": ...}。"""
    body = {
        "buCode": BU_CODE,
        "channel": CHANNEL,
        "code": str(code).strip(),
        "fingerprint": fingerprint,
        "prefix": prefix,
        "mobile": b64_mobile(mobile),
    }
    return _post(LOGIN_PATH, body)
