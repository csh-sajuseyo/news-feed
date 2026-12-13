// 한숨에 화면 캡처 + 자동 점검(디자인 시스템 v1.2 「자기 검사」). 폰 412×915, 라이트·다크, 오프라인.
// 쓰는 법: node tools/ui_check.mjs --url http://127.0.0.1:18775 --out <캡처 폴더> --prefix 후 [--check]
// 점검 함수는 hancut/docs/디자인시스템/시안/만들기.mjs 의 CHECK_BASE·CHECK_ZOOM·CHECK_FOLD·CHECK_STATE 를 그대로 옮김(그쪽이 바뀌면 같이).
// shortcut: playwright-core 를 한컷에 node_modules 에서 빌려 씀 — news-feed 에 node 의존성을 두게 되면 옮긴다.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire('C:/CodexProjects/hancut/package.json')('playwright-core');

const argv = process.argv.slice(2);
const arg = (k, d) => (argv.includes(k) ? argv[argv.indexOf(k) + 1] : d);
const URL0 = arg('--url', 'http://127.0.0.1:18775');
const OUT = path.resolve(arg('--out', '.'));
const PRE = arg('--prefix', '후');
const CHECK = argv.includes('--check');
fs.mkdirSync(OUT, { recursive: true });

const CHECK_BASE = () => {
  const out = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) out.push(`가로 넘침 ${innerWidth}px`);
  for (const el of document.querySelectorAll('p:not(.t-meta):not(.tag-line):not(.updated):not(.change-note):not(.endcap-meta):not(.hint), .item-body, .lead, dd')) {
    const f = parseFloat(getComputedStyle(el).fontSize); if (el.offsetParent && f < 15.5 && !el.closest('.decide-facts dt, .stale, .error')) out.push(`작은 문장 ${f}px: ${el.textContent.trim().slice(0, 12)}`); }
  const hits = [...document.querySelectorAll('a[href], button, label.option, .tab, input')].filter((el) => el.offsetParent && !el.closest('[hidden]'));
  for (const el of hits) { if (el.matches('input')) continue; const r = el.getBoundingClientRect(); if (r.height && r.height < 44) out.push(`작은 누르는 곳 ${Math.round(r.height)}px: ${el.textContent.trim().slice(0, 10)}`); }
  for (const el of hits) { const inner = el.querySelector('a[href], button'); if (inner && !el.matches('label')) out.push(`누르는 곳 안에 누르는 곳: ${el.textContent.trim().slice(0, 10)}`); }
  const rs = hits.filter((el) => !el.matches('input')).map((el) => [el, el.getBoundingClientRect()]);
  for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) { const [a, ra] = rs[i], [b, rb] = rs[j];
    if (a.contains(b) || b.contains(a)) continue;
    const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (ox > 2 && oy > 2) out.push(`누르는 곳 겹침: ${a.textContent.trim().slice(0, 8)} / ${b.textContent.trim().slice(0, 8)}`); }
  if (document.querySelectorAll('sup').length) out.push(`위첨자 ${document.querySelectorAll('sup').length}개`);
  const rgb = (c) => (c.match(/[\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0);
  const bgOf = (el) => { for (let e = el; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length >= 3 && (c[3] === undefined || c[3] > 0.9)) return c; } return rgb(getComputedStyle(document.body).backgroundColor); };
  const seen = new Set();
  for (const el of document.querySelectorAll('body *')) {
    if (!el.offsetParent || el.closest('[hidden], svg') || ![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
    const cs = getComputedStyle(el); const fg = rgb(cs.color); const bg = bgOf(el);
    const [x, y] = [lum(fg), lum(bg)].sort((a, b) => b - a); const cr = (x + 0.05) / (y + 0.05);
    if (cr < 4.5 && !el.closest(':disabled')) { const k = `${cs.color}/${bg}`; if (!seen.has(k)) { seen.add(k); out.push(`대비 ${cr.toFixed(2)}: ${el.textContent.trim().slice(0, 10)}`); } }
  }
  return out;
};
const CHECK_ZOOM = () => {
  const out = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) out.push('200%: 가로 넘침');
  for (const el of document.querySelectorAll('h1,h2,h3,button,.row-title,.item-title,.tab,a')) {
    if (!el.offsetParent || el.closest('.tabs')) continue; const cs = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 1 && cs.overflowX !== 'visible') out.push(`200%: 잘림 ${el.textContent.trim().slice(0, 10)}`);
    const r = el.getBoundingClientRect(); if (r.right > innerWidth + 1) out.push(`200%: 화면 밖 ${el.textContent.trim().slice(0, 10)}`); }
  return out;
};
const CHECK_FOLD = (sels) => sels.filter((s) => { const el = document.querySelector(s); if (!el) return true; const r = el.getBoundingClientRect(); return r.bottom > innerHeight || r.height === 0; }).map((s) => `접힘선 아래: ${s}`);
const CHECK_STATE = (offline) => {
  const out = [];
  if (offline && /\d+\s*(분|시간|일)\s*전/.test(document.body.innerText)) out.push('오프라인인데 「~전」 상대 시각');
  if (offline && !document.querySelector('.stale')) out.push('오프라인 띠 없음');
  if (!document.querySelector('.endcap')) out.push('끝 지점 없음');
  return out;
};
// 「끝났다는 기준」: 첫 화면에 핵심 소식 세 개(마지막 항목의 출처 줄까지)
const MUST = ['.items > li:nth-child(3) .item-title'];

const browser = await chromium.launch({ headless: true, channel: 'msedge' });
const report = [];
const settle = (p) => p.waitForLoadState('networkidle').then(() => p.evaluate(() => document.fonts.ready)).then(() => p.waitForTimeout(300));
try {
  for (const theme of ['light', 'dark']) {
    const tag = theme === 'light' ? '라이트' : '다크';
    const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, colorScheme: theme });
    const p = await ctx.newPage();
    const shot = async (name, offline = false, extra = []) => {
      await settle(p);
      await p.screenshot({ path: path.join(OUT, `${PRE}_${name}_${tag}.png`) });
      if (!CHECK) return;
      const probs = [...await p.evaluate(CHECK_BASE), ...await p.evaluate(CHECK_STATE, offline), ...extra];
      if (name.startsWith('아침') || name.startsWith('저녁')) {
        probs.push(...await p.evaluate(CHECK_FOLD, MUST));
        await p.evaluate(() => { document.documentElement.style.fontSize = '115%'; });
        probs.push(...(await p.evaluate(CHECK_FOLD, MUST)).map((x) => `115%: ${x}`));
        await p.evaluate(() => { document.documentElement.style.fontSize = '200%'; });
        probs.push(...await p.evaluate(CHECK_ZOOM));
        await p.evaluate(() => { document.documentElement.style.fontSize = ''; });
        await p.setViewportSize({ width: 320, height: 800 });
        if (await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)) probs.push('320px: 가로 넘침');
        await p.setViewportSize({ width: 412, height: 915 });
      }
      report.push(`${probs.length ? '✕' : '○'} ${name} ${tag}${probs.length ? ' — ' + probs.join(' / ') : ''}`);
    };
    await p.goto(`${URL0}/?b=morning`);
    await shot('아침판');
    await p.screenshot({ path: path.join(OUT, `${PRE}_아침판_전체_${tag}.png`), fullPage: true });
    await p.goto(`${URL0}/?b=evening`);   // 아침 판을 본 뒤 저녁 판: 「이미 봄」·달라진 것
    await shot('저녁판');
    await p.screenshot({ path: path.join(OUT, `${PRE}_저녁판_전체_${tag}.png`), fullPage: true });
    await p.goto(`${URL0}/?b=evening#ai`);
    await settle(p); await p.evaluate(() => scrollTo(0, document.querySelector('.tabs').offsetTop));
    await shot('AI탭');
    // 오프라인: 서비스 워커가 담아 둔 판으로
    await p.goto(`${URL0}/?b=evening`); await settle(p);
    await p.evaluate(() => Promise.race([navigator.serviceWorker.ready, new Promise((r) => setTimeout(r, 8000))])); await p.reload(); await settle(p);
    await ctx.setOffline(true);
    try { await p.reload(); await shot('오프라인', true); } catch (e) { report.push(`✕ 오프라인 ${tag} — 화면이 안 열림(${e.message.split('\n')[0]})`); }
    await ctx.close();
  }
} finally { await browser.close(); }
console.log(report.join('\n') || '캡처만 함');
