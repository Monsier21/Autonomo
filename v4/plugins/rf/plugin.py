"""RF Online - an Autonomo plugin (RF stage, step 2: a wrapper over the current collector code).

The window-run hooks are moved from Collector._one verbatim (the `g == "rf"` branches). Skill code - plugins/rf/skills.py.
Enabled in config.ini: [autonomo] rf = on (by default - the former Collector._one).
"""
from autonomo.i18n import T  # noqa: E402
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped
from core.routine import GameHooks


class RFPlugin(GamePlugin, GameHooks):
    id = "rf"
    title = "RF Online"
    launcher = "netmarble"

    # ---------- GamePlugin (at this step - through the current code) ----------
    def detect(self, screen, window):
        return None

    def wake(self, ctx):
        return True

    def sleep(self, ctx):
        return True

    def skills(self):
        return []

    # ---------- sleep and waking ----------
    wake_swipe = 0.22
    sleep_anchors = ("rf_sleep", "rf_done")

    # ---------- menu, sections, return to the world ----------
    def label_on(self, col, label):
        if label == "аукцион":
            return col.on("rf", "auction_pay") or col.on("rf", "auction_relist")
        return None

    def safe_nav(self, key):
        # 30.11: opening an item of the events list - viewing (recording 19:47), rewards - a separate "receive";
        # open the inventory/analysis window - view only, spends nothing
        return key.startswith("rf|RF «событие»|") or key.startswith("rf|инвентарь|")

    def popup(self, col, h, lines, txt):
        if "итоги расписания" in txt:
            # 05.12: the schedule results window was scouted (like the launcher's - the "Check" button, which also closes it). Before, the "No" from the
            # caption "No deaths" was taken for a button and pressed 7 times in vain
            chk = col.phrase(lines, ("проверка",), exact=True)
            if chk:
                col.click(chk[0][1], chk[0][2], "RF: окно итогов расписания - «Проверка»")
                if h:                                   # the schedule ended - when putting the window to rest, start it again
                    col.__dict__.setdefault("_rf_sched_over", set()).add(h)
                # 06.12 (step journal, frames 0210-0215): the results hung OVER the energy-saving screen - after "Check"
                # the window sleeps ("Swipe to exit…"), and the collection pressed the menu/inventory on the sleeping screen. We wake once more.
                try:
                    if h and col.asleep_text("rf", h):
                        col.log(T("rf.plugin.collector_rf_sleep_screen_under"))
                        col.wake("rf", h)
                except Exception as e_:
                    if isinstance(e_, Stopped):
                        raise
                return True
        return None

    def crawl_extra(self, col, g, h, lines, where):
        return col.rf_draw(g, h, lines, where)

    # ---------- offline farming ----------
    # menu ≡ -> "Offline" -> the "Leave the game?" window (time "Offline mode time 12:56:24") -> "Offline mode"
    off_open = ("вне сети",)
    off_go = ("режим вне игры",)
    off_dialog = ("выйти из игры",)
    off_confirm = ("начать сейчас",)        # by the 28.11 demonstration recordings: "Start now" in the "Offline mode starts soon!" window
    off_need = ("крестик окна", "режим вне игры", "подтвердить офлайн")
    off_by_cross = True

    def offline_prepare(self, col, h, nick, where):
        x, y, w, hh = col.rect(h)
        # RF: the window cross (as in the recording) - the game intercepts the closing and asks "Leave the game?"
        col.log(T("rf.plugin.collector_rf_the_window_cross", nick=nick))
        # exactly PRESSING the cross (as in the recording): on the system "close" command the game closes without a question
        # (28.11 an RF window closed that way). The cross place is by the recording: 34 px from the frame's right edge, 18 px from the top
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
            col.log(T("rf.plugin.collector_rf_the_window_closed", nick=nick), level="error")
            col.notify(T("rf.plugin.rf_the_window_closed_without", nick=nick))
            return None
        if not (dlg0 and col.phrase(dlg0, self.off_go, exact=True)):
            col.trace("нет_режим_вне_игры", dlg0 or [])
            col.log(T("rf.plugin.collector_rf_after_the_cross", nick=nick), level="warn")
            return None
        return dlg0

    def read_offline_left(self, col, h, nick):
        return col._left_rf(h, nick)

    # ---------- window: whose it is and in what state ----------
    short = "RF"
    app_name = "RF online"
    title_has_nick = False                   # RF has no nick in the window title - we tell windows apart by the launch map
    launch_by_profile_slots = True
    good_screens = ('rf_done', 'rf_sleep')
    bad_screens = ('rf_patch', 'rf_tap', 'rf_hero', 'rf_results', 'rf_sched_on', 'rf_sched_on2')
    good_text = ('режима энергосбережения',)
    bad_text = ('завершения загрузки патча', 'расписание в процессе')
    why = {
        'rf_sched_on': 'окно проснулось (расписание шло) → снова энергосбережение',
        'rf_sched_on2': 'окно проснулось (расписание шло) → снова энергосбережение',
        'rf_patch': 'лаунчер ставит патч → игра отложена, потом проверка',
        'rf_tap': 'выбило на экран входа → вошёл, расписание запущено',
        'rf_hero': 'выбило на выбор героя → вошёл, расписание запущено',
        'rf_results': 'висели итоги офлайн-охоты → закрыл, расписание запущено',
    }

    # ---------- launch ----------
    def launch(self, runner, want, need=None, names=None):
        return runner.launch.launch_rf(lambda: runner.clients("rf"), runner.save_map, want, need)

    # ---------- agent level ----------
    reads_offline_left = True                # the offline remainder is visible only in the game window - we read it ourselves

    # ---------- diamonds (a facade for Runner) ----------
    def read_diamonds(self, runner, idx, game, nick, h, inline=False):
        return runner.read_rf_diamond(idx, game, nick, h)

    # ---------- window-run hooks ----------
    def before_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if only and only[1] == "dismantle":            # a check of one skill from the tray
            st.got += col.rf_dismantle(h, nick)
            col.stats[g]["ok"] += 1
            return True
        if only and only[1] == "events":               # a check of one skill: we do not touch the menu
            st.got += col.rf_event_bar(h, nick)
            col.stats[g]["ok"] += 1
            return True
        if col.on("rf", "events"):
            n_ = col.rf_event_bar(h, nick)
            st.got += n_
            if n_:
                col.mark_skill(g, nick, "🏆")
        st.done.add("событие")
        return False

    def after_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if not (only and only[1] not in ("morning",)):
            try:
                n_ = col.rf_dismantle(h, nick)
                st.got += n_
                if n_:
                    col.mark_skill(g, nick, "🔨")
            except SectionStop:
                col.back(g, h, 3)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                col.log(T("rf.plugin.collector_rf_inventory_failure", nick=nick, e=e), level="warn")

    def settle(self, col, g, h, nick):
        if h in col.__dict__.get("_rf_sched_over", set()):
            # 06.12 15:53 RF (you: "was not put to sleep"): the schedule ended (there was a results window), and
            # the putting-to-rest saw "In standby mode" (that is sleep WITHOUT auto-battle) and deemed the window ready. If there were results -
            # we wake and take the window through the agent's ordinary path: menu -> schedule -> "Start" -> sleep.
            col._rf_sched_over.discard(h)
            col.log(T("rf.plugin.collector_rf_the_schedule_ended", nick=nick))
            col.wake(g, h)
            ok_, _ = col.r.run_client(g, h, 1)
            col._settle_ok = ok_
            col._verify(g, h, nick, "расписание RF запущено заново", bool(ok_),
                        "движок прошёл до конца" if ok_ else "движок не дошёл до конца")
        else:
            col._settle_ok = col.r.settle_window(g, h)   # RF: by the agent's ordinary path - schedule/support + sleep


PLUGIN = RFPlugin()
