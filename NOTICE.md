# 开源来源与声明

本项目为非官方个人自用工具，与极氪（Zeekr）及其关联公司无任何隶属、合作或授权关系。
仅限管理本人账号，禁止代签代挂、批量小号、收费分发或任何违法用途。
自动化调用非公开接口可能触发平台风控，后果自行承担。

## 复用的开源项目

1. **yixunwl/zeekr-checkin-panel**（MIT License）
   https://github.com/yixunwl/zeekr-checkin-panel
   本项目的 `zeekr/crypto.py`、`zeekr/net.py`、`zeekr/rsa.py`、`zeekr/auth.py`、`zeekr/core.py`
   移植自该项目（签到核心流程、签名算法、短信验证码登录链路、步数加密）。
   `zeekr/core.py` 仅做了两处小改动：保存可领取接口返回的账户余额快照（totalVal / integralTotalVal），
   并在执行结果中带回 `assets` 字段供面板展示。

2. **m20104600/zeekr-checkin**（MIT License）
   https://github.com/m20104600/zeekr-checkin
   参考其「多场次签到 + 延迟补领」的定时策略设计（早间场 / 晚间兜底 / 补领）。

3. **zfnu/zeekr-daily-checkin**（MIT License）
   https://github.com/zfnu/zeekr-daily-checkin
   参考其 GitHub Actions 免服务器运行思路与随机时段防特征策略。

## 本项目新增部分

- `run.py`：GitHub Actions 引擎入口（多账号、数据落库、WxPusher 通知）
- `zeekr/store.py`：JSON 数据层（summary.json / records/YYYY-MM.json）
- `zeekr/notify.py`：WxPusher 推送
- `login.py` / `login.bat`：本地短信登录换 Token 工具
- `docs/`：静态 Web 面板（我的账号 / 签到记录日历 / 趋势），界面设计参考用户提供的 Zeekr-Green 截图
- `.github/workflows/checkin.yml`：定时工作流

## 数据与隐私

- Token 只保存在 GitHub Secrets（加密存储）或本地 `token.txt`（已 gitignore），不会写入仓库数据文件。
- 面板展示的昵称已脱敏（如 `W****ce`），账号 ID 使用哈希短码，不包含真实 accountId。
- `docs/data/` 下的签到统计会随仓库可见性公开：**建议仓库设为 Private**（注意：GitHub Free 套餐的
  Pages 功能仅对 Public 仓库开放，私有仓库面板需改用其他静态托管或本机查看，详见 README「仓库公开/私有怎么选」）。
