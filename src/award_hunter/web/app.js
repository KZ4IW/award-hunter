"use strict";
// award-hunter browser UI: polls /api/status, renders panels, posts edits as JSON.
const $ = (sel, root = document) => root.querySelector(sel);
const $all = (sel, root = document) => Array.from(root.querySelectorAll(sel));
let token = "";
try { token = localStorage.getItem("ah-token") || ""; } catch (e) { /* storage blocked */ }
let colors = null;
const panels = {};

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

async function api(path, body) {
  const opts = { headers: {} };
  if (token) opts.headers.Authorization = "Bearer " + token;
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts);
  if (r.status === 401) {
    token = prompt("award-hunter access token (from web.token_file):") || "";
    try { localStorage.setItem("ah-token", token); } catch (e) { /* ignore */ }
    throw new Error("token required");
  }
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

function age(sec) {
  if (sec < 60) return Math.round(sec) + "s";
  return Math.round(sec / 60) + "m";
}

function callChip(call, lotw, kind) {
  const s = el("span", call, "call");
  if (colors) {
    let k = lotw ? "lotw" : "other";
    if (kind && colors[kind + "_bg"]) k = lotw || !colors[kind + "_other_bg"] ? kind : kind + "_other";
    s.style.background = colors[k + "_bg"];
    s.style.color = colors[k + "_fg"];
  }
  return s;
}

function swatchPair(kind, text) {   // dark = recent LoTW user, light = not
  const f = document.createDocumentFragment();
  f.append(swatch(kind, text + ", LoTW user"));
  if (colors && colors[kind + "_other_bg"]) f.append(" ", swatch(kind + "_other", "not LoTW"));
  return f;
}

function swatch(kind, text) {
  const s = el("span", text, "call swatch");
  if (colors && colors[kind + "_bg"]) { s.style.background = colors[kind + "_bg"]; s.style.color = colors[kind + "_fg"]; }
  return s;
}

function renderHeard(rows) {
  const tb = $("#heard tbody");
  tb.replaceChildren();
  const now = Date.now() / 1000;
  for (const r of rows) {
    const tr = el("tr");
    const c = el("td"); c.append(callChip(r.call, r.lotw, r.color)); tr.append(c);
    tr.append(el("td", r.label + " — " + r.reason));
    tr.append(el("td", r.lotw ? "yes" : "no"));
    tr.append(el("td", r.band || "?"));
    tr.append(el("td", (r.snr > 0 ? "+" : "") + r.snr));
    tr.append(el("td", r.message, "msg"));
    tr.append(el("td", age(now - r.last)));
    tb.append(tr);
  }
  $("#heard-empty").hidden = rows.length > 0;
}

function renderBands(s) {
  const tb = $("#bands tbody");
  tb.replaceChildren();
  const b = s.bands;
  const meta = $("#bands-meta");
  if (!b) {
    meta.textContent = "";
    $("#bands-empty").textContent = s.bandtip_error ? "PSK Reporter: " + s.bandtip_error
      : "Waiting for the first PSK Reporter query (runs while WSJT-X is decoding, at most every 5 min).";
    return;
  }
  meta.textContent = `(${b.grid}, ${b.reports} reports, ${age(Date.now() / 1000 - b.time)} ago` +
    (s.bandtip_next ? `, next in ${age(s.bandtip_next)})` : ")");
  const entries = Object.entries(b.bands);
  $("#bands-empty").textContent = entries.length ? "" : "No needed stations reported in your grid in the last 15 min.";
  for (const [band, v] of entries) {
    const tr = el("tr");
    const bt = el("td", band + (band === s.wsjtx.band ? " ◀ you" : ""));
    if (band === s.wsjtx.band) bt.className = "youband";
    tr.append(bt, el("td", String(v.score)));
    const td = el("td", null, "chips");
    for (const x of v.stations.slice(0, 12)) {
      const w = el("span");
      w.append(callChip(x.call, x.lotw), document.createTextNode(` ${x.label} ${x.snr > 0 ? "+" : ""}${x.snr}`));
      w.title = "heard by " + x.rx.join(", ");
      td.append(w);
    }
    tr.append(td);
    tb.append(tr);
  }
}

function msg(p, text, ok) {
  const m = $(".msg", p);
  m.textContent = text;
  m.className = "msg " + (ok ? "ok" : "err");
}

async function act(key, name, body, p) {
  try {
    const r = await api(`/api/awards/${key}/${name}`, body);
    if (r.message) msg(p, r.message, true);
    refresh();
    return r;
  } catch (e) { msg(p, e.message, false); throw e; }
}

function buildWatch(key, p) {
  const f = el("form", null, "inline");
  f.autocomplete = "off";
  const inp = el("input");
  inp.placeholder = "W1ABC K2XYZ";
  inp.spellcheck = false;
  inp.setAttribute("aria-label", "Callsigns to watch");
  const b = el("button", "Add"); b.type = "submit";
  f.append(inp, b);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    act(key, "add", { calls: inp.value }, p).then(() => { inp.value = ""; }, () => {});
  });
  const list = el("div", null, "watchlist");
  $(".summary", p).after(f, list);
}

const cap = (w) => w.charAt(0).toUpperCase() + w.slice(1);

function buildSlots(key, p, a) {
  const box = el("div", null, "dxccbox");
  const modes = el("div", null, "seg");
  modes.setAttribute("role", "group");
  modes.setAttribute("aria-label", a.title + " highlight mode");
  const opts = a.per_band_only ? [["both", "On"], ["off", "Off"]]
    : [["both", cap(a.units) + " + band slots"], ["entity", "New " + a.units + " only"], ["off", "Off"]];
  for (const [m, label] of opts) {
    const b = el("button", label); b.type = "button"; b.dataset.mode = m;
    b.addEventListener("click", () => act(key, "mode", { mode: m }, p).catch(() => {}));
    modes.append(b);
  }
  const legend = el("p", null, "legend");
  const tbl = el("table", null, "dxbands");
  box.append(modes, legend, tbl);
  $(".summary", p).after(box);
}

function buildAward(key, a) {
  const p = $("#award-tpl").content.firstElementChild.cloneNode(true);
  $("#awards").append(p);
  if (a.kind === "watch") buildWatch(key, p);
  if (a.kind === "alerts") $(".summary", p).after(el("div", null, "watchlist"));
  if (a.kind === "slots") buildSlots(key, p, a);
  if (a.kind !== "states") {
    for (const sel of [".states", ".hint", ".credits", ".schedule", ".w1aw"]) $(sel, p).remove();
  } else {
    $(".do-credits", p).addEventListener("click", () =>
      act(key, "credits", { text: $("textarea", p).value }, p).catch(() => {}));
    if (a.upcoming === undefined) $(".schedule", p).remove();
    else $(".pdf", p).addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      const rd = new FileReader();
      rd.onload = () => act(key, "schedule_pdf", { data: rd.result.split(",")[1] }, p).catch(() => {});
      rd.readAsDataURL(f);
    });
  }
  const btn = $(".collapse", p);
  const setCollapsed = (on) => {
    p.classList.toggle("collapsed", on);
    btn.setAttribute("aria-expanded", String(!on));
    btn.title = on ? "Show" : "Hide";
  };
  let saved = false;
  try { saved = localStorage.getItem("ah-collapsed-" + key) === "1"; } catch (e) { /* storage blocked */ }
  setCollapsed(saved);
  btn.addEventListener("click", () => {
    const on = !p.classList.contains("collapsed");
    setCollapsed(on);
    try { localStorage.setItem("ah-collapsed-" + key, on ? "1" : "0"); } catch (e) { /* ignore */ }
  });
  panels[key] = p;
  return p;
}

function renderAward(key, a) {
  const p = panels[key] || buildAward(key, a);
  $(".title .label", p).textContent = a.title;
  let summary = "";
  if (a.kind === "states") {
    summary = a.ended ? "Event ended." : `${a.needed_count} still needed.`;
    const box = $(".states", p);
    box.replaceChildren();
    for (const s of a.states) {
      const b = el("button", s.code);
      b.type = "button";
      b.title = s.name + (s.pending ? " — worked, awaiting credit: " + s.pending + " (click: have it)"
        : s.needed ? " — needed (click: worked, awaiting credit)" : " — have it (click: needed)");
      if (s.pending) b.className = "pending";
      else if (s.needed) b.className = "needed";
      b.addEventListener("click", () => act(key, "cycle", { state: s.code }, p).catch(() => {}));
      box.append(b);
    }
    const w = $(".w1aw", p);
    if (w) {
      w.replaceChildren();
      if (a.w1aw_now && a.w1aw_now.length) {
        w.append(el("span", "On the air this week for needed states: ", "muted"));
        for (const x of a.w1aw_now) {
          const s = el("span", null, "now");
          s.append(callChip(x.call, true), document.createTextNode(" " + x.states.join("/") + "  "));
          w.append(s);
        }
      } else if (a.w1aw_now) {
        w.append(el("span", "No W1AW/n station for a needed state this week.", "muted"));
      }
    }
    const up = $(".upcoming tbody", p);
    if (up) {
      $(".sched-info", p).textContent = `${a.schedule_rows} activations loaded. Import a newer ARRL schedule PDF:`;
      up.replaceChildren();
      for (const u of a.upcoming) {
        const tr = el("tr");
        tr.append(el("td", u.state), el("td", u.call), el("td", `${u.start} – ${u.end}${u.on_now ? " (on now)" : ""}`));
        up.append(tr);
      }
    }
  } else if (a.kind === "alerts") {
    summary = a.items.length ? `${a.items.length} calls from your push-alert list. Highlighted red, ahead of everything.`
      : "No alert calls found" + (a.file ? " in " + a.file : "") + ".";
    const list = $(".watchlist", p);
    const sig = a.items.join(" ") + "|" + (colors ? colors.alert_bg : "");
    if (list.dataset.sig !== sig) {
      list.dataset.sig = sig;
      list.replaceChildren(...a.items.map((c) => callChip(c, true, "alert")));
      if (a.items.length) list.append(el("span", " To change it, edit the file set under [awards.alerts] in the config.", "muted"));
    }
  } else if (a.kind === "watch") {
    summary = a.items.length ? `${a.items.length} watched. Always highlighted while you hear them.`
      : "Add callsigns you always want highlighted: friends, club members, rare stations.";
    if (a.shared_file) summary += " Shared with the ft8q watch command.";
    const list = $(".watchlist", p);
    const sig = a.items.join(" ") + "|" + (colors ? colors.watch_bg : "");
    if (list.dataset.sig !== sig) {     // redraw only on change, so a click on × isn't lost mid-poll
      list.dataset.sig = sig;
      list.replaceChildren();
      for (const c of a.items) {
        const w = el("span", null, "watchitem");
        const x = el("button", "×", "rm"); x.type = "button";
        x.title = "Stop watching " + c; x.setAttribute("aria-label", "Remove " + c);
        x.addEventListener("click", () => act(key, "remove", { call: c }, p).catch(() => {}));
        w.append(callChip(c, true, "watch"), x);
        list.append(w);
      }
    }
  } else if (a.kind === "slots") {
    const of = a.total ? ` of ${a.total}` : "";
    const where = a.applies_to ? ` (${a.applies_to[0]} and up, per band)` : "";
    summary = a.confirmed_count === null
      ? `${a.worked_count}${of} ${a.units} in your log${where}. Import LoTW confirmations to count confirmed ${a.units}` +
        (a.per_band_only ? "." : " and band slots.")
      : `${a.confirmed_count}${of} ${a.units} confirmed on LoTW${where}.`;
    for (const b of $all(".seg button", p)) b.classList.toggle("on", b.dataset.mode === a.mode);
    const lg = $(".legend", p);
    if (a.mode === "off") lg.replaceChildren(el("span", "No " + a.title + " highlights.", "muted"));
    else {
      lg.replaceChildren(swatchPair("new", a.per_band_only ? "new " + a.unit + " on this band" : "new " + a.unit));
      if (!a.per_band_only && a.mode === "both" && a.confirmed_count !== null) lg.append("  ", swatchPair("slot", "new band slot"));
    }
    const tbl = $(".dxbands", p);
    tbl.replaceChildren();
    if (a.bands.length) {
      const h = el("tr"), r = el("tr");
      h.append(el("th", "Band")); r.append(el("th", a.confirmed_count === null ? "Worked" : "Confirmed"));
      for (const b of a.bands) { h.append(el("th", b.band)); r.append(el("td", String(b.count))); }
      tbl.append(h, r);
    }
  } else {
    summary = (a.items && a.items.length ? "Watching: " + a.items.join(" ") + ". " : "") +
      `${a.worked_count} worked` + (a.total ? ` of ${a.total}` : "") + ".";
  }
  $(".summary", p).textContent = summary;
}

function renderAbout(a) {
  if (!a) return;
  const f = $("#about");
  f.replaceChildren(`award-hunter ${a.version} · `);
  if (a.url && /^https:\/\//.test(a.url)) {
    const l = el("a", a.credit);
    l.href = a.url; l.target = "_blank"; l.rel = "noopener";
    f.append(l);
  } else f.append(a.credit);
}

const SOURCE_TEXT = {
  web: "Set here. This overrides your config file and WSJT-X.",
  config: "From your config file ([station] in config.toml).",
  wsjtx: "From WSJT-X (My Call / My Grid). Change it there, or set it here.",
  "": "Not set. Enter your callsign and grid square.",
};
let settingsDirty = false;

function renderSettings(st) {
  const call = $("#set-call"), grid = $("#set-grid");
  if (!settingsDirty && document.activeElement !== call && document.activeElement !== grid) {
    call.value = st.call || "";
    grid.value = st.grid || "";
  }
  let src = SOURCE_TEXT[st.source] || "";
  if (st.source === "web" && st.default && st.default.call) src += ` (Default would be ${st.default.call} ${st.default.grid || ""}.)`;
  $("#set-source").textContent = src;
  $("#set-reset").hidden = st.source !== "web";
}

async function saveSettings(body) {
  const m = $("#set-msg");
  try {
    const r = await api("/api/settings", body);
    settingsDirty = false;
    m.textContent = r.message;
    m.className = "msg ok";
    refresh();
  } catch (e) {
    m.textContent = e.message;
    m.className = "msg err";
  }
}

for (const id of ["#set-call", "#set-grid"]) $(id).addEventListener("input", () => { settingsDirty = true; });
$("#station-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  saveSettings({ call: $("#set-call").value, grid: $("#set-grid").value });
});
$("#set-reset").addEventListener("click", () => { settingsDirty = false; saveSettings({ reset: true }); });

function renderStatus(s) {
  $("#station").textContent = `${s.station.call || "(no call)"} ${s.station.grid || ""}`;
  const w = $("#wsjtx");
  const viaFile = !s.wsjtx.connected && s.wsjtx.last_decode_age !== null && s.wsjtx.last_decode_age < 120;
  w.textContent = s.wsjtx.connected ? `WSJT-X ${s.wsjtx.band || ""} ${s.wsjtx.mode || ""}`
    : viaFile ? `WSJT-X ${s.wsjtx.band || ""} ${s.wsjtx.mode || ""} (ALL.TXT, no highlighting)` : "WSJT-X: no decodes";
  w.className = "pill " + (s.wsjtx.connected || viaFile ? "ok" : "bad");
  $("#utc").textContent = s.utc;
  const dl = $("#status");
  dl.replaceChildren();
  const add = (k, v) => dl.append(el("dt", k), el("dd", v));
  add("Listening", s.wsjtx.listen);
  add("UDP packets", String(s.wsjtx.packets));
  add("Last decode", s.wsjtx.last_decode_age === null ? "never" : age(s.wsjtx.last_decode_age) + " ago");
  add("FCC calls", `${s.data.us_calls}` + (s.data.states_age_days !== null ? ` (${s.data.states_age_days} d old)` : " — not downloaded yet"));
  add("LoTW users", `${s.data.lotw_users}` + (s.data.lotw_age_days !== null ? ` (${s.data.lotw_age_days} d old)` : ""));
  add("DXCC (cty.dat)", String(s.data.dxcc_entities));
  const ev = $("#events");
  ev.replaceChildren();
  for (const e of s.events) {
    const t = new Date(e.t * 1000).toISOString().slice(11, 16) + "z ";
    ev.append(el("li", t + e.text));
  }
}

function renderLotw(l) {
  const box = $("#lotw-info");
  if (!l || !l.records) {
    box.textContent = "Nothing imported yet. DXCC, WAS, WAZ, WPX and VUCC count what's in your log until you import.";
    return;
  }
  box.textContent = `${l.records} confirmed QSOs on file, imported ${l.imported} from ${l.source}. ` +
    "Re-import now and then to pick up new confirmations.";
}

const lotwFile = $("#lotw-file");
lotwFile.addEventListener("change", (ev) => {
  const fl = ev.target.files[0];
  const m = $("#lotw-msg");
  if (!fl) return;
  m.textContent = "Reading " + fl.name + "…"; m.className = "msg ok";
  const rd = new FileReader();
  rd.onload = async () => {
    try {
      const r = await api("/api/lotw/import", { text: rd.result, name: fl.name, replace: $("#lotw-replace").checked });
      m.textContent = r.message; m.className = "msg ok";
      refresh();
    } catch (e) { m.textContent = e.message; m.className = "msg err"; }
    lotwFile.value = "";
  };
  rd.readAsText(fl);
});

async function refresh() {
  try {
    const s = await api("/api/status");
    colors = s.colors;
    renderStatus(s);
    renderAbout(s.about);
    renderSettings(s.station);
    renderHeard(s.heard);
    renderBands(s);
    for (const [k, a] of Object.entries(s.awards)) renderAward(k, a);
    renderLotw(s.lotw);
  } catch (e) {
    const w = $("#wsjtx");
    w.textContent = "daemon unreachable";
    w.className = "pill bad";
  }
}

$("#refresh-data").addEventListener("click", async (ev) => {
  try { await api("/api/refresh-data", {}); ev.target.textContent = "Refresh started…"; } catch (e) { alert(e.message); }
});
refresh();
setInterval(refresh, 3000);
