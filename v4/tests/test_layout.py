"""Эталон раскладки: значения из plugins/<игра>/layout.yaml должны совпадать с теми, что были константами в collector.py.
Менять эталон - только осознанно, вместе с правкой yaml (и записью-показом, если это координаты)."""
from core import collector, layout
from plugins.l2m import layout as l2m_layout
from plugins.rf import layout as rf_layout
from plugins.vampir import layout as v_layout

GAME_OWN = {"L2M_BAG": l2m_layout, "L2M_EXIT": l2m_layout, "L2M_SHOP_ICON": l2m_layout, "RB": rf_layout,
            "RF_BOARD": rf_layout, "RF_EVENT_CLOSE": rf_layout, "RF_EVENT_DOT": rf_layout, "RF_EVENT_ICON": rf_layout,
            "VB": v_layout}   # своё у игры - в модуле раскладки её плагина

EXPECTED = {'DOT_BOX': {'l2m': (-0.006, 0.022, -0.062, -0.024),
             'rf': (-0.004, 0.03, -0.062, -0.028),
             'vampir': (0.0, 0.026, -0.075, -0.038)},
 'EXIT_BTN': {'rf': (0.9755, 0.0618), 'vampir': (0.974, 0.055)},
 'ICON_DY': {'l2m': 0.03, 'rf': 0.032, 'vampir': 0.034},
 'L2M_BAG': {'close': (1855, 110),
             'cols': 4,
             'first': (1590, 262),
             'icon': (1636, 30),
             'pitch': 82,
             'search': (1599, 186)},
 'L2M_EXIT': (1840, 53),
 'L2M_SHOP_ICON': (1565, 39),
 'MENU_BTN': {'l2m': (0.9625, 0.107), 'rf': (0.963, 0.058), 'vampir': (0.973, 0.053)},
 'MENU_REGION': {'l2m': (0.7, 0.0, 1.0, 1.0)},
 'MENU_WORDS': {'l2m': ('магазин', 'почта', 'аукцион', 'клан', 'бонусы', 'задания'),
                'rf': ('событие', 'инвентарь', 'достижения', 'почта', 'аукцион', 'магазин'),
                'vampir': ('событие', 'сумка', 'достижения', 'почта', 'рынок', 'портреты', 'клан')},
 'OCR_SCALE': {'l2m': 2, 'rf': 1, 'vampir': 1},
 'PAID': {'l2m': (), 'rf': ('аукцион',), 'vampir': ('рынок', 'клан', 'магазин')},
 'RB': {'close': (0.9814, 0.1151),
        'confirm': (0.5873, 0.701),
        'count': (0.74, 0.1, 0.97, 0.15),
        'dlg_close': (0.723, 0.131),
        'go': (0.9099, 0.9531),
        'icon': (0.9204, 0.0597),
        'recycle': (0.9216, 0.9588),
        'tap': (0.6871, 0.6051)},
 'RF_BOARD': (0.19, 0.0539, 0.3494, 0.0987),
 'RF_EVENT_CLOSE': (0.849, 0.1825),
 'RF_EVENT_DOT': (0.793, 0.046),
 'RF_EVENT_ICON': (0.79, 0.062),
 'VB': {'chest_btn': (0.8047, 0.8281),
        'close': (0.9754, 0.1271),
        'dis_btn': (0.7805, 0.831),
        'dis_go': (0.9129, 0.8239),
        'dlg_close': (0.7238, 0.1342),
        'icon': (0.9238, 0.056),
        'load': (0.74, 0.735, 0.97, 0.8),
        'sel': (0.74, 0.8, 0.83, 0.86),
        'tab_ticket': (0.6465, 0.1868),
        'tap': (0.582, 0.4773),
        'use': (0.9199, 0.8281)},
 'VISIT': {'l2m': ('почта', 'сезонный', 'бонусы', 'аукцион'),
           'rf': ('событие', 'достижения', 'почта'),
           'vampir': ('событие', 'особое', 'достижения', 'почта', 'портреты')},
 'WORLD': {'l2m': ['l2m_world', 'l2m_world2', 'l2m_done', 'l2m_sched'],
           'rf': ['rf_world', 'rf_sched_on', 'rf_sched_on2', 'rf_sleep', 'rf_done'],
           'vampir': ['world_menu', 'v_support_toast', 'v_sleep', 'economy']}}


def test_layout_equals_baseline():
    for k, v in EXPECTED.items():
        assert getattr(GAME_OWN.get(k, layout), k) == v, k


def test_collector_uses_layout():
    for k in EXPECTED:
        if k not in GAME_OWN:
            assert getattr(collector, k) is getattr(layout, k), k


def test_types_preserved():
    assert isinstance(layout.MENU_BTN["rf"], tuple)
    assert isinstance(layout.WORLD["rf"], list)
    assert isinstance(v_layout.VB["load"], tuple)
