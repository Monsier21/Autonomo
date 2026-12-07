import React, { useEffect, useMemo, useState, useCallback } from 'react';
import { api } from '../api.js';
import DatePicker from '../components/DatePicker.jsx';
import { fmtAmount, fmtDateTime } from '../format.js';
import { currencySymbol, unitSuffix } from '../calc.js';

import { tr, locale } from '../i18n';
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const MONTHS = [tr("Reports.january"), tr("Reports.february"), tr("Reports.march"), tr("Reports.april"), tr("Reports.may"), tr("Reports.june"), tr("Reports.july"), tr("Reports.august"), tr("Reports.september"), tr("Reports.october"), tr("Reports.november"), tr("Reports.december")];
const round2 = (n) => Math.round(n * 100) / 100;
const f0 = (n) => Number(n).toLocaleString(locale(), { maximumFractionDigits: 0 });
const f2 = (n) => Number(n).toLocaleString(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const GROUPS = [
  ['game', tr("Reports.by_games")],
  ['account', tr("Reports.by_accounts")],
  ['day', tr("Reports.by_days")],
  ['month', tr("Reports.by_months")],
];

// CSV for Excel: separator ";", numbers with a comma, BOM for Cyrillic
function downloadCsv(name, headers, rows) {
  const cell = (v) => {
    const s = typeof v === 'number' ? String(v).replace('.', ',') : String(v ?? '');
    return /[;"\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const text = '﻿' + [headers, ...rows].map((r) => r.map(cell).join(';')).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

export default function Reports() {
  const now = new Date();
  const [sales, setSales] = useState(null);
  const [error, setError] = useState('');
  const [from, setFrom] = useState(ymd(new Date(now.getFullYear(), now.getMonth(), 1)));
  const [to, setTo] = useState('');
  const [game, setGame] = useState('');
  const [group, setGroup] = useState('game');

  const load = useCallback(async () => {
    try {
      setSales(await api.sales());
      setError('');
    } catch (e) {
      setError(e.message);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const games = useMemo(() => [...new Set((sales || []).map((s) => s.game))].sort((a, b) => a.localeCompare(b, 'ru')), [sales]);

  const list = useMemo(() => {
    let r = sales || [];
    if (game) r = r.filter((s) => s.game === game);
    if (from) r = r.filter((s) => new Date(s.sold_at) >= new Date(`${from}T00:00:00`));
    if (to) r = r.filter((s) => new Date(s.sold_at) <= new Date(`${to}T23:59:59.999`));
    return r;
  }, [sales, game, from, to]);

  const rows = useMemo(() => {
    const map = new Map();
    for (const s of list) {
      const d = new Date(s.sold_at);
      let key;
      let label;
      if (group === 'game') key = label = s.game;
      else if (group === 'account') {
        key = `${s.game}|${s.server || ''}|${s.nickname}`;
        label = `${s.nickname} · ${s.game}${s.server ? ` · ${s.server}` : ''}`;
      } else if (group === 'day') {
        key = ymd(d);
        label = d.toLocaleDateString(locale());
      } else {
        key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
        label = `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
      }
      const g = map.get(key) || { key, label, count: 0, rub: 0, uah: 0, usd: 0 };
      g.count += 1;
      g.rub += s.rub;
      g.uah += s.uah;
      g.usd += s.usd;
      map.set(key, g);
    }
    const arr = [...map.values()];
    if (group === 'day' || group === 'month') arr.sort((a, b) => (a.key < b.key ? 1 : -1));
    else arr.sort((a, b) => b.uah - a.uah);
    return arr;
  }, [list, group]);

  const tot = rows.reduce((t, r) => ({ count: t.count + r.count, rub: t.rub + r.rub, uah: t.uah + r.uah, usd: t.usd + r.usd }), { count: 0, rub: 0, uah: 0, usd: 0 });

  const preset = (kind) => {
    const d = new Date();
    if (kind === 'today') { setFrom(ymd(d)); setTo(ymd(d)); }
    else if (kind === '7') { const x = new Date(); x.setDate(x.getDate() - 6); setFrom(ymd(x)); setTo(''); }
    else if (kind === '30') { const x = new Date(); x.setDate(x.getDate() - 29); setFrom(ymd(x)); setTo(''); }
    else if (kind === 'month') { setFrom(ymd(new Date(d.getFullYear(), d.getMonth(), 1))); setTo(''); }
    else { setFrom(''); setTo(''); }
  };

  const exportSummary = () =>
    downloadCsv(`otchet-${group}.csv`, [tr("Reports.group"), tr("Reports.sales"), tr("Reports.uah"), '$'],
      [...rows.map((r) => [r.label, r.count, round2(r.uah), round2(r.usd)]), [tr("Reports.total"), tot.count, round2(tot.uah), round2(tot.usd)]]);
  const exportSales = () =>
    downloadCsv('prodazhi.csv',
      [tr("Reports.date"), tr("Reports.game"), tr("Reports.server"), tr("Reports.account"), tr("Reports.currency"), tr("Reports.sold"), tr("Reports.net"), tr("Reports.rate"), tr("Reports.rate_currency"), tr("Reports.rate_unit"), tr("Reports.uah"), '$', tr("Reports.note")],
      [...list].sort((a, b) => new Date(a.sold_at) - new Date(b.sold_at)).map((s) => [
        fmtDateTime(s.sold_at), s.game, s.server || '', s.nickname, s.currency, Number(fmtAmount(s.amount, s.rate_unit).replace(',', '.')) || 0,
        Number(fmtAmount(s.net, s.rate_unit).replace(',', '.')) || 0, s.rate, currencySymbol(s.rate_currency), unitSuffix(s.rate_unit) || tr("Reports.1_pc"),
        s.uah, s.usd, s.note || '']));

  if (error) return <div className="card error-card"><strong>{tr("Reports.could_not_load")} {error}</strong><button onClick={load}>{tr("Reports.retry")}</button></div>;
  if (!sales) return <div className="empty">{tr("Reports.loading")}</div>;

  return (
    <>
      <div className="card filters">
        <div className="filter-grid">
          <label className="field">{tr("Reports.from_date")}<DatePicker value={from} onChange={setFrom} max={to || undefined} /></label>
          <label className="field">{tr("Reports.to_date")}<DatePicker value={to} onChange={setTo} min={from || undefined} /></label>
          <label className="field">{tr("Reports.game")}
            <select value={game} onChange={(e) => setGame(e.target.value)}>
              <option value="">{tr("Reports.all_games")}</option>
              {games.map((g) => <option key={g} value={g}>{g}</option>)}
            </select>
          </label>
        </div>
        <div className="chips">
          <button type="button" className="chip" onClick={() => preset('today')}>{tr("Reports.today")}</button>
          <button type="button" className="chip" onClick={() => preset('7')}>{tr("Reports.7_days")}</button>
          <button type="button" className="chip" onClick={() => preset('30')}>{tr("Reports.30_days")}</button>
          <button type="button" className="chip" onClick={() => preset('month')}>{tr("Reports.this_month")}</button>
          <button type="button" className="chip" onClick={() => preset('all')}>{tr("Reports.all_time")}</button>
        </div>
      </div>

      <div className="hist-stats">
        <div className="stat"><div className="muted">{tr("Reports.sales")}</div><div className="stat-value">{tot.count}</div></div>
        <div className="stat"><div className="muted">{tr("Reports.total_uah")}</div><div className="stat-value">{f2(tot.uah)}</div></div>
        <div className="stat"><div className="muted">{tr("Reports.total_2")}</div><div className="stat-value">{f2(tot.usd)}</div></div>
      </div>

      <div className="card">
        <div className="report-bar">
          <div className="seg">
            {GROUPS.map(([k, label]) => (
              <button key={k} type="button" className={group === k ? 'on' : ''} onClick={() => setGroup(k)}>{label}</button>
            ))}
          </div>
          <div className="report-export">
            <button type="button" className="ghost" onClick={exportSummary} disabled={!rows.length}>{tr("Reports.table_as_csv")}</button>
            <button type="button" className="ghost" onClick={exportSales} disabled={!list.length}>{tr("Reports.all_sales_as_csv")}</button>
          </div>
        </div>
        {rows.length === 0 ? (
          <div className="empty">{tr("Reports.no_sales_in_the_selected")}</div>
        ) : (
          <div className="table-wrap">
            <table className="report-table">
              <thead>
                <tr><th>{tr("Reports.group")}</th><th>{tr("Reports.sales")}</th><th>{tr("Reports.uah")}</th><th>$</th></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key}>
                    <td className="report-label">{r.label}</td>
                    <td className="num">{r.count}</td>
                    <td className="num uah">{f0(r.uah)}</td>
                    <td className="num">{f2(r.usd)}</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>{tr("Reports.total")}</td><td className="num">{tot.count}</td><td className="num uah">{f0(tot.uah)}</td><td className="num">{f2(tot.usd)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
