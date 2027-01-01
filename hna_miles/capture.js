// 打开真实浏览器(持久 profile) → 用户手动登录金鹏官网 → 检测登录成功 → 导出 Cookie 与账户页面
// 用法：node hna_miles/capture.js [--timeout=480]
// 依赖：playwright-core（复用 longhu/tools/node_modules 里已装的，或自行 npm i playwright-core）
// 输出：默认写到仓库根目录 .hna_local/（已 gitignore，含敏感 Cookie，绝不入库）
const fs = require('fs');
const path = require('path');

let chromium;
try {
  ({ chromium } = require('playwright-core'));
} catch (e) {
  ({ chromium } = require(path.join(__dirname, '..', 'longhu', 'tools', 'node_modules', 'playwright-core')));
}

const EXE = process.env.BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const OUT_DIR = process.env.HNA_OUT_DIR || path.join(__dirname, '..', '.hna_local');
const TIMEOUT = parseInt(process.env.HNA_TIMEOUT_MS || '480000', 10);
const PROFILE = process.env.HNA_PROFILE || path.join(OUT_DIR, '_profile');
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/150.0.0.0';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findLoggedIn(ctx) {
  for (const p of ctx.pages()) {
    const u = p.url() || '';
    if (/\/FFPClub\/member\//i.test(u) && !/login|signin/i.test(u)) return p;
  }
  return null;
}

// 从浏览器 cookie 里取 SESSION（登录成功后一定有）
async function sessionCookie(ctx) {
  try {
    const cs = await ctx.cookies();
    const c = cs.find((x) => x.name === 'SESSION' && /hnair/.test(x.domain));
    return c && c.value && c.value.length >= 20 ? c.value : '';
  } catch (e) {
    return '';
  }
}

// 直接用 SESSION 请求账户概况页，页面上出现「消费积分：数字」才算真登录（页面没跳转也能判定）
async function verifySession(session) {
  try {
    const res = await fetch('https://ffp.hnair.com/FFPClub/member/user/accountInfo', {
      headers: {
        'User-Agent': UA,
        Cookie: 'SESSION=' + session,
        Referer: 'https://ffp.hnair.com/FFPClub/member/user/main',
      },
    });
    const t = (await res.text()).replace(/<[^>]+>/g, ' ');
    return /消费积分[：:]\s*[\d]/.test(t);
  } catch (e) {
    return false;
  }
}

(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  fs.mkdirSync(PROFILE, { recursive: true });

  const ctx = await chromium.launchPersistentContext(PROFILE, {
    executablePath: EXE,
    headless: false,
    viewport: null,
    locale: 'zh-CN',
    args: ['--start-maximized', '--disable-blink-features=AutomationControlled'],
  });
  let page = ctx.pages()[0] || (await ctx.newPage());
  ctx.on('page', (p) => console.log('[newTab]', p.url()));
  page.on('framenavigated', (f) => {
    if (f === page.mainFrame()) console.log('[nav]', f.url());
  });

  console.log('打开金鹏官网，请在弹出的浏览器窗口里点右上角「会员登录」并完成登录（建议勾选「记住我」）...');
  try {
    await page.goto('https://ffp.hnair.com/FFPClub/cn/index.html', { waitUntil: 'domcontentloaded', timeout: 60000 });
  } catch (e) {
    console.log('goto 警告:', e.message);
  }
  await page.bringToFront();
  await sleep(1200);
  console.log('页面标题:', await page.title(), '| url:', page.url());

  const t0 = Date.now();
  let target = findLoggedIn(ctx);
  let logged = !!target;
  while (!logged && Date.now() - t0 < TIMEOUT) {
    await sleep(2000);
    target = findLoggedIn(ctx);
    if (target) {
      console.log('检测到已进入会员中心:', target.url());
      logged = true;
      break;
    }
    const sess = await sessionCookie(ctx);
    if (sess && (await verifySession(sess))) {
      console.log('检测到有效 SESSION（页面没跳转也判定登录成功）');
      logged = true;
      break;
    }
    const sec = Math.round((Date.now() - t0) / 1000);
    if (sec % 15 < 2) {
      const urls = ctx.pages().map((p) => (p.url() || '').slice(0, 80)).join(' | ');
      console.log('等待登录中...', sec, 's | 标签页:', ctx.pages().length, '|', urls);
    }
  }
  if (!logged) {
    console.log('TIMEOUT: ' + Math.round(TIMEOUT / 1000) + ' 秒内未检测到登录成功');
    await ctx.close();
    process.exit(2);
  }
  if (!target) target = ctx.pages()[0] || page;
  console.log('登录成功，等待 3 秒收集 Cookie...');
  await sleep(3000);

  const cookies = await ctx.cookies();
  const slim = cookies.map((c) => ({
    name: c.name, value: c.value, domain: c.domain, path: c.path,
    expires: c.expires, httpOnly: c.httpOnly, secure: c.secure, sameSite: c.sameSite,
  }));
  fs.writeFileSync(path.join(OUT_DIR, '_all_cookies.json'), JSON.stringify(slim, null, 1), 'utf8');
  const hna = slim.filter((c) => /hnair|hnagroup/i.test(c.domain));
  fs.writeFileSync(path.join(OUT_DIR, 'hna_cookies.json'), JSON.stringify(hna, null, 1), 'utf8');

  const session = hna.find((c) => c.name === 'SESSION');
  if (session) {
    fs.writeFileSync(path.join(OUT_DIR, 'hna_session.txt'), session.value, 'utf8');
    console.log('SESSION 已写入:', path.join(OUT_DIR, 'hna_session.txt'));
  } else {
    console.log('警告：没有拿到 SESSION cookie，登录可能没成功');
  }
  console.log('海航 Cookie 数量:', hna.length);
  for (const c of hna) {
    const exp = c.expires && c.expires > 0 ? new Date(c.expires * 1000).toISOString() : 'session(关闭即失效)';
    console.log('  -', c.name, '@', c.domain, '| 长度', c.value.length, '| 过期', exp);
  }

  for (const [name, url] of [
    ['hna_member_main', 'https://ffp.hnair.com/FFPClub/member/user/main'],
    ['hna_account', 'https://ffp.hnair.com/FFPClub/member/user/accountInfo'],
  ]) {
    try {
      await target.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await sleep(4000);
      const html = await target.content();
      const text = await target.evaluate(() => (document.body ? document.body.innerText : '') || '');
      fs.writeFileSync(path.join(OUT_DIR, name + '.html'), html, 'utf8');
      fs.writeFileSync(path.join(OUT_DIR, name + '.txt'), text, 'utf8');
      console.log('页面已抓取:', name, '| 实际 url:', target.url(), '| text 长度:', text.length);
    } catch (e) {
      console.log('抓取页面失败:', name, e.message);
    }
  }
  await ctx.close();
  console.log('DONE  → 把 .hna_local/hna_session.txt 的内容填进 GitHub Secret HNA_SESSION');
})().catch((e) => { console.error('脚本异常:', e); process.exit(1); });
