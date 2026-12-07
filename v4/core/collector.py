"""Сборщик наград: раз в день проходит окна RF, Vampir и Lineage2M и забирает награды так, как это делаете вы
(видео «Прогон для сборщика 3 игры»): события, почта, достижения, сезонный пропуск; плюс разрешённые вами
платные действия (покупки за золото/адены, пожертвование клану, рынок, аукцион).

Как устроен:
  * окна - по одному: разбудить -> открыть меню -> зайти в раздел -> забирать, пока есть что -> назад -> ...
    -> уложить окно спать (обычным путём агента) -> следующее окно;
  * кнопки ищутся по ТЕКСТУ (OCR Windows, по словам) и по красным точкам-уведомлениям;
  * безопасность: никогда не жмёт кнопки со словами из BLOCK (удалить, выход, премиум, реальные деньги...);
    в окне-вопросе жмёт «Подтвердить/OK» только если вопрос из известных безопасных, иначе «Отмена»;
    покупки - только в своих сценариях и только если цена в игровой валюте не меньше порога
    (цены за алмазы/реальные деньги маленькие - такие покупки отменяются).
Каждое нажатие пишется в журнал прогона; непонятный экран - снимок и переход к следующему разделу.
"""
from .collector_common import (ALCH, ALCH_PLUS6_AS_JEWEL, ALCH_RESET_LEFTOVER, ALCH_TARGETS, BLOCK, CANCEL, CLAIM, CONFIRM, DOT_BOX, EXIT_BTN, EXIT_Q, EXTRA_LABELS, GAMES_ORDER, ICON_DY, JEWEL_RX, L2M_BAG, L2M_EXIT, L2M_SHOP_ICON, L2M_SHOP_SUBS, MENU_BTN, MENU_REGION, MENU_WORDS, NOT_GEAR_RX, NickMap, OCR_SCALE, PAID, RB, RF_BOARD, RF_EVENT_CLOSE, RF_EVENT_DOT, RF_EVENT_ICON, SAFE_QUESTIONS, SKILLS, SectionStop, Stopped, TAP_CLOSE, TITLE, TUNING, VB, VISIT, WEAPON_RX, WORLD, _n, _num, ctypes, is_sleep_text, json, merge_rows, nick_key, np, os, re, reddots, time)  # noqa: F401  имена остаются доступными как collector.X
from .errors import ClientDropped
from .col_rf import RFMixin, rf_auc_dots, rf_auc_active  # noqa: F401
from .col_vampir import VampirMixin
from .col_l2m import L2MMixin


class Collector(RFMixin, VampirMixin, L2MMixin):
    ASK_TIMEOUT = 15 * 60          # сколько ждать вашего ответа в приложении на один вопрос

    def __init__(self, runner, log, notify, allow, api=None, base="."):
        self.r, self.log, self.notify = runner, log, notify
        self.ctx, self.win = runner.ctx, runner.win
        self.allow = allow          # {"chests", "dismantle", "buy", "market"} - что вы разрешили
        self.api = api
        self.enabled = {}            # {"rf.mail": True, ...} - галочки из приложения
        self.mem_path = os.path.join(base, "collector_memory.json")
        self.mode = "learn"
        self.stats = {}
        self.crew = None             # помощники команды (core/crew.py): кладовщик, сверщик времени, разборщик логов

    # ---------- навыки ----------
    def load_skills(self):
        """Галочки из приложения; заодно сообщаем приложению список навыков (новые появятся там сами)."""
        if not self.api:
            return
        self.api._req("POST", "/api/agent/collector/catalog", {"skills": [
            {k: v for k, v in sk.items() if k != "label"} for sk in SKILLS]})
        r = self.api._req("GET", "/api/agent/collector/skills")
        if isinstance(r, dict):
            self.enabled = r

    def load_scenarios(self):
        """Конструктор сценариев (приложение → «Сценарии»): выключенные игры и навыки для режимов morning / collect."""
        if not self.api:
            return
        r = self.api._req("GET", "/api/agent/scenarios")
        if isinstance(r, dict):
            self.scen = r

    def scen_mode(self):
        """Какой набор действует: запуск по расписанию (без вас, утро и умная очередь) - morning, ручной сбор - collect."""
        return "morning" if getattr(self, "unattended", False) else "collect"

    def scen_order(self):
        """Порядок игр в сборе: из конструктора сценариев для текущего режима, иначе RF, Vampir, Lineage2M."""
        cfg = (getattr(self, "scen", None) or {}).get(self.scen_mode()) or {}
        o = [g for g in (cfg.get("game_order") or []) if g in GAMES_ORDER]
        return o + [g for g in GAMES_ORDER if g not in o]

    def scen_off(self, g, skill):
        """Выключено в конструкторе для текущего режима: игра целиком или конкретный навык."""
        if getattr(self, "only", None):
            return False                          # проверка навыка / утренний прогон одного окна из трея - вы выбрали сами
        cfg = (getattr(self, "scen", None) or {}).get(self.scen_mode()) or {}
        return g in (cfg.get("games_off") or []) or f"{g}.{skill}" in (cfg.get("skills_off") or [])

    def on(self, g, skill):
        """Навык включён: галочка в приложении; по умолчанию - всё, что не требует записи."""
        sk = next((x for x in SKILLS if x["game"] == g and x["id"] == skill), None)
        if sk is None:
            return False
        only = getattr(self, "only", None)
        if only and only[1] != "morning":          # проверка одного навыка: только он (даже если галочка снята)
            return (g, skill) == only[:2] and sk["status"] != "record"
        # only[1] == "morning": утренний прогон одного окна - ВСЕ навыки, как в обычном сборе (по галочкам в приложении)
        if sk["status"] == "record":
            return False
        if self.scen_off(g, skill):
            return False
        m = self.skill_mode(g, skill)
        return m == "auto" if getattr(self, "unattended", False) else m != "off"      # по расписанию - только «Сам»

    def skill_mode(self, g, skill):
        """off - выключен, learn - учится (спрашивает), auto - делает сам. Режим задаётся в приложении на каждый навык."""
        v = getattr(self, "enabled", {}).get(f"{g}.{skill}")
        if v in ("off", "learn", "auto"):
            return v
        if v is False:                       # старый формат (галочка)
            return "off"
        return "learn"

    def auto_games(self):
        """Игры, у которых есть хотя бы один навык в режиме «Сам» (только они собираются без вас)."""
        return {g for g in GAMES_ORDER if any(
            self.skill_mode(sk["game"], sk["id"]) == "auto" for sk in SKILLS
            if sk["game"] == g and sk["status"] != "record" and not sk.get("system"))}

    def day_start_ts(self):
        """Начало текущих игровых суток (с обновления игры, как у магазина)."""
        return self._shop_reset_ts()

    def has_auto(self):
        """Есть ли навыки в режиме «Сам» (только они идут по расписанию без вас)."""
        return any(self.skill_mode(sk["game"], sk["id"]) == "auto" for sk in SKILLS
                   if sk["status"] != "record" and not sk.get("system"))

    def label_skill(self, g, label):
        if (g, label) in EXTRA_LABELS:
            return EXTRA_LABELS[(g, label)]
        ids = [x["id"] for x in SKILLS if x["game"] == g and x["label"] == label]
        return ids[0] if ids else None

    def label_on(self, g, label):
        if label == "аукцион" and g == "rf":
            return self.on(g, "auction_pay") or self.on(g, "auction_relist")
        sk = self.label_skill(g, label)
        return bool(sk) and self.on(g, sk)

    # ---------- обучение: каждое нажатие - на ваше одобрение, пока не выучено ----------
    def level(self, g=None):
        """Уход в офлайн-кач: режим навыка «offline» этой игры (off/learn/auto). Без игры - «learn»."""
        return self.skill_mode(g, "offline") if g else "learn"

    def game_levels(self):
        """{игра: off/learn/auto} по режимам включённых навыков: нет включённых - off; все «Сам» - auto; иначе learn."""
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
        elif ans == "wrong":                # не та кнопка: агент промахнулся - обучение этого действия заново
            e["yes"] = 0                    # (не запрет навсегда: само действие нужное, неверным было место;
            e["wrong"] = e.get("wrong", 0) + 1   # запрет навсегда - «✗ Лишнее»)
        elif ans in ("empty", "early", "skip"):
            # «нечего забирать» / «рано» / старое «пропустить» - НЕ ошибка: обучение не ломаем, только считаем
            e[ans] = e.get(ans, 0) + 1
        else:
            e["no"] += 1
        with open(self.mem_path, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    @staticmethod
    def learned(e):
        """Выучено «жать»: 2 ваших «да» и ни одного «нет»/«никогда»."""
        return bool(e) and e.get("yes", 0) >= 2 and not e.get("no") and not e.get("never")

    def key(self, g, h, where, label, x, y):
        wx, wy, w, hh = self.rect(h)
        if label:
            return f"{g}|{where}|{label}"
        return f"{g}|{where}|точка@{int((x - wx) / w * 20)},{int((y - wy) / hh * 20)}"   # красная точка - по месту

    def gate(self, g, h, x, y, why, key, kind):
        """Можно ли нажать. Выучено - да; «никогда» - нет; режим «сам» - только выученное и бесплатное «получить»;
        режим обучения - вопрос в приложении со снимком и отметкой, ждём ответа."""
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
                return True                 # 30.11: зайти в включённый раздел меню - просмотр (Vampir «рынок» с красной точкой)
            if kind == "nav" and key in ("l2m|меню|расписание", "l2m|расписание|начать") and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 05.12: запуск расписания L2M - основная работа агента (то же делает сценарий запуска), не трата
            if kind == "nav" and g == "rf" and key.startswith("rf|RF «событие»|") and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 30.11: открыть пункт списка событий - просмотр (запись 19:47), награды - отдельное «получить»
            if kind == "nav" and "|вкладка|" in key and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 30.11: переключить вкладку - только просмотр (аукцион RF «Оплата» стояла «не выучено»)
            if kind == "nav" and ((g == "vampir" and key.startswith("vampir|сумка|")) or (g == "rf" and key.startswith("rf|инвентарь|"))) and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 30.11: открыть сумку/окно массового действия - только просмотр, ничего не тратит
            if kind == "paid" and key.startswith(f"{g}|алхимия|ингредиент ") and not (e and (e.get("no") or e.get("wrong"))):
                # 30.11 (ваше решение «сам»): предмет уже прошёл правила алхимии (синий, нужная заточка, не бижутерия сверх
                # меры, не замок) - название отдельно не спрашиваем; ваши «нет» и «неверно» по предмету остаются в силе
                self.log(f"сборщик: «{why}» - предмет подходит по правилам алхимии, в режиме «сам» кладу")
                return True
            self.log(f"сборщик: «{why}» ещё не выучено - в режиме «сам» пропускаю")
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
            self.log(f"сборщик: не смог задать вопрос в приложении - «{why}» не нажимаю", level="warn")
            return False
        self.log(f"сборщик: жду вашего ответа в приложении - «{why}»")
        t0, pinged = time.time(), False
        while time.time() - t0 < self.ASK_TIMEOUT:
            self.log.sleep(3)                    # check_stop внутри: Стоп работает и во время ожидания
            if not pinged and time.time() - t0 > 30:  # вопрос висит - напомнить в Telegram, иначе похоже на зависание
                pinged = True
                try:
                    self.notify(f"❓ Сборщик ждёт ответа в приложении (ПК → Пульт): «{why}»")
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
                self.log(f"сборщик: ваш ответ на «{why}» - {ans}" + (f" («{note}»)" if note else ""))
                return self._answer(g, h, x, y, why, key, kind, ans, note, img)
        self.log(f"сборщик: ответа нет {self.ASK_TIMEOUT // 60} мин - «{why}» пропускаю", level="warn")
        self.stats.setdefault("notes", []).append(f"без ответа: {why}")
        return False

    ANS_TEXT = {"click": "✓ нажать", "empty": "💤 нечего забирать", "early": "⏳ рано", "wrong": "🎯 не та кнопка",
                "never": "✗ лишнее", "stop": "⏹ закончить", "skip": "пропустить"}

    def _answer(self, g, h, x, y, why, key, kind, ans, note, img):
        """Что делать с ответом. Причина - в журнал, сводку и (для «не та кнопка») в список ошибок на разбор."""
        st = self.stats.setdefault("answers", {})
        st[ans] = st.get(ans, 0) + 1
        tail = f" - «{note}»" if note else ""
        if ans == "wrong":
            # ошибка агента: снимок с кругом + вопрос + комментарий -> training/mistakes (разбираем и чиним навык)
            try:
                d = os.path.join(os.path.dirname(self.mem_path), "training", "mistakes")
                os.makedirs(d, exist_ok=True)
                name = time.strftime("%Y%m%d_%H%M%S") + "_" + re.sub(r"[^\w]+", "_", key)[:60]
                img.save(os.path.join(d, name + ".png"))
                with open(os.path.join(d, "mistakes.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "game": g, "key": key, "why": why,
                                        "note": note, "image": name + ".png"}, ensure_ascii=False) + "\n")
            except Exception as e:
                self.log(f"сборщик: снимок ошибки не сохранил ({e!r})", level="warn")
            self.log(f"сборщик: ошибка агента - не та кнопка: «{why}»{tail} (снимок в training/mistakes)", level="warn")
            self.stats.setdefault("notes", []).append(f"🎯 не та кнопка: {why}{tail}")
            return False
        if ans == "early":
            n = self._early.get(key, 0) if hasattr(self, "_early") else 0
            self._early = getattr(self, "_early", {})
            if n < 2:                              # подождать и спросить ещё раз по свежему экрану
                self._early[key] = n + 1
                pace = getattr(self.ctx, "pace", None)
                if pace and h:
                    pace.stable(self.rect(h), h)
                self.log.sleep(2.0)
                self.log(f"сборщик: «{why}» - рано, жду и спрашиваю снова")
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

    # ---------- экран ----------
    def rect(self, h):
        return self.win.rect(h)

    def _ocr(self, ocr, pil, scale):
        """Распознавание текста в фоне: под нагрузкой ПК оно идёт десятки секунд, а «Стоп» должен срабатывать сразу -
        ждём результат короткими паузами (в них проверяется Стоп)."""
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
            self.log(f"сборщик: чтение текста на экране заняло {secs:.0f} с - ПК перегружен, всё идёт медленнее",
                     level="warn")
        if "e" in box:
            raise box["e"]
        return box.get("r") or []

    def words(self, g, h, region=None, scale=None, fast=False):
        """[(фраза-строка, [слова с экранными координатами])] - текст окна.
        region = (x0, y0, x1, y1) в долях окна - читать только эту часть (быстрее в разы)."""
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return []
        x, y, w, hh = self.rect(h)
        pace = getattr(self.ctx, "pace", None)
        if pace and not fast and not pace.fresh(h):   # fast - подсказки живут <1 с (алхимия 29.11)
            with self.log.phase("ожидание покоя перед чтением"):
                pace.stable((x, y, w, hh), h)        # не читаем экран посреди перехода
        if region:
            x, y, w, hh = (x + int(w * region[0]), y + int(hh * region[1]),
                           int(w * (region[2] - region[0])), int(hh * (region[3] - region[1])))
        shot_ = self.ctx.grab()
        self._last_grab = shot_                       # тот же кадр нужен для цвета букв подсказки (_tip_rank)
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

    # 05.12: голое «перегруз» ловило «перегрузка процессора» из чужого окна (чат поверх игры) - ложное «сумка переполнена»
    BAG_FULL_RX = re.compile(r"сумка (пере)?полн|сумка заполнен|инвентарь (пере)?полн|инвентарь заполнен|"
                             r"освободите место|нехватк\w* места|(сумка|инвентарь|вес) \w*перегруж|перегружен\w* (сумка|инвентарь)")

    def _bag_check(self, g, lines):
        """Игра сказала «сумка переполнена» (29.11 L2M Hanniba): в этом окне больше ничего не забираем - нажатия
        «получить» впустую; в сводку - чтобы вы освободили место."""
        if getattr(self, "_bag_full", False) or not lines:
            return
        mt = self.BAG_FULL_RX.search(self.full_text(lines))
        if mt:
            self._bag_full = True
            nick = getattr(self, "_nick", "")
            ft = self.full_text(lines)
            ctx = ft[max(0, mt.start() - 30):mt.end() + 30].replace("\n", " ")
            self.log(f"сборщик: {TITLE.get(g, g)} {nick} - сумка переполнена: награды в этом окне больше не забираю "
                     f"(по тексту «{ctx}»)",
                     level="warn")
            self.stats.setdefault("notes", []).append(
                f"🎒 {TITLE.get(g, g)} {nick}: сумка переполнена - часть наград не забрана, освободите место")

    @staticmethod
    def phrase(lines, words, exact=False, region=None):
        """Где на экране фраза: [(текст строки, cx, cy)] - по словам строки (подписи меню в одной строке не путаются)."""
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
                # распознавание рвёт слово пробелом («почт а», «ком поненты»): склеиваем соседние слова без пробела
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
        """Подробный след прогона: снимок экрана + распознанный текст (shots/ctrace_*). Чистится вместе со снимками."""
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
            if lossless:                                # разбор: мелкие красные точки в JPG пропадают
                img.save(os.path.join(base, name + ".png"))
            else:
                img.save(os.path.join(base, name + ".jpg"), quality=70)
            if lines is not None:
                with open(os.path.join(base, name + ".json"), "w", encoding="utf-8") as f:
                    json.dump([[t, [[w["t"], int(w["x"]), int(w["y"]), int(w["w"]), int(w["h"])] for w in ws]]
                               for t, ws in lines], f, ensure_ascii=False)
        except Exception as e:
            self.log(f"сборщик: след не записан ({e!r})", level="warn")

    def _steps(self):
        try:
            from . import steplog
            return steplog.get()
        except Exception:
            return None

    def _step_begin(self, h):
        """Кадр окна ДО нажатия (для журнала шагов). Никогда не мешает нажатию."""
        try:
            sl = self._steps()
            if sl and sl.enabled and h:
                from . import steplog
                steplog.quiet(True)                  # этот шаг пишем сами (с реакцией), низкоуровневый дубль гасим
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
            try:                                     # ключ одобрения - для сверки v3/v4 (при переносе в плагины не должен меняться)
                key_ = self.key(g, h, where, label, x, y) if (g and h and kind != "safe") else None
            except Exception:
                key_ = None
            sl.step({"game": g, "nick": getattr(self, "_nick", None), "where": where, "label": label, "kind": kind,
                     "why": why, "x": int(x), "y": int(y), "react": react, "double": double, "key": key_}, before, after)
        except Exception:
            pass

    def click(self, x, y, why, g=None, h=None, where="", label="", kind="safe"):
        """kind: safe (закрыть/отмена - без вопроса), nav, claim, dot, confirm, paid - через gate."""
        if kind in ("claim", "dot") and getattr(self, "_bag_full", False):
            self.log(f"сборщик: сумка переполнена - «{why}» не нажимаю")
            return False
        if kind != "safe" and g is not None:
            if not self.gate(g, h, x, y, why, self.key(g, h, where, label, x, y), kind):
                return False
        self.log(f"сборщик: {why}")
        if g is not None and getattr(self, "tracing", False):
            # текст «до» - тот, по которому решили нажать (только что прочитан); новое распознавание не нужно
            self.trace(f"до_{why}", getattr(self, "_last_lines", None))
        h = h or getattr(self, "cur_h", None)
        sb = self._step_begin(h)
        btn_case = self._btn_case_prepare(g, h, x, y, label, kind)   # снимок кнопки ДО нажатия
        film = getattr(self, "film", None)
        if film:
            film.mark(x, y, why)
        pace = getattr(self.ctx, "pace", None)
        if not (h and pace):
            self.ctx.inp.click(int(x), int(y), hover=True, after=0.08, quick_hover=True)
            self.log.sleep(0.9)
            self._step_end(h, sb, g, why, where, label, kind, x, y, None)
            return True
        # нажал -> убедился: ждём реакцию игры (дольше, если тормозит). Сами НЕ повторяем: многие кнопки -
        # переключатели (≡ открывает и закрывает меню), и запоздавшее первое нажатие + повтор = снова закрыто.
        # Нужно ли нажать ещё раз, решает следующий шаг по свежему (спокойному) снимку экрана.
        # переходы (меню, раздел): нужный экран дальше ждёт сам вызывающий - здесь только короткая проверка
        quick = (kind == "nav" and "меню" not in why) or "смотрю название предмета" in why \
            or "эйнхасад" in why.lower() or "убираю подсказку" in why     # 06.12 (ваше решение): окно «энергия Эйнхасад переполнена» - реакция не определяется, ложные «не отреагировала» не пишем
        # «смотрю название»: подсказка гаснет быстрее секунды, детектор реакции её не ловит -
        # 01.12 хроническое ложное «не отреагировала» (5 из 8 прогонов) и лишние 1.7 с на каждую клетку
        with self.log.phase("проверка нажатия (ждём реакцию)"):
            ok = pace.click(h, self.rect(h), lambda: self.ctx.inp.click(int(x), int(y), hover=True, after=0.08, quick_hover=True),
                            retries=0, why=why, quick=quick, pos=(x, y))
        self._last_react = ok
        self._step_end(h, sb, g, why, where, label, kind, x, y, True if ok else (None if quick else False))   # быстрые - реакцию не ждали
        if ok and btn_case:
            self._btn_case_save(btn_case)
        if not ok and not quick:
            miss = getattr(getattr(self.ctx, "pace", None), "last_miss", None)
            self.log(f"сборщик: «{why}» - игра не отреагировала" + (f" (кадр изменился на {miss['diff']} при пороге "
                     f"{miss['thr']}, фон {miss['base']}, ждали {miss['wait']} с)" if miss else ""), level="warn")
            self.stats.setdefault("noreact", 0)
            self.stats["noreact"] += 1
            self._trace_noreact(why)
        return True

    def _trace_noreact(self, why):
        """«Не отреагировала» - сохраняем экран и распознанный текст (не чаще раза в 6 ч на нажатие, не больше 12 в сутки):
        копится набор настоящих случаев для разбора ложных срабатываний и для репетиций - вам их высматривать не нужно."""
        try:
            seen = self.__dict__.setdefault("_noreact_seen", {})
            now = time.time()
            day = [t for t in seen.values() if now - t < 86400]
            if now - seen.get(why, 0) < 6 * 3600 or len(day) >= 12:
                return
            seen[why] = now
            self.trace(f"нет_реакции_{why}", getattr(self, "_last_lines", None), lossless=True)
        except (OSError, AttributeError, TypeError, ValueError) as e:   # снимок необязателен; сбор из-за него не ломаем
            self.log(f"сборщик: снимок «нет реакции» не записан ({e!r})", level="warn")

    def nap(self, sec):
        """Пауза СРАЗУ после нажатия, когда игра уже ответила (pace проверил смену картинки и покой): берём 60%, не меньше
        0.4 с. В циклах ожидания (анимации, поиск кнопки) не используется - там нужно полное время."""
        if sec >= 0.8 and getattr(self, "_last_react", False) and getattr(self.ctx, "pace", None):
            sec = max(TUNING["nap_min"], sec * TUNING["nap_factor"])
        self.log.sleep(sec)

    def esc(self):
        """Esc не нажимаем нигде: в ваших записях его нет, а в мире он открывает «выйти из игры?».
        Окна закрываются кнопками («Отмена», крестик, стрелка выхода)."""
        self.log("сборщик: Esc не нажимаю (в ваших записях его нет) - закрываю кнопками")

    # ---------- окна-вопросы и «коснитесь, чтобы закрыть» ----------
    @staticmethod
    def _is_button(text):
        """Строка - подпись кнопки (все слова из «Отмена/Подтвердить…»), а не слово внутри фразы: «Нет смертей» - не кнопка «Нет»."""
        ws = [w.strip(".,!?:;«»()") for w in str(text).lower().split()]
        return bool(ws) and all(w in CANCEL or w in CONFIRM for w in ws)

    def handle_popup(self, g, h, lines, paid_ok=False, einhasad_ok=True):
        """True - что-то нажали. Вопрос: безопасный - «Подтвердить», иначе «Отмена». Платные - только в сценариях."""
        txt = self.full_text(lines)
        tap = self.phrase(lines, TAP_CLOSE)
        if tap:
            self.click(tap[0][1], tap[0][2], "закрываю окно наград («коснитесь, чтобы закрыть»)")
            return True
        if g == "rf" and "итоги расписания" in txt:
            # 05.12: окно итогов расписания развед. (как у лаунчера - кнопка «Проверка», она же закрывает). Раньше «Нет» из
            # надписи «Нет смертей» принималось за кнопку и жалось 7 раз впустую
            chk = self.phrase(lines, ("проверка",), exact=True)
            if chk:
                self.click(chk[0][1], chk[0][2], "RF: окно итогов расписания - «Проверка»")
                if h:                                   # расписание кончилось - при укладке окна запустить его заново
                    self.__dict__.setdefault("_rf_sched_over", set()).add(h)
                # 06.12 (журнал шагов, кадры 0210-0215): итоги висели ПОВЕРХ экрана энергосбережения - после «Проверка»
                # окно спит («Проведите, чтобы выйти…»), а сбор жал меню/инвентарь по спящему экрану. Будим ещё раз.
                try:
                    if h and self.asleep_text(g, h):
                        self.log("сборщик: RF - под итогами расписания экран сна, бужу")
                        self.wake(g, h)
                except Exception as e_:
                    if isinstance(e_, Stopped):
                        raise
                return True
        cancel = [c for c in self.phrase(lines, CANCEL, exact=True) if self._is_button(c[0])]
        conf = [c for c in self.phrase(lines, CONFIRM, exact=True) if self._is_button(c[0])]
        if not (cancel and conf):
            return False
        if "эйнхасад" in txt and einhasad_ok:      # 29.11 22:43 (ваше правило): почту и бонусы забираем ВСЕ - «ОК» всегда
            self.click(conf[0][1], conf[0][2], "L2M: энергия Эйнхасад переполнена - всё равно забираю («ОК», как в записи)")
            return True
        if "эйнхасад" in txt:                       # L2M: «превысили макс. энергии… получите лишь часть» - не теряем
            self.click(cancel[0][1], cancel[0][2], "L2M: энергия Эйнхасад переполнена - «Отмена» (письмо подождёт)")
            self.stats.setdefault("notes", []).append("L2M: почта с энергией Эйнхасад не забрана (переполнение)")
            return "stop"
        if any(q in txt for q in SAFE_QUESTIONS) and not paid_ok:
            q = next((q for q in SAFE_QUESTIONS if q in txt), "вопрос")
            if not self.click(conf[0][1], conf[0][2], f"вопрос «{txt[:60]}» - подтверждаю", g, h, "вопрос", q, "confirm"):
                self.click(cancel[0][1], cancel[0][2], "вы не одобрили - «Отмена»")
            return True
        if paid_ok:
            return False                              # решает платный сценарий
        self.click(cancel[0][1], cancel[0][2], f"незнакомый вопрос «{txt[:80]}» - «Отмена»")
        return True

    # ---------- раздел: забирать, пока есть что ----------
    def active(self, box):
        """Кнопка активна (яркий текст), а не серая «уже забрано»: 90-й процентиль яркости текста."""
        import numpy as np
        x0, y0, x1, y1 = [int(v) for v in box]
        a = self.ctx.grab().crop(x0, y0, max(4, x1 - x0), max(4, y1 - y0))
        if a is None:
            return True
        lum = a[..., :3].astype(int).max(axis=2)
        return float(np.percentile(lum, 90)) >= 150



    def tabs_claim_all(self, g, h, where, limit=12):
        """Vampir «Достижения» (как вы показали): вкладка с красной точкой вверху -> «Забрать всё» -> следующая,
        пока вверху есть точки. Отдельные «Получить награды» не трогаем."""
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
            tried = {t for t in tried if t[0] != "all"}        # на новой вкладке «Забрать всё» снова доступно
            # точка - справа от названия вкладки: жмём левее, в саму надпись
            if self.click(dx - 0.05 * w, dy + 0.015 * hh, f"{where}: вкладка с красной точкой", g, h, where,
                          "вкладка с точкой", "dot"):
                self.log.sleep(1.0)
        return got

    def k(self, h):
        p = getattr(self.ctx, "pace", None)
        return p.factor(h) if p else 1.0

    def zero_in_dotted(self, g, h, nick, label):
        """Зашли в раздел из-за красной точки, а нажать «Получить/Забрать» не смогли ни разу - возможно, игра
        поменяла раздел (кнопку, вкладки, заголовок) и навык его больше не узнаёт. Сообщаем со снимком."""
        shot = self.log.shot(self.ctx.grab(), f"collector_zero_{g}")
        text = (f"🔎 {TITLE[g]} {nick}: в «{label}» была красная точка, но я ничего не нашёл, что забрать - "
                "возможно, игра что-то поменяла в разделе. Снимок приложен; если так и есть - нужна новая запись навыка.")
        self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - была красная точка, но забрать нечего (игра изменилась?)",
                 level="warn", shot=shot)
        self.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick} «{label}»: точка была, забрать не смог")
        try:
            self.notify(text, shot)
        except TypeError:
            self.notify(text)

    def claim_all_button(self, g, h, where, title, button=("получить все", "получить всё"), limit=8,
                         box=(0.7, 0.85, 1.0, 1.0)):
        """Раздел с одной кнопкой «Получить все» (почта L2M - как вы показали): убедиться, что раздел открыт
        (заголовок сверху), жать «Получить все», пока она активна, на вопросе про энергию Эйнхасад - «ОК»
        (так в записи). Письма по одному не открываем."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while title not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - раздел «{title}» не открылся, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.5)
        got, presses, idle, last_n, asked = 0, 0, 0, None, False
        count = lambda ls: next((int(m.group(1)) for m in (re.search(r"письма:?\s*(\d+)", self.full_text(ls)),) if m), None)
        for _ in range(limit * 2):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                asked = True
                continue
            n = count(lines)
            if presses and not asked and n is not None and n == last_n:
                idle += 1                                # нажали, вопроса не было, писем столько же
                if idle >= 2:
                    self.log(f"сборщик: {where} - «Получить все» больше ничего не забирает, осталось писем: {n}",
                             level="warn")
                    self.stats.setdefault("notes", []).append(
                        f"{TITLE[g]} почта: осталось {n} писем, которые не забираются - посмотрите (лишнее можно удалить)")
                    break
            else:
                idle = 0
            last_n, asked = n, False
            b = [q for q in self.phrase(lines, button)
                 if x + w * box[0] <= q[1] <= x + w * box[2] and y + hh * box[1] <= q[2] <= y + hh * box[3]]
            if not b or presses >= limit or not self.active(b[0][4]):
                break                                   # кнопки нет / серая - всё забрано
            presses += 1
            if self.click(b[0][1], b[0][2], f"{where}: «Получить все»" + (f" ({presses})" if presses > 1 else ""),
                          g, h, where, "получить все", "claim"):
                got += 1
                self._mail_t = time.time()              # игра: «Получить все» - не чаще раза в минуту
        return got

    def auction_claim(self, g, h, where):
        """L2M «Аукцион» (как вы показали 29.11): вкладка «Продано» (красная точка) -> внизу справа «Получить» -
        алмазы за проданное приходят сразу. Только эта кнопка: «Продажа», «Поиск», «История», перевыставление - нет."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while "аукцион" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - раздел не открылся, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.5)
        tab = []
        t1 = time.time()
        while True:                                          # экран грузится («Поиск информации…», затемнён) - ждём вкладку
            tab = [q for q in self.phrase(self.words(g, h, (0.0, 0.08, 0.9, 0.22)), ("продано",), exact=True)]
            if tab or time.time() - t1 > 8 * self.k(h):
                break
            self.log.check_stop()
            self.log.sleep(1.0)
        if not tab:
            self.log(f"сборщик: {where} - вкладки «Продано» нет, ничего не нажимаю", level="warn")
            return 0
        self.click(tab[0][1], tab[0][2], f"{where}: вкладка «Продано»", g, h, where, "продано", "nav")
        self.nap(1.0)
        got = 0
        for _ in range(3):                                   # пачками: после «Получить» может остаться ещё
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if "ничего не продано" in self.full_text(lines).lower():
                self.log(f"сборщик: {where} - «Ничего не продано», забирать нечего")
                break
            txt = self.full_text(self.words(g, h, (0.0, 0.85, 1.0, 1.0))).lower()
            m = re.search(r"продано\s*(\d+)", txt)
            if m and int(m.group(1)) == 0:
                self.log(f"сборщик: {where} - продано 0, забирать нечего")
                break
            b = [q for q in self.phrase(self.words(g, h, (0.7, 0.85, 1.0, 1.0)), ("получить",))
                 if x + w * 0.7 <= q[1] and y + hh * 0.85 <= q[2]]
            if b and not self.active(b[0][4]):
                break                                       # кнопка серая - всё забрано
            if b:
                bx, by = b[0][1], b[0][2]
            elif "общий доход" in txt and (m is None or int(m.group(1)) > 0):
                bx, by = x + w * 0.8875, y + hh * 0.9019    # подпись не прочиталась (курсор сверху) - место из записи
            else:
                break                                       # кнопки нет - забирать нечего
            inc = re.search(r"доход\D{0,6}(\d[\d ,.]*)", txt)
            if self.click(bx, by, f"{where}: «Получить» (доход {inc.group(1).strip() if inc else '?'})",
                          g, h, where, "получить", "claim"):
                got += 1
            self.log.sleep(1.2)
        return got

    def side_tabs_claim(self, g, h, where, limit=24):
        """L2M «Ежедневная помощь» (как вы показали в записи): справа список вкладок, у вкладки с наградой красная
        точка. Вкладка -> «Получить бонус» -> «ОК» на вопросе про энергию Эйнхасад (бонус дневной: не забрать -
        пропадёт) -> следующая. Видимых точек нет - список листается вверх (до 2 раз), потом выход."""
        x, y, w, hh = self.rect(h)
        # это точно «Ежедневная помощь»? Нет заголовка - ничего не трогаем (не листать и не жать в мире/меню)
        t0 = time.time()
        while "ежедневная помощь" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - «Ежедневная помощь» не открылась, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.8)
        got, tried, presses, swipes, cur, revealed = 0, {}, {}, 0, "первая", False
        CENTER = (0.2, 0.22, 0.86, 0.8)                 # кнопка «Получить бонус» и всплывающие окна - здесь
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h, CENTER)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                self.log.sleep(0.8)
                continue
            b = [q for q in self.phrase(lines, ("получить бонус", "бонус получить")) if q[1] < x + w * 0.86]
            n = presses.get(cur, 0)
            if b and n < 3 and self.active(b[0][4]):
                # кнопка ещё активна: из-за лага прошлое нажатие не прошло - жмём её же снова (до 3 раз),
                # а не возвращаемся к красной точке вкладки
                presses[cur] = n + 1
                if self.click(b[0][1], b[0][2], f"{where}: «Получить бонус»" + (f" (ещё раз, {n})" if n else ""),
                              g, h, where, "получить бонус", "claim") and n == 0:
                    got += 1
                continue
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            # вкладка засчитана, только когда её точка пропала; осталась - вернёмся (до 2 заходов на вкладку)
            side = [(x + d[0], y + d[1]) for d in dots if d[0] > w * 0.95 and hh * 0.12 < d[1] < hh * 0.98
                    and tried.get((round(d[0] / 25), round(d[1] / 25)), 0) < 2]
            if side:
                dx, dy = side[0]
                key = (round((dx - x) / 25), round((dy - y) / 25))
                tried[key] = tried.get(key, 0) + 1
                presses.pop(key, None)
                revealed = swipes > 0
                # точка - справа у края, название вкладки левее: жмём в название
                if self.click(x + w * 0.909, dy + hh * 0.012, f"{where}: вкладка с красной точкой", g, h, where,
                              "вкладка с точкой", "dot"):
                    cur = key
                    self.log.sleep(1.0)
                continue
            if swipes < 2 and (swipes == 0 or revealed):  # вкладки ниже - листаем, как в записи; ещё раз - если открылись новые
                swipes += 1
                tried.clear()                           # после прокрутки точки на других местах
                sx = x + w * 0.89
                self.log(f"сборщик: {where} - листаю список вкладок ({swipes})")
                if getattr(self, "film", None):
                    self.film.mark(sx, y + hh * 0.78, f"протяжка вверх ({swipes})")
                from .pace import local_diff, sig
                col = lambda: sig(self.ctx.grab().crop(int(x + w * 0.85), y, int(w * 0.15), hh))
                before = col()
                self.ctx.inp.swipe(int(sx), int(y + hh * 0.78), int(sx), int(y + hh * 0.29), steps=30, dur=0.5)
                self.log.sleep(1.0 * self.k(h))
                if local_diff(before, col()) < 6:            # список не сдвинулся - он кончился, дальше не листаем
                    break
                continue
            break
        return got

    @staticmethod
    def standalone(c, lines):
        """Это кнопка, а не слово в тексте. Подпись кнопки стоит отдельно: до соседних слов строки - зазор заметно больше
        высоты букв. В предложении («...можно забрать награду...») слова идут вплотную - такое не нажимаем (30.11, почта Vampir)."""
        x0, y0, x1, y1 = c[4]
        hgt = max(1.0, y1 - y0)
        for text, ws in lines:
            if text != c[0]:
                continue
            for q in ws:
                qx0, qx1 = q["x"], q["x"] + q["w"]
                if qx1 <= x0 + 1 or qx0 >= x1 - 1:       # слово вне найденной подписи
                    if abs((q["y"] + q["h"] / 2) - (y0 + y1) / 2) > hgt * 0.8:
                        continue                          # другая строка текста
                    gap = (x0 - qx1) if qx1 <= x0 + 1 else (qx0 - x1)
                    if gap < hgt * 1.3:
                        return False
            return True
        return True

    def crawl(self, g, h, where, limit=30, extra=()):
        x, y, w, hh = self.rect(h)
        seen = {}
        got = 0
        menu_x0 = x + w * 0.93                       # колонка кнопки закрытия/меню справа сверху - не трогаем
        words = tuple(extra) + CLAIM
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if self.rf_draw(g, h, lines, where):
                got += 1
                continue
            hits = [c for c in self.phrase(lines, words) if c[2] > y + hh * 0.08]
            hits = [c for c in hits if self.standalone(c, lines)]   # кнопка стоит одна, а не слово внутри предложения
            hits = [c for c in hits if seen.get((round(c[1] / 25), round(c[2] / 25)), 0) < 1]
            # серые («уже забрано») не трогаем и не спрашиваем
            fresh = []
            for c in hits:
                if self.active(c[4]):
                    fresh.append(c)
                else:
                    seen[(round(c[1] / 25), round(c[2] / 25))] = 9
            if fresh:
                c = sorted(fresh, key=lambda c: (-len(c[3]), c[2]))[0]      # сначала «получить все»
                k = (round(c[1] / 25), round(c[2] / 25))
                seen[k] = 1                                 # «пропустить» - в этом разделе больше не спрашиваем
                if self.click(c[1], c[2], f"{where}: «{c[3]}»", g, h, where, c[3], "claim"):
                    got += 1
                    seen[k] = 0 if c[3] in ("получить все", "получить всё", "забрать все", "забрать всё") else 1
                continue
            # красные точки: вкладки/строки/дни, где ещё есть награда
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            dots = [(x + d[0], y + d[1]) for d in dots
                    if x + d[0] < menu_x0 and y + d[1] > y + hh * 0.08
                    and seen.get((round((x + d[0]) / 25), round((y + d[1]) / 25)), 0) < 1]
            if not dots:
                break
            dx, dy = dots[0]
            seen[(round(dx / 25), round(dy / 25))] = 1
            # точка - в правом верхнем углу кнопки: жмём чуть левее и ниже, в саму кнопку
            self.click(dx - 18 * w / 2560, dy + 14 * w / 2560, f"{where}: красная точка", g, h, where, "", "dot")
        return got

    # ---------- меню ----------
    # признаки открытого РАЗДЕЛА (не меню): на экране почты Vampir есть «Почта» и «Клан» - два слова меню; без этой проверки
    # открывшийся раздел принимался за «меню всё ещё открыто» и значок жали второй раз (30.11, Brinisbar)
    NOT_MENU = {"vampir": ("учетная запись", "учётная запись", "удалить все", "забрать все", "забрать всё",
                           # рынок: его вкладка «Клан» и заголовок «Рынок» давали два слова меню -> раздел считался закрытым (30.11)
                           "история сделок", "налоговая ставка", "поиск предметов")}

    def menu_open(self, g, h):
        lines = self.words(g, h, MENU_REGION.get(g))
        if g in self.NOT_MENU and self.phrase(lines, self.NOT_MENU[g]):
            return None
        return lines if len(self.phrase(lines, MENU_WORDS[g], exact=True)) >= 2 else None

    def menu_settled(self, g, h):
        """Меню выезжает: подписи, прочитанные в движении, не совпадут с красными точками (и нажатие уйдёт мимо).
        Ждём, пока меню встанет на место, и читаем подписи заново."""
        p = getattr(self.ctx, "pace", None)
        if p:
            x, y, w, hh = self.rect(h)
            r = MENU_REGION.get(g, (0, 0, 1, 1))
            p.stable((x + int(w * r[0]), y, int(w * (r[2] - r[0])), hh), h, timeout=1.5)
        self._menu_up = True
        return self.menu_open(g, h)

    def close_menu(self, g, h):
        """Меню открыли сами, а заходить некуда - закрываем тем же значком (≡ стал ×), иначе меню мешает дальше
        (например, молнии экономии энергии)."""
        if not getattr(self, "_menu_up", False):
            return
        self._menu_up = False
        if g == "l2m":
            _, cpos = self.r.games[g].frame(self.win, h)
            self.click(*cpos(1852, 38), f"{TITLE[g]}: закрываю меню (заходить некуда)")
        elif g in MENU_BTN and self.menu_open(g, h):          # меню правда открыто (иначе ≡ открыл бы его заново)
            # 30.11 20:06: меню RF осталось открытым (Esc его не закрывает, кнопка выхода мимо) - тем же значком, ≡ стал ×
            x, y, w, hh = self.rect(h)
            fx, fy = MENU_BTN[g]
            self.click(x + w * fx, y + hh * fy, f"{TITLE[g]}: закрываю меню (заходить некуда)")

    def open_menu(self, g, h):
        x, y, w, hh = self.rect(h)
        if getattr(self, "_menu_up", False):
            # 30.11: меню оставили открытым нарочно (карты/души не нужны, дальше алхимия). В L2M при открытом меню
            # quick_world видит «мир» - ≡ нажимался второй раз и закрывал меню, затем открывал снова
            lines = self.menu_open(g, h)
            if lines:
                return lines
            self._menu_up = False
        lines = None if self.quick_world(g, h) else self.menu_open(g, h)   # в мире меню точно закрыто
        if lines:
            self._menu_up = True
            return lines
        for att in range(2):
            if att == 1:                              # 29.11 22:36: поверх раздела висело окно «Энергия Эйнхасад... Продолжить?» -
                try:                                  # ≡ под ним не нажимался; сначала закрываем окно по правилам
                    self.handle_popup(g, h, self.words(g, h))
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
            fx, fy = MENU_BTN[g]
            mx, my = x + w * fx, y + hh * fy
            if g == "l2m":                            # красный круг с ≡ справа сверху игровой области (1852, 38)
                _, cpos = self.r.games[g].frame(self.win, h)
                mx, my = cpos(1852, 38)
            if not self.click(mx, my, f"{TITLE[g]}: открываю меню (≡)", g, h, "меню", "≡", "nav"):
                return None
            # «≡» - переключатель: повторять его, не проверив по подписям, что меню нет, нельзя (на бегущем фоне
            # появление меню не всегда видно как «реакция» - повтор закрыл бы открытое меню)
            t0 = time.time()
            while time.time() - t0 < min(3.0, 1.5 * self.k(h)):  # меню выезжает не сразу
                self.log.sleep(0.6)
                lines = self.menu_open(g, h)
                if lines:
                    return self.menu_settled(g, h)
        shot = self.log.shot(self.ctx.grab(), f"collector_menu_{g}")
        self.log(f"сборщик: {TITLE[g]} - меню не открылось (кнопка ≡ не там?) - снимок", level="warn", shot=shot)
        return None

    BTN_CASE_DAYS = 7

    def _btn_case_prepare(self, g, h, x, y, label, kind):
        """Удачные нажатия - новые проверки для Тестировщика: область вокруг подписи кнопки (без сжатия) и
        прочитанный там текст. Раз в 7 дней на кнопку; только если подпись реально видна в тексте экрана."""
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
            self.log(f"сборщик: проверка кнопки для Тестировщика не сохранена ({e!r})", level="warn")

    def menu_case(self, g, h, lines):
        """Подписи меню, которые точно есть в этой игре, но не прочитались (или прочитались «почт а») - сохранить
        снимок меню без сжатия как случай для Тестировщика (раз за прогон на подпись)."""
        try:
            from . import ocrcases
            expect = sorted(set(MENU_WORDS[g]) | set(VISIT[g]) | set(PAID[g]))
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
            self.log(f"сборщик: в меню не прочитаны подписи {miss} - снимок сохранён для Тестировщика ({name})",
                     level="warn")
        except Exception as e:
            self.log(f"сборщик: случай распознавания не сохранён ({e!r})", level="warn")

    def dotted(self, g, h, lines):
        """Разделы меню с красной точкой на значке: [подпись]. Без точки - там забирать нечего, не заходим."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        try:                                                 # 06.12 (1715, Thyone): точка мигает/ещё рисуется - второй кадр, объединяем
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
        for c in self.phrase(lines, want):
            lx, ly = c[1] - x, c[2] - y
            # точка - у правого верхнего угла значка над подписью
            bx0, bx1, by0, by1 = DOT_BOX[g]
            if any(bx0 * w <= dx - lx <= bx1 * w and by0 * hh <= dy - ly <= by1 * hh for dx, dy, _ in dots):
                if c[3] not in out:
                    out.append(c[3])
        return out

    @staticmethod
    def fuzzy_label(lines, label, ratio=0.75):
        """Подпись меню, исковерканная фоном («Почта» -> «пои“ та», 29.11 16:51: из-за этого почту пропустили).
        Склеиваем 1-3 соседних слова строки (только буквы) и сравниваем с нужной подписью по сходству."""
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
        """Меню -> раздел: жмём ЗНАЧОК над подписью (подпись в Vampir не кнопка). True - зашли."""
        lines = lines or self.open_menu(g, h)
        if lines is None:
            return False
        hit = self.phrase(lines, (label,), exact=True) or self.phrase(lines, (label,)) or self.fuzzy_label(lines, label)
        _x, _y, _w, hh = self.rect(h)
        mem = self.__dict__.setdefault("_label_mem", {})
        if not hit:
            # 06.12 Lakemoredi: «почта» с красной точкой не прочиталась с первого раза - почту не собрали. Перечитываем меню,
            # потом берём то место, где этот пункт стоял в прошлый раз (меню в игре на одном месте)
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
            self.log(f"сборщик: {TITLE[g]} - подпись «{label}» не прочиталась, жму где пункт стоял раньше")
        else:
            self.trace(f"нет_подписи_{label}", lines, lossless=True)
            self.log(f"сборщик: {TITLE[g]} - подпись «{label}» в меню не прочиталась (след сохранён)", level="warn")
            return False
        for att in range(2):
            if not self.click(tx, ty,
                              f"{TITLE[g]}: раздел «{label}»" + (" (ещё раз: меню всё ещё открыто)" if att else ""),
                              g, h, "меню", label, "nav"):
                return False
            # убедиться, что раздел открылся: меню ушло с экрана (проверка по подписям меню, а не по «картинка
            # изменилась» - персонаж бегает всегда). Не ушло - игра тормозит: значок раздела не переключатель,
            # жмём его ещё раз (меню при этом не закроется)
            t0 = time.time()
            while time.time() - t0 < min(8.0, 4 * self.k(h)):
                if not self.menu_open(g, h):
                    self._menu_up = False
                    return True
                self.log.sleep(0.3)
        self.trace(f"раздел_не_открылся_{label}", self.words(g, h), lossless=True)      # 30.11: что на экране - для разбора
        self.log(f"сборщик: {TITLE[g]} - раздел «{label}» не открылся за 2 нажатия (игра не отреагировала), иду дальше",
                 level="warn")
        return False

    @staticmethod
    def _similar(a, b):
        import difflib
        return difflib.SequenceMatcher(None, a[:600], b[:600]).ratio() > 0.85

    def quick_world(self, g, h):
        """Мир виден по картинке-якорю - быстро, без распознавания текста (2-3 с под нагрузкой).
        Тёмный кадр L2M так не решаем (сон или тёмный раздел) - тогда False, дальше обычная проверка с текстом."""
        from . import l2m_diamonds as L2
        scr = self.ctx.grab()
        x, y, w, hh = self.rect(h)
        a = scr.crop(x, y, w, hh)
        if a is None or (g == "l2m" and L2.asleep(a)):
            return False
        gd = self.r.games[g]
        names = [n for n in WORLD[g] if n in gd.anchors]
        n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
        return bool(n)

    def in_world(self, g, h, lines=None):
        """В мире или спит (тёмный экран сна) - дальше Esc не нужен (он открыл бы «выйти из игры?»).
        Тёмное ≠ сон: тёмные разделы (L2M «Ежедневная помощь») полны текста, а на экране сна - пара надписей."""
        from . import l2m_diamonds as L2
        scr = self.ctx.grab()
        x, y, w, hh = self.rect(h)
        a = scr.crop(x, y, w, hh)
        busy_text = lines is not None and sum(len(ws) for _, ws in lines) > 14
        if g == "l2m" and a is not None and L2.asleep(a) and not busy_text:
            return True
        if g != "l2m" and self.asleep_text(g, h):
            return True
        gd = self.r.games[g]
        names = [n for n in WORLD[g] if n in gd.anchors]
        n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
        return bool(n)

    DROP_KICK = ("не удалось переместиться", "сеанс будет завершен", "перезапустите клиент")

    def drop_reason(self, g, lines):
        """Почему клиент выбило ('' - не выбило). Окно игры «Не удалось переместиться… перезапустите клиент» (2 из 3
        фраз) или экран выбора персонажа Vampir (05.12: агент 2 минуты жал кнопку выхода по пустому экрану)."""
        txt = self.full_text(lines)
        if sum(1 for k in self.DROP_KICK if k in txt) >= 2:
            return "игра завершила сеанс («не удалось переместиться, перезапустите клиент»)"
        if g == "vampir" and "выбор персонажа" in txt and "создать персонажа" in txt:
            return "клиент выбило на экран выбора персонажа"
        return ""

    def enter_from_charselect(self, g, nick):
        """Vampir: клиент стоит на выборе персонажа - заходим в игру тем же путём, что и проверка окон (состояние
        char_start: «Начать игру»), не дожидаясь отдельной проверки. True - дошли до мира/сна."""
        h = getattr(self, "cur_h", None)
        self.log(f"сборщик: {TITLE[g]} {nick} - выбор персонажа: захожу в игру сам", level="warn")
        try:
            ok, _ = self.r.run_client(g, h, 1)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"сборщик: {TITLE[g]} {nick} - не вошёл с выбора персонажа ({e!r})", level="warn")
            return False
        self.log(f"сборщик: {TITLE[g]} {nick} - " + ("вошёл в игру, продолжаю сбор" if ok else
                 "не вошёл с выбора персонажа"), level="info" if ok else "warn")
        return bool(ok)

    def check_dropped(self, g, h, lines):
        why = self.drop_reason(g, lines)
        if not why:
            return
        nick = getattr(self, "_nick", "") or "?"
        conf = self.phrase(lines, CONFIRM, exact=True) if "сеанс" in why else None
        if conf:
            self.click(conf[0][1], conf[0][2], f"{TITLE[g]}: сеанс завершён - «Подтвердить»")
        if g == "vampir" and "выбора персонажа" in why and not getattr(self, "_retried", False) \
                and self.enter_from_charselect(g, nick):
            self._recovered = True                   # вошли в игру - one() прогонит этот аккаунт ещё раз
            self._dropped_now = True
            raise ClientDropped(why)
        self.log(f"сборщик: {TITLE[g]} {nick} - вылет клиента: {why}; аккаунт пропускаю, окно подниму после прогона",
                 level="warn")
        d = self.__dict__.setdefault("dropped", [])
        if (g, nick) not in d:
            d.append((g, nick))
        self._dropped_now = True
        raise ClientDropped(why)

    def back(self, g, h, n=3, to_menu=False):
        """Закрыть окна раздела. Esc - по одному и с проверкой: в мире (или в меню, если to_menu) - стоп.
        Так «выйти из игры?» больше не открывается; если всё же открылось - «Отмена» и стоп."""
        for _ in range(n):
            if not to_menu and not getattr(self, "_menu_up", False) and self.quick_world(g, h):
                return                                      # уже в мире - текст не читаем
            lines = self.words(g, h)
            self.check_dropped(g, h, lines)                 # 05.12: клиент выбило - дальше навыки бессмысленны
            if self.phrase(lines, EXIT_Q):
                c = self.phrase(lines, CANCEL, exact=True)
                if c:
                    self.click(c[0][1], c[0][2], "вопрос о выходе из игры - «Отмена»")
                return
            if self.handle_popup(g, h, lines):
                continue
            txt_b = self.full_text(lines)
            if "купить все" in txt_b and "цена" in txt_b:    # 30.11: окно «Купить все» осталось после остановки прогона
                cc = self.phrase(lines, CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], f"{TITLE[g]}: осталось окно «Купить все» - «Отмена»")
                    continue
            if self.close_news(g, h, lines):                # окно новостей магазина перекрывает и стрелку выхода
                continue
            if to_menu and len(self.phrase(lines, MENU_WORDS[g], exact=True)) >= 2:
                return
            if self.in_world(g, h, lines):
                self._exit_clicks = 0
                return
            if g == "l2m":
                # L2M: как вы показали - стрелка выхода справа сверху (Esc в мире открывает «выйти из игры?»)
                _, cpos = self.r.games[g].frame(self.win, h)
                self.click(*cpos(*L2M_EXIT), f"{TITLE[g]}: закрываю раздел (стрелка выхода)")
                continue
            # Esc вслепую не жмём (в мире он открывает «выйти из игры?»): только кнопка выхода справа вверху
            lines2 = lines
            if self.in_world(g, h, lines2) or (to_menu and len(self.phrase(lines2, MENU_WORDS[g], exact=True)) >= 2):
                return
            if self.phrase(lines2, EXIT_Q) or self.handle_popup(g, h, lines2):
                continue
            if True:
                # Esc не закрыл (полноэкранный раздел) - жмём кнопку выхода справа вверху
                _exit_clicks = getattr(self, "_exit_clicks", 0) + 1
                self._exit_clicks = _exit_clicks
                if _exit_clicks == 1:
                    seen = " | ".join(t for t, _ in lines2[:14])
                    self.log(f"сборщик: {TITLE[g]}: экран не мир и не меню, вижу: {seen[:300]}")
                    self.trace("выход_не_закрыл_раздел", lines2, lossless=True)
                if _exit_clicks > 2:
                    self._exit_clicks = 0
                    self.log(f"сборщик: {TITLE[g]}: выход не помогает после 2 нажатий - останавливаю закрытие (см. снимок «выход_не_закрыл_раздел»)")
                    return
                x, y, w, hh = self.rect(h)
                if g == "l2m":
                    _, cpos = self.r.games[g].frame(self.win, h)
                    ex, ey = cpos(*L2M_EXIT)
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

    # ---------- платные сценарии (разрешены вами) ----------
    def confirm_paid(self, g, h, what, min_price, button, price_words, need=()):
        """Окно покупки: цена (число в строке с price_words: «цена», «комиссия»...) в игровой валюте >= порога
        и нигде нет реальных денег -> кнопка; цену не нашли / мала / реальные деньги -> «Отмена».
        (Баланс в шапке не считается: берём только строку цены.)"""
        self._paid_why = ""
        lines = self.words(g, h)
        txt = self.full_text(lines)
        nums = [_num(m) for t, _ in lines if any(p in t for p in price_words)
                for m in re.findall(r"\d[\d\s.,]*", t)]
        price = max(nums) if nums else 0
        if not price and price_words:
            # цифры цены бывают не распознаны (L2M: золото на тёмном) - читаем строку цены крупнее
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
        # «Купить» в окне, а не «Купить все» на странице за ним (та ниже и тоже начинается с «купить»)
        b = [c for c in self.phrase(lines, (button,), exact=True) if not re.search(button + r"\s+вс[её]", c[0])]
        if not b:
            self._paid_why = "no_button"                       # окно есть, «Купить» не читается (серая): покупать нечего
            self.log(f"{what}: в окне нет кнопки «Купить»")
            if cancel:
                self.click(cancel[0][1], cancel[0][2], f"{what}: «Купить» недоступна - «Отмена»")
            else:
                self.esc()
            return False
        b = sorted(b, key=lambda c: -c[2])[0]                  # кнопка внизу окна, а не заголовок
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




















    # ---------- инвентарь RF: ручной разбор (запись 30.11) ----------
    RF_DIG = str.maketrans({"В": "8", "Б": "6", "О": "0", "З": "3", "о": "0", "в": "8", "б": "6", "з": "3", "Ь": "", "ь": "",
                            "l": "1", "I": "1", "|": "1", "O": "0", "S": "5", "B": "8"})





    def _at(self, h, pt):
        x, y, w, hh = self.rect(h)
        return x + w * pt[0] / 1920, y + hh * pt[1] / 1080

    def dclick(self, x, y, why, g, h, where, label, kind):
        """Двойной щелчок (использовать предмет) - с одобрением, как обычное нажатие."""
        if kind != "safe" and not self.gate(g, h, x, y, why, self.key(g, h, where, label, x, y), kind):
            return False
        self.log(f"сборщик: {why}")
        film = getattr(self, "film", None)
        if film:
            film.mark(x, y, why)
        sb = self._step_begin(h)
        self.ctx.inp.dclick(int(x), int(y))
        self.log.sleep(1.0)
        self._step_end(h, sb, g, why, where, label, kind, x, y, None, double=True)
        return True









    _SOULSHOT = None










    TIP_OK = re.compile(r"^(\+\d+ )?[а-яёa-z]", re.I)        # 29.11: «Плащ Святого Духа» - с заглавной


    RANK_OK = ("blue",)              # ваше правило 29.11: в алхимию - только синие; красные - НИКОГДА
























    SEASON_TABS = (None, "башня испытаний", "памятный миг")    # по записи 29.11: первая вкладка открыта сразу

    def season_claim(self, g, h, where):
        """Сезонный пропуск L2M по записи показом: в каждой вкладке - верхнее «Получить» в списке заданий, пока есть
        (выполненные уходят вниз, следующие поднимаются), затем «Получить награду» внизу. Никогда: «Перейти»,
        «Активировать премиум»."""
        x, y, w, hh = self.rect(h)
        task_reg = (x + w * 0.60, y + hh * 0.08, x + w * 0.76, y + hh * 0.88)   # кнопки «Получить» у заданий
        got = 0
        for tab in self.SEASON_TABS:
            self.log.check_stop()
            if tab:
                # после «Получить награду» игра 3-5 с показывает «Поиск информации…» и анимацию награды
                # на весь экран (29.11 Hanniba) - ждём покоя и ищем вкладку до 3 раз
                pace = getattr(self.ctx, "pace", None)
                c = None
                for _i in range(3):
                    lines_ = self.words(g, h)
                    c = self.phrase(lines_, (tab,))      # сначала смотрим сразу: вкладка обычно уже видна
                    if c:
                        break
                    # 07.12 (пауза ~10 с у каждого окна): вкладки «башня испытаний» в этом сезоне нет. Если соседняя вкладка
                    # видна - экран уже загружен, ждать нечего
                    if any(self.phrase(lines_, (o,)) for o in self.SEASON_TABS if o and o != tab):
                        break
                    if pace:
                        pace.stable(self.rect(h), h, timeout=3.0 if _i else 4.0)
                    self.log.sleep(0.8)
                if not c:
                    self.log(f"сборщик: {where} - вкладки «{tab}» нет")
                    continue
                if not self._dot_near(g, h, c[0][4], right=90):
                    self.log(f"сборщик: {where} - у вкладки «{tab}» нет красной точки, пропускаю")
                    continue
                if not self.click(c[0][1], c[0][2], f"{where}: вкладка «{tab}»", g, h, where, tab, "nav"):
                    continue
                self.log.sleep(1.0)
            for sub in range(4):                    # подвкладки слева (значки столбцом) - у каждой своя красная точка
                if sub:
                    self.log.sleep(1.0)
                claimed, prev_n, stuck = 0, None, 0
                for _ in range(15):
                    if getattr(self, "_bag_full", False):
                        break
                    # кнопки заданий - по оранжевому цвету (надпись бывает закрыта сообщением чата, 29.11);
                    # не нашли по цвету - по надписи
                    ob = self._orange_buttons(h, (0.645, 0.735), (0.10, 0.88))
                    if ob:
                        # то же задание всё ещё вверху с кнопкой - игра не дала забрать (сумка, перегруз...)
                        row = self._row_strip(h, ob[0][1])
                        if prev_n is not None and row is not None and prev_n.shape == row.shape and \
                                abs(row.astype(int) - prev_n.astype(int)).mean() < 6:
                            stuck += 1
                            if stuck >= 2:
                                self.log(f"сборщик: {where} - «Получить» не забирается (задание не уходит) - дальше не жму",
                                         level="warn")
                                break
                        else:
                            stuck = 0
                        prev_n = row
                        bx, by = ob[0]
                    else:
                        lines = self.words(g, h)
                        btn = [c for c in self.phrase(lines, ("получить",), exact=True, region=task_reg)
                               if not re.search(r"получить\s+наград", c[0])]
                        if not btn:
                            break
                        b = sorted(btn, key=lambda c: c[2])[0]          # верхнее
                        bx, by = b[1], b[2]
                    if not self.click(bx, by, f"{where}: «Получить» (задание)", g, h, where, "получить", "claim"):
                        break
                    claimed += 1
                    got += 1
                # «Получить награду» (уровни пропуска): после заданий - один раз; ещё - пока у кнопки красная точка
                for k in range(3):
                    if getattr(self, "_bag_full", False):
                        break
                    lines = self.words(g, h)
                    # мелкая надпись читается рвано («награду- л и ь») - ищем по слову «награду» внизу справа
                    r = self.phrase(lines, ("получить награду", "награду"),
                                    region=(x + w * 0.74, y + hh * 0.84, x + w * 0.88, y + hh))
                    if not r:
                        break
                    r = sorted(r, key=lambda c: -c[2])[0]
                    if not (k == 0 and claimed) and not self._dot_near(g, h, r[4], right=140):
                        break
                    rx0, _, rx1, _ = r[4]
                    cx = r[1] if r[3] == "получить награду" else rx0 - (rx1 - rx0) * 0.1   # прочитано одно «награду» - центр кнопки левее
                    if not self.click(cx, r[2], f"{where}: «Получить награду»", g, h, where, "получить награду", "claim"):
                        break
                    got += 1
                    self.log.sleep(1.0)
                if sub >= 3 or getattr(self, "_bag_full", False) or not self._season_subtab(g, h, where):
                    break
        return got

    def _season_subtab(self, g, h, where):
        """Сезонный пропуск: слева столбцом значки подвкладок (кадр 29.11 22:48, «Памятный миг» - их две). Нажать ту, у
        которой красная точка: точка у ЛЕВОГО ВЕРХНЕГО угла значка (1920: точка 67,340 -> центр значка 100,372). True - нажали."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        c = [(dx, dy) for dx, dy, _ in dots if dx < w * 0.075 and hh * 0.20 < dy < hh * 0.60]
        if not c:
            return False
        dx, dy = sorted(c, key=lambda p_: p_[1])[0]
        return bool(self.click(x + dx + w * 0.017, y + dy + hh * 0.030, f"{where}: подвкладка слева с красной точкой",
                               g, h, where, "подвкладка точка", "nav"))

    def _row_strip(self, h, cy):
        """Полоса с названием задания в строке кнопки (слева от неё) - чтобы понять, ушло ли задание."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return None
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        r = int((cy - y) * H / hh)
        return a[max(0, r - H // 40):r + H // 40, int(W * 0.05):int(W * 0.55)]

    def _orange_buttons(self, h, xr, yr):
        """Оранжевые кнопки («Получить») в полосе окна: [(cx, cy)] сверху вниз. Строки, где >35% полосы оранжевые;
        соседние куски одной кнопки (надпись посередине) склеиваются."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return []
        a = np.asarray(a)
        H, W = a.shape[:2]
        x0, x1, y0, y1 = int(W * xr[0]), int(W * xr[1]), int(H * yr[0]), int(H * yr[1])
        st = a[y0:y1, x0:x1].astype(np.int16)
        R, G, B = st[..., 0], st[..., 1], st[..., 2]
        rows = np.where(((R > 200) & (G > 80) & (G < 175) & (B < 90)).mean(1) > 0.35)[0]
        grp = []
        for r in rows:
            if grp and r - grp[-1][-1] <= max(3, H // 25):   # половинки одной кнопки (надпись посередине)
                grp[-1].append(r)
            else:
                grp.append([r])
        sx, sy = w / W, hh / H
        return [(x + (x0 + x1) / 2 * sx, y + (y0 + (g[0] + g[-1]) / 2) * sy) for g in grp if len(g) >= H // 60]

    def _dot_near(self, g, h, box, right=120):
        """Красная точка у правого верхнего края кнопки (box - x0, y0, x1, y1 экрана)."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        x0, y0, x1, y1 = box
        return any(x0 - 20 <= x + dx <= x1 + right and y0 - 40 <= y + dy <= y1 + 15 for dx, dy, _ in dots)

    NEWS_Q = ("сегодня больше не показывать", "больше не показывать")

    def close_news(self, g, h, lines):
        """Окно новостей («Сведения о новых товарах…» + «Сегодня больше не показывать»): как в записи - галочка
        слева от надписи (закрывает окно на сегодня). True - нажали."""
        c = self.phrase(lines or [], self.NEWS_Q)
        if not c:
            return False
        self.click(c[0][4][0] - 12, c[0][2], "окно новостей - «Сегодня больше не показывать»", g, h,
                   "магазин", "сегодня больше не показывать", "nav")
        self.log.sleep(1.0)
        return True

    # ---------- память магазина: обновляется раз в сутки, лишний раз не открываем ----------
    SHOP_RESET_UTC = (6, 0)          # сутки магазина L2M начинаются в 06:00 UTC (config.ini [collector] shop_reset_utc = ЧЧ:ММ)

    def _shop_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "shop_memory.json")

    def _shop_reset_ts(self, now=None):
        """Время последнего обновления магазина (unix) - ближайшее 06:00 UTC (или из config.ini) в прошлом."""
        now = time.time() if now is None else now
        hh, mm = self.SHOP_RESET_UTC
        try:
            if getattr(self, "crew", None):                  # сверщик времени: по наблюдениям, иначе значение по умолчанию
                hh, mm = self.crew.time.reset_utc()
        except Exception:
            pass
        try:
            v = str(self.cfg.get("collector", "shop_reset_utc", fallback="")).strip() if getattr(self, "cfg", None) else ""
            if re.match(r"^\d{1,2}:\d{2}$", v):
                hh, mm = (int(q) for q in v.split(":"))
        except Exception:
            pass
        day = 86400
        r = (now // day) * day + hh * 3600 + mm * 60
        return r if r <= now else r - day

    def _shop_load(self):
        try:
            with open(self._shop_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, TypeError):
            return NickMap()

    def shop_done(self, nick, now=None):
        """True - магазин этого окна уже обработан после последнего обновления (всё куплено или покупать нечего)."""
        t = self._shop_load().get(nick, {}).get("done")
        return isinstance(t, (int, float)) and t >= self._shop_reset_ts(now)

    def shop_mark(self, nick, bought):
        d = self._shop_load()
        d[nick] = {"done": time.time(), "at": time.strftime("%Y-%m-%d %H:%M"), "bought": int(bought)}
        try:
            with open(self._shop_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    # ---------- прогон окна «за игровые сутки» (запуск окон из приложения: уже был - пропускаем) ----------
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
        """Время прогона окна в текущие игровые сутки (строка «ЧЧ:ММ») или None. Сутки - с обновления игры, как у магазина.
        Ник - любым написанием («Мұха» = «Муха»): _days_load - NickMap."""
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
        """{'игра|ник': 'ЧЧ:ММ'} - окна, прогнанные в текущие игровые сутки (для приложения)."""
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





    # ---------- одно окно ----------
    SLEEP = {"rf": ["rf_sleep", "rf_done"], "vampir": ["v_sleep", "economy"], "l2m": []}   # L2M спит тёмным экраном

    def asleep_text(self, g, h):
        return is_sleep_text(self.full_text(self.words(g, h)))

    def wake(self, g, h):
        """Общий wake (тёмный экран) + спящие экраны, которые не тёмные: узнаём по картинкам и по тексту «Проведите…»."""
        for att in range(3):
            if self.r.wake(g, h):
                continue
            gd = self.r.games[g]
            names = [n for n in self.SLEEP[g] if n in gd.anchors]
            n, _ = gd.detect(self.ctx.grab(), self.win, h, names) if names else (None, 0)
            # 30.11: у Vampir экран «Проведите по центру…» (якорь economy) входит и в список «мир» - quick_world считал окно
            # проснувшимся, меню не открывалось, разбор пропускался. Для Vampir сон проверяем раньше «мира».
            if not (g == "vampir" and n) and self.quick_world(g, h):
                return                                      # проснулось и виден мир - дальше не проверяем
            if n or self.asleep_text(g, h):
                self.r.wake(g, h, force=True)
                continue
            return
        if self.asleep_text(g, h):
            shot = self.log.shot(self.ctx.grab(), f"collector_wake_{g}")
            try:                                            # для разбора: окно свёрнуто/не на переднем плане? (01.12 Отто после сворачивания)
                st = (f"свёрнуто={self.win.is_min(h)}, на переднем плане={self.win.foreground() == h}, "
                      f"игра в списке сворачиваемых={g in self.r.park_games()}")
            except (OSError, AttributeError, TypeError, ValueError):
                st = "состояние окна не прочитано"
            self.log(f"сборщик: {TITLE[g]} окно не просыпается ({st}) - снимок", level="warn", shot=shot)

    def _diamonds_after(self, g, h, nick):
        """Конец сбора по окну: прочитать алмазы и отправить число в приложение (как «Обновить алмазы»). Не вышло -
        не сбой сбора: следующее чтение алмазов подхватит."""
        try:
            line = self.r.read_diamond_for(g, h, nick)
            if line and ("не прочитано" in line or "НЕ РАСПОЗНАНО" in line):
                # 29.11 18:08: после алхимии панель алмазов ещё не видна (анимация выхода) - выходим ещё раз и читаем снова
                self.log("сборщик: панель алмазов не видна - выхожу в мир ещё раз и читаю снова")
                self.back(g, h, 4)
                self.log.sleep(3.0)
                line = self.r.read_diamond_for(g, h, nick) or line
            if line:
                self.log(("сборщик: " + line.replace(" | ", " ").split(' {"')[0]),
                         level="info" if ("отправлено:" in line or "отложено:" in line) else "warn")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"сборщик: {TITLE[g]} {nick} - алмазы после сбора не прочитаны ({e!r})", level="warn")

    def _claim_section(self, g, h, nick, label, lines):
        """Зайти в раздел меню и забрать (по виду раздела). 0 - не зашли / забирать нечего."""
        got = 0
        if self.go(g, h, label, lines=lines):        # тот же снимок меню, где нашли точку
            before = got
            if g == "vampir" and label == "достижения":
                got += self.tabs_claim_all(g, h, f"{TITLE[g]} «{label}»")
            elif g == "vampir" and label == "портреты":
                got += self.vampir_portraits(h, nick)
            elif g == "l2m" and label == "бонусы":
                got += self.side_tabs_claim(g, h, f"{TITLE[g]} «{label}»")
            elif g == "l2m" and label == "сезонный":
                got += self.season_claim(g, h, f"{TITLE[g]} «{label}»")
            elif g == "l2m" and label == "аукцион":
                got += self.auction_claim(g, h, f"{TITLE[g]} «{label}»")
            elif g == "l2m" and label == "почта":
                got += self.claim_all_button(g, h, f"{TITLE[g]} «{label}»", "почта")
            else:
                got += self.crawl(g, h, f"{TITLE[g]} «{label}»")
            if got > before and g == "l2m" and label in ("бонусы", "почта", "сезонный"):
                self.packs_touch()                       # ваше правило 01.12: пометка «карты/души открыты» сбрасывается только
                                                         # если сработали навыки «бонусы» или «почта» (там приходят карты/души)
            if got == before and not getattr(self, "_bag_full", False):   # места нет - это не «игра изменилась»
                self.zero_in_dotted(g, h, nick, label)
        return got

    # ---------- место в сумке: «занято/ёмкость» под вкладкой «Все» (кадр 29.11: 128/128) ----------
    def _bag_count(self, h):
        """(занято, ёмкость) или None. Сумка должна быть открыта."""
        try:
            lines = self.words("l2m", h, region=(0.74, 0.16, 0.83, 0.24), fast=True)
            m = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", self.full_text(lines))
            if m and int(m.group(2)) >= 50 and int(m.group(1)) <= int(m.group(2)):
                return int(m.group(1)), int(m.group(2))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        return None

    def _bag_state_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "bag_state.json")

    def _bag_state(self):
        try:
            with open(self._bag_state_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def _bag_state_put(self, nick, **kw):
        try:
            st = self._bag_state()
            e = st.setdefault(nick, {})
            e.update(kw)
            e["at"] = time.strftime("%Y-%m-%d %H:%M")
            with open(self._bag_state_path(), "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _bag_tight(self, nick):
        """В прошлый раз сумка была забита (мало места или награды упирались в неё) - карты и души открываем первыми."""
        e = self._bag_state().get(nick) or {}
        if e.get("full_hit"):
            return True
        used, cap = e.get("used"), e.get("cap")
        return bool(used is not None and cap and cap - used <= 3)

    # ---------- память карт/душ: уже всё открыли - пока ничего нового не получали, сумку не ищем ----------
    def _packs_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "packs_memory.json")

    def _packs_load(self):
        try:
            with open(self._packs_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def packs_mark(self, nick, words):
        """Поиск в сумке закончился пустым: карт/душ (words) нет. Действует до новой выдачи и до конца игровых суток."""
        d = self._packs_load()
        cur = d.get(nick, {})
        have = set(cur.get("words", [])) if self._packs_fresh(cur) else set()
        have |= {w.lower() for w in words}
        d[nick] = dict(cur if self._packs_fresh(cur) else {}, done=time.time(), at=time.strftime("%Y-%m-%d %H:%M"),
                       words=sorted(have))
        try:
            with open(self._packs_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        self._packs_dirty = False

    def _packs_fresh(self, rec):
        t = (rec or {}).get("done")
        return isinstance(t, (int, float)) and t >= self._shop_reset_ts()

    def alch_short_mark(self, nick):
        """Алхимия не нашла материала: запоминаем до новой выдачи (почта/пропуск/магазин/открытые карты) и до конца суток."""
        if getattr(self, "only", None) and self.only[1] != "morning":
            return
        try:
            d = self._packs_load()
            rec = d.get(nick, {}) if self._packs_fresh(d.get(nick, {})) else {}
            rec["alch_short"] = time.time()
            rec.setdefault("done", time.time())
            d[nick] = rec
            with open(self._packs_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _alch_short_clear(self, nick):
        try:
            d = self._packs_load()
            if nick in d and "alch_short" in d[nick]:
                d[nick].pop("alch_short")
                with open(self._packs_path(), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    ALCH_SHORT_MEMORY = False        # 30.11 (ваш ответ): предметы для алхимии падают с мобов, пока окно качается - память не годится

    def alch_skip(self, nick):
        if not self.ALCH_SHORT_MEMORY:
            return False
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] not in ("morning",)):
            return False
        try:
            rec = self._packs_load().get(nick, {})
            t = rec.get("alch_short")
            return isinstance(t, (int, float)) and t >= self._shop_reset_ts()
        except Exception:
            return False

    def packs_touch(self):
        """Получили что-то новое: пометка «всё открыто» снимается сразу и в файле (если прогон оборвётся до открытия)."""
        self._packs_dirty = True
        try:
            nick = getattr(self, "_nick", None)
            d = self._packs_load()
            if nick and nick in d:
                d.pop(nick)
                with open(self._packs_path(), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def packs_clean(self, nick, words):
        """True - в эти игровые сутки карты/души (words) уже все открыты и после этого ничего не получали."""
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] != "morning"):   # «утренний прогон» - обычный, с памятью
            return False
        try:
            rec = self._packs_load().get(nick, {})
            return self._packs_fresh(rec) and {w.lower() for w in words} <= set(rec.get("words", []))
        except Exception:
            return False

    def _open_packs(self, g, h, nick):
        """Карты и души из сумки (одним заходом: сначала карты, потом души - поиск в том же поле). 0 - навыки выключены."""
        if not (self.on(g, "cards") or self.on(g, "souls")):
            return 0
        items = tuple(it for sk, it in (("cards", self.CARDS), ("souls", self.SOULS)) if self.on(g, sk))
        if self.packs_clean(nick, tuple(w for w, _ in items)):
            # 30.11: открывать нечего - меню НЕ закрываем (следующий шаг, алхимия, откроет его же заново: лишний круг)
            self.log(f"сборщик: L2M {nick} - карты и души уже открыты, новых не получали - сумку не ищу")
            return 0
        self.close_menu(g, h)
        self.back(g, h, 3)
        got = self._cards_safe(h, nick, items)
        if got:
            self._alch_short_clear(nick)                   # открыли карты/души - могли выпасть вещи для алхимии
        self._packs_dirty = False                          # поиск прошёл (пометка «чисто» ставится внутри, если всё кончилось)
        return got

    def _claim_again(self, g, h, nick, labels):
        """Второй заход после освобождения места (карты/души/алхимия): разделы, где сумка кончилась. Один раз -
        если места снова нет, не крутимся: в сводку про сумку остаётся. Не открылось меню - один повторный заход
        (29.11 22:36: «сезонный» с красной точкой так и остался несобранным)."""
        got = 0
        self._bag_full = False
        self.log(f"сборщик: L2M {nick} - добираю разделы, где не хватило места: {', '.join(labels)}")
        pending = list(labels)
        for attempt in range(2):
            self.back(g, h, 4 if attempt else 3)
            lines = self.open_menu(g, h)
            done_now = []
            for label in pending:
                self.log.check_stop()
                if lines is None or getattr(self, "_bag_full", False):
                    break
                try:
                    got += self._claim_section(g, h, nick, label, lines)
                except SectionStop:
                    self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - закончили по вашему ответу")
                done_now.append(label)
                if label != pending[-1]:
                    self.back(g, h, 3, to_menu=True)
                    lines = self.menu_open(g, h) or self.open_menu(g, h)
            pending = [l for l in pending if l not in done_now]
            if not pending or getattr(self, "_bag_full", False):
                break
            self.log(f"сборщик: L2M {nick} - не добрал {', '.join(pending)}: меню не открылось - пробую ещё раз", level="warn")
        if pending:
            self.log(f"сборщик: L2M {nick} - не добрал: {', '.join(pending)} (меню не открылось или снова нет места)",
                     level="warn")
        elif not getattr(self, "_bag_full", False):        # места хватило - предупреждение про сумку снимаем
            notes = self.stats.get("notes", [])
            self.stats["notes"] = [n for n in notes if not (n.startswith("🎒") and nick in n)]
            self.log(f"сборщик: L2M {nick} - место освободилось, пропущенное забрано")
        return got

    def one(self, g, h, nick):
        self._retried, self._recovered = False, False
        self._one(g, h, nick)
        if self._recovered:                            # вошли с выбора персонажа - собираем этот аккаунт заново
            self._recovered, self._retried = False, True
            self.stats[g]["all"] -= 1
            self._one(g, h, nick)
            self._retried = False

    # ---------- проверка итога (слой 2 журнала шагов): только наблюдает и записывает, ничего не перенажимает ----------
    def _verify_on(self):
        try:
            base = getattr(self.log, "base", None)
            return isinstance(base, str) and not os.path.exists(os.path.join(base, "verify.off"))
        except Exception:
            return False

    def _verify(self, g, h, nick, what, ok, detail=""):
        """Вердикт по итогу шага/раздела: в журнал, в журнал шагов (с кадром окна при неудаче) и в stats["verify"]."""
        try:
            if not self._verify_on():
                return
            mark = "подтверждено" if ok else "НЕ подтверждено"
            self.log(f"проверка итога: {TITLE.get(g, g)} {nick} - {what}: {mark}" + (f" ({detail})" if detail else ""),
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
        """После разделов: меню заново - у пройденных разделов точка должна погаснуть. Открываем меню только если
        разделы были (иначе лишние секунды на каждом окне)."""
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
                    continue                                 # платные (магазин/аукцион) - точка может остаться законно
                if label in starved:
                    self._verify(g, h, nick, f"«{label}»", False, "отложено: сумка полна")
                elif label not in done:
                    self._verify(g, h, nick, f"«{label}»", False, "точка была, раздел не посещён")
                else:
                    self._verify(g, h, nick, f"«{label}»", label not in still,
                                 "точка погасла" if label not in still else "точка осталась после сбора")
                    if g == "l2m" and label == "почта" and label in still and not getattr(self, "_mail_second", False):
                        self._mail_retry = True               # ваше решение 06.12: вернуться к почте в конце окна
            for label in still:
                if label not in todo:
                    self._verify(g, h, nick, f"«{label}»", False, "точка появилась после сбора (в начале не видели)")
                    if g == "l2m" and label == "почта" and not getattr(self, "_mail_second", False):
                        self._mail_retry = True               # 07.12 Thyone: письмо пришло во время сбора - заберём в конце окна
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"проверка итога: меню не проверено ({e!r})", level="warn")
        finally:
            try:                                             # дальше шаги ждут мир (инвентарь RF жмётся сразу по значку)
                self.close_menu(g, h)
                self.back(g, h, 3)
                self._menu_up = False
            except Exception as e:
                if isinstance(e, Stopped):
                    raise

    def _verify_sleep(self, g, h, nick):
        """Окно после укладки должно спать: L2M - тёмный экран; RF/Vampir - спящий якорь или текст «Проведите…».
        06.12: движок RF после укладки сам сворачивает окно - кадр чёрный, это не «не спит»: тогда верим итогу укладки
        (движок дошёл до rf_done/rf_sleep), окно ради проверки не разворачиваем."""
        if not self._verify_on():
            return
        try:
            # 06.12 15:52 RF Hanniba: движок сворачивает окно асинхронно - is_min ещё False, а окно уже за экраном (кадр
            # чёрный, вырезка пустая). Свёрнутым считаем и окно, которое уже ушло за экран.
            x0, y0, w0, h0 = self.rect(h)
            gone = x0 <= -30000 or y0 <= -30000 or self.ctx.grab().crop(x0, y0, w0, h0) is None
            if not gone and not self.win.is_min(h):
                self.log.sleep(0.6)                          # сворачивание могло только начаться
                x0, y0, w0, h0 = self.rect(h)
                gone = x0 <= -30000 or y0 <= -30000
            if gone or self.win.is_min(h):
                ok = getattr(self, "_settle_ok", None)
                self._verify(g, h, nick, "окно уложено в сон", bool(ok),
                             "окно свёрнуто после укладки, укладка: " + ("дошла до сна" if ok else "не подтвердила сон"))
                return
            x, y, w, hh = self.rect(h)
            scr = self.ctx.grab()
            if g == "l2m":
                from . import l2m_diamonds as L2
                a = scr.crop(x, y, w, hh)
                ok = a is not None and L2.asleep(a)
                det = "экран тёмный" if ok else "экран не тёмный"
            else:
                gd = self.r.games[g]
                names = [n for n in self.SLEEP[g] if n in gd.anchors]
                n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
                ok = bool(n) or self.asleep_text(g, h)
                det = f"экран {n}" if n else ("текст сна" if ok else "спящий экран не узнан")
            self._verify(g, h, nick, "окно уложено в сон", ok, det)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"проверка итога: сон окна не проверен ({e!r})", level="warn")

    def _mail_again(self, g, h, nick):
        """Ваше решение 06.12 (1715: «В игре произошла ошибка. Попробуйте снова через несколько минут», письмо осталось):
        точка почты не погасла - в конце окна заходим в почту ещё раз и жмём «Получить все» (игра разрешает раз в минуту,
        поэтому ждём остаток минуты). Один раз на окно. Письма по одному не открываем."""
        self._mail_retry, self._mail_second = False, True
        got = 0
        try:
            wait = 62 - (time.time() - getattr(self, "_mail_t", 0))
            self.log(f"сборщик: L2M {nick} - почта не забралась (точка осталась) - захожу ещё раз"
                     + (f", жду {int(wait)} с (игра даёт «Получить все» раз в минуту)" if wait > 0 else ""))
            if wait > 0:
                self.log.sleep(wait)
            self.close_menu(g, h)
            self.back(g, h, 3)
            lines = self.open_menu(g, h)
            if not lines:
                self._verify(g, h, nick, "«почта» (второй заход)", False, "меню не открылось")
                return 0
            try:
                got = self._claim_section(g, h, nick, "почта", lines)
            except SectionStop:
                pass
            self._verify_menu(g, h, nick, ["почта"], {"почта"}, [])
            if got:
                got += self._open_packs(g, h, nick)         # из почты приходят карты/души
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"сборщик: L2M {nick} - второй заход в почту не удался ({e!r})", level="warn")
        return got

    def _hooks_for(self, g):
        """Autonomo: плагин игры с крючками прогона окна, если в config.ini [autonomo] <игра> = on. Иначе None -
        работает прежний _one. Сломанный плагин - None и предупреждение (прогон не падает)."""
        cache = self.__dict__.setdefault("_hooks_cache", {})
        if g in cache:
            return cache[g]
        hooks = None
        try:
            cfg = getattr(self.r, "cfg", None)
            on = cfg is not None and cfg.has_section("autonomo") and cfg.get("autonomo", g, fallback="off").strip() == "on"
            if on:
                from autonomo.plugins import discover
                base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                hooks = discover([os.path.join(base, "plugins")], log=self.log).get(g)
                self.log(f"сборщик: {TITLE.get(g, g)} - прогон окна по плагину Autonomo" if hooks else
                         f"сборщик: {TITLE.get(g, g)} - плагин Autonomo не найден, работаю по-старому", level="info" if hooks else "warn")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"сборщик: плагин Autonomo для {g} не загрузился ({e!r}) - работаю по-старому", level="warn")
            hooks = None
        cache[g] = hooks
        return hooks

    def _one(self, g, h, nick):
        hooks = self._hooks_for(g)
        if hooks is not None:
            from .routine import run_window
            return run_window(self, hooks, g, h, nick)
        self.cur_h = h                                 # для нажатий без явного окна (закрыть, ОК)
        self._dropped_now = False
        self._bag_full, self._nick = False, nick
        self._packs_dirty = False
        self._mail_retry, self._mail_second = False, False
        self._bag_free = None                          # свободных клеток по последнему чтению сумки (None - не знаем)
        self._menu_up = False
        self.stats.setdefault(g, {"ok": 0, "all": 0, "got": 0})
        self.stats[g]["all"] += 1
        try:
            # 29.11: окно осталось на результате алхимии - сначала довести его (тёмная анимация похожа на сон)
            if g == "l2m" and not self._alch_stuck(h):
                self.wake(g, h)
                self._alch_stuck(h)
            elif g != "l2m":
                self.wake(g, h)
            self.back(g, h, 4)                       # остался открытым раздел/окно - сначала в мир
            got = 0
            self._draw_done = False
            done = set()
            if g == "l2m" and not getattr(self, "only", None) and (self.on(g, "cards") or self.on(g, "souls")) \
                    and self._bag_tight(nick):
                # 29.11 23:12: в прошлый раз сумка была забита - сначала карты и души (освобождают место), потом магазин и разделы
                self.log(f"сборщик: L2M {nick} - сумка в прошлый раз была почти полна: сначала карты и души")
                got += self._open_packs(g, h, nick)
            if g == "l2m" and self.on(g, "shop"):
                try:
                    self.l2m_shop(h, nick)
                except SectionStop:
                    self.log(f"сборщик: L2M {nick} магазин - закончили по вашему ответу")
                    self.back(g, h, 3)
                only = getattr(self, "only", None)
                if only and only[1] == "shop":            # проверка одного навыка - остальное не трогаем
                    self.stats[g]["ok"] += 1
                    return
            only = getattr(self, "only", None)
            if g == "l2m" and only and only[1] == "alchemy":
                try:
                    got += self.l2m_alchemy(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                self.stats[g]["ok"] += 1
                return
            if g == "rf" and only and only[1] == "dismantle":      # проверка одного навыка из трея
                got += self.rf_dismantle(h, nick)
                self.stats[g]["ok"] += 1
                return
            if g == "vampir" and only and only[1] in ("chests", "dismantle"):   # проверка одного навыка из трея
                got += self.vampir_bag(h, nick)
                self.stats[g]["ok"] += 1
                return
            if g == "l2m" and only and only[1] in ("cards", "souls"):   # проверка одного навыка
                got += self._cards_safe(h, nick, (self.CARDS,) if only[1] == "cards" else (self.SOULS,))
                self.stats[g]["ok"] += 1
                return
            if g == "rf" and only and only[1] == "events":       # проверка одного навыка: меню не трогаем
                got += self.rf_event_bar(h, nick)
                self.stats[g]["ok"] += 1
                return
            if g == "rf":
                if self.on("rf", "events"):
                    got += self.rf_event_bar(h, nick)
                done.add("событие")
            starved = []                                    # разделы, где не хватило места в сумке
            lines = self.open_menu(g, h)
            todo = self.dotted(g, h, lines) if lines else []
            self.log(f"сборщик: {TITLE[g]} {nick} - красные точки в меню: {', '.join(todo) or 'нет'}")
            if lines and not todo and (getattr(self, "only", None) or self.mode == "learn"):
                # разбор «точек нет»: полный снимок меню + что прочитано (подписи) и что найдено (точки)
                want = tuple(l for l in VISIT[g] + PAID[g] if self.label_on(g, l))
                seen = [(c[3], int(c[1]), int(c[2])) for c in self.phrase(lines, want)]
                x, y, w, hh = self.rect(h)
                a = self.ctx.grab().crop(x, y, w, hh)
                dots = [(int(dx), int(dy)) for dx, dy, _ in (reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else [])]
                self.trace("меню_без_точек", lines, lossless=True)
                self.log(f"сборщик: разбор меню - ищу {want}, подписи прочитаны: {seen or 'ни одной'}; "
                         f"красные точки (в окне): {dots[:12]}", level="warn")
            can_free = g == "l2m" and (self.on(g, "cards") or self.on(g, "souls") or self.on(g, "alchemy"))
            for label in todo:
                self.log.check_stop()
                if label in done:
                    continue
                if can_free and getattr(self, "_bag_full", False):
                    # 29.11 (ваше правило): сумка полна - не ходим по остальным разделам впустую, сразу освобождаем место
                    rest = [l for l in todo if l not in done and l not in starved]
                    starved.extend(rest)
                    self.log(f"сборщик: L2M {nick} - сумка полна: остальные разделы ({', '.join(rest)}) отложены, "
                             "сначала освобождаю место")
                    break
                done.add(label)
                try:
                    if label in PAID[g]:                       # меню уже открыто - сценарий жмёт значок в нём
                        getattr(self, f"paid_{g}")(h, nick, only=label, lines=lines)
                        continue
                    got += self._claim_section(g, h, nick, label, lines)
                except SectionStop:
                    self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - закончили по вашему ответу")
                if getattr(self, "_bag_full", False) and label not in starved:
                    starved.append(label)                   # сумка кончилась на этом разделе - вернёмся после освобождения места
                if not [l for l in todo if l not in done]:
                    break                                   # разделов больше нет - меню заново не открываем
                if can_free and getattr(self, "_bag_full", False):
                    continue                                # следующий проход цикла отложит остальное; меню не листаем
                self.back(g, h, 3, to_menu=True)
                lines = self.menu_open(g, h) or self.open_menu(g, h)   # следующий раздел - из меню (свежий снимок)
                if lines is None:
                    break
            self._verify_menu(g, h, nick, todo, done, starved)   # слой 2: погасли ли точки у пройденных разделов
            # 29.11 (ваше правило): «нет места в сумке» - не бросаем, а открываем карты/души и гоняем алхимию (освобождает
            # места), потом добираем разделы, где места не хватило
            if g == "l2m" and getattr(self, "_bag_full", False) and (
                    self.on(g, "cards") or self.on(g, "souls") or self.on(g, "alchemy")):
                self.log(f"сборщик: L2M {nick} - сумка полна: сначала карты/души и алхимия (освободят место), "
                         "потом доберу пропущенное")
                self.close_menu(g, h)
                self.back(g, h, 3)
                # флаг снимаем ПОСЛЕ выхода в мир: на открытом разделе (сезонный, аукцион) постоянно висит текст
                # «сумка переполнена» и тут же поднимал флаг снова - карты, души и алхимия пропускались (29.11 18:56)
                self._bag_full = False
                recovering = True
            else:
                recovering = False
            # карты - последними: в бонусах и сезонном пропуске их тоже дают (так открываются за один проход)
            def _alch_run():
                try:
                    return self.l2m_alchemy(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                    return 0
            # 29.11 22:21 (ваш ответ): при ПОЛНОМ инвентаре алхимию начать нельзя, души и карты работают всегда -
            # сначала они (место), потом алхимия, потом добор разделов
            if g == "l2m":
                got += self._open_packs(g, h, nick)
            if g == "l2m" and self.on(g, "alchemy"):
                got += _alch_run()
            if g == "l2m" and recovering and starved:
                again = self._claim_again(g, h, nick, starved)
                got += again
                if again:                                   # добранное (почта, бонусы, пропуск) тоже даёт карты и души - открываем
                    got += self._open_packs(g, h, nick)
            if g == "l2m" and recovering and self.on(g, "shop") and not self.shop_done(nick) \
                    and not getattr(self, "_bag_full", False):
                # 29.11 23:00: магазин шёл при полной сумке - покупки не прошли и не отмечены; место освободили - повторяем
                self.log(f"сборщик: L2M {nick} - место освободилось: повторяю магазин (покупки при полной сумке не прошли)")
                try:
                    self.close_menu(g, h)
                    self.back(g, h, 4)
                    got += self.l2m_shop(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
            if g == "l2m" and getattr(self, "_mail_retry", False) and not (only and only[1] not in ("morning",)):
                got += self._mail_again(g, h, nick)
            if g == "l2m":
                self._bag_state_put(nick, full_hit=bool(recovering))
            if g == "rf" and not (only and only[1] not in ("morning",)):
                try:
                    got += self.rf_dismantle(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(f"сборщик: RF {nick} - инвентарь: сбой {e!r}", level="warn")
            if g == "vampir" and not (only and only[1] not in ("morning",)):
                try:
                    got += self.vampir_bag(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(f"сборщик: Vampir {nick} - сумка: сбой {e!r}", level="warn")
            try:                                            # панель алмазов видна только в мире - выходим из меню/раздела
                self.close_menu(g, h)
                self.back(g, h, 4)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
            only_ = getattr(self, "only", None)
            if not (only_ and only_[1] != "morning"):        # проверка одного навыка - алмазы не читаем
                self._diamonds_after(g, h, nick)             # алмазы окна - в таблицу (аукцион и награды их меняют)
            self.stats[g]["got"] += got
            self.stats[g]["ok"] += 1
            if not getattr(self, "only", None) or self.only[1] == "morning":
                self.day_mark(g, nick)                      # окно прогнано в эти игровые сутки
            self.log(f"сборщик: {TITLE[g]} {nick} - готово, нажато «получить/забрать»: {got}")
        except ClientDropped:
            if getattr(self, "_recovered", False):
                return
            self.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: вылет клиента - окно поднимется само")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            shot = self.log.shot(self.ctx.grab(), f"collector_fail_{g}")
            self.log(f"сборщик: {TITLE[g]} {nick} - ошибка {e!r}", level="error", shot=shot)
            self.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: ошибка, снимок в журнале")
        finally:
            if getattr(self, "_dropped_now", False):
                self._dropped_now = False         # клиента выбило: закрывать/укладывать нечего
            else:
                self.close_menu(g, h)
                self.back(g, h, 4)
                only_ = getattr(self, "only", None)
                if not (only_ and only_[1] != "morning"):    # проверка одного навыка из трея: окно оставляем как есть (30.11)
                    try:
                        if g == "l2m":
                            lost_d = self.r.__dict__.setdefault("_l2m_lost", {})
                            if lost_d.get(h):                # расписание кончилось (увидели при пробуждении) - запускаем из этого окна
                                lost_d[h] = False
                                try:
                                    if not self.l2m_restart_schedule(h, nick):
                                        self.log(f"сборщик: L2M {nick} - запустить расписание не вышло, нужна ручная проверка", level="warn")
                                except Exception as e_:
                                    if isinstance(e_, Stopped):
                                        raise
                                    self.log(f"сборщик: L2M {nick} - расписание не запущено: {e_!r}", level="warn")
                            self.r.l2m_sleep_if_awake(h, resched=lambda: self.l2m_restart_schedule(h, nick))     # L2M: сразу режим экономии энергии (проверка темноты внутри)
                        elif g == "rf" and h in self.__dict__.get("_rf_sched_over", set()):
                            # 06.12 15:53 RF Brinisbar (вы: «в сон не кинули»): расписание кончилось (было окно итогов), а
                            # укладка увидела «В режиме ожидания» (это сон БЕЗ автобоя) и сочла окно готовым. Если были итоги -
                            # будим и проводим окно обычным путём агента: меню -> расписание -> «Начать» -> сон.
                            self._rf_sched_over.discard(h)
                            self.log(f"сборщик: RF {nick} - расписание закончилось (было окно итогов) - запускаю заново")
                            self.wake(g, h)
                            ok_, _ = self.r.run_client(g, h, 1)
                            self._settle_ok = ok_
                            self._verify(g, h, nick, "расписание RF запущено заново", bool(ok_),
                                         "движок прошёл до конца" if ok_ else "движок не дошёл до конца")
                        else:
                            self._settle_ok = self.r.settle_window(g, h)   # RF/Vampir: обычным путём агента - расписание/поддержка + сон
                        self._verify_sleep(g, h, nick)       # слой 2: окно правда спит (только запись)
                        self.r.park(g, h)                    # 05.12: окно отработало и спит - сразу сворачиваем (раньше все висели развёрнутыми до конца прогона и лагали)
                    except Exception as e:
                        if isinstance(e, Stopped):
                            raise
                        self.log(f"сборщик: окно {h} не уложено ({e!r})", level="warn")

    # ---------- Офлайн-кач: отправить окна в офлайн самому (кнопки - по вашим скриншотам) ----------
    # RF: меню ≡ -> «Вне сети» -> окно «Выйти из игры?» (время «Время режима вне игры 12:56:24») -> «Режим вне игры»
    # Vampir: кнопка «Автономный режим» -> окно («Осталось 4 ч. 54 мин.») -> «Включить автономный режим»
    # L2M: экран экономии энергии («Осталось 9 ч. 18 мин.») -> «Игра без подключения к сети» (+ подтверждение)
    # НИКОГДА не жмём «Да»/«Выход»/«Выйти» - только эти точные надписи; пока навык учится - каждое нажатие на ваше одобрение.
    OFF_OPEN = {"rf": ("вне сети",), "vampir": ("автономный режим",), "l2m": ("игра без подключения к сети",)}
    OFF_GO = {"rf": ("режим вне игры",), "vampir": ("включить автономный режим",), "l2m": ("игра без подключения к сети",)}
    OFF_DIALOG = {"rf": ("выйти из игры",), "vampir": ("автономн",), "l2m": ("без подключения",)}
    # последнее подтверждение (по записям показом 28.11): RF - «Начать сейчас» в окне «Скоро начнется режим вне игры!»
    OFF_CONFIRM = {"rf": ("начать сейчас",), "vampir": ("подтвердить", "ок", "ok"), "l2m": ("ок", "ok", "подтвердить")}

    def _left_from(self, lines):
        from .offline import OfflineWatch
        return OfflineWatch.parse_left(OfflineWatch, self.full_text(lines))

    def _k(self, h):
        pace = getattr(self.ctx, "pace", None)
        return pace.factor(h) if pace else 1.0

    # ---------- настоящий остаток офлайна: читаем раз в утро (RF и Vampir, у L2M его читает укладка в экономию) ----------
    def read_left_all(self, accounts, save):
        """Утренний цикл закончен: по каждому окну RF и Vampir читаем остаток офлайна и сохраняем (приложение вместо «≈8 ч»
        покажет настоящую цифру). Vampir: остаток на экране экономии (из сна не будим). RF: остаток только в окне «Выйти из
        игры?» - открываем крестиком, читаем и закрываем «Отмена» (ничего не подтверждаем). accounts: g -> [(ник, окно)]."""
        self.mode, self.tracing, self.stats = "auto", False, {}
        got = 0
        for g in ("rf", "vampir"):
            for nick, h in accounts.get(g, []):
                self.log.check_stop()
                left = None
                try:
                    left = self._left_rf(h, nick) if g == "rf" else self._left_vampir(h, nick)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(f"запас офлайна: {TITLE[g]} {nick} - сбой чтения {e!r}", level="warn")
                if left:
                    save(g, nick, left)
                    got += 1
                    self.log(f"офлайн-кач: {TITLE[g]} {nick} - запас офлайна {left // 60} ч {left % 60} мин (утреннее чтение)")
                try:
                    self.r.park(g, h)
                except Exception:
                    pass
        return got

    def _left_vampir(self, h, nick):
        g = "vampir"
        self.cur_h = h
        if not self.win.activate(h):
            return None
        self.log.sleep(0.8)
        lines = self.words(g, h)
        left = self._left_from(lines)
        if not left:
            self.log(f"запас офлайна: Vampir {nick} - на экране нет «Осталось ...»; вижу: {self.full_text(lines)[:160]}",
                     level="warn")
        return left

    def _left_rf(self, h, nick):
        g, where = "rf", "RF офлайн"
        self.cur_h = h
        if not self.win.activate(h):
            return None
        self.log.sleep(0.8)
        x, y, w, hh = self.rect(h)
        self.click(x + w - 34, y + 18, f"RF {nick}: крестик окна (читаю остаток офлайна)", g, h, where, "крестик окна", "offline")
        dlg = None
        for _ in range(int(6 * self._k(h)) + 4):
            self.log.sleep(1.0)
            if not self.win.exists(h):
                return None
            dlg = self.words(g, h)
            if self.phrase(dlg, self.OFF_GO[g], exact=True):
                break
        if not (dlg and self.phrase(dlg, self.OFF_GO[g], exact=True)):
            self.log(f"запас офлайна: RF {nick} - после крестика нет окна «Режим вне игры»; вижу: "
                     f"{self.full_text(dlg or [])[:160]}", level="warn")
            return None
        left = self._left_from(dlg)
        if not left:
            # 07.12: текст окна прочитался, а время справа от «Время режима вне игры» - нет («...вне игры 8 нет»): белые цифры
            # на тёмной плашке. Дочитываем только этот кусок, крупнее
            try:
                ln = next((ws for t, ws in dlg if "вне игры" in t and "время" in t), None)
                if ln:
                    lx1 = max(wd["x"] + wd["w"] for wd in ln)
                    ly0 = min(wd["y"] for wd in ln)
                    ly1 = max(wd["y"] + wd["h"] for wd in ln)
                    lw = lx1 - min(wd["x"] for wd in ln)
                    pad = (ly1 - ly0) * 0.6
                    reg = ((lx1 - x) / w, (ly0 - pad - y) / hh, (lx1 + lw * 0.8 - x) / w, (ly1 + pad - y) / hh)
                    tt = self.full_text(self.words(g, h, region=reg, scale=3))
                    m_ = re.search(r"(\d{1,2})\s?[:.]\s?(\d{2})\s?[:.]\s?(\d{2})", tt)
                    if m_:
                        left = int(m_.group(1)) * 60 + int(m_.group(2))
                        self.log(f"запас офлайна: RF {nick} - время дочитано отдельно: {m_.group(0)}")
            except Exception as e_:
                if isinstance(e_, Stopped):
                    raise
        if not left:
            self.log(f"запас офлайна: RF {nick} - время в окне не прочитано; вижу: {self.full_text(dlg)[:200]}", level="warn")
        # 06.12 (ваш кадр): в окне «Выйти из игры?» кнопки «Нет» / «Да» / «Режим вне игры» - «Отмена» там нет, а прежний
        # запасной путь (back) мог промахнуться рядом с «Да» (выход из игры). Жмём только «Нет» или «Отмена»; нет их -
        # крестик самого окна-вопроса справа вверху. «Да» и «Режим вне игры» не трогаем никогда.
        cancel = [c for c in self.phrase(dlg, ("нет", "отмена"), exact=True) if self._is_button(c[0])]
        if cancel:
            c = sorted(cancel, key=lambda c: (-c[2], c[1]))[0]        # нижняя строка кнопок, самая левая
            self.click(c[1], c[2], f"RF {nick}: «{c[3].capitalize()}» (остаток прочитан, из игры не выхожу)")
        else:
            self.log(f"запас офлайна: RF {nick} - в окне нет «Нет»/«Отмена», закрываю крестиком окна-вопроса", level="warn")
            self.click(x + w * 0.676, y + hh * 0.315, f"RF {nick}: крестик окна «Выйти из игры?»")
        self.log.sleep(1.0)
        if self.win.exists(h) and self.phrase(self.words(g, h), self.OFF_GO[g], exact=True):
            self.log(f"запас офлайна: RF {nick} - окно «Режим вне игры» не закрылось", level="warn")
        return left

    def send_offline(self, g, h, nick, offline_set):
        """Одно окно - в офлайн. True - окно закрылось (игра ушла фармить без окна), офлайн записан с точным временем."""
        where = f"{TITLE[g]} офлайн"
        self.cur_h = h
        # из сна НЕ будим (так показано в записях): кнопки офлайна есть прямо на экране сна.
        # Но окно - на передний план (без пробуждения): иначе читаем то, что лежит поверх игры
        if not self.win.activate(h):
            self.log(f"сборщик: {TITLE[g]} {nick} - окно не вышло на передний план, офлайн пропускаю", level="warn")
            return False
        self.log.sleep(0.4)
        x, y, w, hh = self.rect(h)
        lines = []
        if g == "l2m":
            self.r.l2m_sleep_if_awake(h)                 # кнопка - на экране экономии энергии (спящее не трогаем)
            lines = self.words(g, h)
        elif g == "vampir":
            lines = self.words(g, h)
        if g == "rf":
            # RF: крестик окна (как в записи) - игра перехватывает закрытие и спрашивает «Выйти из игры?»
            self.log(f"сборщик: RF {nick} - крестик окна → жду вопрос «Выйти из игры?»")
            # именно НАЖАТИЕ крестика (как в записи): на системную команду «закрыть» игра закрывается без вопроса
            # (28.11 RF Hanniba так закрылась). Место крестика - по записи: 34 px от правого края рамки, 18 px от верха
            self.click(x + w - 34, y + 18, f"RF {nick}: крестик окна (офлайн)", g, h, where, "крестик окна", "offline")
            dlg0 = None
            for _ in range(int(6 * self._k(h)) + 4):
                self.log.sleep(1.0)
                if not self.win.exists(h):
                    break
                dlg0 = self.words(g, h)
                if self.phrase(dlg0, self.OFF_GO[g], exact=True):
                    break
            if not self.win.exists(h):
                self.log(f"сборщик: RF {nick} - окно закрылось БЕЗ вопроса про режим вне игры (офлайн не включён) - "
                         "агент перезапустит окно по расписанию", level="error")
                self.notify(f"⚠️ RF {nick}: окно закрылось без режима вне игры - офлайн не включён")
                return False
            if not (dlg0 and self.phrase(dlg0, self.OFF_GO[g], exact=True)):
                self.trace("нет_режим_вне_игры", dlg0 or [])
                self.log(f"сборщик: RF {nick} - после крестика нет «Режим вне игры» (след сохранён)", level="warn")
                return False
            lines = dlg0
        hit = [] if g == "rf" else self.phrase(lines, self.OFF_OPEN[g], exact=True)
        if g != "rf" and not hit:
            self.trace(f"нет_{self.OFF_OPEN[g][0]}", lines)
            self.log(f"сборщик: {TITLE[g]} {nick} - кнопку «{self.OFF_OPEN[g][0]}» не нашёл (след сохранён)", level="warn")
            return False
        dy = ICON_DY[g] * hh if g == "rf" else 0          # в меню RF жмём значок над подписью
        if g != "rf" and not self.click(hit[0][1], hit[0][2] - dy, f"{TITLE[g]} {nick}: «{self.OFF_OPEN[g][0]}»", g, h, where,
                          self.OFF_OPEN[g][0], "offline"):
            self.back(g, h, 3)
            return False
        left, dlg = None, None
        for i in range(6):                                 # окно офлайна (и время в нём)
            if g == "rf" and i == 0:
                dlg = lines                                # у RF окно уже открыто крестиком
            else:
                self.log.sleep(0.8)
                dlg = self.words(g, h)
            txt = self.full_text(dlg)
            if any(k in txt for k in self.OFF_DIALOG[g]):
                left = self._left_from(dlg) or left
                if left:
                    break
        if g == "l2m" and left is None:
            left = self._left_from(lines)                  # у L2M время - на самом экране экономии
        # L2M: кнопка одна и та же (уже нажата) - дальше только возможное подтверждение
        go = None if g == "l2m" else self.phrase(dlg or [], self.OFF_GO[g], exact=True)
        if go:
            go = sorted(go, key=lambda c: -c[2])[0]        # кнопка внизу окна, а не текст в описании
            if not self.click(go[1], go[2], f"{TITLE[g]} {nick}: «{self.OFF_GO[g][0]}»"
                              + (f" (запас {left // 60} ч {left % 60} мин)" if left else ""), g, h, where,
                              self.OFF_GO[g][0], "offline"):
                self.back(g, h, 3)
                return False
        # подтверждение (если игра спросит): только «Подтвердить/ОК», и только в окне про офлайн
        for _ in range(int(4 * self._k(h)) + 2):
            self.log.sleep(1.0)
            if not self.win.exists(h):
                break
            l2 = self.words(g, h)
            t2 = self.full_text(l2)
            conf = self.phrase(l2, self.OFF_CONFIRM[g], exact=True)
            if conf and any(k in t2 for k in self.OFF_DIALOG[g] + ("вне игры", "офлайн", "автономн")):
                c = sorted(conf, key=lambda c: -c[2])[0]  # кнопка внизу окна
                self.click(c[1], c[2], f"{TITLE[g]} {nick}: «{self.OFF_CONFIRM[g][0]}» - подтверждаю уход в офлайн",
                           g, h, where, "подтвердить офлайн", "offline")
        t0 = time.time()
        while time.time() - t0 < 40 and self.win.exists(h):
            self.log.sleep(1.0)
        if self.win.exists(h):
            shot = self.log.shot(self.ctx.grab(), f"offline_not_closed_{g}")
            self.log(f"сборщик: {TITLE[g]} {nick} - окно не закрылось после ухода в офлайн - снимок", level="warn", shot=shot)
            return False
        offline_set(g, nick, left)
        self.log(f"сборщик: {TITLE[g]} {nick} - ушёл в офлайн" + (f" на {left // 60} ч {left % 60} мин" if left else ""))
        return True

    # шаги, без которых окно не уйдёт в офлайн (подтверждение у Vampir - не всегда): по расписанию ночью
    # отвечать некому - если хоть один не выучен (2 ваших «да»), окно не трогаем вовсе, а не бросаем на полпути
    OFF_NEED = {"l2m": ("игра без подключения к сети", "подтвердить офлайн"),
                "vampir": ("автономный режим", "включить автономный режим"),
                "rf": ("крестик окна", "режим вне игры", "подтвердить офлайн")}

    def offline_unlearned(self, g):
        m = self.mem()
        return [lb for lb in self.OFF_NEED[g] if not self.learned(m.get(f"{g}|{TITLE[g]} офлайн|{lb}"))]

    def send_offline_all(self, offline_set, accounts, only=None, pick=None, unattended=False):
        """Все открытые окна - в офлайн по очереди (RF, Vampir, L2M в порядке очереди). accounts: g -> [(ник, окно)]."""
        lv = self.level()
        self.mode = "auto" if lv == "auto" or unattended else "learn"   # по расписанию - без вопросов
        self.tracing = lv != "auto"
        self.stats = {}
        done, fail, notopen, unlearned = [], [], [], []
        if pick:                                          # выбранные аккаунты (кнопка в строке / правило расписания)
            want = {(g, n) for g, n in pick}
            have = {(g, n) for g in accounts for n, _ in accounts[g]}
            notopen = [f"{TITLE.get(g, g)} {n}" for g, n in pick if (g, n) not in have]
            accounts = {g: [(n, h) for n, h in accounts.get(g, []) if (g, n) in want] for g in accounts}
        if not any(accounts.get(g) for g in GAMES_ORDER) and not notopen:
            self.log("офлайн-кач: открытых окон включённых аккаунтов нет - отправлять нечего")
            self.offline_last = {"at": time.strftime("%H:%M"), "text": "открытых окон не было"}
            self.notify("💤 Офлайн-кач: открытых окон нет - отправлять нечего")
            return 0, 0, "открытых окон нет"
        self.log("=== ОФЛАЙН-КАЧ: отправляю окна в офлайн ===")
        if only:                                          # проверка на одном окне (трей), с плёнкой
            og, onick = only
            accounts = {og: [(n, h) for n, h in accounts.get(og, []) if onick in (n, self.r.acc_name(og, h))]}
            if not accounts[og]:
                self.notify(f"🧪 Офлайн: окно {onick} не найдено среди открытых включённых аккаунтов")
                return 0, 0, f"окно {onick} не найдено"
        for g in GAMES_ORDER:
            for nick, h in accounts.get(g, []):
                self.log.check_stop()
                lg = self.level(g)                       # уровень доверия именно этой игры (а не общий)
                if lg == "off" and not only:
                    self.log(f"сборщик: {TITLE[g]} {nick} - игра выключена в приложении, офлайн пропускаю")
                    continue
                self.mode = "auto" if unattended or lg == "auto" else "learn"
                self.tracing = self.mode == "learn"
                if self.mode == "auto" and self.offline_unlearned(g):
                    miss = self.offline_unlearned(g)
                    self.log(f"сборщик: {TITLE[g]} {nick} - офлайн ещё не выучен ({', '.join(miss)}), "
                             "по расписанию не трогаю")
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
                    self.log(f"сборщик: {TITLE[g]} {nick} - офлайн: ошибка {e!r}", level="error")
                finally:
                    self.film = None
                    if film:
                        film.stop()
        alln = len(done) + len(fail) + len(notopen) + len(unlearned)
        text = (f"💤 Офлайн-кач · {len(done)}/{alln}" + (" (по расписанию)" if unattended else "")
                + ("\n\nушли: " + ", ".join(done) if done else "") + ("\n❌ не вышло: " + ", ".join(fail) if fail else "")
                + ("\n🚪 окно не открыто: " + ", ".join(notopen) if notopen else "")
                + ("\n🎓 не выучено (сначала отправьте вручную и подтвердите 2 раза): " + ", ".join(unlearned)
                   if unlearned else ""))
        self.notify(text)
        self.offline_last = {"at": time.strftime("%H:%M"),
                             "text": f"ушли {len(done)} из {alln}" + (" (расписание)" if unattended else "")}
        return len(done), alln, text.replace("\n", "; ")

    def run(self, only=None, picks=None, force=False):
        """only = (игра, навык, ник) - проверить один навык на одном окне (трей «Проверить навык на одном окне»).
        picks = [(игра, ник), ...] - прогон выбранных окон из приложения, по порядку «Очереди»; окно, уже прогнанное в эти
        игровые сутки, пропускается, если не force («Всё равно» в приложении)."""
        t0 = time.time()
        try:
            if self._steps():
                self._steps().reset()                # новая папка журнала шагов на каждый прогон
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
        self.dropped = []                            # вылетевшие за прогон окна: [(игра, ник)] - поднимет проверка
        self.only = only
        pick_set = {(g_, n_) for g_, n_ in picks} if picks else None
        skipped = []
        self.load_scenarios()
        lvls = self.game_levels()
        if all(v == "off" for v in lvls.values()):
            self.log("Сборщик наград: нет навыков для запуска (все выключены или не в режиме «Сам» для запуска по расписанию)")
            return 0, 0, "выключен в приложении"
        self.game_lv = lvls
        self.mode = "learn" if any(v not in ("off", "auto") for v in lvls.values()) else "auto"
        self.load_skills()
        self.tracing = self.mode == "learn"          # пока учится - подробный след каждого шага (снимок + текст)
        self.log(f"=== СБОРЩИК НАГРАД начат ({'сам' if self.mode == 'auto' else 'обучение: каждое новое действие - вопрос в приложении'})"
                 + (f", {'утренний прогон' if only[1] == 'morning' else 'проверка навыка «' + only[1] + '»'} на окне {only[2]}" if only else "") + " ===")
        if self.mode == "learn":
            self.notify("🎁 Сборщик наград: режим обучения - вопросы приходят в приложение (ПК → Пульт). "
                        "Выученное (2 ваших «да») дальше делает сам.")
        for g in self.scen_order():
            if not any(self.on(g, sk["id"]) for sk in SKILLS if sk["game"] == g and not sk.get("system")):
                self.log(f"сборщик: {TITLE[g]} - все навыки выключены в приложении, пропускаю")
                continue
            lg = lvls.get(g, "suggest")
            if lg == "off":
                self.log(f"сборщик: {TITLE[g]} - выключен в приложении (ИИ-агенты → Сборщик: {TITLE[g]}), пропускаю")
                continue
            self.mode = "auto" if lg == "auto" else "learn"          # у каждой игры свой режим
            self.tracing = self.mode == "learn"
            ws = list(self.r.raw_clients(g))
            if g == "l2m":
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
                        self.log(f"сборщик: {TITLE[g]} {nm} - уже прогнан в эти игровые сутки ({when}), пропускаю")
                        skipped.append(f"{nm} (уже был в {when})")
                        continue
                film = None
                if only:                                  # проверка навыка: плёнка прогона для разбора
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
        if pick_set:                                         # выбрали, а окна нет (закрыто / ник не совпал)
            for g_, n_ in sorted(pick_set):
                self.log(f"сборщик: {TITLE.get(g_, g_)} {n_} - окно не найдено среди открытых, пропускаю", level="warn")
                skipped.append(f"{n_} (окно не открыто)")
        if skipped:
            self.stats.setdefault("notes", []).append("⏭ пропущено: " + ", ".join(skipped))
        secs = int(time.time() - t0)
        try:                                                 # куда ушло время прогона (для ускорения)
            tm = self.log.tm
            parts = [f"{k} {v[0]:.0f} с ({v[1]})" for k, v in sorted(tm.items(), key=lambda kv: -kv[1][0])]
            other = max(0.0, (time.time() - t0) - sum(v[0] for v in tm.values()))
            self.log(f"сборщик: тайминг прогона {secs} с: " + "; ".join(parts) + f"; снимки/расчёты/прочее {other:.0f} с")
            rep = self.sampler.stop() if getattr(self, 'sampler', None) else None
            if rep:
                self.log("сборщик: профиль прогона, строки (где стоял поток): " + rep[0])
                self.log("сборщик: профиль прогона, функции (доля времени внутри): " + rep[1])
        except Exception:
            pass
        try:                                                 # сравнение с прошлыми прогонами: стало хуже после правки?
            from . import runwatch
            accounts = sum(s_["all"] for g_, s_ in self.stats.items() if g_ in GAMES_ORDER)
            warns = 0                                        # предупреждения считает журнал; здесь - только «не отреагировала»
            kind = "picks" if picks else ("only" if only else "full")
            notes_w = runwatch.record(os.path.join(os.path.dirname(self.mem_path), "run_history.json"),
                                      {"secs": secs, "accounts": accounts, "noreact": self.stats.get("noreact", 0),
                                       "warns": warns}, kind)
            for n_ in notes_w:
                self.log(f"сборщик: сравнение с прошлыми прогонами - {n_}", level="warn")
                self.stats.setdefault("notes", []).append("📉 " + n_)
        except Exception:
            pass
        lines = []
        for g in GAMES_ORDER:
            s = self.stats.get(g)
            if s:
                lines.append(f"{'✅' if s['ok'] == s['all'] else '❌'} {TITLE[g]} {s['ok']}/{s['all']} · забрано {s['got']}")
        paid = [re.sub(r"\s*\(цена не прочитана\)", "", x) for x in self.stats.get("paid", [])
                if "алхимия (предметы исчезнут)" not in x]      # алхимия - в своём блоке ниже
        alch = self.stats.get("alch", {})
        alch_lines = []
        for nk, d in alch.items():
            sl = d.get("slots") or []
            res = "; ".join(f"{i + 1}) {w or 'название не прочитано'}" for i, w in enumerate(d["won"]))
            slots = ", ".join(str(x or "?") for x in sl)
            alch_lines.append(f"⚗ {nk}: круток {d['tries']}" + (f", слоты {slots}" if sl else "") + f" - {res}")
        notes = self.stats.get("notes", [])
        ansc = self.stats.get("answers", {})
        if ansc:
            notes = [", ".join(f"{self.ANS_TEXT.get(k, k)} {v}" for k, v in ansc.items()) + " - ваши ответы"] + notes
        try:                                                  # алмазы, которые не ушли (приложение молчало) - досылаем до отчёта
            sent_, left_ = self.r.flush_pending_diamonds()
            if left_:
                self.stats.setdefault("notes", []).append(f"алмазы: {left_} окон не отправлено - приложение не отвечает")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        sus_block = ""
        try:                                                  # слой 3: что требует внимания (по журналу шагов и проверкам)
            from . import steplog as _sl
            sus, sus_path = _sl.summarize(self._steps()) if self._verify_on() else ([], None)
            sus_block = ("\n\n🔎 Требует внимания:\n• " + "\n• ".join(sus)) if sus else ""
            if sus_path:
                self.log(f"сборщик: итог прогона - подозрительное: {len(sus)} (список с кадрами: {sus_path})")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        text = (f"🎁 Сбор наград · {secs // 60} мин {secs % 60:02d} с\n\n" + "\n".join(lines)
                + ("\n\n" + "\n".join(alch_lines) if alch_lines else "")
                + ("\n\n💰 Покупки за адены:\n💰 " + "\n💰 ".join(paid) if paid else "") + ("\n\n⚠️ " + "\n⚠️ ".join(notes) if notes else "") + sus_block)
        if picks and getattr(self, "unattended", False) and not lines and not paid and not ansc:
            self.log("сборщик: ничего не прогонялось - в Telegram не пишу")      # без спама от умной очереди
        else:
            self.notify(text)
        self.log(f"=== СБОРЩИК НАГРАД закончен за {secs} с ===")
        try:
            if self._steps():
                self._steps().stop()
        except Exception:
            pass
        if getattr(self, "crew", None):
            self.crew.after_run(t0)                          # разборщик логов: отчёт по прогону
        ok = sum(s["ok"] for g, s in self.stats.items() if g in GAMES_ORDER)
        tot = sum(s["all"] for g, s in self.stats.items() if g in GAMES_ORDER)
        return ok, tot, text.replace("\n", "; ")
