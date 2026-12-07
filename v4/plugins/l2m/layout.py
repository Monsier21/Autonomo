"""L2M: своя раскладка экрана (plugins/l2m/layout.yaml) - сумка, значок магазина, стрелка выхода."""
from core.layout import _tup, game

_G = game("l2m")
L2M_BAG = _tup(_G["bag"])
L2M_SHOP_ICON = _tup(_G["shop_icon"])
L2M_EXIT = _tup(_G["exit"])
