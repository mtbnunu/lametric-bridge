/* LaMetric Bridge web UI: plain JavaScript, no build step. */
"use strict";

// ---------------------------------------------------------------- helpers

const MASK = "********";
const S = {
  token: localStorage.getItem("bridgeToken") || "",
  config: null,      // the draft being edited
  saved: "",         // JSON of the last saved config, to detect unsaved changes
  meta: null,
  sources: {},
  error: null,
  page: (location.hash || "#dashboard").slice(1),
  timers: [],
};

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === undefined || c === null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 2800);
}

async function api(method, path, body) {
  const headers = {};
  if (S.token) headers.Authorization = "Bearer " + S.token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const err = new Error(detail(data) || `${r.status} ${r.statusText}`);
    err.status = r.status;
    throw err;
  }
  return data;
}

function detail(data) {
  if (!data || data.detail === undefined) return "";
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map(d => `${(d.loc || []).join(".")}: ${d.msg}`).join("\n");
  return JSON.stringify(data.detail);
}

const dirty = () => S.config && JSON.stringify(S.config) !== S.saved;
const ensure = (obj, key, value) => (obj[key] === undefined || obj[key] === null ? (obj[key] = value) : obj[key]);
const origin = () => location.origin;

function setVal(obj, key, value) {
  if (value === "" || value === undefined || (typeof value === "number" && Number.isNaN(value))) delete obj[key];
  else obj[key] = value;
  changed();
}

function changed() {
  const bar = document.querySelector(".savebar");
  if (bar) bar.classList.toggle("show", dirty());
}

// ---------------------------------------------------------------- form fields

function field(label, input, help, wide) {
  return h("div", { class: "field" + (wide ? " wide" : "") }, label ? h("label", {}, label) : null, input, help ? h("div", { class: "help", html: help }) : null);
}

function text(obj, key, label, o = {}) {
  const input = h("input", {
    type: o.type || "text", value: obj[key] ?? "", placeholder: o.placeholder || "", list: o.list,
    oninput: e => { setVal(obj, key, e.target.value); if (o.onchange) o.onchange(); },
  });
  return field(label, input, o.help, o.wide);
}

function num(obj, key, label, o = {}) {
  const input = h("input", {
    type: "number", value: obj[key] ?? "", placeholder: o.placeholder ?? "", min: o.min, step: o.step || 1,
    oninput: e => setVal(obj, key, e.target.value === "" ? "" : Number(e.target.value)),
  });
  return field(label, input, o.help, o.wide);
}

function area(obj, key, label, o = {}) {
  const input = h("textarea", { placeholder: o.placeholder || "", rows: o.rows || 2, oninput: e => setVal(obj, key, e.target.value) });
  input.value = obj[key] ?? "";
  return field(label, input, o.help, true);
}

function secret(obj, key, label, o = {}) {
  const input = h("input", {
    type: "password", value: obj[key] ?? "", placeholder: o.placeholder || "", autocomplete: "new-password",
    oninput: e => setVal(obj, key, e.target.value),
    onfocus: e => { if (e.target.value === MASK) e.target.select(); },
  });
  const show = h("button", { class: "btn small", type: "button", onclick: () => {
    input.type = input.type === "password" ? "text" : "password";
    show.textContent = input.type === "password" ? "Show" : "Hide";
  } }, "Show");
  const help = (o.help ? o.help + " " : "") + (obj[key] === MASK ? "Stored; leave as is to keep it." : "");
  return field(label, h("div", { class: "secret" }, input, show), help || null, o.wide);
}

function check(obj, key, label, def = false, o = {}) {
  const input = h("input", { type: "checkbox", onchange: e => { obj[key] = e.target.checked; changed(); if (o.onchange) o.onchange(); } });
  input.checked = obj[key] ?? def;
  return h("div", { class: "field" + (o.wide ? " wide" : "") }, h("label", { class: "check" }, input, label), o.help ? h("div", { class: "help", html: o.help }) : null);
}

function select(obj, key, label, options, o = {}) {
  const sel = h("select", { onchange: e => setVal(obj, key, decode(e.target.value)) });
  const opts = o.optional ? [["", o.optionalLabel || "(default)"], ...options] : options;
  for (const opt of opts) {
    const [value, name] = Array.isArray(opt) ? opt : [opt, opt];
    sel.append(h("option", { value: encode(value) }, name));
  }
  const current = obj[key] ?? (o.optional ? "" : o.def ?? opts[0][0] ?? opts[0]);
  sel.value = encode(current);
  if (sel.value !== encode(current)) { sel.append(h("option", { value: encode(current) }, String(current))); sel.value = encode(current); }
  return field(label, sel, o.help, o.wide);
}
const encode = v => JSON.stringify(v);
const decode = v => (v === '""' ? "" : JSON.parse(v));

function tri(obj, key, label, o = {}) {
  return select(obj, key, label, [[true, o.yes || "Yes"], [false, o.no || "No"]], { optional: true, optionalLabel: "(default)", help: o.help });
}

const PRIORITIES = [["info", "Info"], ["warning", "Warning"], ["critical", "Critical (shows even in night mode)"]];

function priority(obj, key = "priority", label = "Priority", optional = true) {
  return select(obj, key, label, PRIORITIES, { optional, def: "info" });
}

function sound(obj, key = "sound", label = "Sound") {
  const sounds = S.meta ? S.meta.sounds : { notifications: [], alarms: [] };
  const sel = h("select", { onchange: e => {
    if (e.target.value === "__default") delete obj[key];
    else obj[key] = e.target.value === "__silent" ? "" : e.target.value;
    changed();
  } });
  sel.append(h("option", { value: "__default" }, "(default)"), h("option", { value: "__silent" }, "Silent"));
  for (const [cat, list] of Object.entries(sounds)) {
    const g = h("optgroup", { label: cat });
    for (const s of list) g.append(h("option", { value: `${cat}:${s}` }, s));
    sel.append(g);
  }
  const cur = obj[key];
  const val = cur === undefined ? "__default" : cur === "" ? "__silent" : cur;
  if (![...sel.options].some(op => op.value === val)) sel.append(h("option", { value: val }, val));
  sel.value = val;
  const play = h("div", { class: "help" }, "Plays on the clock when the alert arrives.");
  return field(label, sel, null, false).appendChild(play).parentNode;
}

function icon(obj, key = "icon", label = "Icon") {
  return text(obj, key, label, {
    placeholder: "e.g. i1234 or a1234",
    help: 'Pick an id from the <a href="https://developer.lametric.com/icons" target="_blank" rel="noopener">LaMetric icon gallery</a>.',
  });
}

function tags(obj, key, label, o = {}) {
  const input = h("input", {
    type: "text", value: (obj[key] || []).join(", "), placeholder: o.placeholder || "",
    oninput: e => {
      const parts = e.target.value.split(/[,\s]+/).map(s => s.trim()).filter(Boolean);
      const values = o.ints ? parts.filter(p => /^-?\d+$/.test(p)).map(p => (p.length > 15 ? p : Number(p))) : parts;
      if (values.length) obj[key] = values; else delete obj[key];
      changed();
    },
  });
  return field(label, input, o.help, o.wide);
}

// Editable map of string -> string (e.g. Android package -> source).
function kv(obj, key, keyLabel, valueLabel, o = {}) {
  const map = ensure(obj, key, {});
  const wrap = h("div");
  const draw = () => {
    wrap.replaceChildren();
    const grid = h("div", { class: "kv" }, h("div", { class: "hdr" }, keyLabel), h("div", { class: "hdr" }, valueLabel), h("div"));
    for (const k of Object.keys(map)) {
      let current = k;
      const kIn = h("input", { type: "text", value: k, placeholder: o.keyPlaceholder || "", onchange: e => {
        const nk = e.target.value.trim();
        if (!nk || nk === current) return;
        const v = map[current]; delete map[current]; map[nk] = v; current = nk; changed();
      } });
      const vIn = h("input", { type: "text", value: map[k], placeholder: o.valuePlaceholder || "", list: o.valueList, oninput: e => { map[current] = e.target.value; changed(); } });
      grid.append(kIn, vIn, h("button", { class: "btn small danger", type: "button", onclick: () => { delete map[current]; changed(); draw(); } }, "Remove"));
    }
    wrap.append(grid, h("div", { class: "row", style: "margin-top:8px" },
      h("button", { class: "btn small", type: "button", onclick: () => {
        const nk = (prompt(o.newKeyPrompt || keyLabel) || "").trim();
        if (!nk) return;
        map[nk] = map[nk] ?? ""; changed(); draw();
      } }, "+ Add")));
  };
  draw();
  return wrap;
}

// Collapsible cards for a list of objects.
function listEditor(parent, key, o) {
  const list = ensure(parent, key, []);
  const wrap = h("div");
  const draw = (openIndex) => {
    wrap.replaceChildren();
    if (!list.length) wrap.append(h("p", { class: "lead" }, o.empty || "None yet."));
    list.forEach((item, i) => {
      const body = h("div", { class: "body" });
      const title = h("h3", {}, o.title(item, i));
      const sub = h("span", { class: "sub" }, o.subtitle ? o.subtitle(item) : "");
      const card = h("div", { class: "card" + (i === openIndex ? "" : " closed") });
      const head = h("div", { class: "head", onclick: () => card.classList.toggle("closed") },
        h("span", { class: "chev" }, "▾"), title, sub, h("span", { class: "spacer" }),
        o.reorder && i > 0 ? h("button", { class: "btn small", type: "button", title: "Move up", onclick: e => { e.stopPropagation(); [list[i - 1], list[i]] = [list[i], list[i - 1]]; changed(); draw(i - 1); } }, "↑") : null,
        o.reorder && i < list.length - 1 ? h("button", { class: "btn small", type: "button", title: "Move down", onclick: e => { e.stopPropagation(); [list[i + 1], list[i]] = [list[i], list[i + 1]]; changed(); draw(i + 1); } }, "↓") : null,
        h("button", { class: "btn small danger", type: "button", onclick: e => {
          e.stopPropagation();
          if (confirm(`Remove ${o.title(item, i)}?`)) { list.splice(i, 1); changed(); draw(); }
        } }, "Remove"));
      const refresh = () => { title.textContent = o.title(item, i); if (o.subtitle) sub.textContent = o.subtitle(item); };
      body.addEventListener("input", refresh);
      body.addEventListener("change", refresh);
      o.render(item, body, i, () => draw(i));
      card.append(head, body);
      wrap.append(card);
    });
    const adders = (o.presets || [[o.addLabel || "+ Add", o.newItem]]).map(([label, make]) =>
      h("button", { class: "btn", type: "button", onclick: () => { list.push(make()); changed(); draw(list.length - 1); } }, label));
    wrap.append(h("div", { class: "row" }, adders));
  };
  draw(o.openFirst && list.length === 1 ? 0 : undefined);
  return wrap;
}

// Collapsible cards for a map of name -> object.
function mapEditor(parent, key, o) {
  const map = ensure(parent, key, {});
  const wrap = h("div");
  const draw = (openName) => {
    wrap.replaceChildren();
    const names = Object.keys(map);
    if (!names.length) wrap.append(h("p", { class: "lead" }, o.empty || "None yet."));
    for (const name of names) {
      const item = map[name];
      const body = h("div", { class: "body" });
      const card = h("div", { class: "card" + (name === openName ? "" : " closed") });
      const head = h("div", { class: "head", onclick: () => card.classList.toggle("closed") },
        h("span", { class: "chev" }, "▾"), h("h3", {}, name), h("span", { class: "sub" }, o.subtitle ? o.subtitle(item, name) : ""),
        h("span", { class: "spacer" }),
        h("button", { class: "btn small", type: "button", onclick: e => {
          e.stopPropagation();
          const nn = (prompt("New name", name) || "").trim();
          if (!nn || nn === name) return;
          if (map[nn]) return alert(`"${nn}" already exists`);
          map[nn] = item; delete map[name]; changed(); draw(nn);
        } }, "Rename"),
        o.locked && o.locked(name) ? null : h("button", { class: "btn small danger", type: "button", onclick: e => {
          e.stopPropagation();
          if (confirm(`Remove ${name}?`)) { delete map[name]; changed(); draw(); }
        } }, "Remove"));
      o.render(item, body, name);
      card.append(head, body);
      wrap.append(card);
    }
    wrap.append(h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: () => {
      const nn = (prompt(o.namePrompt || "Name") || "").trim().replace(/\s+/g, "-");
      if (!nn) return;
      if (map[nn]) return alert(`"${nn}" already exists`);
      map[nn] = o.newItem ? o.newItem(nn) : {}; changed(); draw(nn);
    } }, o.addLabel || "+ Add")));
  };
  draw();
  wrap.redraw = draw;
  return wrap;
}

// Button that runs a connection test against the unsaved draft.
function tester(label, path, extra = {}) {
  const out = h("div", { class: "result" });
  const btn = h("button", { class: "btn", type: "button", onclick: async () => {
    btn.disabled = true; out.className = "result"; out.textContent = "Testing…";
    try {
      const r = await api("POST", "/api/ui/test/" + path, { config: S.config, ...extra });
      out.className = "result ok"; out.textContent = "✓ " + r.message;
    } catch (e) {
      out.className = "result bad"; out.textContent = "✗ " + e.message;
    } finally { btn.disabled = false; }
  } }, label);
  return h("div", { class: "wide" }, btn, out);
}

const panel = (title, ...kids) => h("div", { class: "panel" }, title ? h("h2", {}, title) : null, ...kids);
const grid = (...kids) => h("div", { class: "grid" }, ...kids);
const sourceNames = () => Object.keys(S.config.sources || {}).filter(n => n !== "default");
const sourceList = () => h("datalist", { id: "sourcelist" }, sourceNames().map(n => h("option", { value: n })));

function endpoint(path) {
  return h("pre", {}, `${origin()}${path}?token=YOUR_TOKEN`);
}

// ---------------------------------------------------------------- pages

const PAGES = [
  { id: "dashboard", label: "Dashboard", render: pageDashboard },
  { id: "clock", label: "Clock & general", render: pageClock },
  { id: "email", label: "Email", render: pageEmail },
  { id: "calendars", label: "Calendars", render: pageCalendars },
  { id: "discord", label: "Discord", render: pageDiscord },
  { id: "android", label: "Android phone", render: pageAndroid },
  { id: "webhooks", label: "Webhooks", render: pageWebhooks },
  { id: "homeassistant", label: "Home Assistant & speech", render: pageHA },
  { id: "styles", label: "Alert styles", render: pageStyles },
  { id: "rules", label: "Rules", render: pageRules },
  { id: "yaml", label: "Advanced (YAML)", render: pageYaml },
];

function pageDashboard(main) {
  main.append(h("h1", {}, "Dashboard"), h("p", { class: "lead" }, "What the bridge is doing right now."));

  const device = h("div", {}, "Checking the clock…");
  api("GET", "/api/device").then(d => {
    device.replaceChildren(h("span", { class: "pill ok" }, "connected"), " ", [d.name || "LaMetric", d.model, d.os_version && "OS " + d.os_version].filter(Boolean).join(" · "));
  }).catch(e => device.replaceChildren(h("span", { class: "pill bad" }, "unreachable"), " ", e.message));

  const sources = Object.entries(S.sources);
  main.append(panel("Status",
    h("div", { class: "row" }, h("strong", {}, "Clock:"), device),
    h("div", { class: "row", style: "margin-top:10px" }, h("strong", {}, "Sources:"),
      sources.length ? sources.map(([n, ok]) => h("span", { class: "pill " + (ok ? "ok" : "bad") }, n)) : h("span", { class: "pill muted" }, "none set up")),
  ));

  const t = { title: "Hello", message: "Test from the bridge", priority: "info", sticky: false, sound: "notifications:positive1" };
  const result = h("div", { class: "result" });
  main.append(panel("Send a test alert",
    grid(text(t, "title", "Title"), text(t, "message", "Message"), priority(t, "priority", "Priority", false), sound(t), check(t, "sticky", "Stay until the button is pressed")),
    h("div", { class: "row", style: "margin-top:12px" },
      h("button", { class: "btn primary", onclick: async () => {
        try { const n = await api("POST", "/api/notify", t); result.className = "result " + (n.delivered ? "ok" : "bad"); result.textContent = n.delivered ? "✓ Sent" : "✗ " + (n.dropped_reason || n.meta.error || "not delivered"); }
        catch (e) { result.className = "result bad"; result.textContent = "✗ " + e.message; }
      } }, "Send"),
      h("button", { class: "btn", onclick: async () => {
        try { const r = await api("POST", "/api/dismiss"); toast(`Dismissed ${r.dismissed} alert(s)`); } catch (e) { toast(e.message); }
      } }, "Dismiss all on the clock")),
    result));

  const tbody = h("tbody");
  const loadHistory = async () => {
    try {
      const items = await api("GET", "/api/history?limit=50");
      tbody.replaceChildren(...(items.length ? items.map(n => h("tr", {},
        h("td", {}, new Date(n.created * 1000).toLocaleTimeString()),
        h("td", {}, n.source),
        h("td", { class: "msg" }, h("strong", {}, n.title), n.title ? h("br") : null, n.message),
        h("td", {}, n.delivered ? h("span", { class: "pill ok" }, "shown")
          : n.dropped_reason ? h("span", { class: "pill muted" }, n.dropped_reason)
          : h("span", { class: "pill bad", title: n.meta.error || "" }, "failed")))) : [h("tr", {}, h("td", { colspan: 4 }, "Nothing yet."))]));
    } catch { /* ignore while reloading */ }
  };
  loadHistory();
  S.timers.push(setInterval(loadHistory, 5000));
  main.append(panel("Recent alerts", h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Time"), h("th", {}, "Source"), h("th", {}, "Alert"), h("th", {}, "Result"))), tbody)));
}

function pageClock(main) {
  const c = S.config;
  const lm = ensure(c, "lametric", {});
  const server = ensure(c, "server", {});
  const q = ensure(c, "quiet_hours", {});
  main.append(h("h1", {}, "Clock & general"), h("p", { class: "lead" }, "How to reach your LaMetric Time, and settings that apply to everything."));
  main.append(panel("LaMetric Time",
    grid(
      text(lm, "host", "IP address", { placeholder: "192.168.1.50", help: "LaMetric app → your device → Wi-Fi." }),
      secret(lm, "api_key", "API key", { help: 'From <a href="https://developer.lametric.com" target="_blank" rel="noopener">developer.lametric.com</a> → Devices.' }),
      num(lm, "port", "Port", { placeholder: "8080" }),
      check(lm, "https", "Use HTTPS (port 4343)"),
      num(lm, "max_text", "Longest text shown", { placeholder: "140", help: "Characters; longer text is cut." }),
      check(lm, "title_frame", "Show title and message as separate frames", true),
      tester("Test connection & send a test alert", "lametric"),
    )));

  const tzList = h("datalist", { id: "tzlist" }, (S.meta ? S.meta.timezones : []).map(z => h("option", { value: z })));
  main.append(panel("General",
    tzList,
    grid(
      text(c, "timezone", "Time zone", { list: "tzlist", placeholder: "America/Vancouver", help: "Used for quiet hours and calendar times. If BC's new rule isn't known yet, America/Dawson_Creek is UTC−7 all year." }),
      secret(server, "token", "Access token", { help: "Needed to open this page and to call the API. If you change it, you'll stay signed in here." }),
      num(server, "dedup_seconds", "Ignore repeats within (seconds)", { placeholder: "60" }),
      num(server, "history_size", "Alerts kept in history", { placeholder: "200" }),
    )));

  main.append(panel("Quiet hours",
    grid(
      check(q, "enabled", "Turn on quiet hours"),
      text(q, "start", "From", { type: "time" }),
      text(q, "end", "Until", { type: "time" }),
      select(q, "min_priority", "Still show alerts from", [["info", "Info and up (all, silently)"], ["warning", "Warning and up"], ["critical", "Critical only"]], { def: "warning", help: "Shown alerts are silent and not spoken, except critical ones." }),
    )));
}

function pageEmail(main) {
  main.append(h("h1", {}, "Email"), h("p", { class: "lead" }, "New-mail alerts over IMAP. Only mail arriving after the bridge starts is announced, and nothing is marked as read."), sourceList());
  const gmail = () => ({ name: "gmail", source: "gmail", host: "imap.gmail.com", port: 993, tls: "ssl", preview: "both" });
  const proton = () => ({ name: "proton", source: "proton", host: "protonmail-bridge", port: 143, tls: "starttls", verify_tls: false, preview: "both" });
  main.append(listEditor(S.config, "imap", {
    empty: "No mailboxes yet.",
    presets: [["+ Gmail", gmail], ["+ Proton (via Proton Mail Bridge)", proton], ["+ Other IMAP", () => ({ name: "mail", source: "email" })]],
    title: a => a.name || "(unnamed)",
    subtitle: a => a.username || a.host || "",
    render: (a, body, i) => {
      const isGmail = /gmail/.test(a.host || ""), isProton = (a.tls === "starttls" && a.verify_tls === false) || /proton/.test(a.host || "");
      body.append(grid(
        text(a, "name", "Name"),
        text(a, "source", "Alert style", { list: "sourcelist", help: "Which entry in Alert styles to use." }),
        text(a, "username", "Username / email"),
        secret(a, "password", "Password", { help: isGmail ? 'Use a Google <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">App Password</a>, not your normal password.' : isProton ? "The password Proton Mail Bridge shows (run <code>info</code> in it), not your Proton password." : "" }),
        select(a, "preview", "Show", [["both", "Subject and start of the message"], ["subject", "Subject only"], ["body", "Start of the message only"]], { def: "both" }),
        num(a, "preview_chars", "Preview length", { placeholder: "120" }),
      ),
      h("div", { class: "subhead" }, "Server"),
      grid(
        text(a, "host", "IMAP server"),
        num(a, "port", "Port", { placeholder: "993" }),
        select(a, "tls", "Encryption", [["ssl", "SSL/TLS"], ["starttls", "STARTTLS"], ["none", "None"]], { def: "ssl" }),
        check(a, "verify_tls", "Verify the server's certificate", true, { help: "Turn off for Proton Mail Bridge." }),
        text(a, "folder", "Folder", { placeholder: "INBOX" }),
        select(a, "mode", "How to check", [["idle", "Instantly (IMAP IDLE)"], ["poll", "Every few seconds (polling)"]], { def: "idle" }),
        num(a, "poll_seconds", "Polling interval (seconds)", { placeholder: "60" }),
        tester("Test login", "imap", { index: i }),
      ));
    },
  }));
}

function pageCalendars(main) {
  main.append(h("h1", {}, "Calendars"), h("p", { class: "lead" }, "Alerts before events, from any calendar's iCal (ICS) link."), sourceList());
  main.append(listEditor(S.config, "calendars", {
    empty: "No calendars yet.",
    addLabel: "+ Add calendar",
    newItem: () => ({ name: "calendar", url: "", lead_minutes: [10, 0] }),
    title: c => c.name || "(unnamed)",
    subtitle: c => (c.lead_minutes || [10]).map(m => (m ? `${m} min before` : "at start")).join(", "),
    render: (c, body, i) => body.append(grid(
      text(c, "name", "Name"),
      secret(c, "url", "Secret iCal link", { wide: true, help: "Google Calendar: Settings → your calendar → Integrate calendar → <b>Secret address in iCal format</b>." }),
      tags(c, "lead_minutes", "Alert minutes before start", { ints: true, placeholder: "10, 0", help: "Comma-separated; 0 = when it starts." }),
      text(c, "source", "Alert style", { list: "sourcelist", placeholder: "calendar" }),
      num(c, "refresh_seconds", "Re-download every (seconds)", { placeholder: "300" }),
      check(c, "include_all_day", "Include all-day events"),
      tester("Test calendar", "calendar", { index: i }),
    )),
  }));
}

function pageDiscord(main) {
  const d = ensure(S.config, "discord", {});
  main.append(h("h1", {}, "Discord"),
    h("p", { class: "lead" }, "A bot reports messages from servers it's in, and DMs sent to the bot. Your personal DMs can't be read this way; forward them from your phone instead (Android phone page)."),
    sourceList(),
    panel(null, grid(
      check(d, "enabled", "Turn on the Discord bot"),
      secret(d, "token", "Bot token", { help: 'discord.com/developers → your app → Bot. Also switch on <b>Message Content Intent</b> there.' }),
      check(d, "dms", "Alert on DMs sent to the bot", true),
      check(d, "mentions_only", "In channels, only when mentioned"),
      tags(d, "channels", "Only these channel ids", { ints: true, placeholder: "all channels", help: "Right-click a channel → Copy Channel ID (turn on Developer Mode first)." }),
      text(d, "user_id", "Your user id", { help: "So “only when mentioned” also catches @you." }),
      check(d, "ignore_bots", "Ignore other bots", true),
      text(d, "source", "Alert style", { list: "sourcelist", placeholder: "discord" }),
    )),
    panel("Invite the bot", h("p", {}, "In the Developer Portal: OAuth2 → URL Generator → scope ", h("code", {}, "bot"), ", permission ", h("code", {}, "View Channels"), ". Open the generated link and pick your server.")));
}

function pageAndroid(main) {
  const a = ensure(S.config, "android", {});
  main.append(h("h1", {}, "Android phone"),
    h("p", { class: "lead" }, "Forward phone notifications (Instagram, Discord DMs, Ring, ADP, …) to the clock. Only the apps listed below get through."),
    sourceList());

  const apps = kv(a, "apps", "App package", "Alert style", { keyPlaceholder: "com.instagram.android", valuePlaceholder: "instagram", valueList: "sourcelist" });
  const COMMON = [["Instagram", "com.instagram.android", "instagram"], ["Discord", "com.discord", "discord"], ["Ring", "com.ringapp", "ring"],
    ["ADP Mobile", "com.adpmobile.android", "adp"], ["Gmail", "com.google.android.gm", "gmail"], ["Messages", "com.google.android.apps.messaging", "sms"],
    ["WhatsApp", "com.whatsapp", "whatsapp"]];
  const quick = h("div", { class: "row", style: "margin-top:12px" }, h("span", { class: "help" }, "Quick add:"),
    COMMON.filter(([, pkg]) => !(pkg in (a.apps || {}))).map(([label, pkg, src]) => h("button", { class: "btn small", type: "button", onclick: () => {
      a.apps[pkg] = src; changed(); render();
    } }, "+ " + label)));
  main.append(panel("Apps", check(a, "only_listed", "Ignore apps not in this list", true), apps, quick,
    h("p", { class: "help" }, "Package names for other apps (talech, Bookeo…) show up under Recently received once forwarding is set up.")));

  const recent = h("div", {}, "Loading…");
  api("GET", "/api/webhooks/android/last").then(items => {
    if (!items.length) return recent.replaceChildren(h("p", { class: "lead" }, "Nothing received yet. Set up forwarding below, then get a notification on your phone."));
    const rows = items.map(it => {
      const pkg = it.app || it.package || (it.attributes && it.attributes.package) || "?";
      const listed = (S.config.android.apps || {})[pkg] !== undefined;
      return h("tr", {}, h("td", {}, h("code", {}, pkg)), h("td", { class: "msg" }, it.title || it["android.title"] || "", " ", it.text || it["android.text"] || ""),
        h("td", {}, listed ? h("span", { class: "pill ok" }, "listed") : h("button", { class: "btn small", onclick: () => {
          const name = (prompt("Alert style (source) for " + pkg, pkg.split(".").slice(-1)[0]) || "").trim();
          if (!name) return;
          S.config.android.apps[pkg] = name; changed(); render();
        } }, "Add")));
    });
    recent.replaceChildren(h("table", {}, h("tbody", {}, rows)));
  }).catch(e => recent.replaceChildren(e.message));
  main.append(panel("Recently received", recent));

  main.append(panel("Set up forwarding",
    h("h3", {}, "Option A: Home Assistant Companion app"),
    h("p", {}, "In the app: Settings → Companion app → Manage sensors → ", h("b", {}, "Last notification"), " → enable and allow notification access. Then add to Home Assistant:"),
    h("pre", {}, `rest_command:
  lametric_android:
    url: ${origin()}/api/android
    method: post
    headers:
      Authorization: "Bearer YOUR_TOKEN"
    content_type: application/json
    payload: "{{ attrs | tojson }}"

automation:
  - alias: Phone notifications to LaMetric
    triggers:
      - trigger: state
        entity_id: sensor.YOUR_PHONE_last_notification
    actions:
      - action: rest_command.lametric_android
        data:
          attrs: "{{ trigger.to_state.attributes }}"`),
    h("h3", {}, "Option B: MacroDroid or Tasker"),
    h("p", {}, "Trigger: Notification received (pick the apps). Action: HTTP request, POST, JSON body ", h("code", {}, '{"app": "<package>", "title": "<title>", "text": "<text>"}'), " to:"),
    endpoint("/api/android")));
}

function pageWebhooks(main) {
  main.append(h("h1", {}, "Webhooks"),
    h("p", { class: "lead", html: "Services that can call a URL (Bookeo, Zapier, IFTTT, scripts…) post JSON to <code>/api/webhooks/&lt;name&gt;</code>. Templates use Jinja2 over <code>body</code>, <code>query</code> and <code>headers</code>." }),
    sourceList());

  const editor = mapEditor(S.config, "webhooks", {
    empty: "No webhooks yet.",
    addLabel: "+ Add webhook",
    namePrompt: "Webhook name (used in its URL)",
    newItem: () => ({ title: "{{ body.title | default('') }}", message: "{{ body.message | default(body | tojson) }}" }),
    subtitle: (w, name) => `/api/webhooks/${name}`,
    render: (w, body, name) => body.append(
      endpoint(`/api/webhooks/${name}`),
      grid(
        area(w, "title", "Title template", { placeholder: "New booking" }),
        area(w, "message", "Message template", { rows: 3, placeholder: "{{ body.customer.name }} · {{ body.product }}" }),
        text(w, "when", "Only when (optional)", { wide: true, placeholder: "{{ body.type == 'created' }}", help: "Skip calls where this renders empty or false." }),
        text(w, "source", "Alert style", { list: "sourcelist", placeholder: name }),
        priority(w), sound(w), icon(w), tri(w, "sticky", "Stay until button pressed"), tri(w, "speak", "Read aloud"),
      )),
  });
  main.append(panel(null, editor));

  const captured = h("div", {}, "Loading…");
  const viewer = h("pre", { style: "display:none" });
  api("GET", "/api/ui/captured").then(names => {
    const entries = Object.entries(names).filter(([n]) => n !== "android");
    if (!entries.length) return captured.replaceChildren(h("p", { class: "lead" }, "Nothing received yet. Point a service at a webhook URL; even names you haven't set up are recorded here so you can see what they send."));
    captured.replaceChildren(h("table", {}, h("tbody", {}, entries.map(([n, count]) => h("tr", {},
      h("td", {}, h("code", {}, n)), h("td", {}, `${count} payload(s)`),
      h("td", {}, h("div", { class: "row" },
        h("button", { class: "btn small", onclick: async () => {
          viewer.style.display = "block"; viewer.textContent = JSON.stringify(await api("GET", `/api/webhooks/${encodeURIComponent(n)}/last`), null, 2);
        } }, "View"),
        S.config.webhooks && S.config.webhooks[n] ? h("span", { class: "pill ok" }, "set up") : h("button", { class: "btn small", onclick: () => {
          S.config.webhooks[n] = { source: n, title: n, message: "{{ body | tojson }}" }; changed(); render();
        } }, "Set up"))))))));
  }).catch(e => captured.replaceChildren(e.message));
  main.append(panel("Received payloads", captured, viewer));
}

function pageHA(main) {
  const t = ensure(S.config, "tts", {});
  main.append(h("h1", {}, "Home Assistant & speech"), h("p", { class: "lead" }, "Send alerts from Home Assistant, and have alerts read aloud on a speaker through Home Assistant."));
  main.append(panel("Read alerts aloud",
    h("p", {}, "Alerts with “Read aloud” turned on (in Alert styles, a rule, or the API call) are spoken with Home Assistant's ", h("code", {}, "tts.speak"), "."),
    grid(
      check(t, "enabled", "Turn on speech"),
      text(t, "ha_url", "Home Assistant URL", { placeholder: "http://homeassistant.local:8123" }),
      secret(t, "ha_token", "Long-lived access token", { help: "Home Assistant → your profile → Security → Long-lived access tokens." }),
      text(t, "tts_entity", "TTS entity", { placeholder: "tts.piper" }),
      text(t, "media_player", "Speaker (media player)", { placeholder: "media_player.kitchen" }),
      text(t, "template", "What to say", { placeholder: "{label} {title}. {message}", help: "Placeholders: {label} {title} {message} {sender} {source}" }),
      tester("Test speech", "tts"),
    )));
  main.append(panel("Send alerts from Home Assistant",
    h("p", {}, "Add this to ", h("code", {}, "configuration.yaml"), ", then call ", h("code", {}, "rest_command.lametric"), " from automations with ", h("code", {}, "title"), ", ", h("code", {}, "message"), ", and optionally ", h("code", {}, "priority"), ", ", h("code", {}, "sticky"), ", ", h("code", {}, "speak"), "."),
    h("pre", {}, `rest_command:
  lametric:
    url: ${origin()}/api/notify
    method: post
    headers:
      Authorization: "Bearer YOUR_TOKEN"
    content_type: application/json
    payload: >
      {{ {"source": "homeassistant", "title": title | default(""), "message": message,
          "priority": priority | default("info"), "sticky": sticky | default(false),
          "speak": speak | default(false)} | tojson }}
  lametric_dismiss:
    url: ${origin()}/api/dismiss
    method: post
    headers:
      Authorization: "Bearer YOUR_TOKEN"`),
    h("p", {}, "For Ring alarm arm/disarm: the ", h("code", {}, "ring-mqtt"), " add-on gives you an alarm entity; trigger on its state and call ", h("code", {}, "rest_command.lametric"), ".")));
}

function pageStyles(main) {
  main.append(h("h1", {}, "Alert styles"),
    h("p", { class: "lead", html: "How each kind of alert looks and sounds. Every alert has a source (gmail, discord, bookeo…); its style fills in whatever the alert didn't set. <b>default</b> applies to all." }));
  const editor = mapEditor(S.config, "sources", {
    addLabel: "+ Add style",
    namePrompt: "Source name (e.g. gmail, instagram, bookeo)",
    locked: n => n === "default",
    newItem: n => ({ label: n.charAt(0).toUpperCase() + n.slice(1) }),
    subtitle: s => [s.label, s.priority, s.sticky ? "sticky" : "", s.speak ? "spoken" : ""].filter(Boolean).join(" · "),
    render: (s, body) => body.append(grid(
      text(s, "label", "Label", { help: "Shown before the title, e.g. “Gmail: Alice”." }),
      priority(s), sound(s), icon(s),
      tri(s, "sticky", "Stay until button pressed"), tri(s, "speak", "Read aloud"),
      num(s, "lifetime_s", "Keep queued for (seconds)", { placeholder: "3600" }),
    )),
  });
  main.append(panel(null, editor));
}

function pageRules(main) {
  main.append(h("h1", {}, "Rules"),
    h("p", { class: "lead", html: "Run in order on every alert. Patterns are case-insensitive regular expressions; every filled-in pattern must match. In “then set”, text can use <code>{title}</code> <code>{message}</code> <code>{sender}</code> <code>{source}</code> <code>{app}</code> and <code>{match[1]}</code> for the first (…) group of the last pattern." }),
    sourceList());
  main.append(listEditor(S.config, "rules", {
    empty: "No rules yet.",
    addLabel: "+ Add rule",
    reorder: true,
    newItem: () => ({ name: "new rule", match: {}, set: {} }),
    title: (r, i) => `${i + 1}. ${r.name || "(unnamed)"}`,
    subtitle: r => (r.drop ? "drop" : Object.keys(r.set || {}).length ? "set " + Object.keys(r.set).join(", ") : "") + (r.stop ? " · stop" : ""),
    render: (r, body) => {
      const m = ensure(r, "match", {}), s = ensure(r, "set", {});
      body.append(
        grid(text(r, "name", "Name", { wide: true })),
        h("div", { class: "subhead" }, "When"),
        grid(
          text(m, "source", "Source is", { placeholder: "gmail|proton", list: "sourcelist" }),
          text(m, "app", "Android app", { placeholder: "com\\.ringapp" }),
          text(m, "sender", "Sender", { placeholder: "adp\\.com" }),
          text(m, "title", "Title contains"),
          text(m, "message", "Message contains", { placeholder: "(armed|disarmed)" }),
        ),
        h("div", { class: "subhead" }, "Then"),
        grid(
          check(r, "drop", "Drop it (don't show)"),
          check(r, "stop", "Skip the rules after this one"),
        ),
        h("div", { class: "subhead" }, "Then set"),
        grid(
          text(s, "source", "Source", { list: "sourcelist", help: "Moves it to another alert style." }),
          text(s, "title", "Title"), text(s, "message", "Message", { placeholder: "{match[1]}" }),
          priority(s), sound(s), icon(s),
          tri(s, "sticky", "Stay until button pressed"), tri(s, "speak", "Read aloud"),
          num(s, "lifetime_s", "Keep queued for (seconds)"),
        ));
    },
  }));
}

function pageYaml(main) {
  main.append(h("h1", {}, "Advanced (YAML)"),
    h("p", { class: "lead", html: "The whole configuration as YAML. Secrets show as <code>********</code>; leave them to keep the stored value. <code>${ENV_VAR}</code> references still work if you prefer environment variables." }));
  if (dirty()) main.append(h("div", { class: "banner info" }, "You have unsaved changes in the forms. Save or discard them first; this editor shows the saved configuration."));
  const ta = h("textarea", { class: "code", spellcheck: "false" });
  const out = h("div", { class: "result" });
  api("GET", "/api/ui/yaml").then(r => { ta.value = r.yaml; });
  main.append(panel(null, ta, h("div", { class: "row", style: "margin-top:10px" },
    h("button", { class: "btn primary", onclick: async () => {
      try {
        const r = await api("PUT", "/api/ui/yaml", { yaml: ta.value });
        loadSaved(r); out.className = "result ok"; out.textContent = "✓ Saved and applied";
      } catch (e) { out.className = "result bad"; out.textContent = "✗ " + e.message; }
    } }, "Save YAML & apply")), out));
}

// ---------------------------------------------------------------- shell

function loadSaved(r) {
  S.config = r.config || {};
  S.saved = JSON.stringify(S.config);
  if (r.sources) S.sources = r.sources;
  if (r.error !== undefined) S.error = r.error;
  else S.error = null;
}

async function save(errBox) {
  const tok = S.config.server && S.config.server.token;
  errBox.textContent = "";
  try {
    const r = await api("PUT", "/api/ui/config", { config: S.config });
    if (tok && tok !== MASK && !tok.startsWith("${")) { S.token = tok; localStorage.setItem("bridgeToken", tok); }
    loadSaved(r);
    toast("Saved and applied");
    render();
  } catch (e) {
    errBox.textContent = e.message;
  }
}

function render() {
  S.timers.forEach(clearInterval); S.timers = [];
  const app = document.getElementById("app");
  const page = PAGES.find(p => p.id === S.page) || PAGES[0];
  const nav = h("nav", {},
    h("div", { class: "brand" }, h("span", { class: "dot" }), "LaMetric Bridge"),
    PAGES.map(p => h("button", { class: p.id === page.id ? "active" : "", onclick: () => { S.page = p.id; location.hash = p.id; render(); } }, p.label)),
    h("div", { class: "foot" }, h("a", { href: "/docs", target: "_blank" }, "API docs"), " · ",
      h("a", { href: "#", onclick: e => { e.preventDefault(); localStorage.removeItem("bridgeToken"); S.token = ""; boot(); } }, "Sign out")));
  const main = h("main");
  if (S.error) main.append(h("div", { class: "banner bad" }, "The saved configuration has a problem, so alerts are paused until it's fixed:\n" + S.error));
  page.render(main);

  const errBox = h("div", { class: "err" });
  const bar = h("div", { class: "savebar" + (dirty() ? " show" : "") },
    h("span", {}, "Unsaved changes"), errBox, h("span", { class: "spacer" }),
    h("button", { class: "btn", onclick: () => { S.config = JSON.parse(S.saved); render(); } }, "Discard"),
    h("button", { class: "btn primary", onclick: () => save(errBox) }, "Save & apply"));
  app.replaceChildren(h("div", { class: "layout" }, nav, main), bar);
  window.scrollTo(0, 0);
}

function screen(...kids) {
  document.getElementById("app").replaceChildren(h("div", { class: "center" }, h("div", { class: "panel" }, ...kids)));
}

function loginScreen(message) {
  const input = h("input", { type: "password", placeholder: "Access token", autocomplete: "current-password" });
  const err = h("div", { class: "result bad" }, message || "");
  const go = async e => {
    e.preventDefault();
    S.token = input.value.trim();
    localStorage.setItem("bridgeToken", S.token);
    boot();
  };
  screen(h("h1", {}, "LaMetric Bridge"), h("p", { class: "lead" }, "Enter the access token to manage the bridge."),
    h("form", { onsubmit: go }, input, h("div", { class: "row", style: "margin-top:12px" }, h("button", { class: "btn primary" }, "Sign in"))), err);
  input.focus();
}

function setupScreen() {
  const d = { token: randomToken(), timezone: "America/Vancouver", lametric_host: "", lametric_api_key: "" };
  const err = h("div", { class: "result bad" });
  screen(
    h("h1", {}, "Set up LaMetric Bridge"),
    h("p", { class: "lead" }, "First run: connect your clock and choose an access token. Everything else can be set up afterwards."),
    h("div", { class: "grid" },
      text(d, "lametric_host", "Clock IP address", { placeholder: "192.168.1.50", help: "LaMetric app → your device → Wi-Fi.", wide: true }),
      text(d, "lametric_api_key", "Clock API key", { help: 'developer.lametric.com → Devices.', wide: true }),
      text(d, "timezone", "Time zone", { wide: true }),
      text(d, "token", "Access token", { wide: true, help: "Save this somewhere: you'll need it to sign in here and to call the API." }),
    ),
    h("div", { class: "row", style: "margin-top:14px" }, h("button", { class: "btn primary", onclick: async () => {
      err.textContent = "";
      try {
        await api("POST", "/api/ui/setup", d);
        S.token = d.token; localStorage.setItem("bridgeToken", d.token);
        S.page = "clock"; location.hash = "clock";
        boot();
      } catch (e) { err.textContent = e.message; }
    } }, "Save & start")), err);
}

function randomToken() {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

async function boot() {
  try {
    const status = await api("GET", "/api/ui/status");
    if (status.needs_setup) return setupScreen();
    const r = await api("GET", "/api/ui/config");
    loadSaved(r);
    S.meta = await api("GET", "/api/ui/meta");
    render();
  } catch (e) {
    if (e.status === 401) return loginScreen(S.token ? "That token didn't work." : "");
    screen(h("h1", {}, "Can't reach the bridge"), h("p", { class: "result bad" }, e.message), h("button", { class: "btn", onclick: boot }, "Retry"));
  }
}

window.addEventListener("beforeunload", e => { if (dirty()) { e.preventDefault(); e.returnValue = ""; } });
window.addEventListener("hashchange", () => {
  const id = location.hash.slice(1);
  if (S.config && id !== S.page && PAGES.some(p => p.id === id)) { S.page = id; render(); }
});
boot();
