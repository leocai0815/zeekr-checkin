# -*- coding: utf-8 -*-
"""WxPusher 极简推送（SPT 方式，一个 SPT 直接推到自己的微信）。"""

import json
import urllib.error
import urllib.request

URL = "https://wxpusher.zjiecode.com/api/send/message/simple-push"


def send(spt, summary, content):
    """发送一条消息。成功返回空串，失败返回原因。"""
    if not spt:
        return "未配置 WxPusher SPT，跳过推送"
    body = json.dumps(
        {"spt": spt, "summary": summary, "content": content, "contentType": 1},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        URL, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError) as e:
        return "无法连接 WxPusher：%s" % e
    except Exception as e:  # noqa: BLE001
        return "WxPusher 返回解析失败：%s" % e
    if not isinstance(result, dict):
        return "WxPusher 返回格式异常"
    if result.get("code") != 1000:
        return "WxPusher 拒绝推送（code=%s）：%s" % (result.get("code"), result.get("msg") or "")
    return ""
