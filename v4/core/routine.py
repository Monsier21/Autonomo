"""Прогон одного окна по шагам (Autonomo, этап 2): общий порядок здесь, своё - в крючках игры (plugins/<игра>).

Порядок и проверки перенесены из Collector._one дословно. Пока у игры не включён переключатель
`[autonomo] <игра> = on` в config.ini, работает прежний Collector._one - поведение не меняется.
Модуль временно живёт в core/ (ему нужны константы и типы сборщика); в autonomo/library переедет,
когда сборщик разделится.
"""
from .collector_common import PAID, SectionStop, Stopped, TITLE, VISIT, reddots
from .errors import ClientDropped


class WindowState:
    """Общее состояние прогона окна между шагами."""

    def __init__(self):
        self.got = 0
        self.done = set()
        self.starved = []          # разделы, где не хватило места в сумке
        self.recovering = False


class GameHooks:
    """Крючки игры для прогона окна. По умолчанию - ничего своего (общее поведение)."""
    can_free_bag = False           # «сумка полна» - отложить остальные разделы и освободить место

    def prepare(self, col, g, h):
        col.wake(g, h)

    def before_menu(self, col, g, h, nick, st):
        """Шаги до меню. True - прогон окна на этом закончен (проверка одного навыка)."""
        return False

    def can_free(self, col, g):
        return False

    def after_menu(self, col, g, h, nick, st):
        pass

    def settle(self, col, g, h, nick):
        col._settle_ok = col.r.settle_window(g, h)


def run_window(col, hooks, g, h, nick):
    col.cur_h = h                                  # для нажатий без явного окна (закрыть, ОК)
    col._dropped_now = False
    col._bag_full, col._nick = False, nick
    col._packs_dirty = False
    col._mail_retry, col._mail_second = False, False
    col._bag_free = None                           # свободных клеток по последнему чтению сумки (None - не знаем)
    col._menu_up = False
    col.stats.setdefault(g, {"ok": 0, "all": 0, "got": 0})
    col.stats[g]["all"] += 1
    try:
        hooks.prepare(col, g, h)
        col.back(g, h, 4)                          # остался открытым раздел/окно - сначала в мир
        st = WindowState()
        col._draw_done = False
        if hooks.before_menu(col, g, h, nick, st):
            return
        lines = col.open_menu(g, h)
        todo = col.dotted(g, h, lines) if lines else []
        col.log(f"сборщик: {TITLE[g]} {nick} - красные точки в меню: {', '.join(todo) or 'нет'}")
        if lines and not todo and (getattr(col, "only", None) or col.mode == "learn"):
            # разбор «точек нет»: полный снимок меню + что прочитано (подписи) и что найдено (точки)
            want = tuple(lb for lb in VISIT[g] + PAID[g] if col.label_on(g, lb))
            seen = [(c[3], int(c[1]), int(c[2])) for c in col.phrase(lines, want)]
            x, y, w, hh = col.rect(h)
            a = col.ctx.grab().crop(x, y, w, hh)
            dots = [(int(dx), int(dy)) for dx, dy, _ in (reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else [])]
            col.trace("меню_без_точек", lines, lossless=True)
            col.log(f"сборщик: разбор меню - ищу {want}, подписи прочитаны: {seen or 'ни одной'}; "
                    f"красные точки (в окне): {dots[:12]}", level="warn")
        can_free = hooks.can_free(col, g)
        for label in todo:
            col.log.check_stop()
            if label in st.done:
                continue
            if can_free and getattr(col, "_bag_full", False):
                # 29.11 (ваше правило): сумка полна - не ходим по остальным разделам впустую, сразу освобождаем место
                rest = [lb for lb in todo if lb not in st.done and lb not in st.starved]
                st.starved.extend(rest)
                col.log(f"сборщик: L2M {nick} - сумка полна: остальные разделы ({', '.join(rest)}) отложены, "
                        "сначала освобождаю место")
                break
            st.done.add(label)
            try:
                if label in PAID[g]:                       # меню уже открыто - сценарий жмёт значок в нём
                    getattr(col, f"paid_{g}")(h, nick, only=label, lines=lines)
                    continue
                st.got += col._claim_section(g, h, nick, label, lines)
            except SectionStop:
                col.log(f"сборщик: {TITLE[g]} {nick} «{label}» - закончили по вашему ответу")
            if getattr(col, "_bag_full", False) and label not in st.starved:
                st.starved.append(label)                   # сумка кончилась на этом разделе - вернёмся после освобождения места
            if not [lb for lb in todo if lb not in st.done]:
                break                                      # разделов больше нет - меню заново не открываем
            if can_free and getattr(col, "_bag_full", False):
                continue                                   # следующий проход цикла отложит остальное; меню не листаем
            col.back(g, h, 3, to_menu=True)
            lines = col.menu_open(g, h) or col.open_menu(g, h)   # следующий раздел - из меню (свежий снимок)
            if lines is None:
                break
        col._verify_menu(g, h, nick, todo, st.done, st.starved)   # слой 2: погасли ли точки у пройденных разделов
        hooks.after_menu(col, g, h, nick, st)
        try:                                            # панель алмазов видна только в мире - выходим из меню/раздела
            col.close_menu(g, h)
            col.back(g, h, 4)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        only_ = getattr(col, "only", None)
        if not (only_ and only_[1] != "morning"):        # проверка одного навыка - алмазы не читаем
            col._diamonds_after(g, h, nick)              # алмазы окна - в таблицу (аукцион и награды их меняют)
        col.stats[g]["got"] += st.got
        col.stats[g]["ok"] += 1
        if not getattr(col, "only", None) or col.only[1] == "morning":
            col.day_mark(g, nick)                       # окно прогнано в эти игровые сутки
        col.log(f"сборщик: {TITLE[g]} {nick} - готово, нажато «получить/забрать»: {st.got}")
    except ClientDropped:
        if getattr(col, "_recovered", False):
            return
        col.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: вылет клиента - окно поднимется само")
    except Exception as e:
        if isinstance(e, Stopped):
            raise
        shot = col.log.shot(col.ctx.grab(), f"collector_fail_{g}")
        col.log(f"сборщик: {TITLE[g]} {nick} - ошибка {e!r}", level="error", shot=shot)
        col.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: ошибка, снимок в журнале")
    finally:
        if getattr(col, "_dropped_now", False):
            col._dropped_now = False         # клиента выбило: закрывать/укладывать нечего
        else:
            col.close_menu(g, h)
            col.back(g, h, 4)
            only_ = getattr(col, "only", None)
            if not (only_ and only_[1] != "morning"):    # проверка одного навыка из трея: окно оставляем как есть (30.11)
                try:
                    hooks.settle(col, g, h, nick)
                    col._verify_sleep(g, h, nick)        # слой 2: окно правда спит (только запись)
                    col.r.park(g, h)                     # 05.12: окно отработало и спит - сразу сворачиваем
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    col.log(f"сборщик: окно {h} не уложено ({e!r})", level="warn")
