# Sources and why they were chosen

Rule: free, no login, no API key, published for automated readers (RSS / iCalendar / CSV download).
No paid sources, no paywalled sources, no sites whose terms forbid scraping. Each source is fetched
independently; one failing never stops the others (`run.py --check-sources` shows the state).
A source that answers 429 (too many requests) is left alone for 10, 20, then 30 minutes, or for its
`Retry-After` if that is longer (at most one day); skipped polls have no entry in `run_log.jsonl`.

## News and notices (every 5 minutes)

| name | URL | why |
|---|---|---|
| CoinDesk, Cointelegraph, Decrypt | official RSS | unchanged from v0.1 |
| Upbit, Binance | public notice APIs used by their own websites | unchanged from v0.1 |
| **Fed** | `federalreserve.gov/feeds/press_all.xml` | official press-release RSS; US-government work, public domain |
| **ECB** | `ecb.europa.eu/rss/press.html` | official press RSS; ECB allows reuse with source attribution |
| **BOJ** | `boj.or.jp/en/rss/whatsnew.xml` | official "What's new" RSS (RSS 1.0); reuse allowed with source |
| **BOK** | `bok.or.kr/portal/bbs/B0000338/news.rss?menuNo=200761` | 한국은행 보도자료 RSS (official) |
| **BLS** | `bls.gov/feed/bls_latest.rss` | official release RSS (CPI, jobs, PPI…); public domain. BLS asks scripts to identify themselves: with `NEWS_FEED_CONTACT` in `.env`, requests to bls.gov carry it in `User-Agent` and `From` (no other site gets it) |
| **BEA** | `apps.bea.gov/rss/rss.xml` | official release RSS (GDP, PCE); public domain |
| **MOEF** | `moef.go.kr/com/detailRssTagService.do?bbsId=MOSFBBS_000000000028` | 기획재정부 보도자료 RSS (official) |
| **Hankyung / Hankyung World** | `hankyung.com/feed/economy`, `/feed/international` | 한국경제 공개 RSS (경제 · 국제); robots.txt does not shut out AI crawlers |
| **Newsis / Newsis World** | `newsis.com/RSS/economy.xml`, `/RSS/international.xml` | 뉴시스 공개 RSS (경제 · 국제); same check |
| **Edaily** | `rss.edaily.co.kr/economy_news.xml` | 이데일리 공개 RSS (경제); no robots.txt |

**AI-crawler rule (2026-11-29, user; changed 2026-12-13, user: 「Claude 허용이면 됨」 — an outlet is used when its robots.txt allows the collectors we actually use (Claude / generic fetchers); blocking only GPTBot no longer excludes it):** an outlet whose robots.txt blocks AI crawlers (GPTBot, ClaudeBot, anthropic-ai,
CCBot, Google-Extended …) is not used, because every item goes through Claude. Checked that day and dropped:
Yonhap, CNBC, BBC (were in use), and not added: 매일경제, 서울경제, 머니투데이, NYT, Guardian, MarketWatch, NPR, DW, CBS,
Al Jazeera, ABC, Nikkei. US Treasury and Statistics Korea publish no working RSS (404) and IMF refuses scripts (403).
Stored and shown: headline, link, time and our own 1–2 line Korean summary only — never the article text.

Not used: Reuters (no public RSS any more), Bloomberg/WSJ/FT (paywall), Investing.com (terms forbid scraping).

We store only the headline, a short description (≤ 240 chars) and the link — never the full article.

## 한숨에 앱 출처 (`app/config.py` APP_FEEDS, 15분마다) — 2026-12-13 점검

넣는 기준(12-13 바뀜): 공식 RSS, robots.txt가 우리가 쓰는 수집 주체(Claude·일반 수집기)를 막지 않으면 씀. GPTBot·CCBot 등 남의 AI만 막는 곳은 써도 됨. ClaudeBot·anthropic-ai·`*` 를 막으면 안 씀.
남기는 것은 제목·링크·설명(240자)뿐. 경제·코인 탭은 위 수집기 기록(Newsis·Hankyung·Edaily·코인 RSS)도 읽는다.
목록은 같은 사건을 한 줄로 묶고(다른 언론은 펼치면 링크, 「언론 n곳」), 한 출처는 한 목록의 30%까지(`app/gather.py`).

| 분야 | 쓰는 곳 (성향 메모) |
|---|---|
| 종합·방송 | 동아일보 경제·국제·IT (보수), SBS 경제·국제 (지상파) |
| 경제 | 파이낸셜뉴스, 머니투데이 증권(EUC-KR), 한국경제·뉴시스·이데일리(수집기) |
| 부동산 | 한국경제·이데일리·파이낸셜뉴스·이투데이 부동산, 하우징헤럴드, 한국주택경제 |
| IT·AI | AI타임스, ZDNet Korea, 전자신문, 한국경제 IT, 테크M, 바이라인네트워크, 과기정통부 |
| 교육 | 교육플러스, 베리타스알파, 한국교육신문(교총) |
| 코인 | 토큰포스트, 디지털애셋 (+ CoinDesk·Cointelegraph·Decrypt·업비트 공지는 수집기) |

안 됨 (이유):
- robots.txt가 AI 봇 여럿을 막음: 연합뉴스, 한겨레(+403), 경향신문, 한국일보, 매일경제, 서울경제, 아시아경제, 국민일보, KBS, MBC, 블록미디어, 대학저널.
- robots.txt가 GPTBot만 막음(Claude 허용) → 12-13 성현님 결정으로 넣음: 조선일보(경제·국제), 오마이뉴스(경제), 헤럴드경제(경제·부동산), 에듀프레스, 블로터, 아주경제(경제·AI). 문화일보·에듀동아는 RSS를 아직 안 찾아 안 넣음.
- RSS 없음·깨짐: 중앙일보(rss.joins.com 접속 안 됨), 뉴스1·머니S(RSS 주소 없음), 서울신문·뉴스핌 경제·정책브리핑·디지털타임스(404), 노컷뉴스(날짜 꼴이 깨짐), JTBC(500), 코인니스(RSS 아님), 코인데스크코리아(11-23 뒤로 새 글 없음).
- 이투데이·세계일보·머니투데이 전체 피드는 연예·날씨가 섞여 분야 피드만 씀.
- 이데일리 「0건」(12-13): 고장 아님. 이데일리 RSS 서버가 금요일 17:39 뒤로 주말 내내 갱신을 멈춤(lastBuildDate 그대로) → feed.json 최신 200줄에서 밀려남. 평일엔 들어옴(11-28~12-11 551건).
- 한국 CMS 피드 날짜 「2026-12-13 18:20:22」(시간대 없음)는 KST로 읽는다. 전엔 UTC로 읽어 9시간 뒤에야 목록에 보였음(AI타임스·교육플러스·베리타스알파).

## Economic calendar (every 6 hours)

| what | source | why |
|---|---|---|
| CPI, jobs report, PPI, JOLTS, ECI | BLS release schedule, official iCalendar `bls.gov/schedule/news_release/bls.ics` | the publisher's own schedule, machine-readable |
| ↳ CPI, jobs report where BLS gives no dates | shared table `_market/flowlab/releases/us_releases.csv` (made outside this repo: FRED actual dates, OMB 2027 schedule) | FRED lists past dates only; bls.gov answers 403 since 2026-12-20. No PPI/JOLTS/ECI in it |
| GDP, PCE | BEA release schedule iCalendar `bea.gov/news/schedule/ics/online-calendar-subscription.ics` | same |
| FOMC | `federalreserve.gov/monetarypolicy/fomccalendars.htm` (official page, public domain) | the Fed publishes no feed for meeting dates; the 2026 dates are bundled as a fallback |

A source that fails or answers with no events keeps its last good rows; `data/calendar.json` `got` says when each source's rows were received.

## Market indicators (every 15 minutes)

| key | shown as | source | freshness |
|---|---|---|---|
| `btc`, `xlm` | BTC / XLM 현재가(바이낸스, USDT), 24시간 변화 | Binance public market-data API `/api/v3/ticker/24hr` (no key); hosts tried in order: api.binance.com → data-api.binance.vision → www.binance.com | live |
| `usdkrw` | 원/달러 환율(ECB 기준환율 환산) | ECB euro reference rates XML (`eurofxref-hist-90d.xml`): KRW per USD = (KRW per EUR) ÷ (USD per EUR) | same day, ~16:00 CET |
| ↳ fallback | 원/달러 환율(연준 H.10) | FRED `DEXKOUS` | weekly update |
| `usd_broad` | 달러(무역가중 광의지수) | FRED `DTWEXBGS` | weekly update, daily values |
| `us10y` | 미 국채 10년 금리 | U.S. Treasury daily par yield curve CSV (`home.treasury.gov`, 10 Yr) | same business day |
| `sp500` | S&P500 지수 (종가) | FRED `SP500` | 1 business day late |
| `nasdaq` | 나스닥 종합지수 (종가) | FRED `NASDAQCOM` | 1 business day late |
| `wti` | WTI 유가(현물) | FRED `DCOILWTICO` | several days late (EIA weekly) |

Why:
- On the first real run (PC, 2026-11-16) Stooq was blocked, so every value came from FRED while the screen still
  called them 「선물」「달러지수」. Now each value carries its **real** name and the date it refers to, and Stooq is removed.
- No free source that allows automated download gives live index futures, DXY or gold
  (Yahoo Finance and Investing.com forbid it; CME and ICE data are paid). So these are **not shown** rather than shown wrong.
  FRED no longer carries a gold price (the LBMA series were withdrawn), so **gold was removed**.
- **Binance** public market data needs no key and the API is meant for programs; BTC/XLM are what the user holds.
- **ECB** reference rates are official, published as a machine-readable XML for reuse with attribution, and arrive the
  same day (FRED's KRW series is updated weekly). ECB's site was already reachable from the PC.
- **FRED is asked every 6 hours, 1 s apart** (2026-12-22). Since 2026-12-18 it refuses, and since 12-20 it hangs on, our
  `User-Agent` only (another client name on the same PC gets 200). We had asked five daily series every 15 minutes with no
  gap, against its `Crawl-delay: 1`. We do **not** change our name to get around it; the proper way in is its API with a
  free key: when `%USERPROFILE%\HanAI\fred_api_key.key` exists we use `api.stlouisfed.org` (noticed within 15 minutes,
  no restart). Until then `usd_broad`, `sp500`, `nasdaq`, `wti` keep their last value with its date. The key travels in
  the address, so FRED errors are written only as a code or a type name.
- This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.
- **FRED** (Federal Reserve Bank of St. Louis): official, very stable, key-less CSV download intended for reuse.
