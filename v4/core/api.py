"""Connection to the app (the game-tracker backend) and Telegram. Network errors never stop a run."""
import base64
import json
import os
import queue
import re
import threading
import time

import requests


class AppApi:
    def __init__(self, url, token):
        self.url = url.rstrip("/")
        self.token = token
        self.s = requests.Session()
        self.s.headers.update({"X-Diamonds-Token": token, "Content-Type": "application/json"})
        self.q = queue.Queue()
        threading.Thread(target=self._sender, daemon=True).start()

    @property
    def enabled(self):
        return bool(self.token)

    def _req(self, method, path, body=None, timeout=10):
        if not self.enabled:
            return None
        try:
            r = self.s.request(method, self.url + path, data=json.dumps(body) if body is not None else None, timeout=timeout)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    # --- commands (long-poll: the server holds the request for up to 25 s, a command arrives at once)
    def next_command(self, state="idle", dseen=""):
        return self._req("GET", f"/api/agent/next?wait=25&state={state}&dseen={dseen}", timeout=35)

    def command_done(self, cid, ok, summary):
        self._req("POST", f"/api/agent/commands/{cid}/done", {"ok": bool(ok), "summary": summary[:1000]})

    def health(self, snap):
        self.q.put(("POST", "/api/agent/health", snap))

    def digest(self):
        return self._req("GET", "/api/agent/digest", timeout=15)

    def diamond_totals(self):
        return self._req("GET", "/api/agent/diamond-totals", timeout=10) or []

    # --- runs and events
    def run_start(self, kind, source):
        r = self._req("POST", "/api/agent/runs", {"kind": kind, "source": source})
        return r and r.get("id")

    def run_finish(self, rid, ok, summary, ready=None, total=None, metrics=None):
        if rid:
            body = {"ok": bool(ok), "summary": summary[:2000], "ready": ready, "total": total}
            if metrics:
                body["metrics"] = metrics
            self.q.put(("POST", f"/api/agent/runs/{rid}/finish", body))

    def runs_without_metrics(self):
        return self._req("GET", "/api/agent/runs/nometrics", timeout=15) or []

    def put_metrics(self, rid, m):
        return self._req("POST", f"/api/agent/runs/{rid}/metrics", m, timeout=15)

    def scoreboard(self):
        return self._req("GET", "/api/agent/scoreboard", timeout=10)

    def event(self, rid, ev, shot=None):
        body = dict(ev)
        if shot and os.path.exists(shot):
            try:
                from PIL import Image
                im = Image.open(shot)
                im.thumbnail((960, 540))
                import io
                b = io.BytesIO()
                im.convert("RGB").save(b, "JPEG", quality=60)
                body["image"] = base64.b64encode(b.getvalue()).decode()
            except Exception:
                pass
        self.q.put(("POST", f"/api/agent/runs/{rid}/events", body))

    def _sender(self):
        while True:
            m, p, b = self.q.get()
            for _ in range(3):
                if self._req(m, p, b) is not None:
                    break
                time.sleep(2)


class Telegram:
    def __init__(self, token, chat, save_chat):
        self.token = token
        self.chat = chat
        self.save_chat = save_chat     # function that saves the found chat_id into the settings
        self.last_error = ""

    def _url(self, method):
        return f"https://api.telegram.org/bot{self.token}/{method}"

    def _ensure_chat(self):
        if self.chat or not self.token:
            return bool(self.chat)
        try:
            r = requests.get(self._url("getUpdates"), timeout=15).json()
            for u in r.get("result", []):
                for k in ("message", "edited_message", "my_chat_member", "channel_post"):
                    c = (u.get(k) or {}).get("chat")
                    if c:
                        self.chat = str(c["id"])
            if self.chat:
                self.save_chat(self.chat)
                return True
            self.last_error = "боту ещё никто не писал (ответ: " + json.dumps(r)[:150] + ")"
        except Exception as e:
            self.last_error = str(e)
        return False

    def send_document(self, path, caption=""):
        """A file to a private chat with the bot (backup). Telegram's limit for bots is 50 MB."""
        if not self.token or not self._ensure_chat():
            return False
        try:
            with open(path, "rb") as f:
                r = requests.post(self._url("sendDocument"), data={"chat_id": self.chat, "caption": caption[:1000]},
                                  files={"document": f}, timeout=300)
            if r.ok:
                return True
            self.last_error = re.sub(r"bot\d+:[\w-]+", "bot***", r.text[:200])
        except Exception as e:
            self.last_error = re.sub(r"bot\d+:[\w-]+", "bot***", str(e))
        return False

    def send(self, text, photo=None):
        if not self.token or not self._ensure_chat():
            return False
        try:
            if photo and os.path.exists(photo):
                with open(photo, "rb") as f:
                    r = requests.post(self._url("sendPhoto"), data={"chat_id": self.chat, "caption": text[:1000]},
                                      files={"photo": f}, timeout=60)
                if r.ok:
                    return True
            r = requests.post(self._url("sendMessage"), data={"chat_id": self.chat, "text": text[:4000]}, timeout=20)
            if r.ok:
                return True
            self.last_error = re.sub(r"bot\d+:[\w-]+", "bot***", r.text[:200])
        except Exception as e:
            self.last_error = re.sub(r"bot\d+:[\w-]+", "bot***", str(e))
        return False
