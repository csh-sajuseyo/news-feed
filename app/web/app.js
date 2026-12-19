'use strict';
// 한숨에 — 세 가지 핵심 소식 → 지난 판과 달라진 것 → 분야 탭(위에 붙음) → 목록 줄 → 끝 지점. 디자인 시스템 v1.2(data-app="숨").
const VER = 'v22';            // app/config.py VER 와 sw.js SHELL 과 같이 올린다
const KINDS = [['morning', '아침'], ['evening', '저녁'], ['weekly', '주간']];
const NEXT = { morning: '저녁 판 18:30', evening: '내일 아침 판 07:00', weekly: '' };
const $ = (s) => document.querySelector(s);
let META = { name: '한숨에', tabs: [] };
let BRIEFS = {};
let TODAY = null;
let OFFLINE = null;          // 서비스 워커가 담아 둔 자료를 쓰면 그 저장 시각(Date)
let KIND = '', KEY = '';     // 지금 보는 판과 그 이름표(「2026-12-13-morning」)
let uid = 0;
// 시안 A 카드형(기본) · B 색 띠형(?look=b) — 12-13 성현님이 고르면 하나만 남긴다
document.documentElement.dataset.look = new URLSearchParams(location.search).get('look') === 'b' ? 'b' : 'a';
{ // 다크 모드: 기기 설정을 따른다(CSP가 인라인 스크립트를 막아 여기서)
  const m = matchMedia('(prefers-color-scheme: dark)');
  const t = () => { document.documentElement.dataset.theme = m.matches ? 'dark' : 'light'; document.querySelector('meta[name=theme-color]').content = m.matches ? '#121316' : '#FAFAF7'; };
  t(); m.addEventListener('change', t);
}

// 본 기사(주소) — 처음 본 판을 기억해 다른 판에서 「이미 봄」. 나흘 지나면 지움.
const SEEN = (() => { try { return JSON.parse(localStorage.getItem('seen') || '{}'); } catch { return {}; } })();
for (const [u, v] of Object.entries(SEEN)) if (Date.now() - v.at > 4 * 864e5) delete SEEN[u];
const LAST = Number(localStorage.getItem('visit') || 0);
localStorage.setItem('visit', String(Date.now()));
function see(urls) {
  let ch = false;
  for (const u of urls) if (u && !SEEN[u]) { SEEN[u] = { k: KEY, at: Date.now() }; ch = true; }
  if (ch) localStorage.setItem('seen', JSON.stringify(SEEN));
}
const seenBefore = (urls) => urls.some((u) => SEEN[u] && SEEN[u].k !== KEY);
const watch = new IntersectionObserver((es) => es.forEach((e) => {
  if (e.isIntersecting) { see(e.target.dataset.urls.split(' ')); watch.unobserve(e.target); }
}), { threshold: 0.6 });

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'text') e.textContent = v; else if (k === 'on') e.addEventListener('click', v); else e.setAttribute(k, v);
  }
  for (const c of kids) if (c) e.append(c);
  return e;
}
const safe = (u) => /^https?:\/\//.test(u || '') ? u : '#';
const pad = (n) => String(n).padStart(2, '0');
const hm = (iso) => { const d = new Date(iso); return iso && !isNaN(d) ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : '—'; };
const md = (d) => `${d.getMonth() + 1}월 ${d.getDate()}일`;
function when(iso) {          // 오프라인이면 「~전」 대신 날짜 붙은 시각(어제 판을 오늘처럼 보이지 않게)
  if (!iso) return '';
  const d = new Date(iso), m = Math.max(0, (Date.now() - d) / 60000);
  if (OFFLINE || m >= 60 * 24) return `${md(d)} ${hm(iso)}`;
  return m < 60 ? `${Math.round(m)}분 전` : `${Math.round(m / 60)}시간 전`;
}
async function get(u) {
  const r = await fetch(u, { cache: 'no-store' });
  if (!r.ok) throw new Error(r.status);
  if (r.headers.get('x-saved')) OFFLINE = new Date(r.headers.get('date') || Date.now());
  return r.json();
}
const LATER = (() => { try { const a = JSON.parse(localStorage.getItem('later') || '[]'); return Array.isArray(a) ? a : []; } catch { return []; } })();   // 나중에 읽기(이 폰에만)
const saveLater = () => { try { localStorage.setItem('later', JSON.stringify(LATER)); } catch { /* 저장 불가: 이번만 기억 */ } };
function laterBtn(title, links) {
  const u = urlsOf(links)[0];
  if (!u) return null;
  const has = () => LATER.some((x) => x.u === u);
  const b = el('button', { class: 'btn awk', type: 'button', on: () => {
    if (has()) LATER.splice(LATER.findIndex((x) => x.u === u), 1);
    else { LATER.unshift({ t: title, u, s: srcText(links) }); LATER.length = Math.min(LATER.length, 30); }
    saveLater(); b.textContent = label();
  } });
  const label = () => (has() ? '나중에 읽기에 담음 ✓ (빼려면 누르기)' : '나중에 읽기에 담기');
  b.textContent = label();
  return b;
}
function laterSection() {
  if (!LATER.length) return null;
  return fold('나중에 읽기', `${LATER.length}건 · 이 폰에만`, el('ul', { class: 'rows' }, ...LATER.map((x) => el('li', { class: 'row' },
    el('a', { class: 'row-link', href: safe(x.u), target: '_blank', rel: 'noopener' }, el('span', { class: 'row-title', text: x.t }), el('span', { class: 'row-meta', text: x.s })),
    el('button', { class: 'btn awk', type: 'button', text: '목록에서 빼기', on: () => { LATER.splice(LATER.indexOf(x), 1); saveLater(); showBrief(); } })))));
}
const chev = () => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('class', 'chev'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); s.innerHTML = '<path d="m6 9 6 6 6-6"/>'; return s; };
const urlsOf = (links) => links.map((k) => k.url).filter(Boolean);
function srcText(links) {
  const n = links.map((k) => k.source);
  return n.slice(0, 1).join('') + (n.length > 1 ? ` · 언론 ${n.length}곳` : '');
}
const origWord = () => (OFFLINE ? '원문(연결되면 열려요)' : '원문 ›');
const keyOf = (name) => (META.tabs.find((t) => t.name === name) || {}).key || null;   // 분야 색(style.css [data-k])
const WORDS = (() => { try { const w = JSON.parse(localStorage.getItem('words') || '{}'); return { f: w.f || [], m: w.m || [] }; } catch { return { f: [], m: [] }; } })();   // 따라가기(f)·빼기(m) 낱말(기기 저장)
const saveWords = () => { try { localStorage.setItem('words', JSON.stringify(WORDS)); } catch { /* 저장 불가: 이번만 기억 */ } syncWords(); };
// 알림이 켜진 폰이면 따라가기·빼기 낱말을 서버에도 알려 판 사이 알림에 쓴다(실패해도 화면엔 영향 없음)
async function syncWords() {
  try {
    const sub = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
    if (sub) await fetch('/api/words', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subscription: sub, follow: WORDS.f, mute: WORDS.m }) });
  } catch { /* 알림 미지원·서버 없음 */ }
}
const hasWord = (list, ...txt) => { const t = txt.join(' ').toLowerCase(); return list.some((w) => t.includes(w)); };
const muted = (...txt) => hasWord(WORDS.m, ...txt);
const FOLD = (()  => { try { return JSON.parse(localStorage.getItem('fold') || '{}'); } catch { return {}; } })();   // 접어 둔 섹션(기기 저장, 안 돼도 앱은 산다)
const saveFold = () => { try { localStorage.setItem('fold', JSON.stringify(FOLD)); } catch { /* 저장 불가: 이번만 기억 */ } };
// 접을 수 있는 섹션: 제목 줄 전체가 버튼, 뒤 목록을 접고 펴고, 접힘을 기억
function fold(title, meta, list, attrs) {
  const id = `s${++uid}`, key = `${(attrs && attrs['data-k']) || ''}|${title}`, shut = !!FOLD[key];
  list.id = id; list.hidden = shut;
  return el('section', { class: 'section', ...attrs }, el('div', { class: 'section-head' }, el('h2', { class: 't-head sec-title' },
    el('button', { class: 'sec-toggle', type: 'button', 'aria-expanded': String(!shut), 'aria-controls': id, 'data-fold': key },
      el('span', { text: title }), meta ? el('span', { class: 't-meta count-chip', text: meta }) : null, chev()))), list);
}
const foldbar = () => el('div', { class: 'foldbar' }, el('button', { class: 'btn text', type: 'button', id: 'foldall', text: '모두 접기' }));
function setOpen(b, open) {
  const t = document.getElementById(b.getAttribute('aria-controls'));
  if (!t) return;
  b.setAttribute('aria-expanded', String(open)); t.hidden = !open;
  if (b.dataset.fold) { if (open) delete FOLD[b.dataset.fold]; else FOLD[b.dataset.fold] = 1; saveFold(); syncFold(); }
  const li = b.closest('li.row');
  if (li && !open && li.dataset.urls) { see(li.dataset.urls.split(' ')); li.dataset.read = 'read'; }   // 열어 본 기사는 닫을 때 「읽음」
}
const syncFold = () => { const f = $('#foldall'); if (f) f.textContent = [...document.querySelectorAll('#view .sec-toggle')].some((x) => x.getAttribute('aria-expanded') === 'true') ? '모두 접기' : '모두 펴기'; };
function step(b, d) {         // 펼친 기사에서 이전·다음 기사로(접힌 섹션은 건너뜀)
  const all = [...document.querySelectorAll('#view .row-btn')].filter((x) => x.offsetParent);
  const n = all[all.indexOf(b) + d];
  if (!n) return false;
  setOpen(b, false); setOpen(n, true);
  n.closest('li').scrollIntoView({ block: 'start', behavior: 'smooth' });
  return true;
}
const head = (title, meta) => el('div', { class: 'section-head' }, el('h2', { class: 't-head sec-title', text: title }), meta ? el('span', { class: 't-meta', text: meta }) : null);

// 목록 줄 하나. 요약이 있거나 기사가 여럿이면 제목 줄이 펼치기 버튼, 아니면 줄 전체가 원문 링크.
async function flagAwkward(btn, text) {   // 어색한 글을 한 번 눌러 알림(서버가 공용 모음에 적음)
  btn.disabled = true;
  try {
    const r = await fetch('/api/awkward', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text }) });
    if (r.ok) { btn.textContent = '알려 주셨어요. 고맙습니다'; return; }
  } catch { /* 연결 끊김: 아래에서 다시 누를 수 있게 */ }
  btn.disabled = false;
  btn.textContent = '보내지 못했어요 · 다시 누르기';
}

async function explainIt(btn, box, text) {   // 어려운 줄을 쉬운 말 3줄로(서버가 AI에 묻고 하루 상한을 지킴)
  btn.disabled = true; btn.textContent = '푸는 중…';
  try {
    const r = await fetch('/api/explain', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text }) });
    const d = await r.json();
    if (r.ok && d.text) { box.textContent = d.text; box.hidden = false; btn.remove(); return; }
    box.textContent = d.error || '풀이를 만들지 못했어요'; box.hidden = false;
  } catch { box.textContent = '연결이 끊겼어요. 잠시 뒤 다시 눌러 주세요'; box.hidden = false; }
  btn.disabled = false; btn.textContent = '쉽게 풀어 줘';
}

function explainPair(title, more) {
  const box = el('p', { class: 'explain', hidden: '' });
  return [el('button', { class: 'btn awk', type: 'button', text: '쉽게 풀어 줘', on: (e) => explainIt(e.currentTarget, box, `${title} ${more}`) }), box];
}

function row(title, links, more, mark) {
  const urls = urlsOf(links);
  const state = mark === '이미 봄' ? 'read' : mark === '새' ? 'new' : null;
  const meta = el('span', { class: 'row-meta' },
    mark === '새' ? el('span', { class: 'read-mark' }, el('span', { class: 'dot', 'aria-hidden': 'true' }), '새') : mark ? el('span', { text: mark }) : null,
    mark ? ' · ' : null, srcText(links));
  const li = el('li', { class: 'row', 'data-read': state, 'data-urls': urls.join(' ') });
  if (!more && links.length <= 1) {
    li.append(el('a', { class: 'row-link', href: safe(links[0] && links[0].url), target: '_blank', rel: 'noopener' }, el('span', { class: 'row-title', text: title }), meta), laterBtn(title, links));
    return li;
  }
  const id = `m${++uid}`;
  li.append(el('button', { class: 'row-btn', type: 'button', 'aria-expanded': 'false', 'aria-controls': id },
    el('span', {}, el('span', { class: 'row-title', text: title }), more && more.trim() ? el('span', { class: 'row-lead', text: more }) : null, meta), chev()),
  el('div', { class: 'more', id, hidden: '' },
    el('ul', {}, ...links.map((k) => el('li', {}, el('a', { class: 'orig', href: safe(k.url), target: '_blank', rel: 'noopener' },
      el('span', { text: k.title || k.source }), el('span', { class: 't-meta', text: `${k.source} · ${origWord()}` }))))),
    laterBtn(title, links),
    ...(more && more.trim() ? explainPair(title, more) : []),
    more && more.trim() ? el('button', { class: 'btn awk', type: 'button', text: '문장이 어색해요', on: (e) => flagAwkward(e.currentTarget, `${title} ${more}`) }) : null,
    el('div', { class: 'pager' }, el('button', { class: 'btn', type: 'button', 'data-step': '-1', text: '‹ 이전' }), el('button', { class: 'btn', type: 'button', 'data-step': '1', text: '다음 기사 ›' }))));
  return li;
}

function prevOf(b) {          // 이 판 바로 앞에 만든 판
  return Object.values(BRIEFS).filter((x) => x !== b && x.made_at < b.made_at).sort((a, c) => (a.made_at < c.made_at ? 1 : -1))[0] || null;
}
const kindName = (k) => (KINDS.find(([x]) => x === k) || [k, k])[1];

// 세 가지 핵심 소식: 검사에서 빠졌거나 top3가 없던 판은 분야 줄(같은 기사 제외)로 셋을 채운다
function pickTop(b) {
  const items = (b.top3 || []).filter((it) => !muted(it.title, it.body)).slice(0, 3), used = new Set(items.flatMap((it) => urlsOf(it.links)));
  for (const s of b.sections) {
    if (items.length >= 3) break;
    const l = s.lines.find((x) => !muted(x.t, x.s) && !urlsOf(x.links).some((u) => used.has(u)));
    if (!l) continue;
    items.push({ title: l.t, body: l.s, links: l.links });
    urlsOf(l.links).forEach((u) => used.add(u));
  }
  return items;
}

// 읽어주기: 브라우저 음성(내려받기·비용 없음). 지원 안 하면 단추를 만들지 않는다
function speakBtn(items, oneLine) {
  const S = window.speechSynthesis;
  if (!S || !items.length) return null;
  const b = el('button', { class: 'btn awk', type: 'button', text: '핵심 소식 읽어주기' });
  const idle = () => { b.textContent = '핵심 소식 읽어주기'; };
  b.addEventListener('click', () => {
    if (S.speaking) { S.cancel(); idle(); return; }
    const u = new SpeechSynthesisUtterance([oneLine, ...items.map((it, i) => `${i + 1}번. ${it.title}. ${it.body || ''}`)].filter(Boolean).join(' '));
    u.lang = 'ko-KR'; u.onend = u.onerror = idle;
    S.speak(u); b.textContent = '읽는 중 · 멈추려면 누르기';
  });
  return b;
}

function showTop() {
  const b = BRIEFS[KIND], top = $('#top');
  $('#editions').replaceChildren(...KINDS.filter(([k]) => k !== 'weekly' || BRIEFS[k]).map(([k, n]) =>
    el('button', { type: 'button', text: n, 'aria-current': k === KIND ? 'date' : null, disabled: BRIEFS[k] ? null : '', on: () => pick(k) })));
  if (!b) {
    $('#updated').textContent = '';
    top.replaceChildren(el('p', { class: 'empty', text: '아직 이 판이 없어요. 아침 07:00 · 저녁 18:30 · 주간 월 07:10에 만들어져요.' }));
    return;
  }
  $('#updated').textContent = `${kindName(KIND)} 판 · ${md(new Date(b.made_at))} ${hm(b.made_at)} 만듦 · 기사 ${b.items_in}건에서 고름`;
  const items = pickTop(b);
  const ol = el('ol', { class: 'items' }, ...items.map((it) => {
    const urls = urlsOf(it.links), seen = seenBefore(urls);
    const li = el('li', { class: 'item', 'data-read': seen ? 'read' : null, 'data-urls': urls.join(' ') },
      el('h3', { class: 'item-title', text: it.title }), it.body ? el('p', { class: 'item-body', text: it.body }) : null,
      it.follow ? el('p', { class: 'follow' }, el('b', { text: `${it.follow.when} 판에 나온 소식 · ` }), `「${it.follow.was}」 → 이후: ${it.follow.now}`) : null,
      el('div', { class: 'src' }, el('span', { text: srcText(it.links) + (seen ? ' · 이미 봄' : '') }),
        el('a', { href: safe(it.links[0] && it.links[0].url), target: '_blank', rel: 'noopener', text: origWord() })));
    return li;
  }));
  top.replaceChildren(el('section', { class: 'section top3 hero-card' },
    el('div', { class: 'hero-tag' }, el('span', { class: 'tag', text: '오늘의 브리핑' }), el('span', { class: 't-meta', text: `${kindName(KIND)} 판 ${hm(b.made_at)}` })),
    b.one_line ? el('p', { class: 'hero-line', text: b.one_line }) : null,
    el('h2', { class: 'hero-sub', text: `핵심 소식 ${items.length}가지` }), speakBtn(items, b.one_line), ol));
  const card = todayCard(TODAY);
  if (card) top.append(card);
  // 지난 판과 달라진 것: 지난 판에 없던 기사로 만든 줄
  const p = prevOf(b);
  if (p) {
    const before = new Set(p.sections.flatMap((s) => s.lines.flatMap((l) => urlsOf(l.links))));
    const fresh = b.sections.flatMap((s) => s.lines.filter((l) => !urlsOf(l.links).some((u) => before.has(u))).map((l) => ({ ...l, tab: s.name })));
    top.append(el('section', { class: 'section changes' },
      head('지난 판과 달라진 것', `${kindName(p.kind)} 판 ${hm(p.made_at)}과 비교`),
      fresh.length ? el('ul', { class: 'rows' }, ...fresh.slice(0, 5).map((l) => el('li', { class: 'row' },
        el('a', { class: 'row-link', href: safe(l.links[0] && l.links[0].url), target: '_blank', rel: 'noopener' },
          el('span', { class: 'row-title', text: l.t }), el('span', { class: 'row-meta' }, el('span', { class: 'read-mark', text: '새' }), ` · ${l.tab} · ${srcText(l.links)}`)))))
        : el('p', { class: 't-meta', text: '새 소식이 없어요. 지난 판과 같은 소식이에요.' }),
      fresh.length > 5 ? el('p', { class: 't-meta more-note', text: `새 소식 ${fresh.length - 5}개 더 — 아래 분야 목록에 「새」로 표시` }) : null));
  }
  top.querySelectorAll('[data-urls]').forEach((e) => watch.observe(e));
}

// 오늘 숫자와 7일 일정 — 못 받으면 카드 없이 지나간다
const fmt = (v) => v.toLocaleString('ko-KR', { maximumFractionDigits: v >= 1000 ? 0 : 2 });
const monthDay = (s) => String(s).slice(5, 10).replace('-', '/');
function todayCard(t) {
  if (!t || (!t.nums.length && !t.events.length)) return null;
  return el('section', { class: 'section today' },
    head('오늘 숫자와 일정'),
    t.nums.length ? el('ul', { class: 'nums' }, ...t.nums.map((n) => {
      const c = n.unit === '%' ? n.change_pp : n.change_pct;
      return el('li', {}, el('a', { href: safe(n.url), target: '_blank', rel: 'noopener' },
        el('span', { class: 't-meta', text: `${n.short_ko} · ${monthDay(n.as_of)}` }),
        el('strong', { text: n.unit === '$' ? `$${fmt(n.value)}` : `${fmt(n.value)}${n.unit}` }),
        typeof c === 'number' ? el('span', { class: 't-meta', text: `${c > 0 ? '▲' : c < 0 ? '▼' : '–'} ${Math.abs(c)}${n.unit === '%' ? '%p' : '%'}` }) : null,
        KIND === 'weekly' && typeof n.week_chg === 'number' ? el('span', { class: 't-meta', text: `한 주 전보다 ${n.week_chg > 0 ? '▲' : n.week_chg < 0 ? '▼' : '–'} ${Math.abs(n.week_chg)}${n.unit === '%' ? '%p' : '%'}` }) : null));
    })) : null,
    t.events.length ? el('ul', { class: 'events' }, ...t.events.map((e) => el('li', {},
      el('a', { href: safe(e.url), target: '_blank', rel: 'noopener' },
        el('span', { class: 't-meta', text: `${monthDay(e.date_kst)} ${e.time_kst || ''}` }), el('span', { text: e.name_ko }))))) : null);
}

function endcap(title, meta) {
  return el('section', { class: 'endcap', 'aria-label': '끝' }, el('h2', { class: 'endcap-title', text: title }), el('p', { class: 'endcap-meta', text: meta }));
}

function showBrief() {
  const b = BRIEFS[KIND], v = $('#view');
  if (!b) { v.replaceChildren(); return; }
  const p = prevOf(b);
  const before = new Set(p ? p.sections.flatMap((s) => s.lines.flatMap((l) => urlsOf(l.links))) : []);
  const mark = (links) => { const u = urlsOf(links); return seenBefore(u) ? '이미 봄' : p && !u.some((x) => before.has(x)) ? '새' : ''; };
  const mine = (l) => hasWord(WORDS.f, l.t, l.s);
  v.replaceChildren(foldbar(), laterSection(), ...b.sections.map((s) => {
    const all = s.lines.filter((l) => !muted(l.t, l.s)), hid = s.lines.length - all.length;
    const lines = [...all.filter(mine), ...all.filter((l) => !mine(l))];   // 따라가는 낱말이 든 줄을 위로
    return fold(s.name, `${lines.length}건${hid ? ` · ${hid}개 뺌` : ''}`,
      el('ul', { class: 'rows' }, ...lines.map((l) => row(l.t, l.links, l.s, mark(l.links) || (mine(l) ? '내 낱말' : '')))), { 'data-k': keyOf(s.name) });
  }));
  if (b.signals && b.signals.length) v.append(fold('기술 신호', '한톨에로 보냄',
    el('ul', { class: 'rows' }, ...b.signals.map((s) => row(s.title, [{ source: s.source, url: s.url, title: s.headline || s.title }], s.gist, mark([{ url: s.url }]))))));
  if (b.next_watch && b.next_watch.length) v.append(fold('다음 주 볼 신호', '',
    el('ul', { class: 'rows' }, ...b.next_watch.map((t) => el('li', { class: 'row', text: t })))));
  const by = b.made_by === 'haiku' ? 'AI 요약' : b.made_by === '제목만' ? '요약 없이 제목만' : `AI 요약(${b.made_by})`;
  v.append(endcap('오늘 주요 소식을 다 확인했어요',
    [`${kindName(KIND)} 판 끝`, by, `뻔한 줄 ${b.dropped || 0}개 거름`, NEXT[KIND] && `다음 ${NEXT[KIND]}`].filter(Boolean).join(' · ')));
  v.querySelectorAll('[data-urls]').forEach((e) => watch.observe(e));
  syncFold();
}

function wordsBox() {
  const box = $('#words'), inp = el('input', { type: 'text', maxlength: '12', placeholder: '낱말 하나(예: 마포, 연예)', 'aria-label': '낱말' });
  const add = (k) => { const w = inp.value.trim().toLowerCase(); if (!w || WORDS.f.length + WORDS.m.length >= 20) return;
    WORDS.f = WORDS.f.filter((x) => x !== w); WORDS.m = WORDS.m.filter((x) => x !== w); WORDS[k].push(w); saveWords(); wordsBox(); route(); showTop(); };
  const chip = (k, w) => el('button', { class: 'btn chip', type: 'button', 'aria-label': `${w} 지우기`, text: `${k === 'f' ? '따라가기' : '뺌'} · ${w} ✕`,
    on: () => { WORDS[k] = WORDS[k].filter((x) => x !== w); saveWords(); wordsBox(); route(); showTop(); } });
  box.replaceChildren(el('p', { class: 't-meta', text: '낱말을 넣고 「따라가기」를 누르면 그 낱말이 든 소식이 위로, 「빼기」를 누르면 안 보여요. 알림을 켜 두면 따라가기 낱말이 든 새 소식은 판 사이에도 하루 두 번까지 알려 드려요.' }),
    inp, el('div', { class: 'chips' }, el('button', { class: 'btn', type: 'button', text: '따라가기', on: () => add('f') }), el('button', { class: 'btn', type: 'button', text: '빼기', on: () => add('m') })),
    el('div', { class: 'chips' }, ...WORDS.f.map((w) => chip('f', w)), ...WORDS.m.map((w) => chip('m', w))));
}

function findBox() {
  const inp = el('input', { type: 'text', maxlength: '30', placeholder: '낱말(예: 환율, 마포)', 'aria-label': '찾을 낱말' }), out = el('div', {});
  const go = async () => {
    const q = inp.value.trim(); if (!q) return;
    out.replaceChildren(el('p', { class: 't-meta', text: '찾는 중…' }));
    let d; try { d = await get(`/api/find?q=${encodeURIComponent(q)}`); } catch { out.replaceChildren(el('p', { class: 't-meta', text: '서버에 닿지 않아요. 잠시 뒤 다시 눌러 보세요.' })); return; }
    out.replaceChildren(d.found.length ? el('ul', { class: 'rows' }, ...d.found.map((f) => row(f.t, f.links, f.s, `${f.day.slice(5).replace('-', '/')} ${kindName(f.kind)}`)))
      : el('p', { class: 't-meta', text: `지난 8일 판에 「${q}」가 든 소식이 없어요.` }));
    out.querySelectorAll('[data-urls]').forEach((e) => watch.observe(e));
  };
  inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
  $('#find').replaceChildren(el('p', { class: 't-meta', text: '지난 8일 동안 만든 판에서 낱말이 든 소식을 찾아 원문 링크를 보여줘요.' }), inp, el('div', { class: 'chips' }, el('button', { class: 'btn', type: 'button', text: '찾기', on: go })), out);
}

// 서버에 안 닿을 때: 안내 + 다시 시도 단추
const offline = (retry) => el('div', { class: 'empty' },
  el('p', { text: '서버에 닿지 않아요. 노트북과 Tailscale이 켜져 있는지 보세요.' }),
  el('button', { class: 'btn', type: 'button', on: retry, text: '다시 시도' }));

async function showTab(tab) {
  const v = $('#view'), name = (META.tabs.find((t) => t.key === tab) || {}).name || tab;
  v.replaceChildren(el('p', { class: 'empty', text: '불러오는 중…' }));
  let d;
  try { d = await get(`/api/tab?t=${tab}`); } catch { v.replaceChildren(offline(() => showTab(tab))); return; }
  stale();
  v.replaceChildren(foldbar(), ...d.briefs.map((s) => fold(`${name} · ${kindName(s.kind)} 판 정리`, hm(s.made_at),
    el('ul', { class: 'rows' }, ...s.lines.filter((l) => !muted(l.t, l.s)).map((l) => row(l.t, l.links, l.s, seenBefore(urlsOf(l.links)) ? '이미 봄' : ''))), { 'data-k': tab })));
  const fresh = (r) => LAST && new Date(r.published_at) > LAST && !SEEN[r.url];
  v.append(fold('최신 제목', `${d.items.length}건`,
    d.items.length ? el('ul', { class: 'rows' }, ...d.items.filter((r) => !muted(r.ko, r.title)).map((r) => {
      const meta = `${r.source} · ${when(r.published_at)}`;
      const others = (r.others || []).map((o) => ({ source: o.source, url: o.url, title: o.title }));   // 같은 사건을 쓴 다른 언론(펼치면 링크)
      const li = row(r.ko || r.title, [{ source: meta, url: r.url, title: r.title }, ...others], r.ko ? ' ' : '', fresh(r) ? '새' : SEEN[r.url] ? '이미 봄' : '');
      return li;   // 영어 제목: 펼치면 원 제목과 원문 링크만
    })) : el('p', { class: 'empty', text: '최근 3일 안 기사가 없어요.' }), { 'data-k': tab }));
  v.append(endcap(`여기까지 최근 3일 ${name} 소식이에요`, '브리핑 탭에서 오늘 판을 볼 수 있어요'));
  syncFold();
}

function stale() {
  const s = $('#stale');
  s.hidden = !OFFLINE && !META.ai_stalled;
  if (!OFFLINE && META.ai_stalled) s.replaceChildren(el('span', {}, ...(META.ai_message === '브리핑 멈춤'
    ? [el('strong', { text: '브리핑 멈춤' }), ' · 오늘 판 정리가 오래 새로 안 만들어졌어요']
    : [el('strong', { text: '판단 멈춤' }), ' · 뉴스 영향 판단이 6시간 넘게 멈췄어요'])));
  if (OFFLINE) s.replaceChildren(el('span', {}, el('strong', { text: '오프라인' }), ` · ${md(OFFLINE)} ${hm(OFFLINE.toISOString())}에 저장한 판`), el('span', { text: '원문은 연결되면 열려요' }));
}

function route() {
  const h = location.hash.slice(1);
  const tab = META.tabs.some((t) => t.key === h) ? h : 'brief';
  document.querySelectorAll('.tab').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.k === tab)));
  $('#top').hidden = tab !== 'brief';   // 핵심 소식은 브리핑 탭에만(탭은 위에 한 번)
  if (tab === 'brief') showBrief(); else showTab(tab);
  const t = $('#tabs');
  if (window.scrollY > t.offsetTop) window.scrollTo(0, t.offsetTop);
}

function pick(kind) {
  if (!BRIEFS[kind]) {   // 기본: 가장 최근에 만든 판
    kind = Object.keys(BRIEFS).sort((a, b) => (BRIEFS[b].made_at > BRIEFS[a].made_at ? 1 : -1))[0] || 'morning';
  }
  KIND = kind;
  KEY = BRIEFS[kind] ? `${BRIEFS[kind].day}-${kind}` : '';
  sessionStorage.setItem('kind', kind);
  showTop();
  route();
}

// ── 알림(아침 브리핑 하루 한 번) ─────────────────────────────────────────
function b64(s) { const p = '='.repeat((4 - (s.length % 4)) % 4); const r = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from([...r].map((c) => c.charCodeAt(0))); }
async function pushState() {
  const btn = $('#push');
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return;
  const reg = await navigator.serviceWorker.ready;
  const s = await reg.pushManager.getSubscription();
  btn.hidden = false;
  btn.textContent = s ? '아침 알림 끄기' : '아침 알림 켜기';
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
    } finally { btn.disabled = false; syncWords(); pushState(); }
  };
}

async function start() {
  try {
    [META, BRIEFS] = await Promise.all([get('/api/meta'), get('/api/briefs').then((r) => r.briefs)]);
  } catch {
    $('#top').replaceChildren(offline(start));
    $('#view').replaceChildren();
    return;
  }
  stale();
  TODAY = await get('/api/today').catch(() => null);
  document.title = META.name;
  $('#appname').textContent = META.name;
  $('#tabs').replaceChildren(el('button', { class: 'tab', role: 'tab', type: 'button', 'data-k': 'brief', text: '브리핑', on: () => { history.replaceState(null, '', location.pathname + location.search); route(); } }),
    ...META.tabs.map((t) => el('button', { class: 'tab', role: 'tab', type: 'button', 'data-k': t.key, text: t.name, on: () => { location.hash = t.key; } })));
  wordsBox();
  findBox();
  $('#ver').textContent = `판 ${VER} · 자료 ${hm(META.gathered_at)}`;
  if (META.ver && META.ver !== VER) $('#newver').hidden = false;
  pick(new URLSearchParams(location.search).get('b') || sessionStorage.getItem('kind') || '');
}
document.addEventListener('click', (e) => {
  const a = e.target.closest('a[href^="http"]');
  if (a) see([a.href]);
  const s = e.target.closest('[data-step]');
  if (s) { if (!step(s.closest('li.row').querySelector('.row-btn'), Number(s.dataset.step))) { const t = s.textContent; s.textContent = Number(s.dataset.step) > 0 ? '마지막 기사예요' : '첫 기사예요'; setTimeout(() => { s.textContent = t; }, 1800); } return; }
  if (e.target.closest('#foldall')) {
    const bs = [...document.querySelectorAll('#view .sec-toggle')], shut = bs.some((x) => x.getAttribute('aria-expanded') === 'true');
    bs.forEach((x) => setOpen(x, !shut));
    return;
  }
  const b = e.target.closest('[aria-controls]');
  if (b) setOpen(b, b.getAttribute('aria-expanded') !== 'true');
});
// 좌우로 밀어 이전·다음 기사(펼친 기사 위에서만, 가로로 크게 밀었을 때만)
let tx = 0, ty = 0;
document.addEventListener('touchstart', (e) => { tx = e.touches[0].clientX; ty = e.touches[0].clientY; }, { passive: true });
document.addEventListener('touchend', (e) => {
  const r = e.target.closest('li.row'), b = r && r.querySelector('.row-btn[aria-expanded="true"]');
  const dx = e.changedTouches[0].clientX - tx, dy = e.changedTouches[0].clientY - ty;
  if (b && Math.abs(dx) > 70 && Math.abs(dx) > 2 * Math.abs(dy)) step(b, dx < 0 ? 1 : -1);
}, { passive: true });
const totop = $('#totop');
addEventListener('scroll', () => { totop.hidden = scrollY < 700; }, { passive: true });
totop.addEventListener('click', () => scrollTo({ top: 0, behavior: 'smooth' }));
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
