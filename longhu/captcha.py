# -*- coding: utf-8 -*-
"""顶象滑块求解（纯本地）：调 longhu/tools/captcha_browser.js 换回 captcha token。

为什么需要它：
    龙湖签到接口返回 8040012 / 8040016（提示"网络故障"）时，实际是一次性人机验证，
    需要带 X-LF-DXRisk-Captcha-Token: "<滑块token>:<设备指纹>" 重试。
    指纹必须与签到请求用的是同一份 dx_token（即 LONGFOR_DX_TOKEN）。
    求解器跑真实 SDK，用 Node + playwright-core + Chrome/Chromium，无头模式跑 auto。

注意限额：同一张图最多试 2 次，第 3 次服务端会判高风险；本函数每调用一次都是从
新题开始（新的 /api/a 会话），所以 run.py 里的多轮重试是换新图，不会撞同图限额。
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS_DIR = HERE / "tools"
SCRIPT = TOOLS_DIR / "captcha_browser.js"


def _node_env():
    env = os.environ.copy()
    found = [str(TOOLS_DIR / "node_modules")] if (TOOLS_DIR / "node_modules").is_dir() else []
    if found:
        env["NODE_PATH"] = os.pathsep.join(found)
    return env


def _browser_path():
    configured = (os.getenv("CHROME_PATH") or "").strip()
    if configured and Path(configured).is_file():
        return configured
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    return ""


def available():
    """检查 node / playwright-core / Chrome 是否就绪。"""
    if shutil.which("node") is None:
        return False, "没有 node"
    if not SCRIPT.is_file():
        return False, "缺少 longhu/tools/captcha_browser.js"
    if not (TOOLS_DIR / "node_modules").is_dir() and not os.getenv("NODE_PATH"):
        return False, "没有 playwright-core（npm i --prefix longhu/tools playwright-core）"
    if not _browser_path():
        return False, "没有 Chrome/Chromium"
    return True, "ok"


def mode_from_env():
    """LONGHU_CAPTCHA=auto / manual / off（默认 off）。"""
    raw = (os.environ.get("LONGHU_CAPTCHA") or "off").strip().lower()
    return raw if raw in ("auto", "manual") else "off"


def solve(device, mode="auto", timeout=120):
    """跑一次滑块求解。返回 (token, 说明)。"""
    ok, why = available()
    if not ok:
        return None, why

    cmd = ["node", str(SCRIPT), "--mode=%s" % mode, "--timeout=%d" % timeout]
    if device:
        cmd.append("--device=%s" % device)
    env = _node_env()
    chrome = _browser_path()
    if chrome:
        env["CHROME_PATH"] = chrome

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 30, env=env)
    except subprocess.TimeoutExpired:
        return None, "求解器超时"
    except Exception as exc:  # noqa: BLE001
        return None, "求解器启动失败：%s" % exc

    line = ""
    for text in (proc.stdout or "").splitlines():
        text = text.strip()
        if text.startswith("{"):
            line = text
    if not line:
        return None, (proc.stderr or "无输出")[-200:]

    try:
        data = json.loads(line)
    except ValueError:
        return None, "输出无法解析"
    if data.get("ok") and data.get("token"):
        return data["token"], "ok"
    return None, data.get("error") or "未拿到 token"
