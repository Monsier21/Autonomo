"""Vampir - an Autonomo plugin (Vampir stage, step 2: a wrapper over the current collector code).

The window-run hooks are moved from Collector._one verbatim (the `g == "vampir"` branches). Skill code - plugins/vampir/skills.py.
Enabled in config.ini: [autonomo] vampir = on (by default - the former Collector._one).
"""
from autonomo.i18n import T  # noqa: E402
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped, TITLE
from core.routine import GameHooks


class VampirPlugin(GamePlugin, GameHooks):
    id = "vampir"
    title = "Vampir"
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
    sleep_anchors = ("v_sleep", "economy")
    sleep_beats_world = True                 # "Swipe in the centre…" (economy) - both sleep and a world anchor

    def settle_by_state(self, runner, h, state, what):
        if state == "bad" and what in ("v_support_toast", "world_menu"):
            if runner.vampir_quick_eco(h):
                return True
        return None

    # ---------- menu, sections, return to the world ----------
    # signs of an open SECTION (not the menu): on the Vampir mail screen there are "Mail" and "Clan" - two menu words; without this check the
    # opened section was taken for "the menu is still open" and the icon was pressed a second time (30.11)
    not_menu_words = ("учетная запись", "учётная запись", "удалить все", "забрать все", "забрать всё",
                      # market: its "Clan" tab and the "Market" title gave two menu words -> the section was deemed closed (30.11)
                      "история сделок", "налоговая ставка", "поиск предметов")

    def safe_nav(self, key):
        return key.startswith("vampir|сумка|")      # 30.11: open the bag/mass action window - view only

    def drop_reason(self, txt):
        # 05.12: the character selection screen (the agent pressed the exit button on an empty screen for 2 minutes)
        if "выбор персонажа" in txt and "создать персонажа" in txt:
            return "клиент выбило на экран выбора персонажа"
        return ""

    def recover_drop(self, col, why, nick):
        return "выбора персонажа" in why and col.enter_from_charselect("vampir", nick)

    def claim_section(self, col, g, h, nick, label):
        if label == "достижения":
            return col.tabs_claim_all(g, h, f"{TITLE[g]} «{label}»")
        if label == "портреты":
            return col.vampir_portraits(h, nick)
        return None

    # ---------- offline farming ----------
    # the "Offline mode" button -> a window ("Remaining 4 h 54 min") -> "Turn on offline mode"
    off_open = ("автономный режим",)
    off_go = ("включить автономный режим",)
    off_dialog = ("автономн",)
    off_confirm = ("подтвердить", "ок", "ok")
    off_need = ("автономный режим", "включить автономный режим")   # a confirmation in Vampir - not always

    def read_offline_left(self, col, h, nick):
        return col._left_vampir(h, nick)

    # ---------- window: whose it is and in what state ----------
    short = "Vampir"
    app_name = "Vampir"
    second_window_distinct = True
    launch_by_profile_slots = True
    good_screens = ('economy', 'v_sleep')
    bad_screens = ('login_touch', 'char_start', 'server_dialog', 'v_support_toast', 'world_menu')
    good_text = ('спящего режима',)
    bad_text = ('коснитесь экрана', 'возродиться на базе', 'вас убил', 'обычный алмаз')
    why = {
        'v_support_toast': 'окно проснулось (поддержка шла) → снова экономный режим',
        'world_menu': 'окно проснулось → поддержка подтверждена, экономный режим',
        'login_touch': 'выбило на экран входа → вошёл, поддержка включена',
        'char_start': 'выбило на выбор персонажа → вошёл, поддержка включена',
        'server_dialog': 'выбило на выбор сервера → вошёл, поддержка включена',
    }

    def nick_from_title(self, title):
        return title.split(" - ", 1)[1].strip() if " - " in title else None   # "VAMPIR - Nick"

    def check_fix(self, runner, h, name, state, what):
        if state == "bad" and what in ("v_support_toast", "world_menu"):
            # woke in the world: first just the saving mode (support usually runs anyway)
            runner.log(T("vampir.plugin.check_the_window_woke_up", name=name))
            if runner.vampir_quick_eco(h):
                return "ready", f"✅ {name}: окно проснулось (поддержка шла) → снова экономный режим"
            return "todo", "окно проснулось, поддержка была выключена → включил поддержку и экономный режим"
        if state == "ok" and runner.vampir_dead(h):
            runner.log(T("vampir.plugin.check_the_health_bar_is", name=name))
            runner.vampir_wake(h)
            return "todo", "персонаж был убит → возрождён, поддержка и экономный режим включены"
        return None

    # ---------- launch ----------
    def launch(self, runner, want, need=None, names=None):
        return runner.launch.launch_vampir(lambda: runner.clients("vampir"), runner.save_map, want, need, names)

    # ---------- agent level ----------
    reads_offline_left = True                # the offline remainder is visible only in the game window - we read it ourselves

    # ---------- diamonds (a facade for Runner) ----------
    def read_diamonds(self, runner, idx, game, nick, h, inline=False):
        return runner.read_vampir_diamond(idx, game, nick, h)

    # ---------- window-run hooks ----------
    def before_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if only and only[1] in ("chests", "dismantle"):   # a check of one skill from the tray
            st.got += col.vampir_bag(h, nick)
            col.stats[g]["ok"] += 1
            return True
        return False

    def after_menu(self, col, g, h, nick, st):
        only = getattr(col, "only", None)
        if not (only and only[1] not in ("morning",)):
            try:
                n_ = col.vampir_bag(h, nick)
                st.got += n_
                if n_:
                    col.mark_skill(g, nick, "🔨")
            except SectionStop:
                col.back(g, h, 3)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                col.log(T("vampir.plugin.collector_vampir_bag_failure", nick=nick, e=e), level="warn")


PLUGIN = VampirPlugin()
