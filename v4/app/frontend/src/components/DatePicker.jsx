import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import { tr } from '../i18n';
const MONTHS = [tr("DatePicker.january"), tr("DatePicker.february"), tr("DatePicker.march"), tr("DatePicker.april"), tr("DatePicker.may"), tr("DatePicker.june"), tr("DatePicker.july"), tr("DatePicker.august"), tr("DatePicker.september"), tr("DatePicker.october"), tr("DatePicker.november"), tr("DatePicker.december")];
const DOW = [tr("DatePicker.mon"), tr("DatePicker.tue"), tr("DatePicker.wed"), tr("DatePicker.thu"), tr("DatePicker.fri"), tr("DatePicker.sat"), tr("DatePicker.sun")];

const pad = (n) => String(n).padStart(2, '0');
const toKey = (y, m, d) => `${y}-${pad(m + 1)}-${pad(d)}`;
const parse = (v) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v || '');
  return m ? { y: +m[1], m: +m[2] - 1, d: +m[3] } : null;
};
const show = (v) => {
  const p = parse(v);
  return p ? `${pad(p.d)}.${pad(p.m + 1)}.${p.y}` : '';
};

// Dropdown calendar. value/onChange in YYYY-MM-DD format, like <input type="date">.
export default function DatePicker({ value, onChange, placeholder = tr("DatePicker.dd_mm_yyyy"), min, max }) {
  const [open, setOpen] = useState(false);
  const sel = parse(value);
  const now = new Date();
  const today = { y: now.getFullYear(), m: now.getMonth(), d: now.getDate() };
  const [view, setView] = useState(() => ({ y: (sel || today).y, m: (sel || today).m }));
  const btnRef = useRef(null);
  const popRef = useRef(null);
  const [pos, setPos] = useState(null);

  const openIt = () => {
    const p = parse(value) || today;
    setView({ y: p.y, m: p.m });
    setOpen(true);
  };

  // Position under the field (on a narrow screen the calendar is a bottom panel, no position needed)
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const r = btnRef.current?.getBoundingClientRect();
      if (!r) return;
      const w = 300;
      const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
      const below = window.innerHeight - r.bottom;
      const top = below >= 350 || r.top < 350 ? r.bottom + 6 : Math.max(8, r.top - 346);
      setPos({ left, top });
    };
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === 'Escape' && setOpen(false);
    const onDown = (e) => {
      if (popRef.current?.contains(e.target) || btnRef.current?.contains(e.target)) return;
      setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('touchstart', onDown, { passive: true });
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('touchstart', onDown);
    };
  }, [open]);

  const shiftMonth = (delta) =>
    setView((v) => {
      const t = v.y * 12 + v.m + delta;
      return { y: Math.floor(t / 12), m: ((t % 12) + 12) % 12 };
    });

  const pick = (key) => {
    onChange(key);
    setOpen(false);
  };

  // Grid: weeks from Monday, 6 rows - the height does not jump when the month changes
  const first = new Date(view.y, view.m, 1);
  const lead = (first.getDay() + 6) % 7;
  const cells = [];
  for (let i = 0; i < 42; i++) {
    const dt = new Date(view.y, view.m, 1 - lead + i);
    cells.push({ y: dt.getFullYear(), m: dt.getMonth(), d: dt.getDate(), other: dt.getMonth() !== view.m });
  }
  const disabled = (k) => (min && k < min) || (max && k > max);

  const pop = (
    <>
      <div className="dp-backdrop" onClick={() => setOpen(false)} />
      <div
        ref={popRef}
        className="dp-pop"
        role="dialog"
        aria-label={tr("DatePicker.date_picker")}
        style={pos ? { left: pos.left, top: pos.top } : undefined}
      >
        <div className="dp-head">
          <button type="button" className="dp-nav" onClick={() => shiftMonth(-12)} aria-label={tr("DatePicker.a_year_back")}>«</button>
          <button type="button" className="dp-nav" onClick={() => shiftMonth(-1)} aria-label={tr("DatePicker.a_month_back")}>‹</button>
          <div className="dp-title">{MONTHS[view.m]} {view.y}</div>
          <button type="button" className="dp-nav" onClick={() => shiftMonth(1)} aria-label={tr("DatePicker.a_month_forward")}>›</button>
          <button type="button" className="dp-nav" onClick={() => shiftMonth(12)} aria-label={tr("DatePicker.a_year_forward")}>»</button>
        </div>
        <div className="dp-grid dp-dow">{DOW.map((d) => <span key={d}>{d}</span>)}</div>
        <div className="dp-grid">
          {cells.map((c) => {
            const k = toKey(c.y, c.m, c.d);
            const cls = ['dp-day', c.other ? 'other' : '', k === value ? 'sel' : '', k === toKey(today.y, today.m, today.d) ? 'today' : ''].join(' ');
            return (
              <button key={k} type="button" className={cls} disabled={disabled(k)} onClick={() => pick(k)}>{c.d}</button>
            );
          })}
        </div>
        <div className="dp-foot">
          <button type="button" className="dp-link" onClick={() => pick(toKey(today.y, today.m, today.d))}>{tr("DatePicker.today")}</button>
          <button type="button" className="dp-link" onClick={() => pick('')}>{tr("DatePicker.clear")}</button>
        </div>
      </div>
    </>
  );

  return (
    <>
      <button ref={btnRef} type="button" className={`dp-field ${open ? 'open' : ''}`} onClick={() => (open ? setOpen(false) : openIt())}>
        <span className={value ? '' : 'dp-ph'}>{value ? show(value) : placeholder}</span>
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="3.5" y="5" width="17" height="15.5" rx="2.5" /><path d="M3.5 10h17M8 3v4M16 3v4" />
        </svg>
      </button>
      {open && createPortal(pop, document.body)}
    </>
  );
}
