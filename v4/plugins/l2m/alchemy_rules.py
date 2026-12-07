"""L2M: alchemy rules and layout, bag parsing (what is jewellery, what is a weapon, what is not equipment), shop subsections.
Moved from core/collector_common.py verbatim."""
import re

# L2M alchemy (recordings 29.11, window 1920x1080): the bag on the right 4x6 cells, the tooltip with the name ~90 px above the cell
ALCH = {
    "cols": (1475, 1585, 1695, 1805), "rows": (296, 406, 516, 626, 736, 846),
    "circles": ((708, 771), (819, 849), (960, 870), (1092, 849), (1200, 771)),   # circles 1..5
    "target_col3_x": 740,          # the 3rd "possible cell" in the target search list
    "tap": (1100, 800),            # "Touch the screen to see the alchemy results"
    "dlg_close": (1838, 125),      # the cross of the "Automatic forecast of crafting" window
    "reset_ok": (1117, 709),       # the orange "Reset" in the confirmation window
    "reset": (220, 983),           # the circle-arrow to the left of "Automatic forecast" - reset of the placed set
    "run_btn": (1640, 918), "top": (960, 225),        # the orange "Automatic forecast of crafting" button (bottom right of the window)
}
# forecast targets (anew each time): (search word, exact name) - all in the 3rd cell, only the golden glow
ALCH_TARGETS = (("Ава", "+8 перчатки авадона"), ("Ава", "+8 сапоги авадона"), ("Зуб", "+8 перчатки зубея"),
                ("Зуб", "+8 сапоги зубея"), ("Мол", "+8 кожаные перчатки молнии"))
# 29.11 (your rule): these items enhanced exactly to +6 equal jewellery +1 - fit circles 1-2 if there is no jewellery +1
ALCH_RESET_LEFTOVER = True      # the old set in the circles on entry - always reset
ALCH_PLUS6_AS_JEWEL = ("сапоги кронвиста", "плащ гермункуса")
# 29.11 (your rule): an item +5 and a weapon +7 also equal jewellery +1 (circles 1-2 if there is no jewellery +1)
WEAPON_RX = re.compile(r"меч|мечи|кинжал|клинок|рапир|шпаг|сабл|лук\b|арбалет|посох|жезл|скипетр|булав|молот|топор|секир|"
                       r"копь|алебард|коса\b|когт|кастет|кулачн|парн|клешн|дробящ|двуруч|катан|глеф|цеп\b")
JEWEL_RX = re.compile(r"ожерель|кольц|серьг|пояс|браслет|амулет|подвеск|перстен|талисман|символ|элдарейк")
L2M_SHOP_SUBS = (("пандоры", "Магазин Пандоры"), ("святилище", "Святилище Леи"))   # "Adena" subsections from the recording

NOT_GEAR_RX = re.compile(r"свит|карт|душ|сундук|ящик|мешок|кристалл|камень|эссенц|осколок|фрагмент|"
                         r"зель|эликсир|руда|пыль|печать|сертификат")
