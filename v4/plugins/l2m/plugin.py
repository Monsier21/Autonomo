"""Lineage2M - плагин Autonomo (этап 2, шаг 3: обёртка над нынешним кодом сборщика).

Крючки прогона окна перенесены из Collector._one дословно (ветки `g == "l2m"`). Код навыков пока живёт в
core/col_l2m.py и core/collector.py - переезжает сюда частями на следующем шаге.
Включается в config.ini: [autonomo] l2m = on (по умолчанию - прежний Collector._one).
"""
from autonomo.contracts import GamePlugin
from core.collector_common import SectionStop, Stopped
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
