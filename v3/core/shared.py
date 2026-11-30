"""Общие функции для всех прогонов (цикл, Сборщик, алмазы, офлайн): одно место вместо копий в каждом файле.

Правило: если вещь нужна больше чем одному прогону - она живёт ЗДЕСЬ, а файлы её вызывают. Карта: FEATURES.md.
  * nick_key / NickMap - один аккаунт под любым написанием («Мұха» = «Муха»), в том числе в файлах памяти;
  * wait_until - ждать условие ВРЕМЕНЕМ, а не числом кругов (число кругов ломается, когда меняем паузы);
  * is_sleep_text / sleep_screen - спящий экран игры;
  * TUNING - темп (паузы, наведение, ожидание списка): правится в config.ini [speed], без правок кода."""
import time
from .errors import Stopped

# Ники в заголовках окон часто «стилизованы»: казахские и латинские буквы-двойники, цифры вместо букв (Мұха, Өтто, 06aHa).
# Приводим и ник из приложения, и ник из заголовка к одному «скелету» - так они сравниваются надёжно.
_LOOK = str.maketrans({
    "ұ": "у", "ү": "у", "ө": "о", "і": "и", "қ": "к", "ғ": "г", "ң": "н", "ә": "а", "һ": "х", "ё": "е", "й": "и",
    "a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у", "k": "к", "m": "м", "t": "т", "h": "н",
    "b": "в", "0": "о", "6": "б", "3": "з"})


def nick_key(s):
    return (s or "").strip().casefold().translate(_LOOK)


def _norm_key(k):
    """'l2m|Мұха' -> 'l2m|мух..' ; 'Мұха' -> 'мух..' (префикс игры до « | » сохраняем как есть)."""
    k = str(k)
    if "|" in k:
        g, n = k.split("|", 1)
        return g + "|" + nick_key(n)
    return nick_key(k)


class NickMap(dict):
    """Словарь «ник -> запись» для файлов памяти: ключ находится по нормализованному нику, а не буква в букву.
    Файл, записанный раньше под «Мұха», находится и по «Муха» (и наоборот); новые ключи пишутся как переданы."""

    def _k(self, key):
        if dict.__contains__(self, key):
            return key
        nk = _norm_key(key)
        for k in self:
            if _norm_key(k) == nk:
                return k
        return key

    def __getitem__(self, key):
        return dict.__getitem__(self, self._k(key))

    def get(self, key, default=None):
        return dict.get(self, self._k(key), default)

    def __contains__(self, key):
        return dict.__contains__(self, self._k(key))

    def __setitem__(self, key, value):
        dict.__setitem__(self, self._k(key), value)

    def pop(self, key, *a):
        return dict.pop(self, self._k(key), *a)

    def setdefault(self, key, default=None):
        return dict.setdefault(self, self._k(key), default)


def wait_until(log, cond, timeout, step=0.3, cat=None):
    """Ждать, пока cond() станет истиной, не дольше timeout секунд. True - дождались. Терпение задаётся ВРЕМЕНЕМ:
    паузы между проверками можно менять, не меняя, сколько агент готов ждать."""
    t0 = time.time()
    while True:
        try:
            if cond():
                return True
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        if time.time() - t0 >= timeout:
            return False
        if cat and hasattr(log, "phase"):
            with log.phase(cat):
                log.sleep(step)
        else:
            log.sleep(step)


def is_sleep_text(t):
    """Текст экрана - «Проведите по центру…» (спящий режим / энергосбережение), в любом из трёх прогонов."""
    t = " ".join((t or "").lower().split())
    return "проведите" in t and any(k in t for k in ("энергосбережени", "спящего режима", "экономии энергии"))


def sleep_screen(ctx, game, win, h, kind, grab_pil=None):
    """Спящий экран, который не «почти чёрный» (Vampir: шар и яркая линия по центру): по картинке-якорю игры или по
    тексту. Одно определение для Сборщика и чтения алмазов."""
    try:
        names = [n for n in (("v_sleep", "economy") if kind == "vampir" else ("rf_sleep", "rf_done") if kind == "rf" else ())
                 if n in game.anchors]
        n, _ = game.detect(ctx.grab(), win, h, names) if names else (None, 0)
        if n:
            return True
        if grab_pil is not None and getattr(ctx, "ocr", None):
            return is_sleep_text(grab_pil())
    except Exception as e:
        if isinstance(e, Stopped):
            raise
    return False


# ---------- темп: все «магические числа» про скорость - здесь; config.ini [speed] переопределяет ----------
TUNING = {
    "fresh_sec": 1.5,         # сколько секунд после нажатия кадр считается «свежим» (не ждать покоя второй раз)
    "nap_factor": 0.6,        # паузы СРАЗУ после проверенного нажатия укорачиваются до этой доли
    "nap_min": 0.4,           # ...но не короче, с
    "hover_pre": 0.1,         # наведение мыши в окнах игр: до сдвига на кнопку, с
    "hover_post": 0.15,       # и после, с (лаунчеры: 0.25 + 0.45 - не меняется)
    "settle_timeout": 2.5,    # ждать успокоения списка сумки не дольше, с
    "empty_recheck": 0.8,     # перепроверка «пусто» в сумке, с
    "packs_ttl_h": 4.0,       # метка «карты/души открыты» живёт не дольше, ч (новые падают с мобов во время кача)
}


def configure(cfg):
    """Прочитать [speed] из config.ini (cfg - ConfigParser). Ошибка в значении - остаётся умолчание."""
    try:
        if cfg is None or not cfg.has_section("speed"):
            return
        for k, v in cfg.items("speed"):
            if k in TUNING:
                try:
                    TUNING[k] = float(v)
                except ValueError:
                    pass
    except Exception:
        pass
