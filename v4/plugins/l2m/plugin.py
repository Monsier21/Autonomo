"""Lineage2M - an Autonomo plugin (stage 2, step 3: a wrapper over the current Collector code).

Window-run hooks moved from Collector._one verbatim (the `g == "l2m"` branches). The skills' code still lives in
core/col_l2m.py and core/collector.py - it moves here in parts at the next step.
Switched on in config.ini: [autonomo] l2m = on (by default the former Collector._one).
"""
from autonomo.i18n import T  # noqa: E402
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped, TITLE
from plugins.l2m.layout import L2M_EXIT
from core.shared import nick_key
from core.routine import GameHooks


class L2MPlugin(GamePlugin, GameHooks):
    id = "l2m"
    title = "Lineage2M"
    launcher = "purple"

    # ---------- GamePlugin (at this step - through the current code) ----------
    def detect(self, screen, window):
        return None

    def wake(self, ctx):
        return True

    def sleep(self, ctx):
        return True

    def skills(self):
        return []

    # ---------- sleep and wake (facade for Runner/Collector) ----------
    wake_swipe = 0.29
    sleep_is_dark = True                     # L2M sleeps with a dark energy-saving screen
    log_settle_state = False
    unknown_state_runs_client = False

    def on_wake_asleep(self, runner, h):
        # 05.12: the window sleeps - the saving screen at once shows whether the schedule was running. We remember: at the end of the account the window is not
        # put to sleep and woken again, but the schedule is started at once from the awake world (saves a sleep/wake cycle)
        try:
            lost = runner.l2m_schedule_lost(h, True)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            lost = False
        runner.__dict__.setdefault("_l2m_lost", {})[h] = lost
        if lost:
            runner.log(T("l2m.plugin.lineage2m_window_on_the_saving", h=h))

    def settle_fast(self, runner, h):
        # the window was just read and is in the foreground: look at the schedule icon at once, without a repeated activation
        gd = runner.games["l2m"]
        n, _ = gd.detect(runner.ctx.grab(), runner.win, h, ["l2m_done"])
        if n == "l2m_done":
            return runner.l2m_to_sleep(h)
        return None

    def settle_by_state(self, runner, h, state, what):
        if state == "ok" and what == "l2m_done":
            return runner.l2m_to_sleep(h)
        return None

    # ---------- menu, sections, return to the world ----------
    close_menu_blind = True
    exit_direct = True                       # as you showed - the exit arrow at the top right (Esc in the world opens "exit the game?")
    retry_section = "почта"                  # your decision 06.12: the mail dot remained/appeared - return to the mail at the end of the window

    def menu_pos(self, col, h):
        _, cpos = col.r.games["l2m"].frame(col.win, h)
        return cpos(1852, 38)                # the red circle with ≡ at the top right of the game area

    def exit_pos(self, col, h):
        _, cpos = col.r.games["l2m"].frame(col.win, h)
        return cpos(*L2M_EXIT)

    def safe_nav(self, key):
        # 05.12: starting the L2M schedule is the agent's main work (the launch scenario does the same), not spending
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
            col.packs_touch()                # your rule 01.12: the "cards/souls opened" mark is reset only
                                             # if the "bonuses" or "mail" skills worked (cards/souls arrive there)

    # ---------- offline farming ----------
    # energy-saving screen ("Remaining 9 h. 18 min.") -> "Play without a network connection" (+ confirmation)
    off_open = ("игра без подключения к сети",)
    off_go = ("игра без подключения к сети",)
    off_dialog = ("без подключения",)
    off_confirm = ("ок", "ok", "подтвердить")
    off_need = ("игра без подключения к сети", "подтвердить офлайн")
    off_single_button = True                 # the button is the same (already pressed) - afterwards only a possible confirmation
    off_left_on_screen = True                # the time - on the saving screen itself

    def offline_prepare(self, col, h, nick, where):
        col.r.l2m_sleep_if_awake(h)          # the button - on the energy-saving screen (we do not touch the sleeping one)
        lines = col.words("l2m", h)
        # 10.12: right after the battery press the saving screen can still be black with only the logo (Brinisbar 20:49) -
        # the captions are not drawn yet; wait and read again (up to 3 times) before giving up
        for _ in range(3):
            if col.phrase(lines, self.off_open, exact=True):
                break
            col.log.sleep(3.0)
            lines = col.words("l2m", h)
        return lines

    # ---------- window: whose and in what state ----------
    short = "L2M"
    app_name = "L2m"
    window_map = False                       # L2M windows are found by the nick in the title
    ordered_by_nick = True                   # [l2m] characters in config.ini
    windows_appear_late = True
    cycle_limit_min = 40                     # by the 02-04.12 journals: L2M with 9 windows 20-23 min
    watch_label = "Purple 2"
    report_unknown_check = True              # 07.12: an unknown screen is not "working" - shot + note, never silently counted
    good_screens = ('l2m_done',)
    bad_screens = ('l2m_timeout', 'l2m_off', 'l2m_charsel', 'l2m_tap', 'l2m_tap2', 'l2m_enter', 'l2m_conn', 'l2m_event',
                   'l2m_world', 'l2m_world2')   # 07.12: awake in the world without the schedule icon - the schedule is not running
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
        'l2m_world': 'окно не спало, расписание не шло → расписание запущено',
        'l2m_world2': 'окно не спало, расписание не шло → расписание запущено',
    }

    def nick_from_title(self, title):
        return title.split()[-1] if len(title.split()) >= 2 else None         # "Lineage2M l Nick"

    def state_from_text(self, runner, txt):
        if runner.l2m_idle_eco(txt):
            # 05.12: the schedule ended - the saving screen shows "Auto-hunting in progress." instead of "Automatic schedule in
            # progress...". This is not "all works": the schedule must be started again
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
            runner.wake("l2m", h)                # the window sleeps (saving screen, the schedule ended) - a drag across the centre
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            runner.log(T("l2m.plugin.lineage2m_window_could_not_wake", h=h, e=e), level="warn")

    def after_run_client(self, runner, h):
        runner.l2m_sleep_if_awake(h)

    # ---------- agent level (tray, app, schedule) ----------
    offline_hours_default = 12
    launch_picks_by_nick = True              # windows selected in the app are launched from the Purple gear by nick

    def on_registry(self, runner, registry):
        # the main Purple account is in offline farming - the launcher does not open it
        runner.launch.main_off = lambda: registry.is_off("l2m", registry.name("l2m", 1))

    def launch_picked(self, runner, missing):
        return runner.launch_l2m_missing(missing, "запуск из приложения")

    # ---------- launch ----------
    def launch(self, runner, want, need=None, names=None):
        cl = lambda: runner.clients("l2m")
        rows = getattr(runner.launch, "rows_mode", False)
        if rows:
            # windows without a nick in the title (the game has not entered the world yet - for example stuck on character selection under load)
            # first bring them to the world: after login the nick appears in the title, and we will not launch this account a second time
            for h in list(runner.raw_clients("l2m")):
                if not runner.win_nick("l2m", h).strip():
                    runner.log(T("l2m.plugin.lineage2m_window_without_a_nick", h=h))
                    runner.run_client("l2m", h, 3)
            # the main account exists - by the NICK in the title, not by the number of windows (new windows without a nick do not count)
            nick1 = runner.slot_name("l2m", 1)
            if nick1 and runner.is_off("l2m", nick1):
                # 01.12 (your correction): the other accounts from the Purple gear open even without the main one running.
                # The main one in offline farming is not touched, the others are launched as usual.
                runner.log(T("l2m.plugin.lineage2m_is_in_offline_farming", nick1=nick1))
            if nick1:
                key1 = nick_key(nick1)
                cl = lambda: [h for h in runner.raw_clients("l2m") if nick_key(runner.win_nick("l2m", h)) == key1]
        ok = runner.launch.launch_l2m(cl, runner.ctx.on_unknown, want)
        if rows and 2 in want:
            # the second account is a gear row like the others: launch by nick
            # in one pass over the gear: the second account and all "Purple 2" accounts whose windows are absent
            nick2 = runner.slot_name("l2m", 2)
            have = {nick_key(runner.win_nick("l2m", h)) for h in runner.raw_clients("l2m")}
            miss = ([nick2] if nick2 and nick_key(nick2) not in have else []) + [n for n, h in runner.watch_windows("l2m") if not h]
            if miss:
                runner.launch_l2m_missing(miss, "запуск", wait=0, catch=False)
            ok = all(nick_key(n) in {nick_key(runner.win_nick("l2m", h)) for h in runner.raw_clients("l2m")}
                     for n in [runner.slot_name("l2m", 1), runner.slot_name("l2m", 2)] if n and not runner.is_off("l2m", n))
        return ok

    # ---------- diamonds (facade for Runner) ----------
    diamonds_defer_unseen_inline = True      # the panel is not visible during the cycle (teleport) - the end of the cycle will finish reading
    diamonds_settle_after_inline = False     # L2M falls asleep by itself after the schedule

    def read_diamonds(self, runner, idx, game, nick, h, inline=False):
        if not inline:
            # 10.12: fog / a bright background can spoil one frame (Hanniba: icon merged with a tree, Brinisbar: 3 vs 8 gap).
            # First attempt is silent; on failure wait for the picture to change and read once more (that one reports)
            runner._quiet_dia = True
            try:
                line = runner.read_l2m_diamond(idx, game, nick, h)
            finally:
                runner._quiet_dia = False
            if "НЕ РАСПОЗНАНО" in line:
                runner.log.sleep(6.0)
                line = runner.read_l2m_diamond(idx, game, nick, h)
            return line
        # L2M right after starting the schedule is often still teleporting (the panel is not visible) - the first failure is
        # silent: wait for the screen to settle and read again; still no - the end of the cycle will finish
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

    # ---------- window run hooks ----------
    def prepare(self, col, g, h):
        # 29.11: the window stayed on the alchemy result - bring it through first (the dark animation looks like sleep)
        if not col._alch_stuck(h):
            col.wake(g, h)
            col._alch_stuck(h)

    def before_menu(self, col, g, h, nick, st):
        if not getattr(col, "only", None) and (col.on(g, "cards") or col.on(g, "souls")) and col._bag_tight(nick):
            # 29.11 23:12: last time the bag was full - first cards and souls (they free room), then the shop and sections
            col.log(T("l2m.plugin.collector_l2m_the_bag_was", nick=nick))
            n_ = col._open_packs(g, h, nick)
            st.got += n_
            if n_:
                col.mark_skill(g, nick, "♣️")
        if col.on(g, "shop"):
            try:
                if col.l2m_shop(h, nick):
                    col.mark_skill(g, nick, "🛒")
            except SectionStop:
                col.log(T("l2m.plugin.collector_l2m_shop_finished_by", nick=nick))
                col.back(g, h, 3)
            only = getattr(col, "only", None)
            if only and only[1] == "shop":            # a single-skill check - we touch nothing else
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
        if only and only[1] in ("cards", "souls"):   # a single-skill check
            st.got += col._cards_safe(h, nick, (col.CARDS,) if only[1] == "cards" else (col.SOULS,))
            col.stats[g]["ok"] += 1
            return True
        return False

    def can_free(self, col, g):
        return col.on(g, "cards") or col.on(g, "souls") or col.on(g, "alchemy")

    def after_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        # 29.11 (your rule): "no room in the bag" - we do not give up but open cards/souls and run alchemy (it frees
        # room), then pick up the sections where there was not enough room
        if getattr(col, "_bag_full", False) and (col.on(g, "cards") or col.on(g, "souls") or col.on(g, "alchemy")):
            col.log(T("l2m.plugin.collector_l2m_the_bag_is", nick=nick))
            col.close_menu(g, h)
            col.back(g, h, 3)
            # the flag is cleared AFTER leaving to the world: an open section (season, auction) permanently shows the text
            # "bag is overfull" and raised the flag again at once - cards, souls and alchemy were skipped (29.11 18:56)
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
        # 29.11 22:21 (your answer): with a FULL inventory alchemy cannot start, souls and cards always work -
        # first they (room), then alchemy, then picking up the sections
        n_ = col._open_packs(g, h, nick)
        st.got += n_
        if n_:
            col.mark_skill(g, nick, "♣️")
        if col.on(g, "alchemy"):
            st.got += _alch_run()
        if st.recovering and st.starved:
            again = col._claim_again(g, h, nick, st.starved)
            st.got += again
            if again:                                   # what was picked up (mail, bonuses, pass) also gives cards and souls - open them
                st.got += col._open_packs(g, h, nick)
        if st.recovering and col.on(g, "shop") and not col.shop_done(nick) and not getattr(col, "_bag_full", False):
            # 29.11 23:00: the shop ran with a full bag - purchases did not go through and are not marked; room was freed - repeat
            col.log(T("l2m.plugin.collector_l2m_room_has_freed", nick=nick))
            try:
                col.close_menu(g, h)
                col.back(g, h, 4)
                n_ = col.l2m_shop(h, nick)
                st.got += n_
                if n_:
                    col.mark_skill(g, nick, "🛒")
            except SectionStop:
                col.back(g, h, 3)
        if getattr(col, "_mail_retry", False) and not (only and only[1] not in ("morning",)):
            st.got += col._mail_again(g, h, nick)
        col._bag_state_put(nick, full_hit=bool(st.recovering))

    def settle(self, col, g, h, nick):
        lost_d = col.r.__dict__.setdefault("_l2m_lost", {})
        if lost_d.get(h):                # the schedule ended (seen on waking) - start it from this window
            lost_d[h] = False
            try:
                if not col.l2m_restart_schedule(h, nick):
                    col.log(T("l2m.plugin.collector_l2m_could_not_start", nick=nick), level="warn")
            except Exception as e_:
                if isinstance(e_, Stopped):
                    raise
                col.log(T("l2m.plugin.collector_l2m_the_schedule_is", nick=nick, e=e_), level="warn")
        col.r.l2m_sleep_if_awake(h, resched=lambda: col.l2m_restart_schedule(h, nick))   # L2M: energy-saving mode right away


PLUGIN = L2MPlugin()
