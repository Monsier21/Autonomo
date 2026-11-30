"""ИИ-агент «Разведчик»: следит за официальными объявлениями игр и находит техработы.

Источники (официальные, только чтение, европейский/глобальный регион):
  RF Online NEXT - форум Netmarble rfonlinenext_gl (Notice, Update)
  Vampir         - форум Netmarble vampir_gb (Announcements)
  Lineage2M      - сообщество NCSOFT l2mru (Объявления), RU
Обычный код отбирает «похожие на техработы» объявления, нейросеть читает текст и достаёт время начала и конца.
Время модель только переписывает как в тексте (+ часовой пояс); перевод во время Киева делает код - так надёжнее.
Пока идут техработы, агент не чинит окна этой игры (сервер всё равно закрыт), а после - сам запускает проверку.
"""
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .ai import AiAgent

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
      "Accept": "application/json"}
NM = "https://forum.netmarble.com/api/game/{game}/official/forum/{forum}"
SOURCES = {
    "rf": {"kind": "netmarble", "game": "rfnext", "forum": "rfonlinenext_gl", "menus": [13, 19], "lang": "en_US"},
    "vampir": {"kind": "netmarble", "game": "thered", "forum": "vampir_gb", "menus": [6], "lang": "en_US"},
    "l2m": {"kind": "plaync", "board": "l2mru/board/notice"},
}
TITLES = {"rf": "RF", "vampir": "Vampir", "l2m": "L2M"}
CANDIDATE = re.compile(r"maintenance|техработ|технические работы|профилактик|обслуживани|patch|патч|server|сервер", re.I)
TZ = {"UTC": 0, "GMT": 0, "МСК": 3, "MSK": 3, "KST": 9, "PST": -8, "PDT": -7, "CET": 1, "CEST": 2, "EET": 2,
      "EEST": 3, "KYIV": None, "КИЕВ": None, "LOCAL": None}


def strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    lines = (re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in s.split("\n"))
    return "\n".join(ln for ln in lines if ln)


def to_local(stamp, tz):
    """'2026-11-27 06:00' + 'UTC'/'МСК'/'UTC+1' -> unix-время. None - если не разобрать."""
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
    if off is None:                       # уже местное (Киев) время
        return time.mktime(dt.timetuple())
    return dt.replace(tzinfo=timezone(timedelta(hours=off))).timestamp()


class Scout:
    def __init__(self, base, ai, api, log, say):
        self.path = os.path.join(base, "scout.json")
        self.log, self.say = log, say      # say(text) - Секретарь, срочное сообщение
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

    # --- источники
    def latest(self, g, n=8):
        """[(id, заголовок, время публикации, ссылка, функция-текст)]"""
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
                if "Lang:en" in (a.get("metaTags") or []):        # у L2M каждое объявление дублируется на английском
                    continue
                aid = a.get("id")
                out.append((f"l2m/{aid}", a.get("title", ""), 0,
                            f"https://lineage2m.plaync.com/ru/board/notice/view?articleId={aid}",
                            lambda aid=aid, api=api: strip_html(((self.s.get(f"{api}/article/{aid}", timeout=20).json()
                                                                  .get("article") or {}).get("content") or {}).get("content", ""))))
        return out

    # --- работа
    def run_once(self):
        new_windows = []
        ok_games, fresh = 0, 0
        for g in SOURCES:
            try:
                items = self.latest(g)
            except Exception as e:
                self.log(f"Разведчик: {TITLES[g]} - объявления не получены ({str(e)[:120]})", level="warn")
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
                    self.log(f"Разведчик: не прочитал «{title}» ({str(e)[:80]})", level="warn")
                    continue
                d = self.agent.decide(f"{g}:{aid}", f"Игра: {TITLES[g]}. Заголовок: {title}\n\nТекст:\n{body}",
                                      context=f"Сегодня {time.strftime('%Y-%m-%d')}.")
                if d is None:
                    continue                    # нейросеть недоступна или выключена - попробуем в следующий раз
                self.st["seen"][aid] = d.action
                if d.action != "maintenance":
                    continue
                a = d.args
                start, end = to_local(a.get("start", ""), a.get("tz")), to_local(a.get("end", ""), a.get("tz"))
                if not start or not end or end <= start or end < time.time():
                    self.log(f"Разведчик: «{title}» - время не разобрано или уже прошло ({a})", level="info")
                    continue
                w = {"game": g, "start": start, "end": end, "title": title, "url": url, "note": a.get("note", ""),
                     "act": d.do}
                self.st["windows"] = [x for x in self.st["windows"] if not (x["game"] == g and x["title"] == title)] + [w]
                new_windows.append(w)
        self.st["windows"] = [w for w in self.st["windows"] if w["end"] > time.time() - 86400]
        if len(self.st["seen"]) > 500:
            self.st["seen"] = dict(list(self.st["seen"].items())[-300:])
        # пульс: видно, что разведчик работает, даже когда нового нет
        self.st["last"] = {"at": time.strftime("%H:%M"), "games": ok_games, "of": len(SOURCES), "new": fresh,
                           "maint": len(new_windows)}
        self.log(f"Разведчик: проверил объявления {ok_games} из {len(SOURCES)} игр - "
                 + (f"новых {fresh}" + (f", техработ {len(new_windows)}" if new_windows else ", техработ нет")
                    if fresh else "нового нет"))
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
        """Окно техработ, идущее сейчас (с запасом 10 мин до и 15 мин после), если агенту разрешено действовать."""
        now = now or time.time()
        for w in self.st["windows"]:
            if w["game"] == g and w.get("act") and w["start"] - 600 <= now <= w["end"] + 900:
                return w
        return None
