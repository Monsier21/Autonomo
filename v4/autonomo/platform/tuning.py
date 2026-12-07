"""Pacing constants (pauses, hover, waits). Overridden by config.ini [speed] without code changes."""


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
