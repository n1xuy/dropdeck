"""The whole frontend: one HTML document, inline CSS and vanilla JS. No build step.

Click-driven: buttons post to /api/action (watch / unwatch / refresh / claim); there is no
command prompt. The page polls /api/state every second and the service rebuilds the snapshot
every second, so the watch clock advances in seconds.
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
    --z-base: 1; --z-sticky: 10; --radius: 8px; --pad: 16px;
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
  .now-line { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; }
  .now-channel { font-size: 22px; font-weight: 650; letter-spacing: -0.02em; }
  .now-campaign { color: var(--muted); }
  .clock { font-size: 30px; font-variant-numeric: tabular-nums; color: var(--accent);
           font-weight: 600; letter-spacing: -0.02em; }
  .muted { color: var(--muted); }
  .faint { color: var(--faint); }

  table { width: 100%; border-collapse: collapse; }
  th {
    text-align: left; font-size: 11px; font-weight: 600; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--faint); padding: 0 0 8px; border-bottom: 1px solid var(--line);
  }
  td { padding: 10px 0; border-bottom: 1px solid var(--line); vertical-align: middle; }
  tr:last-child td { border-bottom: 0; }
  td.actions { text-align: right; }
  .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .truncate { max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .meter { display: flex; align-items: center; gap: 10px; min-width: 150px; }
  .meter-track { flex: 1; height: 6px; border-radius: 999px; background: #23282e; overflow: hidden; }
  .meter-fill { height: 100%; background: var(--accent); }
  .meter-fill.done { background: #3c6b4d; }

  .chip { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 550; }
  .chip.ok { color: var(--accent); background: #16281d; }
  .chip.ready { color: var(--warn); background: #2a2415; }
  .chip.watch { color: var(--muted); background: var(--panel-2); }
  .chip.watch button { all: unset; cursor: pointer; margin-left: 6px; color: var(--muted); }
  .chip.watch button:hover { color: var(--danger); }

  .empty { padding: 24px 0; text-align: center; color: var(--muted); text-wrap: pretty; }
  .empty code { color: var(--fg); background: var(--panel-2); padding: 2px 6px; border-radius: 5px; }

  .rows { list-style: none; margin: 0; padding: 0; font-size: 13px; }
  .rows li { display: grid; grid-template-columns: 82px 150px 1fr; gap: 12px; padding: 7px 0;
             border-bottom: 1px solid var(--line); }
  .rows li:last-child { border-bottom: 0; }
  .rows .kind { color: var(--accent); font-size: 12.5px; }
  .rows .detail { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .settings-row { display: flex; justify-content: space-between; gap: 16px; padding: 10px 0;
                  border-bottom: 1px solid var(--line); }
  .settings-row:last-child { border-bottom: 0; }
  .settings-row dt { color: var(--muted); }
  .settings-row dd { margin: 0; text-align: right; }
  .wl { display: flex; flex-wrap: wrap; gap: 8px; }

  @media (max-width: 820px) {
    .shell { grid-template-columns: 1fr; }
    .sidebar { position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--line); }
    .sidebar-foot { margin-top: 12px; }
    main { padding: 18px 16px 28px; }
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
      <button type="button" data-go="log"><span class="dot"></span>Log</button>
      <button type="button" data-go="settings"><span class="dot"></span>Settings</button>
    </nav>
    <div class="sidebar-foot">
      <span class="pill" id="state-pill">starting</span>
      <span id="engine">engine —</span>
      <button type="button" class="btn" data-act="refresh" data-act-label="Refresh">Refresh</button>
    </div>
  </aside>

  <main>
    <div class="notice" id="notice" role="status" aria-live="polite"></div>

    <section id="section-mine">
      <h1>Mining</h1>
      <p class="lede">What DropDeck is watching right now, and how far each reward has come.</p>

      <div class="card">
        <h2>Now</h2>
        <div id="now"></div>
      </div>

      <div class="card">
        <h2>Campaigns</h2>
        <div id="campaigns-all"></div>
      </div>

      <div class="card">
        <h2>Watched rewards</h2>
        <div id="mine-table"></div>
      </div>
    </section>

    <section id="section-inventory" hidden>
      <h1>Inventory</h1>
      <p class="lede">Every reward in every campaign. Ready ones can be claimed here.</p>
      <div class="card"><div id="inventory"></div></div>
    </section>

    <section id="section-log" hidden>
      <h1>Log</h1>
      <p class="lede">What the miner decided and why, newest first.</p>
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
        <h2>Runtime</h2>
        <dl id="settings-rows" style="margin:0"></dl>
      </div>
    </section>
  </main>
</div>

<script>
const $ = (id) => document.getElementById(id);
const fmt = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

/* ------------------------------------------------------------- navigation */
function show(section) {
  const known = ["mine", "inventory", "log", "settings"];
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
  $("who").innerHTML = accounts.map((a) => a.signed_in
    ? `<b>${fmt(a.platform)}</b> ${fmt(a.username)}`
    : `<span class="faint">${fmt(a.platform)} not signed in</span>`).join("<br>");
}

function renderNow(miner) {
  if (miner.state === "Watching") {
    $("now").innerHTML = `<div class="now-line">
      <span class="now-channel">${fmt(miner.channel)}</span>
      <span class="now-campaign">${fmt(miner.campaign)}</span>
      <span class="clock">${fmt(miner.elapsed_text)}</span>
      <span class="muted">this channel · ${fmt(miner.total_text)} total</span>
    </div>`;
  } else {
    const detail = miner.detail || "waiting for a campaign that needs minutes";
    $("now").innerHTML = `<div class="now-line">
      <span class="now-channel" style="font-size:17px">${fmt(miner.state.toLowerCase())}</span>
      <span class="muted">${fmt(detail)}</span>
    </div>`;
  }
}

function renderCampaignList(campaigns) {
  if (!campaigns.length) {
    $("campaigns-all").innerHTML = `<div class="empty">No campaigns discovered yet.<br>
      Use the Refresh button, or run <code>drops refresh</code>.</div>`;
    return;
  }
  const rows = campaigns.map((c) => {
    const button = c.watched
      ? `<button type="button" class="btn danger" data-act="unwatch" data-name="${fmt(c.name)}"
           data-act-label="Unwatching">Unwatch</button>`
      : `<button type="button" class="btn primary" data-act="watch" data-name="${fmt(c.name)}"
           data-act-label="Watching">Watch</button>`;
    return `<tr>
      <td><div>${fmt(c.name)}</div>
          <div class="faint truncate">${fmt(c.game || "—")}</div></td>
      <td class="num faint">${c.rewards.length} ${c.rewards.length === 1 ? "reward" : "rewards"}</td>
      <td class="actions">${button}</td>
    </tr>`;
  }).join("");
  $("campaigns-all").innerHTML = `<table>
    <thead><tr><th>Campaign / game</th><th>Rewards</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function renderMineTable(campaigns) {
  const watched = campaigns.filter((c) => c.watched);
  if (!watched.length) {
    $("mine-table").innerHTML = `<div class="empty">Nothing is being mined.<br>
      Pick a campaign above and click <b>Watch</b>.</div>`;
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
  $("mine-table").innerHTML = `<table>
    <thead><tr><th>Campaign / reward</th><th>Progress</th><th>Status</th><th>Left</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>`;
}

function renderInventory(campaigns) {
  const all = campaigns.flatMap((c) => c.rewards.map((r) => ({...r, campaign: c.name})));
  if (!all.length) {
    $("inventory").innerHTML = `<div class="empty">No rewards discovered yet.<br>
      Click Refresh to pull the current campaigns.</div>`;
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
  $("inventory").innerHTML =
    `<p class="muted" style="margin:0 0 14px">${all.length} rewards · ${claimed} claimed · ${ready.length} ready</p>
     <table><thead><tr><th>Reward</th><th>Progress</th><th>Status</th><th>Left</th><th></th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>`;
}

function renderLog(decisions) {
  if (!decisions.length) {
    $("log").innerHTML = `<div class="empty">Nothing yet.<br>
      Decisions appear as the miner selects channels and checks progress.</div>`;
    return;
  }
  $("log").innerHTML = `<ul class="rows">${decisions.map((d) => `<li>
      <span class="num faint">${fmt(d.ts)}</span>
      <span class="kind">${fmt(d.kind)}</span>
      <span class="detail">${fmt(d.detail)}</span></li>`).join("")}</ul>`;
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
  $("settings-rows").innerHTML = `
    <div class="settings-row"><dt>Engine</dt><dd>${fmt(state.engine)}</dd></div>
    ${accounts}
    <div class="settings-row"><dt>Miner</dt><dd>${fmt(state.miner.state)}</dd></div>`;
}

function renderPill(miner) {
  const pill = $("state-pill");
  const watching = miner.state === "Watching";
  pill.textContent = watching ? `watching · ${miner.channel}` : miner.state.toLowerCase();
  pill.className = "pill" + (watching ? " live" : "");
}

function render(state) {
  renderWho(state.accounts);
  renderNow(state.miner);
  renderPill(state.miner);
  $("engine").textContent = `engine ${state.engine}`;
  renderCampaignList(state.campaigns);
  renderMineTable(state.campaigns);
  renderInventory(state.campaigns);
  renderLog(state.decisions);
  renderSettings(state);
}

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
  const payload = {action: button.dataset.act};
  if (button.dataset.name) payload.name = button.dataset.name;
  if (button.dataset.campaign) payload.campaign = button.dataset.campaign;
  if (button.dataset.reward) payload.reward_id = button.dataset.reward;
  act(payload, button);
});

/* ------------------------------------------------------------------ poll */
async function poll() {
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    const {state} = await response.json();
    render(state);
  } catch (err) {
    $("state-pill").textContent = "disconnected";
    $("state-pill").className = "pill";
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
