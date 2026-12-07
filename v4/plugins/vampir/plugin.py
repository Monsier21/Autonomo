"""Vampir - плагин Autonomo (этап Vampir, шаг 2: обёртка над нынешним кодом сборщика).

Крючки прогона окна перенесены из Collector._one дословно (ветки `g == "vampir"`). Код навыков - plugins/vampir/skills.py.
Включается в config.ini: [autonomo] vampir = on (по умолчанию - прежний Collector._one).
"""
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped
from core.routine import GameHooks


class VampirPlugin(GamePlugin, GameHooks):
    id = "vampir"
    title = "Vampir"
    launcher = "netmarble"

    # ---------- GamePlugin (на этом шаге - через нынешний код) ----------
    def detect(self, screen, window):
        return None

    def wake(self, ctx):
        return True

    def sleep(self, ctx):
        return True

    def skills(self):
        return []

    # ---------- сон и пробуждение ----------
    wake_swipe = 0.22
    sleep_anchors = ("v_sleep", "economy")
    sleep_beats_world = True                 # «Проведите по центру…» (economy) - и сон, и якорь мира

    def settle_by_state(self, runner, h, state, what):
        if state == "bad" and what in ("v_support_toast", "world_menu"):
            if runner.vampir_quick_eco(h):
                return True
        return None

    # ---------- алмазы (фасад для Runner) ----------
    def read_diamonds(self, runner, idx, game, nick, h, inline=False):
        return runner.read_vampir_diamond(idx, game, nick, h)

    # ---------- крючки прогона окна ----------
    def before_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if only and only[1] in ("chests", "dismantle"):   # проверка одного навыка из трея
            st.got += col.vampir_bag(h, nick)
            col.stats[g]["ok"] += 1
            return True
        return False

    def after_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if not (only and only[1] not in ("morning",)):
            try:
                st.got += col.vampir_bag(h, nick)
            except SectionStop:
                col.back(g, h, 3)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                col.log(f"сборщик: Vampir {nick} - сумка: сбой {e!r}", level="warn")


PLUGIN = VampirPlugin()
