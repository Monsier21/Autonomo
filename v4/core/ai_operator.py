"""AI agent "Operator": what to do on an unfamiliar game screen (not recognised by picture or by text).

Safety (code, not the neural network's conscience):
  * ONLY buttons from the whitelist may be pressed (OK, Close, Accept, Continue, Resurrect...).
  * "Confirm/Yes/Receive..." - only if the whole screen has no words about spending, price, items, upgrading,
    exchange, deletion, exit. If such words exist - only "Cancel/No/Close" are allowed.
  * Esc is not pressed in games (it opens the game menu with "Exit").
Learning:
  * Your answers from the app ("Suggest" level) - at once memory for this screen.
  * A "screen text -> button" rule is saved in the app when the press helped (within 30 s the agent recognised
    the next screen); the rule starts working by itself after 2 successful uses. Everything is visible and removable in
    the app ("What we learned").
  * The screen's feature is two different text lines (screens are easily confused by a single short line).
  * A press after which the window crashed is remembered as a mistake and goes into the neural network's prompt.
"""
import json
import os
import re
import time

from .layout import LOG_TITLE
from .ai import AiAgent, dhash, thumb_b64

# only these buttons may be pressed (the whole button text, case-insensitive)
ALLOW = ("ок", "ok", "закрыть", "принять", "принять штраф смерти", "продолжить", "далее", "понятно", "воскреснуть",
         "возродиться", "возродиться на месте", "возродиться в деревне", "отмена", "нет", "позже", "пропустить",
         "повторить", "переподключиться", "подключиться", "войти", "в игру", "начать игру", "коснитесь экрана")
# these - only if the screen has no "dangerous" words
ALLOW_IF_SAFE = ("подтвердить", "да", "согласен", "применить", "получить", "забрать")
SAFE_ANSWERS = ("отмена", "нет", "закрыть", "позже")
# dangerous words on the SCREEN (not only on the button): spending, price, items, deletion, exit
SCREEN_DANGER = ("куп", "покуп", "оплат", "приобр", "пополн", "магазин", "цена", "стоимост", "потрат", "списан",
                 "использовать", "улучш", "усилен", "обмен", "распыл", "продать", "продаж", "удал", "выход", "выйти",
                 "разлогин", "войти через другой", "другую учетную", "алмаз", "кристалл", "подписк", "пакет", "акци",
                 "store", "shop", "₽", "$", "€")
# dangerous words on the button itself - never
BLOCK = SCREEN_DANGER + ("сменить персонажа", "выбор персонажа", "завершить игру", "закрыть игру", "отвяз", "logout",
                         "delete")

ACTIONS = {
    "click": 'нажать кнопку: args {"n": номер строки из списка}. Только кнопка, которая закрывает окно или '
             'подтверждает и возвращает в игру (ОК, Закрыть, Принять, Продолжить, Воскреснуть и т.п.)',
    "wait": "ничего не делать и подождать (идёт загрузка/анимация или непонятно, что нажимать)",
}

ROLE = ("Ты - оператор фермы MMORPG (" + ", ".join(LOG_TITLE.values()) + "). Агент держит персонажей в автоохоте. "
        "Сейчас в окне игры экран, который агент не знает. Нужно безопасно вернуть игру в обычное состояние: "
        "закрыть окно, подтвердить сообщение, принять штраф/воскреснуть. НИКОГДА не покупай, не трать валюту и "
        "предметы, не улучшай, не удаляй и не выходи из игры. Если сомневаешься - подожди.")


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").lower().replace("ё", "е")).strip()


def blocked(text):
    t = _norm(text)
    return any(b in t for b in BLOCK)


def screen_danger(full):
    f = _norm(full)
    return next((d for d in SCREEN_DANGER if d in f), "")


def allowed(button, full):
    """Whether this button may be pressed on this screen."""
    b = _norm(button).strip(" .!")
    if blocked(b):
        return False
    if screen_danger(full):
        return b in SAFE_ANSWERS
    return b in ALLOW or b in ALLOW_IF_SAFE


class Operator:
    WAIT_MIN = 10

    def __init__(self, base, ai, api, log, ctx, notify, quiet=None):
        self.base = base
        self.log = log
        self.ctx = ctx
        self.notify = notify
        self.quiet = quiet or (lambda: False)          # night: leave the question in the app, do not wait
        self.agent = AiAgent("operator", "Оператор", ACTIONS, ai, api, log, role=ROLE)
        self.api = api
        self.bad_path = os.path.join(base, "ai_bad.json")
        self.last = {}            # (game, client) -> time of the last attempt
        self.pending = {}         # (game, client) -> a press whose result is not yet known
        self._rules, self._rules_t = [], 0.0

    # --- rules (stored in the app)
    def rules(self):
        if time.time() - self._rules_t > 60 and self.api:
            r = self.api._req("GET", "/api/agent/ai/rules")
            if isinstance(r, list):
                self._rules = r
            self._rules_t = time.time()
        return self._rules

    def learn(self, game, trigger, button):
        if not self.api:
            return None
        r = self.api._req("POST", "/api/agent/ai/rules", {"game": game, "trigger": trigger, "button": button})
        self._rules_t = 0
        return r

    def bad(self):
        try:
            with open(self.bad_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def seen(self, game, c, state):
        """The engine recognised the screen after the Operator's action. "Helped" - only if it happened within 30 s."""
        p = self.pending.pop((game.id, c), None)
        if not p or time.time() - p["t"] > 30 or not p.get("trigger"):
            return
        r = self.learn(p["game"], p["trigger"], p["button"]) or {}
        self.log(f"ИИ Оператор: нажатие «{p['button']}» помогло (дальше экран «{state}») - "
                 + ("правило теперь рабочее" if r.get("active") else "отметил, правило заработает после ещё одного успеха"))
        if r.get("active"):
            self.notify(f"🤖 Оператор выучил: {game.title}, экран «{p['trigger'][:70]}» → «{p['button']}». "
                        "Проверить/удалить: приложение → ИИ-агенты → «Чему научились».")

    def failed(self, game, c):
        p = self.pending.pop((game.id, c), None)
        if not p:
            return
        bad = self.bad()[-30:] + [{"game": p["game"], "screen": p["full"], "button": p["button"]}]
        with open(self.bad_path, "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False, indent=1)
        self.log(f"ИИ Оператор: нажатие «{p['button']}» не помогло - запомнил как ошибку", level="warn")

    # --- screen text with coordinates
    def lines(self, h, scr):
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return []
        x, y, w, hh = self.ctx.win.rect(h)
        out = []
        for l in ocr.read(scr.pil(x, y, w, hh)):
            t = (l["text"] or "").strip()
            if t:
                out.append({"text": t, "x": x + l["x"] + l["w"] / 2, "y": y + l["y"] + l["h"] / 2, "w": l["w"]})
        return out

    @staticmethod
    def _trigger(lines, button):
        """Screen feature: the two longest different lines without digits (not the button itself), joined with " | "."""
        c = []
        for l in lines:
            t = _norm(l["text"])
            if t != _norm(button) and not re.search(r"\d", t) and len(t) >= 6 and t not in c:
                c.append(t)
        c.sort(key=len, reverse=True)
        return " | ".join(x[:60] for x in c[:2]) if len(c) >= 2 else ""

    @staticmethod
    def _match(trigger, full):
        parts = [p for p in trigger.split(" | ") if p]
        return len(parts) >= 2 and all(p in full for p in parts)

    def _find(self, ls, args):
        t = _norm((args or {}).get("text", ""))
        if t:
            return next((l for l in ls if _norm(l["text"]) == t), None) or next((l for l in ls if t in _norm(l["text"])), None)
        try:
            return ls[int((args or {}).get("n"))]
        except (TypeError, ValueError, IndexError):
            return None

    def apply(self, ans, ls, game, c, who, key, full, src):
        """Execute the answer (yours, from memory, a rule or the neural network) - only through the allowed() check."""
        act = (ans or {}).get("action")
        if act == "click":
            btn = self._find(ls, ans.get("args"))
            if not btn:
                self.log(f"ИИ Оператор: {who} - кнопки «{(ans.get('args') or {}).get('text', '?')}» на экране нет", level="warn")
                return False
            if not allowed(btn["text"], full):
                why = screen_danger(full)
                self.log(f"ИИ Оператор: {who} - «{btn['text']}» нажимать нельзя"
                         + (f" (на экране «{why}» - разрешены только Отмена/Нет/Закрыть)" if why else " (не из белого списка)"),
                         level="warn")
                return False
            self.log(f"ИИ Оператор: {who} - нажимаю «{btn['text']}» ({src})")
            self.ctx.inp.click(btn["x"], btn["y"])
            self.pending[key] = {"t": time.time(), "trigger": self._trigger(ls, btn["text"]), "button": btn["text"],
                                 "game": game.id, "full": full[:120]}
            return True
        if act == "wait":
            self.log(f"ИИ Оператор: {who} - жду ({src})")
            self.last[key] = time.time() + 60
            return True
        return False

    def handle(self, game, c, h, scr):
        """Called by the engine when the screen is not recognised. True - something was done (the engine looks at the screen again)."""
        key = (game.id, c)
        if time.time() - self.last.get(key, 0) < 25:
            return False
        self.last[key] = time.time()
        ls = self.lines(h, scr)
        if not ls:
            return False
        full = _norm(" ".join(l["text"] for l in ls))
        who = f"{game.title} клиент {c}"
        # 1. a working rule
        for r in self.rules():
            if r.get("active") and r["game"] == game.id and self._match(r["trigger"], full):
                return self.apply({"action": "click", "args": {"text": r["button"]}}, ls, game, c, who, key, full,
                                  f"правило: «{r['trigger'][:50]}»")
        # 2. "Suggest" learning mode - ask you
        if self.agent.level() == "suggest":
            return self.ask_human(game, c, h, scr, ls, full, who, key)
        # 3. the neural network ("Self"/"Observe" level)
        x, y, w, hh = self.ctx.win.rect(h)
        img = scr.pil(x, y, w, hh)
        listing = "\n".join(f"{i}: {l['text']}" for i, l in enumerate(ls))
        q = (f"Игра: {game.title}. Строки текста на экране (номер: текст):\n{listing}\n\n"
             "Что сделать, чтобы безопасно вернуться в игру? Кнопку выбирай только из этого списка по номеру.")
        bads = [b for b in self.bad() if b["game"] == game.id][-8:]
        ctxt = "\n".join(f"- на экране «{b['screen'][:80]}» нажатие «{b['button']}» НЕ помогло" for b in bads)
        d = self.agent.decide(f"{game.id}:{dhash(img)}", q, img, context=ctxt)
        if not d:
            return False
        if not d.do:
            btn = self._find(ls, d.args) if d.action == "click" else None
            self.log(f"ИИ Оператор: {who} - {('нажал бы «' + btn['text'] + '»') if btn else d.action} (уровень «наблюдает»)")
            return False
        return self.apply({"action": d.action, "args": d.args}, ls, game, c, who, key, full, d.why or d.source)

    # ---------- learning mode: ask a human ----------
    def ask_human(self, game, c, h, scr, ls, full, who, key):
        x, y, w, hh = self.ctx.win.rect(h)
        img = scr.pil(x, y, w, hh)
        mkey = f"{game.id}:{dhash(img)}"
        m = self.agent.recall(mkey)
        if m and m.get("status") in ("right", "fixed"):
            ans = (m.get("correction") if m.get("status") == "fixed" else m.get("answer")) or {}
            if ans.get("action") == "click" and "text" not in (ans.get("args") or {}):
                ans = None
            if ans:
                return self.apply(ans, ls, game, c, who, key, full, "как вы ответили в прошлый раз")
        # options: only buttons that can be pressed on this screen at all, + "wait"
        opts, seen = [], set()
        for l in ls:
            t = l["text"].strip()
            if 2 <= len(t) <= 40 and allowed(t, full) and _norm(t) not in seen:
                seen.add(_norm(t))
                opts.append({"id": f"b{len(opts)}", "label": f"Нажать «{t}»", "action": "click", "args": {"text": t}})
        if not opts:
            # nothing to press on the screen (loading, freeze, game crash) - asking you is pointless, just wait;
            # a frozen/crashed window is restarted by the engine itself
            self.log(f"ИИ Оператор: {who} - на экране нет кнопок, которые можно нажать - жду без вопроса")
            self.last[key] = time.time() + 60
            return False
        only = opts[0]["args"]["text"] if len(opts) == 1 else ""
        if only and _norm(only).strip(" .!") in ALLOW and not screen_danger(full):
            # the only safe button (OK/Close/Accept...) - the choice is obvious, we do not bother you
            return self.apply(opts[0], ls, game, c, who, key, full, "единственная безопасная кнопка")
        opts = opts[:10] + [{"id": "wait", "label": "Подождать (идёт загрузка / не трогать)", "action": "wait", "args": {}}]
        sug, why = "wait", ""
        try:
            if self.agent.ai and self.agent.ai.status()[0]:
                listing = "\n".join(f"{i}: {l['text']}" for i, l in enumerate(ls))
                q = (f"Игра: {game.title}. Строки текста на экране (номер: текст):\n{listing}\n\n"
                     "Что сделать, чтобы безопасно вернуться в игру? Кнопку выбирай только из этого списка по номеру.")
                a = self.agent.ai.ask(self.agent.prompt(q, "", self.agent.memory()), img)
                if isinstance(a, dict) and a.get("action") in ACTIONS:
                    why = a.get("why", "")
                    if a["action"] == "click":
                        btn = self._find(ls, a.get("args"))
                        sug = next((o["id"] for o in opts if btn and o["action"] == "click"
                                    and _norm(o["args"]["text"]) == _norm(btn["text"])), "wait")
        except Exception as e:
            self.log(f"ИИ Оператор: подсказка нейросети не получилась ({e!r})", level="warn")
        so = next((o for o in opts if o["id"] == sug), opts[-1])
        danger = screen_danger(full)
        answer = {"action": so["action"], "args": so["args"], "why": why, "options": opts, "suggested": so["id"], "ask": True}
        api = self.agent.api
        night = self.quiet()
        r = api._req("POST", "/api/agent/ai/decisions", {
            "agent": "operator", "key": mkey, "mode": "suggest",
            "question": f"{who}: незнакомый экран" + (f" (на экране «{danger}» - покупки/трата запрещены)" if danger else "")
                        + f". Текст: {full[:600]}",
            "answer": answer, "note": "ответьте - агент запомнит" if night else "ждёт вашего ответа",
            "image": thumb_b64(img)}, timeout=20) if api else None
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid:
            self.log(f"ИИ Оператор: {who} - не смог отправить вопрос в приложение", level="warn")
            return False
        if night:
            # at night we do not wait for you: the window is not touched, the question stays in the app - your answer applies next time
            self.log(f"ИИ Оператор: {who} - незнакомый экран ночью: вопрос оставил в приложении, окно не трогаю")
            self.last[key] = time.time() + 600
            return False
        self.log(f"ИИ Оператор: {who} - незнакомый экран, спрашиваю вас в приложении (жду до {self.WAIT_MIN} мин)")
        self.notify(f"🙋 Оператор: {who} - незнакомый экран, нужен ваш ответ: приложение → ПК → ИИ-агенты → "
                    f"«Решения на проверку». Жду до {self.WAIT_MIN} мин. Подсказка ИИ: {so['label']}.")
        t0 = time.time()
        while time.time() - t0 < self.WAIT_MIN * 60:
            self.log.sleep(5)
            d = api._req("GET", f"/api/agent/ai/decisions/{rid}")
            if isinstance(d, dict) and d.get("status") in ("right", "fixed", "wrong"):
                if d["status"] == "wrong":
                    self.log(f"ИИ Оператор: {who} - вы ответили «неверно» без действия - ничего не делаю")
                    return False
                ans = d.get("correction") if d["status"] == "fixed" else d.get("answer")
                scr2 = self.ctx.grab()
                ls2 = self.lines(h, scr2) or ls
                full2 = _norm(" ".join(l["text"] for l in ls2)) or full
                return self.apply(ans or {}, ls2, game, c, who, key, full2, "по вашему ответу")
        self.log(f"ИИ Оператор: {who} - ответа нет {self.WAIT_MIN} мин, окно не трогаю (вопрос остался в приложении)",
                 level="warn")
        self.last[key] = time.time() + 600
        return False
