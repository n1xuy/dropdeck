"""The whole frontend: one HTML document, inline CSS and vanilla JS. No build step."""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DropDeck</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; padding: 12px 16px; background: #101214; color: #d7dce2;
         font: 14px/1.45 ui-monospace, SFMono-Regular, Consolas, monospace; }
  h1 { font-size: 15px; margin: 0 0 8px; color: #8fd6a4; font-weight: 600; }
  #accounts { color: #9fb0c0; margin-bottom: 2px; }
  #watch { margin-bottom: 12px; }
  #watch .state { font-weight: 600; }
  #watch .live { color: #6fd3ff; font-weight: 600; }
  #watch .dim { color: #7d8894; }
  table { border-collapse: collapse; width: 100%; margin-bottom: 14px; }
  th, td { text-align: left; padding: 3px 10px 3px 0; white-space: nowrap; }
  th { color: #7d8894; font-weight: 600; border-bottom: 1px solid #23282d; }
  tr.done td { color: #6d7a86; }
  td.claimed { color: #8fd6a4; }
  td.ready { color: #ffd479; font-weight: 600; }
  #log { background: #0b0d0f; border: 1px solid #23282d; border-radius: 4px;
         padding: 8px 10px; height: 220px; overflow-y: auto; white-space: pre-wrap;
         margin: 0 0 10px; color: #a9b6c3; }
  #prompt { width: 100%; box-sizing: border-box; background: #14181c; color: #e7edf3;
            border: 1px solid #2c333a; border-radius: 4px; padding: 10px 12px;
            font: inherit; font-size: 15px; }
  #prompt:focus { outline: none; border-color: #4b8f63; box-shadow: 0 0 0 2px #1e2a22; }
  .hint { color: #6d7a86; margin-top: 6px; font-size: 12px; }
</style>
</head>
<body>
<h1>DropDeck</h1>
<div id="accounts">loading…</div>
<div id="watch"></div>
<table>
  <thead><tr>
    <th>platform</th><th>campaign</th><th>reward</th><th>progress</th>
    <th>claimed</th><th>left</th>
  </tr></thead>
  <tbody id="campaigns"></tbody>
</table>
<pre id="log"></pre>
<input id="prompt" placeholder="command — try: help" autocomplete="off" autofocus>
<div class="hint">help · games · plan · log · channels &lt;q&gt; · why &lt;q&gt; · watch &lt;name&gt; · unwatch · accounts · refresh</div>
<script>
const el = (id) => document.getElementById(id);
let seen = new Set();

function esc(value) {
  return String(value).replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
}

function renderAccounts(accounts) {
  el("accounts").textContent = accounts.map((a) => {
    const name = a.signed_in ? a.username : "not signed in";
    return `${a.platform} = ${name}${a.enabled ? "" : " (disabled)"}`;
  }).join("   ");
}

function renderWatch(m) {
  if (m.state === "Watching") {
    el("watch").innerHTML =
      `<span class="state">watching</span> ${esc(m.channel)} &nbsp; ${esc(m.campaign)}` +
      ` &nbsp; <span class="live">${esc(m.elapsed_text)} this channel</span>` +
      ` &nbsp; <span class="dim">${m.minutes_mined}m total</span>`;
  } else {
    el("watch").innerHTML = `<span class="state">${esc(m.state.toLowerCase())}</span>` +
      ` - ${esc(m.detail || "waiting for a campaign that needs minutes")}`;
  }
}

function renderCampaigns(campaigns) {
  const rows = [];
  for (const c of campaigns) {
    for (const r of c.rewards) {
      const claimed = r.claimed ? '<td class="claimed">claimed</td>'
        : r.ready ? '<td class="ready">READY</td>' : "<td></td>";
      rows.push(`<tr class="${r.claimed ? "done" : ""}">` +
        `<td>${esc(c.platform)}${c.watched ? " *" : ""}</td>` +
        `<td>${esc(c.name)}</td><td>${esc(r.name)}</td>` +
        `<td>${r.pct}%</td>${claimed}<td>${esc(r.left_text)}</td></tr>`);
    }
    if (!c.rewards.length) {
      rows.push(`<tr><td>${esc(c.platform)}${c.watched ? " *" : ""}</td>` +
        `<td>${esc(c.name)}</td><td>-</td><td>-</td><td></td><td>-</td></tr>`);
    }
  }
  el("campaigns").innerHTML = rows.join("");
}

function appendLog(text) {
  if (!text) return;
  const log = el("log");
  log.textContent += (log.textContent ? "\\n" : "") + text;
  log.scrollTop = log.scrollHeight;
}

async function poll() {
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    const {state} = await response.json();
    renderAccounts(state.accounts);
    renderWatch(state.miner);
    renderCampaigns(state.campaigns);
    for (const d of [...state.decisions].reverse()) {
      const key = d.ts + d.kind + d.detail;
      if (!seen.has(key)) { seen.add(key); appendLog(`${d.ts}  ${d.kind}  ${d.detail}`); }
    }
  } catch (err) {
    el("accounts").textContent = "dashboard disconnected";
  }
}

async function send(line) {
  if (!line.trim()) return;
  appendLog("> " + line);
  try {
    const response = await fetch("/api/command", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({line}),
    });
    const body = await response.json();
    appendLog(body.output || "");
  } catch (err) {
    appendLog("command failed: " + err);
  }
}

el("prompt").addEventListener("keydown", (event) => {
  if (event.key !== "Enter") return;
  const input = el("prompt");
  const line = input.value;
  input.value = "";
  send(line);
});

poll();
setInterval(poll, 1000);
</script>
</body>
</html>
"""
