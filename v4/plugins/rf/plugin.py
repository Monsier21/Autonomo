"""RF Online - плагин Autonomo (этап RF, шаг 2: обёртка над нынешним кодом сборщика).

Крючки прогона окна перенесены из Collector._one дословно (ветки `g == "rf"`). Код навыков - plugins/rf/skills.py.
Включается в config.ini: [autonomo] rf = on (по умолчанию - прежний Collector._one).
"""
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped
from core.routine import GameHooks


class RFPlugin(GamePlugin, GameHooks):
    id = "rf"
    title = "RF Online"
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
    sleep_anchors = ("rf_sleep", "rf_done")

    # ---------- алмазы (фасад для Runner) ----------
    def read_diamonds(self, runner, idx, game, nick, h, inline=False):
        return runner.read_rf_diamond(idx, game, nick, h)

    # ---------- крючки прогона окна ----------
    def before_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if only and only[1] == "dismantle":            # проверка одного навыка из трея
            st.got += col.rf_dismantle(h, nick)
            col.stats[g]["ok"] += 1
            return True
        if only and only[1] == "events":               # проверка одного навыка: меню не трогаем
            st.got += col.rf_event_bar(h, nick)
            col.stats[g]["ok"] += 1
            return True
        if col.on("rf", "events"):
            st.got += col.rf_event_bar(h, nick)
        st.done.add("событие")
        return False

    def after_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if not (only and only[1] not in ("morning",)):
            try:
                st.got += col.rf_dismantle(h, nick)
            except SectionStop:
                col.back(g, h, 3)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                col.log(f"сборщик: RF {nick} - инвентарь: сбой {e!r}", level="warn")

    def settle(self, col, g, h, nick):
        if h in col.__dict__.get("_rf_sched_over", set()):
            # 06.12 15:53 RF Brinisbar (вы: «в сон не кинули»): расписание кончилось (было окно итогов), а
            # укладка увидела «В режиме ожидания» (это сон БЕЗ автобоя) и сочла окно готовым. Если были итоги -
            # будим и проводим окно обычным путём агента: меню -> расписание -> «Начать» -> сон.
            col._rf_sched_over.discard(h)
            col.log(f"сборщик: RF {nick} - расписание закончилось (было окно итогов) - запускаю заново")
            col.wake(g, h)
            ok_, _ = col.r.run_client(g, h, 1)
            col._settle_ok = ok_
            col._verify(g, h, nick, "расписание RF запущено заново", bool(ok_),
                        "движок прошёл до конца" if ok_ else "движок не дошёл до конца")
        else:
            col._settle_ok = col.r.settle_window(g, h)   # RF: обычным путём агента - расписание/поддержка + сон


PLUGIN = RFPlugin()
