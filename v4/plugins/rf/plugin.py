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

    # ---------- меню, разделы, возврат в мир ----------
    def label_on(self, col, label):
        if label == "аукцион":
            return col.on("rf", "auction_pay") or col.on("rf", "auction_relist")
        return None

    def safe_nav(self, key):
        # 30.11: открыть пункт списка событий - просмотр (запись 19:47), награды - отдельное «получить»;
        # открыть инвентарь/окно разбора - только просмотр, ничего не тратит
        return key.startswith("rf|RF «событие»|") or key.startswith("rf|инвентарь|")

    def popup(self, col, h, lines, txt):
        if "итоги расписания" in txt:
            # 05.12: окно итогов расписания развед. (как у лаунчера - кнопка «Проверка», она же закрывает). Раньше «Нет» из
            # надписи «Нет смертей» принималось за кнопку и жалось 7 раз впустую
            chk = col.phrase(lines, ("проверка",), exact=True)
            if chk:
                col.click(chk[0][1], chk[0][2], "RF: окно итогов расписания - «Проверка»")
                if h:                                   # расписание кончилось - при укладке окна запустить его заново
                    col.__dict__.setdefault("_rf_sched_over", set()).add(h)
                # 06.12 (журнал шагов, кадры 0210-0215): итоги висели ПОВЕРХ экрана энергосбережения - после «Проверка»
                # окно спит («Проведите, чтобы выйти…»), а сбор жал меню/инвентарь по спящему экрану. Будим ещё раз.
                try:
                    if h and col.asleep_text("rf", h):
                        col.log("сборщик: RF - под итогами расписания экран сна, бужу")
                        col.wake("rf", h)
                except Exception as e_:
                    if isinstance(e_, Stopped):
                        raise
                return True
        return None

    def crawl_extra(self, col, g, h, lines, where):
        return col.rf_draw(g, h, lines, where)

    # ---------- офлайн-кач ----------
    # меню ≡ -> «Вне сети» -> окно «Выйти из игры?» (время «Время режима вне игры 12:56:24») -> «Режим вне игры»
    off_open = ("вне сети",)
    off_go = ("режим вне игры",)
    off_dialog = ("выйти из игры",)
    off_confirm = ("начать сейчас",)        # по записям показом 28.11: «Начать сейчас» в окне «Скоро начнется режим вне игры!»
    off_need = ("крестик окна", "режим вне игры", "подтвердить офлайн")
    off_by_cross = True

    def offline_prepare(self, col, h, nick, where):
        x, y, w, hh = col.rect(h)
        # RF: крестик окна (как в записи) - игра перехватывает закрытие и спрашивает «Выйти из игры?»
        col.log(f"сборщик: RF {nick} - крестик окна → жду вопрос «Выйти из игры?»")
        # именно НАЖАТИЕ крестика (как в записи): на системную команду «закрыть» игра закрывается без вопроса
        # (28.11 RF Hanniba так закрылась). Место крестика - по записи: 34 px от правого края рамки, 18 px от верха
        col.click(x + w - 34, y + 18, f"RF {nick}: крестик окна (офлайн)", "rf", h, where, "крестик окна", "offline")
        dlg0 = None
        for _ in range(int(6 * col._k(h)) + 4):
            col.log.sleep(1.0)
            if not col.win.exists(h):
                break
            dlg0 = col.words("rf", h)
            if col.phrase(dlg0, self.off_go, exact=True):
                break
        if not col.win.exists(h):
            col.log(f"сборщик: RF {nick} - окно закрылось БЕЗ вопроса про режим вне игры (офлайн не включён) - "
                     "агент перезапустит окно по расписанию", level="error")
            col.notify(f"⚠️ RF {nick}: окно закрылось без режима вне игры - офлайн не включён")
            return None
        if not (dlg0 and col.phrase(dlg0, self.off_go, exact=True)):
            col.trace("нет_режим_вне_игры", dlg0 or [])
            col.log(f"сборщик: RF {nick} - после крестика нет «Режим вне игры» (след сохранён)", level="warn")
            return None
        return dlg0

    def read_offline_left(self, col, h, nick):
        return col._left_rf(h, nick)

    # ---------- окно: чьё и в каком состоянии ----------
    short = "RF"
    app_name = "RF online"
    title_has_nick = False                   # у RF в заголовке окна нет ника - окна различаем по карте запуска
    launch_by_profile_slots = True
    good_screens = ('rf_done', 'rf_sleep')
    bad_screens = ('rf_patch', 'rf_tap', 'rf_hero', 'rf_results', 'rf_sched_on', 'rf_sched_on2')
    good_text = ('режима энергосбережения',)
    bad_text = ('завершения загрузки патча', 'расписание в процессе')
    why = {
        'rf_sched_on': 'окно проснулось (расписание шло) → снова энергосбережение',
        'rf_sched_on2': 'окно проснулось (расписание шло) → снова энергосбережение',
        'rf_patch': 'лаунчер ставил патч → клиент перезапущен',
        'rf_tap': 'выбило на экран входа → вошёл, расписание запущено',
        'rf_hero': 'выбило на выбор героя → вошёл, расписание запущено',
        'rf_results': 'висели итоги офлайн-охоты → закрыл, расписание запущено',
    }

    # ---------- запуск ----------
    def launch(self, runner, want, need=None, names=None):
        return runner.launch.launch_rf(lambda: runner.clients("rf"), runner.save_map, want, need)

    # ---------- уровень агента ----------
    reads_offline_left = True                # остаток офлайна виден только в окне игры - читаем сами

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
