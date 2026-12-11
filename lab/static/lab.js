/* ==============================================================================
   THEME
   window.LabTheme: helpers every display shares.
   ============================================================================== */
/* VEE / LAB theme script: what every display shares from the theme.
   The colours themselves live in the token block at the top of lab.css; this code only reads them,
   so a script never carries a colour of its own. */
(function () {
  "use strict";

  const TONES = ["cyan", "violet", "green", "amber", "red", "muted"];

  /* The icons. One small inline drawing each; colour and size come from CSS (.icon, .icon-<name>).
     intelligence = a spark, mechanics = a cog, success = a tick, failed = a cross, silent = nothing sent. */
  const ICONS = {
    intelligence: `<path d="M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z"/>`,
    mechanics: `<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="6.5"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>`,
    success: `<circle cx="12" cy="12" r="9"/><path d="M7.8 12.4l3 3 5.4-6"/>`,
    failed: `<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>`,
    silent: `<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>`,
  };

  /* An icon as markup. The name is one of ICONS (anything else gives nothing). The drawing is labelled with
     its name for screen readers and as a tooltip. */
  function buildIcon(name) {
    if (!Object.prototype.hasOwnProperty.call(ICONS, name)) return "";
    return `<svg class="icon icon-${name}" viewBox="0 0 24 24" role="img" aria-label="${name}"><title>${name}</title>${ICONS[name]}</svg>`;
  }

  /* A colour token from lab.css as a plain value, for places CSS cannot reach (SVG strokes, canvases).
     readColor("cyan") gives the cyan token as a plain colour value. */
  function readColor(name) {
    const value = getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim();
    return value || "currentColor";
  }

  function escapeText(value) {
    return String(value ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  /* A chip (a small status or tag plate) as markup. The text is escaped; an unknown tone is cyan. */
  function buildChip(text, tone) {
    const name = TONES.includes(tone) ? tone : "cyan";
    const classes = name === "cyan" ? "chip" : "chip " + name;
    return `<span class="${classes}">${escapeText(text)}</span>`;
  }

  /* How a percentage reads on a HUD bar: "high" (green), "mid" (amber) or "low" (red). */
  function pickScoreTone(percent) {
    if (percent >= 90) return "high";
    if (percent >= 70) return "mid";
    return "low";
  }

  /* Play a CSS animation again by name, even when the class is already on the node. */
  function replayClass(node, name) {
    if (!node) return;
    node.classList.remove(name);
    void node.offsetWidth;                       // let the browser notice the class went away
    node.classList.add(name);
  }

  function isMotionReduced() {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  window.LabTheme = Object.freeze({ TONES, readColor, buildChip, buildIcon, pickScoreTone, replayClass, isMotionReduced });
})();

/* ==============================================================================
   SHELL
   window.LabShell: the Airlock, the screen, the key deck, the keyboard.
   ============================================================================== */
/* VEE / LAB shell: the Airlock, the screen, the key deck, and the keyboard.
   Apps draw only inside the screen and register themselves:
     LabShell.register({ id, mount(container), unmount() })
   Adding an app = a section in this file that registers it, a section in lab.css, and one line in APPS.
   The boot call sits at the very end of this file, once every app has registered. */
(() => {
  "use strict";

  /* Deck apps only (max three keys). Access Bay opens from the actor strip or A. */
  const DECK_APPS = [
    { id: "tracer", label: "Tracer" },
    { id: "calibration_bay", label: "Calibration Bay" },
    { id: "memory", label: "Memory" },
  ];
  const ACCESS_BAY = { id: "access_bay", label: "Access Bay" };

  const LS_TOKEN = "vee-lab-token";
  const LS_ACTOR = "vee-lab-actor";
  const SS_APP = "vee-lab-app";
  const SS_NAMES = "vee-lab-names";   // map of user id → live Telegram name for the acting user only

  const findById = (id) => document.getElementById(id);
  const el = {
    airlock: findById("airlock"), form: findById("airlockForm"), door: document.querySelector(".airlock-door"),
    input: findById("tokenInput"), enter: findById("enterBtn"), msg: findById("airlockMsg"),
    shell: findById("shell"), screen: findById("screen"), display: findById("display"), deck: findById("deck"),
    actorBtn: findById("actorBtn"), actorLabel: findById("actorLabel"),
    roleChips: findById("roleChips"), live: findById("live"), modalRoot: findById("modalRoot"), popoverRoot: findById("popoverRoot"),
    hintLast: findById("hintLast"),
  };

  const state = {
    token: sessionStorage.getItem(LS_TOKEN) || "",
    actor: null,        // { user_id, label, roles }
    actors: [],         // everyone an actor can be
    apps: DECK_APPS,    // deck keys only (arrows / 1–3)
    keys: [],           // the app keys in the middle of the deck, one per deck app
    glow: null,         // the bar that slides under the active app key
    logoutKey: null,    // the Logout button, off to the side of the app keys
    logoutTimer: 0,     // set while Logout is armed (waiting for a second L)
    active: -1,         // index on the deck, or -1 while Access Bay is open
    lastDeckIndex: 0,   // deck app to restore when leaving Access Bay
    offDeck: false,     // true while Access Bay fills the screen
    mounted: null,      // the app object currently drawn
    modal: null,
  };
  const registry = {};

  /* ---------------- small helpers apps share ---------------- */
  const escapeHtml = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fmt = {
    formatMs(v) { if (v == null) return "—"; return v >= 1000 ? (v / 1000).toFixed(2) + " s" : v + " ms"; },
    formatUsd(v) { return v == null ? "—" : "$" + Number(v).toFixed(6); },
    formatInt(v) { return v == null ? "—" : Number(v).toLocaleString(); },
    formatTime(iso) { if (!iso) return "—"; const d = new Date(iso); return d.toLocaleString([], { hour12: false, month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }); },
  };

  /* ---------------- talking to the Lab ---------------- */
  async function callApi(path, opts = {}) {
    const headers = new Headers(opts.headers || {});
    if (state.token) headers.set("Authorization", "Bearer " + state.token);
    if (state.actor && !opts.noActor) headers.set("X-Lab-User-Id", state.actor.user_id);
    const init = { ...opts, headers };
    if (opts.json !== undefined) { headers.set("Content-Type", "application/json"); init.body = JSON.stringify(opts.json); }
    delete init.json; delete init.noActor;
    const res = await fetch(path, init);
    if (res.status === 401) {
      logOut("That token no longer works. Enter it again.", "bad");
      throw new Error("locked");
    }
    return res;
  }

  /* Server-sent events with a bearer header (EventSource cannot send one). */
  function openStream(path, h) {
    const ctl = new AbortController();
    let closed = false;
    (async () => {
      try {
        const res = await callApi(path, { signal: ctl.signal, headers: { Accept: "text/event-stream" } });
        if (!res.ok) throw new Error("stream " + res.status);
        if (h.handleOpen) h.handleOpen();
        const reader = res.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let at;
          while ((at = buf.indexOf("\n\n")) >= 0) {
            const block = buf.slice(0, at); buf = buf.slice(at + 2);
            let name = "message", data = "";
            for (const line of block.split("\n")) {
              if (line.startsWith("event:")) name = line.slice(6).trim();
              else if (line.startsWith("data:")) data += line.slice(5).trim();
            }
            if (name === "lab" && data && h.handleMessage) h.handleMessage(JSON.parse(data));
          }
        }
        if (!closed && h.handleClose) h.handleClose();
      } catch (e) {
        if (!closed && e.name !== "AbortError" && e.message !== "locked" && h.handleError) h.handleError(e);
      }
    })();
    return { close() { closed = true; ctl.abort(); } };
  }

  async function downloadFile(path, filename) {
    const res = await callApi(path);
    if (!res.ok) throw new Error("download failed: " + res.status);
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  /* ---------------- status strip ---------------- */
  function readStoredNames() {
    try { return JSON.parse(sessionStorage.getItem(SS_NAMES) || "{}") || {}; }
    catch (e) { return {}; }
  }

  function rememberActorName(userId, name) {
    const names = readStoredNames();
    if (name) names[userId] = name; else delete names[userId];
    sessionStorage.setItem(SS_NAMES, JSON.stringify(names));
  }

  function readActorName(actor) {
    if (!actor) return "";
    const stored = readStoredNames()[actor.user_id];
    return (stored || actor.display_name || actor.label || "").trim();
  }

  function paintStrip() {
    const a = state.actor;
    const name = readActorName(a) || "no actor";
    el.actorLabel.textContent = name;                                      // text only: never HTML
    el.roleChips.innerHTML = a ? a.roles.map((r) => `<span class="role-chip ${escapeHtml(r)}">${escapeHtml(r)}</span>`).join(" ") : "";
    el.actorBtn.setAttribute("aria-label", a ? `Acting as ${name}, ${a.roles.join(" and ")}. Open the Access Bay` : "No actor. Open the Access Bay");
  }

  /* The actor in the bar opens Access Bay (off the deck). */
  el.actorBtn.addEventListener("click", () => { openAccessBay({ focus: true }); });

  function setActor(actor) {
    state.actor = actor || null;
    if (actor) sessionStorage.setItem(LS_ACTOR, actor.user_id); else sessionStorage.removeItem(LS_ACTOR);
    paintStrip();
  }

  /* Ask whoami for the live Telegram name and keep only the acting user's name in this tab. */
  async function loadActorName() {
    if (!state.actor) return;
    let res;
    try { res = await callApi("/api/whoami"); } catch (e) { return; }
    if (!res.ok || !state.actor) return;
    const body = await res.json();
    if (body.user_id !== state.actor.user_id) return;
    rememberActorName(body.user_id, body.display_name || null);
    state.actor = { ...state.actor, display_name: body.display_name || null };
    paintStrip();
  }

  async function fetchActorPage({ search, offset, limit, role }) {
    const params = new URLSearchParams({
      limit: String(limit || 25), offset: String(offset || 0), search: search || "",
    });
    if (role) params.set("role", role);
    const res = await callApi(`/api/actors?${params}`, { noActor: true });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Could not load actors");
    const body = await res.json();
    return { items: body.items, total: body.total };
  }

  async function loadActors() {
    // Kept for callers that still expect a short list; the Access Bay pages through fetchActorPage.
    const page = await fetchActorPage({ search: "", offset: 0, limit: 50 });
    state.actors = page.items;
    return state.actors;
  }

  async function resolveActor() {
    const saved = sessionStorage.getItem(LS_ACTOR);
    if (saved) {
      // A saved actor is checked with whoami, so we never load the whole roster just to boot.
      try {
        const res = await fetch("/api/whoami", {
          headers: { Authorization: "Bearer " + state.token, "X-Lab-User-Id": saved },
        });
        if (res.ok) {
          const body = await res.json();
          if (body.user_id === saved) {
            setActor({ user_id: body.user_id, label: body.label, roles: body.roles, display_name: body.display_name });
            rememberActorName(body.user_id, body.display_name || null);
            return;
          }
        }
      } catch (e) { /* fall through and pick a founder */ }
    }
    const founders = await fetchActorPage({ search: "", offset: 0, limit: 1, role: "founder" });
    const first = founders.items[0] || (await fetchActorPage({ search: "", offset: 0, limit: 1 })).items[0] || null;
    setActor(first);
  }

  async function refreshActor() {
    if (!state.actor) { await resolveActor(); return; }
    try {
      const res = await callApi("/api/whoami");
      if (res.ok) {
        const body = await res.json();
        setActor({ user_id: body.user_id, label: body.label, roles: body.roles, display_name: body.display_name });
        rememberActorName(body.user_id, body.display_name || null);
        return;
      }
    } catch (e) { /* fall through */ }
    await resolveActor();
  }

  /* ---------------- the Airlock ---------------- */
  function say(text, tone) {
    el.msg.textContent = text || "";
    el.msg.className = "airlock-msg" + (tone ? " " + tone : "");
  }

  function showAirlock(message, tone) {
    el.shell.hidden = true; el.airlock.hidden = false;
    el.input.value = ""; say(message, tone);
    el.input.focus();
  }

  function logOut(message, tone) {
    disarmLogout();
    closeModal();
    closePopovers();
    unmountCurrent();
    sessionStorage.removeItem(LS_TOKEN); sessionStorage.removeItem(LS_ACTOR); sessionStorage.removeItem(SS_APP); sessionStorage.removeItem(SS_NAMES);
    state.token = ""; state.actor = null; state.actors = []; state.active = -1;
    el.display.innerHTML = "";
    showAirlock(message || "Logged out. The Lab is locked.", tone || "");
  }

  el.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const typed = el.input.value;
    if (!typed.trim()) { say("Enter the access token.", "warn"); return; }
    el.enter.disabled = true; say("Checking…");
    try {
      const res = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: typed.trim() }) });
      if (res.ok) { state.token = typed.trim(); sessionStorage.setItem(LS_TOKEN, state.token); say(""); await openShell(); return; }
      if (res.status === 503) { say("Lab locked: LAB_ACCESS_TOKEN is not set on the server.", "warn"); return; }
      say("Access denied.", "bad");
      window.LabTheme.replayClass(el.door, "denied");
      el.input.select();
    } catch (err) {
      say("Cannot reach the Lab.", "warn");
    } finally { el.enter.disabled = false; }
  });

  /* ---------------- the deck ---------------- */
  function buildDeck() {
    el.deck.innerHTML = "";
    state.keys = [];
    const side = document.createElement("div"); side.className = "deck-side";       // balances Logout, so the app keys sit in the middle
    const keys = document.createElement("div"); keys.className = "deck-keys"; keys.setAttribute("role", "tablist"); keys.setAttribute("aria-label", "Lab apps");
    DECK_APPS.forEach((app, i) => {
      const b = document.createElement("button");
      b.className = "key"; b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", "false");
      b.dataset.app = app.id; b.style.setProperty("--i", String(i));
      b.innerHTML = `<i class="led"></i><span class="num">${i + 1}</span><span class="name">${escapeHtml(app.label)}</span>`;
      b.addEventListener("click", () => selectDeckApp(i, { focus: true }));
      keys.appendChild(b); state.keys.push(b);
    });
    state.glow = document.createElement("i"); state.glow.className = "deck-glow"; state.glow.setAttribute("aria-hidden", "true");
    keys.appendChild(state.glow);
    const end = document.createElement("div"); end.className = "deck-end";
    const out = document.createElement("button");
    out.className = "key logout"; out.type = "button"; out.dataset.logout = "1";
    out.innerHTML = `<i class="led"></i><span class="num">L L</span><span class="name">Logout</span>`;
    out.addEventListener("click", () => logOut());                  // a deliberate click is already a clear choice
    end.appendChild(out);
    el.deck.append(side, keys, end);
    state.logoutKey = out;
    el.hintLast.textContent = String(DECK_APPS.length);
  }

  function focusKey(i) {
    const key = state.keys[i];
    if (key) key.focus();
  }

  /* The glow bar slides under the active deck key. Hidden while Access Bay is open. */
  function moveGlow() {
    if (!state.glow) return;
    if (state.offDeck || state.active < 0) {
      state.glow.style.opacity = "0";
      return;
    }
    const key = state.keys[state.active];
    if (!key) return;
    state.glow.style.opacity = "1";
    state.glow.style.width = key.offsetWidth + "px";
    state.glow.style.transform = `translate(${key.offsetLeft}px, ${key.offsetTop + key.offsetHeight + 4}px)`;
    if (!state.glow.classList.contains("ready")) requestAnimationFrame(() => state.glow.classList.add("ready"));  // the first placement does not slide in
  }

  function paintDeckKeys() {
    state.keys.forEach((k, idx) => {
      const on = !state.offDeck && idx === state.active;
      k.classList.toggle("on", on);
      k.setAttribute("aria-selected", on ? "true" : "false");
    });
    moveGlow();
  }

  /* Logout from the keyboard takes two separate presses of L. The first arms it, the second does it. */
  const LOGOUT_ARM_MS = 4000;

  function armLogout() {
    clearTimeout(state.logoutTimer);
    state.logoutTimer = setTimeout(disarmLogout, LOGOUT_ARM_MS);
    state.logoutKey.classList.add("armed");
    state.logoutKey.querySelector(".name").textContent = "Press L again";
    el.live.textContent = "Press L again to log out. Any other key cancels.";
  }

  function disarmLogout() {
    clearTimeout(state.logoutTimer);
    state.logoutTimer = 0;
    if (!state.logoutKey) return;
    state.logoutKey.classList.remove("armed");
    state.logoutKey.querySelector(".name").textContent = "Logout";
  }

  /* ---------------- the screen ---------------- */
  function findApp(app) {
    const impl = registry[app.id];
    if (!impl) throw new Error(app.id + " did not register");
    return impl;
  }

  function unmountCurrent() {
    if (state.mounted && state.mounted.unmount) {
      try { state.mounted.unmount(); } catch (e) { console.error(e); }
    }
    state.mounted = null;
  }

  async function mountApp(app) {
    el.live.textContent = app.label + " selected";
    closePopovers();
    closeModal();
    unmountCurrent();
    el.display.innerHTML = "";
    window.LabTheme.replayClass(el.screen, "flicker");
    let impl;
    try { impl = findApp(app); }
    catch (e) {
      el.display.innerHTML = `<div class="empty" style="color:var(--red)">${escapeHtml(e.message)}</div>`;
      return;
    }
    const root = document.createElement("div");
    root.className = `app app-${app.id}`;
    el.display.appendChild(root);
    el.display.scrollTop = 0;
    state.mounted = impl;
    try { await impl.mount(root, shell); }
    catch (e) { console.error(e); root.innerHTML = `<div class="empty" style="color:var(--red)">${escapeHtml(app.label)} failed to open: ${escapeHtml(e.message)}</div>`; }
  }

  async function selectDeckApp(i, opts = {}) {
    if (i < 0 || i >= DECK_APPS.length) return;
    const app = DECK_APPS[i];
    if (opts.focus) focusKey(i);
    if (!state.offDeck && state.active === i && state.mounted) return;
    state.offDeck = false;
    state.active = i;
    state.lastDeckIndex = i;
    sessionStorage.setItem(SS_APP, app.id);
    paintDeckKeys();
    await mountApp(app);
  }

  async function openAccessBay(opts = {}) {
    if (state.offDeck && sessionStorage.getItem(SS_APP) === ACCESS_BAY.id && state.mounted) {
      if (opts.focus) el.actorBtn.focus();
      return;
    }
    if (!state.offDeck && state.active >= 0) state.lastDeckIndex = state.active;
    state.offDeck = true;
    state.active = -1;
    sessionStorage.setItem(SS_APP, ACCESS_BAY.id);
    paintDeckKeys();
    if (opts.focus) el.actorBtn.focus();
    await mountApp(ACCESS_BAY);
  }

  function leaveAccessBay() {
    if (!state.offDeck) return;
    selectDeckApp(Math.max(0, state.lastDeckIndex), { focus: true });
  }

  /* Kept for older call sites that still say selectApp(index). */
  async function selectApp(i, opts = {}) {
    return selectDeckApp(i, opts);
  }

  /* ---------------- modals (X-Ray Chamber and friends) ---------------- */
  function openModal({ title, tone, body, handleClose }) {
    closeModal();
    const back = document.activeElement;
    const box = document.createElement("div");
    box.className = "modal" + (tone ? " tone-" + tone : "");
    box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", title);
    const head = document.createElement("div");
    head.className = "modal-head";
    head.innerHTML = `<span class="title">${escapeHtml(title)}</span><span class="spacer"></span>`;
    const close = document.createElement("button");
    close.type = "button"; close.textContent = "Close · Esc"; close.addEventListener("click", closeModal);
    head.appendChild(close);
    const inner = document.createElement("div");
    inner.className = "modal-body"; inner.appendChild(body);
    box.append(head, inner);
    el.modalRoot.innerHTML = ""; el.modalRoot.appendChild(box); el.modalRoot.hidden = false;
    el.modalRoot.onclick = (e) => { if (e.target === el.modalRoot) closeModal(); };
    state.modal = { handleClose, back };
    close.focus();
  }

  function closeModal() {
    if (!state.modal) return;
    const { handleClose, back } = state.modal;
    state.modal = null;
    el.modalRoot.hidden = true; el.modalRoot.innerHTML = "";
    if (handleClose) handleClose();
    if (back && back.isConnected && back.focus) back.focus();
  }

  /* ---------------- the floating pick-list (combobox) ----------------
     One searchable list for every long choice. It floats in #popoverRoot, outside the screen, so no panel can
     clip it, and it opens upward when there is no room below. It asks the server for one page at a time, so a
     list of thousands costs no more than a list of thirty. Everything it shows is set as text. */
  const COMBO_DEBOUNCE_MS = 250;
  const COMBO_MAX_HEIGHT = 380;
  const openCombos = new Set();

  function closePopovers() { [...openCombos].forEach((c) => c.close()); }

  /* fetchPage({ search, offset, limit }) answers { items, total }. An item is
     { id, title, detail, chip: { text, tone }, text }: `text` is what the box shows once it is chosen. */
  function buildCombobox({ host, id, label, placeholder, noun, emptyText, pageSize, fetchPage, handleChoose }) {
    const size = pageSize || 30;
    const wrap = document.createElement("div");
    wrap.className = "combo";
    const input = document.createElement("input");
    input.type = "text"; input.id = id; input.className = "combo-input"; input.autocomplete = "off"; input.spellcheck = false;
    input.placeholder = placeholder || "";
    input.setAttribute("role", "combobox"); input.setAttribute("aria-label", label);
    input.setAttribute("aria-autocomplete", "list"); input.setAttribute("aria-haspopup", "listbox");
    input.setAttribute("aria-expanded", "false"); input.setAttribute("aria-controls", `${id}-list`);
    const caret = document.createElement("span");
    caret.className = "combo-caret"; caret.setAttribute("aria-hidden", "true");
    wrap.append(input, caret);
    host.appendChild(wrap);

    const pop = document.createElement("div");
    pop.className = "combo-pop";
    const list = document.createElement("div");
    list.className = "combo-items"; list.id = `${id}-list`; list.setAttribute("role", "listbox"); list.setAttribute("aria-label", label);
    const foot = document.createElement("div");
    foot.className = "combo-foot";
    const count = document.createElement("span");
    count.className = "combo-count";
    const more = document.createElement("button");
    more.type = "button"; more.className = "combo-more";
    foot.append(count, more);
    pop.append(list, foot);

    const c = { items: [], total: 0, search: "", chosen: null, active: -1, isOpen: false, loading: false, failed: "", ticket: 0, timer: 0 };
    const readChosenText = () => (c.chosen ? c.chosen.text || c.chosen.title : "");
    const checkHasMore = () => c.items.length < c.total;

    function paintFoot() {
      let text;
      if (c.failed) text = c.failed;
      else if (c.loading && !c.items.length) text = "Loading…";
      else if (!c.total) text = emptyText || "Nothing matches";
      else if (!checkHasMore()) text = `${fmt.formatInt(c.total)} ${noun}`;
      else text = `${fmt.formatInt(c.items.length)} of ${fmt.formatInt(c.total)} ${noun}`;
      count.textContent = text;
      count.classList.toggle("bad", !!c.failed);
      more.hidden = !checkHasMore() || !!c.failed;
      more.disabled = c.loading;
      more.textContent = `Show ${Math.min(size, c.total - c.items.length)} more`;
      if (!c.loading) el.live.textContent = text;
    }

    function setActive(i, opts = {}) {
      const before = list.children[c.active];
      if (before) { before.classList.remove("active"); before.setAttribute("aria-selected", "false"); }
      c.active = i;
      const now = list.children[i];
      if (now) {
        now.classList.add("active"); now.setAttribute("aria-selected", "true");
        input.setAttribute("aria-activedescendant", now.id);
        if (opts.scroll !== false) now.scrollIntoView({ block: "nearest" });
      } else input.removeAttribute("aria-activedescendant");
    }

    function buildOption(item, i) {
      const o = document.createElement("div");
      o.className = "combo-option"; o.id = `${id}-opt-${i}`; o.setAttribute("role", "option"); o.setAttribute("aria-selected", "false");
      if (c.chosen && c.chosen.id === item.id) o.classList.add("chosen");
      const title = document.createElement("span");
      title.className = "combo-title"; title.textContent = item.title;
      const detail = document.createElement("span");
      detail.className = "combo-detail";
      if (item.detail) { const d = document.createElement("span"); d.textContent = item.detail; detail.appendChild(d); }
      const chips = item.chips || (item.chip ? [item.chip] : []);
      chips.forEach((chip) => detail.insertAdjacentHTML("beforeend", LabTheme.buildChip(chip.text, chip.tone)));
      o.append(title, detail);
      o.addEventListener("mousedown", (e) => e.preventDefault());           // keep the cursor in the box
      o.addEventListener("click", () => chooseItem(i));
      o.addEventListener("mousemove", () => { if (c.active !== i) setActive(i, { scroll: false }); });
      return o;
    }

    function paintItems(from) {
      if (from === 0) list.textContent = "";
      for (let i = from; i < c.items.length; i++) list.appendChild(buildOption(c.items[i], i));
    }

    function placeList() {
      if (!c.isOpen) return;
      const r = wrap.getBoundingClientRect();
      const vw = document.documentElement.clientWidth, vh = window.innerHeight;
      const deckTop = (el.deck && el.deck.getBoundingClientRect().top) || vh;
      const width = Math.min(Math.max(r.width, 360), vw - 16);
      // Stay clear of the key deck so a click on Tracer / Calibration Bay / Access Bay still lands.
      const below = Math.max(0, Math.min(deckTop, vh) - r.bottom - 12);
      const above = r.top - 10;
      const up = below < 220 && above > below;                              // flip upward when the room below is short
      pop.style.width = width + "px";
      pop.style.left = Math.max(8, Math.min(r.left, vw - width - 8)) + "px";
      pop.style.maxHeight = Math.max(140, Math.min(COMBO_MAX_HEIGHT, up ? above : below)) + "px";
      pop.classList.toggle("up", up);
      if (up) { pop.style.top = "auto"; pop.style.bottom = (vh - r.top + 4) + "px"; }
      else { pop.style.bottom = "auto"; pop.style.top = (r.bottom + 4) + "px"; }
    }

    async function loadPage(append) {
      const ticket = ++c.ticket;
      c.loading = true; c.failed = "";
      paintFoot();
      let page;
      try { page = await fetchPage({ search: c.search, offset: append ? c.items.length : 0, limit: size }); }
      catch (e) {
        if (ticket !== c.ticket) return;
        c.loading = false; c.failed = e.message === "locked" ? "" : e.message || "Could not load";
        paintFoot();
        return;
      }
      if (ticket !== c.ticket || !c.isOpen) return;                         // a newer search, or a closed list, wins
      c.loading = false;
      const from = append ? c.items.length : 0;
      c.items = append ? c.items.concat(page.items) : page.items;
      c.total = page.total;
      paintItems(from);
      if (!append) {
        const at = c.chosen && !c.search ? c.items.findIndex((it) => it.id === c.chosen.id) : -1;
        setActive(c.items.length ? Math.max(0, at) : -1);
      }
      paintFoot();
      placeList();
    }

    function handleOutside(e) { if (!wrap.contains(e.target) && !pop.contains(e.target)) closeList(); }
    function handleScrollAway(e) { if (!pop.contains(e.target)) placeList(); }

    function openList() {
      if (c.isOpen) return;
      c.isOpen = true; c.search = ""; openCombos.add(api);
      el.popoverRoot.appendChild(pop);
      input.setAttribute("aria-expanded", "true"); wrap.classList.add("open");
      input.select();
      placeList();
      document.addEventListener("pointerdown", handleOutside, true);
      window.addEventListener("resize", placeList);
      window.addEventListener("scroll", handleScrollAway, true);
      loadPage(false);
    }

    function closeList(opts = {}) {
      if (!c.isOpen) return;
      c.isOpen = false; c.ticket++; clearTimeout(c.timer); openCombos.delete(api);
      pop.remove();
      input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); wrap.classList.remove("open");
      document.removeEventListener("pointerdown", handleOutside, true);
      window.removeEventListener("resize", placeList);
      window.removeEventListener("scroll", handleScrollAway, true);
      if (opts.restore !== false) input.value = readChosenText();           // a search that led nowhere is dropped
    }

    function chooseItem(i) {
      const item = c.items[i];
      if (!item) return;
      c.chosen = item;
      closeList({ restore: false });
      input.value = readChosenText();
      handleChoose(item);
    }

    input.addEventListener("focus", openList);
    input.addEventListener("click", openList);
    input.addEventListener("input", () => {
      if (!c.isOpen) openList();
      c.search = input.value.trim();
      clearTimeout(c.timer);
      c.timer = setTimeout(() => loadPage(false), COMBO_DEBOUNCE_MS);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!c.isOpen) { openList(); return; }
        const last = c.items.length - 1;
        if (e.key === "ArrowDown" && c.active === last && checkHasMore() && !c.loading) loadPage(true);
        setActive(Math.max(0, Math.min(last, c.active + (e.key === "ArrowDown" ? 1 : -1))));
      } else if ((e.key === "Home" || e.key === "End") && c.isOpen && c.items.length) {
        e.preventDefault();
        setActive(e.key === "Home" ? 0 : c.items.length - 1);
      } else if (e.key === "Enter" && c.isOpen && c.active >= 0) {
        e.preventDefault();
        chooseItem(c.active);
      } else if (e.key === "Escape" && c.isOpen) {
        e.preventDefault(); e.stopPropagation();                            // the first Esc closes the list, a second leaves the box
        closeList();
      } else if (e.key === "Tab") closeList();
    });
    list.addEventListener("scroll", () => {
      if (checkHasMore() && !c.loading && list.scrollTop + list.clientHeight >= list.scrollHeight - 40) loadPage(true);
    });
    more.addEventListener("click", () => { if (checkHasMore() && !c.loading) loadPage(true); });
    more.addEventListener("mousedown", (e) => e.preventDefault());

    const api = {
      input,
      get isOpen() { return c.isOpen; },
      close: closeList,
      setChosen(item) { c.chosen = item || null; if (!c.isOpen) input.value = readChosenText(); },
      refresh() { return c.isOpen ? loadPage(false) : Promise.resolve(); },
      destroy() { closeList({ restore: false }); wrap.remove(); },
    };
    return api;
  }

  /* ---------------- the keyboard ---------------- */
  const isTyping = (t) => !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);

  document.addEventListener("keydown", (e) => {
    if (!el.airlock.hidden) return;                       // the Airlock owns its keys
    if (state.modal) {                                    // the pop-up comes first
      if (e.key === "Escape") { e.preventDefault(); closeModal(); }
      else if (e.key === "Tab") {                         // keep Tab inside the pop-up
        const f = [...el.modalRoot.querySelectorAll("button, [href], input, select, textarea, summary, [tabindex]:not([tabindex='-1'])")];
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isTyping(e.target)) {                               // a text box keeps its arrows and digits
      if (e.key === "Escape") { e.target.blur(); }
      return;
    }
    if (e.key === "Escape" && state.offDeck) {
      e.preventDefault();
      leaveAccessBay();
      return;
    }
    if (e.key === "l" || e.key === "L") {                   // Logout: one press arms it, a second press does it
      e.preventDefault();
      if (e.repeat) return;                                 // a held key never counts as the second press
      if (state.logoutTimer) logOut(); else armLogout();
      return;
    }
    if (e.key === "a" || e.key === "A") {                   // Access Bay (off the deck)
      e.preventDefault();
      if (state.logoutTimer) disarmLogout();
      openAccessBay({ focus: true });
      return;
    }
    if (state.logoutTimer) disarmLogout();                  // any other key cancels it
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {  // arrows move between deck keys only
      e.preventDefault();
      const count = DECK_APPS.length;
      const from = state.offDeck ? state.lastDeckIndex : Math.max(0, state.active);
      selectDeckApp((from + (e.key === "ArrowRight" ? 1 : count - 1)) % count, { focus: true });
    } else if (/^[1-9]$/.test(e.key)) {
      const n = Number(e.key);
      if (n <= DECK_APPS.length) { e.preventDefault(); selectDeckApp(n - 1, { focus: true }); }
    }
  });

  window.addEventListener("resize", moveGlow);

  /* ---------------- opening and booting ---------------- */
  async function openShell() {
    el.airlock.hidden = true; el.shell.hidden = false;
    window.LabTheme.replayClass(el.screen, "power-on");
    setTimeout(() => el.screen.classList.remove("power-on"), 1000);
    try { await resolveActor(); } catch (e) { if (e.message !== "locked") say("Could not load an actor.", "warn"); return; }
    await loadActorName();
    if (!state.keys.length) buildDeck();
    const saved = sessionStorage.getItem(SS_APP);
    state.active = -1;
    if (saved === ACCESS_BAY.id) {
      await openAccessBay({ focus: true });
      return;
    }
    const wanted = DECK_APPS.findIndex((a) => a.id === saved);
    await selectDeckApp(wanted >= 0 ? wanted : 0, { focus: true });
  }

  async function boot() {
    buildDeck();
    if (!state.token) { showAirlock(""); return; }
    // A saved token is checked before anything opens; a stale one sends you back to the Airlock.
    try {
      const res = await fetch("/api/actors?limit=1", { headers: { Authorization: "Bearer " + state.token } });
      if (res.ok) { await openShell(); return; }
      if (res.status === 503) { showAirlock("Lab locked: LAB_ACCESS_TOKEN is not set on the server.", "warn"); return; }
      logOut("That token no longer works. Enter it again.", "bad");
    } catch (e) { showAirlock("Cannot reach the Lab.", "warn"); }
  }

  const shell = {
    register(app) { registry[app.id] = app; },
    callApi, openStream, downloadFile, escapeHtml, fmt, buildCombobox, fetchActorPage,
    get actor() { return state.actor; },
    get actors() { return state.actors; },
    get token() { return state.token; },
    setActor, refreshActor, loadActors, loadActorName, readActorName,
    openAccessBay,
    modal: { open: openModal, close: closeModal, get isOpen() { return !!state.modal; } },
    logOut,
    start: boot,
  };
  window.LabShell = shell;
})();

/* ==============================================================================
   TRACER
   Memory Portal, Vital Signs, Neural Spine, X-Ray.
   ============================================================================== */
/* Tracer: Memory Portal (pick a turn), Vital Signs, Neural Spine, X-Ray Chamber.
   Cyan marks mechanics, violet marks intelligence, red marks failure, amber marks a warning. */
(() => {
"use strict";

const { escapeHtml, fmt } = LabShell;

let root = null;
let combo = null;            // the Memory Portal's floating list
let selectedId = null;
let selectedSummary = null;  // the chosen message as the list knew it, shown while its detail loads
let detail = null;

const STATUS_TONE = {
  ok: "green", silent: "amber", validation_failed: "red", plan_failed: "red",
  send_failed: "red", inference_failed: "red", error: "red",
};
const STATUS_LABEL = {
  ok: "ok", silent: "silent", validation_failed: "bad decision", plan_failed: "write failed",
  send_failed: "send failed", inference_failed: "ai failed", error: "error",
};
const findInRoot = (sel) => root.querySelector(sel);
const buildChip = (status) => LabTheme.buildChip(STATUS_LABEL[status] || status, STATUS_TONE[status] || "muted");
/* The normal order of the operations, as the workflow runs them. A turn that stops early, or has nothing
   to write, skips some of them, and skipped operations are not recorded, so the spine works out what was
   skipped from this list. The names are the operation names exactly as traced. */
const OPERATION_ORDER = [
  "ingress_turn", "assemble_state", "infer_decision", "validate_decision",
  "execute_plan", "format_reply", "send_reply", "record_reply",
];
const FAILURE_EDGES = new Set(["validation_failed", "plan_failed", "send_failed", "inference_failed", "error"]);
const pickNodeTone = (op) => (op.kind === "intelligence" ? "violet" : "cyan");

/* ---------------- the page ---------------- */
const SHELL = `
<div class="app-head">
  <h2>Tracer</h2>
  <span class="spacer"></span>
  <button id="trRefresh" type="button">Refresh</button>
</div>
<div class="tracer-grid">
  <section class="panel portal" aria-label="Memory Portal">
    <div class="tabs"><b class="cap">Memory Portal</b><span class="cap-note">Search or pick a message to trace</span></div>
    <div class="portal-tools" id="trCombo"></div>
    <div class="portal-empty" id="trEmpty"></div>
  </section>
  <div class="stack">
    <section class="panel" aria-label="Vital Signs">
      <div class="tabs"><b class="cap">Vital Signs</b><span class="notes" id="trVitalId"></span></div>
      <div class="vitals" id="trVitals"></div>
    </section>
    <section class="panel" aria-label="Neural Spine">
      <div class="tabs"><b class="cap">Neural Spine</b>
        <span class="legend">${LabTheme.buildIcon("mechanics")}mechanics ${LabTheme.buildIcon("intelligence")}intelligence ${LabTheme.buildIcon("success")}success ${LabTheme.buildIcon("failed")}failed</span>
      </div>
      <div class="spine-wrap" id="trSpine"></div>
    </section>
  </div>
</div>`;

/* ---------------- loading ---------------- */
const TURN_PAGE_SIZE = 30;

function buildTurnItem(t) {
  const words = (t.preview || "(empty)").replace(/\s+/g, " ");
  const channel = (t.platform || "unknown").trim() || "unknown";
  return {
    id: t.id, title: words, detail: fmt.formatTime(t.started_at),
    chips: [
      { text: channel, tone: "cyan" },
      { text: STATUS_LABEL[t.status] || t.status, tone: STATUS_TONE[t.status] || "muted" },
    ],
    text: `${channel} · ${fmt.formatTime(t.started_at)} · ${words}`, turn: t,
  };
}

/* One page of the actor's messages, newest first, and how many there are in all for this search. */
async function fetchTurnPage({ search, offset, limit }) {
  const res = await LabShell.callApi(`/api/tracer/turns?limit=${limit}&offset=${offset}&search=${encodeURIComponent(search)}`);
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Could not load messages");
  const body = await res.json();
  return { items: body.turns.map(buildTurnItem), total: body.total };
}

/* Opening the Tracer, and Refresh: look at the newest message unless one is already on show. */
async function loadNewest({ keepSelection = false } = {}) {
  const note = findInRoot("#trEmpty");
  if (!LabShell.actor) {
    note.textContent = "No actor yet. Open the Access Bay and pick who is looking.";
    return;
  }
  let page;
  try { page = await fetchTurnPage({ search: "", offset: 0, limit: 1 }); }
  catch (e) {
    if (!root || e.message === "locked") return;
    note.textContent = e.message; note.className = "portal-empty bad";
    return;
  }
  if (!root) return;
  note.className = "portal-empty";
  if (!page.total) {
    note.textContent = "No messages yet. Send Vee a Telegram message and press Refresh.";
    selectTurn(null, null);
    return;
  }
  note.textContent = "";
  if (!(keepSelection && selectedId)) await selectTurn(page.items[0].id, page.items[0]);
}

async function selectTurn(id, item) {
  selectedId = id;
  selectedSummary = item ? item.turn : null;
  detail = null;
  if (combo) combo.setChosen(item || null);
  paintVitals();
  paintSpine();
  if (!id) return;
  let res;
  try { res = await LabShell.callApi(`/api/tracer/turns/${encodeURIComponent(id)}`); } catch (e) { return; }
  if (!root || selectedId !== id) return;
  if (!res.ok) { findInRoot("#trSpine").innerHTML = `<div class="empty" style="color:var(--red)">That turn is not available.</div>`; return; }
  detail = await res.json();
  paintVitals();
  paintSpine({ play: true });
}

/* ---------------- Vital Signs ---------------- */
function paintVitals() {
  const t = detail || selectedSummary;
  const box = findInRoot("#trVitals");
  findInRoot("#trVitalId").textContent = t ? t.id : "";
  if (!t) { box.innerHTML = `<div class="empty">Pick a turn.</div>`; return; }
  const buildVitalCell = (label, value, tone) => `<div class="vital"><span>${label}</span><b class="${tone || ""}">${value}</b></div>`;
  box.innerHTML =
    buildVitalCell("Total time", escapeHtml(fmt.formatMs(t.duration_ms))) +
    buildVitalCell("Status", buildChip(t.status)) +
    buildVitalCell("Tokens in", escapeHtml(fmt.formatInt(t.input_tokens)), "violet") +
    buildVitalCell("Tokens out", escapeHtml(fmt.formatInt(t.output_tokens)), "violet") +
    buildVitalCell("Cost", escapeHtml(fmt.formatUsd(t.cost_usd)), "violet") +
    buildVitalCell("Operations", escapeHtml(String(t.operation_count)));
}

/* ---------------- Neural Spine ---------------- */

/* The normal operations that did not run between two that did. `after` is null past the last one. */
function findSkipped(before, after, ran) {
  const from = OPERATION_ORDER.indexOf(before);
  const to = after ? OPERATION_ORDER.indexOf(after) : OPERATION_ORDER.length;
  if (from < 0 || to < 0 || to <= from) return [];
  return OPERATION_ORDER.slice(from + 1, to).filter((name) => !ran.has(name));
}

/* The line between two nodes. `state` is the colour of the path so far: ok (cyan), fail (red) or silent (amber). */
function buildLink({ state, edge, skipped, index }) {
  const tag = edge ? `<span class="tag">${escapeHtml(edge)}</span>` : "";
  const skip = skipped.length ? `<span class="skip">skipped: ${escapeHtml(skipped.join(", "))}</span>` : "";
  const bypass = skipped.length ? `<i class="bypass-line" aria-hidden="true"></i>` : "";
  const spoken = ["then", edge, skipped.length ? `skipping ${skipped.join(" and ")}` : ""].filter(Boolean).join(", ");
  return `<li class="link ${state}${skipped.length ? " bypass" : ""}" style="--i:${index}">${bypass}${tag}${skip}<span class="sr-only">${escapeHtml(spoken)}</span></li>`;
}

/* One operation as one row: indicators (type, then result), the name, the latency, and for intelligence
   the tokens in and out and the cost. The order of the operations is the order of the rows. */
function buildNode(op, state) {
  const failed = op.status === "error";
  const type = op.kind === "intelligence" ? "intelligence" : "mechanics";
  const result = failed ? "failed" : "success";
  const counted = op.input_tokens !== null && op.input_tokens !== undefined || op.output_tokens !== null && op.output_tokens !== undefined;
  const tokens = op.kind === "intelligence" && counted
    ? `<span class="tok">in ${escapeHtml(fmt.formatInt(op.input_tokens))} · out ${escapeHtml(fmt.formatInt(op.output_tokens))} · ${escapeHtml(fmt.formatUsd(op.cost_usd))}</span>`
    : "";
  return `<li class="op ${state}">
    <button type="button" class="node ${pickNodeTone(op)}${failed ? " failed" : ""}" data-seq="${op.seq}" aria-label="Open operation ${op.seq}, ${escapeHtml(op.name)}, ${type}, ${result}, in the X-Ray Chamber">
      <span class="bubble">${LabTheme.buildIcon(type)}</span>
      ${LabTheme.buildIcon(result)}
      <span class="name">${escapeHtml(op.name)}${op.truncated ? " " + LabTheme.buildChip("truncated", "amber") : ""}</span>
      <span class="lat">${escapeHtml(fmt.formatMs(op.duration_ms))}</span>
      ${tokens}
    </button>
  </li>`;
}

/* The end of a turn that did not finish with a reply: a marked terminal node. */
function buildEnd(label, state) {
  const silent = label === "silent";
  return `<li class="end ${state}">
    <span class="bubble">${LabTheme.buildIcon(silent ? "silent" : "failed")}</span>
    <span class="name">${silent ? "Vee stayed silent" : "Reply was not delivered"}</span>
  </li>`;
}

function paintSpine({ play = false } = {}) {
  const box = findInRoot("#trSpine");
  if (!detail) {
    box.innerHTML = selectedId ? `<div class="empty">Reading the spine…</div>` : `<div class="empty">Nothing selected.</div>`;
    return;
  }
  const ops = detail.operations || [];
  const ran = new Set(ops.map((o) => o.name));
  const taken = new Set(ops.map((o) => o.edge_in).filter(Boolean));
  const endings = (detail.path || []).filter((p) => !taken.has(p) && (p === "silent" || p === "send_failed"));
  const rows = [];
  let state = "ok";
  ops.forEach((op, i) => {
    if (i > 0) {
      if (op.edge_in && FAILURE_EDGES.has(op.edge_in)) state = "fail";   // from here on the path is the safe-text recovery
      rows.push(buildLink({ state, edge: op.edge_in, skipped: findSkipped(ops[i - 1].name, op.name, ran), index: i }));
    }
    rows.push(buildNode(op, state));
  });
  endings.forEach((label, i) => {
    state = label === "silent" ? "silent" : "fail";
    const skipped = i === 0 && ops.length ? findSkipped(ops[ops.length - 1].name, null, ran) : [];
    rows.push(buildLink({ state, edge: label, skipped, index: ops.length + i }));
    rows.push(buildEnd(label, state));
  });
  box.innerHTML = `<div class="spine-track"><i class="pulse" aria-hidden="true"></i><ol class="spine" aria-label="Operations, in the order they ran">${rows.join("")}</ol></div>`;
  if (play) LabTheme.replayClass(box.querySelector(".spine-track"), "play");   // one pulse down the rail
}

/* ---------------- X-Ray Chamber ---------------- */
/* The pop-up shows exactly three sections for an operation, in this order: Input, Logs, Output. */

/* A string that is itself a JSON object or array is expanded for inspection. */
function parseJsonText(text) {
  const raw = String(text).trim();
  if (!raw || (raw[0] !== "{" && raw[0] !== "[")) return undefined;
  try {
    const value = JSON.parse(raw);
    return value && typeof value === "object" ? value : undefined;
  } catch (_) {
    return undefined;
  }
}

/* Walk a value and turn JSON-looking strings into real objects/arrays so pretty-print is readable. */
function reviveJsonValue(value) {
  if (typeof value === "string") {
    const parsed = parseJsonText(value);
    return parsed !== undefined ? reviveJsonValue(parsed) : value;
  }
  if (Array.isArray(value)) return value.map(reviveJsonValue);
  if (value && typeof value === "object") {
    const out = {};
    Object.keys(value).forEach((k) => { out[k] = reviveJsonValue(value[k]); });
    return out;
  }
  return value;
}

function formatJsonCopy(value) {
  if (value === null || value === undefined) return "null";
  if (typeof value === "string") {
    const parsed = parseJsonText(value);
    return parsed !== undefined ? JSON.stringify(reviveJsonValue(parsed), null, 2) : value;
  }
  if (typeof value === "object") return JSON.stringify(reviveJsonValue(value), null, 2);
  return JSON.stringify(value, null, 2);
}

/* Indented JSON for inspection. Plain non-JSON strings stay as a full text block. */
function buildInspectableJson(value) {
  if (value === null || value === undefined) return `<span class="j-null">null</span>`;
  if (typeof value === "string") {
    const parsed = parseJsonText(value);
    if (parsed !== undefined) {
      return `<pre class="j-block j-pretty">${escapeHtml(JSON.stringify(reviveJsonValue(parsed), null, 2))}</pre>`;
    }
    return `<pre class="j-block">${escapeHtml(value)}</pre>`;
  }
  if (typeof value !== "object") return `<span class="j-num">${escapeHtml(String(value))}</span>`;
  return `<pre class="j-block j-pretty">${escapeHtml(JSON.stringify(reviveJsonValue(value), null, 2))}</pre>`;
}

function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
  const ta = document.createElement("textarea");
  ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  return Promise.resolve();
}

/* A rendered prompt: a list of { role, content } messages. Each is shown in full, as text. */
function isMessageList(value) {
  return Array.isArray(value) && value.length > 0
    && value.every((m) => m && typeof m === "object" && typeof m.role === "string" && typeof m.content === "string");
}

function buildMessageBlocks(messages) {
  return messages.map((m) => `<div class="xr-msg"><div class="xr-role">${LabTheme.buildChip(m.role, m.role === "system" ? "violet" : "cyan")}</div><pre class="j-block">${escapeHtml(m.content)}</pre></div>`).join("");
}

function buildLogLines(logs, error) {
  const lines = (Array.isArray(logs) ? logs : logs ? [logs] : []).map((l) => {
    if (typeof l === "string") {
      const parsed = parseJsonText(l);
      if (parsed !== undefined) {
        return `<li><pre class="j-block j-pretty">${escapeHtml(JSON.stringify(reviveJsonValue(parsed), null, 2))}</pre></li>`;
      }
      return `<li>${escapeHtml(l)}</li>`;
    }
    if (l && typeof l === "object") {
      return `<li><pre class="j-block j-pretty">${escapeHtml(JSON.stringify(reviveJsonValue(l), null, 2))}</pre></li>`;
    }
    return `<li>${escapeHtml(String(l))}</li>`;
  });
  if (error) lines.push(`<li class="err">error: ${escapeHtml(error)}</li>`);   // a failure's reason is the last line
  return lines.length ? `<ul class="xr-logs">${lines.join("")}</ul>` : "";
}

function buildSection({ title, html, copy, tone, truncated }) {
  const wrap = document.createElement("section");
  wrap.className = "xr-sec" + (tone ? " " + tone : "");
  wrap.dataset.section = title.toLowerCase();
  const head = document.createElement("div");
  head.className = "xr-head";
  head.innerHTML = `<span class="xr-title">${escapeHtml(title)}${truncated ? " " + LabTheme.buildChip("truncated", "amber") : ""}</span>`;
  const button = document.createElement("button");
  button.type = "button"; button.textContent = "Copy";
  button.addEventListener("click", async () => {
    await copyText(copy);
    button.textContent = "Copied"; setTimeout(() => (button.textContent = "Copy"), 1200);
  });
  if (html) head.appendChild(button);
  const body = document.createElement("div");
  body.className = "xr-body";
  body.innerHTML = html || `<span class="j-null">Nothing recorded</span>`;
  wrap.append(head, body);
  return wrap;
}

function isCut(value) {
  return !!value && typeof value === "object" && value.truncated === true;   // how a value that was cut to 64 KiB is saved
}

function openXRay(seq) {
  const op = (detail.operations || []).find((o) => o.seq === seq);
  if (!op) return;
  const has = (v) => v !== null && v !== undefined;
  const logsHtml = buildLogLines(op.logs, op.error);
  const body = document.createElement("div");
  body.className = "xray";
  body.append(
    buildSection({
      title: "Input",
      html: has(op.input) ? (isMessageList(op.input) ? buildMessageBlocks(op.input) : buildInspectableJson(op.input)) : "",
      copy: isMessageList(op.input) ? op.input.map((m) => `[${m.role}]\n${m.content}`).join("\n\n") : formatJsonCopy(op.input),
      truncated: isCut(op.input),
    }),
    buildSection({
      title: "Logs",
      html: logsHtml,
      copy: [...(Array.isArray(op.logs) ? op.logs : []), ...(op.error ? [`error: ${op.error}`] : [])].join("\n"),
      tone: op.error ? "red" : "",
    }),
    buildSection({
      title: "Output",
      html: has(op.output) ? buildInspectableJson(op.output) : "",
      copy: formatJsonCopy(op.output),
      tone: op.kind === "intelligence" ? "violet" : "",
      truncated: isCut(op.output),
    }),
  );
  const tone = op.status === "error" ? "failure" : op.kind === "intelligence" ? "intelligence" : "";
  LabShell.modal.open({ title: `X-Ray Chamber · ${String(op.seq).padStart(2, "0")} ${op.name}`, tone, body });
}

/* ---------------- wiring ---------------- */
LabShell.register({
  id: "tracer",
  async mount(container) {
    root = container;
    root.innerHTML = SHELL;
    selectedId = null; selectedSummary = null; detail = null;
    combo = LabShell.buildCombobox({
      host: findInRoot("#trCombo"), id: "trPick", label: "Message to trace", placeholder: "Search or pick a message",
      noun: "messages", emptyText: "No message matches", pageSize: TURN_PAGE_SIZE,
      fetchPage: fetchTurnPage, handleChoose: (item) => selectTurn(item.id, item),
    });
    findInRoot("#trRefresh").addEventListener("click", async () => {
      await Promise.all([combo.refresh(), loadNewest({ keepSelection: true })]);
    });
    findInRoot("#trSpine").addEventListener("click", (e) => {
      const b = e.target.closest("button.node");
      if (b && detail) openXRay(Number(b.dataset.seq));
    });
    paintVitals();
    await loadNewest();
  },
  unmount() {
    if (combo) combo.destroy();
    combo = null; root = null; detail = null; selectedSummary = null;
  },
});
})();

/* ==============================================================================
   CALIBRATION BAY
   The experiment console.
   ============================================================================== */
/* Calibration Bay: the experiment console, drawn inside the shell screen. */
(() => {
"use strict";

let root = null;
let unmounted = true;
let lastParams = null;
const findInRoot = (id) => root.querySelector("#" + id);
let meta = null, experiment = null, selected = null, tab = "judge", es = null, streamBuf = "";

const gateKeys = [
  ["strict_pass_rate", "Strict Pass"],
  ["weighted_accuracy", "Weighted Acc"],
  ["json_validity", "JSON Valid"],
  ["schema_validity", "Schema Valid"],
];
const contractKeys = [
  ["judgement", "Judge"],
  ["plan_f1", "Plan"],
  ["say", "Say"],
];
const opsKeys = [
  ["p50_latency_s", "P50 latency"],
  ["avg_tokens_per_sec", "Avg tok/s"],
  ["total_cost_usd", "Est. cost"],
];

function isPct(key) {
  return String(key).includes("rate")
    || ["weighted_accuracy", "json_validity", "schema_validity", "judgement", "plan_f1", "say"].includes(key);
}

function formatValue(v, key) {
  if (isPct(key) && (v == null || v === "")) return "0%";
  if (v == null || v === "") return "—";
  if (key && key.includes("cost")) return "$" + Number(v).toFixed(6);
  if (key && key.includes("latency")) return Number(v).toFixed(2) + "s";
  if (typeof v === "number") return (v % 1 ? v.toFixed(1) : v) + (isPct(key) ? "%" : "");
  return v;
}

function classifyFailure(run) {
  const ev = run.evaluation || {};
  if (ev.fail_kind) return ev.fail_kind;
  if ((run.status || "").toUpperCase() === "PASS" || (ev.gates || {}).strict_pass) return "pass";
  const err = String(run.error || ev.json_error || "").toLowerCase();
  if (/timeout|timed out|exceeded/.test(err)) return "timeout";
  if (/connection|connecterror|network|dns|name or service/.test(err)) return "connection";
  if (/truncated|finish_reason=/.test(err)) return "truncated";
  if (!(run.raw_response || "").trim()) return "empty";
  if (ev.gates && ev.gates.json_valid === false) return "invalid_json";
  if (ev.gates && ev.gates.schema_valid === false) return "schema";
  return "scoring";
}

function labelFailure(kind) {
  return {
    pass: "—",
    connection: "connection",
    timeout: "timeout",
    empty: "empty",
    invalid_json: "bad json",
    schema: "schema",
    truncated: "truncated",
    scoring: "scoring",
    close: "close",
  }[kind] || kind || "—";
}

function pickColor(status) {
  return {pass:"var(--green)", fail:"var(--red)", variant:"var(--cyan)", amber:"var(--amber)"}[status] || "var(--muted)";
}

const SCENARIO_FIELDS = [
  "Current message",
  "Recent conversation",
  "Progress Memory",
  "Current date and time",
  "This calendar week (current week)",
  "Last calendar week (previous week)",
];

function unwrapMessage(value) {
  const t = String(value || "").trim();
  const m = t.match(/^"([\s\S]*)"$/);
  return m ? m[1] : t;
}

function readCurrentMessageInput() {
  const el = findInRoot("currentMessage");
  return el ? el.value : "";
}

function parseConversation(value) {
  const raw = String(value || "").trim();
  if (!raw || raw === "(none)") return [];
  const utterances = [];
  for (const line of raw.split(/\n/)) {
    const m = line.match(/^(Founder|Vee)\s*:\s*(.*)$/i);
    if (m) {
      utterances.push({ who: m[1].toLowerCase() === "vee" ? "vee" : "founder", text: m[2] });
    } else if (utterances.length && line.trim()) {
      utterances[utterances.length - 1].text += (utterances[utterances.length - 1].text ? " " : "") + line.trim();
    }
  }
  const turns = [];
  for (const u of utterances) {
    if (!turns.length || u.who === "founder") turns.push({ lines: [u] });
    else turns[turns.length - 1].lines.push(u);
  }
  return turns;
}

function renderConversation(value) {
  const turns = parseConversation(value);
  const body = turns.length
    ? turns.map((t) => {
        const rows = t.lines.map((u) => {
          const prompt = u.who === "vee" ? "> vee" : "% founder";
          return `<div class="term-row ${u.who}"><span class="prompt">${prompt}</span><span class="blob">${escapeHtml(u.text)}</span></div>`;
        }).join("");
        return `<div class="term-turn"><div class="term-q">?</div>${rows}</div>`;
      }).join("")
    : `<div class="term-idle">? idle — no recent turns</div>`;
  return `<div class="term"><div class="term-chrome"><span>tty / recent</span><span>${turns.length ? "live" : "empty"}</span></div><div class="term-scroll">${body}</div></div>`;
}

function renderScenario(text) {
  const src = String(text || "");
  const parts = [];
  for (let i = 0; i < SCENARIO_FIELDS.length; i++) {
    const name = SCENARIO_FIELDS[i];
    const next = SCENARIO_FIELDS[i + 1];
    const start = src.indexOf(name + ":");
    if (start === -1) continue;
    const from = start + name.length + 1;
    const end = next ? src.indexOf(next + ":", from) : src.length;
    const value = src.slice(from, end < 0 ? src.length : end).trim();
    parts.push({ name, value });
  }
  const el = findInRoot("scenarioContext");
  if (!parts.length) {
    el.innerHTML = `<div class="scenario-cell"><pre>${escapeHtml(src) || "No scenario loaded."}</pre></div>`;
    return;
  }
  el.innerHTML = parts.map((p) => {
    const extra = p.name === "Progress Memory" ? " memory" : "";
    let body;
    if (p.name === "Current message") {
      body = `<textarea id="currentMessage" rows="3" spellcheck="false">${escapeHtml(unwrapMessage(p.value))}</textarea>
        <div class="notes edit-hint">Editable. Run Experiment sends this as the current message. Plate, recent turns, and clock stay with the scenario.</div>`;
    } else if (p.name === "Recent conversation") {
      body = renderConversation(p.value);
    } else {
      body = `<pre>${escapeHtml(p.value)}</pre>`;
    }
    return `<div class="scenario-cell${extra}"><span class="score-label">${escapeHtml(p.name)}</span>${body}</div>`;
  }).join("");
  startTermAutoScroll(el.querySelector(".term-scroll"));
}

let termScrollTimer = 0;

function startTermAutoScroll(el) {
  clearInterval(termScrollTimer);
  termScrollTimer = 0;
  if (!el) return;
  const measureOverflow = () => Math.max(0, el.scrollHeight - el.clientHeight);
  let dir = 1;
  let holdUntil = 0;
  let last = performance.now();
  const speed = 24;
  const pause = 900;
  el.scrollTop = 0;
  termScrollTimer = setInterval(() => {
    if (!el.isConnected) {
      clearInterval(termScrollTimer);
      termScrollTimer = 0;
      return;
    }
    const now = performance.now();
    const dt = Math.min(0.12, (now - last) / 1000);
    last = now;
    const limit = measureOverflow();
    if (limit <= 1 || now < holdUntil) return;
    el.scrollTop += dir * speed * dt;
    if (dir > 0 && el.scrollTop >= limit - 0.5) {
      el.scrollTop = limit;
      dir = -1;
      holdUntil = now + pause;
    } else if (dir < 0 && el.scrollTop <= 0.5) {
      el.scrollTop = 0;
      dir = 1;
      holdUntil = now + pause;
    }
  }, 50);
}

function buildMetricCells(keys, m) {
  return keys.map(([k,l]) => `<div class="metric"><span>${l}</span><b>${formatValue(m[k], k)}</b></div>`).join("");
}

function pickTone(v) {
  if (v == null || v === "") return "idle";
  return LabTheme.pickScoreTone(v);
}

function buildContractCards(m) {
  return contractKeys.map(([k,l]) => {
    const v = m[k];
    const pct = typeof v === "number" ? Math.max(0, Math.min(100, v)) : 0;
    return `<div class="score-card">
      <div class="score-head"><span class="score-label">${l}</span><b class="score-val">${formatValue(v, k)}</b></div>
      <div class="hud-track ${pickTone(v)}"><i class="hud-fill" style="width:${pct}%"></i></div>
      <div class="hud-scale"><span>0</span><span>25</span><span>50</span><span>75</span><span>100</span></div>
    </div>`;
  }).join("");
}

async function boot() {
  meta = await (await LabShell.callApi("/api/meta")).json();
  findInRoot("model").textContent = (meta.model || "").replace("Qwen/", "");
  findInRoot("scenario").textContent = meta.scenario;
  findInRoot("notes").textContent = (meta.notes || []).join(" ");
  fillScenarios(meta);
  renderScenario(readSelectedFixture());
  findInRoot("mock").checked = meta.mock_default;
  if (meta.defaults) {
    findInRoot("runs").value = meta.defaults.runs;
    findInRoot("temp").value = meta.defaults.temperature;
    findInRoot("timeout").value = meta.defaults.timeout_s;
    findInRoot("inRate").value = meta.defaults.input_rate;
    findInRoot("outRate").value = meta.defaults.output_rate;
  }
  bindParams();
  const saved = localStorage.getItem("vee-lab-id");
  let current = meta.current;
  if (saved && (!current || current.id !== saved)) {
    const extra = await LabShell.callApi("/api/experiments/" + saved).then(r => r.ok ? r.json() : null);
    if (extra && extra.status === "running") current = extra;
  }
  if (current && current.id) {
    experiment = current;
    localStorage.setItem("vee-lab-id", current.id);
    const sid = current.settings && current.settings.scenario;
    if (sid && [...findInRoot("scenarioSelect").options].some(o => o.value === sid)) {
      findInRoot("scenarioSelect").value = sid;
    }
    findInRoot("scenarioSelect").onchange();
    const override = current.settings && current.settings.message;
    if (override && findInRoot("currentMessage")) findInRoot("currentMessage").value = override;
    render();
    if (current.status === "running") connect(current.id);
    else setConn(true, current.status);
  } else {
    render();
    setConn(true, "idle");
  }
}

function setConn(ok, status) {
  findInRoot("conn").textContent = ok ? "connected" : "offline";
  findInRoot("connDot").className = "dot" + (status === "running" ? " run" : ok ? " on" : "");
  findInRoot("expStatus").textContent = status || "idle";
}

function updateParamsPreview() {
  const mock = findInRoot("mock").checked ? "MOCK" : "LIVE";
  const reason = findInRoot("reasoning").checked ? " · REASON" : "";
  findInRoot("paramsPreview").textContent =
    `${findInRoot("runs").value} REQ · T ${findInRoot("temp").value} · ${findInRoot("timeout").value}S · ${mock}${reason}`;
}

function bindParams() {
  const el = findInRoot("params");
  if (localStorage.getItem("vee-lab-params-open") === "0") el.removeAttribute("open");
  else el.setAttribute("open", "");
  el.addEventListener("toggle", () => {
    localStorage.setItem("vee-lab-params-open", el.open ? "1" : "0");
  });
  el.addEventListener("input", updateParamsPreview);
  el.addEventListener("change", updateParamsPreview);
  updateParamsPreview();
}

function fillScenarios(meta) {
  const sel = findInRoot("scenarioSelect");
  const rows = meta.scenarios || [];
  const ids = new Set(rows.map(s => s.id));
  const preferred = (meta.current && meta.current.settings && meta.current.settings.scenario)
    || (meta.defaults && meta.defaults.scenario)
    || (rows[0] && rows[0].id);
  const current = ids.has(preferred)
    ? preferred
    : ((meta.defaults && ids.has(meta.defaults.scenario) && meta.defaults.scenario) || (rows[0] && rows[0].id));
  const labels = {"brain-dump": "Brain-dump", "remembering": "Remembering"};
  const groups = [];
  const byFamily = {};
  for (const s of rows) {
    const fam = s.family || "other";
    if (!byFamily[fam]) {
      byFamily[fam] = [];
      groups.push(fam);
    }
    byFamily[fam].push(s);
  }
  sel.innerHTML = groups.map(fam => {
    const opts = byFamily[fam].map(s => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.title)}</option>`).join("");
    return `<optgroup label="${escapeHtml(labels[fam] || fam)}">${opts}</optgroup>`;
  }).join("");
  if (current) sel.value = current;
  sel.onchange = () => {
    const row = rows.find(s => s.id === sel.value);
    findInRoot("scenario").textContent = row ? row.title : sel.value;
    renderScenario(row ? row.fixture : "");
    syncScenarioChips();
  };
  sel.onchange();
}

function readActiveScenarioTitle() {
  const sid = (experiment && experiment.settings && experiment.settings.scenario) || (findInRoot("scenarioSelect") && findInRoot("scenarioSelect").value);
  const row = ((meta && meta.scenarios) || []).find(s => s.id === sid);
  return (row && row.title) || sid || "—";
}

function syncScenarioChips() {
  const title = readActiveScenarioTitle();
  const tel = findInRoot("telemetryScenario");
  const prog = findInRoot("progressScenario");
  if (tel) tel.textContent = title;
  if (prog) prog.textContent = title;
}

function readSelectedFixture() {
  const rows = (meta && meta.scenarios) || [];
  const row = rows.find(s => s.id === findInRoot("scenarioSelect").value);
  return (row && row.fixture) || (meta && meta.fixture) || "";
}

function readSettings() {
  return {
    runs: Number(findInRoot("runs").value),
    temperature: Number(findInRoot("temp").value),
    timeout_s: Number(findInRoot("timeout").value),
    input_rate: Number(findInRoot("inRate").value),
    output_rate: Number(findInRoot("outRate").value),
    json_mode: findInRoot("jsonMode").value,
    reasoning: findInRoot("reasoning").checked,
    mock: findInRoot("mock").checked,
    scenario: findInRoot("scenarioSelect").value,
    message: readCurrentMessageInput(),
  };
}

async function run(force) {
  const body = {...readSettings(), force: !!force};
  const res = await LabShell.callApi("/api/experiments", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) { alert(data.detail || "cannot start"); return; }
  experiment = data; selected = null; streamBuf = "";
  localStorage.setItem("vee-lab-id", data.id);
  render(); connect(data.id);
}

async function stop() {
  if (!experiment) return;
  await LabShell.callApi(`/api/experiments/${experiment.id}/stop`, {method:"POST"});
}

function resetView() {
  if (es) es.close();
  experiment = null; selected = null; streamBuf = "";
  localStorage.removeItem("vee-lab-id");
  render(); setConn(true, "idle"); findInRoot("stream").textContent = "";
}

function connect(id) {
  if (es) es.close();
  streamBuf = "";
  es = LabShell.openStream(`/api/experiments/${id}/events`, {
    handleOpen: () => setConn(true, (experiment && experiment.status) || "running"),
    handleError: () => {
      setConn(false, "reconnecting");
      // The stream ends on its own when an experiment finishes; if it broke mid-run, try again.
      setTimeout(() => {
        if (!unmounted && experiment && experiment.id === id && experiment.status === "running") connect(id);
      }, 2000);
    },
    handleMessage: (msg) => {
      if (unmounted) return;
      if (msg.type === "snapshot" && msg.experiment) { experiment = msg.experiment; streamBuf = msg.stream || ""; }
      if (msg.type === "started") experiment = msg.experiment;
      if (msg.type === "stream") { streamBuf += msg.delta; findInRoot("stream").textContent = streamBuf; findInRoot("streamNote").textContent = "streaming (unscored)"; }
      if (msg.type === "run_completed") {
        streamBuf = "";
        findInRoot("streamNote").textContent = "run complete";
        if (!experiment.runs) experiment.runs = [];
        const i = experiment.runs.findIndex(r => r.run_number === msg.run.run_number);
        if (i >= 0) experiment.runs[i] = msg.run; else experiment.runs.push(msg.run);
        experiment.metrics = msg.metrics;
        selected = msg.run;
      }
      if (msg.type === "finished") {
        experiment = msg.experiment || experiment;
        if (experiment) experiment.status = msg.status;
      }
      render();
    },
  });
}

function render() {
  const running = experiment && experiment.status === "running";
  findInRoot("runBtn").disabled = !!running;
  findInRoot("stopBtn").disabled = !running;
  const sid = experiment && experiment.settings && experiment.settings.scenario;
  const srow = ((meta && meta.scenarios) || []).find(s => s.id === sid);
  if (srow) findInRoot("scenario").textContent = srow.title;
  syncScenarioChips();
  const m = (experiment && experiment.metrics) || {};
  findInRoot("metricsGates").innerHTML = buildMetricCells(gateKeys, m);
  findInRoot("metricsContract").innerHTML = buildContractCards(m);
  findInRoot("metricsOps").innerHTML = buildMetricCells(opsKeys, m);
  const runs = (experiment && experiment.runs) || [];
  const total = (experiment && experiment.settings && experiment.settings.runs) || Number(findInRoot("runs").value);
  const done = runs.filter(r => r.evaluation).length;
  const n = experiment ? String(experiment.number).padStart(2,"0") : "—";
  const pct = total ? Math.round(100 * done / total) : 0;
  findInRoot("progressLabel").textContent = experiment ? `Experiment ${n}  ${running ? "Running" : (experiment.status||"")}  ${done} / ${total}` : "No experiment";
  findInRoot("progressPct").textContent = String(pct).padStart(2, "0") + "%";
  findInRoot("bar").style.width = pct + "%";
  findInRoot("progressPanel").classList.toggle("live", !!running);
  setConn(true, experiment ? experiment.status : "idle");
  findInRoot("runsBody").innerHTML = runs.map(r => {
    const ev = r.evaluation || {};
    const lat = (ev.latency || {}).total_s;
    const tok = ((ev.usage||{}).input_tokens||0) + ((ev.usage||{}).output_tokens||0);
    const cost = (ev.usage||{}).cost_usd;
    const on = selected && selected.run_number === r.run_number ? "active" : "";
    const kind = classifyFailure(r);
    return `<tr class="${on}" data-run="${r.run_number}">
      <td>${String(r.run_number).padStart(2,"0")}</td>
      <td class="${(r.status||"").toLowerCase()}" title="${escapeHtml(r.error||(ev.json_error||""))}">${r.status||"—"}</td>
      <td class="cause ${kind}" title="${escapeHtml(r.error||(ev.json_error||""))}">${labelFailure(kind)}</td>
      <td>${formatValue((ev.scores||{}).overall, "weighted_accuracy")}</td>
      <td>${lat == null ? "—" : lat.toFixed(2)+"s"}</td>
      <td>${(ev.usage||{}).input_tokens == null && (ev.usage||{}).output_tokens == null ? "—" : tok}</td>
      <td>${cost == null ? "—" : "$"+Number(cost).toFixed(6)}</td></tr>`;
  }).join("") || `<tr><td colspan="7" class="notes">No requests yet</td></tr>`;
  drawCharts(runs);
  if (selected) showInspector(selected);
  findInRoot("stream").textContent = streamBuf;
}

function showInspector(run) {
  const ev = run.evaluation || {};
  const parsed = ev.parsed;
  if (tab === "raw") {
    findInRoot("inspector").innerHTML = `<pre>${highlightSyntax(run.raw_response || "")}</pre>`;
    return;
  }
  if (tab === "eval") {
    const all = [...(ev.checks||{}).judge||[], ...(ev.checks||{}).plan||[], ...(ev.checks||{}).say||[]];
    const top = (run.error || ev.json_error) ? `<div class="chk"><i style="background:var(--red)"></i><div><b>Run error</b><div class="notes">${escapeHtml(run.error || ev.json_error)}</div></div></div>` : "";
    findInRoot("inspector").innerHTML = top + renderChecks(all) + (ev.schema_errors||[]).map(s => `<div class="chk"><i style="background:var(--red)"></i><div>${escapeHtml(s)}</div></div>`).join("");
    return;
  }
  if (tab === "judge") findInRoot("inspector").innerHTML = renderBlock("JUDGE", parsed && parsed.judge) + renderChecks((ev.checks||{}).judge||[]);
  if (tab === "plan") findInRoot("inspector").innerHTML = renderBlock("PLAN", parsed && parsed.plan) + renderChecks((ev.checks||{}).plan||[]);
  if (tab === "say") findInRoot("inspector").innerHTML = renderBlock("SAY", parsed && parsed.say) + renderChecks((ev.checks||{}).say||[]);
}

function renderChecks(list) {
  if (!list.length) return `<div class="notes">No checks (invalid JSON or in-flight).</div>`;
  return list.map(c => `<div class="chk"><i style="background:${pickColor(c.status)}"></i>
    <div><b>${escapeHtml(c.label)}</b> <span class="notes">${c.status}</span><div class="notes">${escapeHtml(c.explanation)}</div>
    <div class="notes">expected: ${escapeHtml(JSON.stringify(c.expected))}</div>
    <div class="notes">actual: ${escapeHtml(JSON.stringify(c.actual))}</div></div></div>`).join("");
}

function renderBlock(title, obj) {
  if (!obj) return `<div class="notes">No parsed ${title}.</div>`;
  return `<pre>${highlightSyntax(JSON.stringify(obj, null, 2))}</pre>`;
}

function highlightSyntax(text) {
  return escapeHtml(text).replace(/"([^"]+)"(\s*:)/g, '<span class="k">"$1"</span>$2')
    .replace(/: "([^"]*)"/g, ': <span class="s">"$1"</span>');
}
function escapeHtml(s) { return String(s ?? "").replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c])); }

function drawCharts(runs) {
  const evs = runs.map(r => r.evaluation).filter(Boolean);
  const acc = evs.map(e => e.scores.overall);
  const lat = evs.map(e => (e.latency||{}).total_s || 0);
  const cost = [];
  evs.reduce((s,e) => { const n = s + ((e.usage||{}).cost_usd || 0); cost.push(n); return n; }, 0);
  const tok = evs.map(e => ((e.usage||{}).input_tokens||0)+((e.usage||{}).output_tokens||0));
  const pass = evs.filter(e => e.gates.strict_pass).length;
  const fail = evs.length - pass;
  findInRoot("charts").innerHTML = [
    drawLine("Accuracy", acc, LabTheme.readColor("cyan")),
    drawLine("Latency s", lat, LabTheme.readColor("text")),
    drawLine("Cost Σ", cost, LabTheme.readColor("blue")),
    drawLine("Tokens", tok, LabTheme.readColor("green")),
    drawBars("Pass / Fail", pass, fail),
  ].join("");
}

function drawLine(title, values, color) {
  const w=220,h=88,p=8;
  if (!values.length) return `<div><div class="notes">${title}</div><svg class="chart"></svg></div>`;
  const max = Math.max(...values, 0.001);
  const pts = values.map((v,i) => {
    const x = p + (i/(Math.max(values.length-1,1)))*(w-2*p);
    const y = h-p - (v/max)*(h-2*p);
    return x+","+y;
  }).join(" ");
  return `<div><div class="notes">${title}</div><svg class="chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><polyline fill="none" stroke="${color}" stroke-width="1.6" points="${pts}"/></svg></div>`;
}
function drawBars(title, pass, fail) {
  const t = pass+fail || 1;
  return `<div><div class="notes">${title}</div><svg class="chart" viewBox="0 0 220 88">
    <rect x="20" y="${88-70*(pass/t)}" width="70" height="${70*(pass/t)}" fill="${LabTheme.readColor("green")}"/>
    <rect x="120" y="${88-70*(fail/t)}" width="70" height="${70*(fail/t)}" fill="${LabTheme.readColor("red")}"/></svg></div>`;
}

async function exportFile(kind) {
  if (!experiment) return;
  const url = `/api/experiments/${experiment.id}/export.${kind}`;
  if (kind === "csv") { await LabShell.downloadFile(url, `vee-lab-${experiment.id}.csv`); return; }
  const data = await (await LabShell.callApi(url)).json();
  const blob = new Blob([JSON.stringify(data, null, 2)], {type:"application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `vee-lab-${experiment.id}.json`;
  a.click();
}

function bind() {
  findInRoot("runsBody").addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-run]");
    if (!row) return;
    selected = ((experiment && experiment.runs) || []).find(r => r.run_number === Number(row.dataset.run));
    render();
  });
  findInRoot("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    tab = b.dataset.tab;
    [...findInRoot("tabs").querySelectorAll("button")].forEach(x => x.classList.toggle("on", x === b));
    if (selected) showInspector(selected);
  });
  const acts = {
    run: () => run(false), again: () => run(true), stop: () => stop(), reset: () => resetView(),
    "export-json": () => exportFile("json"), "export-csv": () => exportFile("csv"),
  };
  root.querySelector(".actions").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-act]");
    if (b && acts[b.dataset.act]) acts[b.dataset.act]();
  });
}

function restoreParams(p) {
  if (!p) return;
  findInRoot("runs").value = p.runs; findInRoot("temp").value = p.temperature; findInRoot("timeout").value = p.timeout_s;
  findInRoot("inRate").value = p.input_rate; findInRoot("outRate").value = p.output_rate; findInRoot("jsonMode").value = p.json_mode;
  findInRoot("reasoning").checked = p.reasoning; findInRoot("mock").checked = p.mock;
  if ([...findInRoot("scenarioSelect").options].some(o => o.value === p.scenario)) {
    findInRoot("scenarioSelect").value = p.scenario; findInRoot("scenarioSelect").onchange();
  }
  if (p.message && findInRoot("currentMessage")) findInRoot("currentMessage").value = p.message;
  updateParamsPreview();
}

const BODY = `<div class="app-head">
  <h2>Calibration Bay</h2>
  <div class="meta">
    <span>Model: <b id="model">Qwen3.5-9B</b></span>
    <span>Experiment: <b id="scenario">Brain-dump / Scenario 01</b></span>
    <span><i id="connDot" class="dot"></i> <span id="conn">offline</span></span>
    <span id="expStatus">idle</span>
  </div>
</div>
<div class="stack">
  <section class="controls">
    <details class="params" id="params" open>
      <summary class="row-caption params-toggle">Parameters <span class="params-preview" id="paramsPreview"></span></summary>
      <div class="control-grid">
        <label class="field">Requests <input id="runs" type="number" min="1" max="100" value="10"></label>
        <label class="field">Temperature <input id="temp" type="number" step="0.1" min="0" max="2" value="0"></label>
        <label class="field">Timeout s <input id="timeout" type="number" min="5" value="90"></label>
        <label class="field">Input $/M <input id="inRate" type="number" step="0.01" value="0.17"></label>
        <label class="field">Output $/M <input id="outRate" type="number" step="0.01" value="0.25"></label>
        <label class="field select wide">Scenario
          <select id="scenarioSelect"></select>
        </label>
        <label class="field select wide">JSON mode
          <select id="jsonMode">
            <option value="json_object">json_object</option>
            <option value="json_schema">json_schema (optional)</option>
          </select>
        </label>
      </div>
      <div class="toggle-row">
        <label class="toggle"><input id="reasoning" type="checkbox"><span class="switch"></span> Reasoning</label>
        <label class="toggle"><input id="mock" type="checkbox" checked><span class="switch"></span> Mock inference</label>
      </div>
    </details>
    <div class="row-caption">Actions</div>
    <div class="actions">
      <button class="primary" id="runBtn" data-act="run">Run Experiment</button>
      <button id="stopBtn" data-act="stop" disabled>Stop</button>
      <button id="againBtn" data-act="again">Run Again</button>
      <button data-act="reset">Reset Results</button>
      <button data-act="export-json">Export JSON</button>
      <button data-act="export-csv">Export CSV</button>
    </div>
  </section>
  <section class="metrics-stack">
    <div class="row-block">
      <div class="row-caption">Gates</div>
      <div class="metrics" id="metricsGates"></div>
    </div>
    <div class="row-block">
      <div class="row-caption">Judge / Plan / Say</div>
      <div class="contract-row" id="metricsContract"></div>
    </div>
    <div class="row-block">
      <div class="row-caption split-cap">Telemetry <span class="scenario-chip" id="telemetryScenario">—</span></div>
      <div class="metrics ops" id="metricsOps"></div>
    </div>
  </section>
  <section class="panel progress hud" id="progressPanel">
    <div class="progress-meta">
      <div id="progressLabel">No experiment</div>
      <div class="scenario-chip" id="progressScenario">—</div>
      <div class="progress-readout" id="progressPct">00%</div>
    </div>
    <div class="reactor-track">
      <i id="bar" class="reactor-fill"></i>
      <span class="reactor-grid"></span>
      <span class="reactor-scan"></span>
    </div>
  </section>
  <section class="split">
    <div class="panel scenario-hud">
      <div class="tabs"><b style="padding:8px 10px;color:var(--muted)">SCENARIO CONTEXT</b></div>
      <div class="scenario-grid" id="scenarioContext"></div>
    </div>
    <div class="panel history-panel">
      <div class="tabs"><b style="padding:8px 10px;color:var(--muted)">REQUEST HISTORY</b></div>
      <div class="body" style="max-height:280px">
        <table>
          <thead><tr><th>Request</th><th>Status</th><th>Cause</th><th>Accuracy</th><th>Latency</th><th>Tokens</th><th>Cost</th></tr></thead>
          <tbody id="runsBody"></tbody>
        </table>
      </div>
      <div class="charts" id="charts"></div>
    </div>
    <div class="panel inspector-panel">
      <div class="tabs" id="tabs">
        <button class="on" data-tab="judge">JUDGE</button>
        <button data-tab="plan">PLAN</button>
        <button data-tab="say">SAY</button>
        <button data-tab="raw">RAW JSON</button>
        <button data-tab="eval">EVALUATION</button>
      </div>
      <div class="body" id="inspector"><div class="notes">Select a request.</div></div>
    </div>
  </section>
  <section class="panel">
    <div class="tabs"><b style="padding:8px 10px;color:var(--muted)">LIVE STREAM</b> <span class="notes" id="streamNote">idle — incomplete JSON is not scored</span></div>
    <pre class="body stream" id="stream"></pre>
  </section>
  <p class="notes" id="notes"></p>
</div>`;

LabShell.register({
  id: "calibration_bay",
  async mount(container) {
    root = container;
    unmounted = false;
    root.innerHTML = BODY;
    bind();
    experiment = null; selected = null; streamBuf = "";
    try {
      await boot();
      restoreParams(lastParams);
    } catch (e) {
      if (e.message !== "locked") root.querySelector(".stack").insertAdjacentHTML("afterbegin", `<div class="empty" style="color:var(--red)">Calibration Bay could not load: ${escapeHtml(e.message)}</div>`);
    }
  },
  unmount() {
    unmounted = true;
    if (root && root.querySelector("#runs")) lastParams = readSettings();
    if (es) { es.close(); es = null; }
    clearInterval(termScrollTimer); termScrollTimer = 0;
    root = null;
  },
});

})();

/* ==============================================================================
   MEMORY
   Acting user's Progress Memory: searchable table + detail modal.
   ============================================================================== */
(() => {
"use strict";

const { escapeHtml, fmt } = LabShell;
const PAGE = 25;
const VIEW_ITEMS = "items";
const VIEW_COMMITMENTS = "commitments";

let root = null;
let view = VIEW_ITEMS;
let rows = [];
let total = 0;
let search = "";
let searchTimer = 0;
let focusItemId = null;
let trail = [];
let histPop = null;
let histAnchor = null;
let histPinned = false;
let histItemId = null;
let histHoverTimer = 0;
let histCloseTimer = 0;
let histTicket = 0;
const histCache = new Map();

const findInRoot = (sel) => root && root.querySelector(sel);
const findPopoverRoot = () => document.getElementById("popoverRoot");
const checkIsItemsView = () => view === VIEW_ITEMS;

const SHELL = `
<div class="app-head">
  <h2>Memory</h2>
  <span class="cap-note">Acting user's Progress Memory</span>
  <span class="spacer"></span>
  <button type="button" id="memRefresh">Refresh</button>
</div>
<div class="stack">
  <section class="panel" aria-label="Progress Memory">
    <div class="tabs">
      <div class="mem-views" id="memViews" role="tablist" aria-label="Memory table">
        <button type="button" class="mem-view on" data-view="${VIEW_ITEMS}" role="tab" aria-selected="true">Items</button>
        <button type="button" class="mem-view" data-view="${VIEW_COMMITMENTS}" role="tab" aria-selected="false">Commitments</button>
      </div>
      <span class="cap-note" id="memNote"></span>
    </div>
    <div class="mem-tools">
      <input id="memSearch" type="search" placeholder="Search by id or title" spellcheck="false" aria-label="Search Progress Memory"/>
    </div>
    <div class="mem-msg" id="memMsg" role="status"></div>
    <div class="mem-table-wrap">
      <table class="mem-table" aria-label="Progress Memory">
        <thead id="memHead"></thead>
        <tbody id="memBody"></tbody>
      </table>
    </div>
    <div class="mem-more"><button type="button" id="memMore" hidden>Show more</button><span id="memCount" class="notes"></span></div>
  </section>
</div>`;

function showMessage(text, tone) {
  const m = findInRoot("#memMsg");
  if (!m) return;
  m.textContent = text || "";
  m.className = "mem-msg" + (tone ? " " + tone : "");
}

function formatWhen(iso) {
  return fmt.formatTime(iso);
}

function paintCount() {
  const note = findInRoot("#memNote");
  const count = findInRoot("#memCount");
  const noun = checkIsItemsView() ? "items" : "commitments";
  if (note) note.textContent = total ? `${total} ${noun}` : "";
  if (count) count.textContent = rows.length ? `Showing ${rows.length} of ${total}` : "";
  const more = findInRoot("#memMore");
  if (more) more.hidden = rows.length >= total;
}

function paintViews() {
  const box = findInRoot("#memViews");
  if (!box) return;
  [...box.querySelectorAll("[data-view]")].forEach((btn) => {
    const on = btn.dataset.view === view;
    btn.classList.toggle("on", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
  });
}

function buildStatusChip(status) {
  const tone = status === "completed" || status === "active" ? "green"
    : status === "blocked" || status === "ended" ? "red"
    : status === "in_progress" ? "cyan"
    : status === "todo" || status === "paused" ? "amber"
    : "muted";
  return `<span class="mem-chip ${tone}">${escapeHtml(status || "—")}</span>`;
}

function formatPattern(rule) {
  if (!rule || !rule.pattern) return "—";
  if (rule.pattern === "weekly_count") return `weekly_count ×${rule.times_per_week || "?"}`;
  if (rule.pattern === "weekly_days") {
    const days = (rule.weekdays || []).join(", ") || "—";
    return `weekly_days ${days}`;
  }
  if (rule.pattern === "monthly_day") return `monthly_day ${rule.month_day || "?"}`;
  return String(rule.pattern);
}

function readColumnCount() {
  return checkIsItemsView() ? 6 : 5;
}

function paintHead() {
  const head = findInRoot("#memHead");
  if (!head) return;
  if (checkIsItemsView()) {
    head.innerHTML = `<tr>
      <th scope="col">id</th>
      <th scope="col">status</th>
      <th scope="col">title</th>
      <th scope="col">parent_id</th>
      <th scope="col">updated</th>
      <th scope="col" class="mem-hist-col"><span class="sr-only">history</span></th>
    </tr>`;
    return;
  }
  head.innerHTML = `<tr>
    <th scope="col">id</th>
    <th scope="col">status</th>
    <th scope="col">title</th>
    <th scope="col">pattern</th>
    <th scope="col">next_due</th>
  </tr>`;
}

function paintItemRows() {
  return rows.map((item) => {
    const parent = item.parent_id
      ? `<button type="button" class="mem-id-link" data-parent="${escapeHtml(item.parent_id)}">${escapeHtml(item.parent_id)}</button>`
      : `<span class="muted">—</span>`;
    return `<tr class="mem-row" tabindex="0" data-id="${escapeHtml(item.id)}" aria-label="Open ${escapeHtml(item.id)}">
      <td class="mono">${escapeHtml(item.id)}</td>
      <td>${buildStatusChip(item.status)}</td>
      <td class="mem-title">${escapeHtml(item.title)}</td>
      <td class="mono">${parent}</td>
      <td class="mem-when">${escapeHtml(formatWhen(item.updated_at))}</td>
      <td class="mem-hist-col">
        <button type="button" class="mem-hist-btn" data-hist="${escapeHtml(item.id)}" aria-label="Show history for ${escapeHtml(item.id)}" title="History">hist</button>
      </td>
    </tr>`;
  }).join("");
}

function paintCommitmentRows() {
  return rows.map((rule) => `<tr class="mem-row" tabindex="0" data-id="${escapeHtml(rule.id)}" aria-label="Open ${escapeHtml(rule.id)}">
    <td class="mono">${escapeHtml(rule.id)}</td>
    <td>${buildStatusChip(rule.status)}</td>
    <td class="mem-title">${escapeHtml(rule.title)}</td>
    <td class="mono">${escapeHtml(formatPattern(rule))}</td>
    <td class="mem-when">${escapeHtml(rule.next_due || "—")}</td>
  </tr>`).join("");
}

function paintRows() {
  const body = findInRoot("#memBody");
  if (!body) return;
  paintHead();
  if (!LabShell.actor) {
    body.innerHTML = "";
    return;
  }
  if (!rows.length) {
    const empty = checkIsItemsView()
      ? (search ? "No items match." : "No items yet.")
      : (search ? "No commitments match." : "No commitments yet.");
    body.innerHTML = `<tr><td colspan="${readColumnCount()}" class="empty">${empty}</td></tr>`;
    return;
  }
  body.innerHTML = checkIsItemsView() ? paintItemRows() : paintCommitmentRows();
  if (focusItemId) {
    const row = body.querySelector(`[data-id="${CSS.escape(focusItemId)}"]`);
    if (row) row.focus();
  }
}

async function loadPage({ append = false } = {}) {
  if (!LabShell.actor) {
    rows = []; total = 0;
    paintHead();
    findInRoot("#memBody").innerHTML = `<tr><td colspan="${readColumnCount()}" class="empty">No actor yet. Open the Access Bay and pick who is looking.</td></tr>`;
    paintCount();
    return;
  }
  showMessage("");
  const offset = append ? rows.length : 0;
  const q = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
  if (search) q.set("search", search);
  const path = checkIsItemsView() ? "/api/memory/items" : "/api/memory/commitments";
  try {
    const res = await LabShell.callApi(path + "?" + q.toString());
    if (!res.ok) throw new Error(await res.text() || res.statusText);
    const body = await res.json();
    const page = checkIsItemsView() ? (body.items || []) : (body.commitments || []);
    rows = append ? rows.concat(page) : page;
    total = body.total || 0;
    if (!append) histCache.clear();
    paintRows();
    paintCount();
  } catch (e) {
    showMessage(e.message || "Could not load Memory.", "red");
  }
}

async function selectView(next) {
  if (next !== VIEW_ITEMS && next !== VIEW_COMMITMENTS) return;
  if (view === next) return;
  closeHistoryPop();
  LabShell.modal.close();
  view = next;
  rows = [];
  total = 0;
  focusItemId = null;
  trail = [];
  paintViews();
  await loadPage();
}

function formatField(label, value) {
  const shown = value == null || value === "" ? "—" : String(value);
  return `<div class="mem-kv"><span class="k">${escapeHtml(label)}</span><span class="v mono">${escapeHtml(shown)}</span></div>`;
}

function buildTrail() {
  if (trail.length <= 1) return "";
  return `<div class="mem-trail" aria-label="Visited items">${trail.map((id, i) => {
    const last = i === trail.length - 1;
    return last
      ? `<span class="mono">${escapeHtml(id)}</span>`
      : `<button type="button" class="mem-id-link" data-trail="${escapeHtml(id)}">${escapeHtml(id)}</button>`;
  }).join(` <span class="muted">›</span> `)}</div>`;
}

function buildRelationList(label, items, dataAttr) {
  if (!items || !items.length) {
    return `<div class="mem-block"><b class="cap">${escapeHtml(label)}</b><p class="notes">None.</p></div>`;
  }
  const rowsHtml = items.map((it) => `
    <button type="button" class="mem-rel" data-${dataAttr}="${escapeHtml(it.id)}">
      <span class="mono">${escapeHtml(it.id)}</span>
      ${buildStatusChip(it.status)}
      <span class="mem-title">${escapeHtml(it.title)}</span>
    </button>`).join("");
  return `<div class="mem-block"><b class="cap">${escapeHtml(label)}</b><div class="mem-rel-list">${rowsHtml}</div></div>`;
}

function formatHistoryNote(h) {
  if (!h.changes) return "";
  if (typeof h.changes.status !== "undefined") return `status → ${h.changes.status}`;
  return JSON.stringify(h.changes);
}

function buildHistoryLines(history) {
  if (!history || !history.length) {
    return `<p class="notes">No history rows.</p>`;
  }
  return history.map((h) => {
    const note = formatHistoryNote(h);
    return `<div class="mem-hist-line">
      <span class="mem-when">${escapeHtml(formatWhen(h.created_at))}</span>
      <span class="mem-chip muted">${escapeHtml(h.kind)}</span>
      <span class="muted">${escapeHtml(h.source || "")}</span>
      ${note ? `<span class="mem-changes">${escapeHtml(note)}</span>` : ""}
      ${h.message_id ? `<span class="mono">${escapeHtml(h.message_id)}</span>` : ""}
    </div>`;
  }).join("");
}

function buildHistory(history) {
  return `<div class="mem-block"><b class="cap">History</b><div class="mem-hist">${buildHistoryLines(history)}</div></div>`;
}

function closeHistoryPop() {
  clearTimeout(histHoverTimer);
  clearTimeout(histCloseTimer);
  histTicket += 1;
  if (histPop) histPop.remove();
  histPop = null;
  histAnchor = null;
  histPinned = false;
  histItemId = null;
  document.removeEventListener("pointerdown", handleHistoryOutside, true);
  window.removeEventListener("resize", placeHistoryPop);
  window.removeEventListener("scroll", placeHistoryPop, true);
}

function placeHistoryPop() {
  if (!histPop || !histAnchor || !histAnchor.isConnected) return;
  const r = histAnchor.getBoundingClientRect();
  const vw = document.documentElement.clientWidth;
  const vh = window.innerHeight;
  const deck = document.getElementById("deck");
  const deckTop = (deck && deck.getBoundingClientRect().top) || vh;
  const width = Math.min(420, vw - 16);
  const below = Math.max(0, Math.min(deckTop, vh) - r.bottom - 12);
  const above = r.top - 10;
  const up = below < 180 && above > below;
  histPop.style.width = width + "px";
  histPop.style.left = Math.max(8, Math.min(r.right - width, vw - width - 8)) + "px";
  histPop.style.maxHeight = Math.max(120, Math.min(320, up ? above : below)) + "px";
  histPop.classList.toggle("up", up);
  if (up) {
    histPop.style.top = "auto";
    histPop.style.bottom = (vh - r.top + 6) + "px";
  } else {
    histPop.style.bottom = "auto";
    histPop.style.top = (r.bottom + 6) + "px";
  }
}

function handleHistoryOutside(e) {
  if (!histPop) return;
  if (histPop.contains(e.target)) return;
  if (histAnchor && histAnchor.contains(e.target)) return;
  closeHistoryPop();
}

function paintHistoryPop(itemId, history, { loading = false, failed = "" } = {}) {
  if (!histPop) return;
  const head = histPop.querySelector(".mem-hist-pop-head");
  const body = histPop.querySelector(".mem-hist-pop-body");
  if (head) head.innerHTML = `<span class="cap">History</span><span class="mono">${escapeHtml(itemId)}</span>`;
  if (!body) return;
  if (loading) {
    body.innerHTML = `<p class="notes">Loading…</p>`;
    return;
  }
  if (failed) {
    body.innerHTML = `<p class="notes mem-hist-pop-err">${escapeHtml(failed)}</p>`;
    return;
  }
  body.innerHTML = `<div class="mem-hist">${buildHistoryLines(history)}</div>`;
}

async function fetchItemHistory(itemId) {
  if (histCache.has(itemId)) return histCache.get(itemId);
  const res = await LabShell.callApi("/api/memory/items/" + encodeURIComponent(itemId));
  if (!res.ok) throw new Error(res.status === 404 ? "Item not found" : (await res.text() || res.statusText));
  const detail = await res.json();
  const history = detail.history || [];
  histCache.set(itemId, history);
  return history;
}

async function openHistoryPeek(btn, { pin = false } = {}) {
  const itemId = btn && btn.dataset.hist;
  if (!itemId || !LabShell.actor) return;
  clearTimeout(histCloseTimer);
  clearTimeout(histHoverTimer);
  const host = findPopoverRoot();
  if (!host) return;
  if (histPop && histItemId === itemId) {
    if (pin) histPinned = true;
    placeHistoryPop();
    return;
  }
  closeHistoryPop();
  histPinned = !!pin;
  histItemId = itemId;
  histAnchor = btn;
  histPop = document.createElement("div");
  histPop.className = "mem-hist-pop";
  histPop.setAttribute("role", "dialog");
  histPop.setAttribute("aria-label", `History for ${itemId}`);
  histPop.innerHTML = `<div class="mem-hist-pop-head"></div><div class="mem-hist-pop-body"></div>`;
  histPop.addEventListener("pointerenter", () => clearTimeout(histCloseTimer));
  histPop.addEventListener("pointerleave", () => {
    if (!histPinned) scheduleCloseHistoryPop();
  });
  host.appendChild(histPop);
  paintHistoryPop(itemId, [], { loading: true });
  placeHistoryPop();
  document.addEventListener("pointerdown", handleHistoryOutside, true);
  window.addEventListener("resize", placeHistoryPop);
  window.addEventListener("scroll", placeHistoryPop, true);
  const ticket = ++histTicket;
  try {
    const history = await fetchItemHistory(itemId);
    if (ticket !== histTicket || !histPop || histItemId !== itemId) return;
    paintHistoryPop(itemId, history);
    placeHistoryPop();
  } catch (e) {
    if (ticket !== histTicket || !histPop || histItemId !== itemId) return;
    paintHistoryPop(itemId, [], { failed: e.message || "Could not load history." });
  }
}

function scheduleCloseHistoryPop() {
  clearTimeout(histCloseTimer);
  histCloseTimer = setTimeout(() => {
    if (!histPinned) closeHistoryPop();
  }, 160);
}

function scheduleOpenHistoryPeek(btn) {
  clearTimeout(histHoverTimer);
  clearTimeout(histCloseTimer);
  histHoverTimer = setTimeout(() => openHistoryPeek(btn), 220);
}

async function openItemDetail(itemId, { pushTrail = true } = {}) {
  if (!LabShell.actor || !itemId) return;
  focusItemId = itemId;
  try {
    const res = await LabShell.callApi("/api/memory/items/" + encodeURIComponent(itemId));
    if (!res.ok) throw new Error(res.status === 404 ? "Item not found" : (await res.text() || res.statusText));
    const detail = await res.json();
    const item = detail.item || {};
    if (pushTrail) {
      if (trail[trail.length - 1] !== item.id) trail = trail.concat([item.id]);
    } else {
      const at = trail.lastIndexOf(item.id);
      trail = at >= 0 ? trail.slice(0, at + 1) : [item.id];
    }
    const body = document.createElement("div");
    body.className = "mem-detail";
    body.innerHTML = `
      ${buildTrail()}
      <div class="mem-block">
        <b class="cap">Item</b>
        <div class="mem-fields">
          ${formatField("id", item.id)}
          ${formatField("type", item.type)}
          ${formatField("status", item.status)}
          ${formatField("title", item.title)}
          ${formatField("parent_id", item.parent_id)}
          ${formatField("start_at", item.start_at)}
          ${formatField("due_at", item.due_at)}
          ${formatField("end_at", item.end_at)}
          ${formatField("recurrence_rule_id", item.recurrence_rule_id)}
          ${formatField("work_mode", item.work_mode)}
          ${formatField("occurrence_key", item.occurrence_key)}
          ${formatField("created_at", item.created_at)}
          ${formatField("updated_at", item.updated_at)}
        </div>
      </div>
      ${detail.parent
        ? buildRelationList("Parent", [detail.parent], "nav")
        : `<div class="mem-block"><b class="cap">Parent</b><p class="notes">None.</p></div>`}
      ${buildRelationList("Children", detail.children || [], "nav")}
      ${buildHistory(detail.history || [])}
    `;
    body.addEventListener("click", (e) => {
      const trailBtn = e.target.closest("[data-trail]");
      if (trailBtn) {
        e.preventDefault();
        openItemDetail(trailBtn.dataset.trail, { pushTrail: false });
        return;
      }
      const nav = e.target.closest("[data-nav]");
      if (nav) {
        e.preventDefault();
        openItemDetail(nav.dataset.nav, { pushTrail: true });
      }
    });
    LabShell.modal.open({
      title: `Memory · ${item.id}`,
      body,
      handleClose: () => {
        const row = root && root.querySelector(`[data-id="${CSS.escape(focusItemId || "")}"]`);
        if (row) row.focus();
      },
    });
  } catch (e) {
    showMessage(e.message || "Could not open item.", "red");
  }
}

async function openCommitmentDetail(ruleId) {
  if (!LabShell.actor || !ruleId) return;
  focusItemId = ruleId;
  try {
    const res = await LabShell.callApi("/api/memory/commitments/" + encodeURIComponent(ruleId));
    if (!res.ok) throw new Error(res.status === 404 ? "Commitment not found" : (await res.text() || res.statusText));
    const detail = await res.json();
    const rule = detail.commitment || {};
    const body = document.createElement("div");
    body.className = "mem-detail";
    body.innerHTML = `
      <div class="mem-block">
        <b class="cap">Commitment</b>
        <div class="mem-fields">
          ${formatField("id", rule.id)}
          ${formatField("type", rule.type)}
          ${formatField("status", rule.status)}
          ${formatField("title", rule.title)}
          ${formatField("pattern", formatPattern(rule))}
          ${formatField("times_per_week", rule.times_per_week)}
          ${formatField("weekdays", (rule.weekdays || []).join(", "))}
          ${formatField("month_day", rule.month_day)}
          ${formatField("start_time", rule.start_time)}
          ${formatField("duration_minutes", rule.duration_minutes)}
          ${formatField("start_date", rule.start_date)}
          ${formatField("end_date", rule.end_date)}
          ${formatField("next_due", rule.next_due)}
          ${formatField("work_mode", rule.work_mode)}
          ${formatField("description", rule.description)}
          ${formatField("created_at", rule.created_at)}
          ${formatField("updated_at", rule.updated_at)}
        </div>
      </div>
    `;
    LabShell.modal.open({
      title: `Memory · ${rule.id}`,
      body,
      handleClose: () => {
        const row = root && root.querySelector(`[data-id="${CSS.escape(focusItemId || "")}"]`);
        if (row) row.focus();
      },
    });
  } catch (e) {
    showMessage(e.message || "Could not open commitment.", "red");
  }
}

async function openRowDetail(id) {
  if (checkIsItemsView()) return openItemDetail(id, { pushTrail: true });
  return openCommitmentDetail(id);
}

LabShell.register({
  id: "memory",
  async mount(container) {
    root = container;
    root.innerHTML = SHELL;
    view = VIEW_ITEMS;
    rows = []; total = 0; search = ""; trail = []; focusItemId = null;
    histCache.clear();
    closeHistoryPop();
    paintViews();
    findInRoot("#memViews").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-view]");
      if (!btn) return;
      selectView(btn.dataset.view);
    });
    findInRoot("#memSearch").addEventListener("input", (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        search = e.target.value.trim();
        loadPage();
      }, 250);
    });
    findInRoot("#memRefresh").addEventListener("click", () => loadPage());
    findInRoot("#memMore").addEventListener("click", () => loadPage({ append: true }));
    findInRoot("#memBody").addEventListener("click", (e) => {
      const histBtn = e.target.closest("[data-hist]");
      if (histBtn) {
        e.preventDefault();
        e.stopPropagation();
        if (!checkIsItemsView()) return;
        openHistoryPeek(histBtn, { pin: true });
        return;
      }
      const parent = e.target.closest("[data-parent]");
      if (parent) {
        e.preventDefault();
        e.stopPropagation();
        closeHistoryPop();
        trail = [];
        openItemDetail(parent.dataset.parent, { pushTrail: true });
        return;
      }
      const row = e.target.closest(".mem-row[data-id]");
      if (row) {
        closeHistoryPop();
        trail = [];
        openRowDetail(row.dataset.id);
      }
    });
    findInRoot("#memBody").addEventListener("pointerover", (e) => {
      if (!checkIsItemsView()) return;
      const histBtn = e.target.closest("[data-hist]");
      if (!histBtn || !findInRoot("#memBody").contains(histBtn)) return;
      if (e.relatedTarget && histBtn.contains(e.relatedTarget)) return;
      scheduleOpenHistoryPeek(histBtn);
    });
    findInRoot("#memBody").addEventListener("pointerout", (e) => {
      const histBtn = e.target.closest("[data-hist]");
      if (!histBtn) return;
      if (e.relatedTarget && (histBtn.contains(e.relatedTarget) || (histPop && histPop.contains(e.relatedTarget)))) return;
      clearTimeout(histHoverTimer);
      if (!histPinned) scheduleCloseHistoryPop();
    });
    findInRoot("#memBody").addEventListener("keydown", (e) => {
      if (e.key === "Escape" && histPop) {
        e.preventDefault();
        closeHistoryPop();
        return;
      }
      if (e.key !== "Enter") return;
      if (e.target.closest("[data-hist]")) return;
      const row = e.target.closest(".mem-row[data-id]");
      if (!row) return;
      e.preventDefault();
      closeHistoryPop();
      trail = [];
      openRowDetail(row.dataset.id);
    });
    await loadPage();
  },
  unmount() {
    clearTimeout(searchTimer);
    closeHistoryPop();
    histCache.clear();
    LabShell.modal.close();
    root = null;
    rows = [];
    trail = [];
    view = VIEW_ITEMS;
  },
});

})();

/* ==============================================================================
   ACCESS BAY
   Token, actor, crew.
   ============================================================================== */
/* Access Bay: the token, who is acting, and who holds which role. Lists are paged
   and searchable; only the acting user's Telegram name is kept in this browser. */
(() => {
"use strict";

const { escapeHtml, fmt } = LabShell;
const ROLES = ["founder", "developer"];
const PAGE = 25;

let root = null;
let actorCombo = null;
let crew = [];                 // rows loaded so far for the current filter
let crewTotal = 0;
let crewCounts = { all: 0, founder: 0, developer: 0 };
let crewFilter = "all";
let crewSearch = "";
let canEdit = false;
let draft = {};                // user_id → roles being staged
let expected = {};             // user_id → roles as loaded (for expected_roles)
let selected = new Set();
let searchTimer = 0;
let changes = [];
let changesTotal = 0;

const findInRoot = (sel) => root.querySelector(sel);

const SHELL = `
<div class="app-head">
  <h2>Access Bay</h2>
</div>
<div class="stack">
  <section class="panel" aria-label="Token">
    <div class="tabs"><b class="cap">Token</b></div>
    <div class="ab-body">
      <div class="ab-line"><span class="ab-label">Token in this browser</span><code id="abToken"></code></div>
      <p class="notes">The token is set on the server as <code>LAB_ACCESS_TOKEN</code> and is kept in this browser only until you press Logout. It is the lock. Anyone who messages the bot and holds this token can read every user's messages.</p>
    </div>
  </section>
  <section class="panel" aria-label="Actor">
    <div class="tabs"><b class="cap">Actor</b></div>
    <div class="ab-body">
      <div class="ab-line"><span class="ab-label">Looking as</span><div id="abCombo" class="ab-combo"></div></div>
      <p class="notes">A founder sees every turn and the whole crew. A developer sees only their own turns and can't edit roles.</p>
    </div>
  </section>
  <section class="panel" aria-label="Crew roster">
    <div class="tabs"><b class="cap">Crew</b><span class="cap-note" id="abNote"></span>
      <span class="spacer"></span>
      <button type="button" id="abReview" class="primary" hidden>Review changes</button>
    </div>
    <div class="ab-tools">
      <input id="abSearch" type="search" placeholder="Search by id" spellcheck="false" aria-label="Search the crew"/>
      <div class="ab-filters" id="abFilters" role="tablist" aria-label="Role filter"></div>
    </div>
    <div class="ab-msg" id="abMsg" role="status"></div>
    <div class="crew" id="abCrew"></div>
    <div class="ab-more"><button type="button" id="abMore" hidden>Show more</button><span id="abCount" class="notes"></span></div>
  </section>
  <section class="panel" aria-label="Recent changes" id="abChangesPanel" hidden>
    <div class="tabs"><b class="cap">Recent changes</b></div>
    <div class="ab-changes" id="abChanges"></div>
    <div class="ab-more"><button type="button" id="abChangesMore" hidden>Show more</button></div>
  </section>
</div>`;

function maskToken(token) {
  if (!token) return "none";
  return "•".repeat(Math.min(12, token.length)) + `  (${token.length} characters)`;
}

function showMessage(text, tone) {
  const m = findInRoot("#abMsg");
  if (!m) return;
  m.textContent = text || "";
  m.className = "ab-msg" + (tone ? " " + tone : "");
}

function readDisplayName(u) {
  const named = (u.channels || []).map((c) => c.display_name).find(Boolean);
  return named || u.label;
}

function buildActorItem(a) {
  const masked = (a.channels || []).map((c) => c.masked_id).filter(Boolean).join(" · ");
  const name = (LabShell.actor && a.user_id === LabShell.actor.user_id && LabShell.readActorName(LabShell.actor)) || a.label;
  return {
    id: a.user_id, title: name, detail: masked || a.user_id,
    chip: { text: a.roles.join(" + "), tone: a.roles.includes("founder") ? "cyan" : "amber" },
    text: name, actor: a,
  };
}

function paintFilters() {
  const box = findInRoot("#abFilters");
  const chips = [
    ["all", "All", crewCounts.all],
    ["founder", "Founders", crewCounts.founder],
    ["developer", "Developers", crewCounts.developer],
  ];
  box.innerHTML = chips.map(([id, label, n]) =>
    `<button type="button" class="ab-filter ${crewFilter === id ? "on" : ""}" data-filter="${id}" role="tab" aria-selected="${crewFilter === id}">${escapeHtml(label)} <b>${fmt.formatInt(n)}</b></button>`
  ).join("");
}

function paintReviewButton() {
  const n = Object.keys(draft).length;
  const b = findInRoot("#abReview");
  b.hidden = !canEdit || n === 0;
  b.textContent = n ? `Review ${n} change${n === 1 ? "" : "s"}` : "Review changes";
}

function stageRoles(userId, roles) {
  const before = expected[userId] || [];
  const same = roles.length === before.length && roles.every((r) => before.includes(r));
  if (same) delete draft[userId]; else draft[userId] = roles;
  paintReviewButton();
}

function paintCrew() {
  const box = findInRoot("#abCrew");
  findInRoot("#abNote").textContent = canEdit ? "Founder: stage role changes, then review" : "Developer: view only";
  findInRoot("#abCount").textContent = crewTotal
    ? `${fmt.formatInt(crew.length)} of ${fmt.formatInt(crewTotal)}`
    : "";
  findInRoot("#abMore").hidden = crew.length >= crewTotal;
  if (!crew.length) {
    box.innerHTML = `<div class="empty">${crewSearch || crewFilter !== "all" ? "Nothing matches." : "No crew yet. The first person to message Vee on Telegram becomes a founder."}</div>`;
    return;
  }
  box.innerHTML = crew.map((u) => {
    const acting = LabShell.actor && u.user_id === LabShell.actor.user_id;
    const roles = draft[u.user_id] || u.roles;
    const name = readDisplayName(u);
    const masked = (u.channels || []).map((c) => escapeHtml(c.masked_id)).join(" · ") || "—";
    const toggles = canEdit
      ? ROLES.map((r) => `<button type="button" class="role-toggle ${roles.includes(r) ? "on" : ""}" data-role="${r}" aria-pressed="${roles.includes(r)}">${r}</button>`).join("")
      : u.roles.map((r) => `<span class="role-chip ${escapeHtml(r)}">${escapeHtml(r)}</span>`).join(" ");
    return `
      <div class="crew-row ${acting ? "acting" : ""} ${selected.has(u.user_id) ? "open" : ""}" data-user="${escapeHtml(u.user_id)}">
        <label class="pick"><input type="checkbox" data-act="pick" ${selected.has(u.user_id) ? "checked" : ""}/><span class="sr-only">Select</span></label>
        <button type="button" class="who" data-act="expand">
          <b></b><span class="masked">${masked}</span>${acting ? ` <em class="you">acting</em>` : ""}
        </button>
        <span class="roles">${toggles}</span>
        <span class="acts">${acting ? "" : `<button type="button" data-act="actor">Make actor</button>`}</span>
        <div class="crew-detail" hidden>
          <code class="full-id"></code>
          <button type="button" data-act="copy">Copy id</button>
        </div>
      </div>`;
  }).join("");
  // Names and ids are set as text so hostile Telegram names stay inert.
  box.querySelectorAll(".crew-row").forEach((row) => {
    const u = crew.find((x) => x.user_id === row.dataset.user);
    if (!u) return;
    row.querySelector(".who b").textContent = readDisplayName(u);
  });
}

async function loadCrew({ append = false } = {}) {
  if (!LabShell.actor) {
    findInRoot("#abCrew").innerHTML = `<div class="empty">No actor yet. Pick one above.</div>`;
    return;
  }
  const params = new URLSearchParams({
    limit: String(PAGE), offset: String(append ? crew.length : 0), search: crewSearch,
  });
  if (crewFilter !== "all") params.set("role", crewFilter);
  let res;
  try { res = await LabShell.callApi(`/api/crew?${params}`); } catch (e) { return; }
  if (!root) return;
  if (!res.ok) {
    showMessage((await res.json().catch(() => ({}))).detail || "Could not load the crew", "red");
    return;
  }
  const body = await res.json();
  canEdit = !!body.can_edit_roles;
  crewCounts = body.counts || crewCounts;
  crewTotal = body.total;
  const page = body.items || [];
  if (!append) {
    crew = page;
    expected = {};
    page.forEach((u) => { expected[u.user_id] = [...u.roles]; });
  } else {
    crew = crew.concat(page);
    page.forEach((u) => { expected[u.user_id] = [...u.roles]; });
  }
  paintFilters();
  paintCrew();
  paintReviewButton();
  findInRoot("#abChangesPanel").hidden = !canEdit;
  if (canEdit && !append) loadChanges({ reset: true });
}

async function loadChanges({ reset = false } = {}) {
  if (!canEdit) return;
  const offset = reset ? 0 : changes.length;
  let res;
  try { res = await LabShell.callApi(`/api/crew/changes?limit=${PAGE}&offset=${offset}`); } catch (e) { return; }
  if (!root || !res.ok) return;
  const body = await res.json();
  changesTotal = body.total;
  changes = reset ? body.items : changes.concat(body.items);
  const box = findInRoot("#abChanges");
  box.innerHTML = changes.length
    ? changes.map((c) => `<div class="change-row"><span class="when">${escapeHtml(fmt.formatTime(c.created_at))}</span><span class="who">${escapeHtml(c.actor_masked)} → ${escapeHtml(c.target_masked)}</span><span class="roles">${escapeHtml((c.old_roles || []).join("+") || "—")} → ${escapeHtml((c.new_roles || []).join("+") || "—")}</span></div>`).join("")
    : `<div class="empty">No role changes yet.</div>`;
  findInRoot("#abChangesMore").hidden = changes.length >= changesTotal;
}

async function expandRow(row) {
  const detail = row.querySelector(".crew-detail");
  const open = !row.classList.contains("open");
  row.classList.toggle("open", open);
  detail.hidden = !open;
  if (!open) return;
  if (detail.dataset.loaded) return;
  let res;
  try { res = await LabShell.callApi(`/api/crew/${encodeURIComponent(row.dataset.user)}`); } catch (e) { return; }
  if (!root || !res.ok) { detail.querySelector(".full-id").textContent = "Unavailable"; return; }
  const body = await res.json();
  const ids = (body.channels || []).map((c) => `${c.platform}:${c.platform_user_id}`).join(" · ");
  detail.querySelector(".full-id").textContent = ids || body.user_id;
  detail.dataset.loaded = "1";
}

function openReview() {
  const entries = Object.entries(draft);
  if (!entries.length) return;
  const warnings = [];
  const self = LabShell.actor && LabShell.actor.user_id;
  if (self && draft[self] && !draft[self].includes("founder") && (expected[self] || []).includes("founder")) {
    warnings.push("You are removing your own founder role.");
  }
  const body = document.createElement("div");
  body.className = "ab-review";
  body.innerHTML = `
    <p class="notes">These changes apply all at once. If someone else edited a person in the meantime, nothing is saved.</p>
    <ul class="ab-review-list">${entries.map(([id, roles]) => {
      const u = crew.find((x) => x.user_id === id);
      const name = u ? readDisplayName(u) : id;
      return `<li><b></b><span>${escapeHtml((expected[id] || []).join(" + ") || "—")} → ${escapeHtml(roles.join(" + "))}</span></li>`;
    }).join("")}</ul>
    ${warnings.map((w) => `<p class="ab-warn">${escapeHtml(w)}</p>`).join("")}
    <div class="actions"><button type="button" class="primary" data-act="apply">Apply ${entries.length} change${entries.length === 1 ? "" : "s"}</button></div>`;
  body.querySelectorAll(".ab-review-list li").forEach((li, i) => {
    const u = crew.find((x) => x.user_id === entries[i][0]);
    li.querySelector("b").textContent = u ? readDisplayName(u) : entries[i][0];
  });
  body.querySelector('[data-act="apply"]').addEventListener("click", applyDraft);
  LabShell.modal.open({ title: "Review role changes", body });
}

async function applyDraft() {
  const changesBody = Object.entries(draft).map(([user_id, roles]) => ({
    user_id, roles, expected_roles: expected[user_id] || [],
  }));
  let res;
  try { res = await LabShell.callApi("/api/crew/roles", { method: "PUT", json: { changes: changesBody } }); } catch (e) { return; }
  if (!root) return;
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    showMessage(typeof detail === "string" ? detail : "Could not apply role changes.", "red");
    LabShell.modal.close();
    return;
  }
  draft = {};
  LabShell.modal.close();
  showMessage("Roles saved.", "green");
  await LabShell.refreshActor();
  if (!root) return;
  if (actorCombo && LabShell.actor) actorCombo.setChosen(buildActorItem(LabShell.actor));
  await loadCrew();
}

LabShell.register({
  id: "access_bay",
  async mount(container) {
    root = container;
    root.innerHTML = SHELL;
    crew = []; draft = {}; expected = {}; selected = new Set(); changes = [];
    findInRoot("#abToken").textContent = maskToken(LabShell.token);

    actorCombo = LabShell.buildCombobox({
      host: findInRoot("#abCombo"), id: "abPick", label: "Looking as", placeholder: "Search or pick an actor",
      noun: "people", emptyText: "No person matches", pageSize: PAGE,
      fetchPage: async ({ search, offset, limit }) => {
        const page = await LabShell.fetchActorPage({ search, offset, limit });
        return { items: page.items.map(buildActorItem), total: page.total };
      },
      handleChoose: async (item) => {
        LabShell.setActor(item.actor);
        await LabShell.loadActorName();
        if (!root) return;
        actorCombo.setChosen(buildActorItem({ ...item.actor, label: LabShell.readActorName(LabShell.actor) || item.actor.label }));
        await loadCrew();
      },
    });
    if (LabShell.actor) actorCombo.setChosen(buildActorItem(LabShell.actor));

    findInRoot("#abSearch").addEventListener("input", (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        crewSearch = e.target.value.trim();
        loadCrew();
      }, 250);
    });
    findInRoot("#abFilters").addEventListener("click", (e) => {
      const b = e.target.closest("[data-filter]");
      if (!b) return;
      crewFilter = b.dataset.filter;
      loadCrew();
    });
    findInRoot("#abMore").addEventListener("click", () => loadCrew({ append: true }));
    findInRoot("#abChangesMore").addEventListener("click", () => loadChanges());
    findInRoot("#abReview").addEventListener("click", openReview);
    findInRoot("#abCrew").addEventListener("click", async (e) => {
      const row = e.target.closest(".crew-row");
      if (!row) return;
      const act = e.target.closest("[data-act]")?.dataset.act;
      const role = e.target.closest("[data-role]")?.dataset.role;
      if (role && canEdit) {
        const current = draft[row.dataset.user] || expected[row.dataset.user] || [];
        const next = current.includes(role) ? current.filter((r) => r !== role) : current.concat(role);
        if (!next.length) { showMessage("A user must hold at least one role.", "amber"); return; }
        stageRoles(row.dataset.user, ROLES.filter((r) => next.includes(r)));
        paintCrew();
        return;
      }
      if (act === "expand" || act === "pick") {
        if (act === "pick") {
          if (selected.has(row.dataset.user)) selected.delete(row.dataset.user); else selected.add(row.dataset.user);
        }
        await expandRow(row);
        return;
      }
      if (act === "copy") {
        const text = row.querySelector(".full-id")?.textContent || "";
        try { await navigator.clipboard.writeText(text); showMessage("Copied.", "green"); } catch (err) { showMessage("Could not copy.", "amber"); }
        return;
      }
      if (act === "actor") {
        const u = crew.find((x) => x.user_id === row.dataset.user);
        if (!u) return;
        LabShell.setActor({ user_id: u.user_id, label: u.label, roles: u.roles });
        await LabShell.loadActorName();
        if (!root) return;
        if (actorCombo) actorCombo.setChosen(buildActorItem({ ...u, label: LabShell.readActorName(LabShell.actor) || u.label }));
        await loadCrew();
      }
    });
    await loadCrew();
  },
  unmount() {
    clearTimeout(searchTimer);
    if (actorCombo) actorCombo.destroy();
    actorCombo = null; root = null; crew = []; draft = {}; selected = new Set();
  },
});
})();

/* ==============================================================================
   OVERWATCH
   A fake recon pass over real Progress Memory: the eye flies, boxes lock, IDs fire.
   ============================================================================== */
(() => {
"use strict";

const { escapeHtml } = LabShell;

let root = null;
let unmounted = true;
let targets = [];
let lockTimer = 0;
let lockIndex = 0;

const SHELL = `
<div class="app-head">
  <h2>Overwatch</h2>
  <span class="spacer"></span>
  <button id="owRefresh" type="button">Rescan</button>
</div>
<section class="panel ow-stage" aria-label="Recon pass">
  <div class="ow-sky" aria-hidden="true">
    <div class="ow-terrain"></div>
    <div class="ow-haze"></div>
    <div class="ow-scan"></div>
  </div>
  <div class="ow-cross" aria-hidden="true"><i></i><i></i><b></b></div>
  <div class="ow-field" id="owField"></div>
  <div class="ow-hud">
    <div class="ow-meta">
      <span class="ow-chip">ISR · VEHICLE</span>
      <span class="ow-chip" id="owAlt">ALT 12.4 km</span>
      <span class="ow-chip" id="owCount">0 contacts</span>
    </div>
    <div class="ow-lock" id="owLock" role="status" aria-live="polite">
      <span class="ow-lock-kind">STANDBY</span>
      <span class="ow-lock-detail">Awaiting acquisition…</span>
    </div>
  </div>
</section>`;

function paintTargets() {
  const field = root.querySelector("#owField");
  field.innerHTML = targets.map((t, i) => `
    <button type="button" class="ow-mark" data-i="${i}" style="left:${(t.x * 100).toFixed(2)}%;top:${(t.y * 100).toFixed(2)}%"
      aria-label="${escapeHtml(t.label)} ${escapeHtml(t.detail)}">
      <span class="ow-box"></span>
      <span class="ow-tag"><b>${escapeHtml(t.label)}</b>${escapeHtml(t.detail)}</span>
    </button>`).join("");
  root.querySelector("#owCount").textContent = `${targets.length} contact${targets.length === 1 ? "" : "s"}`;
}

function showLock(t) {
  const box = root.querySelector("#owLock");
  if (!t) {
    box.querySelector(".ow-lock-kind").textContent = "STANDBY";
    box.querySelector(".ow-lock-detail").textContent = "Awaiting acquisition…";
    box.classList.remove("hot");
    return;
  }
  box.querySelector(".ow-lock-kind").textContent = `IDENTIFIED · ${t.label}`;
  box.querySelector(".ow-lock-detail").textContent = t.detail;
  box.classList.add("hot");
  LabTheme.replayClass(box, "pulse");
}

function clearMarks() {
  root.querySelectorAll(".ow-mark").forEach((el) => el.classList.remove("locked", "seen"));
}

function lockNext() {
  if (!root || unmounted || !targets.length) return;
  clearMarks();
  const t = targets[lockIndex % targets.length];
  const mark = root.querySelector(`.ow-mark[data-i="${lockIndex % targets.length}"]`);
  if (mark) {
    mark.classList.add("locked", "seen");
    mark.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
  }
  showLock(t);
  lockIndex += 1;
}

function startPass() {
  clearInterval(lockTimer);
  lockIndex = 0;
  if (!targets.length) {
    showLock(null);
    return;
  }
  lockNext();
  lockTimer = setInterval(lockNext, 2800);
}

async function loadTargets() {
  const note = root.querySelector("#owLock .ow-lock-detail");
  note.textContent = "Acquiring…";
  let res;
  try { res = await LabShell.callApi("/api/overwatch/targets"); }
  catch (e) {
    if (!root || e.message === "locked") return;
    note.textContent = e.message || "Recon failed";
    return;
  }
  if (!root) return;
  if (!res.ok) {
    note.textContent = (await res.json().catch(() => ({}))).detail || "Recon failed";
    return;
  }
  const body = await res.json();
  targets = body.targets || [];
  paintTargets();
  startPass();
}

LabShell.register({
  id: "overwatch",
  async mount(container) {
    root = container;
    unmounted = false;
    root.innerHTML = SHELL;
    root.querySelector("#owRefresh").addEventListener("click", () => loadTargets());
    root.querySelector("#owField").addEventListener("click", (e) => {
      const mark = e.target.closest(".ow-mark");
      if (!mark) return;
      const i = Number(mark.dataset.i);
      if (!Number.isFinite(i) || !targets[i]) return;
      clearInterval(lockTimer);
      lockIndex = i;
      clearMarks();
      mark.classList.add("locked", "seen");
      showLock(targets[i]);
      lockTimer = setInterval(lockNext, 2800);
    });
    if (!LabShell.actor) {
      root.querySelector("#owLock .ow-lock-detail").textContent = "No actor. Open Access Bay and pick who is looking.";
      return;
    }
    await loadTargets();
  },
  unmount() {
    unmounted = true;
    clearInterval(lockTimer);
    lockTimer = 0;
    root = null;
    targets = [];
  },
});
})();

/* ==============================================================================
   START
   Every app has registered above, so the shell can open.
   ============================================================================== */
window.LabShell.start();
