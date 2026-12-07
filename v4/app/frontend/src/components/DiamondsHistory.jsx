import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';

import { tr, locale } from '../i18n';
const fmtDT = (iso) =>
  new Date(iso).toLocaleString(locale(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const num = (v) => Number(v).toLocaleString(locale(), { maximumFractionDigits: 0 });

// Diamond measurement history of an account: chart and latest changes
export default function DiamondsHistory({ account, onClose }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    api.accountHistory(account.id).then((r) => alive && setRows(r)).catch((e) => alive && setError(e.message));
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => {
      alive = false;
      document.removeEventListener('keydown', onKey);
    };
  }, [account.id, onClose]);

  let chart = null;
  if (rows && rows.length > 0) {
    const W = 560;
    const H = 180;
    const pl = 8;
    const pr = 8;
    const pt = 14;
    const pb = 22;
    const t0 = new Date(rows[0].recorded_at).getTime();
    const t1 = new Date(rows[rows.length - 1].recorded_at).getTime();
    const vals = rows.map((r) => r.amount);
    let lo = Math.min(...vals);
    let hi = Math.max(...vals);
    if (hi === lo) {
      hi += 1;
      lo = Math.max(0, lo - 1);
    }
    const x = (t) => (t1 === t0 ? W / 2 : pl + ((t - t0) / (t1 - t0)) * (W - pl - pr));
    const y = (v) => pt + (1 - (v - lo) / (hi - lo)) * (H - pt - pb);
    const pts = rows.map((r) => `${x(new Date(r.recorded_at).getTime()).toFixed(1)},${y(r.amount).toFixed(1)}`);
    chart = (
      <svg className="dh-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={tr("DiamondsHistory.diamond_chart")}>
        <line x1={pl} x2={W - pr} y1={H - pb} y2={H - pb} stroke="rgba(255,255,255,0.12)" />
        <polyline points={pts.join(' ')} fill="none" stroke="var(--accent)" strokeWidth="2.2" strokeLinejoin="round" />
        {rows.map((r, i) => (
          <circle key={r.recorded_at + i} cx={x(new Date(r.recorded_at).getTime())} cy={y(r.amount)} r="3.2" fill="var(--accent)">
            <title>{`${fmtDT(r.recorded_at)}: ${num(r.amount)}`}</title>
          </circle>
        ))}
        <text x={pl} y={pt - 3} fontSize="11" fill="var(--muted)">{num(hi)}</text>
        <text x={pl} y={H - pb - 4} fontSize="11" fill="var(--muted)">{num(lo)}</text>
        <text x={pl} y={H - 6} fontSize="10.5" fill="var(--muted)">{fmtDT(rows[0].recorded_at)}</text>
        <text x={W - pr} y={H - 6} fontSize="10.5" fill="var(--muted)" textAnchor="end">{fmtDT(rows[rows.length - 1].recorded_at)}</text>
      </svg>
    );
  }
  const last = rows && rows.length ? rows[rows.length - 1] : null;
  const first = rows && rows.length ? rows[0] : null;
  const diff = last && first ? last.amount - first.amount : 0;

  return createPortal(
    <div className="modal-overlay" role="dialog" aria-modal="true" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <h3>{account.nickname}</h3>
            <div className="muted">{tr("DiamondsHistory.measurement_history")} {account.game}{account.server ? ` · ${account.server}` : ''}</div>
          </div>
          <button type="button" className="ghost icon-btn" onClick={onClose} aria-label={tr("DiamondsHistory.close")}>×</button>
        </div>
        {error && <div className="error">{error}</div>}
        {!rows && !error && <div className="muted">{tr("DiamondsHistory.loading")}</div>}
        {rows && rows.length === 0 && (
          <div className="muted">{tr("DiamondsHistory.no_measurements_yet_the_history")}</div>
        )}
        {chart}
        {last && (
          <div className="dh-stats">
            <div><span className="muted">{tr("DiamondsHistory.now")}</span><b>{num(last.amount)}</b></div>
            <div><span className="muted">{tr("DiamondsHistory.measurements")}</span><b>{rows.length}</b></div>
            <div><span className="muted">{tr("DiamondsHistory.since_the_first_measurement")}</span><b className={diff >= 0 ? 'up' : 'down'}>{diff >= 0 ? '+' : ''}{num(diff)}</b></div>
          </div>
        )}
        {rows && rows.length > 1 && (
          <div className="dh-list">
            {[...rows].reverse().slice(0, 12).map((r, i, arr) => {
              const prev = arr[i + 1];
              const d = prev ? r.amount - prev.amount : null;
              return (
                <div key={r.recorded_at + i} className="dh-row">
                  <span className="muted">{fmtDT(r.recorded_at)}</span>
                  <b>{num(r.amount)}</b>
                  <span className={d == null ? 'muted' : d >= 0 ? 'up' : 'down'}>{d == null ? '' : `${d >= 0 ? '+' : ''}${num(d)}`}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>,
    document.body
  );
}
