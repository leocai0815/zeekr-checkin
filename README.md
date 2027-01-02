# 极氪 + 龙湖天街 自动签到 · GitHub Actions 免服务器 + Web 面板

每天北京时间早上自动完成极氪 App 签到、步数上报、阅读文章、每周点赞、领取奖励（碎片 / 能量球 / 极值），
以及龙湖天街（珑珠会员）小程序 + App 双入口签到、token 自动续期、成长值/珑珠查询；
结果写进仓库里的 JSON，GitHub Pages 上的 Web 面板直接展示（我的极氪账号 / 签到记录日历 / 趋势 / 龙湖）。

> 非官方工具，仅限本人账号自用；接口随时可能变动，详见 NOTICE.md。

---

## 一、整体是怎么跑的（先看 1 分钟）

```
GitHub Actions（每天 3 次定时，白嫖免费额度）
   ├─ 北京 08:10 早间场：全流程（随机等 0~12 分钟再执行）
   ├─ 北京 21:05 晚间场：全流程兜底（早上失败/没跑时自动补上）
   └─ 北京 21:35 补领：把延迟 1~3 分钟入账的奖励再领一轮（最后一场结束后推送当天唯一一条微信日报）
        │  每个场次先跑「龙湖天街签到」，再跑「极氪签到」
        │  跑完把结果写进 docs/data/*.json 并自动 commit
        ▼
GitHub Pages（静态面板，手机/电脑浏览器打开）
  我的极氪账号 ｜ 签到记录（月历） ｜ 趋势 ｜ 龙湖
```

凭据（极氪 Token、龙湖 Token、Server酱 SendKey）只放在仓库的 **Secrets**（加密）里，不会进代码，也不会进数据文件。

---

## 二、一次性准备（约 10 分钟）

### 第 1 步：拿到极氪 Token（本机操作一次，约 1 分钟）

1. 双击本目录里的 **`login.bat`**（需要电脑装过 Python，已装好）。
2. 输入极氪账号手机号 → 收到短信后输入验证码。
3. 屏幕会打印出一整行以 `Bearer eyJ...` 开头的长字符串，同时保存到同目录 `token.txt`。
4. 复制这一整行（**包含 `Bearer` 和后面的空格**）。

> Token 有效期约一年，手机 App 里「退出登录」会使它失效。到期或失效后重跑一次 `login.bat` 即可。

### 第 2 步：把代码放进你的 GitHub 仓库

1. 打开 https://github.com/new 新建仓库：
   - 仓库名：`zeekr-checkin`
   - 可见性：**Public**（GitHub 免费账号的 Pages 只支持公开仓库，见文末「公开/私有怎么选」）
   - 不要勾选任何初始化文件（README / .gitignore 都别勾），直接点 Create repository。
2. 在新建好的空仓库页面，点 **uploading an existing file**（上传已有文件）。
3. 把 `zeekr-checkin` 文件夹里的**全部内容**（包括隐藏的 `.github` 文件夹）拖进上传框，等进度走完后点绿色 **Commit changes**。
   - 如果拖拽时 `.github` 没带上，最简单：点 **Add file → Create new file**，文件名填 `.github/workflows/checkin.yml`，把本目录同名文件的内容整段粘进去，提交即可。
4. 确认仓库根目录能看到 `run.py`、`login.py`、`docs/`、`.github/`、`zeekr/`。

### 第 3 步：填 Secrets（2 个，必填 1 个）

进入仓库：**Settings → Secrets and variables → Actions → New repository secret**

| Name | Value | 说明 |
|---|---|---|
| `ZEEKR_TOKEN` | 第 1 步复制的那一整行 `Bearer eyJ...` | 必填，单账号 |
| `ZEEKR_TOKENS` | 多个 Token，一行一个 | 可选，多账号才填（填了它就优先于 `ZEEKR_TOKEN`） |
| `LONGFOR_TOKEN` | 龙湖会员 token（32 位，由 `longhu/login.py` 登录得到） | 可选，不填则跳过龙湖签到，见下方「龙湖天街签到」|
| `LONGFOR_DX_TOKEN` | 该龙湖账号自己的顶象设备指纹（40 位） | 与 `LONGFOR_TOKEN` 成对填写 |
| `LONGFOR_APP_MODE` | `auto`（默认，双端都签）/ `manual`（只查 App 入口）/ `off` | 可选 |
| `LONGFOR_CAPTCHA` | 一次性滑块凭证 `<token>:<指纹>` | 可选，仅首次签到被风控拦时临时填一次 |
| `NETEASE_EMAIL` | 接收国泰 / 金鹏 / 汇丰邮件的网易邮箱地址（如 `yourname@163.com`） | 可选，亚洲万里通、海航金鹏、汇丰 Pulse 都读这个邮箱，见对应章节 |
| `NETEASE_AUTH_CODE` | 网易邮箱 IMAP 授权码（不是登录密码） | 与 `NETEASE_EMAIL` 成对填写（三个模块共用）|
| `SERVERCHAN_SENDKEY` | Server酱 Turbo 的 SendKey（形如 `SCT...`） | 可选，微信收通知用，见第 6 步 |
| `WXPUSHER_SPT` | WxPusher 的极简推送 SPT | 可选，备选通道（需装 WxPusher App 才收得到），二者只配一个 |

### 第 4 步：开启面板（GitHub Pages）

仓库 **Settings → Pages**：
- Source 选 **Deploy from a branch**
- Branch 选 **main**，目录选 **/docs**，点 Save

等约 1 分钟，面板地址是：
`https://<你的GitHub用户名>.github.io/zeekr-checkin/`

### 第 5 步：手动跑一次验证

仓库 **Actions → 极氪自动签到 → Run workflow**
- mode 保持 `all`，点绿色 **Run workflow**
- 等约 1~3 分钟跑完，刷新面板地址，应能看到账号卡片和今天的签到记录
- 同时 Actions 日志最后会打印 `执行完毕：1/1 成功`

跑通后不用再管，每天 3 次定时自动执行（GitHub 定时任务有 5~30 分钟正常延迟）。

### 第 6 步（可选）：微信通知

用 Server酱 Turbo（消息落在微信「方糖 Connect」服务号会话里，免费 5 条/天，无需实名，不装 App）：

1. 打开 https://sct.ftqq.com 用微信扫码（关注「方糖 Connect」服务号），按页面提示点「新用户注册」，复制你的 **SendKey**（形如 `SCT...`）
2. 回到第 3 步，新增 Secret：`SERVERCHAN_SENDKEY` = 这个 SendKey

**一天只在最后一场结束后推 1 条整合日报**（北京 21:35 补领场，实际约 21:40~22:05 到微信；早间场、晚间场不推送）：

```
极氪签到日报 · 2026-12-31

✅ 十****） 已签到（连签 7 天）
   今日：碎片 3 · 能量 1483g · 极值 0
   本月：签到 1 天 · 碎片 3 · 能量 1483g
   账户：总能量 2101587g · 当前极值 1497

时间：12-31 21:52
```

当天有执行失败时会在日报末尾附「异常」原因；Token 剩余不足 7 天时会带 ⚠️ 提醒。
手动触发工作流（Run workflow）也会推一条同样的日报，方便核对；每天 1 条，在 Server酱 免费 5 条/天的额度内。

> 备选：WxPusher 极简推送（`WXPUSHER_SPT`）接口仍可用，但微信已不再通过公众号下发，需在手机安装 WxPusher App 才能看到消息，故不再作为默认通道。

---

## 三、面板能看到什么

| 页 | 内容 |
|---|---|
| **我的账号** | 今日已签到状态、今日获得（能量/碎片/极值）、本月碎片/能量/极值/签到天数、账户资产（总能量 g / 当前极值 KR，来自「可领取奖励」接口余额）、已绑定账号与 Token 剩余天数 |
| **签到记录** | 月历视图：日期格上用彩色圆点标注 已签到/未成功/已阅读/已点赞/有收益，右上角 ×n 是当天执行次数；点某天看每条执行详情（含模式、场次、奖励） |
| **趋势** | 累计签到天数/碎片/能量/极值，近 14 天能量与碎片柱状图 |
| **龙湖** | 龙湖天街今日双入口状态（小程序「日日签 日日赚」/ App「APP签到 奖励翻倍」，各 2/2 计数）、珑珠余额、成长值与会员等级、token 有效期、最近 14 天记录 |

右上角「☾ 夜间」可切深色主题。

数据说明：面板只展示引擎实际拿到的数据。「本月碎片/能量」「今日获得」「连签天数」由每次执行结果累计，
「总能量」「当前极值」取接口返回的余额快照；拿不到的字段显示 `—`，不会编造。

### 龙湖天街签到（已内置，可选开启）

参考开源项目 `JunedQQ/longhu-checkin`（原 `ken861222/longhu-checkin`）与 `CheerfulChen/longfor-sign` 实现，代码在 `longhu/`，纯标准库。

**原理**：龙湖会员有两个签到活动——小程序「日日签 日日赚」（`…0000`）和 App「APP签到 奖励翻倍」（`…7000`），
两者共用同一个登录态（token + channel `C2` + buCode `C20400`），只是活动号不同，同一天可各签一次、成长值叠加。
每次运行先用 `token2key + key2token` 把 token 有效期滚动续到 30 天，所以只要每天跑就不会过期（连续停机超过 30 天才需要重新登录）。

**一次性登录（本机运行，换取 token 与设备指纹）**：

```
python longhu/login.py prepare 180xxxxxxxx     # 1. 按手机号签一份独立设备指纹（一账号一份，不能共用）
python longhu/login.py send                    # 2. 发短信验证码；若返回 909001 需带滑块凭证重发
python longhu/login.py verify 123456           # 3. 换 token，并打印资料校验
```

登录成功后会打印 `token` 和 `fingerprint`，分别填入仓库 Secrets：`LONGFOR_TOKEN`、`LONGFOR_DX_TOKEN`。

**关于风控（顶象滑块）**：新的「(账号, 指纹)」组合首次签到可能返回 `8040012 / 8040016`（提示"网络故障"），
实际是一次性人机验证，不是每日例行；用同一份指纹过一次滑块后，之后长期纯自动签到即可（不要反复换指纹试探）。

**日报**：每晚 21:35 那条 Server酱 日报会多出一段龙湖摘要（双端状态、珑珠、成长值）。

### 亚洲万里通里数到期提醒（已内置，可选开启）

代码在 `asia_miles/check.py`（纯 Python 标准库，无第三方依赖）。**不登录国泰官网**（国泰登录有短信验证码/Passkey，也不建议把账号交给脚本），而是**只读你的网易邮箱**，从国泰每个月发来的「账户概要」邮件里解析里数余额和有效期，算出还剩多少天，并接进每晚的 Server酱 日报。

**工作方式**
- 每月 1 日早间场（北京 08:10 那次）读一次邮箱，结果写入 `docs/data/asia_miles.json`；手动触发 Run workflow 时也会检查。每晚推送的日报里照常带一段倒计时：
  - 平时：`里数 359,*** · 有效期至 2027-09-30（还剩 272 天）`
  - 距到期 ≤90 天：`⚠️ 里数 90 天内到期…赚取或兑换 1 次里数即可续期 18 个月`
  - 距到期 ≤30 天：`🚨 里数 30 天内到期…`
  - 超过 45 天没收到新的账户概要邮件：提示「数据截至 X 月 X 日，建议登录官网核对」
- 全程只读：IMAP 只读模式 + 不改邮件已读状态，不删除/修改任何邮件。
- **余额脱敏**：公开仓库里的数据文件和日报只显示 `359,***` 这样的脱敏值，不暴露完整里数余额。
- 规则提醒：2020 年起里数为「活动为本」——每 18 个月至少赚取或兑换一次里数，整个账户余额的到期日就自动顺延 18 个月；没有付费延期服务。

**开启方法**
1. 在网易邮箱网页版：设置 → POP3/SMTP/IMAP → 开启 IMAP 服务，生成一个**授权码**（只给脚本用，不是邮箱登录密码）。
2. 仓库 Settings → Secrets 添加 `NETEASE_EMAIL`（邮箱地址）和 `NETEASE_AUTH_CODE`（授权码）。
3. Actions →「极氪自动签到」→ Run workflow 手动跑一次，日志里出现「解析成功」和「已写入 docs/data/asia_miles.json」即可；之后每晚日报自动带上。

**收不到邮件怎么办**：脚本默认只扫收件箱最近 400 封；如果国泰邮件被规则移到别的文件夹，把邮件移回收件箱，或在 `check.py` 里调整文件夹名。若某个月没有新的概要邮件，会继续按上次解析到的有效期倒计时并提示数据陈旧。

### 海航金鹏消费积分检查（已内置，可选开启，每 10 天读一次邮件）

代码在 `hna_miles/check.py`（纯 Python 标准库，无第三方依赖）。**不登录官网、不存账号密码**，只读邮箱里的金鹏官方「电子对账单」邮件，与亚洲万里通共用 `NETEASE_EMAIL` / `NETEASE_AUTH_CODE`。

**为什么改成读邮件**：官网登录态只是会话级 `SESSION` Cookie（无「记住我」），实测寿命只有几小时，也没法靠定期访问续期；而金鹏每月会给会员发一封电子对账单邮件，含消费积分余额、账单日期、当月累积/使用积分，省心且不受跨 IP 风控影响。

**工作方式**
- **每 10 天**在早间场（北京 08:10）读一次邮箱：锚定 2027-01-01，按纪元日 `(天数 - 20819) % 10 == 0` 判定，即 1/1、1/11、1/21、1/31… 依次顺延；手动触发 Run workflow 也会跑。结果写入 `docs/data/hna_miles.json`。
- **没读到新对账单 = 积分没有变动**：保留上次余额与有效期（有效期只随积分变动而变），只刷新「上次核对」时间。
- 每晚的 Server酱 日报里多一段：
  - `消费积分 46,*** · 有效期至 2028-05-20（还剩 505 天）（金鹏卡 · 卡号 3996****46）`
  - `对账单 2026-07-31 · 当月累积 0.00，当月使用 0.00（每月一封，未收到新账单＝无变动）`
  - `上次核对邮件：2027-01-11（每 10 天一次）`
  - 距积分有效期 ≤90 天标 `⚠️`，≤30 天标 `🚨`，过期标 `🚨 已过期 N 天`
  - 超过 30 天没执行过核对：`⚠️ 已 N 天没执行海航核对`
- **隐私**：公开数据文件只存脱敏余额与脱敏卡号，不保存会员姓名、邮箱、完整卡号。

**前置条件（一次性）**
1. 邮箱要能收到金鹏的电子对账单。金鹏默认把对账单发到会员登记的邮箱；如果不是本仓库 `NETEASE_EMAIL` 指向的 163 邮箱，请在原邮箱加一条自动转发（发件人含 `hnair`，或主题含「金鹏」→ 转发到 163），或者把登记邮箱改成 163。
2. Actions →「极氪自动签到」→ Run workflow 手动跑一次，日志出现 `已写入 …/docs/data/hna_miles.json` 或 `没读到新的金鹏对账单邮件，视为积分无变动` 即正常。

### 汇丰 Pulse 刷卡流水与返现进度提醒（已内置，可选开启，每日读一次邮件）

代码在 `hsbc/check.py`（纯 Python 标准库，无第三方依赖）。**不登录网银 / Reward+**，只读邮箱里汇丰发来的「信用卡交易通知」邮件，记本月流水并算基础 + 三项额外返现的进度，接进每晚 21:35 的 Server酱 日报。

**口径（按汇丰香港官方条款原文，2027 年 1–6 月）**
- 邮件里的交易都是**无卡交易**（网购 / App 内付款；线下 Apple Pay、云闪付、实体卡不会发这种邮件，所以统计只覆盖无卡部分）。
- 分类（可多标签）：商户含 `MEITUAN` / 美团 → **餐饮** 且 **Apple Pay**；含 `PINDUODUO` / 拼多多 → **Apple Pay**；含 `Alipay` / `Tenpay` / 微信 / `PayMe` → **电子钱包**（按条款不计入三项额外奖赏）；其余 → **其他无卡**。
- **基础奖赏 0.4%**：每 ¥250 得 $1（0.4%），按全部 CNY 签账估算。
- **Pulse 特别奖赏 2.6%**：当月累积合资格签账（不含电子钱包）满 ¥3,000 后，**其后**的 Apple Pay / 扫码签账才额外 2.6%（达标那笔不计），月上限 100 RC（= 计奖消费 ¥3,846.15）；须先在 Reward+ 登记。
- **最红内地餐饮 3%**：当月内地合资格签账（不含电子钱包，¥1 = HK$1）满 ¥1,200 后，**当月全部**合资格餐饮（美团）签账额外 3%——**门槛内的那部分餐饮也计**，不是只算门槛后的；月上限 80 RC（= 当月餐饮共 ¥2,666.67，达标后全计）；餐饮按商户编号认定（宴会 / 酒店专柜等不计）；须先登记。
- **最红自主 5X（赏世界）2%**：先登记并选「赏世界」，全年首 HK$100,000 合资格签账（不含电子钱包）额外 5 倍 = 2%（上限 2,000 RC）；只看无卡部分，按约 1.08 折算港币估算。
- **叠加**：三项额外奖赏都在基础奖赏之上另计（理论单笔最高 0.4% + 2.6% + 3% + 2% = 8%）。
- **按每月上限倒算**：Pulse 2.6% 的 100 RC 上限 = 计奖 Apple Pay ¥3,846.15（100 ÷ 2.6%）；最红餐饮 3% 的 80 RC 上限 = 当月餐饮共 ¥2,666.67（80 ÷ 3%，门槛内的餐饮也计），另需内地合资格签账先满 ¥1,200。日报两条都会写「共需 / 还可刷」（未过门槛时写「过门槛 + 餐饮」两段）。
- 规则写在 `hsbc/check.py` 顶部常量里，活动条款变了改常量即可。

**日报里长这样**（用 2026-12 真实邮件数据跑出来的）
- `2026-12 已记 38 笔共 ¥2,778.61（餐饮 ¥1,302.01 · Apple Pay ¥1,449.77 · 其他无卡 ¥1,328.84；美团两边都算）`
- `合资格签账 ¥1,923.78（已剔除电子钱包 ¥854.83，按条款不计入特别奖赏/餐饮/5X）`
- `基础奖赏 0.4%：约 11.11 RC（¥2,778.61 × 0.4%，每 ¥250 得 $1）`
- `Pulse 特别奖赏 2.6%：本月合资格签账已 ¥1,923.78 / 门槛 ¥3,000，还差 ¥1,076.22（其中 Apple Pay ¥1,449.77）；月上限 100 RC 倒算共需合资格签账 ¥6,846.15，还需 ¥4,922.37（过门槛 ¥1,076.22 + 达标后 Apple Pay ¥3,846.15）`
- `最红内地餐饮 3%：内地合资格签账 ¥1,923.78 已过 ¥1,200 门槛 ✅，当月餐饮 ¥1,302.01（含门槛内部分）已赚 39.06 RC；月上限 80 RC 倒算需当月餐饮共 ¥2,666.67（达标后全计），还可刷餐饮 ¥1,364.66`
- `最红自主 5X（赏世界 2%）：本年合资格签账约 ¥2,323.78（按 1.08 约 HK$2,510），已赚 50.19 RC / 上限 2,000 RC，距 HK$100,000 还差约 HK$97,490（仅无卡部分，不含线下）`
- `本月预计返现约 50.17 RC（基础 11.11 + 特别奖赏 0 + 餐饮 39.06；年度 5X 另计）`
- `注意：三项优惠都须先在 Reward+ 登记（5X 须选「赏世界」），登记前签账不计；电子钱包按条款不计入`

**工作方式**
- 每天每次运行都读一次邮箱（只搜本月 1 日前 2 天以来的邮件，很快），结果写入 `docs/data/hsbc.json`；如果某天失败，日报会提示「N 天没刷新」。
- 只按**交易日期**归月（邮件里的 `31 Dec` 自动补年份，跨年不串月）；只统计人民币 CNY 交易。
- **隐私**：公开数据文件只存按月 / 按类别的汇总金额与进度，不存单笔流水、原文商户名、完整卡号。要逐笔看流水，本机跑 `python hsbc/check.py --list`（只打印在终端）。

### Epic 每周免费游戏（已内置，可选开启）

实现参考 `Revadike/epicgames-freebies-claimer` V2.0.0（MIT），源码在 `epic/`，工作流 `.github/workflows/epic.yml`。走 Epic 官方启动器的登录（PKCE + DPoP）与 `quickPurchase` 接口，不打开网页结账，**不需要验证码识别、不需要 GLM Key、不需要关闭两步验证**。

**工作方式**
- 每天 16:30 UTC（北京次日 00:30）自动运行，覆盖周四晚的周免刷新和 12 月节日每日限免；也可在 Actions 页面手动触发（`mode=claim` 领取、`mode=inspect` 只读检查）。
- 成功不推送微信；失败或登录过期时用 Server酱 推送手动领取链接。
- 同一账号强制串行运行（refresh token 每次刷新都会轮换，并发会导致登录态失效）。

**首次准备（只需一次，在本机完成）**
1. 安装 Node.js 26（https://nodejs.org 下载 LTS 版）。
2. 在仓库的 `epic/` 目录运行 `node src/cli.ts --login`，用浏览器打开它打印的链接完成 Epic 登录（两步验证照常输入；SSH/无浏览器环境改用 `--alt-login` 后粘贴回调 URL）。
3. 登录成功后会生成 `epic/data/accounts.json`，把它转成 base64 存入 GitHub Secret，任选一种：
   - Git Bash / Linux / macOS：`base64 -w0 epic/data/accounts.json`
   - 装有 Node.js：`node -e "console.log(require('fs').readFileSync('epic/data/accounts.json').toString('base64'))"`
4. 到仓库 Settings → Secrets 添加：

| Secret | 内容 |
|---|---|
| `EPIC_ACCOUNTS_JSON` | 第 3 步得到的 base64（必填） |
| `EPIC_SECRETS_TOKEN` | 能写仓库 Secret 的令牌（长期 PAT），用于回写每次刷新后轮换的新 refresh token（强烈建议配置） |
| `EPIC_CONFIG_JSON` | 可选：`epic/data/config.json` 的 base64；不填使用默认配置 |

5. 到 Actions →「Epic 每周免费游戏」→ Run workflow → `mode=inspect` 跑一次，确认能读到账号与本周免费游戏。

**注意**
- refresh token 每次刷新都会轮换，必须靠 `EPIC_SECRETS_TOKEN` 回写 Secret；没配或回写失败时，下次运行会报「登录已过期」，在本机重跑第 2 步并更新 `EPIC_ACCOUNTS_JSON` 即可（约 1 分钟）。
- 登录态属于账号凭据，只放 Secret；`epic/data/accounts.json`、`epic/data/logs/`、`epic/data/config.json` 已在 `.gitignore` 中。

---

## 四、公开 / 私有怎么选

- **Public（推荐，免费）**：Pages 面板可直接用。仓库里公开的只有：代码、脱敏昵称（`W****e`）、签到统计数字；
  Token 在 Secrets 里不公开。签到记录本身包含每天领取了多少能量/碎片，介意的话选私有。
- **Private**：数据完全私密，Actions 照常跑（免费额度 2000 分钟/月足够）。
  但 GitHub 免费账号的 Pages 不支持私有仓库，面板需换方式看：
  把仓库下载/克隆到本机，用任意静态服务器打开 `docs/index.html`（例如本机运行 `python -m http.server` 后访问），
  或另挂到 Cloudflare Pages / Vercel 等免费静态托管。

---

## 五、日常维护与排错

| 现象 | 处理 |
|---|---|
| 微信收到「Token 已失效 / 认证失败」 | 重跑 `login.bat` 拿新 Token → 仓库 Settings → Secrets → 更新 `ZEEKR_TOKEN` |
| Token 剩余 <7 天 | 同上，提前换 |
| Actions 里「保存签到数据」步骤 push 失败 | Settings → Actions → General → Workflow permissions 选 **Read and write permissions** 保存后重跑 |
| 面板打开是「还没有签到数据」 | 先按第 5 步手动跑一次；确认 Actions 里「保存签到数据」步骤成功；确认 Pages 分支是 main /docs |
| 某天没执行 | GitHub 免费定时任务偶尔延迟或丢一次属正常，晚间场 21:05 已做兜底；可在 Actions 页面手动 Run workflow |
| 极氪改了接口导致全部失败 | 关注上游开源项目更新（见 NOTICE.md），同步更新 `zeekr/` 下对应模块 |

---

## 六、目录结构

```
zeekr-checkin/
├─ .github/workflows/checkin.yml   极氪/龙湖定时签到工作流（3 条 cron + 手动触发）
├─ .github/workflows/epic.yml      Epic 每周免费游戏工作流（每日 16:30 UTC + 手动触发）
├─ epic/                           Epic 免费游戏领取（移植自 Revadike/epicgames-freebies-claimer V2.0.0，MIT）
│   ├─ src/                        TypeScript 源码（零运行依赖，Node 26 直接运行）
│   └─ data/config.example.json    默认配置示例（accounts.json 不入库）
├─ run.py                          引擎入口（多账号 / 写数据 / 通知）
├─ login.py, login.bat             本机短信登录换 Token
├─ zeekr/                          极氪签到核心（移植自 yixunwl/zeekr-checkin-panel，MIT）
│   ├─ core.py crypto.py auth.py net.py rsa.py
│   ├─ store.py                    数据层（summary.json + records/YYYY-MM.json）
│   └─ notify.py                   推送（Server酱 首选 / WxPusher 备选）
├─ longhu/                         龙湖天街签到（移植自 JunedQQ/longhu-checkin，MIT）
│   ├─ client.py                   签到/续期/资料查询
│   ├─ auth.py login.py            短信登录与设备指纹签发工具（本机一次性运行）
│   ├─ dxrisk.py                   顶象设备指纹签发（纯标准库）
│   └─ run.py                      龙湖引擎入口（写 docs/data/longhu.json）
├─ asia_miles/check.py             亚洲万里通里数到期检测（只读网易邮箱里的国泰账户概要邮件）
├─ hna_miles/check.py              海航金鹏消费积分检查（每 10 天读一次邮箱对账单）
├─ hsbc/check.py                   汇丰 Pulse 刷卡流水与返现进度（每日读邮箱交易通知）
├─ docs/                           GitHub Pages 静态面板
│   ├─ index.html style.css app.js
│   └─ data/                       引擎自动写入（summary.json、records/、longhu.json、asia_miles.json、hna_miles.json、hsbc.json）
├─ tests/test_offline.py           离线自测（不联网）：python tests/test_offline.py
└─ NOTICE.md LICENSE               开源来源与声明
```
