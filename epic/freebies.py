# -*- coding: utf-8 -*-
"""免登录查询 Epic 本周免费游戏并输出 Markdown。

数据源：Epic 商店公开静态接口 freeGamesPromotions（无需账号、无需浏览器）。
本脚本只做展示，不参与领取；领取由 app/deploy.py 完成。
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions?locale=zh-CN&country=CN&allowCountries=CN"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
BJ = timezone(timedelta(hours=8))


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _fmt(dt):
    if not dt:
        return "?"
    return dt.astimezone(BJ).strftime("%m-%d %H:%M")


def _offers(element):
    promos = element.get("promotions") or {}
    for group_key in ("promotionalOffers", "upcomingPromotionalOffers"):
        for group in promos.get(group_key) or []:
            for offer in group.get("promotionalOffers") or []:
                ds = offer.get("discountSetting") or {}
                if ds.get("discountType") == "PERCENTAGE" and ds.get("discountPercentage") == 0:
                    yield group_key, _parse_dt(offer.get("startDate")), _parse_dt(offer.get("endDate"))


def _link(element):
    slug = element.get("productSlug")
    if isinstance(slug, str) and slug and " " not in slug:
        return "https://store.epicgames.com/zh-CN/p/" + slug.split("/")[0]
    return "https://store.epicgames.com/zh-CN/free-games"


def fetch_freebies():
    req = urllib.request.Request(API, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elements = data["data"]["Catalog"]["searchStore"]["elements"]
    now = datetime.now(timezone.utc)
    current, upcoming = [], []
    for el in elements:
        total = ((el.get("price") or {}).get("totalPrice") or {})
        if total.get("discountPrice") != 0:
            continue
        original = ((total.get("fmtPrice") or {}).get("originalPrice")) or ""
        for key, start, end in _offers(el):
            item = {
                "title": el.get("title") or "(未命名)",
                "original": original,
                "start": start,
                "end": end,
                "link": _link(el),
            }
            if key == "promotionalOffers" and start and end and start <= now < end:
                current.append(item)
            elif key == "upcomingPromotionalOffers" and start and start > now:
                upcoming.append(item)
    return current, upcoming, now


def build_markdown(current, upcoming, now):
    lines = ["### Epic 本周免费游戏（免登录查询，%s 北京时间）" % now.astimezone(BJ).strftime("%Y-%m-%d %H:%M"), ""]
    if current:
        for it in current:
            price = "（原价 %s）" % it["original"] if it["original"] and it["original"] not in ("0", "0.00", "¥0") else ""
            lines.append("- **%s**%s — 免费中，至 %s 结束" % (it["title"], price, _fmt(it["end"])))
    else:
        lines.append("- 当前没有正在免费的常规游戏（可能刚换期，稍后重试）")
    if upcoming:
        lines.append("")
        for it in sorted(upcoming, key=lambda x: x["start"]):
            lines.append("- 即将开始：**%s** — %s 起" % (it["title"], _fmt(it["start"])))
    lines.append("")
    lines.append("商店页面：https://store.epicgames.com/zh-CN/free-games")
    return "\n".join(lines)


def main():
    try:
        current, upcoming, now = fetch_freebies()
        md = build_markdown(current, upcoming, now)
    except Exception as exc:  # noqa: BLE001
        md = "### Epic 本周免费游戏\n\n- 公开接口查询失败（不影响自动领取）：%s" % exc
    print(md)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write(md + "\n\n")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
