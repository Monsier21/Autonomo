import React, { useEffect, useMemo, useRef, useState } from 'react';

import { tr, locale } from '../i18n';
const MON = [tr("EarningsChart.jan"), tr("EarningsChart.feb"), tr("EarningsChart.mar"), tr("EarningsChart.apr"), tr("EarningsChart.may"), tr("EarningsChart.jun"), tr("EarningsChart.jul"), tr("EarningsChart.aug"), tr("EarningsChart.sep"), tr("EarningsChart.oct"), tr("EarningsChart.nov"), tr("EarningsChart.dec")];
const N = 12;

const startOfWeek = (d) => {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return x;
};
const compact = (v) => {
  const a = Math.abs(v);
  if (a >= 1e6) return tr("EarningsChart.m", { p0: (v / 1e6).toFixed(1).replace('.', ',') });
  if (a >= 1000) return tr("EarningsChart.k", { p0: (v / 1000).toFixed(a >= 10000 ? 0 : 1).replace('.', ',') });
  return String(Math.round(v));
};
const money = (v, cur) => v.toLocaleString(locale(), { maximumFractionDigits: cur === 'usd' ? 2 : 0 });
const SYM = { uah: '₴', rub: '₽', usd: '$' };

// Earnings by weeks or months (last 12) and the share of games. Computed from the sales history.
export default function EarningsChart({ sales }) {
  const [period, setPeriod] = useState('week');
  const [cur, setCur] = useState('uah');

  const data = useMemo(() => {
    const now = new Date();
    const buckets = [];
    for (let i = N - 1; i >= 0; i--) {
      let start;
      let label;
      if (period === 'week') {
        start = startOfWeek(now);
        start.setDate(start.getDate() - 7 * i);
        label = `${String(start.getDate()).padStart(2, '0')}.${String(start.getMonth() + 1).padStart(2, '0')}`;
      } else {
        start = new Date(now.getFullYear(), now.getMonth() - i, 1);
        label = MON[start.getMonth()];
      }
      buckets.push({ start: start.getTime(), label, value: 0 });
    }
    const first = buckets[0].start;
    const games = new Map();
    for (const s of sales || []) {
      const t = new Date(s.sold_at).getTime();
      if (t < first) continue;
      let idx = 0;
      for (let i = 0; i < buckets.length; i++) if (t >= buckets[i].start) idx = i;
      const v = Number(s[cur]) || 0;
      buckets[idx].value += v;
      games.set(s.game, (games.get(s.game) || 0) + v);
    }
    const gameList = [...games.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6);
    return { buckets, gameList, total: buckets.reduce((s, b) => s + b.value, 0) };
  }, [sales, period, cur]);

  // Width follows the container: SVG is drawn 1:1, the font does not stretch on wide screens
  const wrapRef = useRef(null);
  const [W, setW] = useState(600);
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const upd = () => setW(Math.max(260, Math.round(el.clientWidth)));
    upd();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(upd);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const H = 200;
  const padB = 22;
  const padT = 20;
  const max = Math.max(...data.buckets.map((b) => b.value), 1);
  const bw = W / N;
  const gameMax = Math.max(...data.gameList.map((g) => g[1]), 1);

  return (
    <div className="card earn">
      <div className="earn-head">
        <h3>{tr("EarningsChart.earnings")}</h3>
        <div className="earn-ctrl">
          <div className="seg">
            <button type="button" className={period === 'week' ? 'on' : ''} onClick={() => setPeriod('week')}>{tr("EarningsChart.weeks")}</button>
            <button type="button" className={period === 'month' ? 'on' : ''} onClick={() => setPeriod('month')}>{tr("EarningsChart.months")}</button>
          </div>
          <div className="seg">
            {['uah', 'rub', 'usd'].map((c) => (
              <button key={c} type="button" className={cur === c ? 'on' : ''} onClick={() => setCur(c)}>{SYM[c]}</button>
            ))}
          </div>
        </div>
      </div>
      <div className="muted earn-total">
        {tr("EarningsChart.last")} {N} {period === 'week' ? tr("EarningsChart.weeks_2") : tr("EarningsChart.months_2")}: <b>{money(data.total, cur)} {SYM[cur]}</b>
      </div>
      <div ref={wrapRef} style={{ width: '100%' }}>
      <svg className="earn-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={tr("EarningsChart.earnings_by_period")}>
        <line x1="0" x2={W} y1={H - padB} y2={H - padB} stroke="rgba(255,255,255,0.12)" />
        {data.buckets.map((b, i) => {
          const h = ((H - padB - padT) * b.value) / max;
          const x = i * bw + bw * 0.18;
          const w = bw * 0.64;
          return (
            <g key={b.start}>
              <rect x={x} y={H - padB - h} width={w} height={Math.max(h, b.value > 0 ? 2 : 0)} rx="3" fill={i === N - 1 ? 'var(--accent)' : 'rgba(255, 91, 53, 0.55)'}>
                <title>{`${b.label}: ${money(b.value, cur)} ${SYM[cur]}`}</title>
              </rect>
              {b.value > 0 && (
                <text x={x + w / 2} y={H - padB - h - 5} textAnchor="middle" fontSize="11" fill="var(--text)">{compact(b.value)}</text>
              )}
              {(bw >= 44 || (N - 1 - i) % 2 === 0) && (
                <text x={x + w / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">{b.label}</text>
              )}
            </g>
          );
        })}
      </svg>
      </div>
      {data.gameList.length > 0 && (
        <div className="earn-games">
          {data.gameList.map(([g, v]) => (
            <div key={g} className="earn-game">
              <span className="earn-game-name">{g}</span>
              <span className="earn-game-bar"><i style={{ width: `${(v / gameMax) * 100}%` }} /></span>
              <span className="earn-game-val">{money(v, cur)} {SYM[cur]}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
