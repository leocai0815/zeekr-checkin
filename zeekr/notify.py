# -*- coding: utf-8 -*-
"""推送通知（可选）：Server酱 Turbo 首选（微信服务号接收），兼容 WxPusher（App 接收）。

- Server酱：POST https://sctapi.ftqq.com/<SendKey>.send  （title + desp），成功 code=0 且 data.errno=0
- WxPusher：POST /api/send/message/simple-push（SPT 方式），成功 code=1000
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

SERVERCHAN_URL = "https://sctapi.ftqq.com/%s.send"
WXPUSHER_URL = "https://wxpusher.zjiecode.com/api/send/message/simple-push"


def to_plain(text):
    """把日报用的 Markdown 去掉标记转成纯文本（WxPusher 按纯文本展示）。"""
    out = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s or set(s) == {"-"} or set(s) <= {"—", "-", " "}:
            if out and out[-1] != "":
                out.append("")
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        if s.startswith("- "):
            s = "• " + s[2:]
        out.append(s)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _post(url, data, content_type):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": content_type}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8")), ""
    except (urllib.error.URLError, OSError) as e:
        return None, "无法连接推送服务：%s" % e
    except Exception as e:  # noqa: BLE001
        return None, "推送服务返回解析失败：%s" % e


def send_serverchan(sendkey, title, desp):
    """Server酱 Turbo 发送。成功返回空串，失败返回原因。"""
    if not sendkey:
        return "未配置 Server酱 SendKey，跳过推送"
    body = urllib.parse.urlencode({"title": title[:32], "desp": desp}).encode("utf-8")
    result, err = _post(SERVERCHAN_URL % sendkey, body, "application/x-www-form-urlencoded")
    if err:
        return err
    if not isinstance(result, dict):
        return "Server酱返回格式异常"
    if result.get("code") != 0:
        return "Server酱拒绝推送（code=%s）：%s" % (result.get("code"), result.get("message") or "")
    data = result.get("data") or {}
    if isinstance(data, dict) and data.get("errno") not in (None, 0):
        return "Server酱投递失败（errno=%s）：%s" % (data.get("errno"), data.get("error") or "")
    return ""


def send_wxpusher(spt, summary, content):
    """WxPusher 极简推送（SPT）。成功返回空串，失败返回原因。"""
    if not spt:
        return "未配置 WxPusher SPT，跳过推送"
    body = json.dumps(
        {"spt": spt, "summary": summary, "content": content, "contentType": 1},
        ensure_ascii=False,
    ).encode("utf-8")
    result, err = _post(WXPUSHER_URL, body, "application/json")
    if err:
        return err
    if not isinstance(result, dict):
        return "WxPusher 返回格式异常"
    if result.get("code") != 1000:
        return "WxPusher 拒绝推送（code=%s）：%s" % (result.get("code"), result.get("msg") or "")
    return ""


def send(title, content, sendkey="", spt=""):
    """按配置选择通道：Server酱优先，其次 WxPusher；都未配置则返回空串（视为未启用）。"""
    if sendkey:
        return send_serverchan(sendkey, title, content)
    if spt:
        return send_wxpusher(spt, title, to_plain(content))
    return ""
