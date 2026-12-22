"""The whole frontend: one HTML document, inline CSS and vanilla JS. No build step.

Mine is split into one panel per platform (Kick / Twitch). Each panel has an account dropdown
that shows the signed-in username and that platform's live watch time. Actions post to
/api/action; the page polls /api/state every second.
"""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DropDeck</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #0f1113; --panel: #15181b; --panel-2: #1a1e22; --line: #262b31;
    --fg: #e6ebef; --muted: #8b98a5; --faint: #5f6b77;
    --accent: #58c07a; --warn: #e3b341; --danger: #e06c75;
    --radius: 8px; --pad: 16px;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    margin: 0; background: var(--bg); color: var(--fg);
    font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .shell { display: grid; grid-template-columns: 232px 1fr; height: 100dvh; }

  /* ---------------------------------------------------------------- sidebar */
  .sidebar {
    background: var(--panel); border-right: 1px solid var(--line);
    display: flex; flex-direction: column; padding: var(--pad);
    position: sticky; top: 0; height: 100dvh;
  }
  .brand { font-size: 15px; font-weight: 650; letter-spacing: -0.01em; margin: 4px 0 2px; }
  .brand span { color: var(--accent); }
  .who { color: var(--muted); font-size: 12px; margin-bottom: 20px; }
  .who b { color: var(--fg); font-weight: 550; }
  nav { display: flex; flex-direction: column; gap: 2px; }
  nav button {
    all: unset; cursor: pointer; display: flex; align-items: center; gap: 10px;
    padding: 8px 10px; border-radius: 6px; color: var(--muted); font-size: 13.5px;
  }
  nav button:hover { background: var(--panel-2); color: var(--fg); }
  nav button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  nav button[aria-current="page"] { background: var(--panel-2); color: var(--fg); font-weight: 550; }
  nav button .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--faint); }
  nav button[aria-current="page"] .dot { background: var(--accent); }
  .sidebar-foot { margin-top: auto; display: grid; gap: 8px; justify-items: start;
                  font-size: 12px; color: var(--muted); }
  .pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px;
    border: 1px solid var(--line); border-radius: 999px; font-size: 12px; color: var(--muted);
  }
  .pill.live { color: var(--accent); border-color: #2c4a37; }

  /* ------------------------------------------------------------------ buttons */
  .btn {
    all: unset; cursor: pointer; padding: 5px 10px; border-radius: 6px;
    border: 1px solid var(--line); color: var(--fg); font-size: 12.5px;
    background: var(--panel-2); white-space: nowrap;
  }
  .btn:hover { border-color: #3a434c; }
  .btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .btn:disabled { opacity: 0.5; cursor: default; }
  .btn.primary { border-color: #2c4a37; color: var(--accent); }
  .btn.danger { color: var(--danger); }

  /* ------------------------------------------------------------------- main */
  main { padding: 24px 28px 40px; overflow-y: auto; }
  section[hidden] { display: none; }
  h1 { font-size: 20px; font-weight: 650; margin: 0 0 4px; letter-spacing: -0.015em; text-wrap: balance; }
  .lede { color: var(--muted); margin: 0 0 16px; text-wrap: pretty; }
  .notice { min-height: 18px; font-size: 12.5px; color: var(--muted); margin: 0 0 12px; }
  .notice.error { color: var(--danger); }

  .card {
    background: var(--panel); border: 1px solid var(--line);
    border-radius: var(--radius); padding: 18px 20px; margin-bottom: 16px;
  }
  .card h2 { font-size: 13px; font-weight: 600; color: var(--muted); margin: 0 0 12px;
             text-transform: uppercase; letter-spacing: 0.04em; }
  .card h3 { font-size: 12px; font-weight: 600; color: var(--muted); margin: 18px 0 8px;
             text-transform: uppercase; letter-spacing: 0.04em; }
  .now-line { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
  .now-channel { font-size: 19px; font-weight: 650; letter-spacing: -0.02em; }
  .now-campaign { color: var(--muted); }
  .clock { font-size: 26px; font-variant-numeric: tabular-nums; color: var(--accent);
           font-weight: 600; letter-spacing: -0.02em; }
  .muted { color: var(--muted); }
  .faint { color: var(--faint); }

  table { width: 100%; border-collapse: collapse; }
  th {
    text-align: left; font-size: 11px; font-weight: 600; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--faint); padding: 0 0 8px; border-bottom: 1px solid var(--line);
  }
  td { padding: 9px 0; border-bottom: 1px solid var(--line); vertical-align: middle; }
  tr:last-child td { border-bottom: 0; }
  td.actions { text-align: right; }
  .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .truncate { max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .meter { display: flex; align-items: center; gap: 10px; min-width: 130px; }
  .meter-track { flex: 1; height: 6px; border-radius: 999px; background: #23282e; overflow: hidden; }
  .meter-fill { height: 100%; background: var(--accent); }
  .meter-fill.done { background: #3c6b4d; }

  .chip { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 550; }
  .chip.ok { color: var(--accent); background: #16281d; }
  .chip.ready { color: var(--warn); background: #2a2415; }
  .chip.watch { color: var(--muted); background: var(--panel-2); }
  .chip.watch button { all: unset; cursor: pointer; margin-left: 6px; color: var(--muted); }
  .chip.watch button:hover { color: var(--danger); }

  .empty { padding: 20px 0; text-align: center; color: var(--muted); text-wrap: pretty; }
  .empty code { color: var(--fg); background: var(--panel-2); padding: 2px 6px; border-radius: 5px; }

  .rows { list-style: none; margin: 0; padding: 0; font-size: 13px; }
  .rows li { display: grid; grid-template-columns: 82px 150px 1fr; gap: 12px; padding: 7px 0;
             border-bottom: 1px solid var(--line); }
  .rows li:last-child { border-bottom: 0; }
  .rows .kind { color: var(--accent); font-size: 12.5px; }
  .rows .detail { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .account-row { display: flex; justify-content: space-between; align-items: center; gap: 16px;
                 padding: 12px 0; border-bottom: 1px solid var(--line); }
  .account-row:last-child { border-bottom: 0; }
  .account-name { font-weight: 600; }
  .account-actions { display: flex; gap: 8px; align-items: center; }
  .auth-status { padding: 10px 12px; border-radius: 6px; margin-bottom: 14px; font-size: 13px; }
  .auth-status.waiting { background: #2a2415; color: var(--warn); }
  .auth-status.saved { background: #16281d; color: var(--accent); }
  .auth-status.error { background: #2a1618; color: var(--danger); }

  /* ------------------------------------------------------ per-platform mine */
  .platform-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: start; }
  .platform-card { margin-bottom: 0; }
  .platform-board { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap;
                    padding-bottom: 12px; margin-bottom: 12px; border-bottom: 1px solid var(--line); }
  .board-platform { font-size: 17px; font-weight: 650; letter-spacing: -0.015em; }
  .board-user { color: var(--muted); }
  .board-time { margin-left: auto; font-variant-numeric: tabular-nums; color: var(--muted); }
  .board-time.live { color: var(--accent); font-weight: 600; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; min-height: 24px; }
  .search-row { display: flex; gap: 8px; margin: 12px 0; }
  .search {
    flex: 1; min-width: 0; background: var(--panel-2); color: var(--fg);
    border: 1px solid var(--line); border-radius: 6px; padding: 7px 10px; font: inherit;
  }
  .search:focus-visible { outline: 2px solid var(--accent); outline-offset: -1px; }
  .search::placeholder { color: var(--faint); }
  .browse-count { color: var(--faint); font-size: 12px; margin: 0 0 8px; }

  .settings-row { display: flex; justify-content: space-between; gap: 16px; padding: 10px 0;
                  border-bottom: 1px solid var(--line); }
  .settings-row:last-child { border-bottom: 0; }
  .settings-row dt { color: var(--muted); }
  .settings-row dd { margin: 0; text-align: right; }
  .wl { display: flex; flex-wrap: wrap; gap: 8px; }
  .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 24px; margin-bottom: 14px; }
  .form-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .form-row label { color: var(--muted); }
  .form-row input[type="number"], .form-row select {
    width: 110px; background: var(--panel-2); color: var(--fg); border: 1px solid var(--line);
    border-radius: 6px; padding: 5px 8px; font: inherit;
  }
  .form-row input[type="checkbox"] { width: 16px; height: 16px; accent-color: var(--accent); }
  .form-row select { width: 130px; }

  @media (max-width: 1080px) { .platform-grid { grid-template-columns: 1fr; } }
  @media (max-width: 820px) {
    .shell { grid-template-columns: 1fr; }
    .sidebar { position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--line); }
    .sidebar-foot { margin-top: 12px; }
    main { padding: 18px 16px 28px; }
    .form-grid { grid-template-columns: 1fr; }
  }
</style>
</head>
<body>
<div class="shell">
  <aside class="sidebar">
    <div class="brand">Drop<span>Deck</span></div>
    <div class="who" id="who">loading…</div>
    <nav aria-label="Sections">
      <button type="button" data-go="mine" aria-current="page"><span class="dot"></span>Mine</button>
      <button type="button" data-go="inventory"><span class="dot"></span>Inventory</button>
      <button type="button" data-go="accounts"><span class="dot"></span>Accounts</button>
      <button type="button" data-go="log"><span class="dot"></span>Log</button>
      <button type="button" data-go="settings"><span class="dot"></span>Settings</button>
    </nav>
    <div class="sidebar-foot">
      <span class="pill" id="pill-twitch">twitch · idle</span>
      <span class="pill" id="pill-kick">kick · idle</span>
      <span id="engine">engine —</span>
      <button type="button" class="btn" data-act="refresh" data-act-label="Refresh">Refresh</button>
      <button type="button" class="btn danger" data-act="quit" data-act-label="Stopping">Quit DropDeck</button>
    </div>
  </aside>

  <main>
    <div class="notice" id="notice" role="status" aria-live="polite"></div>

    <section id="section-mine">
      <h1>Mining</h1>
      <p class="lede">Each platform is watched separately, with its own live clock. Pick campaigns below to start mining them.</p>
      <div class="platform-grid">
        <div class="card platform-card" id="mine-twitch">
          <div class="platform-board" id="board-twitch"></div>
          <div class="now" id="now-twitch"></div>
          <h3>Watched campaigns</h3>
          <div class="chips" id="watched-twitch"></div>
          <div class="search-row">
            <input class="search" id="search-twitch" placeholder="Search Twitch games or campaigns…" autocomplete="off" aria-label="Search Twitch campaigns">
            <button type="button" class="btn" data-browse="twitch">Browse all</button>
          </div>
          <div id="campaigns-twitch" hidden></div>
          <h3>Watched rewards</h3>
          <div id="rewards-twitch"></div>
        </div>
        <div class="card platform-card" id="mine-kick">
          <div class="platform-board" id="board-kick"></div>
          <div class="now" id="now-kick"></div>
          <h3>Watched campaigns</h3>
          <div class="chips" id="watched-kick"></div>
          <div class="search-row">
            <input class="search" id="search-kick" placeholder="Search Kick games or campaigns…" autocomplete="off" aria-label="Search Kick campaigns">
            <button type="button" class="btn" data-browse="kick">Browse all</button>
          </div>
          <div id="campaigns-kick" hidden></div>
          <h3>Watched rewards</h3>
          <div id="rewards-kick"></div>
        </div>
      </div>
    </section>

    <section id="section-inventory" hidden>
      <h1>Inventory</h1>
      <p class="lede">Every reward per platform. Ready ones can be claimed here.</p>
      <div class="platform-grid">
        <div class="card"><h2>Twitch</h2><div id="inventory-twitch"></div></div>
        <div class="card"><h2>Kick</h2><div id="inventory-kick"></div></div>
      </div>
    </section>

    <section id="section-accounts" hidden>
      <h1>Accounts</h1>
      <p class="lede">Sign in to Twitch and Kick so DropDeck can mine their drops. Sign-in opens a normal Chrome window; finish there and leave it open until the session is saved.</p>
      <div class="card">
        <div id="auth-status" class="auth-status" hidden></div>
        <div id="accounts-list"></div>
      </div>
    </section>

    <section id="section-log" hidden>
      <h1>Log</h1>
      <p class="lede">What the miners decided and why, newest first.</p>
      <div class="card"><div id="log"></div></div>
    </section>

    <section id="section-settings" hidden>
      <h1>Settings</h1>
      <p class="lede">Your watchlist and what DropDeck is running with.</p>
      <div class="card">
        <h2>Watchlist</h2>
        <div class="wl" id="watchlist"></div>
      </div>
      <div class="card">
        <h2>Mining</h2>
        <form id="settings-form" onsubmit="return false">
        <div class="form-grid">
          <div class="form-row"><label for="set-engine">Engine</label>
            <select id="set-engine" data-setting="engine">
              <option value="auto">auto</option>
              <option value="browser">browser</option>
            </select></div>
          <div class="form-row"><label for="set-health_tick_s">Miner tick (s)</label>
            <input type="number" id="set-health_tick_s" data-setting="miner.health_tick_s" min="5" max="600"></div>
          <div class="form-row"><label for="set-progress_verify_s">Refresh interval (s)</label>
            <input type="number" id="set-progress_verify_s" data-setting="miner.progress_verify_s" min="30" max="3600"></div>
          <div class="form-row"><label for="set-stall_minutes">Stall minutes</label>
            <input type="number" id="set-stall_minutes" data-setting="miner.stall_minutes" min="1" max="120"></div>
          <div class="form-row"><label for="set-warmup_s">Warm-up (s)</label>
            <input type="number" id="set-warmup_s" data-setting="miner.warmup_s" min="0" max="600"></div>
          <div class="form-row"><label for="set-restart_attempts">Restart attempts</label>
            <input type="number" id="set-restart_attempts" data-setting="miner.restart_attempts" min="0" max="5"></div>
          <div class="form-row"><label for="set-challenge_backoff_s">Bot-check backoff (s)</label>
            <input type="number" id="set-challenge_backoff_s" data-setting="miner.challenge_backoff_s" min="10" max="3600"></div>
          <div class="form-row"><label for="set-unhealthy_ticks">Unhealthy ticks before action</label>
            <input type="number" id="set-unhealthy_ticks" data-setting="miner.unhealthy_ticks" min="1" max="10"></div>
          <div class="form-row"><label for="set-twitch-enabled">Twitch enabled</label>
            <input type="checkbox" id="set-twitch-enabled" data-setting="accounts.twitch.enabled"></div>
          <div class="form-row"><label for="set-kick-enabled">Kick enabled</label>
            <input type="checkbox" id="set-kick-enabled" data-setting="accounts.kick.enabled"></div>
        </div>
        <button type="button" class="btn primary" data-act="save-settings" data-act-label="Saving">Save settings</button>
        </form>
      </div>
      <div class="card">
        <h2>Runtime</h2>
        <dl id="settings-rows" style="margin:0"></dl>
      </div>
    </section>
  </main>
</div>

<script>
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
  const status = watching ? `${miner.elapsed_text} this channel · ${miner.channel}` : "idle";
  setHtml("board-" + platform,
    `<span class="board-platform">${LABELS[platform]}</span>` +
    `<span class="board-user">${fmt(who)}</span>` +
    `<span class="board-time${watching ? " live" : ""}">${fmt(status)}</span>`);
}

function renderWatchedChips(platform, campaigns) {
  const watched = campaigns.filter((c) => c.platform === platform && c.watched);
  const holder = $("watched-" + platform);
  if (!watched.length) {
    setHtml(holder, `<span class="faint">Nothing watched on ${LABELS[platform]} yet — search or browse to add one.</span>`);
    return;
  }
  setHtml(holder, watched.map((c) => `<span class="chip watch">${fmt(c.name)}${
    c.game ? ` <span class="faint">· ${fmt(c.game)}</span>` : ""}
    <button type="button" aria-label="Unwatch ${fmt(c.name)}" data-act="unwatch"
            data-name="${fmt(c.name)}" data-act-label="Unwatching">×</button></span>`).join(""));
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
    const button = c.watched
      ? `<button type="button" class="btn danger" data-act="unwatch" data-name="${fmt(c.name)}"
           data-act-label="Unwatching">Unwatch</button>`
      : `<button type="button" class="btn primary" data-act="watch" data-name="${fmt(c.name)}"
           data-act-label="Watching">Watch</button>`;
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
        : r.ready ? '<span class="chip ready">ready</span>' : "";
      rows.push(`<tr>
        <td><div>${fmt(c.name)}</div><div class="faint truncate">${fmt(r.name)}</div></td>
        <td>${meter(r.pct, r.claimed)}</td>
        <td>${chip}</td>
        <td class="num">${fmt(r.left_text)}</td>
      </tr>`);
    }
  }
  setHtml("rewards-" + platform, `<table>
    <thead><tr><th>Campaign / reward</th><th>Progress</th><th>Status</th><th>Left</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>`);
}

function renderInventory(platform, campaigns) {
  const holder = $("inventory-" + platform);
  const all = campaigns.filter((c) => c.platform === platform)
    .flatMap((c) => c.rewards.map((r) => ({...r, campaign: c.name, watched: c.watched})))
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
    const action = (r.ready && !r.claimed)
      ? `<button type="button" class="btn primary" data-act="claim"
           data-campaign="${fmt(r.campaign)}" data-reward="${fmt(r.id)}"
           data-act-label="Claiming">Claim</button>`
      : "";
    return `<tr>
      <td><div>${fmt(r.name)}</div><div class="faint truncate">${fmt(r.campaign)}</div></td>
      <td>${meter(r.pct, r.claimed)}</td>
      <td>${status}</td>
      <td class="num">${fmt(r.left_text)}</td>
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
  $("watchlist").innerHTML = state.watchlist.length
    ? state.watchlist.map((w) => `<span class="chip watch">${fmt(w)}
        <button type="button" aria-label="Remove ${fmt(w)} from the watchlist"
                data-act="unwatch" data-name="${fmt(w)}" data-act-label="Unwatching">×</button></span>`).join("")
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
  if (button.dataset.act === "quit") {
    if (!confirm("Stop DropDeck completely?\n\nThis closes both browsers, ends any "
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
</script>
</body>
</html>
"""
