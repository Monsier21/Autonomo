"""One window run step by step (Autonomo): the common order is here, the game's own things - in the game hooks (plugins/<game>/plugin.py).

The order and checks were moved from the former Collector._one verbatim (07.12 the old _one was removed; its steps on recordings
and scenarios are the references in tests/data/autonomo_golden_*.json). The module temporarily lives in core/ (it needs the Collector's constants and
types); it will move to autonomo/library when the Collector is split.
"""
from autonomo.i18n import T  # noqa: E402
from .collector_common import PAID, SectionStop, Stopped, TITLE, VISIT, reddots
from .errors import ClientDropped


class WindowState:
    """Shared state of the window run between steps."""

    def __init__(self):
        self.got = 0
        self.done = set()
        self.starved = []          # sections where there was not enough room in the bag
        self.recovering = False


class GameHooks:
    """Game hooks for the window run. By default - nothing of its own (common behaviour)."""
    can_free_bag = False           # "bag is full" - postpone the other sections and free space

    def prepare(self, col, g, h):
        col.wake(g, h)

    def before_menu(self, col, g, h, nick, st):
        """Steps before the menu. True - the window run ends here (a single-skill check)."""
        return False

    def can_free(self, col, g):
        return False

    def after_menu(self, col, g, h, nick, st):
        pass

    def settle(self, col, g, h, nick):
        col._settle_ok = col.r.settle_window(g, h)


def run_window(col, hooks, g, h, nick):
    col.cur_h = h                                  # for presses without an explicit window (close, OK)
    col._dropped_now = False
    col._bag_full, col._nick = False, nick
    col._packs_dirty = False
    col._mail_retry, col._mail_second = False, False
    col._bag_free = None                           # free cells by the last bag reading (None - unknown)
    col._menu_up = False
    col.stats.setdefault(g, {"ok": 0, "all": 0, "got": 0})
    col.stats[g]["all"] += 1
    try:
        hooks.prepare(col, g, h)
        col.back(g, h, 4)                          # a section/window was left open - first into the world
        st = WindowState()
        col._draw_done = False
        if hooks.before_menu(col, g, h, nick, st):
            return
        lines = col.open_menu(g, h)
        todo = col.dotted(g, h, lines) if lines else []
        col.log(T('routine.collector_red_dots_in_the', v=TITLE[g], nick=nick, v2=', '.join(todo) or T("common.no")))
        if lines and not todo and (getattr(col, "only", None) or col.mode == "learn"):
            # analysis of "no dots": a full menu snapshot + what was read (captions) and what was found (dots)
            want = tuple(lb for lb in VISIT[g] + PAID[g] if col.label_on(g, lb))
            seen = [(c[3], int(c[1]), int(c[2])) for c in col.phrase(lines, want)]
            x, y, w, hh = col.rect(h)
            a = col.ctx.grab().crop(x, y, w, hh)
            dots = [(int(dx), int(dy)) for dx, dy, _ in (reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else [])]
            col.trace("меню_без_точек", lines, lossless=True)
            col.log(T('routine.collector_menu_analysis_looking_for', want=want, v=seen or T("common.none_at_all"), v2=dots[:12]), level="warn")
        can_free = hooks.can_free(col, g)
        for label in todo:
            col.log.check_stop()
            if label in st.done:
                continue
            if can_free and getattr(col, "_bag_full", False):
                # 29.11 (your rule): the bag is full - we do not go through the other sections in vain, we free space at once
                rest = [lb for lb in todo if lb not in st.done and lb not in st.starved]
                st.starved.extend(rest)
                col.log(T("routine.collector_the_bag_is_full", v=TITLE[g], nick=nick, v2=', '.join(rest)))
                break
            st.done.add(label)
            try:
                if label in PAID[g]:                       # the menu is already open - the scenario presses the icon in it
                    col._entered = None
                    getattr(col, f"paid_{g}")(h, nick, only=label, lines=lines)
                    if col._entered == label and label in col.SKILL_EMOJI:
                        col.mark_skill(g, nick, col.SKILL_EMOJI[label])     # entered = there was something (red dot) and the scenario ran
                    continue
                st.got += col._claim_section(g, h, nick, label, lines)
            except SectionStop:
                col.log(T("routine.collector_finished_by_your_answer", v=TITLE[g], nick=nick, label=label))
            if getattr(col, "_bag_full", False) and label not in st.starved:
                st.starved.append(label)                   # the bag ran out on this section - we will return after freeing space
            if not [lb for lb in todo if lb not in st.done]:
                break                                      # no more sections - we do not open the menu again
            if can_free and getattr(col, "_bag_full", False):
                continue                                   # the next pass of the cycle will postpone the rest; we do not page through the menu
            col.back(g, h, 3, to_menu=True)
            lines = col.menu_open(g, h) or col.open_menu(g, h)   # the next section - from the menu (a fresh snapshot)
            if lines is None:
                break
        col._verify_menu(g, h, nick, todo, st.done, st.starved)   # layer 2: did the dots of the completed sections go out
        hooks.after_menu(col, g, h, nick, st)
        try:                                            # the diamond panel is visible only in the world - exit the menu/section
            col.close_menu(g, h)
            col.back(g, h, 4)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        only_ = getattr(col, "only", None)
        if not (only_ and only_[1] != "morning"):        # a single-skill check - we do not read diamonds
            col._diamonds_after(g, h, nick)              # window diamonds - into the table (the auction and rewards change them)
        col.stats[g]["got"] += st.got
        col.stats[g]["ok"] += 1
        if not getattr(col, "only", None) or col.only[1] == "morning":
            col.day_mark(g, nick)                       # the window was run in this game day
        col.log(T("routine.collector_done_pressed_receive_collect", v=TITLE[g], nick=nick, got=st.got))
    except ClientDropped:
        if getattr(col, "_recovered", False):
            return
        col.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: вылет клиента - окно поднимется само")
    except Exception as e:
        if isinstance(e, Stopped):
            raise
        shot = col.log.shot(col.ctx.grab(), f"collector_fail_{g}")
        col.log(T("routine.collector_error", v=TITLE[g], nick=nick, e=e), level="error", shot=shot)
        col.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: ошибка, снимок в журнале")
    finally:
        if getattr(col, "_dropped_now", False):
            col._dropped_now = False         # the client was kicked: nothing to close/put to sleep
        else:
            col.close_menu(g, h)
            col.back(g, h, 4)
            only_ = getattr(col, "only", None)
            if not (only_ and only_[1] != "morning"):    # a single-skill check from the tray: we leave the window as is (30.11)
                try:
                    hooks.settle(col, g, h, nick)
                    col._verify_sleep(g, h, nick)        # layer 2: the window really sleeps (record only)
                    col.r.park(g, h)                     # 05.12: the window has done its work and sleeps - minimise at once
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    col.log(T("routine.collector_window_was_not_put", h=h, e=e), level="warn")
