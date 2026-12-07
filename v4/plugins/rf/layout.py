"""RF: своя раскладка экрана (plugins/rf/layout.yaml) - инвентарь, значок и окно события, доска розыгрыша."""
from core.layout import _tup, game

_G = game("rf")
RB = _tup(_G["inventory"])
RF_EVENT_ICON = _tup(_G["event_icon"])
RF_EVENT_DOT = _tup(_G["event_dot"])
RF_EVENT_CLOSE = _tup(_G["event_close"])
RF_BOARD = _tup(_G["board"])
