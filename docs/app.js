/* Zeekr-Green 面板前端逻辑（纯原生 JS，无外部依赖） */
(function () {
  "use strict";

  var state = {
    summary: null,
    tab: "account",
    month: "",
    monthDoc: null,
    monthLoading: false,
    longhu: null,
    selectedDay: "",
    error: ""
  };

  var $ = function (s) { return document.querySelector(s); };
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt(n) {
    if (n == null || isNaN(n)) return "—";
    return Number(n).toLocaleString("en-US");
  }
  function pad2(n) { return (n < 10 ? "0" : "") + n; }
  function ymOf(day) { return String(day || "").slice(0, 7); }
  function todayYm() {
    var d = new Date();
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1);
  }

  /* ---------- 主题 ---------- */
  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    try { localStorage.setItem("zg-theme", t); } catch (e) {}
    var btn = $("#themeBtn");
    if (btn) btn.textContent = t === "dark" ? "☀ 白天" : "☾ 夜间";
  }
  function initTheme() {
    var saved = "light";
    try { saved = localStorage.getItem("zg-theme") || "light"; } catch (e) {}
    applyTheme(saved === "dark" ? "dark" : "light");
    $("#themeBtn").addEventListener("click", function () {
      var cur = document.documentElement.getAttribute("data-theme");
      applyTheme(cur === "dark" ? "light" : "dark");
    });
  }

  /* ---------- 数据加载 ---------- */
  function inlineData() { return window.__ZEEKR_INLINE__ || null; }

  function loadSummary() {
    var inl = inlineData();
    if (inl && inl.summary) return Promise.resolve(inl.summary);
    return fetch("data/summary.json", { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("no summary");
      return r.json();
    });
  }
  function loadMonth(ym) {
    var inl = inlineData();
    if (inl) return Promise.resolve((inl.records && inl.records[ym]) || null);
    return fetch("data/records/" + ym + ".json", { cache: "no-store" }).then(function (r) {
      if (!r.ok) return null;
      return r.json();
    }).catch(function () { return null; });
  }

  function loadLonghu() {
    var inl = inlineData();
    if (inl) return Promise.resolve(inl.longhu || null);
    return fetch("data/longhu.json", { cache: "no-store" }).then(function (r) {
      if (!r.ok) return null;
      return r.json();
    }).catch(function () { return null; });
  }

  /* ---------- 通用渲染 ---------- */
  function render() {
    document.querySelectorAll(".tab").forEach(function (t) {
      t.classList.toggle("active", t.getAttribute("data-tab") === state.tab);
    });
    var view = $("#view");
    if (state.error) {
      view.innerHTML = '<div class="card onboard"><div class="big">🔌</div><h3>还没有签到数据</h3>' +
        '<p>在 GitHub 仓库里手动触发一次「极氪自动签到」工作流，</p><p>跑完后这里会自动出现面板数据。</p></div>';
      return;
    }
    if (!state.summary) {
      view.innerHTML = '<div class="emptybox">加载中…</div>';
      return;
    }
    if (state.tab === "account") renderAccount();
    else if (state.tab === "records") renderRecords();
    else if (state.tab === "longhu") renderLonghu();
    else renderTrend();
  }

  function emptyIfNoAccounts() {
    var s = state.summary;
    if (!s.accounts || !s.accounts.length) {
      return '<div class="card onboard"><div class="big">🌱</div><h3>还没有绑定签到记录</h3>' +
        '<p>完成一次「极氪自动签到」运行后，这里会出现你的账号卡片。</p></div>';
    }
    return "";
  }

  /* ---------- 我的账号 ---------- */
  function renderAccount() {
    var s = state.summary;
    var empty = emptyIfNoAccounts();
    if (empty) { $("#view").innerHTML = '<div class="page-title">我的极氪账号</div>' + empty; return; }

    var a0 = s.accounts[0];
    var t = s.today || {};
    var totalAccounts = s.accounts.length;
    var signed = t.signed || 0;
    var allSigned = totalAccounts > 0 && signed === totalAccounts;
    var statusCls = allSigned ? "ok" : (signed > 0 ? "warn" : "bad");
    var statusTxt = allSigned ? "今日已签到" : (signed > 0 ? "部分已签到" : "今日未签到");
    var statusIcon = allSigned ? "✓" : (signed > 0 ? "◐" : "✗");

    var accountCards = s.accounts.map(function (a) {
      var signedToday = a.signed_today;
      var daysLeft = a.token_days_left;
      var tokenCls = daysLeft != null && daysLeft < 7 ? "warn" : "ok";
      return '<div class="acc">' +
        '<div class="avatar">' + esc(String(a.name || "Z").slice(0, 1)) + '</div>' +
        '<div class="meta">' +
          '<div class="nm">' + esc(a.name) +
            (a.platform ? '<span class="tag">' + (String(a.platform).toUpperCase() === "MINI" ? "小程序" : "App/H5") + '</span>' : "") +
          '</div>' +
          '<div class="sub">' + (daysLeft != null ? "Token 剩余 " + daysLeft + " 天" + (a.token_exp ? "（至 " + esc(a.token_exp) + "）" : "") : "Token 状态未知") + '</div>' +
        '</div>' +
        '<span class="pill ' + (signedToday ? "ok" : (tokenCls === "warn" ? "warn" : "bad")) + '">' +
          (signedToday ? "今日已签到" : (daysLeft != null && daysLeft < 7 ? "Token 将过期" : "今日未签到")) +
        '</span>' +
      '</div>';
    }).join("");

    var html = '' +
      '<div class="page-title">我的极氪账号</div>' +
      '<p class="page-sub">卡片显示 ' + esc(a0.name) + '（共 ' + totalAccounts + ' 个绑定账号）· 更新于 ' + esc(s.updated_at) + '</p>' +

      '<div class="card hero">' +
        '<div class="hero-top">' +
          '<div class="hero-status ' + statusCls + '"><span class="dot-check ' + statusCls + '">' + statusIcon + '</span>' + statusTxt + '</div>' +
          '<div class="hero-count"><b>' + signed + ' / ' + totalAccounts + '</b><span>账号已签到</span></div>' +
        '</div>' +
        '<div class="hero-sub">今日获得</div>' +
        '<div class="chips">' +
          '<span class="chip eng">⚡ 能量 <b>+' + fmt(t.walk || 0) + 'g</b></span>' +
          '<span class="chip deb">◆ 碎片 <b>' + fmt(t.debris || 0) + '</b></span>' +
          '<span class="chip val">★ 极值 <b>+' + fmt(t.integral || 0) + '</b></span>' +
        '</div>' +
      '</div>' +

      '<div class="section-title"><span>本月</span><span class="r">' + esc(String(s.run_day || "").slice(0, 7)) + '</span></div>' +
      '<div class="grid2">' +
        statCard("本月碎片", sumMonth(a0, "debris"), "个", "本月签到获得", "deb", "◆") +
        statCard("本月能量", sumMonth(a0, "walk"), "g", "本月领取的能量球", "eng", "⚡") +
        statCard("本月极值", sumMonth(a0, "integral"), "KR", "本月领取的极值", "val", "★") +
        statCard("本月签到", a0.month ? a0.month.signed_days : 0, "天", "本月有签到成功的天数", "pur", "✓") +
      '</div>' +

      '<div class="section-title"><span>账户资产</span><span class="r">来自「可领取奖励」接口余额</span></div>' +
      '<div class="grid2">' +
        statCard("总能量", a0.assets ? a0.assets.energy_total : null, "g", "账户累计能量", "eng", "⚡") +
        statCard("当前极值", a0.assets ? a0.assets.integral_total : null, "KR", "账户极值余额", "val", "★") +
      '</div>' +

      '<div class="section-title"><span>已绑定账号</span><span class="r">连签 ' + fmt(a0.streak_days || 0) + ' 天</span></div>' +
      '<div class="acc-list">' + accountCards + '</div>';
    $("#view").innerHTML = html;
  }

  function sumMonth(a, key) {
    if (!a || !a.month) return 0;
    return a.month[key] || 0;
  }

  function statCard(k, v, unit, sub, icoCls, ico) {
    var val = (v == null || isNaN(v)) ? "—" : fmt(v);
    return '<div class="stat">' +
      '<div class="ico ' + icoCls + '">' + ico + '</div>' +
      '<div class="k">' + esc(k) + '</div>' +
      '<div class="v">' + val + '<small>' + esc(unit) + '</small></div>' +
      '<div class="s">' + esc(sub) + '</div>' +
    '</div>';
  }

  /* ---------- 签到记录 ---------- */
  function dayRecs(ym, dayNum) {
    if (!state.monthDoc || !state.monthDoc.days) return [];
    var key = ym + "-" + pad2(dayNum);
    return state.monthDoc.days[key] || [];
  }

  function dayStats(recs) {
    var out = { signedOk: 0, anyFail: false, read: false, praise: false, debris: 0, walk: 0, integral: 0, gain: false };
    recs.forEach(function (r) {
      if (r.sign && r.sign.ok) out.signedOk++;
      if (!r.ok) out.anyFail = true;
      (r.tasks || []).forEach(function (t) {
        if (t.name === "阅读文章" && t.done) out.read = true;
        if ((t.name || "").indexOf("点赞") >= 0 && t.done) out.praise = true;
      });
      out.debris += r.debris || 0;
      out.walk += r.walk || 0;
      out.integral += r.integral || 0;
      if ((r.debris || 0) + (r.walk || 0) + (r.integral || 0) + (r.lottery || 0) > 0) out.gain = true;
    });
    return out;
  }

  function renderRecords() {
    var s = state.summary;
    if (!s.accounts || !s.accounts.length) {
      $("#view").innerHTML = '<div class="page-title">签到记录</div>' + emptyIfNoAccounts();
      return;
    }
    if (!state.month) state.month = ymOf(s.run_day) || todayYm();
    var ym = state.month;
    var parts = ym.split("-");
    var y = Number(parts[0]), m = Number(parts[1]);
    var firstDow = (new Date(y, m - 1, 1).getDay() + 6) % 7; // 周一=0
    var dim = new Date(y, m, 0).getDate();
    var todayStr = s.run_day || "";

    var cells = "";
    for (var b = 0; b < firstDow; b++) cells += '<div class="cell empty"></div>';
    for (var d = 1; d <= dim; d++) {
      var recs = dayRecs(ym, d);
      var st = dayStats(recs);
      var dayStr = ym + "-" + pad2(d);
      var dots = "";
      if (st.signedOk > 0) dots += '<i style="background:#10b981"></i>';
      if (st.anyFail) dots += '<i style="background:#f59e0b"></i>';
      if (st.read) dots += '<i style="background:#3b82f6"></i>';
      if (st.praise) dots += '<i style="background:#ec4899"></i>';
      if (st.gain) dots += '<i style="background:#8b5cf6"></i>';
      var cls = "cell" + (dayStr === todayStr ? " today" : "") + (state.selectedDay === dayStr ? " sel" : "");
      cells += '<div class="' + cls + '" data-day="' + dayStr + '">' +
        '<span class="d">' + d + '</span>' +
        (recs.length > 1 ? '<span class="cnt">×' + recs.length + '</span>' : "") +
        '<div class="dots">' + dots + '</div>' +
      '</div>';
    }

    var html = '' +
      '<div class="page-title">签到记录</div>' +
      '<p class="page-sub">我的账号每次执行的详细结果</p>' +
      '<div class="month-bar">' +
        '<button class="mnav" id="prevMonth" type="button">‹ 上月</button>' +
        '<div class="m">' + y + '年' + m + '月</div>' +
        '<button class="mnav" id="nextMonth" type="button">下月 ›</button>' +
      '</div>' +
      '<div class="card">' +
        '<div class="cal">' +
          ["一","二","三","四","五","六","日"].map(function (w) { return '<div class="cal-head">' + w + '</div>'; }).join("") +
          cells +
        '</div>' +
        '<div class="legend">' +
          '<span><i style="background:#10b981"></i>已签到</span>' +
          '<span><i style="background:#f59e0b"></i>未成功</span>' +
          '<span><i style="background:#3b82f6"></i>已阅读</span>' +
          '<span><i style="background:#ec4899"></i>已点赞</span>' +
          '<span><i style="background:#8b5cf6"></i>有收益</span>' +
        '</div>' +
      '</div>' +
      '<div id="dayDetail"></div>';

    $("#view").innerHTML = html;
    $("#prevMonth").addEventListener("click", function () { changeMonth(ym, -1); });
    $("#nextMonth").addEventListener("click", function () { changeMonth(ym, 1); });
    document.querySelectorAll(".cell[data-day]").forEach(function (el) {
      el.addEventListener("click", function () {
        state.selectedDay = el.getAttribute("data-day");
        renderRecords();
      });
    });

    if (!state.selectedDay || ymOf(state.selectedDay) !== ym) {
      // 默认选中：本月有记录的最近一天，否则运行日
      var pick = "";
      var days = (state.monthDoc && state.monthDoc.days) || {};
      Object.keys(days).forEach(function (k) {
        if (ymOf(k) === ym && days[k] && days[k].length) pick = k;
      });
      state.selectedDay = pick || (ymOf(todayStr) === ym ? todayStr : "");
      if (state.selectedDay) renderRecords();
    }
    renderDayDetail();
  }

  function changeMonth(ym, delta) {
    var p = ym.split("-");
    var d = new Date(Number(p[0]), Number(p[1]) - 1 + delta, 1);
    var nym = d.getFullYear() + "-" + pad2(d.getMonth() + 1);
    state.month = nym;
    state.selectedDay = "";
    state.monthDoc = null;
    state.monthLoading = true;
    loadMonth(nym).then(function (doc) {
      state.monthDoc = doc;
      state.monthLoading = false;
      renderRecords();
    });
  }

  function renderDayDetail() {
    var box = $("#dayDetail");
    if (!box) return;
    if (state.monthLoading) { box.innerHTML = '<div class="emptybox">加载中…</div>'; return; }
    var ym = state.month;
    var day = state.selectedDay;
    if (!day) { box.innerHTML = '<div class="emptybox">这个月还没有执行记录</div>'; return; }
    var recs = (state.monthDoc && state.monthDoc.days && state.monthDoc.days[day]) || [];
    if (!recs.length) { box.innerHTML = '<div class="emptybox">' + Number(day.slice(8)) + ' 日没有执行记录</div>'; return; }
    var st = dayStats(recs);

    var summ = '<div class="day-summ">' +
      '<span class="chip">签到成功 <b>' + st.signedOk + '/' + recs.length + '</b></span>' +
      '<span class="chip deb">碎片 <b>' + st.debris + '</b></span>' +
      '<span class="chip eng">能量 <b>' + fmt(st.walk) + 'g</b></span>' +
      '<span class="chip val">极值 <b>' + st.integral + '</b></span>' +
    '</div>';

    var cards = recs.map(function (r) {
      var gainChips = "";
      if (r.debris) gainChips += '<span class="chip deb">碎片 +' + r.debris + '</span>';
      if (r.walk) gainChips += '<span class="chip eng">能量 +' + fmt(r.walk) + 'g</span>';
      if (r.integral) gainChips += '<span class="chip val">极值 +' + r.integral + '</span>';
      if (r.lottery) gainChips += '<span class="chip pur">七日奖励 +' + r.lottery + '</span>';
      var line = "";
      if (r.sign && r.sign.ok) {
        line = (r.sign.already ? "已签到" : "签到成功") + (r.sign.streak_days ? " · 连续签到 " + r.sign.streak_days + " 天" : "");
      } else if (r.error) {
        line = "失败原因：" + r.error;
      } else if (r.title) {
        line = r.title;
      }
      var modeName = r.mode === "claim" ? "补领" : (r.mode === "sign" ? "只签到" : "全流程");
      var pill = r.sign && r.sign.ok ? '<span class="pill ok">已签到</span>' : (r.ok ? '<span class="pill ok">成功</span>' : '<span class="pill bad">未成功</span>');
      return '<div class="rec">' +
        '<div class="rec-top">' +
          '<div class="rec-name">' + esc(r.name) + pill + '</div>' +
          '<div class="rec-time">' + esc(r.t || "") + ' · ' + esc(modeName) + (r.tag ? " · " + esc(r.tag) : "") + '</div>' +
        '</div>' +
        (line ? '<div class="rec-line">' + esc(line) + '</div>' : "") +
        (gainChips ? '<div class="rec-gains">' + gainChips + '</div>' : "") +
      '</div>';
    }).join("");

    box.innerHTML = '<div class="day-title">' + Number(day.slice(5, 7)) + '月' + Number(day.slice(8)) + '日 签到结果<span>' + recs.length + ' 条记录</span></div>' +
      summ + cards;
  }

  /* ---------- 趋势 ---------- */
  function renderTrend() {
    var s = state.summary;
    if (!s.accounts || !s.accounts.length) {
      $("#view").innerHTML = '<div class="page-title">趋势统计</div>' + emptyIfNoAccounts();
      return;
    }
    var totals = { signed_days: 0, debris: 0, walk: 0, integral: 0 };
    s.accounts.forEach(function (a) {
      totals.signed_days += a.signed_days || 0;
      totals.debris += (a.all && a.all.debris) || 0;
      totals.walk += (a.all && a.all.walk) || 0;
      totals.integral += (a.all && a.all.integral) || 0;
    });
    var hist = s.history || [];

    var html = '' +
      '<div class="page-title">趋势统计</div>' +
      '<p class="page-sub">累计数据与近 14 天每日领取</p>' +
      '<div class="grid2">' +
        statCard("累计签到", totals.signed_days, "天", "有签到成功的天数", "pur", "✓") +
        statCard("累计碎片", totals.debris, "个", "历史领取碎片数", "deb", "◆") +
        statCard("累计能量", totals.walk, "g", "历史领取能量球", "eng", "⚡") +
        statCard("累计极值", totals.integral, "KR", "历史领取极值", "val", "★") +
      '</div>' +
      '<div class="section-title"><span>近 14 天</span><span class="r">' + esc(hist.length ? hist[0].day.slice(5) + " ~ " + hist[hist.length - 1].day.slice(5) : "") + '</span></div>' +
      '<div class="card chart"><div class="chart-title">能量球（g）<span>' + fmt(maxOf(hist, "walk")) + ' 峰值</span></div>' + barChart(hist, "walk", "#8b5cf6") + '</div>' +
      '<div class="card chart" style="margin-top:12px"><div class="chart-title">碎片（个）<span>' + fmt(maxOf(hist, "debris")) + ' 峰值</span></div>' + barChart(hist, "debris", "#3b82f6") + '</div>';
    $("#view").innerHTML = html;
  }

  function maxOf(arr, key) {
    var m = 0;
    (arr || []).forEach(function (x) { if ((x[key] || 0) > m) m = x[key] || 0; });
    return m;
  }

  function barChart(items, key, color) {
    if (!items.length) return '<div class="emptybox">暂无数据</div>';
    var W = 320, H = 150, top = 12, bottom = 20, left = 4, right = 4;
    var plotH = H - top - bottom;
    var n = items.length;
    var gap = 5;
    var bw = (W - left - right - gap * (n - 1)) / n;
    var max = Math.max(1, maxOf(items, key));
    var bars = "";
    items.forEach(function (it, i) {
      var v = it[key] || 0;
      var h = v > 0 ? Math.max(3, Math.round(v / max * plotH)) : 2;
      var x = left + i * (bw + gap);
      var y = H - bottom - h;
      var fill = v > 0 ? color : "var(--line)";
      bars += '<rect x="' + x.toFixed(1) + '" y="' + y + '" width="' + bw.toFixed(1) + '" height="' + h + '" rx="3" fill="' + fill + '" opacity="' + (v > 0 ? "0.9" : "1") + '"><title>' + esc(it.day) + ': ' + v + '</title></rect>';
      if (i % 3 === 0 || i === n - 1) {
        bars += '<text x="' + (x + bw / 2).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle" class="axis">' + esc(it.day.slice(5)) + '</text>';
      }
    });
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img">' + bars + '</svg>';
  }

  /* ---------- 龙湖天街 ---------- */
  var LH_TEXT = { ok: "已签到", already: "今日已签", risk: "风控拦截", fail: "失败", skipped: "未执行", todo: "需手动" };

  function lhPill(st, label) {
    var cls = (st === "ok" || st === "already") ? "ok" : (st === "fail" ? "bad" : "warn");
    return '<span class="pill ' + cls + '">' + esc(label) + ' ' + esc(LH_TEXT[st] || "未执行") + '</span>';
  }

  function renderLonghu() {
    var d = state.longhu;
    var pageTitle = '<div class="page-title">龙湖天街</div>';
    if (!d || !d.accounts || !d.accounts.length) {
      $("#view").innerHTML = pageTitle +
        '<div class="card onboard"><div class="big">🏬</div><h3>还没有龙湖签到数据</h3>' +
        '<p>在 GitHub 仓库 Secrets 里配置 LONGFOR_TOKEN 与 LONGFOR_DX_TOKEN 后，</p><p>手动触发一次工作流即可出现龙湖面板。</p></div>';
      return;
    }
    var a = d.accounts[0];
    var t = a.today || {};
    var mini = t.mini || {};
    var app = t.app || {};
    var doneMini = (mini.status === "ok" || mini.status === "already");
    var doneApp = (app.status === "ok" || app.status === "already");
    var n = (doneMini ? 1 : 0) + (doneApp ? 1 : 0);
    var allDone = n === 2;
    var statusCls = allDone ? "ok" : (n > 0 ? "warn" : "bad");
    var statusTxt = allDone ? "双端已签到" : (n > 0 ? "部分已签到" : "今日未签到");
    var statusIcon = allDone ? "✓" : (n > 0 ? "◐" : "✗");
    var isToday = t.day && t.day === d.day;
    var tokenWarn = a.token_days_left != null && a.token_days_left < 7;
    var note = "";
    if (a.error) note += '<div class="card" style="border-color:rgba(239,68,68,.35)"><div class="hero-sub" style="margin-top:0">异常提示</div><div style="font-size:13px;color:#ef4444;word-break:break-all">' + esc(a.error) + '</div></div>';

    var html = pageTitle +
      '<p class="page-sub">小程序「日日签 日日赚」+ App「APP签到 奖励翻倍」· 更新于 ' + esc(d.updated_at || "—") + '</p>' +
      note +
      '<div class="card hero">' +
        '<div class="hero-top">' +
          '<div class="hero-status ' + statusCls + '"><span class="dot-check ' + statusCls + '">' + statusIcon + '</span>' + (isToday ? statusTxt : "今日未执行") + '</div>' +
          '<div class="hero-count"><b>' + n + ' / 2</b><span>入口已签到</span></div>' +
        '</div>' +
        '<div class="hero-sub">今日入口</div>' +
        '<div class="chips">' +
          '<span class="chip ' + (doneMini ? "eng" : "val") + '">小程序 <b>' + esc(LH_TEXT[mini.status] || "未执行") + (mini.status === "ok" && mini.reward ? " +" + mini.reward : "") + '</b></span>' +
          '<span class="chip ' + (doneApp ? "eng" : "val") + '">App <b>' + esc(LH_TEXT[app.status] || "未执行") + (app.status === "ok" && app.reward ? " +" + app.reward : "") + '</b></span>' +
        '</div>' +
      '</div>' +

      '<div class="section-title"><span>账户资产</span><span class="r">来自龙湖会员资料接口</span></div>' +
      '<div class="grid2">' +
        statCard("珑珠余额", a.balance != null ? Math.round(a.balance * 100) / 100 : null, "珑珠", "当前可用珑珠", "val", "●") +
        statCard("成长值", a.growth_value, a.level_name || "", "会员等级成长值", "pur", "▲") +
      '</div>' +

      '<div class="section-title"><span>登录状态</span><span class="r">' + (a.token_days_left != null ? "剩余 " + a.token_days_left + " 天" : "状态未知") + '</span></div>' +
      '<div class="acc-list"><div class="acc">' +
        '<div class="avatar">龙</div>' +
        '<div class="meta"><div class="nm">' + esc(a.name || "龙湖会员") + '</div>' +
        '<div class="sub">' + (a.token_exp ? "有效期至 " + esc(a.token_exp) + " · 每次运行自动续期" : "未记录有效期") + '</div></div>' +
        '<span class="pill ' + (tokenWarn ? "warn" : "ok") + '">' + (tokenWarn ? "即将过期" : "有效") + '</span>' +
      '</div></div>' +

      '<div class="section-title"><span>最近记录</span><span class="r">小程序 / App</span></div>';

    var hist = (a.history || []).slice().reverse().slice(0, 14);
    if (!hist.length) {
      html += '<div class="emptybox">暂无历史记录</div>';
    } else {
      html += '<div class="acc-list">' + hist.map(function (h) {
        var sub = h.reward ? "成长值 +" + h.reward : "无新增成长值";
        return '<div class="acc">' +
          '<div class="avatar">' + esc(String(h.day || "").slice(8) || "·") + '</div>' +
          '<div class="meta"><div class="nm">' + esc(String(h.day || "").slice(5)) + '</div><div class="sub">' + esc(sub) + '</div></div>' +
          '<span style="display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end">' + lhPill(h.mini, "小程序") + lhPill(h.app, "App") + '</span>' +
        '</div>';
      }).join("") + '</div>';
    }
    $("#view").innerHTML = html;
  }

  /* ---------- 启动 ---------- */
  function bindTabs() {
    document.querySelectorAll(".tab").forEach(function (t) {
      t.addEventListener("click", function () {
        state.tab = t.getAttribute("data-tab");
        render();
        if (state.tab === "records" && state.month && !state.monthDoc && !state.monthLoading) {
          state.monthLoading = true;
          loadMonth(state.month).then(function (doc) {
            state.monthDoc = doc;
            state.monthLoading = false;
            if (state.tab === "records") renderRecords();
          });
        }
        window.scrollTo({ top: 0 });
      });
    });
  }

  function boot() {
    var h = String(location.hash || "").replace("#", "");
    if (h === "account" || h === "records" || h === "trend" || h === "longhu") state.tab = h;
    initTheme();
    bindTabs();
    var pLh = loadLonghu().then(function (lh) { state.longhu = lh; });
    loadSummary().then(function (sum) {
      state.summary = sum;
      state.month = ymOf(sum.run_day) || todayYm();
      state.monthDoc = null;
      state.monthLoading = true;
      return Promise.all([loadMonth(state.month), pLh]).then(function (arr) {
        state.monthDoc = arr[0];
        state.monthLoading = false;
        render();
        if (state.tab === "records") renderRecords();
      });
    }).catch(function () {
      state.error = "empty";
      render();
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
