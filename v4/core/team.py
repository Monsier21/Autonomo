"""A team of agents that do not touch the games: PC Watchdog and Secretary.

The PC Watchdog looks every 5 minutes at the video card, memory, disk and Windows Update and reports problems.
The Secretary is the single voice outward: urgent things go straight to Telegram (without repeats), the rest accumulates into the morning digest.
Both only read: they touch neither the mouse, nor the game windows, nor the Windows settings.
"""
import json
import os
import shutil
import subprocess
import time

import psutil

from autonomo.i18n import T

from .layout import SHORT_BY_LOG

NO_WINDOW = 0x08000000


# ---------------- PC Watchdog ----------------
def _nvidia_smi():
    """NVIDIA video card: P-state, watts, temperature, load, video memory. None - if there is no nvidia-smi."""
    for exe in ("nvidia-smi", r"C:\Windows\System32\nvidia-smi.exe"):
        try:
            r = subprocess.run([exe, "--query-gpu=pstate,power.draw,temperature.gpu,utilization.gpu,memory.used,memory.total",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15,
                               creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode != 0 or not r.stdout.strip():
            continue
        p = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        num = lambda s: float(s) if s.replace(".", "", 1).isdigit() else None
        return {"pstate": p[0], "power": num(p[1]), "temp": num(p[2]), "util": num(p[3]),
                "vram_used": num(p[4]), "vram_total": num(p[5])}
    return None


def _reboot_pending():
    """Windows is waiting for a reboot after updates (it may reboot the PC itself in the middle of farming)."""
    try:
        import winreg
    except ImportError:
        return False
    keys = [r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending"]
    for k in keys:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, k))
            return True
        except OSError:
            continue
    return False


def commit_gb():
    """Committed memory (RAM + page file) in use and its current limit, GB: (used, limit) or None.
    09.12: 13 windows = ~50 GB of commit (L2M ~3.7 GB each, Vampir ~4.7) - at the limit Windows refuses memory and the
    games crash, even with free RAM left. The page file is system managed here, so the limit grows while the disk allows."""
    try:
        import ctypes
        from ctypes import wintypes as w

        class PI(ctypes.Structure):
            _fields_ = [("cb", w.DWORD)] + [(n, ctypes.c_size_t) for n in (
                "CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal", "PhysicalAvailable", "SystemCache",
                "KernelTotal", "KernelPaged", "KernelNonpaged", "PageSize")] + [(n, w.DWORD) for n in (
                "HandleCount", "ProcessCount", "ThreadCount")]
        pi = PI()
        pi.cb = ctypes.sizeof(pi)
        if not ctypes.WinDLL("psapi").GetPerformanceInfo(ctypes.byref(pi), pi.cb):
            return None
        g = pi.PageSize / 2**30
        return round(pi.CommitTotal * g, 1), round(pi.CommitLimit * g, 1)
    except (ImportError, AttributeError, OSError):
        return None


def pc_snapshot(game_windows=0):
    """PC health snapshot (read-only)."""
    vm = psutil.virtual_memory()
    du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    return {
        "ts": int(time.time()),
        "gpu": _nvidia_smi(),
        "cpu": psutil.cpu_percent(interval=1),
        "ram": round(vm.percent),
        "disk_free_gb": round(du.free / 2**30, 1),
        "reboot_pending": _reboot_pending(),
        "uptime_h": round((time.time() - psutil.boot_time()) / 3600, 1),
        "game_windows": game_windows,
        "commit": commit_gb(),
    }


class PcGuard:
    """Decides what in the snapshot is a problem. Requires repetition 2-3 times in a row so as not to alarm over an instant spike."""

    def __init__(self):
        self.streak = {}

    def _hold(self, key, cond, need):
        self.streak[key] = self.streak.get(key, 0) + 1 if cond else 0
        return self.streak[key] >= need

    def issues(self, s):
        """A list of (key, urgent?, text)."""
        out = []
        g = s.get("gpu") or {}
        if g.get("temp") is not None and self._hold("gpu_hot", g["temp"] >= 85, 2):
            out.append(("gpu_hot", True, f"🔥 Видеокарта горячая: {g['temp']:.0f} °C. Проверьте вентиляторы и пыль."))
        # "stuck" at the maximum frequency although there are no games (today's case: extra watts at idle)
        stuck = (s.get("game_windows", 0) == 0 and g.get("pstate") == "P0" and (g.get("util") or 0) < 5)
        if self._hold("gpu_stuck", stuck, 3):
            out.append(("gpu_stuck", True, f"Видеокарта в P0 без нагрузки ({g.get('power') or 0:.0f} Вт) при закрытых играх. "
                                            "Сброс драйвера: Win+Ctrl+Shift+B."))
        if g.get("vram_used") and g.get("vram_total") and self._hold("vram", g["vram_used"] / g["vram_total"] >= 0.95, 2):
            out.append(("vram", True, f"Видеопамять почти кончилась: {g['vram_used']:.0f} из {g['vram_total']:.0f} МБ - "
                                      "игры могут начать вылетать."))
        if self._hold("ram", s["ram"] >= 92, 2):
            out.append(("ram", True, f"Оперативная память занята на {s['ram']}% - игры могут начать вылетать."))
        c = s.get("commit")
        if c and c[1] and self._hold("commit", c[0] / c[1] >= 0.95, 3):
            out.append(("commit", True, T("team.commit_high", used=c[0], limit=c[1], disk=s["disk_free_gb"])))
        if s["disk_free_gb"] < 10:
            out.append(("disk", True, f"💾 На системном диске осталось {s['disk_free_gb']} ГБ."))
        elif s["disk_free_gb"] < 25:
            out.append(("disk_low", False, f"На системном диске {s['disk_free_gb']} ГБ свободно."))
        if s.get("reboot_pending"):
            out.append(("reboot", False, "Windows ждёт перезагрузку после обновлений. Лучше перезагрузить самому в удобное "
                                         "время, чем она перезагрузит ПК посреди фарма."))
        return out


def health_line(s):
    """A one-line summary of the PC."""
    if not s:
        return "нет данных"
    g = s.get("gpu") or {}
    parts = []
    if g:
        parts.append(f"видеокарта {g.get('pstate')} · {g.get('temp') or 0:.0f} °C · {g.get('power') or 0:.0f} Вт")
    parts.append(f"память {s['ram']}%")
    if s.get("commit"):
        parts.append(T("team.commit_line", used=s["commit"][0], limit=s["commit"][1]))
    parts.append(f"диск {s['disk_free_gb']:.0f} ГБ свободно")
    if s.get("reboot_pending"):
        parts.append("⚠️ ждёт перезагрузку")
    return " · ".join(parts)


# ---------------- Secretary ----------------
class Secretary:
    """The single voice outward. Urgent - at once and without repeats (the same problem at most once per cooldown).
        Non-urgent - into the morning digest queue. The state is stored in a file and survives an agent restart."""

    def __init__(self, base, send, cooldown_h=6):
        self.path = os.path.join(base, "secretary.json")
        self.send = send                     # function (text, photo=None)
        self.cooldown = cooldown_h * 3600
        self.st = {"sent": {}, "queue": [], "digest_day": ""}
        try:
            with open(self.path, encoding="utf-8") as f:
                self.st.update(json.load(f))
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.st, f, ensure_ascii=False)
        except OSError:
            pass

    def say(self, key, text, urgent):
        now = time.time()
        if now - self.st["sent"].get(key, 0) < self.cooldown:
            return False
        self.st["sent"][key] = now
        if urgent:
            self.send(f"⚠️ {text}")
        elif text not in self.st["queue"]:
            self.st["queue"].append(text)
        self._save()
        return True

    def resolved(self, key, text):
        """The problem is gone: if it was shouted about - briefly report that all is fine."""
        if key in self.st["sent"]:
            del self.st["sent"][key]
            self._save()
            if text:
                self.send(f"✅ {text}")

    def digest_due(self, hhmm):
        today = time.strftime("%Y-%m-%d")
        return time.strftime("%H:%M") >= hhmm and self.st.get("digest_day") != today

    def send_digest(self, lines):
        q = self.st["queue"]
        text = "\n".join(lines + digest_notes(q))
        self.send(text)
        self.st["queue"] = []
        self.st["digest_day"] = time.strftime("%Y-%m-%d")
        self._save()


LAG_RX = r"не отреагировала|нет реакции"


def digest_notes(q):
    """Notes for the day: failure analyses ("🔎 Why it failed") are condensed into one block - the top problems with repeat counts,
        game lags ("did not react") - one line; the rest as is."""
    import re as _re
    probs, runs, lag, other = {}, {}, 0, []
    for x in q:
        head, *rest = str(x).split("\n")
        if not head.startswith("🔎"):
            other.append(str(x))
            continue
        title = head.split("·", 1)[-1].strip()
        runs[title] = runs.get(title, 0) + 1
        for ln in rest:
            ln = ln.strip()
            if not ln.startswith("•"):
                continue
            ln = ln[1:].strip()
            m = _re.search(r" ×(\d+)$", ln)
            n = int(m.group(1)) if m else 1
            ln = _re.sub(r" ×\d+$", "", ln)
            if _re.search(LAG_RX, ln):
                lag += n
                continue
            k = _re.sub(r"\(\d+\)|\d+", "N", ln)[:110]
            probs[k] = probs.get(k, 0) + n
    out = []
    if runs or lag:
        out += ["", "🔎 Разбор сбоев за сутки (" + ", ".join(f"{t} ×{n}" if n > 1 else t for t, n in runs.items()) + ")"]
        for k, n in sorted(probs.items(), key=lambda kv: -kv[1])[:5]:
            out.append(f"• {k}" + (f" ×{n}" if n > 1 else ""))
        if len(probs) > 5:
            out.append(f"• …ещё {len(probs) - 5} - в журнале")
        if lag:
            out.append(f"• 🐢 игра не реагировала на нажатия: {lag} раз (ПК под нагрузкой; агент ждёт и проверяет)")
    if other:
        out += ["", "Заметки:"] + [f"• {x}" for x in other]
    return out


def fmt_num(v):
    v = float(v or 0)
    s = f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")      # 10.12: no thousands separator - easy to copy
    return s


def mmss(sec):
    sec = int(sec or 0)
    return f"{sec // 60}:{sec % 60:02d}"


WEAK_SHORT = [(r"клик вслепую|тап вслепую", "клик вслепую"), (r"по тексту", "узнал только по тексту"),
              (r"экономии не открылось|с \S+ попытки", "сон не с первого раза"), (r"ИИ Оператор", "звал ИИ"),
              (r"не узнан", "экран не узнан"), (r"ПРОВАЛ", "провал")]


def weak_label(k):
    """A weak spot, briefly: "L2M l2m_tap2: blind click"."""
    import re as _re
    game = next((s for w, s in SHORT_BY_LOG.items() if w in k), "")
    scr = _re.search(r"'([a-z0-9_]+)'", k)
    what = next((s for rx, s in WEAK_SHORT if _re.search(rx, k)), k[:60])
    return " ".join(x for x in (game, scr.group(1) if scr else "") if x) + (": " if game or scr else "") + what


def score_lines(sb):
    """The quality board in one to three lines: speed against the weekly average, guesses, your interventions,
        the main weak spot."""
    if not sb:
        return []
    lf, wk, out = sb.get("last_full"), sb.get("week_full"), []
    if lf:
        sp = f"⚡ цикл {mmss(lf['secs'])}"
        if wk and wk.get("secs"):
            dlt = lf["secs"] - wk["secs"]
            sp += f" ({'−' if dlt < 0 else '+'}{mmss(abs(dlt))} к неделе)"
        g = f"🎯 угадываний {lf.get('guesses', 0)}" + (f" (в среднем {wk['guesses']})" if wk and wk.get("guesses") is not None else "")
        out.append(sp + " · " + g)
    days = sb.get("days") or []
    if days:
        t = days[-1]
        hum = sum((t.get("human") or {}).values())
        lrn = (t.get("learn") or {})
        out.append(f"🙋 твоих вмешательств сегодня {hum} · 🧠 выучено {lrn.get('new', 0)}, применено выученного {lrn.get('reused', 0)}")
    weak = sb.get("weak") or []
    if weak:
        out.append("🔧 слабое место недели: " + weak_label(weak[0]["k"]) + f" ×{weak[0]['n']}")
    return (["", "📊 Табло"] + out) if out else []


UP, DOWN, SAME = "🟢⬆️", "🔻", "⚪"


def diamond_block(name, gross, delta, net=None, who=None):
    """10.12 (owner's variant 5): a server = a block. Growth is marked loudly, no change - quietly.
    who - [(account, delta, warn)] of the accounts with a change (the third line)."""
    d = float(delta or 0)
    mark = f"{UP} {fmt_num(d) and '+' + fmt_num(d)}" if d > 0 else f"{DOWN} −{fmt_num(-d)}" if d < 0 else f"{SAME} без изменений"
    net_s = f" → чистыми {fmt_num(net)}" if net is not None else ""
    out = [f"{name}   {mark}", f"{fmt_num(gross)}{net_s}"]
    ch = [f"{n} ?{w}" if x is None else f"{n} {'+' if x > 0 else '−'}{fmt_num(abs(x))}{w}" for n, x, w in (who or []) if x is None or x]
    if ch:
        out.append(" · ".join(ch))
    return out


def digest_lines(d, last_check, health, sb=None):
    """The morning digest text. d - the server's /api/agent/digest answer, last_check - (ready, total, time) or None."""
    lines = [f"☀️ Сводка на {time.strftime('%H:%M')}"]
    if last_check:
        ready, total, ts = last_check
        lines.append(f"{'✅' if ready == total else '⚠️'} Окна: {ready} из {total} работают (проверка в {time.strftime('%H:%M', time.localtime(ts))})")
    else:
        lines.append("Окна: проверок с запуска агента ещё не было")
    games = (d or {}).get("games") or []
    if games:
        lines += ["", "💎 Алмазы (за сутки):"]
        for g in games:
            sv = g.get("servers") or []
            rows = [(f"{g['game']} {x['server']}", x) for x in sv] if len(sv) > 1 else [(g["game"], g)]
            for name, x in rows:
                lines.append("")
                lines += diamond_block(name, x["gross"], x.get("delta"), x.get("net"))
    runs = (d or {}).get("runs") or {}
    if runs.get("total"):
        allbad = runs.get("failed") or []
        # "Stop" was pressed by you / the agent was restarting for an update - this is not a farming failure
        stopped = [b for b in allbad if "остановлено вручную" in str(b) or "агент был перезапущен" in str(b)]
        bad = [b for b in allbad if b not in stopped]
        lines += ["", f"Прогонов за сутки: {runs['total']}, " + ("без сбоев" if not bad else f"сбоев {len(bad)}")
                  + (f" (ещё остановлено вами/обновлением: {len(stopped)})" if stopped else "")]
        lines += [f"  ✗ {str(b)[:120]}" for b in bad[:5]]
    lines += score_lines(sb)
    lines += ["", f"🖥 ПК: {health_line(health)}"]
    return lines
