"""Reward Collector: once a day it goes through the RF, Vampir and Lineage2M windows and collects rewards the way you do
(the "Run for the collector, 3 games" video): events, mail, achievements, season pass; plus the paid actions you
allowed (purchases for gold/adena, clan donation, market, auction).

How it works:
  * windows - one at a time: wake -> open the menu -> enter a section -> collect while there is something -> back -> ...
    -> put the window to sleep (the agent's usual way) -> next window;
  * buttons are found by TEXT (Windows OCR, by words) and by red notification dots;
  * safety: it never presses buttons with words from BLOCK (delete, exit, premium, real money...);
    in a question window it presses "Confirm/OK" only if the question is a known safe one, otherwise "Cancel";
    purchases - only in its own scenarios and only if the price in game currency is not below the threshold
    (prices in diamonds/real money are small - such purchases are cancelled).
Every press is written to the run journal; an unclear screen - a snapshot and a move to the next section.
"""
from autonomo.i18n import T  # noqa: E402
import contextlib
from .collector_common import (BLOCK, CANCEL, CLAIM, CONFIRM, DOT_BOX, EXIT_BTN, EXIT_Q, EXTRA_LABELS, GAMES_ORDER, ICON_DY, MENU_BTN, MENU_REGION, MENU_WORDS, NickMap, OCR_SCALE, PAID, SAFE_QUESTIONS, SKILLS, SectionStop, Stopped, TAP_CLOSE, TITLE, TUNING, VISIT, WORLD, _n, _num, ctypes, is_sleep_text, json, merge_rows, nick_key, np, os, re, reddots, time)  # noqa: F401  names stay available as collector.X
from .errors import ClientDropped
from .col_rf import RFMixin, rf_auc_dots, rf_auc_active  # noqa: F401
from .col_vampir import VampirMixin
from .col_l2m import L2MMixin
from plugins.l2m.sections import L2MSectionsMixin
from plugins.rf.offline import RFOfflineMixin
from plugins.vampir.offline import VampirOfflineMixin


class Collector(RFMixin, VampirMixin, L2MMixin, L2MSectionsMixin, RFOfflineMixin, VampirOfflineMixin):
    ASK_TIMEOUT = 15 * 60          # how long to wait for your answer in the app to one question

    def __init__(self, runner, log, notify, allow, api=None, base="."):
        self.r, self.log, self.notify = runner, log, notify
        self.ctx, self.win = runner.ctx, runner.win
        self.allow = allow          # {"chests", "dismantle", "buy", "market"} - what you allowed
        self.api = api
        self.enabled = {}            # {"rf.mail": True, ...} - checkboxes from the app
        self.mem_path = os.path.join(base, "collector_memory.json")
        self.mode = "learn"
        self.stats = {}
        self.crew = None             # team helpers (core/crew.py): storekeeper, timekeeper, log analyst

    # ---------- skills ----------
    def load_skills(self):
        """Checkboxes from the app; at the same time we report the skill list to the app (new ones appear there by themselves)."""
        if not self.api:
            return
        self.api._req("POST", "/api/agent/collector/catalog", {"skills": [
            {k: v for k, v in sk.items() if k != "label"} for sk in SKILLS]})
        r = self.api._req("GET", "/api/agent/collector/skills")
        if isinstance(r, dict):
            self.enabled = r

    def load_scenarios(self):
        """Scenario builder (app → "Scenarios"): games and skills switched off for the morning / collect modes."""
        if not self.api:
            return
        r = self.api._req("GET", "/api/agent/scenarios")
        if isinstance(r, dict):
            self.scen = r

    def scen_mode(self):
        """Which set applies: a scheduled launch (without you, morning and the smart queue) - morning, a manual collection - collect."""
        return "morning" if getattr(self, "unattended", False) else "collect"

    def scen_order(self):
        """Game order in the collection: from the scenario builder for the current mode, otherwise RF, Vampir, Lineage2M."""
        cfg = (getattr(self, "scen", None) or {}).get(self.scen_mode()) or {}
        o = [g for g in (cfg.get("game_order") or []) if g in GAMES_ORDER]
        return o + [g for g in GAMES_ORDER if g not in o]

    def scen_off(self, g, skill):
        """Switched off in the builder for the current mode: a whole game or a specific skill."""
        if getattr(self, "only", None):
            return False                          # checking a skill / a morning run of one window from the tray - you picked it yourself
        cfg = (getattr(self, "scen", None) or {}).get(self.scen_mode()) or {}
        return g in (cfg.get("games_off") or []) or f"{g}.{skill}" in (cfg.get("skills_off") or [])

    def on(self, g, skill):
        """The skill is enabled: the checkbox in the app; by default - everything that needs no recording."""
        sk = next((x for x in SKILLS if x["game"] == g and x["id"] == skill), None)
        if sk is None:
            return False
        only = getattr(self, "only", None)
        if only and only[1] != "morning":          # checking one skill: only it (even if the checkbox is cleared)
            return (g, skill) == only[:2] and sk["status"] != "record"
        # only[1] == "morning": a morning run of one window - ALL skills, as in a normal collection (by the checkboxes in the app)
        if sk["status"] == "record":
            return False
        if self.scen_off(g, skill):
            return False
        m = self.skill_mode(g, skill)
        return m == "auto" if getattr(self, "unattended", False) else m != "off"      # on schedule - only "Self"

    def skill_mode(self, g, skill):
        """off - disabled, learn - learns (asks), auto - does it itself. The mode is set in the app per skill."""
        v = getattr(self, "enabled", {}).get(f"{g}.{skill}")
        if v in ("off", "learn", "auto"):
            return v
        if v is False:                       # old format (a checkbox)
            return "off"
        return "learn"

    def auto_games(self):
        """Games that have at least one skill in "Self" mode (only they are collected without you)."""
        return {g for g in GAMES_ORDER if any(
            self.skill_mode(sk["game"], sk["id"]) == "auto" for sk in SKILLS
            if sk["game"] == g and sk["status"] != "record" and not sk.get("system"))}

    def day_start_ts(self):
        """Start of the current game day (from the game update, like the shop)."""
        return self._shop_reset_ts()

    def has_auto(self):
        """Whether there are skills in "Self" mode (only they run on schedule without you)."""
        return any(self.skill_mode(sk["game"], sk["id"]) == "auto" for sk in SKILLS
                   if sk["status"] != "record" and not sk.get("system"))

    def label_skill(self, g, label):
        if (g, label) in EXTRA_LABELS:
            return EXTRA_LABELS[(g, label)]
        ids = [x["id"] for x in SKILLS if x["game"] == g and x["label"] == label]
        return ids[0] if ids else None

    def label_on(self, g, label):
        r = self._plug(g).label_on(self, label)
        if r is not None:
            return r
        sk = self.label_skill(g, label)
        return bool(sk) and self.on(g, sk)

    # ---------- learning: every press for your approval until learned ----------
    def level(self, g=None):
        """Going into offline farming: the "offline" skill mode of this game (off/learn/auto). Without a game - "learn"."""
        return self.skill_mode(g, "offline") if g else "learn"

    def game_levels(self):
        """{game: off/learn/auto} by the modes of the enabled skills: none enabled - off; all "Self" - auto; otherwise learn."""
        out = {}
        unatt = getattr(self, "unattended", False)
        for g in GAMES_ORDER:
            ms = [self.skill_mode(g, sk["id"]) for sk in SKILLS
                  if sk["game"] == g and sk["status"] != "record" and not sk.get("system")]
            ms = [m for m in ms if (m == "auto" if unatt else m != "off")]
            out[g] = "off" if not ms else ("auto" if all(m == "auto" for m in ms) else "learn")
        return out

    def mem(self):
        try:
            with open(self.mem_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def mem_put(self, key, ans):
        m = self.mem()
        e = m.setdefault(key, {"yes": 0, "no": 0, "never": False})
        if ans == "click":
            e["yes"] += 1
        elif ans == "never":
            e["never"] = True
        elif ans == "wrong":                # wrong button: the agent missed - learning of this action starts over
            e["yes"] = 0                    # (not a permanent ban: the action itself is needed, the place was wrong;
            e["wrong"] = e.get("wrong", 0) + 1   # a permanent ban is "✗ Unneeded")
        elif ans in ("empty", "early", "skip"):
            # "nothing to collect" / "too early" / the old "skip" - NOT a mistake: we do not break learning, only count
            e[ans] = e.get(ans, 0) + 1
        else:
            e["no"] += 1
        with open(self.mem_path, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    @staticmethod
    def learned(e):
        """Learned "press": 2 of your "yes" and no "no"/"never"."""
        return bool(e) and e.get("yes", 0) >= 2 and not e.get("no") and not e.get("never")

    def key(self, g, h, where, label, x, y):
        wx, wy, w, hh = self.rect(h)
        if label:
            return f"{g}|{where}|{label}"
        return f"{g}|{where}|точка@{int((x - wx) / w * 20)},{int((y - wy) / hh * 20)}"   # red dot - by place

    # 09.12 (your rule after the patch): new menus may put a red dot next to a purchase for diamonds / keys. A "receive" or
    # a red-dot press is never made when its row speaks of spending - in every game and even for a learned button
    # only a PRICE counts (task conditions say «купить в магазине», «потратить 1000 адены» - those are free rewards):
    SPEND_RX = re.compile(r"за\s*\d[\d\s.,]*\s*(?:\w+\s+)?(?:алмаз|ключ|кристал|рубин)|\bцена\b\s*:?\s*\d|стоимост\w*\s*:?\s*\d")

    def spend_near(self, g, h, x, y):
        """The text of the button's row if it speaks of spending (price, buy, "for N diamonds/keys"), otherwise ''."""
        try:
            wx, wy, _w, hh = self.rect(h)
            fy = (y - wy) / hh
            keep = getattr(self, "_last_lines", None)
            lines = self.words(g, h, region=(0.0, max(0.0, fy - 0.025), 1.0, min(1.0, fy + 0.025)), fast=True)
            self._last_lines = keep
        except Stopped:
            raise
        except Exception:
            return ""
        return next((t for t, _ in lines if self.SPEND_RX.search(t.lower())), "")

    def gate(self, g, h, x, y, why, key, kind):
        """Whether it may be pressed. Learned - yes; "never" - no; "self" mode - only learned and a free "receive";
                learning mode - a question in the app with a snapshot and a mark, wait for the answer."""
        # 09.12: a series of the same button (summon «Повтор») - the row was checked on the first press, the next ones skip the OCR
        skip = getattr(self, "_spend_checked", None) == key
        if kind in ("claim", "dot") and h is not None and not skip and getattr(getattr(self, "ctx", None), "ocr", None):
            sp = self.spend_near(g, h, x, y)
            if sp:
                self.log(T("collector.spend_blocked", why=why, t=sp[:80]), level="warn")
                self.stats.setdefault("notes", []).append(T("collector.spend_blocked_note", why=why, t=sp[:60]))
                return False
        e = self.mem().get(key)
        if e and e.get("never"):
            return False
        if self.learned(e):
            return True
        if self.mode == "auto":
            if kind == "claim" and not (e and e.get("no")):
                return True
            if kind == "nav" and key.startswith(f"{g}|меню|") and key.split("|")[2] in VISIT[g] + PAID[g] \
                    and self.label_on(g, key.split("|")[2]) and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 30.11: entering an enabled menu section - viewing (Vampir "market" with a red dot)
            if kind == "nav" and self._plug(g).safe_nav(key) and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # viewing by game rules (L2M schedule, RF events, bag/inventory) - not spending
            if kind == "nav" and "|вкладка|" in key and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 30.11: switching a tab - viewing only (the RF auction "Payment" was "not learned")
            if kind == "paid" and key.startswith(f"{g}|алхимия|ингредиент ") and not (e and (e.get("no") or e.get("wrong"))):
                # 30.11 (your "self" decision): the item already passed the alchemy rules (blue, the right enhancement, not jewellery beyond
                # the limit, not a lock) - we do not ask the name separately; your "no" and "wrong" about an item stay in force
                self.log(T("collector.collector_the_item_fits_the", why=why))
                return True
            self.log(T("collector.collector_is_not_learned_yet", why=why))
            self.stats.setdefault("skipped", []).append(why)
            return False
        return self.ask(g, h, x, y, why, key, kind)

    def ask(self, g, h, x, y, why, key, kind):
        from PIL import ImageDraw
        from .ai import thumb_b64
        wx, wy, w, hh = self.rect(h)
        img = self.ctx.grab().pil(wx, wy, w, hh).convert("RGB")
        d = ImageDraw.Draw(img)
        r = max(18, w // 60)
        cx, cy = x - wx, y - wy
        for k in range(4):
            d.ellipse((cx - r - k, cy - r - k, cx + r + k, cy + r + k), outline=(255, 40, 40))
        opts = [{"id": "click", "label": "✓ Нажать", "action": "click", "args": {}},
                {"id": "empty", "label": "💤 Нечего забирать / уже собрано", "action": "empty", "args": {}},
                {"id": "early", "label": "⏳ Рано, экран не готов", "action": "early", "args": {}},
                {"id": "wrong", "label": "🎯 Не та кнопка / не туда", "action": "wrong", "args": {}},
                {"id": "never", "label": "✗ Лишнее - здесь не делать никогда", "action": "never", "args": {}},
                {"id": "stop", "label": "⏹ Закончить раздел", "action": "stop", "args": {}}]
        paid = kind == "paid"
        r = self.api._req("POST", "/api/agent/ai/decisions", {
            "agent": "collector", "key": key[:80], "mode": "suggest",
            "question": ("💰 ПЛАТНОЕ: " if paid else "") + f"{why}. Нажать в красном круге?",
            "answer": {"action": "click", "args": {}, "why": "так было на вашем видео" if kind != "dot"
                       else "красная точка - тут есть награда", "options": opts,
                       "suggested": "skip" if paid else "click", "ask": True},
            "image": thumb_b64(img, 900)}, timeout=20) if self.api else None
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid:
            self.log(T("collector.collector_could_not_ask_the", why=why), level="warn")
            return False
        self.log(T("collector.collector_waiting_for_your_answer", why=why))
        t0, pinged = time.time(), False
        while time.time() - t0 < self.ASK_TIMEOUT:
            self.log.sleep(3)                    # check_stop inside: Stop works during waiting too
            if not pinged and time.time() - t0 > 30:  # a question hangs - remind in Telegram, otherwise it looks like a freeze
                pinged = True
                try:
                    self.notify(T("collector.the_collector_waits_for_an", why=why))
                except Exception:
                    pass
            dd = self.api._req("GET", f"/api/agent/ai/decisions/{rid}")
            if isinstance(dd, dict) and dd.get("status") in ("right", "fixed", "wrong"):
                if dd["status"] == "right":
                    ans = "skip" if paid else "click"
                else:
                    ans = (dd.get("correction") or {}).get("action") or "skip"
                note = str(dd.get("note") or "").strip()[:200]
                self.mem_put(key, ans)
                self.log(T("collector.your_answer", why=why, ans=ans, note=f' («{note}»)' if note else ''))
                return self._answer(g, h, x, y, why, key, kind, ans, note, img)
        self.log(T("collector.collector_no_answer_for_min", v=self.ASK_TIMEOUT // 60, why=why), level="warn")
        self.stats.setdefault("notes", []).append(f"без ответа: {why}")
        return False

    ANS_TEXT = {"click": "✓ нажать", "empty": "💤 нечего забирать", "early": "⏳ рано", "wrong": "🎯 не та кнопка",
                "never": "✗ лишнее", "stop": "⏹ закончить", "skip": "пропустить"}

    def _answer(self, g, h, x, y, why, key, kind, ans, note, img):
        """What to do with the answer. The reason goes into the journal, the summary and (for "wrong button") into the list of mistakes to review."""
        st = self.stats.setdefault("answers", {})
        st[ans] = st.get(ans, 0) + 1
        tail = f" - «{note}»" if note else ""
        if ans == "wrong":
            # agent mistake: a snapshot with a circle + the question + a comment -> training/mistakes (we analyse it and fix the skill)
            try:
                d = os.path.join(os.path.dirname(self.mem_path), "training", "mistakes")
                os.makedirs(d, exist_ok=True)
                name = time.strftime("%Y%m%d_%H%M%S") + "_" + re.sub(r"[^\w]+", "_", key)[:60]
                img.save(os.path.join(d, name + ".png"))
                with open(os.path.join(d, "mistakes.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "game": g, "key": key, "why": why,
                                        "note": note, "image": name + ".png"}, ensure_ascii=False) + "\n")
            except Exception as e:
                self.log(T("collector.collector_the_error_shot_was", e=e), level="warn")
            self.log(T("collector.collector_agent_mistake_wrong_button", why=why, tail=tail), level="warn")
            self.stats.setdefault("notes", []).append(f"🎯 не та кнопка: {why}{tail}")
            return False
        if ans == "early":
            n = self._early.get(key, 0) if hasattr(self, "_early") else 0
            self._early = getattr(self, "_early", {})
            if n < 2:                              # wait and ask again on a fresh screen
                self._early[key] = n + 1
                pace = getattr(self.ctx, "pace", None)
                if pace and h:
                    pace.stable(self.rect(h), h)
                self.log.sleep(2.0)
                self.log(T("collector.collector_too_early_waiting_and", why=why))
                return self.ask(g, h, x, y, why, key, kind)
            self._early.pop(key, None)
            self.stats.setdefault("notes", []).append(f"⏳ экран так и не был готов: {why}{tail}")
            return False
        if ans == "stop":
            if note:
                self.stats.setdefault("notes", []).append(f"⏹ {why}{tail}")
            raise SectionStop()
        if note:
            self.stats.setdefault("notes", []).append(f"{self.ANS_TEXT.get(ans, ans)}: {why}{tail}")
        return ans == "click"

    # ---------- screen ----------
    def rect(self, h):
        return self.win.rect(h)

    def _ocr(self, ocr, pil, scale):
        """Text recognition in the background: under PC load it takes tens of seconds, while "Stop" must work at once -
                we wait for the result in short pauses (Stop is checked in them)."""
        import threading
        box, t0 = {}, time.time()

        def run():
            try:
                box["r"] = ocr.read(pil, scale)
            except Exception as e:
                box["e"] = e
        th = threading.Thread(target=run, daemon=True)
        th.start()
        with self.log.phase("чтение текста (OCR)"):
            while th.is_alive():
                self.log.sleep(0.1)
        secs = time.time() - t0
        if secs > 6 and time.time() - getattr(self, "_ocr_told", 0) > 300:
            self._ocr_told = time.time()
            self.log(T("collector.collector_reading_the_screen_text", secs=secs),
                     level="warn")
        if "e" in box:
            raise box["e"]
        return box.get("r") or []

    def words(self, g, h, region=None, scale=None, fast=False):
        """[(phrase-line, [words with screen coordinates])] - the window text.
                region = (x0, y0, x1, y1) in window fractions - read only this part (several times faster)."""
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return []
        x, y, w, hh = self.rect(h)
        pace = getattr(self.ctx, "pace", None)
        if pace and not fast and not pace.fresh(h):   # fast - tooltips live <1 s (alchemy 29.11)
            with self.log.phase("ожидание покоя перед чтением"):
                pace.stable((x, y, w, hh), h)        # we do not read the screen in the middle of a transition
        if region:
            x, y, w, hh = (x + int(w * region[0]), y + int(hh * region[1]),
                           int(w * (region[2] - region[0])), int(hh * (region[3] - region[1])))
        shot_ = self.ctx.grab()
        self._last_grab = shot_                       # the same frame is needed for the colour of the tooltip letters (_tip_rank)
        pil = shot_.pil(x, y, w, hh)
        out = []
        for ln in self._ocr(ocr, pil, scale or OCR_SCALE[g]):
            ws = [dict(t=_n(wd["text"]), x=x + wd["x"], y=y + wd["y"], w=wd["w"], h=wd["h"])
                  for wd in ln.get("words") or [{"text": ln["text"], "x": ln["x"], "y": ln["y"], "w": ln["w"],
                                                  "h": ln["h"]}]]
            out.append((_n(ln["text"]), ws))
        out = merge_rows(out)
        self._last_lines = out
        self._bag_check(g, out)
        return out

    # 05.12: the bare "overload" caught "CPU overload" from someone else's window (a chat over the game) - a false "bag is full"
    BAG_FULL_RX = re.compile(r"сумка (пере)?полн|сумка заполнен|инвентарь (пере)?полн|инвентарь заполнен|"
                             r"освободите место|нехватк\w* места|(сумка|инвентарь|вес) \w*перегруж|перегружен\w* (сумка|инвентарь)")

    def _bag_check(self, g, lines):
        """The game said "bag is full" (29.11, an L2M window): we collect nothing more in this window - "receive"
                presses would be wasted; it goes to the summary so that you free some space."""
        if getattr(self, "_bag_full", False) or not lines:
            return
        mt = self.BAG_FULL_RX.search(self.full_text(lines))
        if mt:
            self._bag_full = True
            nick = getattr(self, "_nick", "")
            ft = self.full_text(lines)
            ctx = ft[max(0, mt.start() - 30):mt.end() + 30].replace("\n", " ")
            self.log(T("collector.bag_overfull_window", v=TITLE.get(g, g), nick=nick, ctx=ctx),
                     level="warn")
            self.stats.setdefault("notes", []).append(
                f"🎒 {TITLE.get(g, g)} {nick}: сумка переполнена - часть наград не забрана, освободите место")

    @staticmethod
    def phrase(lines, words, exact=False, region=None):
        """Where a phrase is on the screen: [(line text, cx, cy)] - by the line's words (menu captions on one line do not get mixed up)."""
        hits = []
        for text, ws in lines:
            for ph in words:
                pw = ph.split()
                for i in range(len(ws) - len(pw) + 1):
                    seg = ws[i:i + len(pw)]
                    joined = " ".join(s["t"] for s in seg)
                    ok = joined == ph if exact else (joined.startswith(ph) and len(joined) <= len(ph) + 3)
                    if not ok:
                        continue
                    x0 = min(s["x"] for s in seg)
                    x1 = max(s["x"] + s["w"] for s in seg)
                    y0 = min(s["y"] for s in seg)
                    y1 = max(s["y"] + s["h"] for s in seg)
                    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                    if region and not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
                        continue
                    hits.append((text, cx, cy, ph, (x0, y0, x1, y1)))
                # recognition splits a word with a space ("почт а", "ком поненты"): glue neighbouring words without a space
                if not any(hh[3] == ph and hh[0] == text for hh in hits):
                    target = ph.replace(" ", "")
                    for k in (len(pw) + 1, len(pw) + 2):
                        for i in range(len(ws) - k + 1):
                            seg = ws[i:i + k]
                            if "".join(s["t"] for s in seg) != target:
                                continue
                            x0 = min(s["x"] for s in seg)
                            x1 = max(s["x"] + s["w"] for s in seg)
                            y0 = min(s["y"] for s in seg)
                            y1 = max(s["y"] + s["h"] for s in seg)
                            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                            if region and not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
                                continue
                            hits.append((text, cx, cy, ph, (x0, y0, x1, y1)))
        return hits

    def full_text(self, lines):
        return " ".join(t for t, _ in lines)

    def trace(self, tag, lines=None, lossless=False):
        """Detailed run trace: screen snapshot + recognised text (shots/ctrace_*). Cleaned together with the snapshots."""
        if not getattr(self, "tracing", False) and not lossless:
            return
        try:
            self._tn = getattr(self, "_tn", 0) + 1
            stamp = time.strftime("%H%M%S")
            base = getattr(self.log, "shotdir", "shots")
            os.makedirs(base, exist_ok=True)
            safe = re.sub(r"[^\w]+", "_", tag)[:40]
            name = f"ctrace_{stamp}_{self._tn:03d}_{safe}"
            img = self.ctx.grab().pil().convert("RGB")
            if lossless:                                # analysis: small red dots disappear in JPG
                img.save(os.path.join(base, name + ".png"))
            else:
                img.save(os.path.join(base, name + ".jpg"), quality=70)
            if lines is not None:
                with open(os.path.join(base, name + ".json"), "w", encoding="utf-8") as f:
                    json.dump([[t, [[w["t"], int(w["x"]), int(w["y"]), int(w["w"]), int(w["h"])] for w in ws]]
                               for t, ws in lines], f, ensure_ascii=False)
        except Exception as e:
            self.log(T("collector.collector_the_trace_was_not", e=e), level="warn")

    def _steps(self):
        try:
            from . import steplog
            return steplog.get()
        except Exception:
            return None

    def _step_begin(self, h):
        """Window frame BEFORE a press (for the step journal). Never interferes with the press."""
        try:
            sl = self._steps()
            if sl and sl.enabled and h:
                from . import steplog
                steplog.quiet(True)                  # we write this step ourselves (with the reaction), the low-level duplicate is muted
                return sl.grab_small(self.ctx, self.rect(h))
        except Exception:
            pass
        return None

    def _step_end(self, h, before, g, why, where, label, kind, x, y, react, double=False):
        try:
            sl = self._steps()
            if not (sl and sl.enabled):
                return
            from . import steplog
            steplog.quiet(False)
            after = sl.grab_small(self.ctx, self.rect(h)) if h else None
            try:                                     # approval key - for comparing v3/v4 (must not change when moving into plugins)
                key_ = self.key(g, h, where, label, x, y) if (g and h and kind != "safe") else None
            except Exception:
                key_ = None
            sl.step({"game": g, "nick": getattr(self, "_nick", None), "where": where, "label": label, "kind": kind,
                     "why": why, "x": int(x), "y": int(y), "react": react, "double": double, "key": key_}, before, after)
        except Exception:
            pass

    def click(self, x, y, why, g=None, h=None, where="", label="", kind="safe", quick=False):
        """The press itself - inside input.target(window): the click is checked against the window it is meant for.
                quick - the caller reads the next screen itself (summon screens): only a short reaction check."""
        t = getattr(self.ctx.inp, "target", None)
        with (t(h or getattr(self, "cur_h", None)) if t else contextlib.nullcontext()):
            return self._click(x, y, why, g, h, where, label, kind, quick)

    def _click(self, x, y, why, g=None, h=None, where="", label="", kind="safe", quick=False):
        """kind: safe (close/cancel - no question), nav, claim, dot, confirm, paid - through the gate."""
        if kind in ("claim", "dot") and getattr(self, "_bag_full", False):
            self.log(T("collector.collector_the_bag_is_overfull", why=why))
            return False
        if kind != "safe" and g is not None:
            if not self.gate(g, h, x, y, why, self.key(g, h, where, label, x, y), kind):
                return False
        self.log(T("collector.collector", why=why))
        if g is not None and getattr(self, "tracing", False):
            # the "before" text is the one we decided to press on (just read); no new recognition needed
            self.trace(f"до_{why}", getattr(self, "_last_lines", None))
        h = h or getattr(self, "cur_h", None)
        sb = self._step_begin(h)
        btn_case = self._btn_case_prepare(g, h, x, y, label, kind)   # button snapshot BEFORE the press
        film = getattr(self, "film", None)
        if film:
            film.mark(x, y, why)
        pace = getattr(self.ctx, "pace", None)
        if not (h and pace):
            self.ctx.inp.click(int(x), int(y), hover=True, after=0.08, quick_hover=True)
            self.log.sleep(0.9)
            self._step_end(h, sb, g, why, where, label, kind, x, y, None)
            return True
        # pressed -> made sure: wait for the game's reaction (longer if it lags). We do NOT repeat ourselves: many buttons are
        # toggles (≡ opens and closes the menu), and a late first press + a repeat = closed again.
        # Whether to press once more is decided by the next step on a fresh (calm) screen snapshot.
        # transitions (menu, section): the caller itself waits for the needed screen further on - only a short check here
        quick = quick or (kind == "nav" and "меню" not in why) or "смотрю название предмета" in why \
            or "эйнхасад" in why.lower() or "убираю подсказку" in why     # 06.12 (your decision): the "Einhasad energy overflow" window - the reaction cannot be determined, we do not write false "did not react"
        # "reading the name": the tooltip fades faster than a second, the reaction detector does not catch it -
        # 01.12 chronic false "did not react" (5 of 8 runs) and an extra 1.7 s per cell
        with self.log.phase("проверка нажатия (ждём реакцию)"):
            ok = pace.click(h, self.rect(h), lambda: self.ctx.inp.click(int(x), int(y), hover=True, after=0.08, quick_hover=True),
                            retries=0, why=why, quick=quick, pos=(x, y))
        self._last_react = ok
        self._step_end(h, sb, g, why, where, label, kind, x, y, True if ok else (None if quick else False))   # fast ones - the reaction was not awaited
        if ok and btn_case:
            self._btn_case_save(btn_case)
        if not ok and not quick:
            # 07.12 (analysis of 34 cases over 3 days): a frame change is only a hint. The game world is animated, and a menu/window
            # opens while the frame changes by less than the threshold (L2M menu, RF "Recycling") - a false alarm in every report.
            # A real miss is always caught by the next step with its own warning ("menu did not open", "analysis window did not
            # open", "exit does not help", "window did not close", the result check) - so here it is only a reference.
            miss = getattr(getattr(self.ctx, "pace", None), "last_miss", None)
            self.log(T("collector.no_reaction", why=why, detail=T("collector.no_reaction_detail", diff=miss['diff'], thr=miss['thr'], base=miss['base'], wait=miss['wait']) if miss else ''))
            self.stats.setdefault("noreact", 0)
            self.stats["noreact"] += 1
            self._trace_noreact(why)
        return True

    def _trace_noreact(self, why):
        """"Did not react" - save the screen and the recognised text (at most once per 6 h per press, no more than 12 per day):
                a set of real cases accumulates for analysing false positives and for rehearsals - you do not have to look for them."""
        try:
            seen = self.__dict__.setdefault("_noreact_seen", {})
            now = time.time()
            day = [t for t in seen.values() if now - t < 86400]
            if now - seen.get(why, 0) < 6 * 3600 or len(day) >= 12:
                return
            seen[why] = now
            self.trace(f"нет_реакции_{why}", getattr(self, "_last_lines", None), lossless=True)
        except (OSError, AttributeError, TypeError, ValueError) as e:   # the snapshot is optional; we do not break collection because of it
            self.log(T("collector.collector_the_no_reaction_shot", e=e), level="warn")

    def nap(self, sec):
        """Pause RIGHT after a press, when the game has already answered (pace checked the picture change and calm): take 60%, not less than
                0.4 s. Not used in waiting loops (animations, button search) - they need the full time."""
        if sec >= 0.8 and getattr(self, "_last_react", False) and getattr(self.ctx, "pace", None):
            sec = max(TUNING["nap_min"], sec * TUNING["nap_factor"])
        self.log.sleep(sec)

    def esc(self):
        """We press Esc nowhere: it is not in your recordings, and in the world it opens "exit the game?".
                Windows are closed with buttons ("Cancel", the cross, the exit arrow)."""
        self.log(T("collector.collector_not_pressing_esc_it"))

    # ---------- question windows and "touch to close" ----------
    @staticmethod
    def _is_button(text):
        """The line is a button caption (all words from "Cancel/Confirm…"), not a word inside a phrase: "Нет смертей" is not the "Нет" button."""
        ws = [w.strip(".,!?:;«»()") for w in str(text).lower().split()]
        return bool(ws) and all(w in CANCEL or w in CONFIRM for w in ws)

    def handle_popup(self, g, h, lines, paid_ok=False, einhasad_ok=True):
        """True - something was pressed. A question: a safe one - "Confirm", otherwise "Cancel". Paid ones - only in scenarios."""
        txt = self.full_text(lines)
        tap = self.phrase(lines, TAP_CLOSE)
        if tap:
            self.click(tap[0][1], tap[0][2], "закрываю окно наград («коснитесь, чтобы закрыть»)")
            return True
        if self._plug(g).popup(self, h, lines, txt):    # the game's own window (RF: schedule results)
            return True
        cancel = [c for c in self.phrase(lines, CANCEL, exact=True) if self._is_button(c[0])]
        conf = [c for c in self.phrase(lines, CONFIRM, exact=True) if self._is_button(c[0])]
        if not (cancel and conf):
            return False
        if "эйнхасад" in txt and einhasad_ok:      # 29.11 22:43 (your rule): we collect ALL the mail and bonuses - always "OK"
            self.click(conf[0][1], conf[0][2], f"{TITLE[g]}: энергия Эйнхасад переполнена - всё равно забираю («ОК», как в записи)")
            return True
        if "эйнхасад" in txt:                       # L2M: "you exceeded the max energy… you will receive only a part" - we do not lose it
            self.click(cancel[0][1], cancel[0][2], f"{TITLE[g]}: энергия Эйнхасад переполнена - «Отмена» (письмо подождёт)")
            self.stats.setdefault("notes", []).append(f"{TITLE[g]}: почта с энергией Эйнхасад не забрана (переполнение)")
            return "stop"
        if any(q in txt for q in SAFE_QUESTIONS) and not paid_ok:
            q = next((q for q in SAFE_QUESTIONS if q in txt), "вопрос")
            if not self.click(conf[0][1], conf[0][2], f"вопрос «{txt[:60]}» - подтверждаю", g, h, "вопрос", q, "confirm"):
                self.click(cancel[0][1], cancel[0][2], "вы не одобрили - «Отмена»")
            return True
        if paid_ok:
            return False                              # decided by the paid scenario
        self.click(cancel[0][1], cancel[0][2], f"незнакомый вопрос «{txt[:80]}» - «Отмена»")
        return True

    # ---------- section: collect while there is something ----------
    def active(self, box):
        """The button is active (bright text), not the grey "already collected": the 90th percentile of the text brightness."""
        import numpy as np
        x0, y0, x1, y1 = [int(v) for v in box]
        a = self.ctx.grab().crop(x0, y0, max(4, x1 - x0), max(4, y1 - y0))
        if a is None:
            return True
        lum = a[..., :3].astype(int).max(axis=2)
        return float(np.percentile(lum, 90)) >= 150



    def tabs_claim_all(self, g, h, where, limit=12):
        """Vampir "Achievements" (as you showed): a tab with a red dot at the top -> "Collect all" -> the next one,
                while there are dots at the top. Separate "Receive rewards" are not touched."""
        x, y, w, hh = self.rect(h)
        got, tried = 0, set()
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h)
            if self.handle_popup(g, h, lines):
                continue
            b = self.phrase(lines, ("забрать все", "забрать всё"))
            if b and ("all", round(b[0][2] / 25)) not in tried:
                tried.add(("all", round(b[0][2] / 25)))
                if self.click(b[0][1], b[0][2], f"{where}: «Забрать всё»", g, h, where, "забрать все", "claim"):
                    got += 1
                    self.log.sleep(1.2)
                    self.handle_popup(g, h, self.words(g, h))
                continue
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            top = [(x + d[0], y + d[1]) for d in dots if d[1] < hh * 0.14 and d[0] < w * 0.9
                   and (round((x + d[0]) / 25), round((y + d[1]) / 25)) not in tried]
            if not top:
                break
            dx, dy = top[0]
            tried.add((round(dx / 25), round(dy / 25)))
            tried = {t for t in tried if t[0] != "all"}        # on a new tab "Collect all" is available again
            # the dot is to the right of the tab name: press further left, on the caption itself
            if self.click(dx - 0.05 * w, dy + 0.015 * hh, f"{where}: вкладка с красной точкой", g, h, where,
                          "вкладка с точкой", "dot"):
                self.log.sleep(1.0)
        return got

    def k(self, h):
        p = getattr(self.ctx, "pace", None)
        return p.factor(h) if p else 1.0

    def zero_in_dotted(self, g, h, nick, label):
        """We entered a section because of a red dot but could not press "Receive/Collect" even once - maybe the game
                changed the section (button, tabs, title) and the skill no longer recognises it. We report it with a snapshot."""
        shot = self.log.shot(self.ctx.grab(), f"collector_zero_{g}")
        text = (f"🔎 {TITLE[g]} {nick}: в «{label}» была красная точка, но я ничего не нашёл, что забрать - "
                "возможно, игра что-то поменяла в разделе. Снимок приложен; если так и есть - нужна новая запись навыка.")
        self.log(T("collector.collector_there_was_a_red", v=TITLE[g], nick=nick, label=label),
                 level="warn", shot=shot)
        self.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick} «{label}»: точка была, забрать не смог")
        try:
            self.notify(text, shot)
        except TypeError:
            self.notify(text)

    @staticmethod
    def standalone(c, lines):
        """This is a button, not a word in text. A button caption stands apart: the gap to the neighbouring words of the line is noticeably larger than
                the letter height. In a sentence ("...can collect a reward...") the words are tight - we do not press that (30.11, Vampir mail)."""
        x0, y0, x1, y1 = c[4]
        hgt = max(1.0, y1 - y0)
        for text, ws in lines:
            if text != c[0]:
                continue
            for q in ws:
                qx0, qx1 = q["x"], q["x"] + q["w"]
                if qx1 <= x0 + 1 or qx0 >= x1 - 1:       # a word outside the found caption
                    if abs((q["y"] + q["h"] / 2) - (y0 + y1) / 2) > hgt * 0.8:
                        continue                          # another line of text
                    gap = (x0 - qx1) if qx1 <= x0 + 1 else (qx0 - x1)
                    if gap < hgt * 1.3:
                        return False
            return True
        return True

    def crawl(self, g, h, where, limit=30, extra=()):
        x, y, w, hh = self.rect(h)
        seen = {}
        got = 0
        menu_x0 = x + w * 0.93                       # the column of the close/menu button at the top right - not touched
        words = tuple(extra) + CLAIM
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if self._plug(g).crawl_extra(self, g, h, lines, where):   # RF: the raffle on the event board
                got += 1
                continue
            hits = [c for c in self.phrase(lines, words) if c[2] > y + hh * 0.08]
            hits = [c for c in hits if self.standalone(c, lines)]   # the button stands alone, not a word inside a sentence
            hits = [c for c in hits if seen.get((round(c[1] / 25), round(c[2] / 25)), 0) < 1]
            # grey ones ("already collected") are not touched and not asked about
            fresh = []
            for c in hits:
                if self.active(c[4]):
                    fresh.append(c)
                else:
                    seen[(round(c[1] / 25), round(c[2] / 25))] = 9
            if fresh:
                c = sorted(fresh, key=lambda c: (-len(c[3]), c[2]))[0]      # first "receive all"
                k = (round(c[1] / 25), round(c[2] / 25))
                seen[k] = 1                                 # "skip" - not asked again in this section
                if self.click(c[1], c[2], f"{where}: «{c[3]}»", g, h, where, c[3], "claim"):
                    got += 1
                    seen[k] = 0 if c[3] in ("получить все", "получить всё", "забрать все", "забрать всё") else 1
                continue
            # red dots: tabs/rows/days where a reward is still available
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            dots = [(x + d[0], y + d[1]) for d in dots
                    if x + d[0] < menu_x0 and y + d[1] > y + hh * 0.08
                    and seen.get((round((x + d[0]) / 25), round((y + d[1]) / 25)), 0) < 1]
            if not dots:
                break
            dx, dy = dots[0]
            seen[(round(dx / 25), round(dy / 25))] = 1
            # the dot is at the top right corner of the button: press a bit to the left and lower, onto the button itself
            self.click(dx - 18 * w / 2560, dy + 14 * w / 2560, f"{where}: красная точка", g, h, where, "", "dot")
        return got

    # ---------- menu ----------
    def menu_open(self, g, h):
        lines = self.words(g, h, MENU_REGION.get(g))
        nm = self._plug(g).not_menu_words           # signs of an open SECTION (not the menu), see the game plugin
        if nm and self.phrase(lines, nm):
            return None
        return lines if len(self.phrase(lines, MENU_WORDS[g], exact=True)) >= 2 else None

    def menu_settled(self, g, h):
        """The menu slides out: captions read while it moves will not match the red dots (and the press would miss).
                Wait until the menu settles, and read the captions again."""
        p = getattr(self.ctx, "pace", None)
        if p:
            x, y, w, hh = self.rect(h)
            r = MENU_REGION.get(g, (0, 0, 1, 1))
            p.stable((x + int(w * r[0]), y, int(w * (r[2] - r[0])), hh), h, timeout=1.5)
        self._menu_up = True
        return self.menu_open(g, h)

    def close_menu(self, g, h):
        """We opened the menu ourselves but there is nowhere to go - close it with the same icon (≡ became ×), otherwise the menu interferes later
                (for example, the energy-saving lightning)."""
        if not getattr(self, "_menu_up", False):
            return
        self._menu_up = False
        plug = self._plug(g)
        if plug.close_menu_blind:
            self.click(*plug.menu_pos(self, h), f"{TITLE[g]}: закрываю меню (заходить некуда)")
        elif g in MENU_BTN and self.menu_open(g, h):          # the menu is really open (otherwise ≡ would open it again)
            # 30.11 20:06: the RF menu stayed open (Esc does not close it, the exit button missed) - with the same icon, ≡ became ×
            x, y, w, hh = self.rect(h)
            fx, fy = MENU_BTN[g]
            self.click(x + w * fx, y + hh * fy, f"{TITLE[g]}: закрываю меню (заходить некуда)")

    def open_menu(self, g, h):
        x, y, w, hh = self.rect(h)
        if getattr(self, "_menu_up", False):
            # 30.11: the menu was left open on purpose (cards/souls are not needed, alchemy comes next). In L2M with the menu open
            # quick_world sees the "world" - ≡ was pressed a second time and closed the menu, then opened it again
            lines = self.menu_open(g, h)
            if lines:
                return lines
            self._menu_up = False
        lines = None if self.quick_world(g, h) else self.menu_open(g, h)   # in the world the menu is definitely closed
        if lines:
            self._menu_up = True
            return lines
        for att in range(2):
            if att == 1:                              # 29.11 22:36: over the section hung the "Einhasad energy... Continue?" window -
                try:                                  # ≡ could not be pressed under it; first close the window by the rules
                    self.handle_popup(g, h, self.words(g, h))
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
            fx, fy = MENU_BTN[g]
            mx, my = x + w * fx, y + hh * fy
            pos = self._plug(g).menu_pos(self, h)      # L2M: the red circle with ≡ at the top right of the game area
            if pos:
                mx, my = pos
            if not self.click(mx, my, f"{TITLE[g]}: открываю меню (≡)", g, h, "меню", "≡", "nav"):
                return None
            # "≡" is a toggle: repeating it without checking by captions that the menu is absent is not allowed (on a running background
            # the menu appearance is not always visible as a "reaction" - a repeat would close an open menu)
            t0 = time.time()
            while time.time() - t0 < min(3.0, 1.5 * self.k(h)):  # the menu slides out not at once
                self.log.sleep(0.6)
                lines = self.menu_open(g, h)
                if lines:
                    return self.menu_settled(g, h)
        shot = self.log.shot(self.ctx.grab(), f"collector_menu_{g}")
        self.log(T("collector.collector_the_menu_did_not", v=TITLE[g]), level="warn", shot=shot)
        return None

    BTN_CASE_DAYS = 7

    def _btn_case_prepare(self, g, h, x, y, label, kind):
        """Successful presses - new checks for the Tester: the area around the button caption (uncompressed) and
                the text read there. Once per 7 days per button; only if the caption is really visible in the screen text."""
        try:
            if not (g and h and label) or kind in ("safe", "dot") or "точка@" in label:
                return None
            from . import ocrcases
            lines = getattr(self, "_last_lines", None) or []
            if label.replace(" ", "") not in ocrcases.nospace(lines).lower():
                return None
            seen = self._btn_seen()
            k = f"{g}|{label}"
            if time.time() - seen.get(k, 0) < self.BTN_CASE_DAYS * 86400:
                return None
            wx, wy, w, hh = self.rect(h)
            bw, bh = int(w * 0.30), int(hh * 0.12)
            ox, oy = max(wx, int(x - bw / 2)), max(wy, int(y - bh / 2))
            img = self.ctx.grab().pil(ox, oy, bw, bh).convert("RGB")
            sub = []
            for t, ws in lines:
                ws2 = [q for q in ws if ox <= q["x"] and q["x"] + q["w"] <= ox + bw and oy <= q["y"] and q["y"] + q["h"] <= oy + bh]
                if ws2:
                    sub.append((" ".join(q["t"] for q in ws2), ws2))
            return (g, label, img, sub, (ox, oy), k)
        except Exception:
            return None

    def _btn_seen(self):
        from . import ocrcases
        try:
            with open(os.path.join(ocrcases.root(os.path.dirname(self.mem_path)), "_btn_seen.state"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _btn_case_save(self, case):
        try:
            from . import ocrcases
            g, label, img, sub, off, k = case
            ocrcases.save_case(os.path.dirname(self.mem_path), g, "btn", img, sub, off, [label], OCR_SCALE[g],
                               why="удачное нажатие")
            seen = self._btn_seen()
            seen[k] = time.time()
            with open(os.path.join(ocrcases.root(os.path.dirname(self.mem_path)), "_btn_seen.state"), "w",
                      encoding="utf-8") as f:
                json.dump(seen, f, ensure_ascii=False)
        except Exception as e:
            self.log(T("collector.collector_the_button_check_for", e=e), level="warn")

    def menu_case(self, g, h, lines):
        """Menu captions that certainly exist in this game but were not read (or were read as "почт а") - save
                an uncompressed menu snapshot as a case for the Tester (once per run per caption)."""
        try:
            from . import ocrcases
            expect = sorted(set(VISIT[g]) | set(PAID[g]))   # 09.12: only captions the skills click; menu_words only detect the menu
            found = {c[3] for c in self.phrase(lines, tuple(expect), exact=True)}
            miss = [e for e in expect if e not in found]
            told = getattr(self, "_case_told", set())
            if not miss or set(miss) <= told:
                return
            self._case_told = told | set(miss)
            x, y, w, hh = self.rect(h)
            r = MENU_REGION.get(g, (0, 0, 1, 1))
            ox, oy = x + int(w * r[0]), y + int(hh * r[1])
            img = self.ctx.grab().pil(ox, oy, int(w * (r[2] - r[0])), int(hh * (r[3] - r[1]))).convert("RGB")
            name = ocrcases.save_case(os.path.dirname(self.mem_path), g, "menu", img, lines, (ox, oy), expect,
                                      OCR_SCALE[g], why="не прочитаны: " + ", ".join(miss))
            self.log(T("collector.collector_the_menu_captions_were", miss=miss, name=name),
                     level="warn")
        except Exception as e:
            self.log(T("collector.collector_the_recognition_case_was", e=e), level="warn")

    def dotted(self, g, h, lines):
        """Menu sections with a red dot on the icon: [caption]. Without a dot there is nothing to collect, we do not enter."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        try:                                                 # 06.12 (one account): the dot blinks/is still being drawn - a second frame, merge
            self.log.sleep(1.0)
            a2 = self.ctx.grab().crop(x, y, w, hh)
            if a2 is not None:
                dots = list(dots) + list(reddots.find_dots(a2, scale=w / 2560, game=g))
        except Exception as e_:
            if isinstance(e_, Stopped):
                raise
        want = tuple(l for l in VISIT[g] + PAID[g] if self.label_on(g, l))
        self.menu_case(g, h, lines)
        out = []
        hits = list(self.phrase(lines, want))
        mem = self._label_mem()
        for c in hits:                                       # where the captions stand now - remember (the in-game menu stays in one place)
            mem[(g, c[3])] = ((c[1] - x) / w, (c[2] - ICON_DY[g] * hh - y) / hh)
        by_mem = set()
        for lb in want:
            if any(c[3] == lb for c in hits):
                continue
            # 07.12 (every run: "почта" is read as "пои“ та", the "tasks/shop" line as garbage): the caption was not read -
            # the dot by its icon was lost. First a similar caption, otherwise the place where the item stood before (the menu does not move)
            fz = self.fuzzy_label(lines, lb)
            if fz:
                hits += fz
            elif (g, lb) in mem:
                fx_, fy_ = mem[(g, lb)]
                cx_, cy_ = x + fx_ * w, y + fy_ * hh + ICON_DY[g] * hh
                hits.append(("", cx_, cy_, lb, (cx_, cy_, cx_, cy_)))
                by_mem.add(lb)
        self._label_mem_save()
        for c in hits:
            lx, ly = c[1] - x, c[2] - y
            # the dot is at the top right corner of the icon above the caption
            bx0, bx1, by0, by1 = DOT_BOX[g]
            if any(bx0 * w <= dx - lx <= bx1 * w and by0 * hh <= dy - ly <= by1 * hh for dx, dy, _ in dots):
                if c[3] not in out:
                    out.append(c[3])
                    if c[3] in by_mem:
                        self.log(T("collector.collector_the_caption_was_not", v=TITLE[g], v2=c[3]))
        return out

    def _label_mem_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "menu_labels.json") if getattr(self, "mem_path", None) else None

    def _label_mem(self):
        """Where the menu items stand (window fractions, icon): {(game, caption): (x, y)}. Remembered between agent launches."""
        mem = self.__dict__.get("_label_mem_d")
        if mem is None:
            mem = {}
            p = self._label_mem_path()
            try:
                with open(p, encoding="utf-8") as f:
                    for k, v in json.load(f).items():
                        g_, lb = k.split("|", 1)
                        mem[(g_, lb)] = tuple(v)
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            self._label_mem_d = mem
        return mem

    def _label_mem_save(self):
        p = self._label_mem_path()
        if not p:
            return
        try:
            from autonomo.platform.store import atomic_write_json
            atomic_write_json(p, {f"{g_}|{lb}": [round(v[0], 4), round(v[1], 4)] for (g_, lb), v in self._label_mem().items()})
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def fuzzy_label(lines, label, ratio=0.75):
        """A menu caption garbled by the background ("Почта" -> "пои“ та", 29.11 16:51: because of this the mail was skipped).
                We glue 1-3 neighbouring words of the line (letters only) and compare with the needed caption by similarity."""
        import difflib
        if len(label) < 4:
            return []
        letters = lambda t: re.sub(r"[^a-zа-яё]", "", t.lower())
        best = None
        for text, ws in lines:
            for k in (1, 2, 3):
                for i in range(len(ws) - k + 1):
                    seg = ws[i:i + k]
                    r = difflib.SequenceMatcher(None, letters("".join(sg["t"] for sg in seg)), label).ratio()
                    if r >= ratio and (best is None or r > best[0]):
                        x0 = min(sg["x"] for sg in seg)
                        x1 = max(sg["x"] + sg["w"] for sg in seg)
                        y0 = min(sg["y"] for sg in seg)
                        y1 = max(sg["y"] + sg["h"] for sg in seg)
                        best = (r, (text, (x0 + x1) / 2, (y0 + y1) / 2, label, (x0, y0, x1, y1)))
        return [best[1]] if best else []

    def go(self, g, h, label, lines=None):
        """Menu -> section: press the ICON above the caption (in Vampir the caption is not a button). True - entered."""
        lines = lines or self.open_menu(g, h)
        if lines is None:
            return False
        hit = self.phrase(lines, (label,), exact=True) or self.phrase(lines, (label,)) or self.fuzzy_label(lines, label)
        _x, _y, _w, hh = self.rect(h)
        mem = self._label_mem()
        if not hit:
            # 06.12: "mail" with a red dot was not read the first time - the mail was not collected. We re-read the menu,
            # then take the place where this item stood last time (the in-game menu stays in one place)
            self.log.sleep(0.8)
            again = self.menu_open(g, h)
            if again:
                hit = self.phrase(again, (label,), exact=True) or self.phrase(again, (label,)) or self.fuzzy_label(again, label)
            if hit:
                lines = again
        if hit:
            mem[(g, label)] = ((hit[0][1] - _x) / _w, (hit[0][2] - ICON_DY[g] * hh - _y) / hh)
            tx, ty = hit[0][1], hit[0][2] - ICON_DY[g] * hh
        elif (g, label) in mem and self.menu_open(g, h):
            fx_, fy_ = mem[(g, label)]
            tx, ty = _x + fx_ * _w, _y + fy_ * hh
            self.log(T("collector.caption_unread_press_old", v=TITLE[g], label=label))
        else:
            self.trace(f"нет_подписи_{label}", lines, lossless=True)
            self.log(T("collector.collector_the_caption_in_the", v=TITLE[g], label=label), level="warn")
            return False
        for att in range(2):
            if not self.click(tx, ty,
                              f"{TITLE[g]}: раздел «{label}»" + (" (ещё раз: меню всё ещё открыто)" if att else ""),
                              g, h, "меню", label, "nav"):
                return False
            # make sure the section opened: the menu left the screen (a check by menu captions, not by "the picture
            # changed" - the character always runs). Did not leave - the game lags: the section icon is not a toggle,
            # press it once more (the menu will not close)
            t0 = time.time()
            while time.time() - t0 < min(8.0, 4 * self.k(h)):
                if not self.menu_open(g, h):
                    self._menu_up = False
                    self._entered = label
                    return True
                self.log.sleep(0.3)
        self.trace(f"раздел_не_открылся_{label}", self.words(g, h), lossless=True)      # 30.11: what is on the screen - for analysis
        self.log(T("collector.collector_the_section_did_not", v=TITLE[g], label=label),
                 level="warn")
        return False

    @staticmethod
    def _similar(a, b):
        import difflib
        return difflib.SequenceMatcher(None, a[:600], b[:600]).ratio() > 0.85

    def quick_world(self, g, h):
        """The world is seen by an anchor picture - fast, without text recognition (2-3 s under load).
                We do not decide a dark L2M frame this way (sleep or a dark section) - then False, then the usual check with text."""
        from . import l2m_diamonds as L2
        scr = self.ctx.grab()
        x, y, w, hh = self.rect(h)
        a = scr.crop(x, y, w, hh)
        if a is None or (self._plug(g).sleep_is_dark and L2.asleep(a)):
            return False
        gd = self.r.games[g]
        names = [n for n in WORLD[g] if n in gd.anchors]
        n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
        return bool(n)

    def in_world(self, g, h, lines=None):
        """In the world or asleep (dark sleep screen) - Esc is not needed further (it would open "exit the game?").
                Dark ≠ sleep: dark sections (L2M "Daily help") are full of text, while the sleep screen has a couple of captions."""
        from . import l2m_diamonds as L2
        scr = self.ctx.grab()
        x, y, w, hh = self.rect(h)
        a = scr.crop(x, y, w, hh)
        busy_text = lines is not None and sum(len(ws) for _, ws in lines) > 14
        dark = self._plug(g).sleep_is_dark
        if dark and a is not None and L2.asleep(a) and not busy_text:
            return True
        if not dark and self.asleep_text(g, h):
            return True
        gd = self.r.games[g]
        names = [n for n in WORLD[g] if n in gd.anchors]
        n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
        return bool(n)

    DROP_KICK = ("не удалось переместиться", "сеанс будет завершен", "перезапустите клиент")

    def drop_reason(self, g, lines):
        """Why the client was kicked ('' - it was not). The game window "Не удалось переместиться… перезапустите клиент" (2 of 3
                phrases) or the Vampir character selection screen (05.12: the agent pressed the exit button for 2 minutes on an empty screen)."""
        txt = self.full_text(lines)
        if sum(1 for k in self.DROP_KICK if k in txt) >= 2:
            return "игра завершила сеанс («не удалось переместиться, перезапустите клиент»)"
        return self._plug(g).drop_reason(txt)

    def enter_from_charselect(self, g, nick):
        """Vampir: the client stands at character selection - enter the game the same way as the window check (state
                char_start: "Start game"), without waiting for a separate check. True - reached the world/sleep."""
        h = getattr(self, "cur_h", None)
        self.log(T("collector.collector_character_selection_entering_t", v=TITLE[g], nick=nick), level="warn")
        try:
            ok, _ = self.r.run_client(g, h, 1)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("collector.collector_did_not_enter_from", v=TITLE[g], nick=nick, e=e), level="warn")
            return False
        self.log(T("collector.char_select_result", game=TITLE[g], nick=nick, what=T("collector.entered_game") if ok else T("collector.not_entered")), level="info" if ok else "warn")
        return bool(ok)

    def check_dropped(self, g, h, lines):
        why = self.drop_reason(g, lines)
        if not why:
            return
        nick = getattr(self, "_nick", "") or "?"
        conf = self.phrase(lines, CONFIRM, exact=True) if "сеанс" in why else None
        if conf:
            self.click(conf[0][1], conf[0][2], f"{TITLE[g]}: сеанс завершён - «Подтвердить»")
        if not getattr(self, "_retried", False) and self._plug(g).recover_drop(self, why, nick):
            self._recovered = True                   # entered the game - one() will run this account once more
            self._dropped_now = True
            raise ClientDropped(why)
        self.log(T("collector.collector_client_crash_skipping_the", v=TITLE[g], nick=nick, why=why),
                 level="warn")
        d = self.__dict__.setdefault("dropped", [])
        if (g, nick) not in d:
            d.append((g, nick))
        self._dropped_now = True
        raise ClientDropped(why)

    def back(self, g, h, n=3, to_menu=False):
        """Close the section windows. Esc - one at a time and with a check: in the world (or in the menu, if to_menu) - stop.
                This way "exit the game?" no longer opens; if it did open - "Cancel" and stop."""
        for _ in range(n):
            if not to_menu and not getattr(self, "_menu_up", False) and self.quick_world(g, h):
                return                                      # already in the world - we do not read the text
            lines = self.words(g, h)
            self.check_dropped(g, h, lines)                 # 05.12: the client was kicked - skills are pointless further
            if self.phrase(lines, EXIT_Q):
                c = self.phrase(lines, CANCEL, exact=True)
                if c:
                    self.click(c[0][1], c[0][2], "вопрос о выходе из игры - «Отмена»")
                return
            if self.handle_popup(g, h, lines):
                continue
            txt_b = self.full_text(lines)
            if "купить все" in txt_b and "цена" in txt_b:    # 30.11: the "Buy all" window remained after the run was stopped
                cc = self.phrase(lines, CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], f"{TITLE[g]}: осталось окно «Купить все» - «Отмена»")
                    continue
            if self.close_news(g, h, lines):                # the shop news window covers the exit arrow too
                continue
            if to_menu and len(self.phrase(lines, MENU_WORDS[g], exact=True)) >= 2:
                return
            if self.in_world(g, h, lines):
                self._exit_clicks = 0
                return
            plug = self._plug(g)
            if plug.exit_direct:
                # L2M: as you showed - the exit arrow at the top right (Esc in the world opens "exit the game?")
                self.click(*plug.exit_pos(self, h), f"{TITLE[g]}: закрываю раздел (стрелка выхода)")
                continue
            # We do not press Esc blindly (in the world it opens "exit the game?"): only the exit button at the top right
            lines2 = lines
            if self.in_world(g, h, lines2) or (to_menu and len(self.phrase(lines2, MENU_WORDS[g], exact=True)) >= 2):
                return
            if self.phrase(lines2, EXIT_Q) or self.handle_popup(g, h, lines2):
                continue
            if True:
                # Esc did not close it (a full-screen section) - press the exit button at the top right
                _exit_clicks = getattr(self, "_exit_clicks", 0) + 1
                self._exit_clicks = _exit_clicks
                if _exit_clicks == 1:
                    seen = " | ".join(t for t, _ in lines2[:14])
                    self.log(T("collector.collector_the_screen_is_neither", v=TITLE[g], v2=seen[:300]))
                    self.trace("выход_не_закрыл_раздел", lines2, lossless=True)
                if _exit_clicks > 2:
                    self._exit_clicks = 0
                    self.log(T("collector.collector_leaving_does_not_help", v=TITLE[g]), level="warn")
                    return
                x, y, w, hh = self.rect(h)
                pos = self._plug(g).exit_pos(self, h)
                if pos:
                    ex, ey = pos
                else:
                    ex, ey = x + w * EXIT_BTN[g][0], y + hh * EXIT_BTN[g][1]
                self.click(ex, ey, f"{TITLE[g]}: закрываю раздел (кнопка выхода)")

    def tab(self, g, h, label):
        hit = self.phrase(self.words(g, h), (label,), exact=True)
        if hit:
            if self.click(hit[0][1], hit[0][2], f"вкладка «{label}»", g, h, "вкладка", label, "nav"):
                self.log.sleep(1.0)
                return True
        return False

    # ---------- paid scenarios (allowed by you) ----------
    def confirm_paid(self, g, h, what, min_price, button, price_words, need=()):
        """Purchase window: the price (a number in the line with price_words: "price", "commission"...) in game currency >= the threshold
                and no real money anywhere -> the button; price not found / small / real money -> "Cancel".
                (The balance in the header does not count: only the price line is taken.)"""
        self._paid_why = ""
        lines = self.words(g, h)
        txt = self.full_text(lines)
        nums = [_num(m) for t, _ in lines if any(p in t for p in price_words)
                for m in re.findall(r"\d[\d\s.,]*", t)]
        price = max(nums) if nums else 0
        if not price and price_words:
            # price digits are sometimes not recognised (L2M: gold on a dark background) - read the price line larger
            row = self.phrase(lines, price_words)
            if row:
                x0, y0, x1, y1 = row[0][4]
                wx, wy, ww, wh = self.rect(h)
                zl = self.words(g, h, region=((x1 - wx) / ww, (y0 - wy - 10) / wh, min(1.0, (x1 - wx + ww * 0.25) / ww),
                                              (y1 - wy + 10) / wh), scale=3)
                zn = [_num(m) for t, _ in zl for m in re.findall(r"\d[\d\s.,]*", t)]
                price = max(zn) if zn else 0
        cancel = self.phrase(lines, CANCEL, exact=True)
        bad = any(b in txt for b in ("uah", "грн", "₴", "$", "€"))
        miss = [n for n in need if n not in txt]
        if bad or price < min_price or miss:
            why = ("реальные деньги/алмазы" if bad else f"это не окно покупки (нет {miss})" if miss
                   else f"цена {price} меньше порога {min_price}")
            if cancel:
                self.click(cancel[0][1], cancel[0][2], f"{what}: {why} - «Отмена»")
            else:
                self.esc()
            return False
        # "Buy" in the window, not "Buy all" on the page behind it (that one is lower and also starts with "buy")
        b = [c for c in self.phrase(lines, (button,), exact=True) if not re.search(button + r"\s+вс[её]", c[0])]
        if not b:
            self._paid_why = "no_button"                       # the window exists, "Buy" is not readable (grey): nothing to buy
            self.log(T("collector.there_is_no_buy_button", what=what))
            if cancel:
                self.click(cancel[0][1], cancel[0][2], f"{what}: «Купить» недоступна - «Отмена»")
            else:
                self.esc()
            return False
        b = sorted(b, key=lambda c: -c[2])[0]                  # the button at the bottom of the window, not the title
        if not self.click(b[1], b[2], (f"{what}: подтверждаю ({price:,})".replace(",", " ") if price else f"{what}: подтверждаю"),
                          g, h, "платное", what.split(":")[-1].strip(), "paid"):
            if cancel:
                self.click(cancel[0][1], cancel[0][2], f"{what}: вы не одобрили - «Отмена»")
            else:
                self.esc()
            return False
        self.stats.setdefault("paid", []).append((f"{what} ({price:,})".replace(",", " ")) if price
                                                 else f"{what} (цена не прочитана)")
        self.log.sleep(1.5)
        self.handle_popup(g, h, self.words(g, h))
        return True




















    # ---------- RF inventory: manual disassembly (recording 30.11) ----------
    RF_DIG = str.maketrans({"В": "8", "Б": "6", "О": "0", "З": "3", "о": "0", "в": "8", "б": "6", "з": "3", "Ь": "", "ь": "",
                            "l": "1", "I": "1", "|": "1", "O": "0", "S": "5", "B": "8"})





    def _at(self, h, pt):
        x, y, w, hh = self.rect(h)
        return x + w * pt[0] / 1920, y + hh * pt[1] / 1080

    def dclick(self, x, y, why, g, h, where, label, kind):
        """Double click (use an item) - with approval, like an ordinary press."""
        if kind != "safe" and not self.gate(g, h, x, y, why, self.key(g, h, where, label, x, y), kind):
            return False
        self.log(T("collector.collector", why=why))
        film = getattr(self, "film", None)
        if film:
            film.mark(x, y, why)
        sb = self._step_begin(h)
        self.ctx.inp.dclick(int(x), int(y))
        self.log.sleep(1.0)
        self._step_end(h, sb, g, why, where, label, kind, x, y, None, double=True)
        return True









    _SOULSHOT = None










    TIP_OK = re.compile(r"^(\+\d+ )?[а-яёa-z]", re.I)        # 29.11: "Плащ Святого Духа" - with a capital letter


    RANK_OK = ("blue",)              # your rule 29.11: only blue ones go to alchemy; red ones - NEVER
























    # ---------- window run "per game day" (launching windows from the app: already done - skip) ----------
    def _days_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "collector_days.json")

    def _days_load(self):
        try:
            with open(self._days_path(), encoding="utf-8") as f:
                d = json.load(f)
            return NickMap(d) if isinstance(d, dict) else NickMap()
        except (OSError, ValueError, AttributeError):
            return NickMap()

    def day_done(self, g, nick):
        """Time of the window's run in the current game day (an "HH:MM" string) or None. A day starts at the game update, like the shop.
                The nick in any spelling (the same name written with different letters): _days_load - NickMap."""
        t = (self._days_load().get(f"{g}|{nick}") or {}).get("done")
        if isinstance(t, (int, float)) and t >= self._shop_reset_ts():
            return time.strftime("%H:%M", time.localtime(t))
        return None

    def day_mark(self, g, nick):
        try:
            d = self._days_load()
            d[f"{g}|{nick}"] = {"done": time.time(), "at": time.strftime("%Y-%m-%d %H:%M")}
            with open(self._days_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def days_today(self):
        """{'game|nick': 'HH:MM'} - windows run in the current game day (for the app)."""
        out = {}
        try:
            for k in self._days_load():
                g, _, nick = k.partition("|")
                t = self.day_done(g, nick)
                if t:
                    out[k] = t
        except Exception:
            pass
        return out





    # ---------- one window ----------
    def _sleep_names(self, g, gd):
        """Anchors of the game's sleeping (not dark) screens - from the plugin (sleep_anchors), only those the game has."""
        return [n for n in self._plug(g).sleep_anchors if n in gd.anchors]

    def _plug(self, g):
        """Game plugin (the shared registry plugins/) - whatever is specific to each game."""
        from autonomo.plugins import get
        p = get(g, log=getattr(self, "log", None))
        if p is None:
            raise RuntimeError(f"нет плагина игры {g}")
        return p
   # L2M sleeps with a dark screen

    def asleep_text(self, g, h):
        return is_sleep_text(self.full_text(self.words(g, h)))

    def wake(self, g, h):
        """The common wake (dark screen) + sleeping screens that are not dark: recognised by pictures and by the text "Swipe…"."""
        for att in range(3):
            if self.r.wake(g, h):
                continue
            gd = self.r.games[g]
            names = self._sleep_names(g, gd)
            n, _ = gd.detect(self.ctx.grab(), self.win, h, names) if names else (None, 0)
            # 30.11: Vampir's "Swipe across the centre…" screen (anchor economy) is also in the "world" list - quick_world counted the window as
            # awake, the menu did not open, the analysis was skipped. For Vampir we check sleep before the "world".
            if not (self._plug(g).sleep_beats_world and n) and self.quick_world(g, h):
                return                                      # woke up and the world is visible - we do not check further
            if n or self.asleep_text(g, h):
                self.r.wake(g, h, force=True)
                continue
            return
        if self.asleep_text(g, h):
            shot = self.log.shot(self.ctx.grab(), f"collector_wake_{g}")
            try:                                            # for analysis: is the window minimised / not in the foreground? (01.12, an account after minimising)
                st = (f"свёрнуто={self.win.is_min(h)}, на переднем плане={self.win.foreground() == h}, "
                      f"игра в списке сворачиваемых={g in self.r.park_games()}")
            except (OSError, AttributeError, TypeError, ValueError):
                st = "состояние окна не прочитано"
            self.log(T("collector.collector_the_window_does_not", v=TITLE[g], st=st), level="warn", shot=shot)

    def _diamonds_after(self, g, h, nick):
        """End of collection for a window: read the diamonds and send the number to the app (like "Update diamonds"). If it fails -
                it is not a collection failure: the next diamond reading will pick it up."""
        try:
            line = self.r.read_diamond_for(g, h, nick)
            if line and ("не прочитано" in line or "НЕ РАСПОЗНАНО" in line):
                # 29.11 18:08: after alchemy the diamond panel is not visible yet (exit animation) - exit once more and read again
                self.log(T("collector.collector_the_diamond_panel_is"))
                self.back(g, h, 4)
                self.log.sleep(3.0)
                line = self.r.read_diamond_for(g, h, nick) or line
            if line:
                self.stats.setdefault("dia_lines", []).append(line)      # 10.12: into the report
                self.log((T("collector.relay", line=line.replace(' | ', ' ').split(' {"')[0])),
                         level="info" if ("отправлено:" in line or "отложено:" in line) else "warn")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("collector.collector_diamonds_after_collection_were", v=TITLE[g], nick=nick, e=e), level="warn")

    # report: which skills were applied to which accounts (owner 09.12: a line of emoji with "accounts done / windows")
    SKILL_EMOJI = {"почта": "📩", "бонусы": "🏆", "событие": "🏆", "особое": "🏆", "достижения": "🏆", "сезонный": "🎫",
                   "магазин": "🛒", "аукцион": "⚖️", "рынок": "⚖️", "портреты": "🖼", "клан": "🛡"}
    SKILL_ORDER = ("📩", "🏆", "🎫", "🛒", "♣️", "⚖️", "🔨", "🖼", "🛡", "💀", "🎟")

    def mark_skill(self, g, nick, emo):
        """Remember: the skill `emo` was applied in this account's window (counted once per account)."""
        self.stats.setdefault("sk", {}).setdefault(g, {}).setdefault(emo, set()).add(nick)

    def skills_line(self, g, total):
        sk = self.stats.get("sk", {}).get(g, {})
        parts = [f"{e} {len(sk[e])}/{total}" for e in self.SKILL_ORDER if sk.get(e)]
        return "  ·  " + " | ".join(parts) if parts else ""

    def _claim_section(self, g, h, nick, label, lines):
        """Enter a menu section and collect (by the section's look). 0 - did not enter / nothing to collect."""
        got = 0
        if self.go(g, h, label, lines=lines):        # the same menu snapshot where the dot was found
            before = got
            plug = self._plug(g)
            r = plug.claim_section(self, g, h, nick, label)     # the section in its own way (tabs, the "receive all" button...)
            got += r if r is not None else self.crawl(g, h, f"{TITLE[g]} «{label}»")
            if got > before:
                plug.after_claim(self, label)
                if label in self.SKILL_EMOJI:
                    self.mark_skill(g, nick, self.SKILL_EMOJI[label])
            if got == before and not getattr(self, "_bag_full", False):   # no room - this is not "the game changed"
                self.zero_in_dotted(g, h, nick, label)
        return got

    def one(self, g, h, nick):
        self._retried, self._recovered = False, False
        self._one(g, h, nick)
        if self._recovered:                            # entered from character selection - collect this account again
            self._recovered, self._retried = False, True
            self.stats[g]["all"] -= 1
            self._one(g, h, nick)
            self._retried = False

    # ---------- result check (layer 2 of the step journal): only observes and records, presses nothing again ----------
    def _verify_on(self):
        try:
            base = getattr(self.log, "base", None)
            return isinstance(base, str) and not os.path.exists(os.path.join(base, "verify.off"))
        except Exception:
            return False

    def _verify(self, g, h, nick, what, ok, detail=""):
        """Verdict on a step/section result: into the journal, the step journal (with a window frame on failure) and stats["verify"]."""
        try:
            if not self._verify_on():
                return
            mark = "подтверждено" if ok else "НЕ подтверждено"
            self.log(T("collector.outcome_check", game=TITLE.get(g, g), nick=nick, what=what, mark=mark, detail=f' ({detail})' if detail else ''),
                     level="info" if ok else "warn")
            self.stats.setdefault("verify", []).append({"g": g, "nick": nick, "what": what, "ok": bool(ok), "detail": detail,
                                                        "t": time.strftime("%H:%M:%S")})
            sl = self._steps()
            if sl and sl.enabled:
                fr = sl.grab_small(self.ctx, self.rect(h)) if (h and not ok) else None
                sl.step({"src": "verify", "game": g, "nick": nick, "what": what, "ok": bool(ok), "detail": detail}, None, fr)
        except Exception as e:
            if isinstance(e, Stopped):
                raise

    def _verify_menu(self, g, h, nick, todo, done, starved):
        """After the sections: the menu again - the dot of the completed sections must go out. We open the menu only if
                there were sections (otherwise extra seconds on every window)."""
        if not (todo and self._verify_on()):
            return
        try:
            self.back(g, h, 3, to_menu=True)
            lines = self.menu_open(g, h) or self.open_menu(g, h)
            if not lines:
                self._verify(g, h, nick, "меню после разделов", False, "меню не открылось - точки не проверены")
                return
            still = self.dotted(g, h, lines)
            for label in todo:
                if label in PAID[g]:
                    continue                                 # paid (shop/auction) - the dot may legitimately remain
                if label in starved:
                    self._verify(g, h, nick, f"«{label}»", False, "отложено: сумка полна")
                elif label not in done:
                    self._verify(g, h, nick, f"«{label}»", False, "точка была, раздел не посещён")
                else:
                    self._verify(g, h, nick, f"«{label}»", label not in still,
                                 "точка погасла" if label not in still else "точка осталась после сбора")
                    if label == self._plug(g).retry_section and label in still and not getattr(self, "_mail_second", False) and not getattr(self, "_mail_einhasad", False):
                        self._mail_retry = True               # your decision 06.12: return to the mail at the end of the window
            for label in still:
                if label not in todo:
                    self._verify(g, h, nick, f"«{label}»", False, "точка появилась после сбора (в начале не видели)")
                    if label == self._plug(g).retry_section and not getattr(self, "_mail_second", False):
                        self._mail_retry = True               # 07.12 (one account): a letter arrived during collection - we will collect it at the end of the window
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("collector.outcome_check_the_menu_was", e=e), level="warn")
        finally:
            try:                                             # the following steps wait for the world (RF inventory is pressed at once by the icon)
                self.close_menu(g, h)
                self.back(g, h, 3)
                self._menu_up = False
            except Exception as e:
                if isinstance(e, Stopped):
                    raise

    def _verify_sleep(self, g, h, nick):
        """After putting to sleep the window must sleep: L2M - a dark screen; RF/Vampir - a sleeping anchor or the text "Swipe…".
                06.12: the RF engine minimises the window itself after putting to sleep - the frame is black, this is not "not asleep": then we trust the sleep result
                (the engine reached rf_done/rf_sleep), we do not restore the window for the check."""
        if not self._verify_on():
            return
        try:
            # 06.12 15:52 an RF window: the engine minimises the window asynchronously - is_min is still False while the window is already off screen (the frame
            # is black, the crop is empty). We also count as minimised a window that has already gone off screen.
            x0, y0, w0, h0 = self.rect(h)
            gone = x0 <= -30000 or y0 <= -30000 or self.ctx.grab().crop(x0, y0, w0, h0) is None
            if not gone and not self.win.is_min(h):
                self.log.sleep(0.6)                          # minimising may have only just started
                x0, y0, w0, h0 = self.rect(h)
                gone = x0 <= -30000 or y0 <= -30000
            if gone or self.win.is_min(h):
                ok = getattr(self, "_settle_ok", None)
                self._verify(g, h, nick, "окно уложено в сон", bool(ok),
                             "окно свёрнуто после укладки, укладка: " + ("дошла до сна" if ok else "не подтвердила сон"))
                return
            x, y, w, hh = self.rect(h)
            scr = self.ctx.grab()
            if self._plug(g).sleep_is_dark:
                from . import l2m_diamonds as L2
                a = scr.crop(x, y, w, hh)
                ok = a is not None and L2.asleep(a)
                det = "экран тёмный" if ok else "экран не тёмный"
            else:
                gd = self.r.games[g]
                names = self._sleep_names(g, gd)
                n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
                ok = bool(n) or self.asleep_text(g, h)
                det = f"экран {n}" if n else ("текст сна" if ok else "спящий экран не узнан")
            self._verify(g, h, nick, "окно уложено в сон", ok, det)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("collector.outcome_check_window_sleep_was", e=e), level="warn")

    def _hooks_for(self, g):
        """Autonomo: window-run hooks - the game plugin (plugins/<game>/plugin.py). 07.12: the old _one is removed, the plugin
                is mandatory; [autonomo] in config.ini is no longer read. No plugin / broken - None (the window is skipped with an error)."""
        cache = self.__dict__.setdefault("_hooks_cache", {})
        if g in cache:
            return cache[g]
        hooks = None
        try:
            from autonomo.plugins import get
            hooks = get(g, log=self.log)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("collector.collector_plugin_did_not_load", g=g, e=e), level="error")
            hooks = None
        cache[g] = hooks
        return hooks

    def _one(self, g, h, nick):
        hooks = self._hooks_for(g)
        if hooks is None:
            self.log(T("collector.collector_no_game_plugin_plugins", v=TITLE.get(g, g), nick=nick, g=g),
                     level="error")
            self.stats.setdefault("notes", []).append(f"{TITLE.get(g, g)} {nick}: нет плагина игры")
            return
        from .routine import run_window
        return run_window(self, hooks, g, h, nick)

    # ---------- Offline farming: send windows offline yourself (buttons - from your screenshots) ----------
    # RF: menu ≡ -> "Offline" -> the "Exit the game?" window (time "Offline mode time 12:56:24") -> "Offline mode"
    # Vampir: the "Offline mode" button -> window ("Remaining 4 h. 54 min.") -> "Enable offline mode"
    # L2M: the energy-saving screen ("Remaining 9 h. 18 min.") -> "Play without a network connection" (+ confirmation)
    # NEVER press "Yes"/"Exit"/"Leave" - only these exact captions; while the skill is learning - every press needs your approval.
    # the offline words and steps are each game's own - in the plugin (off_open, off_go, off_dialog, off_confirm, off_need)

    def _left_from(self, lines):
        from .offline import OfflineWatch
        return OfflineWatch.parse_left(OfflineWatch, self.full_text(lines))

    def _k(self, h):
        pace = getattr(self.ctx, "pace", None)
        return pace.factor(h) if pace else 1.0

    # ---------- real offline reserve: read once a morning (RF and Vampir; for L2M it is read when putting into saving mode) ----------
    def read_left_all(self, accounts, save):
        """The morning cycle is finished: for each RF and Vampir window we read the offline reserve and save it (the app shows the real number
                instead of "≈8 h"). Vampir: the reserve on the saving screen (we do not wake it from sleep). RF: the reserve only in the "Exit the
                game?" window - open it with the cross, read, and close with "Cancel" (we confirm nothing). accounts: g -> [(nick, window)]."""
        self.mode, self.tracing, self.stats = "auto", False, {}
        got = 0
        for g in GAMES_ORDER:
            for nick, h in accounts.get(g, []):
                self.log.check_stop()
                left = None
                try:
                    left = self._plug(g).read_offline_left(self, h, nick)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(T("collector.offline_reserve_reading_failed", v=TITLE[g], nick=nick, e=e), level="warn")
                if left:
                    save(g, nick, left)
                    got += 1
                    self.log(T("collector.offline_farming_offline_reserve_h", v=TITLE[g], nick=nick, v2=left // 60, v3=left % 60))
                try:
                    self.r.park(g, h)
                except Exception:
                    pass
        return got

    def send_offline(self, g, h, nick, offline_set):
        """One window - to offline. True - the window closed (the game went farming without a window), offline is recorded with the exact time."""
        where = f"{TITLE[g]} офлайн"
        self.cur_h = h
        # we do NOT wake from sleep (as shown in the recordings): the offline buttons are right on the sleep screen.
        # But the window goes to the foreground (without waking): otherwise we read what lies over the game
        if not self.win.activate(h):
            self.log(T("collector.collector_the_window_did_not", v=TITLE[g], nick=nick), level="warn")
            return False
        self.log.sleep(0.4)
        x, y, w, hh = self.rect(h)
        plug = self._plug(g)
        lines = plug.offline_prepare(self, h, nick, where)      # screen with the offline button (RF: the question window after the cross)
        if lines is None:
            return False
        hit = [] if plug.off_by_cross else self.phrase(lines, plug.off_open, exact=True)
        if not plug.off_by_cross and not hit:
            self.trace(f"нет_{plug.off_open[0]}", lines)
            self.log(T("collector.collector_did_not_find_the", v=TITLE[g], nick=nick, v2=plug.off_open[0]), level="warn")
            return False
        if not plug.off_by_cross and not self.click(hit[0][1], hit[0][2], f"{TITLE[g]} {nick}: «{plug.off_open[0]}»", g, h, where,
                          plug.off_open[0], "offline"):
            self.back(g, h, 3)
            return False
        left, dlg = None, None
        for i in range(6):                                 # the offline window (and the time in it)
            if plug.off_by_cross and i == 0:
                dlg = lines                                # in RF the window is already open via the cross
            else:
                self.log.sleep(0.8)
                dlg = self.words(g, h)
            txt = self.full_text(dlg)
            if any(k in txt for k in plug.off_dialog):
                left = self._left_from(dlg) or left
                if left:
                    break
        if plug.off_left_on_screen and left is None:
            left = self._left_from(lines)                  # in L2M the time is on the saving screen itself
        # L2M: the button is the same one (already pressed) - afterwards only a possible confirmation
        go = None if plug.off_single_button else self.phrase(dlg or [], plug.off_go, exact=True)
        if go:
            go = sorted(go, key=lambda c: -c[2])[0]        # the button at the bottom of the window, not text in the description
            if not self.click(go[1], go[2], f"{TITLE[g]} {nick}: «{plug.off_go[0]}»"
                              + (f" (запас {left // 60} ч {left % 60} мин)" if left else ""), g, h, where,
                              plug.off_go[0], "offline"):
                self.back(g, h, 3)
                return False
        # confirmation (if the game asks): only "Confirm/OK", and only in the offline window
        for _ in range(int(4 * self._k(h)) + 2):
            self.log.sleep(1.0)
            if not self.win.exists(h):
                break
            l2 = self.words(g, h)
            t2 = self.full_text(l2)
            conf = self.phrase(l2, plug.off_confirm, exact=True)
            if conf and any(k in t2 for k in tuple(plug.off_dialog) + ("вне игры", "офлайн", "автономн")):
                c = sorted(conf, key=lambda c: -c[2])[0]  # the button at the bottom of the window
                self.click(c[1], c[2], f"{TITLE[g]} {nick}: «{plug.off_confirm[0]}» - подтверждаю уход в офлайн",
                           g, h, where, "подтвердить офлайн", "offline")
        t0 = time.time()
        while time.time() - t0 < 40 and self.win.exists(h):
            self.log.sleep(1.0)
        if self.win.exists(h):
            shot = self.log.shot(self.ctx.grab(), f"offline_not_closed_{g}")
            self.log(T("collector.collector_the_window_did_not", v=TITLE[g], nick=nick), level="warn", shot=shot)
            return False
        offline_set(g, nick, left)
        self.log(T("collector.went_offline", game=TITLE[g], nick=nick, span=T("collector.went_offline_span", h=left // 60, m=left % 60) if left else ''))
        return True

    # steps without which the window will not go offline (Vampir's confirmation - not always): on schedule at night
    # nobody to answer - if even one is not learned (2 of your "yes"), we do not touch the window at all rather than leave it halfway
    def offline_unlearned(self, g):
        m = self.mem()
        return [lb for lb in self._plug(g).off_need if not self.learned(m.get(f"{g}|{TITLE[g]} офлайн|{lb}"))]

    def send_offline_all(self, offline_set, accounts, only=None, pick=None, unattended=False):
        """All open windows - to offline in turn (RF, Vampir, L2M in queue order). accounts: g -> [(nick, window)]."""
        lv = self.level()
        self.mode = "auto" if lv == "auto" or unattended else "learn"   # on schedule - without questions
        self.tracing = lv != "auto"
        self.stats = {}
        done, fail, notopen, unlearned = [], [], [], []
        if pick:                                          # selected accounts (the button in a row / a schedule rule)
            want = {(g, n) for g, n in pick}
            have = {(g, n) for g in accounts for n, _ in accounts[g]}
            notopen = [f"{TITLE.get(g, g)} {n}" for g, n in pick if (g, n) not in have]
            accounts = {g: [(n, h) for n, h in accounts.get(g, []) if (g, n) in want] for g in accounts}
        if not any(accounts.get(g) for g in GAMES_ORDER) and not notopen:
            self.log(T("collector.offline_farming_there_are_no"))
            self.offline_last = {"at": time.strftime("%H:%M"), "text": "открытых окон не было"}
            self.notify(T("collector.offline_farming_no_open_windows"))
            return 0, 0, "открытых окон нет"
        self.log(T("collector.offline_farming_sending_windows_to"))
        if only:                                          # check on one window (tray), with a film
            og, onick = only
            accounts = {og: [(n, h) for n, h in accounts.get(og, []) if onick in (n, self.r.acc_name(og, h))]}
            if not accounts[og]:
                self.notify(T("collector.offline_window_was_not_found", onick=onick))
                return 0, 0, f"окно {onick} не найдено"
        for g in GAMES_ORDER:
            for nick, h in accounts.get(g, []):
                self.log.check_stop()
                lg = self.level(g)                       # the trust level of this very game (not the general one)
                if lg == "off" and not only:
                    self.log(T("collector.collector_the_game_is_off", v=TITLE[g], nick=nick))
                    continue
                self.mode = "auto" if unattended or lg == "auto" else "learn"
                self.tracing = self.mode == "learn"
                if self.mode == "auto" and self.offline_unlearned(g):
                    miss = self.offline_unlearned(g)
                    self.log(T("collector.collector_offline_is_not_learned", v=TITLE[g], nick=nick, v2=', '.join(miss)))
                    unlearned.append(f"{TITLE[g]} {nick}")
                    continue
                film = None
                if only:
                    from .film import Film
                    film = Film(self.ctx, self.log, os.path.dirname(self.mem_path), lambda h=h: self.rect(h), nick).start()
                self.film = film
                try:
                    (done if self.send_offline(g, h, nick, offline_set) else fail).append(f"{TITLE[g]} {nick}")
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    fail.append(f"{TITLE[g]} {nick}")
                    self.log(T("collector.collector_offline_error", v=TITLE[g], nick=nick, e=e), level="error")
                finally:
                    self.film = None
                    if film:
                        film.stop()
        alln = len(done) + len(fail) + len(notopen) + len(unlearned)
        text = (f"💤 Офлайн-кач · {len(done)}/{alln}" + (" (по расписанию)" if unattended else "")
                + self._offline_groups(done, fail)
                + ("\n🚪 окно не открыто: " + ", ".join(notopen) if notopen else "")
                + ("\n🎓 не выучено (сначала отправьте вручную и подтвердите 2 раза): " + ", ".join(unlearned)
                   if unlearned else ""))
        self.notify(text)
        self.offline_last = {"at": time.strftime("%H:%M"),
                             "text": f"ушли {len(done)} из {alln}" + (" (расписание)" if unattended else "")}
        return len(done), alln, text.replace("\n", "; ")

    def _offline_groups(self, done, fail):
        """Owner 09.12: "RF - Brinisbar✅, Hanniba✅" per game, a failed window is ❌ (names come as "<TITLE> <nick>")."""
        marks = [(x, "✅") for x in done] + [(x, "❌") for x in fail]
        out = []
        for g in GAMES_ORDER:
            pre = TITLE[g] + " "
            items = [f"{x[len(pre):]}{m}" for x, m in marks if x.startswith(pre)]
            if items:
                out.append(f"{TITLE[g]} - " + ", ".join(items))
        return ("\n\n" + "\n\n".join(out)) if out else ""

    def run(self, only=None, picks=None, force=False):
        """only = (game, skill, nick) - check one skill on one window (tray "Check a skill on one window").
                picks = [(game, nick), ...] - run the selected windows from the app, in "Queue" order; a window already run in this
                game day is skipped unless force ("Anyway" in the app)."""
        t0 = time.time()
        try:
            if self._steps():
                self._steps().reset()                # a new step-journal folder for each run
        except Exception:
            pass
        try:
            from .sampler import RunSampler
            self.sampler = RunSampler()
            self.sampler.start()
        except Exception:
            self.sampler = None
        self.log.tm = {}
        self.stats = {}
        self.dropped = []                            # windows that crashed during the run: [(game, nick)] - the check will bring them up
        self.only = only
        pick_set = {(g_, n_) for g_, n_ in picks} if picks else None
        skipped = []
        self.load_scenarios()
        lvls = self.game_levels()
        if all(v == "off" for v in lvls.values()):
            self.log(T("collector.reward_collector_no_skills_to"))
            return 0, 0, "выключен в приложении"
        self.game_lv = lvls
        self.mode = "learn" if any(v not in ("off", "auto") for v in lvls.values()) else "auto"
        self.load_skills()
        self.tracing = self.mode == "learn"          # while learning - a detailed trace of every step (snapshot + text)
        self.log(T("collector.start", mode=T("collector.mode_auto") if self.mode == 'auto' else T("collector.mode_learning"), target=T("collector.start_target", what=T("collector.target_morning") if only[1] == 'morning' else T("collector.target_skill", skill=only[1]), nick=only[2]) if only else ''))
        if self.mode == "learn":
            self.notify(T("collector.reward_collector_learning_mode_questions"))
        for g in self.scen_order():
            if not any(self.on(g, sk["id"]) for sk in SKILLS if sk["game"] == g and not sk.get("system")):
                self.log(T("collector.collector_all_skills_are_off", v=TITLE[g]))
                continue
            lg = lvls.get(g, "suggest")
            if lg == "off":
                self.log(T("collector.collector_is_off_in_the", v=TITLE[g]))
                continue
            self.mode = "auto" if lg == "auto" else "learn"          # each game has its own mode
            self.tracing = self.mode == "learn"
            ws = list(self.r.raw_clients(g))
            if self._plug(g).ordered_by_nick:
                ws.sort(key=lambda h: self.r.order_key(g, self.r.win_nick(g, h)))
            for h in ws:
                self.log.check_stop()
                if only and (g != only[0] or nick_key(self.r.acc_name(g, h)) != nick_key(only[2])):
                    continue
                if pick_set is not None:
                    nm = self.r.acc_name(g, h)
                    hit = next((p_ for p_ in pick_set if p_[0] == g and nick_key(p_[1]) == nick_key(nm)), None)
                    if hit is None:
                        continue
                    pick_set.discard(hit)
                    when = None if force else self.day_done(g, nm)
                    if when:
                        self.log(T("collector.collector_already_run_in_this", v=TITLE[g], nm=nm, when=when))
                        skipped.append(f"{nm} (уже был в {when})")
                        continue
                film = None
                if only:                                  # skill check: a run film for analysis
                    from .film import Film
                    film = Film(self.ctx, self.log, os.path.dirname(self.mem_path), lambda h=h: self.rect(h),
                                only[2]).start()
                self.film = film
                try:
                    self.one(g, h, self.r.acc_name(g, h))
                finally:
                    self.film = None
                    if film:
                        film.stop()
        self.only = None
        if pick_set:                                         # selected but the window is absent (closed / the nick did not match)
            for g_, n_ in sorted(pick_set):
                self.log(T("collector.collector_the_window_was_not", v=TITLE.get(g_, g_), n=n_), level="warn")
                skipped.append(f"{n_} (окно не открыто)")
        if skipped:
            self.stats.setdefault("notes", []).append("⏭ пропущено: " + ", ".join(skipped))
        secs = int(time.time() - t0)
        try:                                                 # where the run time went (for speed-up)
            tm = self.log.tm
            parts = [f"{k} {v[0]:.0f} с ({v[1]})" for k, v in sorted(tm.items(), key=lambda kv: -kv[1][0])]
            other = max(0.0, (time.time() - t0) - sum(v[0] for v in tm.values()))
            self.log(T("collector.run_timing", secs=secs, parts='; '.join(parts), other=other))
            rep = self.sampler.stop() if getattr(self, 'sampler', None) else None
            if rep:
                self.log(T("collector.profile_lines", rep=rep[0]))
                self.log(T("collector.profile_functions", rep=rep[1]))
        except Exception:
            pass
        try:                                                 # comparison with previous runs: did it get worse after an edit?
            from . import runwatch
            accounts = sum(s_["all"] for g_, s_ in self.stats.items() if g_ in GAMES_ORDER)
            warns = 0                                        # warnings are counted by the journal; here - only "did not react"
            kind = "picks" if picks else ("only" if only else "full")
            notes_w = runwatch.record(os.path.join(os.path.dirname(self.mem_path), "run_history.json"),
                                      {"secs": secs, "accounts": accounts, "noreact": self.stats.get("noreact", 0),
                                       "warns": warns}, kind)
            for n_ in notes_w:
                self.log(T("collector.collector_comparison_with_past_runs", n=n_), level="warn")
                self.stats.setdefault("notes", []).append("📉 " + n_)
        except Exception:
            pass
        lines = []
        for g in GAMES_ORDER:
            s = self.stats.get(g)
            if s:
                lines.append(f"{'✅' if s['ok'] == s['all'] else '❌'} {TITLE[g]} {s['ok']}/{s['all']}" + self.skills_line(g, s["all"]))
        paid = [re.sub(r"\s*\(цена не прочитана\)", "", x) for x in self.stats.get("paid", [])
                if "алхимия (предметы исчезнут)" not in x]      # alchemy - in its own block below
        alch = self.stats.get("alch", {})
        alch_lines = []
        for nk, d in alch.items():
            sl = d.get("slots") or []
            spins = []
            for i, w in enumerate(d["won"]):
                w = w or "название не прочитано"
                m_ = re.search(r"([\U0001F7E0-\U0001F7EB\u2B1B\u2B1C]+)\s*$", w)       # the rarity square goes after the slot
                emo = m_.group(1) if m_ else ""
                name = w[:m_.start()].rstrip() if m_ else w
                slot = sl[i] if i < len(sl) and sl[i] else "?"
                spins.append(f"слот [{slot}]{emo} - {name}")
            alch_lines.append(f"⚗️ {nk}: трай [{d['tries']}], " + " | ".join(spins))
        notes = self.stats.get("notes", [])
        ansc = self.stats.get("answers", {})
        if ansc:
            notes = [", ".join(f"{self.ANS_TEXT.get(k, k)} {v}" for k, v in ansc.items()) + " - ваши ответы"] + notes
        try:                                                  # diamonds that did not go out (the app was silent) - resend before the report
            sent_, left_ = self.r.flush_pending_diamonds()
            if left_:
                self.stats.setdefault("notes", []).append(f"алмазы: {left_} окон не отправлено - приложение не отвечает")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        sus_block = ""
        try:                                                  # layer 3: what needs attention (by the step journal and the checks)
            from . import steplog as _sl
            sus, sus_path = _sl.summarize(self._steps()) if self._verify_on() else ([], None)
            sus_block = ("\n\n🔎 Требует внимания:\n• " + "\n• ".join(sus)) if sus else ""
            if sus_path:
                self.log(T("collector.collector_run_outcome_suspicious_list", v=len(sus), sus_path=sus_path))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        dia_block = ""
        try:                                                  # 10.12: diamonds read after each window - a block per server, like in the digest
            dl = self.r.diamond_report(self.stats.get("dia_lines", [])) if self.stats.get("dia_lines") else []
            dia_block = ("\n\n💎 Алмазы\n" + "\n".join(dl)) if dl else ""
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"сборщик: блок алмазов не собран ({e!r})", level="warn")
        text = (f"🎁 Сбор наград · {secs // 60} мин {secs % 60:02d} с\n\n" + "\n".join(lines)
                + ("\n\n" + "\n".join(alch_lines) if alch_lines else "")
                + dia_block + ("\n\n⚠️ " + "\n⚠️ ".join(notes) if notes else "") + sus_block)
        if picks and getattr(self, "unattended", False) and not lines and not paid and not ansc:
            self.log(T("collector.collector_nothing_was_run_not"))      # without spam from the smart queue
        else:
            self.notify(text)
        self.log(T("collector.reward_collector_finished_in_s", secs=secs))
        try:
            if self._steps():
                self._steps().stop()
        except Exception:
            pass
        if getattr(self, "crew", None):
            self.crew.after_run(t0)                          # log analyst: the run report
        ok = sum(s["ok"] for g, s in self.stats.items() if g in GAMES_ORDER)
        tot = sum(s["all"] for g, s in self.stats.items() if g in GAMES_ORDER)
        return ok, tot, text.replace("\n", "; ")
