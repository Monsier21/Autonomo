"""Common functions for all runs (cycle, Collector, diamonds, offline): one place instead of copies in every file.

The rule: if a thing is needed by more than one run, it lives HERE and the files call it. Map: FEATURES.md.
  * nick_key / NickMap - one account under any spelling (look-alike letters), including in memory files;
  * wait_until - wait for a condition by TIME, not by a number of rounds (a number of rounds breaks when we change the pauses);
  * is_sleep_text / sleep_screen - a game's sleeping screen;
  * TUNING - pace (pauses, hover, list wait): edited in config.ini [speed], with no code changes."""
import time

from .layout import GAMES
from .errors import Stopped

# Nicks in window titles are often "stylised": Kazakh and Latin look-alike letters, digits instead of letters (e.g. a Kazakh "ұ" for "у", "0" for "o").
# We bring both the nick from the app and the nick from the title to one "skeleton" - this way they compare reliably.
_LOOK = str.maketrans({
    "ұ": "у", "ү": "у", "ө": "о", "і": "и", "қ": "к", "ғ": "г", "ң": "н", "ә": "а", "һ": "х", "ё": "е", "й": "и",
    "a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у", "k": "к", "m": "м", "t": "т", "h": "н",
    "b": "в", "0": "о", "6": "б", "3": "з"})


def nick_key(s):
    return (s or "").strip().casefold().translate(_LOOK)


def _norm_key(k):
    """'l2m|Nick' -> 'l2m|nick-skeleton' ; 'Nick' -> 'nick-skeleton' (the game prefix before " | " is kept as is)."""
    k = str(k)
    if "|" in k:
        g, n = k.split("|", 1)
        return g + "|" + nick_key(n)
    return nick_key(k)


class NickMap(dict):
    """A "nick -> record" dict for memory files: the key is found by the normalised nick, not letter for letter.
        A file written earlier under one spelling is found by the other spelling (and vice versa); new keys are written as passed."""

    def _k(self, key):
        if dict.__contains__(self, key):
            return key
        nk = _norm_key(key)
        for k in self:
            if _norm_key(k) == nk:
                return k
        return key

    def __getitem__(self, key):
        return dict.__getitem__(self, self._k(key))

    def get(self, key, default=None):
        return dict.get(self, self._k(key), default)

    def __contains__(self, key):
        return dict.__contains__(self, self._k(key))

    def __setitem__(self, key, value):
        dict.__setitem__(self, self._k(key), value)

    def pop(self, key, *a):
        return dict.pop(self, self._k(key), *a)

    def setdefault(self, key, default=None):
        return dict.setdefault(self, self._k(key), default)


def wait_until(log, cond, timeout, step=0.3, cat=None):
    """Wait until cond() becomes true, no longer than timeout seconds. True - waited successfully. Patience is set by TIME:
        the pauses between checks can be changed without changing how long the agent is ready to wait."""
    t0 = time.time()
    while True:
        try:
            if cond():
                return True
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        if time.time() - t0 >= timeout:
            return False
        if cat and hasattr(log, "phase"):
            with log.phase(cat):
                log.sleep(step)
        else:
            log.sleep(step)


def is_sleep_text(t):
    """Screen text - "Swipe across the centre…" (sleep mode / energy saving), in any of the three runs."""
    t = " ".join((t or "").lower().split())
    return "проведите" in t and any(k in t for k in ("энергосбережени", "спящего режима", "экономии энергии"))


def sleep_screen(ctx, game, win, h, kind, grab_pil=None):
    """A sleeping screen that is not "almost black" (Vampir: a ball and a bright line in the centre): by the game's anchor picture or by
        text. One definition for the Collector and diamond reading."""
    try:
        from autonomo import plugins
        names = [n for n in (plugins.get(kind).sleep_anchors if kind in GAMES else ()) if n in game.anchors]
        n, _ = game.detect(ctx.grab(), win, h, names) if names else (None, 0)
        if n:
            return True
        if grab_pil is not None and getattr(ctx, "ocr", None):
            return is_sleep_text(grab_pil())
    except Exception as e:
        if isinstance(e, Stopped):
            raise
    return False


# pace: moved to autonomo/platform/tuning.py - the same dict
from autonomo.platform.tuning import TUNING, configure  # noqa: E402,F401


