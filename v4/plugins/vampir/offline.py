from autonomo.i18n import T  # noqa: E402
"""Vampir: the offline remainder on the saving screen ("Remaining ..."). Moved from core/collector.py verbatim."""


class VampirOfflineMixin:
    def _left_vampir(self, h, nick):
        g = "vampir"
        self.cur_h = h
        if not self.win.activate(h):
            return None
        self.log.sleep(0.8)
        lines = self.words(g, h)
        left = self._left_from(lines)
        if not left:
            self.log(T("vampir.offline.offline_reserve_vampir_there_is", nick=nick, v=self.full_text(lines)[:160]),
                     level="warn")
        return left
