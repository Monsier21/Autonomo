"""App database backup off the PC: once a day the latest database copy (made by the app's backup container)
is encrypted with WinRAR (AES-256, one password for the whole archive, even file names are hidden) and sent to you in Telegram.

You set the password yourself in config.ini, section [backup], password = ...  and keep it somewhere besides this PC
(password manager, a piece of paper). Without a password the backup is not sent: an unencrypted database is never sent to Telegram.
To restore: download the archive from Telegram, open WinRAR with the password, inside is a plain .sql file.
"""
import glob
import os
import subprocess
import time

from . import safedel

NO_WINDOW = 0x08000000


def latest_dump(folder):
    files = sorted(glob.glob(os.path.join(folder, "*.sql")), key=os.path.getmtime)
    return files[-1] if files else None


def make_archive(rar, src, dst, password):
    """RAR5 + header encryption (-hp). True - if the archive was created."""
    if os.path.exists(dst):
        safedel.remove_file(dst, os.path.dirname(os.path.abspath(dst)), "прежний временный архив бэкапа", audit=False)
    r = subprocess.run([rar, "a", "-ma5", "-m5", "-ep1", "-idq", f"-hp{password}", dst, src],
                       capture_output=True, timeout=300, creationflags=NO_WINDOW)
    return r.returncode == 0 and os.path.exists(dst)


class Backup:
    def __init__(self, cfg, base, tg, log, say):
        self.cfg, self.base, self.tg, self.log, self.say = cfg, base, tg, log, say
        self.stamp = os.path.join(base, "backup_last.txt")
        self.last_try = 0.0

    def opt(self, key, default=""):
        return self.cfg.get("backup", key, fallback=default, raw=True).strip()   # raw: the password may contain %

    def due(self):
        """Once a day, after the time from the settings (04:00 by default)."""
        if self.opt("enabled", "on") == "off":
            return False
        try:
            with open(self.stamp, encoding="utf-8") as f:
                last = f.read().strip()[:10]
        except OSError:
            last = ""
        if time.time() - self.last_try < 3600:      # after a failure - retry at most once an hour
            return False
        return last != time.strftime("%Y-%m-%d") and time.strftime("%H:%M") >= self.opt("time", "04:00")

    def run(self):
        self.last_try = time.time()
        password = self.opt("password")
        if len(password) < 8:
            self.say("backup_pwd", "Бэкап базы не отправлен: задайте пароль (8+ символов) в config.ini, раздел [backup], "
                                   "строка password = ... и сохраните его ещё где-то кроме этого ПК.", False)
            return False
        rar = self.opt("rar", r"C:\Program Files\WinRAR\Rar.exe")
        if not os.path.exists(rar):
            self.say("backup_rar", f"Бэкап базы не отправлен: не найден WinRAR ({rar}).", False)
            return False
        folder = self.opt("dir", os.path.join(os.path.expanduser("~"), "Desktop", "game-tracker", "backups"))
        src = latest_dump(folder)
        if not src:
            self.say("backup_nodump", f"Бэкап базы не отправлен: в {folder} нет копий базы (.sql).", True)
            return False
        age_h = (time.time() - os.path.getmtime(src)) / 3600
        dst = os.path.join(os.environ.get("TEMP", self.base), "game-tracker-backup.rar")
        try:
            if not make_archive(rar, src, dst, password):
                self.say("backup_fail", "Бэкап базы: не удалось создать зашифрованный архив.", True)
                return False
            mb = os.path.getsize(dst) / 2**20
            if mb > 45:
                self.say("backup_big", f"Бэкап базы: архив {mb:.0f} МБ - больше лимита Telegram для ботов, не отправлен.", True)
                return False
            caption = (f"🗄 Бэкап базы приложения ({os.path.basename(src)}, {mb:.1f} МБ). Зашифрован, пароль - ваш из "
                       "config.ini." + (f"\n⚠️ Копии базы уже {age_h:.0f} ч - проверьте контейнер backup." if age_h > 30 else ""))
            if not self.tg.send_document(dst, caption):
                self.log(f"бэкап: Telegram не принял файл ({self.tg.last_error})", level="warn")
                return False
        finally:
            if os.path.exists(dst):
                safedel.remove_file(dst, os.path.dirname(os.path.abspath(dst)), "временный архив бэкапа после отправки", audit=False)
        with open(self.stamp, "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + f" {os.path.basename(src)}\n")
        self.log(f"бэкап: база отправлена в Telegram ({os.path.basename(src)}, {mb:.1f} МБ)")
        return True
