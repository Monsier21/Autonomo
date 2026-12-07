"""RF: its own screen layout (plugins/rf/layout.yaml) - inventory, event icon and window, raffle board."""
from core.layout import _tup, game

_G = game("rf")
RB = _tup(_G["inventory"])
RF_EVENT_ICON = _tup(_G["event_icon"])
RF_EVENT_DOT = _tup(_G["event_dot"])
RF_EVENT_CLOSE = _tup(_G["event_close"])
RF_BOARD = _tup(_G["board"])
