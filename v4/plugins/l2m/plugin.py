"""Lineage2M - плагин Autonomo (этап 2, шаг 3: обёртка над нынешним кодом сборщика).

Крючки прогона окна перенесены из Collector._one дословно (ветки `g == "l2m"`). Код навыков пока живёт в
core/col_l2m.py и core/collector.py - переезжает сюда частями на следующем шаге.
Включается в config.ini: [autonomo] l2m = on (по умолчанию - прежний Collector._one).
"""
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped, TITLE
from plugins.l2m.layout import L2M_EXIT
from core.shared import nick_key
from core.routine import GameHooks


class L2MPlugin(GamePlugin, GameHooks):
    id = "l2m"
    title = "Lineage2M"
    launcher = "purple"

    # ---------- GamePlugin (на этом шаге - через нынешний код) ----------
    def detect(self, screen, window):
        return None

    def wake(self, ctx):
        return True

    def sleep(self, ctx):
        return True

    def skills(self):
        return []

    # ---------- сон и пробуждение (фасад для Runner/Collector) ----------
    wake_swipe = 0.29
    sleep_is_dark = True                     # L2M спит тёмным экраном экономии
    log_settle_state = False
    unknown_state_runs_client = False

    def on_wake_asleep(self, runner, h):
        # 05.12: окно спит - на экране экономии сразу видно, шло ли расписание. Запоминаем: в конце аккаунта окно не
        # усыпляем и не будим заново, а сразу запускаем расписание из бодрствующего мира (экономим цикл сон/пробуждение)
        try:
            lost = runner.l2m_schedule_lost(h, True)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            lost = False
        runner.__dict__.setdefault("_l2m_lost", {})[h] = lost
        if lost:
            runner.log(f"Lineage2M окно {h}: на экране экономии «Идет автоохота» - расписание кончилось, запущу в конце захода")

    def settle_fast(self, runner, h):
        # окно только что читали и оно на переднем плане: сразу смотрим значок расписания, без повторной активации
        gd = runner.games["l2m"]
        n, _ = gd.detect(runner.ctx.grab(), runner.win, h, ["l2m_done"])
        if n == "l2m_done":
            return runner.l2m_to_sleep(h)
        return None

    def settle_by_state(self, runner, h, state, what):
        if state == "ok" and what == "l2m_done":
            return runner.l2m_to_sleep(h)
        return None

    # ---------- меню, разделы, возврат в мир ----------
    close_menu_blind = True
    exit_direct = True                       # как вы показали - стрелка выхода справа сверху (Esc в мире открывает «выйти из игры?»)
    retry_section = "почта"                  # ваше решение 06.12: точка почты осталась/появилась - вернуться к почте в конце окна

    def menu_pos(self, col, h):
        _, cpos = col.r.games["l2m"].frame(col.win, h)
        return cpos(1852, 38)                # красный круг с ≡ справа сверху игровой области

    def exit_pos(self, col, h):
        _, cpos = col.r.games["l2m"].frame(col.win, h)
        return cpos(*L2M_EXIT)

    def safe_nav(self, key):
        # 05.12: запуск расписания L2M - основная работа агента (то же делает сценарий запуска), не трата
        return key in ("l2m|меню|расписание", "l2m|расписание|начать")

    def claim_section(self, col, g, h, nick, label):
        where = f"{TITLE[g]} «{label}»"
        if label == "бонусы":
            return col.side_tabs_claim(g, h, where)
        if label == "сезонный":
            return col.season_claim(g, h, where)
        if label == "аукцион":
            return col.auction_claim(g, h, where)
        if label == "почта":
            return col.claim_all_button(g, h, where, "почта")
        return None

    def after_claim(self, col, label):
        if label in ("бонусы", "почта", "сезонный"):
            col.packs_touch()                # ваше правило 01.12: пометка «карты/души открыты» сбрасывается только
                                             # если сработали навыки «бонусы» или «почта» (там приходят карты/души)

    # ---------- офлайн-кач ----------
    # экран экономии энергии («Осталось 9 ч. 18 мин.») -> «Игра без подключения к сети» (+ подтверждение)
    off_open = ("игра без подключения к сети",)
    off_go = ("игра без подключения к сети",)
    off_dialog = ("без подключения",)
    off_confirm = ("ок", "ok", "подтвердить")
    off_need = ("игра без подключения к сети", "подтвердить офлайн")
    off_single_button = True                 # кнопка одна и та же (уже нажата) - дальше только возможное подтверждение
    off_left_on_screen = True                # время - на самом экране экономии

    def offline_prepare(self, col, h, nick, where):
        col.r.l2m_sleep_if_awake(h)          # кнопка - на экране экономии энергии (спящее не трогаем)
        return col.words("l2m", h)

    # ---------- окно: чьё и в каком состоянии ----------
    short = "L2M"
    app_name = "L2m"
    window_map = False                       # окна L2M ищем по нику в заголовке
    ordered_by_nick = True                   # [l2m] order в config.ini
    windows_appear_late = True
    cycle_limit_min = 40                     # по журналам 02-04.12: L2M с 9 окнами 20-23 мин
    watch_label = "Purple 2"
    report_unknown_check = False
    good_screens = ('l2m_done',)
    bad_screens = ('l2m_timeout', 'l2m_off', 'l2m_charsel', 'l2m_tap', 'l2m_tap2', 'l2m_enter', 'l2m_conn', 'l2m_event')
    good_text = ('автоматическое расписание в процессе', 'режим экономии энергии')
    bad_text = ('после долгого ожидания', 'выбор персонажа', 'коснитесь экрана', 'информация об игре не в сети')
    why = {
        'l2m_timeout': 'выбило «после долгого ожидания» → вошёл, расписание запущено',
        'l2m_off': 'офлайн-охота закончилась → расписание запущено заново',
        'l2m_charsel': 'выбило на выбор персонажа → вошёл, расписание запущено',
        'l2m_tap': 'выбило на заставку → вошёл, расписание запущено',
        'l2m_tap2': 'выбило на заставку → вошёл, расписание запущено',
        'l2m_enter': 'висело подключение к серверу → вошёл, расписание запущено',
        'l2m_conn': 'висело подключение к серверу → вошёл, расписание запущено',
        'l2m_event': 'висело окно события → закрыл, расписание запущено',
    }

    def nick_from_title(self, title):
        return title.split()[-1] if len(title.split()) >= 2 else None         # «Lineage2M l Ник»

    def state_from_text(self, runner, txt):
        if runner.l2m_idle_eco(txt):
            # 05.12: расписание кончилось - на экране экономии «Идет автоохота.» вместо «Автоматическое расписание в
            # процессе...». Это не «всё работает»: расписание надо запустить заново
            return "bad", "текст: идет автоохота (расписание кончилось)"
        return None

    def check_fix(self, runner, h, name, state, what):
        if state == "ok" and what == "l2m_done":
            ok2 = runner.l2m_to_sleep(h)
            return "ready", (("✅ " if ok2 else "⚠️ ") + name + ": окно проснулось (охота шла) → "
                             + ("снова экономия энергии" if ok2 else "экономию включить не удалось, охота идёт"))
        return None

    def can_launch_missing(self, runner):
        return bool(getattr(runner.launch, "pu_switch_on", False) or getattr(runner.launch, "rows_mode", False))

    def launch_missing(self, runner, missing, why, **kw):
        return runner.launch_l2m_missing(missing, why, **kw)

    def before_run_client(self, runner, h):
        try:
            runner.wake("l2m", h)                # окно спит (экран экономии, расписание кончилось) - протяжка по центру
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            runner.log(f"Lineage2M окно {h}: разбудить перед запуском не удалось ({e!r})", level="warn")

    def after_run_client(self, runner, h):
        runner.l2m_sleep_if_awake(h)

    # ---------- уровень агента (трей, приложение, расписание) ----------
    offline_hours_default = 12
    launch_picks_by_nick = True              # выбранные в приложении окна запускаем из шестерёнки Purple по нику

    def on_registry(self, runner, registry):
        # основной аккаунт Purple (Муха) в офлайн-каче - лаунчер его не открывает
        runner.launch.main_off = lambda: registry.is_off("l2m", registry.name("l2m", 1))

    def launch_picked(self, runner, missing):
        return runner.launch_l2m_missing(missing, "запуск из приложения")

    # ---------- запуск ----------
    def launch(self, runner, want, need=None, names=None):
        cl = lambda: runner.clients("l2m")
        rows = getattr(runner.launch, "rows_mode", False)
        if rows:
            # окна без ника в заголовке (игра ещё не вошла в мир - например, упёрлась в выбор персонажа под нагрузкой)
            # сначала доводим до мира: после входа в заголовке появится ник, и мы не запустим этот аккаунт второй раз
            for h in list(runner.raw_clients("l2m")):
                if not runner.win_nick("l2m", h).strip():
                    runner.log(f"Lineage2M: окно {h} без ника в заголовке (не вошло в мир) - довожу его до охоты")
                    runner.run_client("l2m", h, 3)
            # основной аккаунт (Муха) есть - по НИКУ в заголовке, а не по числу окон (новые окна без ника не в счёт)
            nick1 = runner.slot_name("l2m", 1)
            if nick1 and runner.is_off("l2m", nick1):
                # 01.12 (ваша поправка): остальные аккаунты из шестерёнки Purple открываются и без запущенного основного.
                # Основной в офлайн-каче не трогаем, остальные запускаем как обычно.
                runner.log(f"Lineage2M: {nick1} в офлайн-каче - его не открываю, остальные аккаунты запускаю из шестерёнки")
            if nick1:
                key1 = nick_key(nick1)
                cl = lambda: [h for h in runner.raw_clients("l2m") if nick_key(runner.win_nick("l2m", h)) == key1]
        ok = runner.launch.launch_l2m(cl, runner.ctx.on_unknown, want)
        if rows and 2 in want:
            # второй аккаунт (Отто) - строка шестерёнки, как и остальные: запуск по нику
            # одним проходом по шестерёнке: второй аккаунт и все аккаунты «Purple 2», чьих окон нет
            nick2 = runner.slot_name("l2m", 2)
            have = {nick_key(runner.win_nick("l2m", h)) for h in runner.raw_clients("l2m")}
            miss = ([nick2] if nick2 and nick_key(nick2) not in have else []) + [n for n, h in runner.watch_windows("l2m") if not h]
            if miss:
                runner.launch_l2m_missing(miss, "запуск", wait=0, catch=False)
            ok = all(nick_key(n) in {nick_key(runner.win_nick("l2m", h)) for h in runner.raw_clients("l2m")}
                     for n in [runner.slot_name("l2m", 1), runner.slot_name("l2m", 2)] if n and not runner.is_off("l2m", n))
        return ok

    # ---------- алмазы (фасад для Runner) ----------
    diamonds_defer_unseen_inline = True      # во время цикла панели не видно (телепорт) - дочитает конец цикла
    diamonds_settle_after_inline = False     # L2M сам засыпает после расписания

    def read_diamonds(self, runner, idx, game, nick, h, inline=False):
        if not inline:
            return runner.read_l2m_diamond(idx, game, nick, h)
        # L2M сразу после запуска расписания часто ещё телепортируется (панели не видно) - первая неудача
        # тихая: ждём, пока экран успокоится, и читаем ещё раз; снова нет - дочитает конец цикла
        runner._quiet_dia = True
        try:
            line = runner.read_l2m_diamond(idx, game, nick, h)
            if not ("отправлено:" in line or "проба:" in line or "отложено:" in line):
                pace = getattr(runner.ctx, "pace", None)
                x, y, w, hh = runner.win.rect(h)
                if pace:
                    pace.stable((x, y, w, hh), h, timeout=8.0)
                else:
                    runner.log.sleep(4.0)
                line = runner.read_l2m_diamond(idx, game, nick, h)
        finally:
            runner._quiet_dia = False
        return line

    # ---------- крючки прогона окна ----------
    def prepare(self, col, g, h):
        # 29.11: окно осталось на результате алхимии - сначала довести его (тёмная анимация похожа на сон)
        if not col._alch_stuck(h):
            col.wake(g, h)
            col._alch_stuck(h)

    def before_menu(self, col, g, h, nick, st):
        if not getattr(col, "only", None) and (col.on(g, "cards") or col.on(g, "souls")) and col._bag_tight(nick):
            # 29.11 23:12: в прошлый раз сумка была забита - сначала карты и души (освобождают место), потом магазин и разделы
            col.log(f"сборщик: L2M {nick} - сумка в прошлый раз была почти полна: сначала карты и души")
            st.got += col._open_packs(g, h, nick)
        if col.on(g, "shop"):
            try:
                col.l2m_shop(h, nick)
            except SectionStop:
                col.log(f"сборщик: L2M {nick} магазин - закончили по вашему ответу")
                col.back(g, h, 3)
            only = getattr(col, "only", None)
            if only and only[1] == "shop":            # проверка одного навыка - остальное не трогаем
                col.stats[g]["ok"] += 1
                return True
        only = getattr(col, "only", None)
        if only and only[1] == "alchemy":
            try:
                st.got += col.l2m_alchemy(h, nick)
            except SectionStop:
                col.back(g, h, 3)
            col.stats[g]["ok"] += 1
            return True
        if only and only[1] in ("cards", "souls"):   # проверка одного навыка
            st.got += col._cards_safe(h, nick, (col.CARDS,) if only[1] == "cards" else (col.SOULS,))
            col.stats[g]["ok"] += 1
            return True
        return False

    def can_free(self, col, g):
        return col.on(g, "cards") or col.on(g, "souls") or col.on(g, "alchemy")

    def after_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        # 29.11 (ваше правило): «нет места в сумке» - не бросаем, а открываем карты/души и гоняем алхимию (освобождает
        # места), потом добираем разделы, где места не хватило
        if getattr(col, "_bag_full", False) and (col.on(g, "cards") or col.on(g, "souls") or col.on(g, "alchemy")):
            col.log(f"сборщик: L2M {nick} - сумка полна: сначала карты/души и алхимия (освободят место), "
                    "потом доберу пропущенное")
            col.close_menu(g, h)
            col.back(g, h, 3)
            # флаг снимаем ПОСЛЕ выхода в мир: на открытом разделе (сезонный, аукцион) постоянно висит текст
            # «сумка переполнена» и тут же поднимал флаг снова - карты, души и алхимия пропускались (29.11 18:56)
            col._bag_full = False
            st.recovering = True
        else:
            st.recovering = False

        def _alch_run():
            try:
                return col.l2m_alchemy(h, nick)
            except SectionStop:
                col.back(g, h, 3)
                return 0
        # 29.11 22:21 (ваш ответ): при ПОЛНОМ инвентаре алхимию начать нельзя, души и карты работают всегда -
        # сначала они (место), потом алхимия, потом добор разделов
        st.got += col._open_packs(g, h, nick)
        if col.on(g, "alchemy"):
            st.got += _alch_run()
        if st.recovering and st.starved:
            again = col._claim_again(g, h, nick, st.starved)
            st.got += again
            if again:                                   # добранное (почта, бонусы, пропуск) тоже даёт карты и души - открываем
                st.got += col._open_packs(g, h, nick)
        if st.recovering and col.on(g, "shop") and not col.shop_done(nick) and not getattr(col, "_bag_full", False):
            # 29.11 23:00: магазин шёл при полной сумке - покупки не прошли и не отмечены; место освободили - повторяем
            col.log(f"сборщик: L2M {nick} - место освободилось: повторяю магазин (покупки при полной сумке не прошли)")
            try:
                col.close_menu(g, h)
                col.back(g, h, 4)
                st.got += col.l2m_shop(h, nick)
            except SectionStop:
                col.back(g, h, 3)
        if getattr(col, "_mail_retry", False) and not (only and only[1] not in ("morning",)):
            st.got += col._mail_again(g, h, nick)
        col._bag_state_put(nick, full_hit=bool(st.recovering))

    def settle(self, col, g, h, nick):
        lost_d = col.r.__dict__.setdefault("_l2m_lost", {})
        if lost_d.get(h):                # расписание кончилось (увидели при пробуждении) - запускаем из этого окна
            lost_d[h] = False
            try:
                if not col.l2m_restart_schedule(h, nick):
                    col.log(f"сборщик: L2M {nick} - запустить расписание не вышло, нужна ручная проверка", level="warn")
            except Exception as e_:
                if isinstance(e_, Stopped):
                    raise
                col.log(f"сборщик: L2M {nick} - расписание не запущено: {e_!r}", level="warn")
        col.r.l2m_sleep_if_awake(h, resched=lambda: col.l2m_restart_schedule(h, nick))   # L2M: сразу режим экономии энергии


PLUGIN = L2MPlugin()
