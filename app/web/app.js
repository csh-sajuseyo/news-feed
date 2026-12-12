'use strict';
// 한숨에(가칭) — 첫 화면은 브리핑, 탭은 주제별 최신 제목. 이름은 서버(app/config.py)에서 받는다.
const VER = 'v2';            // app/config.py VER 와 sw.js SHELL 과 같이 올린다
const KINDS = [['morning', '☀ 아침'], ['evening', '🌙 저녁'], ['weekly', '🗓 주간']];
const $ = (s) => document.querySelector(s);
let META = { name: '한숨에', tabs: [] };
let BRIEFS = {};

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'text') e.textContent = v; else if (k === 'on') e.addEventListener('click', v); else e.setAttribute(k, v);
  }
  for (const c of kids) if (c) e.append(c);
  return e;
}
const safe = (u) => /^https?:\/\//.test(u || '') ? u : '#';
function ago(iso) {
  if (!iso) return '';
  const m = Math.max(0, (Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 60) return `${Math.round(m)}분 전`;
  if (m < 60 * 24) return `${Math.round(m / 60)}시간 전`;
  return `${Math.round(m / 1440)}일 전`;
}
const hm = (iso) => iso ? new Date(iso).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', hour12: false }) : '—';
async function get(u) { const r = await fetch(u, { cache: 'no-store' }); if (!r.ok) throw new Error(r.status); return r.json(); }

function route() {
  const h = location.hash.slice(1);
  const tab = META.tabs.some((t) => t.key === h) ? h : 'brief';
  document.querySelectorAll('nav button').forEach((b) => b.classList.toggle('on', b.dataset.k === tab));
  if (tab === 'brief') showBrief(new URLSearchParams(location.search).get('b') || sessionStorage.getItem('kind') || '');
  else showTab(tab);
  window.scrollTo(0, 0);
}

// 줄 끝 작은 회색 출처(「뉴시스 · 동아일보 외 1」). 눌러 펼치면 요약 + 원문 링크.
function srcText(links) {
  const n = links.map((k) => k.source);
  return n.slice(0, 2).join(' · ') + (n.length > 2 ? ` 외 ${n.length - 2}` : '');
}
function fold(text, links, more) {
  return el('details', {}, el('summary', {}, document.createTextNode(text + ' '), el('span', { class: 'src', text: srcText(links) })),
    more ? el('p', { class: 'more', text: more }) : null,
    el('ul', { class: 'orig' }, ...links.map((k) => el('li', {}, el('a', { href: safe(k.url), target: '_blank', rel: 'noopener', text: `${k.title} ↗` }),
      el('span', { text: k.source })))));
}
function lines(sec) {
  return el('ul', {}, ...sec.lines.map((l) => el('li', {}, fold(l.t, l.links, l.s))));
}
function section(sec) {
  return el('section', { class: `card t-${sec.tab}` }, el('h2', { text: sec.name }), lines(sec),
    sec.why ? el('p', { class: 'why' }, el('b', { text: '왜 중요 ' }), document.createTextNode(sec.why)) : null);
}

function showBrief(kind) {
  const have = KINDS.filter(([k]) => BRIEFS[k]);
  if (!BRIEFS[kind]) {   // 기본: 가장 최근에 만든 판
    kind = (have.map(([k]) => k).sort((a, b) => (BRIEFS[b].made_at > BRIEFS[a].made_at ? 1 : -1))[0]) || 'morning';
  }
  sessionStorage.setItem('kind', kind);
  const v = $('#view');
  v.replaceChildren(el('div', { class: 'seg' }, ...KINDS.map(([k, n]) => {
    const b = el('button', { type: 'button', text: n, on: () => showBrief(k) });
    if (k === kind) b.classList.add('on');
    return b;
  })));
  const b = BRIEFS[kind];
  if (!b) { v.append(el('p', { class: 'muted', text: '아직 이 브리핑이 없습니다. 아침 07:00 · 저녁 18:30 · 주간 월 07:10에 만들어집니다.' })); return; }
  const when = `${b.day.slice(5).replace('-', '월 ')}일 ${hm(b.made_at)} · ${b.name}`;
  v.append(el('div', { class: 'lead' }, el('small', { text: when }), el('p', { text: b.one_line || '오늘의 주제별 정리' })));
  b.sections.forEach((s) => v.append(section(s)));
  if (b.next_watch && b.next_watch.length) v.append(el('div', { class: 'watch' }, el('h2', { text: '👀 다음 주 볼 신호' }), el('ul', {}, ...b.next_watch.map((t) => el('li', { text: t })))));
  if (b.signals && b.signals.length) v.append(el('div', { class: 'watch' }, el('h2', { text: '💡 오늘의 기술 신호 (한톨에로 보냄)' }),
    el('ul', {}, ...b.signals.map((s) => el('li', {}, fold(s.title, [{ source: s.source, url: s.url, title: s.headline || s.title }], s.gist))))));
  const by = b.made_by === 'haiku' ? 'AI 요약' : b.made_by === '제목만' ? '요약 없이 제목만(AI 쉼)' : `AI 요약(${b.made_by})`;
  v.append(el('p', { class: 'end', text: `브리핑 끝 · 기사 ${b.items_in}건에서 골랐음 · ${by}` }));
}

async function showTab(tab) {
  const v = $('#view');
  v.replaceChildren(el('p', { class: 'muted', text: '불러오는 중…' }));
  let d;
  try { d = await get(`/api/tab?t=${tab}`); } catch { v.replaceChildren(el('p', { class: 'muted', text: '서버에 닿지 않습니다. 노트북이 켜져 있는지 보세요.' })); return; }
  v.replaceChildren();
  d.briefs.forEach((s) => v.append(el('section', { class: `card t-${tab}` }, el('h2', { text: `${s.name} · ${hm(s.made_at)}` }), lines(s),
    s.why ? el('p', { class: 'why' }, el('b', { text: '왜 중요 ' }), document.createTextNode(s.why)) : null)));
  v.append(el('p', { class: 'sub', text: `최신 제목 ${d.items.length}건 · 누르면 원문(영어 제목은 펼침)` }));
  const meta = (r) => el('span', { text: `${r.source} · ${ago(r.published_at)}` });
  v.append(d.items.length ? el('div', { class: 'list' }, ...d.items.map((r) => r.ko   // 영어 제목: 우리말로 보이고, 펼치면 원 제목
    ? el('details', {}, el('summary', {}, document.createTextNode(r.ko), meta(r)),
      el('a', { class: 'orig1', href: safe(r.url), target: '_blank', rel: 'noopener', lang: 'en', text: `${r.title} ↗` }))
    : el('a', { href: safe(r.url), target: '_blank', rel: 'noopener' }, document.createTextNode(r.title), meta(r))))
    : el('p', { class: 'muted', text: '최근 3일 안 기사가 없습니다.' }));
}

// ── 알림(아침 브리핑 하루 한 번) ─────────────────────────────────────────
function b64(s) { const p = '='.repeat((4 - (s.length % 4)) % 4); const r = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from([...r].map((c) => c.charCodeAt(0))); }
async function pushState() {
  const btn = $('#push');
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return;
  const reg = await navigator.serviceWorker.ready;
  const s = await reg.pushManager.getSubscription();
  btn.hidden = false;
  btn.textContent = s ? '🔕 아침 알림 끄기' : '🔔 아침 알림 켜기';
  btn.onclick = async () => {
    btn.disabled = true;
    try {
      const cur = await reg.pushManager.getSubscription();
      if (cur) {
        await fetch('/api/unsubscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subscription: cur }) });
        await cur.unsubscribe();
      } else {
        if ((await Notification.requestPermission()) !== 'granted') return;
        const k = await get('/api/vapid');
        const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(k.key) });
        const r = await fetch('/api/subscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subscription: sub }) });
        if (!r.ok) { await sub.unsubscribe(); alert((await r.json()).why || '알림을 켜지 못했습니다'); }
      }
    } finally { btn.disabled = false; pushState(); }
  };
}

async function start() {
  try {
    [META, BRIEFS] = await Promise.all([get('/api/meta'), get('/api/briefs').then((r) => r.briefs)]);
  } catch {
    $('#view').replaceChildren(el('p', { class: 'muted', text: '서버에 닿지 않습니다. 노트북이 켜져 있고 Tailscale이 켜져 있는지 보세요.' }));
  }
  document.title = META.name;
  $('#appname').textContent = META.name;
  $('#today').textContent = new Date().toLocaleDateString('ko-KR', { month: 'long', day: 'numeric', weekday: 'short' });
  const nav = $('#tabs');
  nav.replaceChildren(el('button', { type: 'button', 'data-k': 'brief', text: '브리핑', on: () => { history.replaceState(null, '', '/#brief'); route(); } }),
    ...META.tabs.map((t) => el('button', { type: 'button', 'data-k': t.key, text: t.name, on: () => { location.hash = t.key; } })));
  $('#ver').textContent = `판 ${VER} · 자료 ${hm(META.gathered_at)}`;
  if (META.ver && META.ver !== VER) $('#newver').hidden = false;
  route();
}
$('#reload').addEventListener('click', async () => {
  const reg = 'serviceWorker' in navigator && await navigator.serviceWorker.getRegistration();
  if (reg) { await reg.update(); if (reg.waiting) reg.waiting.postMessage('skip'); }
  for (const k of await caches.keys()) await caches.delete(k);
  location.reload();
});
window.addEventListener('hashchange', route);
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').then((reg) => {
    reg.addEventListener('updatefound', () => { const w = reg.installing; w && w.addEventListener('statechange', () => { if (w.state === 'installed' && navigator.serviceWorker.controller) $('#newver').hidden = false; }); });
    pushState();
  }).catch(() => {});
}
start();
