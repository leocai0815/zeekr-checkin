#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极氪账号短信登录工具（在自己电脑上运行一次，拿到 Token 后填进 GitHub Secrets）

流程：输入手机号 → 发验证码 → 输入收到的 6 位验证码 → 得到 Token。
Token 有效期约一年；到期或失效后重新跑一次本工具即可。
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from zeekr import auth  # noqa: E402
from zeekr.crypto import parse_token  # noqa: E402


def main():
    print("=" * 52)
    print("极氪账号短信登录（只用于换取本机保存的 Token）")
    print("=" * 52)
    phone = ""
    for a in sys.argv[1:]:
        if a.isdigit() and len(a) == 11:
            phone = a
    if not phone:
        phone = input("请输入极氪账号手机号（11 位）: ").strip().replace(" ", "")
    if not (phone.isdigit() and len(phone) == 11):
        print("手机号格式不对，应为 11 位数字")
        return 1

    print("\n正在发送验证码...")
    sent = auth.send_sms(phone)
    if not sent.get("ok"):
        print("发送失败：%s" % sent.get("msg"))
        return 1
    print("✅ %s" % sent.get("msg"))

    code = input("\n请输入短信里收到的验证码: ").strip()
    if not code:
        print("没输入验证码")
        return 1

    print("正在登录...")
    res = auth.login(phone, code, device_id=sent.get("device_id"), param_id=sent.get("param_id") or "")
    if not res.get("ok"):
        print("登录失败：%s" % res.get("msg"))
        return 1

    token = res["token"]
    info = parse_token(token)
    print("\n✅ 登录成功")
    print("账号昵称: %s" % (info.get("nickname") or "（未返回）"))
    print("账号 ID : %s" % (info.get("account_id") or "（未解析出）"))
    print("Token 有效期至: %s（剩余约 %s 天）"
          % (time.strftime("%Y-%m-%d", time.localtime(info["exp_ms"] / 1000)) if info.get("exp_ms") else "未知",
             info.get("days_left")))

    check = auth.self_check(token)
    print("自检结果: %s" % ("Token 有效" if check.get("ok") else ("自检未通过：%s（不影响先保存，可稍后测试）" % check.get("msg"))))

    out_path = os.path.join(HERE, "token.txt")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(token + "\n")

    print("\n" + "=" * 52)
    print("Token 已保存到本文件同目录的 token.txt（请不要发给别人、不要上传到任何地方）")
    print("下一步：复制下面这一整行（含 Bearer），粘贴到 GitHub 仓库的 Secret 里，名字填 ZEEKR_TOKEN")
    print("=" * 52)
    print(token)
    print("=" * 52)
    return 0


if __name__ == "__main__":
    sys.exit(main())
