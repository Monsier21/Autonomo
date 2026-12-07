"""Vampir - плагин Autonomo (этап Vampir, шаг 2: обёртка над нынешним кодом сборщика).

Крючки прогона окна перенесены из Collector._one дословно (ветки `g == "vampir"`). Код навыков - plugins/vampir/skills.py.
Включается в config.ini: [autonomo] vampir = on (по умолчанию - прежний Collector._one).
"""
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped, TITLE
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

    # ---------- меню, разделы, возврат в мир ----------
    # признаки открытого РАЗДЕЛА (не меню): на экране почты Vampir есть «Почта» и «Клан» - два слова меню; без этой проверки
    # открывшийся раздел принимался за «меню всё ещё открыто» и значок жали второй раз (30.11, Brinisbar)
    not_menu_words = ("учетная запись", "учётная запись", "удалить все", "забрать все", "забрать всё",
                      # рынок: его вкладка «Клан» и заголовок «Рынок» давали два слова меню -> раздел считался закрытым (30.11)
                      "история сделок", "налоговая ставка", "поиск предметов")

    def safe_nav(self, key):
        return key.startswith("vampir|сумка|")      # 30.11: открыть сумку/окно массового действия - только просмотр

    def drop_reason(self, txt):
        # 05.12: экран выбора персонажа (агент 2 минуты жал кнопку выхода по пустому экрану)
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

    # ---------- офлайн-кач ----------
    # кнопка «Автономный режим» -> окно («Осталось 4 ч. 54 мин.») -> «Включить автономный режим»
    off_open = ("автономный режим",)
    off_go = ("включить автономный режим",)
    off_dialog = ("автономн",)
    off_confirm = ("подтвердить", "ок", "ok")
    off_need = ("автономный режим", "включить автономный режим")   # подтверждение у Vampir - не всегда

    def read_offline_left(self, col, h, nick):
        return col._left_vampir(h, nick)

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
