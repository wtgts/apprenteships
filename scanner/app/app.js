{
  // ---------- helpers
  const $ = s => document.querySelector(s);
  const esc = v => String(v == null ? "" : v).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const BUCKET = {match: "Strong match", likely: "Likely", check: "Worth checking"};

  const ymd = iso => {                       // "2027-01-06" as a local date (never parsed as UTC)
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
  };
  const today = () => { const n = new Date(); return new Date(n.getFullYear(), n.getMonth(), n.getDate()); };
  const daysLeft = iso => { const d = ymd(iso); return d ? Math.round((d - today()) / 864e5) : null; };
  const fmtDate = iso => { const d = ymd(iso); return d ? `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}` : ""; };
  const left = iso => {
    const n = daysLeft(iso);
    if (n == null) return "";
    return n < 0 ? "closed" : n === 0 ? "closes today" : n === 1 ? "1 day left" : `${n} days left`;
  };
  const ago = iso => {
    const t = Date.parse(iso || "");
    if (!t) return "";
    const m = Math.round((Date.now() - t) / 6e4);
    if (m < 2) return "just now";
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} hour${h === 1 ? "" : "s"} ago`;
    const d = Math.round(h / 24);
    return `${d} day${d === 1 ? "" : "s"} ago`;
  };
  const b64u = bytes => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const fromB64u = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - s.length % 4) % 4)), c => c.charCodeAt(0));
  const sha1 = async s => [...new Uint8Array(await crypto.subtle.digest("SHA-1", new TextEncoder().encode(s)))]
    .map(b => b.toString(16).padStart(2, "0")).join("").slice(0, 10);

  let toastTimer;
  const toast = msg => {
    const t = $("#toast");
    t.textContent = msg;
    t.classList.add("on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("on"), 4200);
  };

  // ---------- saved on this phone
  const S = (() => { try { return JSON.parse(localStorage.getItem("swapp") || "{}"); } catch (e) { return {}; } })();
  S.saved = S.saved || {};
  S.applied = S.applied || {};
  const save = () => { try { localStorage.setItem("swapp", JSON.stringify(S)); } catch (e) { /* private mode */ } };
  const prevSeen = S.seen || "";           // results you had already seen before this visit

  // ---------- state
  let DATA = null;
  let view = "ads";
  let filter = "";
  let query = "";
  let loadedAt = 0;

  const isNew = it => it.first_seen && (prevSeen ? it.first_seen > prevSeen
    : (Date.parse(DATA.generated) - Date.parse(it.first_seen)) < 3 * 864e5);
  const items = () => (DATA && DATA.items) || [];
  const byId = id => items().find(i => i.id === id);

  // ---------- header
  function renderHead() {
    const p = DATA.profile || {};
    const lv = (p.levels || []).slice().sort();
    $("#sub").textContent = `South West · Levels ${lv[0]}–${lv[lv.length - 1]} · up to ${p.max_ucas} UCAS`;
    $("#updated").textContent = `Updated ${ago(DATA.generated_utc)} · ${items().length} open adverts`;
    const soon = items().filter(i => { const n = daysLeft(i.closes); return n != null && n >= 0 && n <= 7; }).length;
    const fresh = items().filter(isNew).length;
    const figs = [
      ["match", DATA.counts.match || 0, (DATA.counts.match === 1 ? "strong match" : "strong matches"), ""],
      ["soon", soon, "close within 7 days", soon ? "hot" : ""],
      ["new", fresh, fresh === 1 ? "new since you last looked" : "new since you last looked", ""],
    ];
    $("#figs").innerHTML = figs.map(([k, n, label, cls]) =>
      `<button type="button" class="fig ${cls}" data-fig="${k}"><b>${n}</b><span>${esc(label)}</span></button>`).join("");
    const dot = $("#newdot");
    dot.hidden = !fresh;
    dot.textContent = fresh;
  }

  // ---------- adverts
  function tags(it) {
    const out = [];
    const n = daysLeft(it.closes);
    if (it.closes) out.push(`<span class="tag ${n != null && n <= 7 ? "hot" : ""}">${esc(left(it.closes))}</span>`);
    else out.push(`<span class="tag line">No closing date</span>`);
    out.push(`<span class="tag ${it.entry === "Grades not stated" ? "" : "ok"}">${esc(it.entry)}</span>`);
    if (it.level) out.push(`<span class="tag">Level ${esc(it.level)}</span>`);
    if (S.applied[it.id]) out.push(`<span class="tag done">Applied</span>`);
    return out.join("");
  }

  function card(it, showBucket) {
    const star = !!S.saved[it.id];
    return `<article class="ad">
      <a href="?ad=${esc(it.id)}" data-open="${esc(it.id)}">
        <div class="co">${esc(it.company || "Company not stated")}${isNew(it) ? '<span class="new">New</span>' : ""}</div>
        <h3>${esc(it.title)}</h3>
        <p class="meta">${esc(it.location || "Location not stated")}${showBucket ? " · " + esc(BUCKET[it.bucket] || "") : ""}${it.national ? " · national role" : ""}</p>
        <div class="tags">${tags(it)}</div>
      </a>
      <button class="star" type="button" data-star="${esc(it.id)}" aria-pressed="${star}" aria-label="${star ? "Remove from saved" : "Save"}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/></svg>
      </button>
    </article>`;
  }

  function filtered() {
    const q = query.trim().toLowerCase();
    return items().filter(it => {
      if (filter === "saved" && !S.saved[it.id]) return false;
      if (filter === "applied" && !S.applied[it.id]) return false;
      if (["match", "likely", "check"].includes(filter) && it.bucket !== filter) return false;
      if (q && !`${it.company} ${it.title} ${it.location} ${it.fit}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }

  function renderAds() {
    const c = DATA.counts || {};
    if (!filter) filter = c.match ? "match" : "all";
    const savedN = items().filter(i => S.saved[i.id]).length;
    const appliedN = items().filter(i => S.applied[i.id]).length;
    const chips = [["match", "Strong matches", c.match], ["likely", "Likely", c.likely], ["check", "Worth checking", c.check],
      ["all", "All", items().length], ["saved", "Saved", savedN], ["applied", "Applied", appliedN]];
    $("#chips").innerHTML = chips.map(([k, label, n]) =>
      `<button type="button" class="chip" data-filter="${k}" aria-pressed="${filter === k}">${esc(label)}<small>${n || 0}</small></button>`).join("");
    const list = filtered();
    const hint = {
      match: "Nothing meets every rule right now. Have a look at Likely and Worth checking.",
      likely: "No adverts here right now.",
      check: "Nothing unclear right now.",
      saved: "Tap the star on an advert to keep it here.",
      applied: "Open an advert and tap “I've applied” to track it here.",
      all: "No open adverts right now. You'll get a notification as soon as one appears.",
    }[filter];
    $("#list").innerHTML = list.length ? list.map(it => card(it, filter === "all" || filter === "saved" || filter === "applied")).join("")
      : `<div class="empty"><b>${query ? "No adverts match your search" : "Nothing here yet"}</b>${esc(query ? "Try a company, role or town." : hint)}</div>`;
  }

  // ---------- deadlines
  function renderDates() {
    const groups = [["Within 7 days", n => n <= 7], ["8 to 21 days", n => n <= 21], ["Later", () => true]];
    const dated = items().filter(i => daysLeft(i.closes) != null && daysLeft(i.closes) >= 0)
      .sort((a, b) => a.closes.localeCompare(b.closes));
    const undated = items().filter(i => !i.closes);
    const used = new Set();
    let html = "";
    const row = it => {
      const d = ymd(it.closes), n = daysLeft(it.closes);
      const tile = d ? `<div class="day ${n <= 7 ? "hot" : ""}"><b>${d.getDate()}</b><span>${MONTHS[d.getMonth()]}</span></div>`
        : `<div class="day"><b>–</b><span>open</span></div>`;
      const extra = [S.saved[it.id] ? "Saved" : "", S.applied[it.id] ? "Applied" : "", BUCKET[it.bucket]].filter(Boolean).join(" · ");
      return `<a class="row" href="?ad=${esc(it.id)}" data-open="${esc(it.id)}">${tile}<div>
        <div class="t">${esc(it.company || "Company not stated")}</div><div class="s">${esc(it.title)}</div>
        <div class="s">${esc(it.closes ? left(it.closes) : "Closes when filled")} · ${esc(extra)}</div></div></a>`;
    };
    for (const [label, test] of groups) {
      const g = dated.filter(i => !used.has(i.id) && test(daysLeft(i.closes)));
      g.forEach(i => used.add(i.id));
      if (g.length) html += `<div class="group">${esc(label)}</div>` + g.map(row).join("");
    }
    if (undated.length) html += `<div class="group">No fixed closing date</div>` + undated.map(row).join("");
    $("#dates").innerHTML = html || `<div class="empty"><b>No deadlines</b>Nothing is open right now.</div>`;
  }

  // ---------- opening soon + employer pages
  function wlRow(w) {
    const st = String(w.status || "not checked");
    const cls = st === "open" ? "open" : st === "error" ? "error" : "";
    return `<div class="wl"><a href="${esc(w.url)}" target="_blank" rel="noopener">${esc(w.name)}</a>
      <span class="state ${cls}">${esc(st)}</span>
      <p>${esc([w.opens ? "Usually opens " + w.opens : "", w.locations].filter(Boolean).join(" · "))}</p>
      <p>${esc(w.programmes)}${w.entry ? " – " + esc(w.entry) : ""}</p></div>`;
  }
  function renderSoon() {
    $("#upcoming").innerHTML = (DATA.upcoming || []).map(wlRow).join("") || `<div class="empty">Nothing due in the next three months.</div>`;
    $("#watch").innerHTML = (DATA.watch || []).map(wlRow).join("");
  }

  // ---------- alerts tab
  const isIOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const standalone = navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
  const canPush = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  // shown inside another page (e.g. a preview): no notifications or Home Screen install from there
  const framed = (() => { try { return window.self !== window.top; } catch (e) { return true; } })();

  function github() {
    const h = location.hostname;
    if (!h.endsWith(".github.io")) return null;
    const owner = h.split(".")[0];
    const first = location.pathname.split("/").filter(Boolean)[0];
    const repo = first && !/\.(html|json)$/.test(first) ? first : h;
    const base = `https://github.com/${owner}/${repo}`;
    return {secrets: `${base}/settings/secrets/actions/new`, actions: `${base}/actions/workflows/scan.yml`};
  }

  async function makeKeys() {
    const kp = await crypto.subtle.generateKey({name: "ECDSA", namedCurve: "P-256"}, true, ["sign", "verify"]);
    const raw = new Uint8Array(await crypto.subtle.exportKey("raw", kp.publicKey));
    const jwk = await crypto.subtle.exportKey("jwk", kp.privateKey);
    return {pub: b64u(raw), d: jwk.d};
  }

  async function currentSub() {
    if (!canPush) return null;
    // serviceWorker.ready never settles if the worker can't start (e.g. Private Browsing), so give up after 4s
    const wait = new Promise(r => setTimeout(() => r(null), 4000));
    try { return await Promise.race([navigator.serviceWorker.ready.then(r => r.pushManager.getSubscription()), wait]); }
    catch (e) { return null; }
  }

  async function turnOn(btn) {
    btn.disabled = true;
    try {
      const perm = await Notification.requestPermission();
      if (perm !== "granted") {
        toast("Notifications are switched off for this app. Turn them on in iPhone Settings › Notifications › Apprentices.");
        return;
      }
      const reg = await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      let keys = S.push && S.push.pub ? S.push : null;
      if (sub && (!keys || sub.options && sub.options.applicationServerKey &&
          b64u(new Uint8Array(sub.options.applicationServerKey)) !== keys.pub)) {
        await sub.unsubscribe();                 // made with other keys: start again
        sub = null;
      }
      if (!keys) keys = await makeKeys();
      if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: fromB64u(keys.pub)});
      const j = sub.toJSON();
      const home = location.origin + location.pathname.replace(/[^/]*$/, "");
      const code = "SWAPP1." + b64u(new TextEncoder().encode(JSON.stringify({s: {endpoint: j.endpoint, keys: j.keys}, k: keys.d, p: keys.pub, c: home})));
      S.push = {pub: keys.pub, d: keys.d, code, endpoint: j.endpoint, fp: await sha1(j.endpoint)};
      save();
      toast("Notifications are on for this phone. Now copy the code to GitHub (step 2).");
    } catch (e) {
      toast("Couldn't turn on notifications: " + (e && e.message || e));
    } finally {
      btn.disabled = false;
      renderPush();
    }
  }

  async function renderPush() {
    const box = $("#push");
    const gh = github();
    const srv = (DATA && DATA.push) || {};
    const sub = framed || (isIOS && !standalone) ? null : await currentSub();
    const mine = S.push && sub && sub.endpoint === S.push.endpoint;
    const linked = mine && (srv.fingerprints || []).includes(S.push.fp);
    let html = "";

    if (framed) {
      html = `<div class="panel"><h3>This is a preview</h3>
        <p>Notifications come from your own copy of the app, which your scanner publishes on your GitHub website.
        Open that address in Safari and add it to your Home Screen (README: <b>The phone app</b>).</p></div>`;
    } else if (isIOS && !standalone) {
      html = `<div class="panel"><h3>First, add this app to your Home Screen</h3>
        <p>iPhones only show notifications from web apps opened from the Home Screen.</p>
        <ol><li>In Safari, tap the <b>Share</b> button (the square with an arrow).</li>
        <li>Scroll down and tap <b>Add to Home Screen</b>, then <b>Add</b>.</li>
        <li>Open <b>Apprentices</b> from your Home Screen and come back to this tab.</li></ol></div>`;
    } else if (!canPush) {
      html = `<div class="panel"><h3>Notifications aren't available here</h3>
        <p>Open this app from your iPhone's Home Screen (iOS 16.4 or later), or in Chrome, Edge or Firefox on a computer.</p></div>`;
    } else if (Notification.permission === "denied") {
      html = `<div class="panel"><h3>Notifications are switched off</h3>
        <p>Turn them on in <b>Settings › Notifications › Apprentices</b>, then come back here.</p></div>`;
    } else if (!mine) {
      html = `<div class="panel"><h3>Step 1 · Turn on notifications</h3>
        <p>Your phone asks you to allow them. Nothing is sent anywhere until you finish step 2.</p>
        <button id="p-on" class="btn wide" type="button">Turn on notifications</button></div>`;
    } else {
      html = `<div class="panel"><h3>Step 1 · Notifications are on for this phone</h3>
        <button id="p-test" class="btn ghost wide" type="button">Show a test notification</button></div>
        <div class="panel"><h3>Step 2 · Give your scanner this phone's code</h3>
        <p>This code lets your scanner (and nobody else) send notifications to this phone. Keep it private.</p>
        <textarea id="p-code" class="code" readonly aria-label="Notification code">${esc(S.push.code)}</textarea>
        <div class="btns"><button id="p-copy" class="btn wide" type="button">Copy the code</button>
        ${gh ? `<a class="btn ghost wide" href="${esc(gh.secrets)}" target="_blank" rel="noopener">Open GitHub to paste it</a>` : ""}</div>
        <ol><li>On GitHub, ${gh ? "the page that opens is" : "open your repository's"} <b>Settings › Secrets and variables › Actions › New repository secret</b>.</li>
        <li>Name: <b>PUSH_SETUP</b> &nbsp;·&nbsp; Secret: paste the code. Tap <b>Add secret</b>.</li>
        <li>Already added one? Edit <b>PUSH_SETUP</b> and paste this code instead (or add it on a new line to keep another phone).</li></ol></div>
        <div class="panel"><h3>Step 3 · Send yourself a test</h3>
        <p>On GitHub, open <b>Actions › Apprenticeship scan › Run workflow</b> and choose <b>send a test notification</b>.</p>
        ${gh ? `<a class="btn ghost wide" href="${esc(gh.actions)}" target="_blank" rel="noopener">Open the scan on GitHub</a>` : ""}</div>`;
    }

    let st;
    if (linked && srv.last_ok) st = ["ok", `Connected. The last notification was sent ${ago(srv.last_ok)}.`];
    else if (linked) st = ["ok", "Connected. You'll get a notification when the next new apprenticeship appears."];
    else if (srv.error) st = ["bad", `Last attempt failed: ${srv.error}`];
    else if (mine && srv.configured) st = ["", "GitHub has a code, but not this phone's yet – paste this phone's code (step 2). It's checked at the next scan."];
    else if (srv.configured) st = ["", `Your scanner sends notifications to ${srv.devices} phone${srv.devices === 1 ? "" : "s"}.`];
    else st = ["", "Your scanner hasn't got a phone code yet, so it isn't sending notifications."];
    html += `<div class="status ${st[0]}"><i></i><span>${esc(st[1])}</span></div>`;
    if (S.push) html += `<p><button id="p-reset" class="btn ghost" type="button">Start notifications again</button></p>`;
    box.innerHTML = html;
  }

  // "faa_web" -> "Find an Apprenticeship", "page:ICAEW - jobs" -> "ICAEW - jobs"
  const SRC = {faa_api: "Find an Apprenticeship", faa_web: "Find an Apprenticeship", faa_website: "Find an Apprenticeship",
    nhs_jobs: "NHS Jobs", reed: "Reed", adzuna: "Adzuna", jooble: "Jooble", research: "research (checked by hand)",
    pages: "job boards and providers", watchlist: "employer careers pages", "link check": "advert link check"};
  const srcName = s => SRC[s] || String(s || "").replace(/^(?:page|watch):/, "");

  function renderScan() {
    const rows = (DATA.sources || []).map(s => `<tr><td>${esc(srcName(s.name))}</td><td>${esc(s.status)} – ${esc(s.message)}${
      s.earlier ? `<div class="sub">at the last full scan, ${esc(ago(s.earlier))}</div>` : ""}</td></tr>`).join("");
    $("#scan").innerHTML = `<p class="lead">Last ${DATA.quick ? "quick check" : "full scan"} ${esc(ago(DATA.generated_utc))}. What each source returned:</p>
      <div style="overflow-x:auto"><table>${rows}</table></div>`;
    $("#gone").innerHTML = (DATA.gone || []).map(g => `<div class="wl"><a href="${esc(g.url)}" target="_blank" rel="noopener">${esc(g.company)}</a>
      <p>${esc(g.title)}</p><p>${esc(g.why)}</p></div>`).join("") || `<div class="empty">Nothing yet.</div>`;
  }

  // ---------- advert sheet
  let openId = null;
  function openSheet(id, fallbackUrl) {
    const it = byId(id);
    const body = $("#d-body");
    if (!it) {
      if (!fallbackUrl) return;
      body.innerHTML = `<h2 id="d-title">This advert isn't in the latest results</h2>
        <p class="lead">It may have closed since the notification was sent.</p>
        <a class="btn wide" href="${esc(fallbackUrl)}" target="_blank" rel="noopener">Open the page anyway</a>`;
    } else {
      const n = daysLeft(it.closes);
      const facts = [
        ["Closes", it.closes ? `${fmtDate(it.closes)} (${left(it.closes)})` : "No fixed date – closes when filled"],
        ["Where", it.location || "Not stated" + (it.national ? " (national role)" : "")],
        ["Level", it.level ? `Level ${it.level}` : "Not stated"],
        ["Entry", it.entry],
        ["Starts", it.start ? fmtDate(it.start) : ""],
        ["Pay", it.wage],
        ["Fits", it.fit],
        ["Found on", [...new Set([it.source].concat(it.also || []).map(srcName))].join(", ")],
        ["Link check", it.link === "live" ? `Advert was live on ${it.link_checked}` : it.link ? it.link : ""],
      ].filter(f => f[1]);
      body.innerHTML = `<div class="co">${esc(it.company || "Company not stated")}</div>
        <h2 id="d-title">${esc(it.title)}</h2>
        <div class="tags"><span class="tag ok">${esc(BUCKET[it.bucket] || it.bucket)}</span>${it.closes ? `<span class="tag ${n <= 7 ? "hot" : ""}">${esc(left(it.closes))}</span>` : ""}
        ${it.unconfirmed ? '<span class="tag hot">Not confirmed – check the advert</span>' : ""}</div>
        <div class="btns"><a class="btn wide" href="${esc(it.url)}" target="_blank" rel="noopener">Open the advert</a></div>
        <dl class="facts">${facts.map(f => `<dt>${esc(f[0])}</dt><dd>${esc(f[1])}</dd>`).join("")}</dl>
        ${it.requirement ? `<div class="quote">“${esc(it.requirement)}”</div>` : ""}
        ${it.reasons.length ? `<p><b>Worth checking because</b></p><ul class="why">${it.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
        ${it.highlights.length ? `<p><b>Why it's listed</b></p><ul class="why">${it.highlights.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
        ${it.gcse.length ? `<p class="lead">${esc(it.gcse.join(" · "))}</p>` : ""}
        ${it.note ? `<p><b>Notes</b><br>${esc(it.note)}</p>` : ""}
        <div class="btns">
          <button class="btn ghost wide" type="button" data-star="${esc(it.id)}" aria-pressed="${!!S.saved[it.id]}">${S.saved[it.id] ? "Saved ✓ – tap to remove" : "Save for later"}</button>
          <button class="btn ghost wide" type="button" data-applied="${esc(it.id)}" aria-pressed="${!!S.applied[it.id]}">${S.applied[it.id] ? `Applied on ${esc(S.applied[it.id])} – tap to undo` : "I've applied"}</button>
        </div>
        <p class="lead" style="margin-top:16px">Always read the full advert before applying: requirements are read automatically and can be wrong.
          If you're close to the grades, apply anyway – many employers make contextual offers.</p>`;
    }
    openId = it ? it.id : null;
    $("#sheet").hidden = false;
    document.body.style.overflow = "hidden";
    $("#d-close").focus();
    if (it && !history.state) {
      try { history.pushState({sheet: 1}, "", framed ? undefined : `?ad=${it.id}`); } catch (e) { /* sandboxed */ }
    }
  }
  function closeSheet(fromHistory) {
    if ($("#sheet").hidden) return;
    $("#sheet").hidden = true;
    document.body.style.overflow = "";
    openId = null;
    try {
      if (!fromHistory && history.state && history.state.sheet) history.back();
      else if (location.search && !framed) history.replaceState(null, "", location.pathname);
    } catch (e) { /* sandboxed */ }
  }

  // ---------- render all
  function render() {
    if (!DATA) return;
    renderHead();
    renderAds();
    renderDates();
    renderSoon();
    renderScan();
    renderPush();
    if (openId) openSheet(openId);
  }

  function show(v) {
    view = v;
    for (const s of document.querySelectorAll(".view")) s.hidden = s.id !== `v-${v}`;
    for (const b of document.querySelectorAll("#tabs button")) {
      if (b.dataset.v === v) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    }
    window.scrollTo(0, 0);
  }

  async function load(manual) {
    try {
      const r = await fetch("data.json", {cache: "no-store"});
      if (!r.ok) throw new Error("HTTP " + r.status);
      DATA = await r.json();
      loadedAt = Date.now();
      render();
      if (manual) toast(`Up to date – last scan ${ago(DATA.generated_utc)}.`);
      S.seen = DATA.generated;               // next visit, only newer adverts count as new
      save();
    } catch (e) {
      if (!DATA) $("#updated").textContent = "Couldn't load the results. Check your connection and tap refresh.";
      else if (manual) toast("You're offline – showing the last results.");
    }
  }

  // ---------- events
  document.addEventListener("click", e => {
    const t = e.target.closest("button, a");
    if (!t) return;
    if (t.dataset.open) { e.preventDefault(); openSheet(t.dataset.open); return; }
    if (t.dataset.star) {
      const id = t.dataset.star;
      if (S.saved[id]) delete S.saved[id]; else S.saved[id] = new Date().toISOString().slice(0, 10);
      save(); render();
      toast(S.saved[id] ? "Saved. Find it under Saved." : "Removed from saved.");
      return;
    }
    if (t.dataset.applied) {
      const id = t.dataset.applied;
      if (S.applied[id]) delete S.applied[id];
      else { const d = new Date(); S.applied[id] = `${d.getDate()} ${MONTHS[d.getMonth()]}`; }
      save(); render();
      return;
    }
    if (t.dataset.filter) { filter = t.dataset.filter; renderAds(); return; }
    if (t.dataset.fig) {
      show("ads");
      filter = t.dataset.fig === "match" ? "match" : "all";
      if (t.dataset.fig === "soon") { show("dates"); return; }
      renderAds();
      return;
    }
    if (t.dataset.v) { show(t.dataset.v); return; }
    if (t.id === "refresh") { load(true); return; }
    if (t.id === "d-close") { closeSheet(); return; }
    if (t.id === "d-share") {
      const it = byId(openId);
      if (it && navigator.share) navigator.share({title: `${it.company} – ${it.title}`, url: it.url}).catch(() => {});
      else if (it) navigator.clipboard.writeText(it.url).then(() => toast("Link copied."));
      return;
    }
    if (t.id === "p-on") { turnOn(t); return; }
    if (t.id === "p-copy") {
      const ta = $("#p-code");
      navigator.clipboard.writeText(S.push.code).then(() => toast("Code copied. Paste it into GitHub as PUSH_SETUP."),
        () => { ta.focus(); ta.select(); toast("Select all and copy the code."); });
      return;
    }
    if (t.id === "p-test") {
      navigator.serviceWorker.ready.then(r => r.showNotification("Notifications are working", {
        body: "This test came from the app on this phone. Step 3 checks your scanner can reach it too.",
        icon: "icons/icon-192.png", tag: "test"})).catch(err => toast("Test failed: " + err.message));
      return;
    }
    if (t.id === "p-reset") {
      currentSub().then(s => s && s.unsubscribe()).finally(() => {
        delete S.push; save(); renderPush();
        toast("Notifications reset. Turn them on again and paste the new code into GitHub.");
      });
    }
  });
  $("#sheet").addEventListener("click", e => { if (e.target.id === "sheet") closeSheet(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeSheet(); });
  window.addEventListener("popstate", () => closeSheet(true));
  $("#q").addEventListener("input", e => {
    query = e.target.value;
    if (query && !["all", "saved", "applied"].includes(filter)) filter = "all";
    renderAds();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    if (navigator.clearAppBadge) navigator.clearAppBadge().catch(() => {});
    if (Date.now() - loadedAt > 5 * 6e4) load();
  });

  // ---------- start
  try {                                    // a sandboxed preview frame refuses service workers
    if ("serviceWorker" in navigator && !framed) {
      navigator.serviceWorker.register("sw.js").catch(() => {});
      navigator.serviceWorker.addEventListener("message", e => {
        const m = e.data || {};
        if (m.type === "open") { show("ads"); if (m.id || m.url) openSheet(m.id, m.url); }
      });
    }
    if (navigator.clearAppBadge) navigator.clearAppBadge().catch(() => {});
  } catch (e) { /* no offline mode or notifications here */ }
  const params = new URLSearchParams(location.search);
  load().then(() => {
    if (params.get("ad")) {
      try { history.replaceState(null, "", location.pathname); } catch (e) { /* sandboxed */ }
      openSheet(params.get("ad"), params.get("u"));
    }
    if (params.get("tab")) show(params.get("tab"));
  });
}
