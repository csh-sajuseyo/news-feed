'use strict';
// 한숨에 화면은 한톨에 「뉴스」 탭으로 옮겼다(12-21). 담아 둔 옛 화면을 지우고 열린 쪽을 새로 읽힌 뒤 물러난다.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith('hansume-')) await caches.delete(k);
  await self.clients.claim();
  for (const c of await self.clients.matchAll({ type: 'window' })) c.navigate(c.url).catch(() => {});
  await self.registration.unregister();
})()));
