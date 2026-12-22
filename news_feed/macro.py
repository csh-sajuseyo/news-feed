"""Market indicators and the economic calendar (official or feed-style sources; only FRED can use a free key).

Markets (why: docs/SOURCES.md)
  BTC, XLM      : Binance public market-data API (no key) — live price and 24h change
  원/달러        : ECB euro reference rates (official, same day ~16:00 CET), KRW per USD = KRW/EUR ÷ USD/EUR;
                  fallback FRED DEXKOUS (Fed H.10)
  미10년         : U.S. Treasury daily par yield curve CSV (official, same day, public domain)
  달러·S&P500·나스닥·WTI : FRED (St. Louis Fed, official, daily, 1+ day late) — its API when the free key file
                  %USERPROFILE%\HanAI\fred_api_key.key exists, else the key-less graph CSV
  Every value carries its real series name and the date it refers to. No futures, no DXY, no gold:
  there is no free source that allows automated download for those (Stooq is blocked; Yahoo and
  Investing.com forbid it; FRED no longer carries a gold price).

Calendar (a source that fails keeps its last good rows; it never empties the others or itself)
  BLS release schedule (official iCalendar)   — CPI, jobs report, PPI, JOLTS, ECI
  US_RELEASES table (shared file, FRED actual dates + OMB schedule) — CPI and jobs report where BLS has no dates
  BEA release schedule (official iCalendar)   — GDP, PCE (Personal Income and Outlays)
  FOMC meeting dates (federalreserve.gov official calendar page, US-government public domain),
  with the published 2026 dates bundled as a fallback.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .sources import Fetcher

KST = timezone(timedelta(hours=9))
ET_TZ = ZoneInfo("America/New_York")

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_API_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_KEY_FILE = Path.home() / "HanAI" / "fred_api_key.key"  # same place as han-ai hanai/econ.py key()
FRED_GAP = 1.0  # robots.txt: Crawl-delay 1
TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rates.csv/{year}/all")
ECB_HIST_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
BINANCE_HOSTS = ("https://api.binance.com", "https://data-api.binance.vision", "https://www.binance.com")

# key, FRED series, real name (Korean), short name for the one-line strip, unit, what the date means
FRED_SERIES: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("usd_broad", "DTWEXBGS", "달러(무역가중 광의지수)", "달러(무역가중)", "", "기준"),
    ("sp500", "SP500", "S&P500 지수", "S&P500", "", "종가"),
    ("nasdaq", "NASDAQCOM", "나스닥 종합지수", "나스닥", "", "종가"),
    ("wti", "DCOILWTICO", "WTI 유가(현물)", "WTI", "$", "기준"),
)
CRYPTO = (("btc", "BTCUSDT", "BTC"), ("eth", "ETHUSDT", "ETH"), ("xlm", "XLMUSDT", "XLM"))
ORDER = ("btc", "eth", "xlm", "usd_broad", "us10y", "sp500", "nasdaq", "wti", "usdkrw", "jpykrw", "kospi", "kosdaq", "gold")
# 무료 공개(열쇠 없음) 야후 차트: key, 기호, 이름, 짧은 이름, 단위
YAHOO = (("kospi", "^KS11", "코스피", "코스피", ""), ("kosdaq", "^KQ11", "코스닥", "코스닥", ""),
         ("gold", "GC=F", "금 선물(COMEX)", "금", "$"))


def _num(v: str | None) -> float | None:
    try:
        x = float(str(v).replace(",", ""))
        return x if x == x else None  # NaN
    except (TypeError, ValueError):
        return None


def _md(iso_day: str) -> str:
    try:
        d = date.fromisoformat(iso_day[:10])
        return f"{d.month}/{d.day}"
    except ValueError:
        return iso_day


def _with_change(q: dict) -> dict:
    prev = q.get("prev")
    if prev:
        q["change_pct"] = round((q["value"] - prev) / prev * 100, 2)
        if q.get("unit") == "%":  # yields: percentage points
            q["change_pp"] = round(q["value"] - prev, 2)
    return q


def fred_key() -> str:
    """The key, or "" when there is no file. Read every time, so a file added later needs no restart."""
    try:
        return FRED_KEY_FILE.read_text(encoding="utf-8-sig", errors="replace").strip()
    except OSError:
        return ""


def _fred_obs(f: Fetcher, series: str) -> list[tuple[str, float | None]]:
    """The API takes the key in the address, and requests puts the address in its errors: raise only a code or a type name."""
    start = (date.today() - timedelta(days=30)).isoformat()
    key = fred_key()
    if key and not re.fullmatch(r"[0-9a-z]{32}", key):  # never send some other secret pasted by mistake
        raise RuntimeError("key file is not a 32-character FRED key")
    try:
        if key:
            r = f.get(FRED_API_URL, allow_redirects=False, params={
                "series_id": series, "api_key": key, "file_type": "json", "observation_start": start})
            return [(o["date"], _num(o["value"])) for o in r.json()["observations"]]
        text = f.text(FRED_URL, params={"id": series, "cosd": start})
        return [(row[0], _num(row[1])) for row in csv.reader(io.StringIO(text)) if len(row) >= 2][1:]
    except Exception as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        why = f"HTTP {code}" if code else type(exc).__name__
    raise RuntimeError(why)  # outside the except block: the original error is not even kept as context


def fred_latest(f: Fetcher, key: str, series: str, name: str, short: str, unit: str, kind: str) -> dict | None:
    obs = [(d, v) for d, v in _fred_obs(f, series) if v is not None]
    if not obs:
        return None
    d, v = obs[-1]
    return _with_change({
        "name_ko": name, "label": f"{name}({_md(d)} {kind})", "short_ko": short, "unit": unit,
        "value": v, "prev": obs[-2][1] if len(obs) >= 2 else None, "as_of": d,
        "change_basis": "직전 발표값 대비" if len(obs) >= 2 else None,
        "source": "FRED", "series": series, "url": f"https://fred.stlouisfed.org/series/{series}"})


def treasury_us10y(f: Fetcher) -> dict | None:
    obs: list[tuple[str, float]] = []
    year = date.today().year
    for y in (year, year - 1):  # early January: this year's file has fewer than two days
        text = f.text(TREASURY_URL.format(year=y), params={
            "type": "daily_treasury_yield_curve", "field_tdr_date_value": y, "_format": "csv"})
        for row in csv.DictReader(io.StringIO(text)):
            v = _num(row.get("10 Yr"))
            if v is not None:
                obs.append((datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat(), v))
        if len(obs) >= 2:
            break
    if not obs:
        return None
    obs.sort()
    d, v = obs[-1]
    return _with_change({
        "name_ko": "미 국채 10년 금리", "label": f"미 국채 10년 금리({_md(d)} 기준)", "short_ko": "미10년", "unit": "%",
        "value": v, "prev": obs[-2][1] if len(obs) >= 2 else None, "as_of": d,
        "change_basis": "직전 발표값 대비" if len(obs) >= 2 else None, "source": "미 재무부",
        "url": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve"})


def parse_ecb_hist(xml_bytes: bytes) -> list[tuple[str, dict[str, float]]]:
    """[(date, {currency: rate per EUR})], newest first."""
    root = ET.fromstring(xml_bytes)
    days = []
    for el in root.iter():
        t = el.attrib.get("time")
        if t:
            rates = {c.attrib["currency"]: float(c.attrib["rate"]) for c in el
                     if "currency" in c.attrib and "rate" in c.attrib}
            days.append((t, rates))
    return sorted(days, reverse=True)


def ecb_usdkrw(f: Fetcher) -> dict | None:
    days = [(d, r["KRW"] / r["USD"]) for d, r in parse_ecb_hist(f.get(ECB_HIST_URL).content)
            if "KRW" in r and "USD" in r]
    if not days:
        return None
    d, v = days[0]
    return _with_change({
        "name_ko": "원/달러 환율(ECB 기준환율 환산)", "label": f"원/달러(ECB 환산, {_md(d)} 기준)",
        "short_ko": "원/달러", "unit": "원", "value": round(v, 2),
        "prev": round(days[1][1], 2) if len(days) > 1 else None, "as_of": d,
        "change_basis": "전 영업일 대비" if len(days) > 1 else None,
        "source": "ECB", "url": "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"})


def ecb_jpykrw(f: Fetcher) -> dict | None:
    days = [(d, r["KRW"] / r["JPY"] * 100) for d, r in parse_ecb_hist(f.get(ECB_HIST_URL).content)
            if "KRW" in r and "JPY" in r]
    if not days:
        return None
    d, v = days[0]
    return _with_change({
        "name_ko": "원/엔 환율(100엔, ECB 기준환율 환산)", "label": f"원/100엔(ECB 환산, {_md(d)} 기준)",
        "short_ko": "원/100엔", "unit": "원", "value": round(v, 2),
        "prev": round(days[1][1], 2) if len(days) > 1 else None, "as_of": d,
        "change_basis": "전 영업일 대비" if len(days) > 1 else None,
        "source": "ECB", "url": "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"})


def yahoo_last(f: Fetcher, key: str, sym: str, name: str, short: str, unit: str) -> dict | None:
    r = f.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", params={"range": "10d", "interval": "1d"}).json()
    res = r["chart"]["result"][0]
    obs = [(t, c) for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]) if c is not None]
    if not obs:
        return None
    d = datetime.fromtimestamp(obs[-1][0] + res["meta"].get("gmtoffset", 0), timezone.utc).date().isoformat()
    return _with_change({
        "name_ko": name, "label": f"{name}({_md(d)} 종가)", "short_ko": short, "unit": unit,
        "value": round(obs[-1][1], 2), "prev": obs[-2][1] if len(obs) >= 2 else None, "as_of": d,
        "change_basis": "직전 종가 대비" if len(obs) >= 2 else None,
        "source": "Yahoo", "url": f"https://finance.yahoo.com/quote/{sym}"})


def binance_24h(f: Fetcher) -> dict[str, dict]:
    syms = json.dumps([s for _, s, _ in CRYPTO], separators=(",", ":"))
    last: Exception | None = None
    for host in BINANCE_HOSTS:
        try:
            data = f.get(host + "/api/v3/ticker/24hr", params={"symbols": syms}).json()
            break
        except Exception as exc:  # try the public market-data mirror
            last = exc
    else:
        raise last or RuntimeError("binance unavailable")
    by = {d["symbol"]: d for d in data}
    out = {}
    for key, sym, name in CRYPTO:
        d = by.get(sym)
        if not d:
            continue
        at = datetime.fromtimestamp(int(d["closeTime"]) / 1000, timezone.utc)
        out[key] = {"name_ko": f"{name} 현재가(바이낸스, USDT)", "label": f"{name}(바이낸스)", "short_ko": name,
                    "unit": "$", "value": float(d["lastPrice"]), "change_pct": round(float(d["priceChangePercent"]), 2),
                    "change_basis": "24시간 변화", "as_of": at.isoformat(timespec="seconds"),
                    "source": "Binance", "url": f"https://www.binance.com/en/trade/{name}_USDT"}
    return out


def fetch_markets(f: Fetcher, fred: bool = True) -> tuple[dict[str, Any], dict[str, str]]:
    """fred=False: do not ask FRED this time (its series change once a day); the collector keeps the last values."""
    out: dict[str, Any] = {}
    status: dict[str, str] = {}
    try:
        got = binance_24h(f)
        out.update(got)
        for key, *_ in CRYPTO:
            status[key] = "ok:Binance" if key in got else "error:no data"
    except Exception as exc:
        for key, *_ in CRYPTO:
            status[key] = f"error:binance {type(exc).__name__}"
    fred_down = ""
    for i, spec in enumerate(FRED_SERIES):
        if not fred or fred_down:
            status[spec[0]] = fred_down or "wait:FRED"
            continue
        if i:
            time.sleep(FRED_GAP)
        try:
            q = fred_latest(f, *spec)
            if q:
                out[spec[0]] = q
            status[spec[0]] = "ok:FRED" if q else "error:no data"
        except Exception as exc:
            # one failure = stop asking this round: five 15 s timeouts in a row held up the exchange notices
            status[spec[0]] = fred_down = f"error:fred {exc}"
    try:
        q = treasury_us10y(f)
        if q:
            out["us10y"] = q
        status["us10y"] = "ok:Treasury" if q else "error:no data"
    except Exception as exc:
        status["us10y"] = f"error:treasury {type(exc).__name__}"
    q, errs = None, []
    try:
        q = ecb_usdkrw(f)
    except Exception as exc:
        errs.append(f"ecb {type(exc).__name__}")
    if q is None and fred and not fred_down:
        try:
            q = fred_latest(f, "usdkrw", "DEXKOUS", "원/달러 환율(연준 H.10)", "원/달러", "원", "기준")
        except Exception as exc:
            errs.append(f"fred {exc}")
    if q:
        out["usdkrw"] = q
        status["usdkrw"] = f"ok:{q['source']}"
    else:
        status["usdkrw"] = "error:" + (", ".join(errs) or "no data")
    for spec in YAHOO:
        try:
            q = yahoo_last(f, *spec)
            if q:
                out[spec[0]] = q
            status[spec[0]] = "ok:Yahoo" if q else "error:no data"
        except Exception as exc:
            status[spec[0]] = f"error:yahoo {type(exc).__name__}"
    try:
        q = ecb_jpykrw(f)
        if q:
            out["jpykrw"] = q
        status["jpykrw"] = "ok:ECB" if q else "error:no data"
    except Exception as exc:
        status["jpykrw"] = f"error:ecb {type(exc).__name__}"
    return {k: out[k] for k in ORDER if k in out}, status


def _fmt(v: float) -> str:
    return f"{v:,.4f}" if v < 1 else f"{v:,.2f}" if v < 100 else f"{v:,.1f}" if v < 10000 else f"{v:,.0f}"


def market_line(markets: dict[str, Any]) -> str:
    """One-line Korean summary for the UI, e.g. 'BTC 95,120(-1.2%) · 미10년 4.41%(+0.03%p, 11/14) · …'."""
    parts = []
    for key in ORDER:
        m = markets.get(key)
        if not m:
            continue
        txt = _fmt(m["value"]) + ("%" if m["unit"] == "%" else "")
        if m.get("change_pp") is not None:
            txt += f"({m['change_pp']:+.2f}%p"
        elif m.get("change_pct") is not None:
            txt += f"({m['change_pct']:+.1f}%"
        else:
            txt += "("
        if m.get("source") != "Binance":
            txt += (", " if not txt.endswith("(") else "") + _md(m.get("as_of", ""))
        txt = txt + ")" if not txt.endswith("(") else txt[:-1]
        parts.append(f"{m.get('short_ko') or m.get('label')} {txt}")
    return " · ".join(parts)


# ----------------------------------------------------------------------------- calendar

BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
BEA_ICS = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
# One shared copy, made outside this repo (_market/flowlab/README.md). FRED itself lists past release dates only.
US_RELEASES = Path(__file__).resolve().parents[2] / "_market" / "flowlab" / "releases" / "us_releases.csv"
TABLE_SOURCE = "BLS (FRED·OMB table)"
TABLE_KINDS = {"물가": "Consumer Price Index", "고용": "Employment Situation"}
TABLE_BACK = timedelta(days=400)

# (keyword in SUMMARY, Korean name, kind, importance)
CAL_KEYWORDS = (
    ("Consumer Price Index", "미국 소비자물가(CPI)", "inflation", 5),
    ("Employment Situation", "미국 고용보고서(비농업 고용)", "jobs", 5),
    ("Producer Price Index", "미국 생산자물가(PPI)", "inflation", 4),
    ("Job Openings and Labor Turnover", "미국 구인건수(JOLTS)", "jobs", 3),
    ("Employment Cost Index", "미국 고용비용지수(ECI)", "jobs", 3),
    ("Gross Domestic Product", "미국 GDP", "growth", 4),
    ("GDP", "미국 GDP", "growth", 4),
    ("Personal Income and Outlays", "미국 개인소득·지출(PCE 물가)", "inflation", 5),
)

# Published on federalreserve.gov (2026 FOMC meetings). Used only if the page cannot be read.
FOMC_2026_FALLBACK = (("2026-01-27", "2026-01-28"), ("2026-03-17", "2026-03-18"), ("2026-04-28", "2026-04-29"),
                      ("2026-06-16", "2026-06-17"), ("2026-07-28", "2026-07-29"), ("2026-09-15", "2026-09-16"),
                      ("2026-10-27", "2026-10-28"), ("2026-12-08", "2026-12-09"))


def _ics_unfold(text: str) -> list[str]:
    out: list[str] = []
    for line in text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line.rstrip())
    return out


def parse_ics(text: str) -> tuple[list[dict], str | None]:
    """Returns (events, calendar default timezone from X-WR-TIMEZONE)."""
    events, cur, default_tz = [], None, None
    for line in _ics_unfold(text):
        up = line.upper()
        if up == "BEGIN:VEVENT":
            cur = {}
        elif up == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
        elif ":" in line:
            head, val = line.split(":", 1)
            name, *params = head.split(";")
            pdict = {k.upper(): v.strip('"') for k, v in (p.split("=", 1) for p in params if "=" in p)}
            if cur is None:
                if name.upper() == "X-WR-TIMEZONE":
                    default_tz = val.strip()
            else:
                cur[name.upper()] = (val.strip(), pdict)
    return events, default_tz


def _zone(tzid: str | None) -> Any:
    if not tzid:
        return ET_TZ
    try:
        return ZoneInfo(tzid)
    except Exception:
        return ET_TZ  # e.g. "US-Eastern", "Eastern Standard Time": both publishers are in Washington DC


def _ics_dt(val: str, params: dict, default_tz: str | None = None) -> datetime | None:
    """DTSTART in any of: 20261125 (all-day), 20261125T083000, ...Z, with/without TZID, dashed ISO."""
    v = val.strip().replace("-", "").replace(":", "")
    try:
        if params.get("VALUE", "").upper() == "DATE" or (len(v) == 8 and v.isdigit()):
            # all-day entry: US data releases come out at 08:30 ET
            return datetime.strptime(v[:8], "%Y%m%d").replace(hour=8, minute=30, tzinfo=ET_TZ)
        utc = v.endswith("Z")
        v = v.rstrip("Z")
        fmt = "%Y%m%dT%H%M%S" if len(v) >= 15 else "%Y%m%dT%H%M"
        dt = datetime.strptime(v[:15] if len(v) >= 15 else v[:13], fmt)
        if utc:
            return dt.replace(tzinfo=timezone.utc)
        return dt.replace(tzinfo=_zone(params.get("TZID") or default_tz))
    except ValueError:
        return None


def calendar_from_ics(text: str, source: str, url: str) -> list[dict]:
    rows = []
    events, default_tz = parse_ics(text)
    for ev in events:
        summary = ev.get("SUMMARY", ("", {}))[0].replace("\\,", ",").replace("\\;", ";").strip()
        hit = next((k for k in CAL_KEYWORDS if k[0].lower() in summary.lower()), None)
        if not hit or "DTSTART" not in ev:
            continue
        dt = _ics_dt(*ev["DTSTART"], default_tz)
        if dt is None:
            continue
        rows.append(_cal_row(dt, hit[1], summary, hit[2], hit[3], source, url))
    return rows


def _cal_row(dt: datetime, name_ko: str, title: str, kind: str, imp: int, source: str, url: str) -> dict:
    k = dt.astimezone(KST)
    return {"at_utc": dt.astimezone(timezone.utc).isoformat(timespec="minutes"),
            "date_kst": k.date().isoformat(), "time_kst": k.strftime("%H:%M"),
            "name_ko": name_ko, "title": title, "kind": kind, "importance": imp,
            "source": source, "url": url}


_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}


_MON3 = {k[:3]: v for k, v in _MONTHS.items()}


def parse_fomc_page(html_text: str) -> list[tuple[str, str]]:
    """Return [(first_day, last_day)] ISO dates from the Fed's FOMC calendar page."""
    out = []
    # the page has one panel per year: "<year> FOMC Meetings", then month / date cells
    chunks = re.split(r"(\d{4})\s+FOMC Meetings", html_text)
    for i in range(1, len(chunks) - 1, 2):
        year = int(chunks[i])
        body = chunks[i + 1]
        for m in re.finditer(r"fomc-meeting__month[^>]*>\s*(?:<strong>)?\s*([A-Za-z/]+)\s*(?:</strong>)?.*?"
                             r"fomc-meeting__date[^>]*>\s*(\d{1,2})(?:\s*-\s*(\d{1,2}))?", body, re.S):
            months = [_MONTHS.get(x.lower()) or _MON3.get(x.lower()[:3]) for x in m.group(1).split("/")]
            if not months[0]:
                continue
            d1 = int(m.group(2))
            d2 = int(m.group(3) or d1)
            m2 = months[-1] if (len(months) > 1 and months[-1]) else months[0]
            try:
                out.append((date(year, months[0], d1).isoformat(), date(year, m2, d2).isoformat()))
            except ValueError:
                continue
    return out


def fomc_events(meetings: list[tuple[str, str]], source: str) -> list[dict]:
    rows = []
    for first, last in meetings:
        d = date.fromisoformat(last)
        dt = datetime(d.year, d.month, d.day, 14, 0, tzinfo=ET_TZ)  # statement 2:00 p.m. ET
        rows.append(_cal_row(dt, "FOMC 금리 결정(성명 발표)", f"FOMC meeting {first}..{last}", "rates", 5,
                             source, FOMC_URL))
    return rows


def table_events(path: Path, now: datetime) -> list[dict]:
    """CPI and jobs-report dates from the shared table, from TABLE_BACK ago on."""
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            title = TABLE_KINDS.get(r["kind"])
            if not title or "새_달_값_없음" in (r["flags"] or ""):  # FRED date without a new month's figure
                continue
            dt = datetime.fromisoformat(r["at_utc"].replace("Z", "+00:00"))
            if dt < now - TABLE_BACK:
                continue
            _, name_ko, kind, imp = next(k for k in CAL_KEYWORDS if k[0] == title)
            url = ("https://www.whitehouse.gov/wp-content/uploads/2026/10/FY2027-PFEI.pdf" if r["basis"] == "scheduled"
                   else f"https://fred.stlouisfed.org/release?rid={10 if r['kind'] == '물가' else 50}")
            rows.append(_cal_row(dt, name_ko, f"{title}, {r['ref_month']}", kind, imp, TABLE_SOURCE, url))
    if not any(r["at_utc"] > now.isoformat() for r in rows):
        raise ValueError("no future dates in table")
    return rows


def _fill(live: list[dict], table: list[dict]) -> list[dict]:
    """Table rows only for months outside what BLS itself covers, so a date BLS moved is not listed twice."""
    months: dict[str, list[str]] = {}
    for r in live:
        months.setdefault(r["name_ko"], []).append(r["at_utc"][:7])
    return [r for r in table if not (m := months.get(r["name_ko"])) or not min(m) <= r["at_utc"][:7] <= max(m)]


def fetch_calendar(f: Fetcher, old: list[dict] | None = None, got: dict[str, str] | None = None,
                   table: Path = US_RELEASES) -> tuple[list[dict], dict[str, str]]:
    """old: the last calendar; got: {source: when its rows were received}, updated in place.
    A source that fails (or answers with nothing) keeps its old rows and its old time."""
    old, got = old or [], {} if got is None else got
    now = datetime.now(timezone.utc)
    status: dict[str, str] = {}

    def take(label: str, source: str, read: Any) -> list[dict]:
        try:
            rows = read()
            if not rows:
                raise ValueError("no events")
            got[source] = now.isoformat(timespec="seconds")
            status[label] = f"ok:{len(rows)}"
        except Exception as exc:
            rows = [r for r in old if r.get("source") == source]
            status[label] = (f"error:{type(exc).__name__}: {str(exc)[:100]}"
                             + (f" (kept {len(rows)} from {got.get(source, '?')})" if rows else ""))
        return rows

    bls = take("BLS-schedule", "BLS", lambda: calendar_from_ics(f.text(BLS_ICS, accept="text/calendar, */*"), "BLS", BLS_ICS))
    rows = bls + _fill(bls, take("BLS-table", TABLE_SOURCE, lambda: table_events(table, now)))
    rows += take("BEA-schedule", "BEA", lambda: calendar_from_ics(f.text(BEA_ICS, accept="text/calendar, */*"), "BEA", BEA_ICS))
    fed = take("FOMC-calendar", "Fed", lambda: fomc_events(parse_fomc_page(f.text(FOMC_URL)), "Fed"))
    if not fed:
        fed = fomc_events(list(FOMC_2026_FALLBACK), "Fed (bundled 2026 list)")
        status["FOMC-calendar"] = "fallback:" + status["FOMC-calendar"].removeprefix("error:")
    rows += fed
    # dedup (GDP keyword can match twice), sort
    uniq = {(r["at_utc"], r["name_ko"]): r for r in rows}
    return sorted(uniq.values(), key=lambda r: r["at_utc"]), status


def _at(r: dict) -> datetime | None:
    try:
        dt = datetime.fromisoformat(r["at_utc"])
    except (KeyError, TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def upcoming(calendar: list[dict], now: datetime, days: int = 7, start_days: int = 0) -> list[dict]:
    """Events from now+start_days to now+days (inclusive), oldest first."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    lo, hi = now + timedelta(days=start_days), now + timedelta(days=days)
    rows = [(at, r) for r in calendar if (at := _at(r)) and lo <= at <= hi]
    return [r for _, r in sorted(rows, key=lambda x: x[0])]


def later(calendar: list[dict], now: datetime, n: int = 5) -> list[dict]:
    """The next few events after the 7-day window (within 45 days) — used when the week is quiet."""
    return upcoming(calendar, now, 45, start_days=7)[:n]


def calendar_summary(calendar: list[dict], now: datetime) -> dict[str, str]:
    """Per source: total / future / in next 7 days / next date — shown by --check-sources."""
    out: dict[str, str] = {}
    for src in sorted({r["source"] for r in calendar}):
        rows = [r for r in calendar if r["source"] == src]
        fut = upcoming(rows, now, 3650)
        nxt = f"{fut[0]['date_kst']} {fut[0]['time_kst']} {fut[0]['name_ko']}" if fut else "없음"
        out[src] = f"전체 {len(rows)} · 앞으로 {len(fut)} · 7일 안 {len(upcoming(rows, now, 7))} · 다음: {nxt}"
    return out


def atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
