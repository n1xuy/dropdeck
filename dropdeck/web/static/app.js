const $ = (id) => document.getElementById(id);
const PLATFORMS = ["twitch", "kick"];
const LABELS = {twitch: "Twitch", kick: "Kick"};
const fmt = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

function setHtml(target, html) {
  const el = typeof target === "string" ? $(target) : target;
  if (!el || el._html === html) return;
  el.innerHTML = html;
  el._html = html;
}

/* ------------------------------------------------------------- navigation */
function show(section) {
  const known = ["mine", "inventory", "accounts", "log", "settings"];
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
    ? `<b>${fmt(a.platform)}</b> ${fmt(a.username)}`
    : `<span class="faint">${fmt(a.platform)} not signed in</span>`).join("<br>"));
}

function platformAccount(accounts, platform) {
  return accounts.find((a) => a.platform === platform) || {platform, label: LABELS[platform],
                                                            username: "not signed in", signed_in: false};
}

const ui = {search: {twitch: "", kick: ""}, browse: {twitch: false, kick: false}, campaigns: []};

function renderBoard(platform, accounts, miner) {
  const account = platformAccount(accounts, platform);
  const who = account.signed_in ? account.username : "not signed in";
  const watching = miner.state === "Watching";
  const enabled = account.enabled !== false;
  const status = watching ? `${miner.elapsed_text} this channel · ${miner.channel}`
    : enabled ? "idle" : "disabled";
  setHtml("board-" + platform,
    `<span class="board-platform">${LABELS[platform]}</span>` +
    `<span class="board-user">${fmt(who)}</span>` +
    `<span class="board-time${watching ? " live" : ""}">${fmt(status)}</span>` +
    `<button type="button" class="btn${enabled ? "" : " primary"}" data-act="set-platform"` +
    ` data-platform="${platform}" data-enabled="${enabled}">${enabled ? "Disable" : "Enable"}</button>`);
}

function allClaimed(c) {
  return c.rewards.length > 0 && c.rewards.every((r) => r.claimed);
}

function renderWatchedChips(platform, campaigns) {
  const watched = campaigns.filter((c) => c.platform === platform && c.watched);
  const holder = $("watched-" + platform);
  if (!watched.length) {
    setHtml(holder, `<span class="faint">Nothing watched on ${LABELS[platform]} yet — search or browse to add one.</span>`);
    return;
  }
  setHtml(holder, watched.map((c) => allClaimed(c)
    ? `<span class="chip ok">${fmt(c.name)} · claimed
    <button type="button" aria-label="Unwatch ${fmt(c.name)}" data-act="unwatch"
            data-platform="${platform}" data-name="${fmt(c.name)}"
            data-act-label="Unwatching">×</button></span>`
    : `<span class="chip watch">${fmt(c.name)}${
    c.game ? ` <span class="faint">· ${fmt(c.game)}</span>` : ""}
    <button type="button" aria-label="Unwatch ${fmt(c.name)}" data-act="unwatch"
            data-platform="${platform}" data-name="${fmt(c.name)}"
            data-act-label="Unwatching">×</button></span>`).join(""));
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
  if (!mine.length) {
    setHtml(holder, `<div class="empty">No ${LABELS[platform]} campaigns match “${fmt(query)}”.</div>`);
    return;
  }
  const shown = mine.slice(0, 80);
  const rows = shown.map((c) => {
    const button = allClaimed(c)
      ? `<span class="chip ok">claimed</span>`
      : c.watched
        ? `<button type="button" class="btn danger" data-act="unwatch" data-platform="${platform}"
           data-name="${fmt(c.name)}" data-act-label="Unwatching">Unwatch</button>`
        : `<button type="button" class="btn primary" data-act="watch" data-platform="${platform}"
           data-name="${fmt(c.name)}" data-act-label="Watching">Watch</button>`;
    return `<tr>
      <td><div>${fmt(c.name)}</div><div class="faint truncate">${fmt(c.game || "—")}</div></td>
      <td class="num faint">${c.rewards.length} ${c.rewards.length === 1 ? "reward" : "rewards"}</td>
      <td class="actions">${button}</td>
    </tr>`;
  }).join("");
  const count = mine.length > shown.length
    ? `showing ${shown.length} of ${mine.length} — type to narrow the search`
    : `${mine.length} campaign${mine.length === 1 ? "" : "s"}`;
  setHtml(holder, `<p class="browse-count">${count}</p><table>
    <thead><tr><th>Campaign / game</th><th>Rewards</th><th></th></tr></thead>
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
      <span class="muted">this channel · ${fmt(miner.total_text)} total</span>
    </div>`);
  } else {
    const detail = miner.detail || "waiting for a campaign that needs minutes";
    setHtml("now-" + platform, `<div class="now-line">
      <span class="now-channel" style="font-size:15px">${fmt(miner.state.toLowerCase())}</span>
      <span class="muted">${fmt(detail)}</span>
    </div>`);
  }
}

function renderWatchedRewards(platform, campaigns) {
  const watched = campaigns.filter((c) => c.platform === platform && c.watched);
  if (!watched.length) {
    setHtml("rewards-" + platform, `<div class="empty">Nothing is being mined on ${LABELS[platform]}.<br>
      Pick a campaign above and click <b>Watch</b>.</div>`);
    return;
  }
  const rows = [];
  for (const c of watched) {
    for (const r of c.rewards) {
      const chip = r.claimed ? '<span class="chip ok">claimed</span>'
        : r.ready ? (needsConnect(c) ? '<span class="chip watch">connect</span>'
          : '<span class="chip ready">ready</span>') : "";
      rows.push(`<tr>
        <td><div>${fmt(c.name)}</div><div class="faint truncate">${fmt(r.name)}</div></td>
        <td>${meter(r.pct, r.claimed)}</td>
        <td>${chip}</td>
        <td class="num">${fmtCountdown(r.left_seconds ?? 0)}</td>
      </tr>`);
    }
  }
  setHtml("rewards-" + platform, `<table>
    <thead><tr><th>Campaign / reward</th><th>Progress</th><th>Status</th><th>Left</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>`);
}

function needsConnect(c) {
  return !!(c.connect_url && c.app_connected === false && c.connect_url.startsWith("https://"));
}

function renderInventory(platform, campaigns) {
  const holder = $("inventory-" + platform);
  const all = campaigns.filter((c) => c.platform === platform)
    .flatMap((c) => c.rewards.map((r) => ({...r, campaign: c.name, watched: c.watched,
      connect_url: c.connect_url, app_connected: c.app_connected})))
    .filter((r) => r.claimed || r.ready || r.watched);
  if (!all.length) {
    setHtml(holder, `<div class="empty">Nothing claimed and nothing watched on
      ${LABELS[platform]} yet.<br>Watch a campaign on the Mine tab to see it here.</div>`);
    return;
  }
  const claimed = all.filter((r) => r.claimed).length;
  const ready = all.filter((r) => r.ready && !r.claimed);
  const rows = all.map((r) => {
    const status = r.claimed ? '<span class="chip ok">claimed</span>'
      : r.ready ? '<span class="chip ready">ready</span>' : "";
    let action = "";
    if (r.ready && !r.claimed) {
      action = needsConnect(r)
        ? `<a class="btn primary" href="${fmt(r.connect_url)}" target="_blank"
             rel="noopener">Link account</a>`
        : `<button type="button" class="btn primary" data-act="claim"
             data-campaign="${fmt(r.campaign)}" data-reward="${fmt(r.id)}"
             data-act-label="Claiming">Claim</button>`;
    }
    return `<tr>
      <td><div>${fmt(r.name)}</div><div class="faint truncate">${fmt(r.campaign)}</div></td>
      <td>${meter(r.pct, r.claimed)}</td>
      <td>${status}</td>
      <td class="num">${fmtCountdown(r.left_seconds ?? 0)}</td>
      <td class="actions">${action}</td>
    </tr>`;
  });
  setHtml(holder,
    `<p class="muted" style="margin:0 0 12px">${all.length} rewards · ${claimed} claimed · ${ready.length} ready</p>
     <table><thead><tr><th>Reward</th><th>Progress</th><th>Status</th><th>Left</th><th></th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>`);
}

function renderLog(decisions) {
  if (!decisions.length) {
    setHtml("log", `<div class="empty">Nothing yet.<br>
      Decisions appear as the miners select channels and check progress.</div>`);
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
      ? '<span class="chip ready">waiting for browser…</span>'
      : `<button type="button" class="btn primary" data-act="sign_in" data-platform="${fmt(a.platform)}"
           data-act-label="Opening">${signed ? "Re-sign in" : "Sign in"}</button>` +
        (signed ? ` <button type="button" class="btn danger" data-act="sign_out"
           data-platform="${fmt(a.platform)}" data-act-label="Signing out">Sign out</button>` : "");
    return `<div class="account-row">
      <div><div class="account-name">${fmt(a.label)}</div>
           <div class="${signed ? "muted" : "faint"}">${signed ? fmt(a.username) : "not signed in"}</div></div>
      <div class="account-actions">${controls}</div>
    </div>`;
  }).join(""));
}

let settingsLoaded = false;
function renderSettingsForm(settings) {
  if (settingsLoaded || !settings) return;
  $("set-engine").value = settings.engine;
  $("set-twitch-enabled").checked = !!settings.accounts.twitch;
  $("set-kick-enabled").checked = !!settings.accounts.kick;
  for (const [key, value] of Object.entries(settings.miner)) {
    const input = document.getElementById("set-" + key);
    if (input) input.value = value;
  }
  settingsLoaded = true;
}

function collectSettings() {
  const values = {
    engine: $("set-engine").value,
    "accounts.twitch.enabled": $("set-twitch-enabled").checked,
    "accounts.kick.enabled": $("set-kick-enabled").checked,
  };
  for (const input of document.querySelectorAll("#settings-form input[type=number]")) {
    values[input.dataset.setting] = Number(input.value);
  }
  return values;
}

function renderSettings(state) {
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
      chips.push(`<span class="chip ${claimed ? "ok" : "watch"}"><span class="faint">${LABELS[platform]}</span> ${fmt(w)}${claimed ? " · claimed" : ""}
        <button type="button" aria-label="Remove ${fmt(w)} from the ${LABELS[platform]} watchlist"
                data-act="unwatch" data-platform="${platform}" data-name="${fmt(w)}"
                data-act-label="Unwatching">×</button></span>`);
    }
  }
  $("watchlist").innerHTML = chips.length ? chips.join("")
    : `<div class="empty" style="padding:8px 0">Watchlist is empty, so nothing is mined.<br>
       Add a campaign on the Mine page.</div>`;
  const accounts = state.accounts.map((a) =>
    `<div class="settings-row"><dt>${fmt(a.label)}</dt>
     <dd>${a.signed_in ? fmt(a.username) : '<span class="faint">not signed in</span>'}
     ${a.enabled ? "" : ' <span class="chip watch">disabled</span>'}</dd></div>`).join("");
  const miners = PLATFORMS.map((p) =>
    `<div class="settings-row"><dt>${LABELS[p]} miner</dt>
     <dd>${fmt(state.miners[p].state)}${state.miners[p].channel ? " · " + fmt(state.miners[p].channel) : ""}</dd></div>`).join("");
  setHtml("settings-rows", `
    <div class="settings-row"><dt>Engine</dt><dd>${fmt(state.engine)}</dd></div>
    ${accounts}${miners}`);
}

function renderPills(state) {
  for (const platform of PLATFORMS) {
    const pill = $("pill-" + platform);
    const miner = state.miners[platform];
    const watching = miner.state === "Watching";
    pill.textContent = watching ? `${platform} · watching ${miner.channel}` : `${platform} · idle`;
    pill.className = "pill" + (watching ? " live" : "");
  }
}

function render(state) {
  ui.campaigns = state.campaigns;
  renderWho(state.accounts);
  renderPills(state);
  $("engine").textContent = `engine ${state.engine}`;
  for (const platform of PLATFORMS) {
    const miner = state.miners[platform] || {state: "Idle", detail: "", channel: null};
    renderBoard(platform, state.accounts, miner);
    renderNow(platform, miner);
    renderWatchedChips(platform, state.campaigns);
    renderCampaignBrowser(platform, state.campaigns);
    renderWatchedRewards(platform, state.campaigns);
    renderInventory(platform, state.campaigns);
  }
  renderLog(state.decisions);
  renderAccountsList(state.accounts, state.auth);
  renderSettings(state);
  renderSettingsForm(state.settings);
}

for (const platform of PLATFORMS) {
  $("search-" + platform).addEventListener("input", (event) => {
    ui.search[platform] = event.target.value.trim().toLowerCase();
    renderCampaignBrowser(platform, ui.campaigns);
  });
}
document.addEventListener("click", (event) => {
  const browse = event.target.closest("[data-browse]");
  if (!browse) return;
  const platform = browse.dataset.browse;
  ui.browse[platform] = !ui.browse[platform];
  browse.textContent = ui.browse[platform] ? "Hide all" : "Browse all";
  renderCampaignBrowser(platform, ui.campaigns);
});

/* ---------------------------------------------------------------- actions */
let noticeTimer = null;
function notice(text, isError) {
  const box = $("notice");
  box.textContent = isError ? text : (text || "").trim().split("\\n").slice(-2).join(" · ");
  box.className = "notice" + (isError ? " error" : "");
  clearTimeout(noticeTimer);
  if (!isError) noticeTimer = setTimeout(() => { box.textContent = ""; }, 6000);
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
    if (!body.ok) throw new Error(body.output || "action failed");
    notice(body.output || "done", false);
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
    act({action: "settings", values: collectSettings()}, button);
    return;
  }
  if (button.dataset.act === "set-platform") {
    // no enabled flag: the server flips its own state, so a stale button label
    // can never send the toggle the wrong way
    act({action: "set-platform", platform: button.dataset.platform}, button);
    return;
  }
  if (button.dataset.act === "quit") {
    if (!confirm("Stop DropDeck completely? This closes both browsers, ends any "
        + "watching session and stops the dashboard.")) return;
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
      pill.textContent = `${platform} · disconnected`;
      pill.className = "pill";
    }
  }
}

show(location.hash.replace("#", "") || "mine");
window.addEventListener("hashchange", () => show(location.hash.replace("#", "") || "mine"));
poll();
setInterval(poll, 1000);
