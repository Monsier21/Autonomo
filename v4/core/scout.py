"""AI agent "Scout": watches the games' official announcements and finds maintenance windows.

Sources (official, read-only, European/global region):
  RF Online NEXT - Netmarble forum rfonlinenext_gl (Notice, Update)
  Vampir         - Netmarble forum vampir_gb (Announcements)
  Lineage2M      - NCSOFT community l2mru (Announcements), RU
Ordinary code selects announcements "that look like maintenance", the neural network reads the text and extracts the start and end times.
The model only copies the time as in the text (+ time zone); converting to Kyiv time is done by code - more reliable.
While maintenance goes on, the agent does not repair this game's windows (the server is closed anyway), and afterwards starts a check itself.
"""
from autonomo.i18n import T  # noqa: E402
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .ai import AiAgent
from .layout import NEWS, TITLE

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
      "Accept": "application/json"}
NM = "https://forum.netmarble.com/api/game/{game}/official/forum/{forum}"
SOURCES = NEWS
TITLES = TITLE
CANDIDATE = re.compile(r"maintenance|техработ|технические работы|профилактик|обслуживани|patch|патч|server|сервер", re.I)
# without the AI: maintenance words proper (not "patch"/"server") - such a title is told to the owner unread
STRONG = re.compile("|".join(CANDIDATE.pattern.split("|")[:5]), re.I)
TZ = {"UTC": 0, "GMT": 0, "МСК": 3, "MSK": 3, "KST": 9, "PST": -8, "PDT": -7, "CET": 1, "CEST": 2, "EET": 2,
      "EEST": 3, "KYIV": None, "КИЕВ": None, "LOCAL": None}


def strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    lines = (re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in s.split("\n"))
    return "\n".join(ln for ln in lines if ln)


def to_local(stamp, tz):
    """'2026-11-27 06:00' + 'UTC'/'MSK'/'UTC+1' -> unix time. None - if it cannot be parsed."""
    try:
        dt = datetime.strptime(stamp.strip()[:16], "%Y-%m-%d %H:%M")
    except (ValueError, AttributeError):
        return None
    t = (tz or "UTC").strip().upper().replace(" ", "")
    m = re.match(r"^(UTC|GMT)([+-]\d{1,2})(?::?(\d{2}))?$", t)
    if m:
        off = int(m.group(2)) + (int(m.group(3) or 0) / 60) * (1 if int(m.group(2)) >= 0 else -1)
    elif t in TZ:
        off = TZ[t]
    else:
        return None
    if off is None:                       # already local (Kyiv) time
        return time.mktime(dt.timetuple())
    return dt.replace(tzinfo=timezone(timedelta(hours=off))).timestamp()


class Scout:
    def __init__(self, base, ai, api, log, say):
        self.path = os.path.join(base, "scout.json")
        self.log, self.say = log, say      # say(text) - the Secretary, an urgent message
        self.agent = AiAgent(
            "scout", "Разведчик", {
                "maintenance": "это объявление о техработах (обслуживании) серверов; args: start, end - "
                               "'ГГГГ-ММ-ДД ЧЧ:ММ' как в тексте; tz - часовой пояс из текста (UTC, UTC+1, МСК, KST...); "
                               "note - что затронуто, коротко по-русски",
                "not_maintenance": "объявление не о техработах серверов (товары, ивенты, итоги, завершённые работы без "
                                   "будущего окна)",
            }, ai, api, log,
            role="Ты - помощник, который читает официальные объявления онлайн-игры и находит запланированные техработы "
                 "серверов. Игрок - в европейском регионе: если времена даны для нескольких регионов, бери Европу (EU), "
                 "иначе - UTC. Время не пересчитывай, переписывай как в тексте и укажи его часовой пояс.")
        self.s = requests.Session()
        self.s.headers.update(UA)
        self.st = {"seen": {}, "windows": []}
        try:
            with open(self.path, encoding="utf-8") as f:
                self.st.update(json.load(f))
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.st, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    # --- sources
    def latest(self, g, n=8):
        """[(id, title, publication time, link, text function)]"""
        src, out = SOURCES[g], []
        if src["kind"] == "netmarble":
            base = NM.format(game=src["game"], forum=src["forum"])
            self.s.headers["Referer"] = f"https://forum.netmarble.com/{src['forum']}"
            for menu in src["menus"]:
                r = self.s.get(f"{base}/article/list", timeout=20, params={
                    "rows": n, "start": 0, "viewType": "pv", "menuSeq": menu, "filterLanguageCd": src["lang"], "sort": "NEW"}).json()
                for a in r.get("articleList") or []:
                    aid, m = a.get("id"), menu
                    out.append((f"{src['forum']}/{aid}", a.get("title", ""), (a.get("regDate") or 0) / 1000,
                                f"https://forum.netmarble.com/{src['forum']}/view/{m}/{aid}",
                                lambda aid=aid, m=m, base=base: strip_html(
                                    (self.s.get(f"{base}/article/{aid}", params={"menuSeq": m, "viewFlag": "true"}, timeout=20)
                                     .json().get("article") or {}).get("content", ""))))
        else:
            api = "https://api-global-community.plaync.com/" + src["board"]
            self.s.headers["Referer"] = "https://lineage2m.plaync.com/"
            r = self.s.get(f"{api}/article/search/moreArticle", timeout=20, params={
                "isVote": "true", "moreSize": n * 2, "moreDirection": "BEFORE", "previousArticleId": 0}).json()
            for a in r.get("contentList") or []:
                if "Lang:en" in (a.get("metaTags") or []):        # in L2M every announcement is duplicated in English
                    continue
                aid = a.get("id")
                out.append((f"{g}/{aid}", a.get("title", ""), 0,
                            f"https://lineage2m.plaync.com/ru/board/notice/view?articleId={aid}",
                            lambda aid=aid, api=api: strip_html(((self.s.get(f"{api}/article/{aid}", timeout=20).json()
                                                                  .get("article") or {}).get("content") or {}).get("content", ""))))
        return out

    # --- work
    def postpone(self, g, minutes, why):
        """09.12: the launch itself saw a patch / closed server (core/cycle.py postpone_game) - a window like maintenance: the
                cycles skip the game, after the end the agent runs a check (agent.py). One such window per game."""
        now = time.time()
        w = {"game": g, "start": now, "end": now + minutes * 60, "title": why, "url": "", "note": why, "act": True, "src": "launch"}
        self.st["windows"] = [x for x in self.st["windows"] if not (x["game"] == g and x.get("src") == "launch")] + [w]
        self._save()
        return w

    def run_once(self):
        new_windows = []
        unchecked = []                          # 09.12: maintenance-like announcements the neural network could not read
        ok_games, fresh = 0, 0
        for g in SOURCES:
            try:
                items = self.latest(g)
            except Exception as e:
                self.log(T("scout.scout_announcements_not_received", v=TITLES[g], v2=str(e)[:120]), level="warn")
                continue
            ok_games += 1
            fresh += sum(1 for it in items if it[0] not in self.st["seen"])
            for aid, title, _ts, url, text in items:
                if aid in self.st["seen"] or not CANDIDATE.search(title):
                    if aid not in self.st["seen"]:
                        self.st["seen"][aid] = "skip"
                    continue
                try:
                    body = text()[:3500]
                except Exception as e:
                    self.log(T("scout.scout_did_not_read", title=title, v=str(e)[:80]), level="warn")
                    continue
                d = self.agent.decide(f"{g}:{aid}", f"Игра: {TITLES[g]}. Заголовок: {title}\n\nТекст:\n{body}",
                                      context=f"Сегодня {time.strftime('%Y-%m-%d')}.")
                if d is None:
                    # the neural network is unavailable (with the games open there is too little video memory) - try next time,
                    # but do not report "no maintenance": 09.12 the morning patch went unnoticed this way (38 of 40 answers None)
                    unchecked.append(f"{TITLES[g]}: {title}")
                    told = self.st.setdefault("told", [])
                    if aid not in told and STRONG.search(title):
                        told.append(aid)
                        self.say(T("scout.maybe_maintenance_unread", game=TITLES[g], title=title, url=url))
                    continue
                self.st["seen"][aid] = d.action
                if d.action != "maintenance":
                    continue
                a = d.args
                start, end = to_local(a.get("start", ""), a.get("tz")), to_local(a.get("end", ""), a.get("tz"))
                if not start or not end or end <= start or end < time.time():
                    self.log(T("scout.scout_the_time_was_not", title=title, a=a), level="info")
                    continue
                w = {"game": g, "start": start, "end": end, "title": title, "url": url, "note": a.get("note", ""),
                     "act": d.do}
                self.st["windows"] = [x for x in self.st["windows"] if not (x["game"] == g and x["title"] == title)] + [w]
                new_windows.append(w)
        self.st["windows"] = [w for w in self.st["windows"] if w["end"] > time.time() - 86400]
        if len(self.st["seen"]) > 500:
            self.st["seen"] = dict(list(self.st["seen"].items())[-300:])
        # pulse: shows the scout is working even when there is nothing new
        self.st["last"] = {"at": time.strftime("%H:%M"), "games": ok_games, "of": len(SOURCES), "new": fresh,
                           "maint": len(new_windows)}
        if len(self.st.get("told", [])) > 200:
            self.st["told"] = self.st["told"][-100:]
        if unchecked:
            self.log(T("scout.checked_unverified", ok=ok_games, total=len(SOURCES), n=len(unchecked),
                       titles="; ".join(unchecked[:3])[:240]))
        else:
            self.log(T("scout.checked_maint", ok=ok_games, total=len(SOURCES), fresh=fresh, m=len(new_windows)) if fresh and new_windows else T("scout.checked_clear", ok=ok_games, total=len(SOURCES), fresh=fresh) if fresh else T("scout.checked_nothing", ok=ok_games, total=len(SOURCES)))
        self._save()
        for w in new_windows:
            if w["act"]:
                self.say(self.describe(w))
        return new_windows

    @staticmethod
    def hm(t):
        return time.strftime("%d.%m %H:%M", time.localtime(t))

    def describe(self, w):
        return (f"🛠 Техработы {TITLES[w['game']]}: {self.hm(w['start'])} – {self.hm(w['end'])} (по Киеву)"
                + (f". {w['note']}" if w.get("note") else "") + f"\nВ это время окна {TITLES[w['game']]} не чиню. {w['url']}")

    def active(self, g, now=None):
        """The maintenance window going on now (with a 10 min margin before and 15 min after), if the agent is allowed to act."""
        now = now or time.time()
        for w in self.st["windows"]:
            if w["game"] == g and w.get("act") and w["start"] - 600 <= now <= w["end"] + 900:
                return w
        return None
