"""Локальные ИИ-агенты: нейросеть на вашей видеокарте (Ollama), под вашим контролем и с обучением.

Как устроено:
  * Модель запускается только на время вопроса и выгружается через keep_alive - в простое видеокарта свободна.
  * Ответ модели - строго JSON с одним действием из БЕЛОГО СПИСКА агента. Всё вне списка отбрасывается кодом.
  * Уровень доверия задаётся в приложении (страница «ПК» -> ИИ-агенты):
      off      - выключен;
      watch    - наблюдает: решение записывается в журнал, но НЕ выполняется;
      suggest  - предлагает: не выполняет, пока вы не отметите «верно» (дальше похожий случай берётся из памяти);
      auto     - действует сам, вы проверяете задним числом.
  * Обучение: решения, отмеченные вами «верно» или исправленные, становятся памятью агента. В похожей ситуации
    агент берёт ответ из памяти мгновенно и без нейросети; ваши исправления и ошибки попадают в подсказку модели.
"""
import base64
import io
import json
import time

import requests

LEVELS = ("off", "watch", "suggest", "auto")


def dhash(pil_img, size=8):
    """Отпечаток картинки: похожие экраны дают близкие отпечатки (мелкие цифры и анимация почти не влияют)."""
    g = pil_img.convert("L").resize((size + 1, size))
    px = list(g.getdata())
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | (px[y * (size + 1) + x] > px[y * (size + 1) + x + 1])
    return f"{bits:0{size * size // 4}x}"


def hamming(a, b):
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except ValueError:
        return 999


def thumb_b64(pil_img, w=640):
    im = pil_img.copy()
    im.thumbnail((w, w))
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=60)
    return base64.b64encode(b.getvalue()).decode()


class LocalAI:
    """Клиент Ollama на этом ПК (http://localhost:11434)."""

    def __init__(self, url="http://localhost:11434", model="qwen3-vl:8b", keep_alive="90s"):
        self.url = url.rstrip("/")
        self.model = model
        self.keep_alive = keep_alive
        self.error = ""

    def lower_priority(self):
        """Ollama - с пониженным приоритетом процессора: игры важнее (видеопамять модель отдаёт сама через 90 с)."""
        try:
            import psutil
            for p in psutil.process_iter(["name"]):
                n = (p.info["name"] or "").lower()
                if n.startswith("ollama") or n.startswith("llama"):
                    if p.nice() != psutil.BELOW_NORMAL_PRIORITY_CLASS:
                        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:
            pass

    def status(self):
        """(готов?, пояснение) - установлен ли Ollama и скачана ли модель."""
        try:
            tags = requests.get(self.url + "/api/tags", timeout=5).json()
        except Exception:
            return False, "Ollama не запущен или не установлен"
        names = [m.get("name", "") for m in tags.get("models", [])]
        if not any(n == self.model or n.split(":")[0] == self.model.split(":")[0] and n.startswith(self.model) for n in names):
            return False, f"модель {self.model} не скачана (ollama pull {self.model})"
        return True, "готов"

    def ensure_running(self, log=None, wait=40):
        """Ollama не отвечает - запускаем его сами (приложение Ollama в трее, иначе «ollama serve» скрыто)
        и ждём до wait секунд. Не чаще раза в 10 минут. Возвращает (готов?, пояснение)."""
        ok, why = self.status()
        if ok or "не запущен" not in why:
            return ok, why
        if time.time() - getattr(self, "_last_start", 0) < 600:
            return ok, why
        self._last_start = time.time()
        import os
        import subprocess
        la = os.environ.get("LOCALAPPDATA", "")
        cands = [(os.path.join(la, "Programs", "Ollama", "ollama app.exe"), []),
                 (os.path.join(la, "Programs", "Ollama", "ollama.exe"), ["serve"]),
                 (os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Ollama", "ollama app.exe"), []),
                 (os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Ollama", "ollama.exe"), ["serve"])]
        exe = next(((e, a) for e, a in cands if os.path.exists(e)), None)
        if not exe:
            return False, "Ollama не установлен (не нашёл ollama app.exe)"
        # ПК только включился: автозагрузка Windows запускает Ollama позже агента - даём ей до 3 минут,
        # иначе агент успевает запустить свой экземпляр и в трее два значка Ollama
        try:
            import ctypes
            uptime = ctypes.windll.kernel32.GetTickCount64() / 1000
        except Exception:
            uptime = 9999
        if uptime < 300:
            t_boot = time.time()
            while time.time() - t_boot < 180:
                ok, why = self.status()
                if ok or "не запущен" not in why:
                    return ok, why
                time.sleep(5)
        # Ollama уже запускается сам (автозагрузка Windows), просто ещё не отвечает - второй не запускаем, ждём его
        try:
            import psutil
            running = any((p.info.get("name") or "").lower() in ("ollama app.exe", "ollama.exe")
                          for p in psutil.process_iter(["name"]))
        except Exception:
            running = False
        if running:
            t0 = time.time()
            while time.time() - t0 < max(wait, 90):
                time.sleep(2)
                ok, why = self.status()
                if ok or "не запущен" not in why:
                    return ok, why
            return False, "Ollama запущен, но пока не отвечает"
        try:
            subprocess.Popen([exe[0]] + exe[1], creationflags=0x08000000, close_fds=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            return False, f"Ollama не запустился ({e})"
        if log:
            log("ИИ: Ollama не был запущен - запускаю")
        t0 = time.time()
        while time.time() - t0 < wait:
            time.sleep(2)
            ok, why = self.status()
            if ok or "не запущен" not in why:
                if log:
                    log(f"ИИ: Ollama запущен ({why})")
                return ok, why
        return False, "Ollama не ответил после запуска"

    def ask(self, prompt, image=None, timeout=180):
        """Вопрос модели; ответ - dict из JSON или None. Вопросы по одному (два агента сразу - двойная нагрузка)."""
        import threading
        if not hasattr(LocalAI, "_lock"):
            LocalAI._lock = threading.Lock()
        with LocalAI._lock:
            self.lower_priority()
            return self._ask(prompt, image, timeout)

    @staticmethod
    def vram_free_mb():
        """Свободная видеопамять (МБ) или None, если nvidia-smi недоступна."""
        try:
            import subprocess
            r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=5, creationflags=0x08000000)
            return int(r.stdout.strip().splitlines()[0])
        except Exception:
            return None

    def _ask(self, prompt, image=None, timeout=180):
        msg = {"role": "user", "content": prompt}
        if image is not None:
            b = io.BytesIO()
            im = image.copy()
            im.thumbnail((1280, 1280))     # меньше картинка - быстрее ответ; мелкий текст даём модели отдельно (OCR)
            im.convert("RGB").save(b, "PNG")
            msg["images"] = [base64.b64encode(b.getvalue()).decode()]
        opts = {"temperature": 0}
        free = self.vram_free_mb()
        if free is not None and free < 7000:
            # видеопамяти мало (игры заняли). Раньше модель шла на процессор - и минутами грузила его на 100%:
            # игры тормозили, прогон «висел» без реакции на Стоп. Теперь без подсказки ИИ (вопрос - вам в приложение).
            self.cpu_mode = True
            return None
        self.cpu_mode = False
        body = {"model": self.model, "messages": [msg], "format": "json", "stream": False, "think": False,
                "keep_alive": self.keep_alive, "options": opts}
        try:
            r = requests.post(self.url + "/api/chat", json=body, timeout=timeout)
            r.raise_for_status()
            content = r.json().get("message", {}).get("content", "")
            return json.loads(content)
        except Exception as e:
            self.error = str(e)[:200]
            return None


class Decision:
    def __init__(self, action, args, why, source, do, rec_id=None):
        self.action, self.args, self.why = action, args or {}, why or ""
        self.source = source            # memory | ai
        self.do = do                    # выполнять ли действие сейчас
        self.id = rec_id

    def __repr__(self):
        return f"Decision({self.action}, {self.args}, {self.source}, do={self.do})"


class AiAgent:
    """Базовый ИИ-агент: решает только из своего белого списка действий, всё пишет в журнал, учится на ваших оценках."""

    def __init__(self, name, title, actions, ai, api, log, role=""):
        self.name, self.title = name, title
        self.actions = actions          # {"действие": "описание для модели"}
        self.role = role                # кто он и что делает - начало подсказки
        self.ai, self.api, self.log = ai, api, log
        self._lvl, self._lvl_t = "watch", 0.0
        self._mem, self._mem_t = [], 0.0

    # --- контроль с телефона
    def level(self):
        if time.time() - self._lvl_t > 60:
            r = self.api._req("GET", "/api/agent/ai/levels") if self.api else None
            if isinstance(r, dict):
                self._lvl = r.get(self.name, "watch")
            self._lvl_t = time.time()
        return self._lvl if self._lvl in LEVELS else "watch"

    def memory(self):
        if time.time() - self._mem_t > 300:
            r = self.api._req("GET", f"/api/agent/ai/memory?agent={self.name}") if self.api else None
            if isinstance(r, list):
                self._mem = r
            self._mem_t = time.time()
        return self._mem

    def recall(self, key, max_dist=6):
        """Ближайший случай из памяти (по отпечатку экрана или точному ключу)."""
        best, bd = None, max_dist + 1
        pre, _, h = key.rpartition(":")
        for m in self.memory():
            mpre, _, mh = (m.get("key") or "").rpartition(":")
            if mpre != pre:
                continue
            d = 0 if mh == h else hamming(mh, h)
            if d < bd:
                best, bd = m, d
        return best

    # --- решение
    def prompt(self, question, context, mem):
        lines = [self.role, "", "Разрешённые действия (выбери ровно одно):"]
        lines += [f'- "{a}": {d}' for a, d in self.actions.items()]
        good = [m for m in mem if m.get("status") in ("right", "fixed")][:6]
        bad = [m for m in mem if m.get("status") == "wrong"][:4]
        if good:
            lines += ["", "Примеры, которые человек подтвердил:"]
            for m in good:
                ans = m.get("correction") if m.get("status") == "fixed" else m.get("answer")
                lines.append(f"- {str(m.get('question') or '')[:200]} -> {json.dumps(ans, ensure_ascii=False)}")
        if bad:
            lines += ["", "Ошибки, которые повторять нельзя:"]
            for m in bad:
                lines.append(f"- {str(m.get('question') or '')[:200]} -/-> {json.dumps(m.get('answer'), ensure_ascii=False)}"
                             + (f" (комментарий: {m['note']})" if m.get("note") else ""))
        if context:
            lines += ["", "Контекст:", context]
        lines += ["", "Задача:", question, "",
                  'Ответь только JSON: {"action": "...", "args": {...}, "why": "коротко по-русски"}. '
                  'Если не уверен - выбирай самое безопасное действие из списка.']
        return "\n".join(lines)

    def decide(self, key, question, image=None, context=""):
        lvl = self.level()
        if lvl == "off":
            return None
        m = self.recall(key) if key else None
        if m and m.get("status") in ("right", "fixed"):
            ans = (m.get("correction") if m.get("status") == "fixed" else m.get("answer")) or {}
            if ans.get("action") in self.actions:
                self.log(f"ИИ {self.title}: из памяти - {ans.get('action')}")
                return Decision(ans["action"], ans.get("args"), "из памяти (вы подтвердили)", "memory", lvl != "watch")
        ok, why = self.ai.status()
        if not ok:
            self.log(f"ИИ {self.title}: нейросеть недоступна ({why})", level="warn")
            return None
        t = time.time()
        ans = self.ai.ask(self.prompt(question, context, self.memory()), image)
        secs = round(time.time() - t, 1)
        valid = isinstance(ans, dict) and ans.get("action") in self.actions
        note = f"{secs} с" + ("" if valid else f"; ответ вне белого списка: {str(ans)[:200]}")
        rec = None
        if self.api:
            r = self.api._req("POST", "/api/agent/ai/decisions", {
                "agent": self.name, "key": key, "mode": lvl, "question": question[:4000],
                "answer": ans if isinstance(ans, dict) else {"raw": str(ans)[:500]}, "note": note,
                "image": thumb_b64(image) if image is not None else None}, timeout=20)
            rec = r.get("id") if isinstance(r, dict) else None
        if not valid:
            self.log(f"ИИ {self.title}: ответ отброшен ({note})", level="warn")
            return None
        self.log(f"ИИ {self.title}: {ans['action']} ({ans.get('why', '')}) за {secs} с, уровень {lvl}")
        return Decision(ans["action"], ans.get("args"), ans.get("why"), "ai", lvl == "auto", rec)
