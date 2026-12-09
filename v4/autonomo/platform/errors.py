"""Agent exceptions - in one place.

Stopped      - the user stopped the work (F12 / tray menu). It inherits Exception on purpose: background threads
               catch generic Exception and must survive the stop of a single job; so in `except Exception`
               blocks the stop is passed on explicitly: `if isinstance(e, Stopped): raise`.
SectionStop  - the "Finish section" answer in the app: leave the Collector's current section.
"""


class Stopped(Exception):
    """Stop by F12 / from the menu."""


class GameTimeout(Exception):
    """A game in the full cycle did not fit the time limit - skip it, the others go on (not an F12 stop)."""


class SectionStop(Exception):
    """You answered "Finish section" - leave the current section."""


class ClientDropped(Exception):
    """The game client was kicked (the "Не удалось переместиться… перезапустите клиент" window, character selection screen): the account
        is skipped, the window is brought up by the check after the run."""


class GameUpdating(Exception):
    """The game is being patched or its server is closed (09.12: Purple countdown instead of "Play", RF "patch of another
        application", Vampir "additional resources"): attempts are useless - the game is postponed for `minutes`, then checked."""

    def __init__(self, minutes, why):
        super().__init__(why)
        self.minutes = max(5, int(minutes))
        self.why = why
