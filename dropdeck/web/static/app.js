const $ = (id) => document.getElementById(id);
const PLATFORMS = ["twitch", "kick"];
const LABELS = {twitch: "Twitch", kick: "Kick"};
const MODE_TEXT = {
  manual: "仅关注列表（手动）",
  connected: "自动跑已连接游戏",
  all: "跑全部游戏，已连接优先",
};
const MAX_LISTED = 20;
const fmt = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const normGame = (v) => String(v || "").replace(/[-_]/g, " ").toLowerCase().replace(/\s+/g, " ").trim();
const priorityEntry = (v) => {
  const raw = String(v || "").trim();
  const m = /^(twitch|kick):(.+)$/i.exec(raw);
  return m ? {platform: m[1].toLowerCase(), name: m[2].trim()} : {platform: "", name: raw};
};

function setHtml(target, html) {
  const el = typeof target === "string" ? $(target) : target;
  if (!el || el._html === html) return;
  el.innerHTML = html;
  el._html = html;
}

function applyTheme(theme) {
  const value = theme === "classic" ? "classic" : "macos";
  document.documentElement.dataset.theme = value;
  try { localStorage.setItem("dropdeck-theme", value); } catch (_) {}
  const toggle = document.querySelector('[data-act="toggle-theme"]');
  if (toggle) toggle.textContent = value === "macos" ? "切换经典" : "切换 macOS";
  const select = $("set-ui-theme");
  if (select) select.value = value;
}

function minutesText(sec) {
  const m = Math.floor((sec || 0) / 60);
  return m >= 60 ? `${Math.floor(m / 60)} 小时 ${m % 60} 分钟` : `${m} 分钟`;
}

/* ------------------------------------------------------------- navigation */
function show(section) {
  const known = ["mine", "inventory", "accounts", "diagnose", "log", "settings"];
  if (!known.includes(section)) section = "mine";
  for (const el of document.querySelectorAll("section[id^=section-]")) {
    el.hidden = el.id !== "section-" + section;
  }
  for (const button of document.querySelectorAll("nav button")) {
    if (button.dataset.go === section) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}
for (const button of document.querySelectorAll("nav button")) {
  button.addEventListener("click", () => {
    location.hash = button.dataset.go;
    show(button.dataset.go);
  });
}

/* ------------------------------------------------------------------ views */
function meter(pct, done) {
  const width = Math.max(0, Math.min(100, pct));
  return `<div class="meter"><div class="meter-track"><div class="meter-fill${done ? " done" : ""}"
    style="width:${width}%"></div></div><span class="num faint">${pct}%</span></div>`;
}

function renderWho(accounts) {
  setHtml("who", accounts.map((a) => a.signed_in
    ? `<b>${fmt(a.label)}</b> ${fmt(a.username)}`
    : `<span class="faint">${fmt(a.label)} 未登录</span>`).join("<br>"));
}

function platformAccount(accounts, platform) {
  return accounts.find((a) => a.platform === platform) || {platform, label: LABELS[platform],
                                                             username: "未登录", signed_in: false};
}

const ui = {search: {twitch: "", kick: ""}, browse: {twitch: false, kick: false},
            campaigns: [], mode: "manual", priority: []};

function renderBoard(platform, accounts, miner) {
  const account = platformAccount(accounts, platform);
  const who = account.signed_in ? account.username : "未登录";
  const watching = miner.state === "Watching";
  const enabled = account.enabled !== false;
  const status = watching ? `本频道 ${miner.elapsed_text} · ${miner.channel}`
    : enabled ? "空闲" : "已停用";
  setHtml("board-" + platform,
    `<span class="board-platform">${LABELS[platform]}</span>` +
    `<span class="board-user">${fmt(who)}</span>` +
    `<span class="board-time${watching ? " live" : ""}">${fmt(status)}</span>` +
    `<button type="button" class="btn${enabled ? "" : " primary"}" data-act="set-platform"` +
    ` data-platform="${platform}" data-enabled="${enabled}">${enabled ? "停用" : "启用"}</button>`);
}

function allClaimed(c) {
  return c.rewards.length > 0 && c.rewards.every((r) => r.claimed);
}

function priorityRank(c) {
  const names = new Set([c.name, c.game || "", c.slug || ""].filter(Boolean).map(normGame));
  for (let i = 0; i < ui.priority.length; i++) {
    const entry = priorityEntry(ui.priority[i]);
    if ((!entry.platform || entry.platform === c.platform) && names.has(normGame(entry.name))) {
      return i;
    }
  }
  return ui.priority.length;
}

function sortPriority(campaigns) {
  return [...campaigns].sort((a, b) =>
    (a.connected === true ? 0 : 1) - (b.connected === true ? 0 : 1) ||
    priorityRank(a) - priorityRank(b) ||
    (a.watched && !b.watched ? -1 : b.watched && !a.watched ? 1 : 0) ||
    (a.ends_in_hours ?? 9e9) - (b.ends_in_hours ?? 9e9));
}

function connectedBadge(c) {
  let out = "";
  if (c.connected === true) out += '<span class="chip ok">已连接</span> ';
  else if (c.connected === false && c.connect_url) out += '<span class="chip ready">需绑定</span> ';
  if (c.ends_in_hours !== null && c.ends_in_hours !== undefined && c.ends_in_hours <= 24) {
    out += `<span class="chip ready">快结束 · 剩 ${Math.max(1, Math.ceil(c.ends_in_hours))} 小时</span> `;
  }
  return out;
}

const priorityTarget = (c) => c.game || c.name;

function renderWatchedChips(platform, campaigns) {
  const watched = sortPriority(campaigns.filter((c) => c.platform === platform && c.watched));
  const holder = $("watched-" + platform);
  if (!watched.length) {
    setHtml(holder, `<span class="faint">${LABELS[platform]} 还没有关注活动 — 在下方搜索或点「显示全部」添加。</span>`);
    return;
  }
  const shown = watched.slice(0, MAX_LISTED);
  const more = watched.length > shown.length
    ? `<span class="chip">…还有 ${watched.length - shown.length} 个活动</span>` : "";
  setHtml(holder, shown.map((c) => allClaimed(c)
    ? `<span class="chip ok">${fmt(c.name)} · 已领完
    <button type="button" aria-label="${ui.mode === "manual" ? "取消关注" : "排除"} ${fmt(c.name)}"
            data-act="unwatch" data-platform="${platform}" data-name="${fmt(c.name)}"
            data-act-label="处理中">×</button></span>`
    : `<span class="chip watch">${connectedBadge(c)}${fmt(c.name)}${
    c.game ? ` <span class="faint">· ${fmt(c.game)}</span>` : ""}
    <button type="button" aria-label="置顶优先 ${fmt(priorityTarget(c))}" data-act="priority"
            data-op="add" data-name="${fmt(priorityTarget(c))}"
            title="让这个游戏先跑" data-act-label="处理中">置顶</button>
    <button type="button" aria-label="${ui.mode === "manual" ? "取消关注" : "排除"} ${fmt(c.name)}" data-act="unwatch"
            data-platform="${platform}" data-name="${fmt(c.name)}"
            data-act-label="处理中">×</button></span>`).join("") + more);
}

function renderCampaignBrowser(platform, campaigns) {
  const holder = $("campaigns-" + platform);
  const query = ui.search[platform];
  const open = ui.browse[platform] || query.length > 0;
  holder.hidden = !open;
  if (!open) { setHtml(holder, ""); return; }
  let mine = campaigns.filter((c) => c.platform === platform);
  if (query) {
    mine = mine.filter((c) => `${c.name} ${c.game || ""}`.toLowerCase().includes(query));
  }
  mine = sortPriority(mine);
  if (!mine.length) {
    setHtml(holder, `<div class="empty">没有匹配「${fmt(query)}」的 ${LABELS[platform]} 活动。</div>`);
    return;
  }
  const shown = mine.slice(0, 80);
  const rows = shown.map((c) => {
    const button = allClaimed(c)
      ? `<span class="chip ok" data-state="claimed">已领取</span>`
      : c.watched
        ? `<button type="button" class="btn danger" data-act="unwatch"
              data-platform="${platform}" data-name="${fmt(c.name)}"
              data-act-label="处理中">${ui.mode === "manual" ? "取消关注" : "排除"}</button>`
        : `<button type="button" class="btn primary" data-act="watch"
              data-platform="${platform}" data-name="${fmt(c.name)}"
              data-act-label="处理中">关注</button>`;
    const pin = `<button type="button" class="btn" data-act="priority" data-op="add"
            data-name="${fmt(priorityTarget(c))}" title="让这个游戏先跑"
            data-act-label="处理中">置顶</button>`;
    return `<tr>
      <td><div>${connectedBadge(c)}${fmt(c.name)}</div><div class="faint truncate">${fmt(c.game || "—")}</div></td>
      <td class="num faint">${c.rewards.length} 个奖励</td>
      <td class="actions">${pin} ${button}</td>
    </tr>`;
  }).join("");
  const count = mine.length > shown.length
    ? `显示 ${shown.length} / ${mine.length} 个（已连接优先） — 输入关键字缩小范围`
    : `共 ${mine.length} 个活动（已连接优先）`;
  setHtml(holder, `<p class="browse-count">${count}</p><table>
    <thead><tr><th>活动 / 游戏</th><th>奖励</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table>`);
}

function fmtCountdown(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function renderNow(platform, miner) {
  if (miner.state === "Watching") {
    setHtml("now-" + platform, `<div class="now-line">
      <span class="now-channel">${fmt(miner.channel)}</span>
      <span class="now-campaign">${fmt(miner.campaign)}</span>
      <span class="clock">${fmt(miner.elapsed_text)}</span>
      <span class="muted">本频道 · 累计 ${fmt(miner.total_text)}</span>
    </div>`);
  } else {
    const detail = miner.detail || "等待需要观看时长的活动";
    setHtml("now-" + platform, `<div class="now-line">
      <span class="now-channel" style="font-size:15px">${fmt(miner.state)}</span>
      <span class="muted">${fmt(detail)}</span>
    </div>`);
  }
}

function renderWatchedRewards(platform, campaigns) {
  const watched = sortPriority(campaigns.filter((c) => c.platform === platform && c.watched));
  if (!watched.length) {
    setHtml("rewards-" + platform, `<div class="empty">${LABELS[platform]} 暂无正在刷的活动。<br>
      在上面选一个活动并点 <b>关注</b>，或到「设置与备份」开启自动模式。</div>`);
    return;
  }
  const rows = [];
  let total = 0;
  for (const c of watched) {
    for (const r of c.rewards) {
      total += 1;
      if (rows.length >= MAX_LISTED) continue;
      const chip = r.claimed ? '<span class="chip ok">已领取</span>'
        : r.ready ? (needsConnect(c) ? '<span class="chip watch">需绑定</span>'
          : '<span class="chip ready">可领取</span>') : "";
      rows.push(`<tr>
        <td><div>${connectedBadge(c)}${fmt(c.name)}</div><div class="faint truncate">${fmt(r.name)}</div></td>
        <td>${meter(r.pct, r.claimed)}</td>
        <td>${chip}</td>
        <td class="num">${fmtCountdown(r.left_seconds ?? 0)}</td>
      </tr>`);
    }
  }
  const more = total > rows.length
    ? `<p class="faint">按已连接优先显示前 ${rows.length} / ${total} 个奖励</p>` : "";
  setHtml("rewards-" + platform, `<table>
    <thead><tr><th>活动 / 奖励</th><th>进度</th><th>状态</th><th>剩余</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>${more}`);
}

function needsConnect(c) {
  return !!(c.connect_url && c.app_connected === false && c.connect_url.startsWith("https://"));
}

function renderInventory(platform, campaigns) {
  const holder = $("inventory-" + platform);
  const all = campaigns.filter((c) => c.platform === platform)
    .flatMap((c) => c.rewards.map((r) => ({...r, campaign: c.name, watched: c.watched,
      connected: c.connected, connect_url: c.connect_url, app_connected: c.app_connected})))
    .filter((r) => r.claimed || r.ready || r.watched);
  const ready = all.filter((r) => r.ready && !r.claimed);
  if (!all.length) {
    setHtml(holder, `<div class="empty">${LABELS[platform]} 还没有已领取或正在刷的奖励。<br>先在「挂机看板」关注活动，或开启自动模式。</div>`);
    return 0;
  }
  const claimed = all.filter((r) => r.claimed).length;
  const shown = [...all].sort((a, b) =>
    (a.ready && !a.claimed ? 0 : 1) - (b.ready && !b.claimed ? 0 : 1) ||
    (a.claimed ? 0 : 1) - (b.claimed ? 0 : 1) ||
    (a.connected === true ? 0 : 1) - (b.connected === true ? 0 : 1) ||
    b.pct - a.pct).slice(0, MAX_LISTED);
  const rows = shown.map((r) => {
    const status = r.claimed ? '<span class="chip ok">已领取</span>'
      : r.ready ? '<span class="chip ready">可领取</span>' : "";
    let action = "";
    if (r.ready && !r.claimed) {
      action = needsConnect(r)
        ? `<a class="btn primary" href="${fmt(r.connect_url)}" target="_blank"
             rel="noopener">Link account</a>`
        : `<button type="button" class="btn primary" data-act="claim"
             data-campaign="${fmt(r.campaign)}" data-reward="${fmt(r.id)}"
             data-act-label="领取中">领取</button>`;
    }
    return `<tr>
      <td><div>${connectedBadge(r)}${fmt(r.name)}</div><div class="faint truncate">${fmt(r.campaign)}</div></td>
      <td>${meter(r.pct, r.claimed)}</td>
      <td>${status}</td>
      <td class="num">${fmtCountdown(r.left_seconds ?? 0)}</td>
      <td class="actions">${action}</td>
    </tr>`;
  });
  const more = all.length > shown.length
    ? `<p class="faint">按可领取、已领取、已连接优先显示前 ${shown.length} / ${all.length} 个奖励</p>` : "";
  setHtml(holder,
    `<p class="muted" style="margin:0 0 12px">共 ${all.length} 个 · 已领取 ${claimed} · 可领取 ${ready.length}</p>
     <table><thead><tr><th>奖励</th><th>进度</th><th>状态</th><th>剩余</th><th></th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>${more}`);
  return ready.length;
}

function renderSummary(guardState) {
  const s = (guardState && guardState.summary) || {watched_seconds: 0, claimed: 0, errors: 0, sessions: 0};
  const paused = guardState && guardState.reason;
  const browser = (guardState && guardState.browser) || {};
  setHtml("daily-summary",
    `<div class="summary-grid">
       <div><span class="faint">今日观看</span><b>${minutesText(s.watched_seconds)}</b></div>
       <div><span class="faint">今日领取</span><b>${s.claimed} 个</b></div>
       <div><span class="faint">今日异常</span><b>${s.errors} 次</b></div>
       <div><span class="faint">Chrome 内存</span><b>${browser.mib ? browser.mib + " MiB" : "未启动"}</b></div>
     </div>` +
    (paused ? `<p class="chip ready" style="margin-top:10px">已暂停：${fmt(PAUSE_TEXT[paused] || paused)}</p>` : ""));
  const pill = $("guard-pill");
  pill.hidden = !paused;
  if (paused) pill.textContent = "已暂停 · " + (PAUSE_TEXT[paused] || paused);
}

const PAUSE_TEXT = {
  quiet_hours: "免打扰时段",
  daily_limit: "已达今日时长上限",
  all_done: "关注活动已全部领完",
};
const CHECK_TEXT = {
  auth: (ok, d) => ok ? "已登录" : "未登录 — 请到「账号登录」完成登录",
  enabled: (ok, d) => ok ? "已启用" : "已被停用 — 请到「设置与备份」启用",
  watchlist: (ok, d) => ok ? d : "当前模式下没有需要观看时长的活动 — 请先登录账号、在「挂机看板」关注活动，或到「设置与备份」开启自动模式",
  ready_claims: (ok, d) => d + " — 请到「掉落仓库」领取",
  miner_detail: (ok, d) => d,
  paused: (ok, d) => "当前暂停：" + (PAUSE_TEXT[d] || d),
};

function renderDiagnostics(state) {
  const diag = state.diagnostics || {checks: [], recent_errors: []};
  const rows = (diag.checks || []).map((c) => {
    const text = CHECK_TEXT[c.code] ? CHECK_TEXT[c.code](c.ok, c.detail) : c.detail;
    const label = c.platform ? LABELS[c.platform] : "整体";
    return `<div class="diag-row">
      <span class="chip ${c.ok ? "ok" : "ready"}">${c.ok ? "正常" : "注意"}</span>
      <span class="muted">${fmt(label)}</span>
      <span>${fmt(text)}</span>
    </div>`;
  });
  const hasProblem = (diag.checks || []).some((c) => !c.ok);
  setHtml("diagnostics-list",
    (hasProblem ? `<p class="chip ready" style="margin-top:0">发现 ${(diag.checks || []).filter((c) => !c.ok).length} 项需要注意</p>`
                 : `<p class="chip ok" style="margin-top:0">一切正常，正在按关注列表观看</p>`) +
    `<div class="diag-list">${rows.join("")}</div>`);

  const errors = diag.recent_errors || [];
  setHtml("diagnostics-errors", errors.length
    ? `<div class="diag-list">${errors.map((e) => `<div class="diag-row">
         <span class="num faint">${fmt(e.ts)}</span><span class="chip ready">${fmt(e.platform)}</span>
         <span><b>${fmt(e.kind)}</b> · ${fmt(e.detail)}</span></div>`).join("")}</div>`
    : `<div class="empty">最近没有异常记录。</div>`);

  const browser = (state.guard && state.guard.browser) || {};
  setHtml("diagnostics-browser", `<div class="summary-grid">
      <div><span class="faint">标签数</span><b>${browser.tabs ?? 0} / 2</b></div>
      <div><span class="faint">Chrome 进程</span><b>${browser.processes ?? 0}</b></div>
      <div><span class="faint">内存占用</span><b>${browser.mib ?? 0} MiB</b></div>
      <div><span class="faint">引擎</span><b>${fmt(state.engine)}</b></div>
    </div>`);
}

function renderLog(decisions) {
  if (!decisions.length) {
    setHtml("log", `<div class="empty">还没有记录。<br>选频道、暂停和领取的原因会显示在这里。</div>`);
    return;
  }
  setHtml("log", `<ul class="rows">${decisions.map((d) => `<li>
      <span class="num faint">${fmt(d.ts)}</span>
      <span class="kind">${fmt(d.kind)}</span>
      <span class="detail">${fmt(d.detail)}</span></li>`).join("")}</ul>`);
}

function renderAccountsList(accounts, auth) {
  const box = $("auth-status");
  const state = auth && auth.state;
  if (state === "waiting" || state === "saved" || state === "error") {
    box.hidden = false;
    box.className = "auth-status " + state;
    box.textContent = auth.message || state;
  } else {
    box.hidden = true;
  }
  setHtml("accounts-list", accounts.map((a) => {
    const signed = a.signed_in;
    const busy = state === "waiting" && auth.platform === a.platform;
    const controls = busy
      ? '<span class="chip ready">等待浏览器登录…</span>'
      : `<button type="button" class="btn primary" data-act="sign_in" data-platform="${fmt(a.platform)}"
           data-act-label="打开中">${signed ? "重新登录" : "登录"}</button>` +
        (signed ? ` <button type="button" class="btn danger" data-act="sign_out"
           data-platform="${fmt(a.platform)}" data-act-label="退出中">退出登录</button>` : "");
    return `<div class="account-row">
      <div><div class="account-name">${fmt(a.label)}</div>
           <div class="${signed ? "muted" : "faint"}">${signed ? fmt(a.username) : "未登录"}</div></div>
      <div class="account-actions">${controls}</div>
    </div>`;
  }).join(""));
}

let settingsLoaded = false;
function renderSettingsForm(settings) {
  if (settingsLoaded || !settings) return;
  const all = {...settings.miner, ...settings.guard};
  for (const [key, value] of Object.entries(all)) {
    const input = document.querySelector(`[data-setting="guard.${key}"], [data-setting="miner.${key}"]`);
    if (input) {
      if (input.type === "checkbox") input.checked = !!value;
      else input.value = value ?? "";
    }
  }
  $("set-engine").value = settings.engine;
  $("set-watch-mode").value = settings.watch_mode || "manual";
  $("set-twitch-enabled").checked = !!settings.accounts.twitch;
  $("set-kick-enabled").checked = !!settings.accounts.kick;
  $("set-policies-default-claims").value = settings.claims_policy || "ask";
  applyTheme(settings.ui?.theme || document.documentElement.dataset.theme || "macos");
  settingsLoaded = true;
}

function collectSettings() {
  const values = {};
  for (const input of document.querySelectorAll("[data-setting]")) {
    const key = input.dataset.setting;
    if (input.type === "checkbox") values[key] = input.checked;
    else if (input.type === "number") values[key] = Number(input.value);
    else values[key] = input.value;
  }
  return values;
}

function renderBackups(backups) {
  const list = backups || [];
  setHtml("backup-list", list.length
    ? `<div class="diag-list">${list.map((b) => `<div class="diag-row">
         <span class="muted">${fmt(b.name)}</span><span class="num faint">${b.size_kb} KB</span>
         <button type="button" class="btn danger" data-act="restore" data-name="${fmt(b.name)}"
                 data-act-label="还原中">还原此备份</button></div>`).join("")}</div>`
    : `<div class="faint">还没有备份。点「立即备份」保存当前配置、数据库和登录凭据。</div>`);
}

function renderPriorityList(state) {
  const list = state.game_priority || [];
  setHtml("game-priority", list.length
    ? list.map((w, i) => {
        const entry = priorityEntry(w);
        const label = entry.platform ? `${LABELS[entry.platform] || entry.platform} · ${entry.name}`
                                     : entry.name;
        return `<span class="chip watch">#${i + 1} ${fmt(label)}
          <button type="button" aria-label="上移 ${fmt(entry.name)}" data-act="priority"
                  data-op="up" data-name="${fmt(w)}" data-act-label="处理中">↑</button>
          <button type="button" aria-label="下移 ${fmt(entry.name)}" data-act="priority"
                  data-op="down" data-name="${fmt(w)}" data-act-label="处理中">↓</button>
          <button type="button" aria-label="移除 ${fmt(entry.name)}" data-act="priority"
                  data-op="remove" data-name="${fmt(w)}" data-act-label="处理中">×</button></span>`;
      }).join("")
    : `<div class="faint">还没有手动指定顺序，当前按「已连接 → 快结束优先」自动排。</div>`);
  const games = [...new Set((state.campaigns || []).map((c) => c.game || c.name).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b, "zh"));
  setHtml("priority-games", games.map((g) => `<option value="${fmt(g)}"></option>`).join(""));
}

function renderSettings(state) {
  setHtml("watchlist-hint", state.watch_mode === "manual"
    ? "手动模式：这里就是全部会挂机的活动，点 × 取消关注后不再跑它。"
    : "自动模式下这里只是「额外固定关注」的活动，不写进来也会自动检查；点 × 只移除固定关注，仍会按运行模式自动跑。想彻底不跑，请在「挂机看板」对活动点「排除」。");
  const perPlatform = state.watchlists || {};
  const nameClaimed = (platform, name) => {
    const key = (name || "").trim().toLowerCase();
    return (state.campaigns || []).some((c) => c.platform === platform && allClaimed(c) &&
      (c.name.trim().toLowerCase() === key || (c.slug || "").trim().toLowerCase() === key.replace(/[ _]+/g, "-")));
  };
  const chips = [];
  for (const platform of PLATFORMS) {
    for (const w of (perPlatform[platform] || [])) {
      const claimed = nameClaimed(platform, w);
      chips.push(`<span class="chip ${claimed ? "ok" : "watch"}"><span class="faint">${LABELS[platform]}</span> ${fmt(w)}${claimed ? " · 已领完" : ""}
        <button type="button" aria-label="移除固定关注 ${fmt(w)}"
                title="只移出关注列表，不排除"
                data-act="unpin" data-platform="${platform}" data-name="${fmt(w)}"
                data-act-label="处理中">×</button></span>`);
    }
  }
  setHtml("watchlist", chips.length ? chips.join("")
    : `<div class="empty" style="padding:8px 0">${state.watch_mode === "manual"
        ? "关注列表为空，因此不会挂机。<br>请到「挂机看板」添加活动，或开启自动模式。"
        : "自动模式下无需手动固定关注；这里可额外固定优先活动。"}</div>`);
  const excluded = state.excluded || [];
  setHtml("excluded", excluded.length
    ? excluded.map((w) => {
        const colon = w.indexOf(":");
        const platform = colon > 0 ? w.slice(0, colon) : "";
        return `<span class="chip">${platform ? `${LABELS[platform] || platform} · ` : ""}${fmt(colon > 0 ? w.slice(colon + 1) : w)}
        <button type="button" aria-label="恢复 ${fmt(w)}" data-act="watch"
                data-platform="${fmt(platform)}" data-name="${fmt(colon > 0 ? w.slice(colon + 1) : w)}"
                data-act-label="处理中">×</button></span>`;
      }).join("")
    : `<div class="faint">没有排除任何活动。</div>`);
  const accounts = state.accounts.map((a) =>
    `<div class="settings-row"><dt>${fmt(a.label)}</dt>
     <dd>${a.signed_in ? fmt(a.username) : '<span class="faint">未登录</span>'}
     ${a.enabled ? "" : ' <span class="chip watch">已停用</span>'}</dd></div>`).join("");
  const miners = PLATFORMS.map((p) =>
    `<div class="settings-row"><dt>${LABELS[p]} 看护</dt>
     <dd>${fmt(state.miners[p].state)}${state.miners[p].channel ? " · " + fmt(state.miners[p].channel) : ""}</dd></div>`).join("");
  const claims = {auto: "就绪自动领取", ask: "询问后领取", never: "不自动领取"};
  const hb = state.settings && state.settings.miner && state.settings.miner.twitch_heartbeat;
  const kw = state.settings && state.settings.miner && state.settings.miner.kick_websocket;
  let engineText;
  if (state.engine !== "auto") engineText = fmt(state.engine);
  else if (hb && kw) engineText = "auto（纯 Python · Twitch/Kick 心跳，异常自动回退）";
  else if (hb) engineText = "auto（纯 Python · Twitch 心跳）";
  else if (kw) engineText = "auto（纯 Python · Kick 心跳）";
  else engineText = "auto（纯 Python HttpEngine，不启动 Chrome）";
  setHtml("settings-rows", `
    <div class="settings-row"><dt>运行模式</dt><dd>${fmt(MODE_TEXT[ui.mode] || ui.mode)}</dd></div>
    <div class="settings-row"><dt>优先游戏</dt><dd>${(ui.priority || []).length
      ? ui.priority.map((p) => fmt(priorityEntry(p).name)).join(" → ") : "按快结束优先"}</dd></div>
    <div class="settings-row"><dt>引擎</dt><dd>${engineText}</dd></div>
    <div class="settings-row"><dt>领取策略</dt><dd>${fmt(claims[state.settings.claims_policy] || state.settings.claims_policy)}</dd></div>
    ${accounts}${miners}`);
}

function renderPills(state) {
  for (const platform of PLATFORMS) {
    const pill = $("pill-" + platform);
    const miner = state.miners[platform];
    const watching = miner.state === "Watching";
    pill.textContent = watching ? `${LABELS[platform]} · ${miner.channel}` : `${LABELS[platform]} · 空闲`;
    pill.className = "pill" + (watching ? " live" : "");
  }
  const hb = state.settings && state.settings.miner && state.settings.miner.twitch_heartbeat;
  const kw = state.settings && state.settings.miner && state.settings.miner.kick_websocket;
  $("engine").textContent = state.engine === "auto"
    ? (hb && kw ? "纯 Python · 双平台心跳" : hb ? "纯 Python · Twitch 心跳" : kw ? "纯 Python · Kick 心跳" : "纯 Python · HttpEngine")
    : "引擎 " + state.engine;
  const mode = state.watch_mode || state.settings?.watch_mode || "manual";
  ui.mode = mode;
  const connectedCount = (state.campaigns || []).filter((c) => c.connected === true).length;
  const priorityTop = (ui.priority || []).slice(0, 3).map((p) => priorityEntry(p).name).join(" → ");
  setHtml("mode-desc", mode === "manual"
    ? `当前：仅关注列表（手动） · ${(state.watchlist || []).length} 个固定活动${priorityTop ? ` · 优先：${fmt(priorityTop)}` : ""}`
    : `当前：${MODE_TEXT[mode] || mode} · 已检测到 ${connectedCount} 个已绑定游戏账号的活动${priorityTop ? ` · 优先：${fmt(priorityTop)}` : " · 快结束的会先跑"}`);
}

function render(state) {
  ui.campaigns = state.campaigns;
  ui.priority = state.game_priority || [];
  renderWho(state.accounts);
  renderPills(state);
  renderSummary(state.guard);
  for (const platform of PLATFORMS) {
    const miner = state.miners[platform] || {state: "Idle", detail: "", channel: null};
    renderBoard(platform, state.accounts, miner);
    renderNow(platform, miner);
    renderWatchedChips(platform, state.campaigns);
    renderCampaignBrowser(platform, ui.campaigns);
    renderWatchedRewards(platform, state.campaigns);
  }
  const readyTotal = PLATFORMS.reduce(
    (sum, p) => sum + renderInventory(p, state.campaigns.filter((c) => c.platform === p)), 0
  );
  $("ready-count").textContent = readyTotal ? `当前有 ${readyTotal} 个奖励可领取` : "当前没有可领取的奖励";
  $("claim-all").disabled = readyTotal === 0;
  renderLog(state.decisions);
  renderAccountsList(state.accounts, state.auth);
  renderDiagnostics(state);
  renderSettings(state);
  renderPriorityList(state);
  renderSettingsForm(state.settings);
  renderBackups(state.backups);
}

for (const platform of PLATFORMS) {
  $("search-" + platform).addEventListener("input", (event) => {
    ui.search[platform] = event.target.value.trim().toLowerCase();
    renderCampaignBrowser(platform, ui.campaigns);
  });
}
document.addEventListener("click", (event) => {
  const go = event.target.closest("[data-go]:not(nav button)");
  if (go) {
    location.hash = go.dataset.go;
    show(go.dataset.go);
    return;
  }
  const browse = event.target.closest("[data-browse]");
  if (!browse) return;
  const platform = browse.dataset.browse;
  ui.browse[platform] = !ui.browse[platform];
  browse.textContent = ui.browse[platform] ? "收起" : "显示全部";
  renderCampaignBrowser(platform, ui.campaigns);
});

/* ---------------------------------------------------------------- actions */
let noticeTimer = null;
function notice(text, isError) {
  const box = $("notice");
  box.textContent = isError ? text : (text || "").trim().split("\n").slice(-2).join(" · ");
  box.className = "notice" + (isError ? " error" : "");
  clearTimeout(noticeTimer);
  if (!isError) noticeTimer = setTimeout(() => { box.textContent = ""; }, 7000);
}

async function act(payload, button) {
  if (button) button.disabled = true;
  try {
    const response = await fetch("/api/action", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    const body = await response.json();
    if (!body.ok) throw new Error(body.output || body.error || "操作失败");
    notice(body.output || "完成", false);
    await poll();
  } catch (err) {
    notice(err.message || String(err), true);
  } finally {
    if (button) button.disabled = false;
  }
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-act]");
  if (!button) return;
  if (button.dataset.act === "save-settings") {
    const values = collectSettings();
    act({action: "settings", values}, button).then(() => {
      if (values["ui.theme"]) applyTheme(values["ui.theme"]);
    });
    return;
  }
  if (button.dataset.act === "toggle-theme") {
    const next = document.documentElement.dataset.theme === "macos" ? "classic" : "macos";
    applyTheme(next);
    act({action: "settings", values: {"ui.theme": next}}, button);
    return;
  }
  if (button.dataset.act === "priority" && button.dataset.op === "add-from-input") {
    const input = $("priority-input");
    const name = (input.value || "").trim();
    if (!name) { notice("请先输入游戏或活动名", true); return; }
    act({action: "priority", op: "add", name}, button).then(() => { input.value = ""; });
    return;
  }
  if (button.dataset.act === "set-platform") {
    act({action: "set-platform", platform: button.dataset.platform}, button);
    return;
  }
  if (button.dataset.act === "restore") {
    if (!confirm(`确定还原备份 ${button.dataset.name} 吗？当前配置、数据库和登录凭据将被覆盖，之后需要重启 DropDeck。`)) return;
    act({action: "restore", name: button.dataset.name}, button);
    return;
  }
  if (button.dataset.act === "quit") {
    if (!confirm("确定完全退出 DropDeck 吗？这会关闭 Chrome 标签页、结束挂机并停止管理页面。")) return;
    act({action: "quit"}, button);
    return;
  }
  const payload = {action: button.dataset.act};
  if (button.dataset.name) payload.name = button.dataset.name;
  if (button.dataset.campaign) payload.campaign = button.dataset.campaign;
  if (button.dataset.reward) payload.reward_id = button.dataset.reward;
  if (button.dataset.platform) payload.platform = button.dataset.platform;
  act(payload, button);
});

/* ------------------------------------------------------------------ poll */
async function poll() {
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    const {state} = await response.json();
    render(state);
  } catch (err) {
    for (const platform of PLATFORMS) {
      const pill = $("pill-" + platform);
      pill.textContent = `${LABELS[platform]} · 已断开`;
      pill.className = "pill";
    }
  }
}

show(location.hash.replace("#", "") || "mine");
window.addEventListener("hashchange", () => show(location.hash.replace("#", "") || "mine"));
poll();
setInterval(poll, 1000);
