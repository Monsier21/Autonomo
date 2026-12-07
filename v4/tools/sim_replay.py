"""Прогон движка v3 по сохранённым кадрам реального прогона (без Windows): клик -> следующий кадр.
python tools/sim_replay.py  - проверяет RF, Vampir и L2M по отчёту run_20261124-073327."""
import os, re, sys, tempfile, time
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)
from core import vision
from core.engine import ClientRun, GameDef
from core.log import Log

rows = re.findall(r'<tr>(.*?)</tr>', open(os.path.join(ROOT, 'run_reports/run_20261124-073327.html'), encoding='utf-8').read(), re.S)[1:]
def imgs(i): return [os.path.join(ROOT, 'run_shots', f) for f in re.findall(r'src="\.\./run_shots/([^"]+)"', rows[i - 1])]
def click_of(i): m = re.search(r'в окне (\d+),(\d+)', rows[i - 1]); return (int(m.group(1)), int(m.group(2)))

class W:
    def __init__(s, r): s.r = list(r)
    def rect(s, h): return tuple(s.r)
    def exists(s, h): return True
    def activate(s, h): return True
    def title(s, h): return 'sim'
    def is_min(s, h): return False
    def is_max(s, h): return False
    def restore(s, h): pass
    def move(s, h, x, y, w, hh): s.r = [x, y, w, hh]

class Ctx:
    def __init__(s, frames, rect, back):
        s.frames, s.i, s.clicks = [vision.from_file(f) for f in frames], 0, []
        s.win, s.back, s.ocr = W(rect), back, None
        s.log = Log(tempfile.mkdtemp()); s.inp = s; s.t = time.time()
    def grab(s):
        if time.time() - s.t > 4 and s.i < len(s.frames) - 1:   # игра сама сменила экран (загрузка)
            s.i += 1; s.t = time.time()
        return s.frames[min(s.i, len(s.frames) - 1)]
    def click(s, x, y, **k):
        s.clicks.append(s.back(x, y)); s.i += 1; s.t = time.time()
    def on_unknown(s, *a): pass

def sim(gid, frames, rect, back, expect):
    g = GameDef(os.path.join(BASE, 'games', gid + '.yaml'), os.path.join(BASE, 'anchors'))
    g.unknown_fail = 40
    g.geo = dict(g.geo); g.geo.pop('normalize', None)   # кадры сняты в старом положении окна - не двигаем
    ctx = Ctx(frames, rect, back)
    t = time.time()
    ok = ClientRun(g, 1, 1, ctx).run(total_sec=120)
    print(f'{gid}: {"ДОШЁЛ ДО ЦЕЛИ" if ok else "НЕ ДОШЁЛ"} за {int(time.time()-t)} с; клики v3: {ctx.clicks}')
    print(f'      клики v1/v2 (эталон): {expect}')
    for l in open(os.path.join(ctx.log.base, 'agent_log.txt'), encoding='utf-8'): print('      |', l.rstrip()[21:])
    return ok

if __name__ == '__main__':
    # Кадр «до» первой строки, дальше после каждого клика - кадр «после» этой строки (на кадрах «до» нарисован прицел)
    rf_rows = list(range(6, 15))
    sim('rf', [imgs(rf_rows[0])[0]] + [imgs(i)[1] for i in rf_rows], (-8, -20, 2576, 1408), lambda x, y: (round(x + 8), round(y + 20)), [click_of(i) for i in rf_rows])
    v_rows = list(range(36, 43))
    sim('vampir', [imgs(v_rows[0])[0]] + [imgs(i)[1] for i in v_rows], (0, -20, 2560, 1408), lambda x, y: (round(x), round(y)), [click_of(i) for i in v_rows])
    l_rows = list(range(61, 72))
    sim('l2m', [imgs(l_rows[0])[0]] + [imgs(i)[1] for i in l_rows], (0, 0, 1920, 1080), lambda x, y: (round(x), round(y)), [click_of(i) for i in l_rows])
