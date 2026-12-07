import numpy as np

from core.pace import Pace


class Scr:
    def __init__(self, a): self.a = a
    def crop(self, *r): return self.a


def mk(frames):
    """frames(t) -> картинка по номеру вызова grab"""
    st = {"n": 0, "clicks": 0, "log": []}

    def grab():
        st["n"] += 1
        return Scr(frames(st))
    p = Pace(grab, log=lambda m, **k: st["log"].append(m), sleep=lambda s: None)
    return p, st


def img(v, noise=0):
    a = np.full((120, 200, 3), v, np.uint8)
    if noise:
        a[::7, ::7] = (v + noise) % 255
    return a


def test_reaction_counted_and_no_retry():
    # после нажатия экран меняется сразу
    p, st = mk(lambda st: img(200 if st["clicks"] else 30))
    ok = p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", st["clicks"] + 1))
    assert ok and st["clicks"] == 1


def test_no_reaction_retries_then_gives_up():
    p, st = mk(lambda st: img(30))
    p.timeout = lambda h: 0.0                         # без реальных ожиданий
    ok = p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", st["clicks"] + 1), retries=2)
    assert not ok and st["clicks"] == 3 and any("ещё раз" in m for m in st["log"])


def test_paid_never_retried():
    p, st = mk(lambda st: img(30))
    p.timeout = lambda h: 0.0
    p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", st["clicks"] + 1), retries=0)
    assert st["clicks"] == 1


def test_lag_grows_factor_and_logs():
    p, st = mk(lambda st: img(30))
    for _ in range(6):
        p.note(1, 8.0)
    # лаги растягивают ожидания, но в разумных пределах: коротко ждём и решаем по свежему экрану
    assert 2 <= p.factor(1) <= 2.5 and 4 < p.timeout(1) <= 5 and any("тормозит" in m for m in st["log"])
    assert p.factor(2) == 1.0                         # другое окно - свой темп


def test_animated_background_is_not_a_reaction():
    # мир мерцает (шум), но реакции на нажатие нет - не путать мерцание с изменением
    p, st = mk(lambda st: img(30, noise=40 if st["n"] % 2 else 0))
    p.timeout = lambda h: 0.0
    assert not p.click(1, (0, 0, 200, 120), lambda: None, retries=0)


def test_steady_animation_counts_as_stable_but_fade_does_not():
    import itertools
    # анимация мира: кадры чередуются, изменение каждый раз одинаковое -> спокойно быстро
    p, st = mk(lambda st: img(30, noise=60 if st["n"] % 2 else 0))
    assert p.stable((0, 0, 200, 120), timeout=5)
    # затухание (переход экрана): изменение каждый раз меньше вдвое - пока затухает, не спокойно
    vals = itertools.chain([200, 120, 80, 60, 50], itertools.repeat(50))
    p2, st2 = mk(lambda st: img(next(vals)))
    t = __import__("time").time()
    assert p2.stable((0, 0, 200, 120), timeout=5)
    assert st2["n"] >= 5                                       # дождался конца затухания


def test_small_local_change_is_a_reaction():
    # нажатие меняет только угол кадра (вкладка) - в среднем по кадру мало, по участку - явная реакция
    def f(st):
        a = img(30)
        if st["clicks"]:
            a[:20, :34] = 230
        return a
    p, st = mk(f)
    assert p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", 1), retries=0)


def test_one_repaint_spike_does_not_inflate_noise_and_real_click_effect_is_seen():
    # 01.12: один кадр посреди перерисовки давал «фон» ~100, порог 1.8 x фон > реакции клика (~40) -> «не отреагировала».
    # Спокойный экран + один «всплеск» в одном из кадров измерения: фон должен остаться маленьким.
    def frames(st):
        n = st["n"]
        if st["clicks"]:
            return img(75)                           # клик меняет кадр на ~45
        return img(200) if n == 2 else img(30)        # 2-й кадр - всплеск при перерисовке
    p, st = mk(frames)
    _, base = p.noise((0, 0, 200, 120))
    assert base < 5, base                              # раньше (одна пара кадров) было > 100
    p2, st2 = mk(frames)
    ok = p2.click(1, (0, 0, 200, 120), lambda: st2.__setitem__("clicks", st2["clicks"] + 1))
    assert ok and st2["clicks"] == 1                  # реакцию увидели с первого нажатия, без повтора


def _noisy_world(st, patch):
    """Верх экрана шумит как анимированный мир, низ статичен; после нажатия у места клика меняется кусочек кадра."""
    rng = np.random.default_rng(st["n"])
    a = np.full((120, 200, 3), 60, np.uint8)
    a[:60] = rng.integers(0, 255, (60, 200, 3), dtype=np.uint8)
    if patch and st["clicks"]:
        a[100:120, 128:160] = 100
    return a


def test_small_change_near_click_is_reaction_despite_world_noise():
    """05.12: кнопка меняет маленький участок, а общий порог поднят шумом мира - раньше «игра не отреагировала»."""
    p, st = mk(lambda st: _noisy_world(st, True))
    ok = p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", 1), retries=0, pos=(150, 105))
    assert ok


def test_no_change_near_click_is_still_miss():
    p, st = mk(lambda st: _noisy_world(st, False))
    p.timeout = lambda h: 0.0
    ok = p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", 1), retries=0, pos=(150, 105))
    assert not ok


def test_without_pos_old_behavior_keeps():
    p, st = mk(lambda st: _noisy_world(st, True))
    p.timeout = lambda h: 0.0
    ok = p.click(1, (0, 0, 200, 120), lambda: st.__setitem__("clicks", 1), retries=0)
    assert not ok                                         # без места нажатия - как раньше (общий порог)
