"""Purple (NCSOFT) launcher for Lineage2M: profiles, the account list in the gear, launching windows.
Moved from core/launchers.py verbatim (stage 2 step 4e); Launchers gets these methods through PurpleMixin.
Profiles (the header name and the start of the mail) - only from config.ini [purple] profile1/profile2, they are not in the code."""
from autonomo.i18n import T  # noqa: E402
import os  # noqa: F401
import re  # noqa: F401
import time  # noqa: F401

from core.errors import GameUpdating, Stopped  # noqa: F401

PURPLE_EXE = "purple.exe"
PURPLE_PROCS = ("purple.exe", "purplelauncher.exe")         # launcher processes (close after launching the games)
PURPLE_PATH = r"C:\Program Files (x86)\NCSOFT\Purple\PurpleLauncher.exe"


# agent root (v4/): Purple memory (purple_accounts.json, purple_rows.json) lives there, not beside the plugin.
# 07.12: after the move the path was counted from plugins/launchers - the learned rows were not found, all rows "unknown"
AGENT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def profiles_from_cfg(cfg):
    """config.ini [purple] profileN = header name, start of the mail -> {N: (name, mail)}. No lines - {}."""
    out = {}
    if cfg is None or not cfg.has_section("purple"):
        return out
    for k, v in cfg.items("purple"):
        if k.startswith("profile") and k[7:].isdigit() and "," in v:
            name, mail = (x.strip() for x in v.split(",", 1))
            if name and mail:
                out[int(k[7:])] = (name, mail)
    return out


class PurpleMixin:
    # ---------- Purple: profiles (Purple accounts) and multi-account through the gear ----------
    # the Purple window is placed at (726,349) with size 1266x820 - the coordinates below are relative to its top left corner
    PU_PROFILES = {}   # {N: (header name, start of the mail in "Switch account")} - from config.ini [purple] profileN (profiles_from_cfg)

    def _pu_lines(self, ph, rx, ry, rw, rh, scale=2):
        """Text of the Purple window area: [(lowercase text, screen x, y - the line centre)]."""
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return []
        x, y, _w, _h = self.win.rect(ph)
        pil = self.grab().pil(x + rx, y + ry, rw, rh)
        out = []
        for l in ocr.read(pil, scale):
            t = (l["text"] or "").lower().replace("ё", "е")
            out.append((t, x + rx + l["x"] + l["w"] / 2, y + ry + l["y"] + l["h"] / 2))
        return out

    def _pu_find(self, ph, words, region, scale=2):
        for t, sx, sy in self._pu_lines(ph, *region, scale=scale):
            if any(w in t for w in words):
                return sx, sy, t
        return None

    def pu_profile(self, ph):
        """Whose name is in the Purple header (top right, beside the avatar)."""
        return " ".join(t for t, _, _ in self._pu_lines(ph, 1020, 8, 220, 38, scale=3))

    def pu_is_profile(self, ph, n):
        """Is Purple on profile n? A just-launched Purple loads the header for several seconds (no name yet) -
                we wait for the name up to 30 s, not deciding "wrong profile" at once (in the morning this lost the first L2M attempt)."""
        from core.cycle import nick_key
        if n not in self.PU_PROFILES:             # the profile is not set in config.ini - we do not guess, we launch nothing
            self.log(T("launchers.purple.launcher.launch_l2m_config_ini_purple", n=n), level="error")
            return False
        name = nick_key(self.PU_PROFILES[n][0])
        t0 = time.time()
        while True:
            self.win.activate(ph)                 # otherwise a game window may cover the Purple header
            self.log.sleep(0.6)
            cur = nick_key(self.pu_profile(ph).replace(" ", ""))
            if name in cur:
                return True
            if cur.strip() or time.time() - t0 > 30:
                return False                      # the name was read and it is different (or never appeared)
            self.log.sleep(2)

    def pu_switch_profile(self, ph, n):
        """Switch the Purple account: avatar -> "Switch account" -> mail -> "Sign in with another?" OK."""
        name, mail = self.PU_PROFILES[n]
        if self.pu_is_profile(ph, n):
            return True
        if not getattr(self, "pu_switch_on", False):
            self.log(T("launchers.purple.launcher.launch_l2m_purple_is_not", n=n, name=name), level="warn")
            return False
        for att in range(1, 4):
            self.log(T("launchers.purple.launcher.launch_l2m_purple_is_now", v=self.pu_profile(ph).strip() or '?', n=n, name=name, att=att))
            self.win.activate(ph)
            self.lclick(ph, 1080, 26, 1266, 820)                       # name/avatar in the header
            self.log.sleep(1.5)
            p = self._pu_find(ph, ["смена аккаунта"], (760, 420, 500, 240))
            if not p:
                self.log(T("launchers.purple.launcher.launch_l2m_the_profile_menu"), level="warn")
                self._pu_escape()
                continue
            self.inp.click(p[0], p[1], hover=True, after=0)
            self.log.sleep(1.5)
            # List of other accounts. IMPORTANT: the "Sign in with another account" line above the mail LOGS Purple OUT -
            # so no clicks "by place": we press only the line in which the mail was read, and only the mail from the settings.
            q = self._pu_find_mail(ph, mail)
            if not q:
                self._pu_escape()
                shot = self.log.shot(self.grab(), "purple_profile")
                self.log(T("launchers.purple.launcher.launch_l2m_did_not_read", mail=mail), level="warn", shot=shot)
                continue
            self.inp.click(q[0], q[1], hover=True, after=0)
            # confirmation "Sign in with another account?" - we wait up to 6 s and press only the found OK button
            okb = None
            t0 = time.time()
            while time.time() - t0 < 6 and not okb:
                self.log.sleep(0.6)
                if self._pu_find(ph, ["другую учетную", "другую учётную"], (380, 300, 520, 200)):
                    okb = next(((sx, sy) for t, sx, sy in self._pu_lines(ph, 380, 300, 520, 220)
                                if t.strip().replace("0", "о") in ("ок", "ok", "оk")), None)
            if not okb:
                self._pu_escape()
                shot = self.log.shot(self.grab(), "purple_profile")
                self.log(T("launchers.purple.launcher.launch_l2m_the_window_with"),
                         level="warn", shot=shot)
                continue
            self.inp.click(okb[0], okb[1], hover=True, after=0)
            t0 = time.time()
            while time.time() - t0 < 45:
                self.log.sleep(2)
                if self.pu_is_profile(ph, n):
                    self.log(T("launchers.purple.launcher.launch_l2m_purple_switched_to", n=n, name=name))
                    self.log.sleep(2)
                    return True
        shot = self.log.shot(self.grab(), "purple_profile")
        self.log(T("launchers.purple.launcher.launch_l2m_could_not_switch", n=n, name=name), level="error", shot=shot)
        return False

    def _pu_escape(self):
        """Close the open Purple menu with the Esc key (clicking "on an empty place" is risky)."""
        import ctypes
        if not self._front(getattr(self, "_ph", 0)):
            return                                     # Esc would go to the game window
        ctypes.windll.user32.keybd_event(0x1B, 0, 0, 0)
        time.sleep(0.05)
        ctypes.windll.user32.keybd_event(0x1B, 0, 2, 0)
        self.log.sleep(0.8)

    def _pu_find_mail(self, ph, mail):
        """The line with the needed account's mail in the "Switch account" submenu -> screen (x, y) or None.
                A mail with asterisks in grey font - we read from an enlarged black-and-white copy. Only a line where the
                "@"/domain and the start of the mail from the settings were read. The "Sign in with another account" and "Log out" lines are never touched."""
        from core.diamond_ocr import binarize
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return None
        x, y, _w, _h = self.win.rect(ph)
        rx, ry, rw, rh = x + 1100, y + 430, 520, 230
        a = self.grab().crop(rx, ry, rw, rh)
        if a is None:
            return None
        found = []
        for thr, sc in ((150, 3), (120, 3), (180, 4)):
            for l in ocr.read(binarize(a, thr=thr, sat=70, scale=sc)):
                t = (l["text"] or "").lower()
                cx = rx + (l["x"] + l["w"] / 2 - 12) / sc
                cy = ry + (l["y"] + l["h"] / 2 - 12) / sc
                found.append((t, cx, cy))
            mails = [(t, cx, cy) for t, cx, cy in found
                     if ("@" in t or "icloud" in t or "mail." in t or ".com" in t or ".ru" in t)
                     and "войти" not in t and "выход" not in t]
            hit = next(((cx, cy) for t, cx, cy in mails
                        if re.search(r"(^|[^a-z])" + re.escape(mail.lower()), re.sub(r"^\W*nc\s*", " ", t))), None)
            if hit:
                return hit
            if len({round(cy / 10) for _, _, cy in mails}) == 1 and mails:
                # the list has one mail (the second account) - it is that one, even if the start was read crookedly
                return mails[0][1:]
        self.log(T('launchers.purple.launcher.launch_l2m_read_in_the', v=' | '.join((t for (t, _, _) in found))[:200] or T("common.nothing")))
        return None

    def pu_panel_open(self, ph):
        """Is the "Multi-account" panel open? (by the title text - the picture anchor is unreliable here,
                and an extra click on the people button CLOSES the panel)."""
        return bool(self._pu_find(ph, ["многоаккаунт", "учетная запись"], (800, 495, 460, 70)))

    def pu_open_panel(self, ph):
        """Open the multi-account panel only if it is closed (the people button is a toggle)."""
        if self.pu_panel_open(ph):
            return True
        self.lclick(ph, 1215, 719, 1266, 820)
        self.log.sleep(1.3)
        return self.pu_panel_open(ph)

    @staticmethod
    def countdown_min(text):
        """Minutes left by a "HH:MM:SS" timer on the Purple game button (09.12: "03:15:05" instead of "Play" - the server is
                closed until the time runs out) or None."""
        m = re.search(r"(?<!\d)(\d{1,2})\s*:\s*(\d{2})\s*:\s*(\d{2})(?!\d)", text or "")
        if not m or int(m.group(2)) > 59 or int(m.group(3)) > 59:
            return None
        return int(m.group(1)) * 60 + int(m.group(2)) + 1

    def pu_update_rx(self):
        """(button, progress) regexes of the L2M update in Purple - from plugins/l2m/game.yaml purple_update (OCR words are data)."""
        g = (getattr(self, "games", None) or {}).get("l2m")
        pu = (g.d.get("purple_update") if g is not None else None) or {}
        if not pu.get("button"):
            return None, None
        return re.compile(pu["button"], re.I), re.compile(pu.get("progress") or "(?!)", re.I)

    def pu_countdown(self, ph):
        """The timer in place of the "Play" button (relative area of the 1266x820 window) - minutes, or None."""
        try:
            return self.countdown_min(" ".join(t for t, _, _ in self._pu_lines(ph, 800, 680, 400, 80)))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return None

    def pu_state(self, ph):
        prun = bool(self.find_rel(ph, "pu_running"))
        if self.find_rel(ph, "pu_multi"):
            return "multi", prun
        if self.find_rel(ph, "pu_play"):
            return "play", prun
        if self.find_rel(ph, "pu_home"):
            return "home", prun
        return ("running" if prun else ""), prun

    def pu_main_running(self, ph, raw, timeout=150):
        """Bring the game page to "main running" (press "Launch" if needed). True - the main one is running."""
        t0 = time.time()
        clicked = False
        before = len(raw())
        before_set = set(raw())
        while time.time() - t0 < timeout:
            self.log.check_stop()
            self.win.activate(ph)
            self.log.sleep(0.6)
            if self._pu_gear_open(ph):
                # the gear window stayed open (for example the run was stopped in the middle of a choice) - we close it with Esc
                self.log(T("launchers.purple.launcher.launch_l2m_the_gear_window"))
                self._pu_close_gear(ph)
                continue
            st, prun = self.pu_state(ph)
            if st == "multi" and not clicked:
                prun = True          # the multi-account panel exists only while the main account is running
            if prun:
                if clicked:
                    # "Running" appears at once, and the game window - after 20-40 s: we wait for it, otherwise we will confuse the next window
                    t1 = time.time()
                    while time.time() - t1 < 90 and len(raw()) <= before:
                        self.log.sleep(1)
                    self.log(T('launchers.purple.launcher.launch_l2m_the_main_account', v=T("launchers.purple.opened") if len(raw()) > before else T("launchers.purple.not_opened_caps")))
                    self._handover(raw, before_set)
                return True
            if st == "home":
                self.lclick(ph, 416, 251, 1266, 820)
                self.log.sleep(1.5)
            elif st == "play" and not clicked:
                if getattr(self, "main_off", lambda: False)():
                    # 01.12 (your correction): the gear rows open without the main one too - we do not launch it, we go on
                    self.log(T("launchers.purple.launcher.launch_l2m_the_main_account"))
                    return True
                before = len(raw())
                before_set = set(raw())
                if not self.vram_ok("L2M основной аккаунт"):
                    return False
                self.log(T("launchers.purple.launcher.launch_l2m_profile_2_launching"))
                self.lclick(ph, 1070, 718, 1266, 820)
                clicked = True
                t1 = time.time()
                while time.time() - t1 < 90 and len(raw()) <= before and not self.find_rel(ph, "pu_running"):
                    self.log.sleep(1)
            else:
                if time.time() - t0 > 20 and not getattr(self, "_pu_wait_said", False):
                    self._pu_wait_said = True
                    self.log(T('launchers.purple.launcher.launch_l2m_waiting_for_the', v=st or T("launchers.purple.not_recognized")), level="warn",
                             shot=self.log.shot(self.grab(), "purple_main_wait"))
                self.log.sleep(1.5)
        self._pu_wait_said = False
        self.log(T("launchers.purple.launcher.launch_l2m_the_main_account"), level="warn",
                 shot=self.log.shot(self.grab(), "purple_main_fail"))
        return False

    def _pu_rows(self, ph):
        """Gear window: account rows [(screen y, checked?)] from top to bottom."""
        x, y, _w, _h = self.win.rect(ph)
        scr = self.grab()
        rows = []
        for t, sx, sy in self._pu_lines(ph, 380, 40, 560, 740):
            # an account row is any row with a checkbox square on the left (mail or name, for example a Google account name);
            # the title, "Add account", the hint "Cannot select more than 1", OK - are not rows
            if any(w in t for w in ("управление", "добавить", "нельзя", "выбрать более")) or t.strip() in ("ок", "ok", "оk"):
                continue
            px = [scr.pixel(x + 450 + dx, int(sy) + dy) for dx in (-3, 0, 3) for dy in (-3, 0, 3)]
            px = [p for p in px if p is not None]
            bright = sum(int(min(p[:3])) for p in px) / max(1, len(px))
            edge = max((int(min(p[:3])) for p in (scr.pixel(x + 450 + dx, int(sy)) for dx in range(6, 12))
                        if p is not None), default=0)
            if bright > 110 or edge >= 40:               # checked (white ~240) or an empty square with a light frame (~56)
                if not any(abs(int(sy) - r[0]) < 20 for r in rows):
                    rows.append((int(sy), bright > 110, ""))
        rows.sort()
        # each row's mark - by a separate black-and-white strip to the right of the "nc" icon (the common OCR splits the mail)
        scr2 = self.grab()
        return [(ry, on, self._row_key(ph, ry) or self.mail_key(t0), self._row_sig(scr2, ph, ry)) for (ry, on, t0) in rows]

    @staticmethod
    def _sig_dist(a, b):
        try:
            return bin(int(a, 16) ^ int(b, 16)).count("1")
        except (ValueError, TypeError):
            return 999

    def _row_sig(self, scr, ph, ry):
        """"Fingerprint" of a gear row by the picture of the mail text (without OCR): the same row is drawn the same,
                wherever Purple puts it. 96x10 points -> 240 hex."""
        import numpy as np
        from PIL import Image
        x, _y, _w, _h = self.win.rect(ph)
        if scr is None:
            return ""
        a = scr.crop(x + 503, ry - 11, 300, 22)
        if a is None:
            return ""
        g = np.clip(np.asarray(a).astype(int).min(axis=2), 0, 255)
        strong = g > 150                                      # text frame - by bright points (robust to noise)
        cols, rws = np.where(strong.any(axis=0))[0], np.where(strong.any(axis=1))[0]
        if not len(cols):
            return ""
        g = g[rws[0]:rws[-1] + 1, cols[0]:cols[-1] + 1].astype("uint8")
        im = np.asarray(Image.fromarray(g).resize((96, 10), Image.BOX)).astype(int)
        bits = (im > im.mean()).flatten()
        return "%0240x" % int("".join("1" if b else "0" for b in bits), 2)

    def _row_key(self, ph, ry):
        from core.diamond_ocr import binarize
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return ""
        x, _y, _w, _h = self.win.rect(ph)
        a = self.grab().crop(x + 500, ry - 14, 300, 28)
        if a is None:
            return ""
        for thr in (150, 110):
            ls = [l["text"] for l in ocr.read(binarize(a, thr=thr, sat=70, scale=3)) if (l["text"] or "").strip()]
            k = self.mail_key(" ".join(ls))
            if k:
                return k
        return ""

    _LAT = str.maketrans("аеорсхукмтнвді", "aeopcxykmthbgi")

    @staticmethod
    def latin(t):
        """Mails - in Latin letters: OCR confuses similar letters (Cyrillic look-alikes -> Latin)."""
        return (t or "").lower().translate(PurpleMixin._LAT)

    @staticmethod
    def mail_key(t):
        """Gear row mark: the start of the mail up to the asterisks (a short prefix) or a name (a short name)."""
        t = (t or "").lower().strip()
        t = re.sub(r"^(nc|пс|g|[^\w])+\s*", "", t)             # the "nc"/"G" icon before the mail
        t = re.split(r"[*•@\s]", t)[0]
        k = PurpleMixin.latin(re.sub(r"[^\w.]", "", t))[:16]   # a Cyrillic look-alike spelling and the Latin one are the same thing
        if re.search(r"(cl|c1|ci)[o0]ud|\.(com|ru|net)$|mail\.", k):
            return ""                                         # only the domain was read - not a mark
        return k

    def _pu_gear(self, ph):
        """Open "Manage multi-account" (the gear in the panel). True - opened."""
        for att in range(3):
            self.win.activate(ph)
            self.log.sleep(0.5)
            if self._pu_gear_open(ph):            # the window is already open (left over from the previous step)
                return True
            self.pu_open_panel(ph)                # the gear lives in the multi-account panel - first open the panel
            self.lclick(ph, 1208, 532, 1266, 820)
            self.log.sleep(1.5)
            if self._pu_gear_open(ph):
                return True
            self.log.shot(self.grab(), f"purple_gear_fail{att + 1}")
            self.log.sleep(1)
        return False

    def _pu_close_gear(self, ph):
        """Close the leftover gear window: Esc, and if Purple did not understand Esc - OK (only a change of the selected row)."""
        self._pu_escape()
        if self._pu_gear_open(ph):
            self._pu_ok(ph)
            self.log.sleep(1.2)
        return not self._pu_gear_open(ph)

    def _pu_gear_open(self, ph):
        """Is the "Manage multi-account" window open (with 8 rows it is taller - we search widely)."""
        return bool(self._pu_find(ph, ["управление много", "добавить аккаунт"], (300, 0, 700, 420)))

    def pu_play_ready(self, ph):
        """The launch button of the selected account in the multi-account panel is active (bright blue/violet), not grey."""
        x, y, _w, _h = self.win.rect(ph)
        a = self.grab().crop(x + 1165, y + 592, 62, 62)
        if a is None:
            return False
        a = a.astype(int)
        blue = ((a[:, :, 2] > 200) & (a[:, :, 2] - a[:, :, 1] > 110)).sum()
        return blue >= 25

    def _pu_panel_name(self, ph):
        """The nick of the selected account in the "Multi-account" panel (the row with the launch button)."""
        from core.diamond_ocr import binarize
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return ""
        x, y, _w, _h = self.win.rect(ph)
        scr = self.grab()
        a = scr.crop(x + 893, y + 598, 290, 28)          # only the nick row (to the right of the "nc" icon, above the server)
        if a is None:
            return ""
        from PIL import Image
        import numpy as np
        plain = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
        for img, sc in ((plain, 3), (binarize(a, thr=120, sat=70, scale=3), 1), (binarize(a, thr=90, sat=70, scale=3), 1)):
            ls = [l["text"].strip() for l in ocr.read(img, sc) if l["text"].strip()]
            if ls:
                return ls[0]
        return ""

    # ---------- protection: dangerous presses in Purple are forbidden by code ----------
    # Taboo: the trash cans (delete account) at the end of the gear rows, "Log out", "Sign in with another account", any
    # confirmations of deletion/log out. If such a window still appeared - only "Cancel"/Esc, never OK.
    DANGER = ("удал", "выход", "выйти", "разлогин", "войти через другой", "другую учетную", "другую учётную",
              "отвяз", "logout", "log out", "delete", "remove")

    def pu_danger(self, ph):
        """A deletion/log-out question on the Purple screen? -> text or ''."""
        txt = " ".join(t for t, _, _ in self._pu_lines(ph, 250, 150, 800, 560))
        return next((d for d in self.DANGER if d in txt), "") and txt[:160]

    def pu_cancel_danger(self, ph):
        """A dangerous question on the screen - we answer "Cancel" (or Esc). True - there was such a question."""
        why = self.pu_danger(ph)
        if not why:
            return False
        c = next(((sx, sy) for t, sx, sy in self._pu_lines(ph, 250, 150, 800, 560) if t.strip() in ("отмена", "нет", "cancel")),
                 None)
        if c:
            self.inp.click(c[0], c[1], hover=True, after=0)
            self.log.sleep(1)
        else:
            self._pu_escape()
        shot = self.log.shot(self.grab(), "purple_danger")
        self.log(T("launchers.purple.launcher.launch_l2m_purple_asks_about", why=why),
                 level="error", shot=shot)
        return True

    def _pu_gear_click(self, ph, x, y):
        """A click in the gear window: only the checkmark column (the trash cans on the right of the rows are taboo)."""
        wx, _wy, _w, _h = self.win.rect(ph)
        if x > wx + 450 + 40:
            self.log(T("launchers.purple.launcher.launch_l2m_the_click_is", x=x, y=y), level="error")
            return False
        if not self._front(getattr(self, "_ph", 0)):
            return False
        self.inp.click(x, y, hover=True, after=0)
        return True

    def _pu_ok(self, ph):
        """OK at the bottom of the gear window - only if it really is the gear window and has no deletion/log-out question."""
        if self.pu_danger(ph):
            self.pu_cancel_danger(ph)
            raise RuntimeError("Purple показал вопрос об удалении/выходе - запуск остановлен")
        if not self._pu_gear_open(ph):
            self.log(T("launchers.purple.launcher.launch_l2m_this_is_not"), level="warn")
            self._pu_escape()
            return
        b = next(((sx, sy) for t, sx, sy in self._pu_lines(ph, 380, 40, 560, 760)
                  if t.strip().replace("0", "о") in ("ок", "ok", "оk")), None)
        wx, wy, _w, _h = self.win.rect(ph)
        if b:
            self._pu_ok_rel = (b[0] - wx, b[1] - wy)              # where OK was last read (for a frame where it is not read)
        elif getattr(self, "_pu_ok_rel", None):
            # 09.12 09:22: OK was not read, Esc CANCELLED the choice - the agent then took the old nick for the new row
            b = (wx + self._pu_ok_rel[0], wy + self._pu_ok_rel[1])
            self.log(T("launchers.purple.ok_by_memory"))
        if b and self._front(ph):
            self.inp.click(b[0], b[1], hover=True, after=0)
            return True
        self.log(T("launchers.purple.launcher.launch_l2m_ok_unread"), level="warn")
        self._pu_escape()
        return False

    def _pu_ok_sure(self, ph, tries=3):
        """OK in the gear and make sure the window closed: under load Purple sometimes "eats" the click,
                the window stays open and the choice is not applied (that is how one account was once "launched" under a closed window)."""
        for _ in range(tries):
            if not self._pu_gear_open(ph):
                return True
            if not self._pu_ok(ph):
                return False                          # closed by Esc: the choice is NOT applied (select_row tries again)
            t = time.time()
            while time.time() - t < 5:
                self.log.sleep(0.6)
                if not self._pu_gear_open(ph):
                    return True
        return not self._pu_gear_open(ph)

    def pu_select_row(self, ph, i):
        """Make row i (0..) active: remove the old tick, put the new one, OK; Purple may "lag" -
                after OK we open the window once more and check that exactly this row is ticked. -> (ok?, total rows)."""
        for att in range(1, 4):
            if not self._pu_gear(ph):
                self.log(T("launchers.purple.launcher.launch_l2m_the_gear_window"), level="warn")
                continue
            rows = self._pu_rows(ph)
            if i >= len(rows):
                self._pu_ok(ph)
                self.log.sleep(1)
                return False, len(rows)
            x, _y, _w, _h = self.win.rect(ph)
            self._pu_changed = True
            if rows[i][1] and sum(r[1] for r in rows) == 1:
                self._pu_changed = False
                self._pu_ok(ph)                       # the needed row is already selected - we just close the window
                self.log.sleep(1.2)
                return True, len(rows)
            for j, r in enumerate(rows):
                if r[1] and j != i:
                    self._pu_gear_click(ph, x + 450, r[0])
                    self.log.sleep(1.2)
            if not rows[i][1]:
                self._pu_gear_click(ph, x + 450, rows[i][0])
                self.log.sleep(1.2)
            if self.pu_cancel_danger(ph):
                raise RuntimeError("Purple показал вопрос об удалении/выходе - запуск остановлен")
            rows2 = self._pu_rows(ph)
            good = len(rows2) == len(rows) and [r[1] for r in rows2] == [j == i for j in range(len(rows))]
            if not good:
                self.log.shot(self.grab(), f"purple_sel{i + 1}_a{att}_after")
                self.log(T('launchers.purple.launcher.launch_l2m_after_clicks_rows', v=len(rows2), v2=[j + 1 for (j, r) in enumerate(rows2) if r[1]] or T("common.none_f")), level="warn")
            if not good:
                self.log(T("launchers.purple.launcher.launch_l2m_the_ticks_are", att=att), level="warn")
                continue                              # we do not close the window - on the next attempt we fix the ticks in it
            if not self._pu_ok_sure(ph):
                self.log.shot(self.grab(), f"purple_ok_stuck{i + 1}")
                self.log(T("launchers.purple.launcher.launch_l2m_after_ok_the", att=att), level="warn")
                continue
            self.log.sleep(1.2)
            # that Purple switched is checked by the nick at the launch button (launch_l2m_profile2), without reopening the menu
            return True, len(rows)
        self._pu_escape()
        return False, 0

    def _pu_rowmap_path(self):
        return os.path.join(AGENT_ROOT, "purple_rows.json")

    def _pu_rowmap(self):
        import json
        try:
            with open(self._pu_rowmap_path(), encoding="utf-8") as f:
                return {k: int(v) for k, v in json.load(f).items()}
        except (OSError, ValueError):
            return {}

    def _pu_rowmap_set(self, k, i):
        import json
        m = {kk: v for kk, v in self._pu_rowmap().items() if v != i}     # row i now belongs to this nick
        m[k] = i
        with open(self._pu_rowmap_path(), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    def _opened(self, nick, raw, nick_of, names):
        return any(self.canon(nick_of(h), names) == nick for h in raw())

    LOGIN_WORDS = ("идентификатор/электрон", "номер телефона", "qr-код", "оставаться в системе", "регистрация",
                   "пароль", "password")

    def pu_login_prompt(self, ph):
        """Purple asks to sign in again (the account has not authorised for long): the "Global / ID / QR code" window."""
        txt = " ".join(t for t, _, _ in self._pu_lines(ph, 150, 60, 950, 700))
        return sum(w in txt for w in self.LOGIN_WORDS) >= 2

    def pu_dismiss_login(self, ph, nick):
        """Close the sign-in window (Esc, then the window cross) - the agent never types passwords."""
        self._pu_escape()
        if self.pu_login_prompt(ph):
            self.lclick(ph, 849, 172, 1266, 820)              # the cross in the top right corner of the sign-in window
            self.log.sleep(1.2)
        shot = self.log.shot(self.grab(), "purple_login")
        self.log(T('launchers.purple.launcher.launch_l2m_purple_asks_to', v=nick or T("common.account")), level="warn", shot=shot)
        if nick:
            self.say(T("launchers.purple.launcher.l2m_purple_asks_to_sign", nick=nick))

    def launch_selected(self, ph, raw, nick):
        """Launching the selected row: button -> wait for the window. Purple asks for a password - skip with a message.
                The window did not open - one more attempt, then a shot and a message (not silently on to the next)."""
        for att in (1, 2):
            if self._pu_gear_open(ph) and not self._pu_ok_sure(ph):
                shot = self.log.shot(self.grab(), "purple_gear_stuck")
                self.log(T("launchers.purple.launcher.launch_l2m_the_gear_window", nick=nick), level="warn", shot=shot)
                return False
            t1 = time.time()
            while time.time() - t1 < 6 and not self.pu_play_ready(ph):
                self.log.sleep(0.5)
            if not self.pu_play_ready(ph):
                if self._opened_any_new(raw, None):
                    return True
                shot = self.log.shot(self.grab(), "purple_play_grey")
                self.log(T("launchers.purple.launcher.launch_l2m_the_launch_button", nick=nick), level="warn", shot=shot)
                self._grey = True
                return False
            if not self.vram_ok(f"L2M {nick}"):
                return False
            before_set = set(raw())
            self.log(T("launchers.purple.launching", nick=nick, second=T("launchers.purple.second_try") if att > 1 else ''))
            self.win.activate(ph)
            self.lclick(ph, 1195, 622, 1266, 820)
            t1 = time.time()
            while time.time() - t1 < 75:
                self.log.sleep(1.5)
                if self._opened_any_new(raw, before_set):
                    self.log(T("launchers.purple.launcher.launch_l2m_the_window_opened", nick=nick))
                    self.log.sleep(3)
                    self._handover(raw, before_set)
                    return True
                if time.time() - t1 > 4 and self.pu_login_prompt(ph):
                    self.pu_dismiss_login(ph, nick)
                    return False
            shot = self.log.shot(self.grab(), "purple_no_window")
            self.log(T("launchers.purple.launcher.launch_l2m_the_game_window", nick=nick, att=att), level="warn", shot=shot)
        self.say(T("launchers.purple.launcher.l2m_the_account_is_selected", nick=nick))
        return False

    @staticmethod
    def _opened_any_new(raw, before_set):
        return before_set is not None and any(h not in before_set for h in raw())

    def _pu_emap_path(self):
        return os.path.join(AGENT_ROOT, "purple_accounts.json")

    def _emap_lookup(self, emap, sig):
        """Nick by the row fingerprint (we allow small rendering differences)."""
        if not sig:
            return ""
        best = min(((self._sig_dist(sig, k), v.get("nick", "")) for k, v in emap.items() if isinstance(v, dict)),
                   default=(999, ""))
        return best[1] if best[0] <= 60 else ""

    def _emap_store(self, emap, sig, nick, label):
        # one account - one row: a nick confirmed here is removed from other rows (09.12: an old wrong lesson kept 06aHa
        # in two rows - every launch rechecked both)
        for k in [k for k, v in emap.items() if isinstance(v, dict)
                  and (self._sig_dist(k, sig) <= 60 or (nick and v.get("nick") == nick))]:
            emap.pop(k)
        emap[sig] = {"nick": nick, "label": label}
        self._pu_emap_save(emap)

    def _app_nick(self, label, names):
        """Nick by the login from the app: the row mark is the start of the mail. Only an unambiguous match."""
        try:
            rows = (getattr(self, "accounts", None) or (lambda: []))() or []
        except Exception:
            rows = []
        kk = self.latin(label)
        hits = [r.get("nickname") for r in rows if str(r.get("game", "")).lower().replace(" ", "").startswith("l2")
                and r.get("login_local") and (self.latin(str(r["login_local"])).startswith(kk)
                                              or (len(str(r["login_local"])) >= 3 and kk.startswith(self.latin(str(r["login_local"])))))]
        return (self.canon(hits[0], names) or hits[0]) if len(hits) == 1 else ""

    def _pu_emap(self):
        """Mail mark -> nick (learned by the nick at the launch button; can be fixed by hand in purple_emails.json)."""
        import json
        try:
            with open(self._pu_emap_path(), encoding="utf-8") as f:
                return dict(json.load(f))
        except (OSError, ValueError):
            return {}

    def _pu_emap_save(self, m):
        import json
        with open(self._pu_emap_path(), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    def _pu_emap_from_app(self, emap, keys, names):
        """The "mail -> nick" link from the app (L2M account logins): the row mark is the start of the mail. We take only
                unambiguous matches and only for rows the agent has not yet checked by the nick at the button."""
        try:
            rows = (getattr(self, "accounts", None) or (lambda: []))() or []
        except Exception:
            rows = []
        accs = [(self.latin(str(r.get("login_local") or "")), r.get("nickname")) for r in rows
                if str(r.get("game", "")).lower().replace(" ", "").startswith("l2") and r.get("login_local")]
        changed = False
        for k in keys:
            if not k or k in emap:
                continue
            kk = self.latin(k)
            hits = [n for loc, n in accs if loc.startswith(kk) or (len(loc) >= 3 and kk.startswith(loc))]
            if len(hits) == 1:
                cn = self.canon(hits[0], names) or hits[0]
                emap[k] = cn
                changed = True
        if changed:
            self._pu_emap_save(emap)
            self.log(T("launchers.purple.email_map", pairs=', '.join((f'{k}={v}' for (k, v) in emap.items()))))

    def _pu_wait_name(self, ph, names, prev="", timeout=6):
        """The nick at the launch button after choosing a row: we wait until Purple updates it and read twice the same.
                -> (nick from the list or '', as read)."""
        last, raw_name = None, ""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.log.sleep(0.6)
            self.pu_open_panel(ph)                               # after OK the panel could have closed
            raw_name = self._pu_panel_name(ph)
            cn = self.canon(raw_name, names)
            if cn and cn == prev and time.time() - t0 < 3:
                continue                                         # Purple still shows the previous nick - we wait for the change
            if cn and cn == last:
                return cn, raw_name
            last = cn
        return last or "", raw_name

    def _handover(self, raw, before_set):
        """A new window is at once brought to hunting and put to sleep (on_new from Runner), and only then the next one is launched -
                otherwise several awakened clients load the PC at the same time."""
        cb = getattr(self, "on_new", None)
        if not cb:
            return
        new = [w for w in raw() if w not in before_set]
        if getattr(self, "_pending", None) is not None:
            self._pending_new = new               # launch "ahead": we bring the window up later, while the next ones load
            return
        for h in new:
            try:
                cb(h)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(T("launchers.purple.launcher.launch_l2m_the_new_window", h=h, e=e), level="warn")

    def launch_l2m_profile2(self, raw, missing, nick_of, on_new=None):
        """Accounts of the second Purple profile: the main one + all from the gear whose windows are missing. missing - nicks without windows.
                raw() - all L2M windows; nick_of(h) - the nick from the window title. At the end Purple returns to profile 1."""
        from core.cycle import nick_key
        ph = self.find_launcher(PURPLE_EXE, 600, 400, 90, PURPLE_PATH)
        if not ph:
            self.log(T("launchers.purple.launcher.launch_l2m_window_missing"), level="error")
            return False
        if self.win.is_min(ph) or self.win.is_max(ph):
            self.win.restore(ph)
        self.win.move(ph, 726, 349, 1266, 820)
        self.log.sleep(0.8)
        want = {nick_key(n) for n in missing}
        opened = lambda: {nick_key(nick_of(h)) for h in raw()}
        self.on_new = on_new
        self._ph = ph
        switching = getattr(self, "pu_switch_on", False)
        try:
            if switching:
                if not self.pu_switch_profile(ph, 2):
                    return False
            elif not self.pu_is_profile(ph, 1):
                # all accounts in the gear are NickName; the agent never touches the account menu
                shot = self.log.shot(self.grab(), "purple_profile")
                self.log(T("launchers.purple.launcher.launch_l2m_purple_is_not"), level="error", shot=shot)
                return False
            if not self.pu_main_running(ph, raw):
                self.log(T("launchers.purple.launcher.launch_l2m_the_main_account"), level="warn")
                return False
            self.log(T("launchers.purple.launcher.launch_l2m_purple_is_on"))
            self.log.sleep(3)
            # In character order. Purple re-sorts the rows in the gear (mails shift), so
            # we look for the row by the MAIL MARK (a short prefix of the mail), and the "mail -> nick" link is checked and learned
            # by the nick at the launch button.
            names = list(getattr(self, "l2m_order", []) or [])
            for n in missing:
                if n not in names:
                    names.append(n)
            todo = sorted(missing, key=lambda n: names.index(n) if n in names else 99)
            emap = self._pu_emap()
            queue = list(todo)
            requeued = set()
            # [purple] launch_ahead = N: while a new window loads, Purple already launches the next ones (up to N windows
            # wait for their turn). A window is brought to hunting and sleep in launch order. 1 - strictly one by one.
            ahead = max(1, int(getattr(self, "launch_ahead", 1) or 1))
            self._pending = [] if ahead > 1 and on_new else None

            def verify(nick, sig, label, tag, hs):
                new = {self.canon(nick_of(h), names) for h in hs} - {""}
                if not sig or not new:
                    return
                if nick not in new:
                    other = sorted(new)[0]
                    self._emap_store(emap, sig, other, label)
                    self.log(T("launchers.purple.launcher.launch_l2m_in_there_turned", tag=tag, other=other, nick=nick), level="warn")
                    if nick not in requeued:
                        requeued.add(nick)
                        queue.append(nick)             # the needed account is not launched yet - we look for it once more
                else:
                    self._emap_store(emap, sig, nick, label)

            def flush_one():
                rec = self._pending.pop(0)
                for h in rec[4]:
                    try:
                        if self.win.exists(h):
                            on_new(h)
                    except Exception as e:
                        if isinstance(e, Stopped):
                            raise
                        self.log(T("launchers.purple.launcher.launch_l2m_the_new_window", h=h, e=e), level="warn")
                verify(*rec)

            while queue or self._pending:
                if self._pending and (not queue or len(self._pending) >= ahead):
                    flush_one()
                    continue
                nick = queue.pop(0)
                self.log.check_stop()
                if self._opened(nick, raw, nick_of, names):
                    continue
                if self.pu_login_prompt(ph):
                    self.pu_dismiss_login(ph, "")
                tried = set()
                retried = set()
                found = False
                for _step in range(10):
                    self.win.activate(ph)
                    self.log.sleep(0.5)
                    prev = self.canon(self._pu_panel_name(ph), names) if self.pu_panel_open(ph) else ""
                    if not self._pu_gear(ph):
                        self.log(T("launchers.purple.launcher.launch_l2m_the_gear_window"), level="warn")
                        break
                    rows = self._pu_rows(ph)
                    # who is in which row: by the row fingerprint (learned), otherwise by the login from the app (mail mark)
                    who = []
                    for r in rows:
                        label, sig = (r[2] if len(r) > 2 else ""), (r[3] if len(r) > 3 else "")
                        known = self._emap_lookup(emap, sig)
                        if not known and label:
                            known = self._app_nick(label, names)
                        who.append((known, label, sig))
                    # 09.12: one nick learned for two rows (a wrong lesson) - neither row is trusted, both are checked anew
                    dup = {k for k in (w[0] for w in who) if k and sum(1 for w in who if w[0] == k) > 1}
                    if dup:
                        self.log(T("launchers.purple.rows_same_nick", v=", ".join(sorted(dup))), level="warn")
                        who = [("" if w[0] in dup else w[0], w[1], w[2]) for w in who]
                    order = sorted(range(len(rows)), key=lambda j: (
                        0 if who[j][0] == nick else 1 if not who[j][0] else 2))
                    order = [j for j in order if (who[j][2] or str(j)) not in tried]
                    if not order:
                        self._pu_close_gear(ph)
                        break
                    i = order[0]
                    known, label, sig = who[i]
                    tried.add(sig or str(i))
                    tag = label or f"строка {i + 1}"
                    self.log(T("launchers.purple.choosing", nick=nick, tag=tag, note='' if known == nick else T("launchers.purple.known_from_experience", known=known) if known else T("launchers.purple.unknown_account")))
                    ok, _ = self.pu_select_row(ph, i)
                    if not ok:
                        continue
                    cn, raw_name = self._pu_wait_name(ph, names, prev if getattr(self, "_pu_changed", True) else "")
                    if getattr(self, "_pu_changed", True) and prev and cn == prev and known != prev:
                        # another row was chosen, but the nick at the button did not change: the choice was not applied -
                        # do not learn "this row is <prev>" and try the same row again (09.12: 1715 was lost this way)
                        self.log(T("launchers.purple.choice_not_applied", tag=tag, v=prev), level="warn")
                        if (sig or str(i)) not in retried:
                            retried.add(sig or str(i))
                            tried.discard(sig or str(i))
                        continue
                    if cn and sig:
                        self._emap_store(emap, sig, cn, label)
                    if cn == nick or (not cn and known == nick):
                        # the nick at the button was not read, but the row is known as the needed one - we launch; the window is checked by the title
                        found = True
                        if not cn:
                            self.log(T("launchers.purple.launcher.launch_l2m_the_nick_at", tag=tag, nick=nick))
                        break
                    if not cn and not known:
                        # the row is unfamiliar and the nick at the button is not readable (happens with nicks with rare letters). 07.12 (your
                        # rule): it may be launched only if it is surely not an already open account - that is, every
                        # open account is known in ANOTHER row. Otherwise we do not touch it: a double login would knock out a working window.
                        running = {self.canon(nick_of(h), names) for h in raw()} - {""}
                        located = {who[j][0] for j in range(len(who)) if j != i and who[j][0]}
                        if running <= located:
                            found = True
                            self.log(T("launchers.purple.launcher.launch_l2m_the_nick_at", tag=tag))
                            break
                        unsure = ", ".join(sorted(running - located))
                        self.log(T("launchers.purple.launcher.launch_l2m_the_nick_at", tag=tag, unsure=unsure), level="warn")
                        continue
                    self.log(T("launchers.purple.launcher.launch_l2m_is_but_is", tag=tag, v=cn or '«' + (raw_name or '?') + '»', nick=nick))
                if not found:
                    shot = self.log.shot(self.grab(), "purple_nick_notfound")
                    self.log(T("launchers.purple.launcher.launch_l2m_did_not_find", nick=nick), level="warn", shot=shot)
                    self.say(T("launchers.purple.launcher.l2m_did_not_find_this", nick=nick))
                    continue
                had = {self.canon(nick_of(h), names) for h in raw()}
                if self._pending is not None:
                    self._pending_new = []
                    self._grey = False
                    if self.launch_selected(ph, raw, nick):
                        self.log(T("launchers.purple.launcher.launch_l2m_is_loading_while", nick=nick, v=len(self._pending) + 1))
                        self._pending.append((nick, sig, label, tag, list(self._pending_new)))
                    elif self._grey and nick not in requeued:
                        # grey button: the row did not switch (29.11 the button kept the previous nick) - once more at the end of the queue
                        requeued.add(nick)
                        queue.append(nick)
                        self.log(T("launchers.purple.launcher.launch_l2m_the_row_did", nick=nick))
                    continue
                if self.launch_selected(ph, raw, nick) and sig:
                    # check by the new window's title: whoever really opened is the one we remember
                    new = {self.canon(nick_of(h), names) for h in raw()} - had - {""}
                    if new and nick not in new:
                        other = sorted(new)[0]
                        self._emap_store(emap, sig, other, label)
                        self.log(T("launchers.purple.launcher.launch_l2m_in_there_turned", tag=tag, other=other, nick=nick), level="warn")
                        if nick not in requeued:
                            requeued.add(nick)
                            queue.append(nick)             # the needed account is not launched yet - we look for it once more
                    elif nick in new:
                        self._emap_store(emap, sig, nick, label)
            return all(self._opened(n, raw, nick_of, names) for n in missing)
        finally:
            self.on_new = None
            self._pending = None
            try:
                if switching:
                    self.pu_switch_profile(ph, 1)                         # the next launch starts from profile 1
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(T("launchers.purple.launcher.launch_l2m_did_not_return", e=e), level="warn")

    # ---------- Purple: Lineage2M ----------
    def pu_violet(self, ph):
        x, y, _w, _h = self.win.rect(ph)
        scr = self.grab()
        v = 0
        for px, py in ((1185, 618), (1195, 630), (1205, 618)):
            p = scr.pixel(x + px, y + py)
            if p is not None:
                r, g, b = int(p[0]), int(p[1]), int(p[2])
                if b > 200 and b - g > 150 and b - r > 80:
                    v += 1
        return v >= 2

    def pu_second_click(self, ph):
        t0 = time.time()
        while time.time() - t0 < 3 and not self.pu_violet(ph):
            self.log.sleep(0.2)
        if not self.pu_violet(ph):
            self.log(T("launchers.purple.launcher.launch_l2m_the_second_account"), level="warn")
            self.lclick(ph, 1200, 623, 1266, 820)
            self.log.sleep(1.5)
            return False
        for i in range(1, 6):
            self.win.activate(ph)
            self.lclick(ph, 1200, 623, 1266, 820)
            t1 = time.time()
            while time.time() - t1 < 4:
                if not self.pu_violet(ph):
                    self.log(T("launchers.purple.second_started", click=T("launchers.purple.from_click", i=i) if i > 1 else ''))
                    return True
                self.log.sleep(0.2)
            self.log(T("launchers.purple.launcher.launch_l2m_purple_did_not"), level="warn")
        return False

    def launch_l2m(self, clients, on_unknown, want=(1, 2)):
        if getattr(self, "main_off", lambda: False)():
            self.log(T("launchers.purple.launcher.launch_l2m_the_main_account"), level="warn")
            return len(clients()) > 0
        # the second Purple profile opens only while the main one is running, so "only the 2nd" = we launch both
        need = 2 if 2 in want else 1
        if getattr(self, "rows_mode", False):
            need = 1                                   # the second and the others - by gear rows (launch_l2m_profile2)
        if len(clients()) >= need:
            self.log(T("launchers.purple.launcher.launch_l2m_the_needed_clients"))
            return True
        ph = self.find_launcher(PURPLE_EXE, 600, 400, 90, PURPLE_PATH)
        if not ph:
            self.log(T("launchers.purple.launcher.launch_l2m_window_missing"), level="error")
            return False
        if self.win.is_min(ph) or self.win.is_max(ph):
            self.win.restore(ph)
        self.win.move(ph, 726, 349, 1266, 820)
        self.log.sleep(0.8)
        self.win.activate(ph)
        self.log.sleep(0.5)
        if self._pu_gear_open(ph):
            self.log(T("launchers.purple.launcher.launch_l2m_the_gear_window"))
            self._pu_close_gear(ph)
        # two accounts are in profile 1 (NickName); Purple could have stayed on profile 2 after a manual game
        if not self.pu_switch_profile(ph, 1):
            self.log(T("launchers.purple.launcher.launch_l2m_purple_is_not"),
                     level="error")
            return False
        t0 = time.time()
        last_st = ""
        unk = 0
        second_clicked = False
        second_ok = False
        tries = 0
        upd_t0 = upd_click = 0.0
        while time.time() - t0 < 360 and len(clients()) < need:
            self.win.activate(ph)
            self.log.sleep(0.6)
            prun = bool(self.find_rel(ph, "pu_running"))
            st = ""
            if self.find_rel(ph, "pu_multi"):
                st = "multi"
            elif self.find_rel(ph, "pu_play"):
                st = "play"
            elif self.find_rel(ph, "pu_home"):
                st = "home"
            elif prun:
                st = "running"
            if not st:
                unk += 1
                if unk in (3, 15):
                    left = self.pu_countdown(ph)
                    if left:
                        # the server is closed until the timer ends: the game is postponed, repeats are useless (09.12: 3 x 8 min)
                        self.log.shot(self.grab(), "purple_countdown")
                        raise GameUpdating(left + 5, T("launchers.purple.server_closed_timer", left=left))
                rx_btn, rx_prog = self.pu_update_rx()
                if rx_btn and unk >= 3 and unk % 3 == 0:
                    # 09.12: an update in place of "Play": press it and wait (the launch time is extended while it installs)
                    lines = self._pu_lines(ph, 800, 680, 400, 80)
                    prog = next((t for t, _, _ in lines if rx_prog.search(t)), None)
                    btn = next(((t, sx, sy) for t, sx, sy in lines if rx_btn.search(t)), None)
                    if prog or btn:
                        upd_t0 = upd_t0 or time.time()
                        if time.time() - upd_t0 > 40 * 60:
                            raise GameUpdating(30, T("launchers.purple.update_timeout", min=40))
                        if prog:
                            self.log(T("launchers.purple.update_wait", t=prog, min=int((time.time() - upd_t0) // 60)))
                        elif time.time() - upd_click > 180:          # one press per 3 min: a second one could pause the download
                            upd_click = time.time()
                            self.log(T("launchers.purple.update_click", t=btn[0]), level="warn")
                            self.inp.click(btn[1], btn[2], after=0)
                        t0 = time.time()                             # the launch time is extended while it installs
                    else:
                        upd_t0 = 0.0
                if unk % 8 == 0:
                    # 07.12 07:03-07:11: Purple had just started, updated and redrew the window - the same "My games" screen
                    # was not recognised by the old window for 8 min, while the second attempt (window found anew) recognised it at once.
                    # Not recognised - we look for the Purple window anew and put it in place
                    ph2 = self.find_launcher(PURPLE_EXE, 600, 400, 90, PURPLE_PATH)
                    if ph2:
                        if ph2 != ph:
                            self.log(T("launchers.purple.launcher.launch_l2m_the_purple_window", ph=ph, ph2=ph2))
                        ph = ph2
                        if self.win.is_min(ph) or self.win.is_max(ph):
                            self.win.restore(ph)
                        self.win.move(ph, 726, 349, 1266, 820)
                        self.log.sleep(0.8)
                if unk == 30:
                    shot = self.log.shot(self.grab(), "unknown_purple")
                    try:
                        diag = f" (окно {ph}, место {self.win.rect(ph)}, на переднем плане {self.win.foreground() == ph})"
                    except Exception:
                        diag = ""
                    self.log(T("launchers.purple.screen_unrecognized", diag=diag), level="warn", shot=shot)
                    on_unknown(None, 0, shot, "")
                self.log.sleep(1.5)
                continue
            unk = 0
            if st != last_st:
                self.log(T("launchers.purple.screen_state", st=st, n=len(clients()), main=T("launchers.purple.main_running") if prun else ''))
                last_st = st
            before = len(clients())
            if st == "home":
                self.lclick(ph, 416, 251, 1266, 820)
                self.log.sleep(1.5)
            elif st == "play":
                if not self.vram_ok("L2M основной аккаунт"):
                    break
                self.lclick(ph, 1070, 718, 1266, 820)
                t1 = time.time()
                while time.time() - t1 < 90 and len(clients()) <= before and not self.find_rel(ph, "pu_running"):
                    self.log.sleep(1)
                self.log.sleep(1.5)
            elif st == "running":
                if second_clicked:
                    self.log.sleep(2)
                else:
                    t1 = time.time()
                    while time.time() - t1 < 90 and len(clients()) < 1:
                        self.log.sleep(0.5)
                    if need == 1:
                        self.log(T('launchers.purple.launcher.launch_l2m_the_main_client', v=T("launchers.purple.client_opened") if clients() else T("launchers.purple.client_not_opened"), v2=int(time.time() - t1)))
                        continue
                    self.log(T('launchers.purple.launcher.launch_l2m_the_main_client', v=T("launchers.purple.client_opened") if clients() else T("launchers.purple.client_not_opened"), v2=int(time.time() - t1)))
                    self.log.sleep(2.5)
                    self.lclick(ph, 1215, 719, 1266, 820)
                    self.log.sleep(1)
            elif st == "multi":
                if prun:
                    second_ok = self.pu_second_click(ph)
                    second_clicked = True
                else:
                    self.log(T("launchers.purple.launcher.launch_l2m_the_panel_is"))
                    self.lclick(ph, 1215, 719, 1266, 820)
                    self.log.sleep(1)
            if second_clicked:
                t1 = time.time()
                while time.time() - t1 < (60 if second_ok else 35) and len(clients()) < 2:
                    self.log.sleep(0.5)
                if len(clients()) >= 2:
                    break
                tries += 1
                if tries >= 4:
                    break
                self.log(T("launchers.purple.launcher.launch_l2m_the_second_client"), level="warn")
                second_clicked = False
                last_st = ""
        self.log(T("launchers.purple.launcher.launch_l2m_clients_in_total", v=len(clients())))
        return len(clients()) >= need
