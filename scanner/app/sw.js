// Service worker: keeps a copy of the app for offline use and shows the scanner's notifications.
const VERSION = "__VERSION__";
const SHELL_CACHE = "apprentices-shell-" + VERSION;
const DATA_CACHE = "apprentices-data";
const FONT_CACHE = "apprentices-fonts";
const SHELL = ["./", "index.html", "app.css", "app.js", "manifest.webmanifest",
  "icons/apple-touch-icon.png", "icons/icon-192.png", "icons/icon-512.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(SHELL_CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.startsWith("apprentices-shell-") && k !== SHELL_CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === self.location.origin && url.pathname.endsWith("/data.json")) {
    // latest results when online, the last copy when not
    e.respondWith(fetch(req).then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(DATA_CACHE).then(c => c.put("data.json", copy)); }
      return res;
    }).catch(() => caches.open(DATA_CACHE).then(c => c.match("data.json")).then(r => r || Response.error())));
    return;
  }
  if (url.origin === self.location.origin) {
    if (url.pathname.endsWith("/report.html")) return;            // always fresh from the network
    e.respondWith(caches.open(SHELL_CACHE).then(c =>
      c.match(req.mode === "navigate" ? "index.html" : req, {ignoreSearch: true})
        .then(hit => hit || fetch(req))));
    return;
  }
  if (/fonts\.(googleapis|gstatic)\.com$/.test(url.hostname)) {
    e.respondWith(caches.open(FONT_CACHE).then(c => c.match(req).then(hit => {
      const net = fetch(req).then(res => { c.put(req, res.clone()); return res; }).catch(() => hit);
      return hit || net;
    })));
  }
});

self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = {body: e.data ? e.data.text() : ""}; }
  const shown = self.registration.showNotification(d.title || "New apprenticeship", {
    body: d.body || "Open the app to see it.",
    tag: d.id || undefined,
    data: {id: d.id || "", url: d.url || ""},
    icon: "icons/icon-192.png",
    badge: "icons/icon-192.png",
  });
  const badge = d.n && self.navigator && self.navigator.setAppBadge ? self.navigator.setAppBadge(d.n).catch(() => {}) : null;
  e.waitUntil(Promise.all([shown, badge]));
});

self.addEventListener("notificationclick", e => {
  e.notification.close();
  const {id, url} = e.notification.data || {};
  const target = new URL("./", self.registration.scope);
  if (id) target.searchParams.set("ad", id);
  if (url) target.searchParams.set("u", url);
  e.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then(list => {
    for (const c of list) {
      if (c.url.startsWith(self.registration.scope) && "focus" in c) {
        c.postMessage({type: "open", id, url});
        return c.focus();
      }
    }
    return self.clients.openWindow(target.href);
  }));
});
