'use strict';
// 한숨에 — 화면 껍데기와 마지막 자료를 담아 둔다(밖에서 끊겨도 마지막 브리핑 읽기). 늘 새 것 먼저, 안 되면 담아 둔 것.
const SHELL = 'hansume-v25', DATA = 'hansume-data';
const FILES = ['/', '/a-v25.css', '/a-v25.js', '/PretendardGOVVariable.woff2', '/manifest.webmanifest', '/icon-192.png', '/icon-512.png', '/badge.png'];
self.addEventListener('install', (e) => e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener('activate', (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== SHELL && k !== DATA).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('message', (e) => { if (e.data === 'skip') self.skipWaiting(); });
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  if (u.pathname.endsWith('.woff2')) return e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request)));   // 글꼴 5MB: 담아 둔 것 먼저
  if (e.request.mode === 'navigate' || /^\/a-v\d+\.(css|js)$/.test(u.pathname)) {
    return e.respondWith(caches.match(e.request, { ignoreSearch: true }).then((hit) => {
      const net = fetch(e.request).then((r) => { if (r.ok) { const c = r.clone(); caches.open(SHELL).then((d) => d.put(e.request.mode === 'navigate' ? '/' : e.request, c)); } return r; });
      return hit || net;
    }).catch(() => caches.match('/')));
  }
  const keep = ['/api/home', '/api/tab'].includes(u.pathname);
  if (u.pathname.startsWith('/api/') && !keep) return;
  e.respondWith(fetch(e.request).then((r) => {
    if (r.ok && keep) { const c = r.clone(); caches.open(DATA).then((d) => d.put(e.request, c)); }
    return r;
  }).catch(() => (e.request.mode === 'navigate' ? caches.match('/') : caches.match(e.request)).then((r) => {
    if (!r || !keep) return r;     // 담아 둔 자료라는 표시 — 화면이 「○시 저장한 판」을 띄운다(날짜는 담을 때의 Date 머리)
    const h = new Headers(r.headers); h.set('x-saved', '1');
    return new Response(r.body, { status: r.status, headers: h });
  })));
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
