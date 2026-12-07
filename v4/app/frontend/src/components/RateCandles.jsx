import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { fmtRate } from '../format.js';
import { unitSuffix, currencySymbol } from '../calc.js';

const ymd = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

const dmShort = (key) => {
  const [, m, d] = key.split('-');
  return `${d}.${m}`;
};

// Группируем продажи этой игры по дням и считаем open/high/low/close по полю «Курс ФП» на момент продажи.
// Текущий настроенный курс всегда подмешивается как последняя («сегодняшняя») свеча —
// если за сегодня продаж ещё не было, курс просто добавляется отдельной свечой с открытием на уровне вчерашнего закрытия.
// Если истории продаж вообще нет — получаем ровно одну свечу с текущим курсом.
function buildCandles(sales, game, currentRate, server) {
  const rows = (sales || [])
    .filter((s) => s.game === game && Number(s.rate) > 0 && (!server || (s.server || '') === server))
    .slice()
    .sort((a, b) => new Date(a.sold_at) - new Date(b.sold_at));

  const map = new Map();
  for (const s of rows) {
    const key = ymd(new Date(s.sold_at));
    const r = Number(s.rate);
    if (!map.has(key)) {
      map.set(key, { date: key, open: r, high: r, low: r, close: r });
    } else {
      const c = map.get(key);
      c.close = r;
      c.high = Math.max(c.high, r);
      c.low = Math.min(c.low, r);
    }
  }
  const candles = [...map.values()];
  const rate = Number(currentRate) || 0;
  if (!rate) return candles;

  const todayKey = ymd(new Date());
  if (candles.length === 0) {
    return [{ date: todayKey, open: rate, high: rate, low: rate, close: rate, current: true }];
  }
  const last = candles[candles.length - 1];
  if (last.date === todayKey) {
    last.close = rate;
    last.high = Math.max(last.high, rate);
    last.low = Math.min(last.low, rate);
    last.current = true;
  } else {
    candles.push({
      date: todayKey,
      open: last.close,
      high: Math.max(last.close, rate),
      low: Math.min(last.close, rate),
      close: rate,
      current: true,
    });
  }
  return candles;
}

const N = 12; // как в «Заработке» на обзоре: последние 12 периодов
const MON_MS = 86400000;
const startOfWeek = (key) => {
  const [y, m, d] = key.split('-').map(Number);
  const x = new Date(y, m - 1, d);
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return ymd(x);
};

// Подписи значений: ровно столько знаков, сколько у курса (до 4)
export default function RateCandles({ game, rate, unit, currency, server }) {
  const [sales, setSales] = useState(null);
  const [period, setPeriod] = useState('day');
  const wrapRef = useRef(null);
  const [W, setW] = useState(600);

  useEffect(() => {
    let alive = true;
    api.sales().then((rows) => alive && setSales(rows)).catch(() => alive && setSales([]));
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const upd = () => setW(Math.max(260, Math.round(el.clientWidth)));
    upd();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(upd);
    ro.observe(el);
    return () => ro.disconnect();
  }, [sales]);

  if (sales === null) return null;
  const candles = buildCandles(sales, game, rate, server);
  if (candles.length === 0) return null;

  // Периоды: дни с изменениями курса или недели (берём закрытие последнего дня периода), последние 12
  let rows;
  if (period === 'week') {
    const map = new Map();
    for (const c of candles) {
      const k = startOfWeek(c.date);
      const w = map.get(k);
      if (!w) map.set(k, { key: k, label: dmShort(k), open: c.open, high: c.high, low: c.low, close: c.close });
      else { w.close = c.close; w.high = Math.max(w.high, c.high); w.low = Math.min(w.low, c.low); }
    }
    rows = [...map.values()];
  } else {
    rows = candles.map((c) => ({ key: c.date, label: dmShort(c.date), open: c.open, high: c.high, low: c.low, close: c.close }));
  }
  rows = rows.slice(-N);

  const H = 200;
  const padT = 20;
  const padB = 22;
  const bw = W / N;
  const closes = rows.map((r) => r.close);
  const hi = Math.max(...closes);
  const lo = Math.min(...closes);
  // Столбики начинаются не от нуля, иначе разница курса была бы незаметна: низ шкалы чуть ниже минимума
  const floor = hi === lo ? Math.max(0, lo * 0.5) : Math.max(0, lo - (hi - lo) * 0.6);
  const span = Math.max(hi - floor, 1e-9);
  const hOf = (v) => Math.max(3, ((H - padB - padT) * (v - floor)) / span);

  const last = rows[rows.length - 1];
  const prev = rows.length > 1 ? rows[rows.length - 2] : null;
  const trend = prev ? (last.close >= prev.close ? 'up' : 'down') : '';
  // Пустые слоты слева, чтобы последний столбик стоял справа, как в «Заработке»
  const offset = N - rows.length;

  return (
    <div className="candles-wrap earn">
      <div className="earn-head">
        <span className="muted">Динамика курса</span>
        <div className="earn-ctrl">
          <div className="seg">
            <button type="button" className={period === 'day' ? 'on' : ''} onClick={() => setPeriod('day')}>Дни</button>
            <button type="button" className={period === 'week' ? 'on' : ''} onClick={() => setPeriod('week')}>Недели</button>
          </div>
        </div>
      </div>
      <div className="muted earn-total">
        Сейчас: <b className={trend ? `candles-last ${trend}` : ''}>{fmtRate(last.close)} {currencySymbol(currency)}{unitSuffix(unit)}</b>
      </div>
      <div ref={wrapRef} style={{ width: '100%' }}>
        <svg className="earn-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Динамика курса">
          <line x1="0" x2={W} y1={H - padB} y2={H - padB} stroke="rgba(255,255,255,0.12)" />
          {rows.map((r, i) => {
            const slot = offset + i;
            const h = hOf(r.close);
            const x = slot * bw + bw * 0.18;
            const w = bw * 0.64;
            const isLast = i === rows.length - 1;
            const showLabel = bw >= 44 || (rows.length - 1 - i) % 2 === 0;
            return (
              <g key={`${r.key}-${i}`}>
                <rect x={x} y={H - padB - h} width={w} height={h} rx="3" fill={isLast ? 'var(--accent)' : 'rgba(255, 91, 53, 0.55)'}>
                  <title>{`${r.label}: открытие ${fmtRate(r.open)}, макс ${fmtRate(r.high)}, мин ${fmtRate(r.low)}, закрытие ${fmtRate(r.close)}`}</title>
                </rect>
                <text x={x + w / 2} y={H - padB - h - 5} textAnchor="middle" fontSize="11" fill="var(--text)">{fmtRate(r.close)}</text>
                {showLabel && (
                  <text x={x + w / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">{r.label}</text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
