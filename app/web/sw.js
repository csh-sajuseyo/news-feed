'use strict';
// 한숨에 — 화면 껍데기와 마지막 자료를 담아 둔다(밖에서 끊겨도 마지막 브리핑 읽기). 늘 새 것 먼저, 안 되면 담아 둔 것.
const SHELL = 'hansume-v2', DATA = 'hansume-data';
const FILES = ['/', '/style.css', '/app.js', '/manifest.webmanifest', '/icon-192.png', '/icon-512.png', '/badge.png'];
self.addEventListener('install', (e) => e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener('activate', (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== SHELL && k !== DATA).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('message', (e) => { if (e.data === 'skip') self.skipWaiting(); });
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  const keep = ['/api/meta', '/api/briefs', '/api/tab'].includes(u.pathname);
  if (u.pathname.startsWith('/api/') && !keep) return;
  e.respondWith(fetch(e.request).then((r) => {
    if (r.ok && keep) { const c = r.clone(); caches.open(DATA).then((d) => d.put(e.request, c)); }
    return r;
  }).catch(() => caches.match(u.pathname === '/index.html' ? '/' : e.request)));
});
self.addEventListener('push', (e) => e.waitUntil((async () => {
  let p; try { p = e.data.json(); } catch { p = {}; }
  await self.registration.showNotification(p.title || '☀ 아침 브리핑', { body: p.body || '오늘 브리핑이 왔어요.', tag: p.tag || 'brief', icon: '/icon-192.png', badge: '/badge.png', data: { url: p.url || '/' } });
})()));
self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || '/', location.origin);
  if (url.origin !== location.origin) return;
  e.waitUntil(self.clients.openWindow(url.href));
});
