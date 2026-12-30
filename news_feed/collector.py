"""Poll sources every N seconds, classify new items, append to data/news_events.jsonl.

Also on its own slower clocks: market indicators (15 min), economic calendar (6 h),
the world-economy briefing at the configured KST times, and data/feed.json after every poll.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import dotenv_values
from urllib.parse import urlparse

from .brief import RESERVE_PER_BRIEF, Briefer, slot_due

RESERVE_HAIKU_BRIEF = 0.02  # a Haiku briefing costs a cent or two; keeps 4 slots from eating the $0.30 cap
from .budget import KST, DailyBudget
from .classifier import Classifier, rule_tag
from .feed import write_feed
from .macro import atomic_write_json, fetch_calendar, fetch_markets, fred_key
from .market_events import write as write_market_events
from .sources import Fetcher, RawItem
from .store import append_labels, append_summaries, load_events
from .article import ArticleReader
from .ailedger import SharedLedger
from .article import extract_text
from .sources import clean_text
from .summarize import STOPPED as SUMMARY_STOPPED, Summarizer, as_item, needs_summary, same_story
from .weekly import Weekly

log = logging.getLogger("news_feed")
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

MARKETS_EVERY = 900
FRED_EVERY = 6 * 3600  # daily series
CALENDAR_EVERY = 6 * 3600
BRIEF_RETRY_EVERY = 900
MARKET_EVENTS_EVERY = 3600  # data/시장사건.jsonl (코인AI·비트선물 연구가 읽는 표)
RELABEL_PER_POLL = 24      # unclassified items retried per poll
RELABEL_WINDOW_H = 36      # only items newer than this
SUMMARY_PER_POLL = 12      # body summaries per poll (pages are read politely, one site at a time)
SUMMARY_WINDOW_H = 24
SAME_STORY_WINDOW_H = 36
MONTHLY_STOPPED = "요약 멈춤(AI+ 월 한도)"
RSS_TEXT_KEEP = 2000       # feed full texts kept in memory (never on disk) until summarised
UPBIT_EVERY = 90           # Upbit notices are polled this often; the other sources every cfg["interval"]
TICKER = re.compile(r"\(([A-Z0-9]{2,12})\)|\b([A-Z0-9]{2,12})/KRW\b")


def rule_coins(title: str) -> list[str]:
    """Free coin tickers from a title: 'Name(ABC)' or 'ABC/KRW'. Used when an item has no AI label."""
    return sorted({a or b for a, b in TICKER.findall(title or "")})


ENV_OVERRIDES = ("NEWS_FEED_AI", "NEWS_AI_PLUS", "NEWS_FEED_MODEL", "NEWS_FEED_BRIEF_MODEL",
                 "NEWS_FEED_WEEKLY_MODEL", "NEWS_FEED_LOCAL_URL")  # only these may come from the process environment


def load_config(env_path: Path = ROOT / ".env") -> dict:
    """Settings come from .env; only ENV_OVERRIDES may be overridden by the process environment
    (ANTHROPIC_API_KEY / ANTHROPIC_BASE_URL from the shell are ignored on purpose)."""
    env = {k: v for k, v in dotenv_values(env_path).items() if v is not None}
    env.update({k: os.environ[k] for k in ENV_OVERRIDES if os.environ.get(k)})
    api_key, base_url = env.get("ANTHROPIC_API_KEY", "").strip(), env.get("ANTHROPIC_BASE_URL") or None
    local = (urlparse(env.get("NEWS_FEED_LOCAL_URL", "")).hostname or "") in ("127.0.0.1", "localhost")
    if local:  # local model: the .env key is never sent to that address
        api_key, base_url = "local", env["NEWS_FEED_LOCAL_URL"].strip().rstrip("/")
    return {
        "local": local,
        "api_key": api_key,
        "base_url": base_url,
        "model": env.get("NEWS_FEED_MODEL", "claude-haiku-5-5"),
        "brief_model": env.get("NEWS_FEED_BRIEF_MODEL", "claude-sonnet-5-5"),
        # Claude calls of any kind (classification, summaries, briefings, weekly). Default off (2026-12-12):
        # coin-auto-trader only uses the Upbit notice rows, which need no AI.
        "ai": env.get("NEWS_FEED_AI", "off").strip().lower() in ("on", "1", "true", "yes"),
        "cap": float(env.get("NEWS_FEED_DAILY_USD_CAP", "2.00")),
        "interval": int(env.get("NEWS_FEED_INTERVAL_SEC", "300")),
        "brief_times": [t.strip() for t in env.get("NEWS_FEED_BRIEF_TIMES", "23:00,08:20,14:20,20:20").split(",") if t.strip()],
        "contact": env.get("NEWS_FEED_CONTACT", "").strip(),  # optional, for BLS' user-agent policy
        "summary_cap": float(env.get("NEWS_FEED_SUMMARY_USD_CAP", "0.30")),
        # AI+ : body summaries, briefings and the weekly digest. off = classification only.
        "ai_plus": env.get("NEWS_AI_PLUS", "on").strip().lower() not in ("off", "0", "false", "no"),
        "shared_dir": env.get("NEWS_AI_SHARED_DIR", "").strip() or str(ROOT.parent / "_ai"),
        "weekly_model": env.get("NEWS_FEED_WEEKLY_MODEL", "claude-sonnet-5-5"),
    }


class SeenStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self.ids: set[str] = set(json.loads(path.read_text(encoding="utf-8")))
        except (FileNotFoundError, json.JSONDecodeError):
            self.ids = set()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(self.ids)), encoding="utf-8")
        tmp.replace(self.path)


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _cut_tail(path: Path) -> bool:
    """True if the last write stopped mid-line (the next row must not be glued to it)."""
    try:
        with path.open("rb") as fh:
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) != b"\n"
    except OSError:  # missing or empty
        return False


class Collector:
    def __init__(self, cfg: dict, data_dir: Path = DATA, backfill_hours: float = 24.0,
                 fetcher: Fetcher | None = None, classifier: Classifier | None = None,
                 briefer: Briefer | None = None, macro: bool = True,
                 summarizer: Summarizer | None = None, reader: ArticleReader | None = None,
                 weekly: Weekly | None = None, shared: SharedLedger | None = None) -> None:
        self.cfg = cfg
        self.data_dir = data_dir
        self.events_path = data_dir / "news_events.jsonl"
        self.seen = SeenStore(data_dir / "seen_ids.json")
        self.backfill = timedelta(hours=backfill_hours)
        self.fetcher = fetcher or Fetcher(contact=cfg.get("contact", ""))
        self.budget = DailyBudget(data_dir / "cost_ledger.json", cfg["cap"], cfg["model"])
        self.shared = shared if shared is not None else (
            SharedLedger(Path(cfg["shared_dir"])) if cfg.get("shared_dir") else None)
        self.budget.shared = self.shared  # every Claude call is also written to the AI+ shared ledger
        self.brief_times = cfg.get("brief_times", [])
        self.ai_plus = cfg.get("ai_plus", True)
        self.ai = cfg.get("ai", True)
        key = cfg["api_key"] if self.ai else ""
        if classifier is None and key:
            classifier = Classifier(key, cfg["model"], self.budget, cfg["base_url"], local=cfg.get("local", False))
        if cfg.get("local"):  # local model: no briefing (the old endpoint ignores the answer shape and can hang 180 s x3)
            briefer, self.brief_times = None, []  # no slots, or the branches below build it again
        if not self.ai:  # NEWS_FEED_AI=off: no Claude call at all
            classifier = briefer = summarizer = weekly = None
        elif not self.ai_plus:  # NEWS_AI_PLUS=off: classification + the cheap Haiku briefing (no summaries/weekly)
            summarizer = weekly = None
            if briefer is None and key and self.brief_times:
                briefer = Briefer(key, self.budget, data_dir, cfg["base_url"], cfg["model"])
        else:
            if briefer is None and key and self.brief_times:
                briefer = Briefer(key, self.budget, data_dir, cfg["base_url"], cfg.get("brief_model", "claude-sonnet-5-5"))
            if summarizer is None and key:
                summarizer = Summarizer(key, cfg["model"], self.budget, cfg.get("summary_cap", 0.30), cfg["base_url"],
                                        shared=self.shared)
            if weekly is None and key:
                weekly = Weekly(key, self.budget, data_dir, cfg["base_url"], cfg.get("weekly_model", "claude-sonnet-5-5"),
                                shared=self.shared)
        self.classifier = classifier
        self.briefer = briefer
        self.summarizer = summarizer
        self.weekly = weekly
        self.rss_text: dict[str, str] = {}
        self.reader = reader or (ArticleReader() if summarizer is not None else None)
        self.summary_status = "ok" if summarizer is not None else "off"
        self._sum_stop_day: str | None = None
        self._sum_tried: set[str] = set()
        self.macro = macro  # markets + calendar (off in unit tests)
        self.markets = _load_json(data_dir / "markets.json", {}).get("items", {})
        cal = _load_json(data_dir / "calendar.json", {})
        self.calendar = cal.get("events", [])
        self.calendar_got: dict[str, str] = cal.get("got") or {}  # source -> when its rows were received
        self.status: dict[str, str] = {}
        self._next_markets = 0.0
        self._next_fred = 0.0
        self._fred_key = fred_key()
        self._next_calendar = 0.0
        self._next_market_events = 0.0
        self._brief_tries: dict[str, list[float]] = {}
        self._relabel_tried: set[str] = set()
        self._relabel_fails: dict[str, int] = {}
        if not self.ai:
            log.info("NEWS_FEED_AI is off — collecting only (no Claude calls)")
        elif self.classifier is None:
            log.warning("ANTHROPIC_API_KEY missing in .env — collecting without AI classification or briefings")

    # ------------------------------------------------------------------ helpers
    def _fresh(self, it: RawItem, now: datetime) -> bool:
        if not it.published_at:
            return True
        return now - datetime.fromisoformat(it.published_at) <= self.backfill

    def _reserve(self, now: datetime) -> float:
        """USD to keep free for today's briefings that have not happened yet."""
        if self.briefer is None:
            return 0.0
        k = now.astimezone(KST)
        left = sum(1 for s in self.brief_times if k.strftime("%H:%M") < s)
        return left * (RESERVE_HAIKU_BRIEF if "haiku" in getattr(self.briefer, "model", "") else RESERVE_PER_BRIEF)

    def refresh_markets(self, force: bool = False) -> dict[str, str]:
        if not (force or time.monotonic() >= self._next_markets):
            return {}
        self._next_markets = time.monotonic() + MARKETS_EVERY
        now = datetime.now(timezone.utc)
        key = fred_key()  # a new or corrected key file is used at once, not up to 6 hours later
        fred = force or key != self._fred_key or time.monotonic() >= self._next_fred
        if fred:
            self._fred_key = key
            self._next_fred = time.monotonic() + FRED_EVERY
        items, status = fetch_markets(self.fetcher, fred)
        if items:
            # keep the last good value of an indicator that failed now; drop keys we no longer publish
            self.markets = {k: v for k, v in {**self.markets, **items}.items() if k in status}
            atomic_write_json(self.data_dir / "markets.json",
                              {"updated_at": now.isoformat(timespec="seconds"), "items": self.markets})
            with (self.data_dir / "markets_history.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"at": now.isoformat(timespec="seconds"),
                                     "values": {k: v["value"] for k, v in items.items()}}) + "\n")
        return {f"mkt:{k}": v for k, v in status.items()}

    def refresh_calendar(self, force: bool = False) -> dict[str, str]:
        if not (force or time.monotonic() >= self._next_calendar):
            return {}
        self._next_calendar = time.monotonic() + CALENDAR_EVERY
        events, status = fetch_calendar(self.fetcher, self.calendar, self.calendar_got)
        if events:
            self.calendar = events
            atomic_write_json(self.data_dir / "calendar.json",
                              {"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "got": self.calendar_got, "events": events})
        return {f"cal:{k}": v for k, v in status.items()}

    def relabel(self, now: datetime) -> str | None:
        """Retry AI labels for recent items that were stored unclassified (written to labels.jsonl)."""
        if self.classifier is None:
            return None
        since = (now - timedelta(hours=RELABEL_WINDOW_H)).isoformat()
        todo = [r for r in load_events(self.data_dir, 3000)
                if not r.get("classified") and r.get("id") not in self._relabel_tried
                and self._relabel_fails.get(r.get("id"), 0) < 2
                and (r.get("published_at") or r.get("collected_at") or "") >= since]
        todo = sorted(todo[::-1], key=lambda r: rule_tag(r.get("title") or "") == "NONE")[:min(RELABEL_PER_POLL, self.classifier.per_call)]  # 중요한 말 먼저, 그다음 최신
        if not todo:
            return None
        items = [RawItem(source=r.get("source") or "", kind=r.get("source_kind") or "rss", title=r.get("title") or "",
                         url=r.get("url") or "", published_at=r.get("published_at"),
                         category=r.get("source_category"), group=r.get("group") or "crypto",
                         summary=r.get("summary") or "") for r in todo]
        by_new_id = {it.id: r["id"] for it, r in zip(items, todo)}
        self.classifier.reserve = self._reserve(now)
        ai, cost, stop = self.classifier.classify(items)
        if stop and ("daily cap" in stop or "monthly limit is 0" in stop):
            return f"stopped: {stop[:120]}"  # budget: try these again later
        labels = {by_new_id.get(k, k): v for k, v in ai.items()}
        for r in todo:  # failed ones are not marked as tried (retried, at most twice more)
            if r["id"] in labels:
                self._relabel_tried.add(r["id"])
            elif not (stop and ("Timeout" in stop or "HTTP Error 503" in stop)):  # a busy model is not the item's fault: not counted, retried next poll
                self._relabel_fails[r["id"]] = self._relabel_fails.get(r["id"], 0) + 1
        append_labels(self.data_dir, labels, self.cfg["model"], now.isoformat(timespec="seconds"))
        return f"{len(labels)}/{len(todo)} ${cost:.4f}" + (f" ({stop[:80]})" if stop else "")

    def _monthly_ok(self) -> bool:
        return self.shared is None or self.shared.month_spent() < self.shared.monthly_limit()

    def summarize_pending(self, now: datetime, limit: int = SUMMARY_PER_POLL,
                          window_h: float = SUMMARY_WINDOW_H) -> dict | None:
        """Read + summarise recent classified articles that have no body_summary yet, most important first.
        Articles about a story that already has (or gets, in this run) a summary are linked to it instead."""
        if self.summarizer is None or self.reader is None:
            return None
        today = DailyBudget.today()
        if self._sum_stop_day == today:
            self.summary_status = SUMMARY_STOPPED
            return {"status": SUMMARY_STOPPED}
        if not self._monthly_ok():
            self.summary_status = MONTHLY_STOPPED
            return {"status": MONTHLY_STOPPED}
        events = load_events(self.data_dir, 3000)
        since = (now - timedelta(hours=window_h)).isoformat()
        since_story = (now - timedelta(hours=SAME_STORY_WINDOW_H)).isoformat()
        when = lambda r: r.get("published_at") or r.get("collected_at") or ""  # noqa: E731
        reps = [r for r in events if r.get("body_summary") and not r.get("same_as") and when(r) >= since_story]
        rows = [r for r in events if needs_summary(r) and r["id"] not in self._sum_tried and when(r) >= since]
        if not rows:
            self.summary_status = "ok"
            return None
        rows.sort(key=when, reverse=True)  # newest first, then by importance / my coins (stable)
        rows.sort(key=lambda r: (-(r.get("importance") or 0), -len(set(r.get("coins") or []) & {"BTC", "XLM"})))
        chosen: list[dict] = []
        links: dict[str, str] = {}
        for r in rows:
            rep = next((x for x in reps + chosen if x["id"] != r["id"] and same_story(r, x)), None)
            if rep is not None:
                links[r["id"]] = rep["id"]
            elif len(chosen) < limit:
                chosen.append(r)
        reads: dict[str, dict[str, int]] = {}
        items = []
        for r in chosen:
            text, st = self.rss_text.get(r["id"], ""), "rss"
            if not text:
                text, st = self.reader.read(r.get("url") or "")
            key = st.split(":")[0]
            src = reads.setdefault(r.get("source") or "?", {})
            src[key] = src.get(key, 0) + 1
            items.append(as_item(r, text))
            text = ""  # the article text is not kept
        spent0 = self.summarizer.spent()
        done, stop = self.summarizer.summarize(items, now)
        # a link only counts once its representative has (or will get) a summary
        keep_links = {d: rep for d, rep in links.items() if rep in done or any(x["id"] == rep for x in reps)}
        append_summaries(self.data_dir, done, keep_links)
        for i in done:
            self.rss_text.pop(i, None)
        if stop and stop.startswith(SUMMARY_STOPPED):
            self._sum_stop_day = today
            self.summary_status = SUMMARY_STOPPED if "monthly" not in stop else MONTHLY_STOPPED
            self._sum_tried.update(done)
        elif stop and stop.startswith("요약 일부 멈춤"):
            self.summary_status = stop
            self._sum_tried.update(done)
        else:
            self.summary_status = "ok"
            self._sum_tried.update(r["id"] for r in chosen)
        total = {}
        for per in reads.values():
            for k, v in per.items():
                total[k] = total.get(k, 0) + v
        return {"status": self.summary_status, "candidates": len(rows), "chosen": len(chosen),
                "summarized": len(done), "same_story_linked": len(keep_links), "read": total,
                "read_by_source": reads, "cost_usd": round(self.summarizer.spent() - spent0, 6),
                "error": stop if stop and not stop.startswith(("요약 멈춤", "요약 일부 멈춤")) else None}

    def maybe_weekly(self, now: datetime) -> str | None:
        if self.weekly is None:
            return None
        try:
            return self.weekly.tick(now, load_events, self.calendar)
        except Exception as exc:
            log.warning("weekly failed: %s", exc)
            return f"error:{type(exc).__name__}: {str(exc)[:160]}"

    def maybe_brief(self, now: datetime, force_slot: str | None = None) -> str | None:
        if self.briefer is None:
            return None
        if not self._monthly_ok():
            return "skipped: AI+ monthly limit"
        slot = force_slot or slot_due(now, self.brief_times, self.briefer.done_slots())
        if not slot:
            return None
        tries = self._brief_tries.setdefault(slot, [])
        if not force_slot and (len(tries) >= 3 or (tries and time.monotonic() - tries[-1] < BRIEF_RETRY_EVERY)):
            return None
        tries.append(time.monotonic())
        try:
            events = load_events(self.data_dir, 3000)
            rec = self.briefer.make(events, self.markets, self.calendar, slot, now)
            return f"ok:{slot} ${rec['cost_usd']:.4f}"
        except Exception as exc:
            log.warning("brief %s failed: %s", slot, exc)
            return f"error:{type(exc).__name__}: {str(exc)[:160]}"

    # ------------------------------------------------------------------ main poll
    def run_once(self, only: set[str] | None = None) -> dict:
        now = datetime.now(timezone.utc)
        slow: dict[str, str] = {}
        if self.macro:
            for job in (self.refresh_markets, self.refresh_calendar):
                try:
                    slow.update(job())
                except Exception as exc:
                    slow[job.__name__] = f"error:{type(exc).__name__}"
        items, status = self.fetcher.collect(only)
        new: list[RawItem] = []
        skipped_old = item_errors = 0
        done: set[str] = set()  # becomes "seen" only after the rows are on disk
        for it in items:
            try:
                if it.id in self.seen.ids or it.id in done:  # same id can appear twice in one poll (a Binance notice in two catalogs)
                    continue
                fresh = self._fresh(it, now)
            except (TypeError, ValueError) as exc:  # one bad date or address must not stop the others
                item_errors += 1
                log.warning("item skipped (%s): %s %r", type(exc).__name__, it.source, it.url)
                continue
            done.add(it.id)
            if fresh:
                new.append(it)
            else:
                skipped_old += 1
        uniq = new
        for it in uniq:  # feed full text: memory only, used by the summariser instead of reading the page
            raw = it.extra.get("rss_html")
            if raw:
                try:
                    txt = extract_text(raw) or clean_text(raw, 3000)
                except Exception as exc:  # paywalled or broken feed text: keep the title and link, no text
                    log.info("feed text skipped (%s): %s", type(exc).__name__, it.url)
                    continue
                if len(txt) >= 600:
                    self.rss_text[it.id] = txt[:3000]
        while len(self.rss_text) > RSS_TEXT_KEEP:
            self.rss_text.pop(next(iter(self.rss_text)))

        if self.classifier is None:
            ai, cost, stop = {}, 0.0, "ai off" if not self.ai else "no api key"
        else:
            self.classifier.reserve = self._reserve(now)
            uniq.sort(key=lambda it: rule_tag(it.title) == "NONE")  # 상한에 닿아도 중요한 것부터 판단
            try:
                ai, cost, stop = self.classifier.classify(uniq)
            except Exception as exc:  # articles are saved unlabelled; relabel() retries them
                ai, cost, stop = {}, 0.0, f"{type(exc).__name__}: {str(exc)[:160]}"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        cut = _cut_tail(self.events_path)
        with self.events_path.open("a", encoding="utf-8", errors="replace") as fh:  # a broken letter becomes "?"
            if cut:
                fh.write("\n")
            for it in uniq:
                row = {
                    "id": it.id,
                    "collected_at": now.isoformat(timespec="seconds"),
                    "published_at": it.published_at,
                    "source": it.source,
                    "source_kind": it.kind,
                    "source_category": it.category,
                    "group": it.group,
                    "title": it.title,
                    "summary": it.summary or None,
                    "url": it.url,
                    "rule_tag": rule_tag(it.title),
                    "classified": it.id in ai,
                    "model": self.cfg["model"] if it.id in ai else None,
                    **(ai.get(it.id) or {"coins": None, "event_type": None, "direction": None,
                                         "importance": None, "summary_ko": None,
                                         "why": None, "crypto_impact": None}),
                    **({} if it.id in ai else {"coins": rule_coins(it.title)}),
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.seen.ids |= done
        self.seen.save()

        try:
            relabel = self.relabel(now)
        except Exception as exc:
            relabel = f"error:{type(exc).__name__}"
        try:
            summ = self.summarize_pending(now)
        except Exception as exc:
            summ = {"status": f"error:{type(exc).__name__}"}
        brief = self.maybe_brief(now)
        weekly = self.maybe_weekly(now)
        self.status = {**self.status, **status, **slow}
        try:
            write_feed(self.data_dir, self.markets, self.calendar, self.status, now, brief=self.ai, ai_on=self.classifier is not None,
                       summary_status=self.summary_status if self.summarizer else "off",
                       ai_plus={"on": self.ai_plus, **(self.shared.status() if self.shared else {})})
            feed = "ok"
        except Exception as exc:
            feed = f"error:{type(exc).__name__}"
        market = None
        if time.monotonic() >= self._next_market_events:
            self._next_market_events = time.monotonic() + MARKET_EVENTS_EVERY
            try:
                market = f"ok:{write_market_events(self.data_dir, self.calendar, now)['줄']}"
            except Exception as exc:
                market = f"error:{type(exc).__name__}"
        summary = {
            "at": now.isoformat(timespec="seconds"), "only": sorted(only) if only else None, "sources": status, "slow": slow or None,
            "new": len(uniq), "skipped_old": skipped_old, "item_errors": item_errors, "classified": len(ai), "cost_usd": round(cost, 6),
            "spent_today_usd": round(self.budget.spent(), 6), "classify_stopped": stop,
            "relabel": relabel, "summarize": summ, "brief": brief, "weekly": weekly, "feed": feed,
            "market_events": market,
        }
        with (self.data_dir / "run_log.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
        return summary

    def run_forever(self, duration_sec: float | None = None) -> None:
        end = time.monotonic() + duration_sec if duration_sec else None
        interval = self.cfg["interval"]
        tick = min(interval, UPBIT_EVERY)
        next_full = 0.0
        while True:
            started = time.monotonic()
            full = started >= next_full
            if full:
                next_full = started + interval
            try:
                log.info("%s", json.dumps(self.run_once(None if full else {"Upbit"}), ensure_ascii=False))
            except Exception:
                log.exception("poll failed")
            if end and time.monotonic() + tick > end:
                return
            time.sleep(max(1.0, tick - (time.monotonic() - started)))
