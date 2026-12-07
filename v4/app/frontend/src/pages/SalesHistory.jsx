import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import DatePicker from '../components/DatePicker.jsx';
import { fmt2, fmtAmount, fmtMoney, fmtDate, fmtDateTime, fmtSize, fmtTime, fmtRate } from '../format.js';
import { unitSuffix, currencySymbol } from '../calc.js';
import { IconClip } from '../components/Icons.jsx';

import { tr } from '../i18n';
const VIEWABLE = /^image\/(png|jpeg|gif|webp|bmp)$/;
const isViewable = (f) => VIEWABLE.test(f.mime);
const round2 = (n) => Math.round(n * 100) / 100;

const ymd = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

const PERIODS = [
  { key: 'all', label: tr("SalesHistory.all_time") },
  { key: 'today', label: tr("SalesHistory.today") },
  { key: '7', label: tr("SalesHistory.7_days") },
  { key: '30', label: tr("SalesHistory.30_days") },
];

function presetRange(key) {
  const now = new Date();
  if (key === 'today') return { from: ymd(now), to: ymd(now) };
  if (key === '7' || key === '30') {
    const d = new Date(now);
    d.setDate(d.getDate() - (Number(key) - 1));
    return { from: ymd(d), to: '' };
  }
  return { from: '', to: '' };
}

const byDate = (a, b) => new Date(b.sold_at) - new Date(a.sold_at) || b.id - a.id;
const SORTS = {
  date_desc: { label: tr("SalesHistory.newest_first"), fn: byDate },
  date_asc: { label: tr("SalesHistory.oldest_first"), fn: (a, b) => -byDate(a, b) },
  uah_desc: { label: tr("SalesHistory.amount_in_uah_high_low"), fn: (a, b) => b.uah - a.uah || byDate(a, b) },
  uah_asc: { label: tr("SalesHistory.amount_in_uah_low_high"), fn: (a, b) => a.uah - b.uah || byDate(a, b) },
  game: { label: tr("SalesHistory.by_game"), fn: (a, b) => a.game.localeCompare(b.game, 'ru') || byDate(a, b) },
};

async function downloadFile(saleId, f) {
  try {
    const blob = await api.saleFile(saleId, f.id);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = f.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) {
    alert(err.message);
  }
}

// Viewing the sale screenshots: a preview grid, a click opens a large view with arrows
function FilesViewer({ sale, onClose }) {
  const images = useMemo(() => sale.files.filter(isViewable), [sale]);
  const others = useMemo(() => sale.files.filter((f) => !isViewable(f)), [sale]);
  const [urls, setUrls] = useState({});
  const [failed, setFailed] = useState(false);
  const [active, setActive] = useState(null);
  const activeRef = useRef(null);
  const closeRef = useRef(onClose);
  activeRef.current = active;
  closeRef.current = onClose;

  useEffect(() => {
    let alive = true;
    const created = [];
    (async () => {
      for (const f of images) {
        try {
          const blob = await api.saleFile(sale.id, f.id);
          if (!alive) return;
          const url = URL.createObjectURL(blob);
          created.push(url);
          setUrls((u) => ({ ...u, [f.id]: url }));
        } catch {
          if (alive) setFailed(true);
        }
      }
    })();
    return () => {
      alive = false;
      created.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [sale.id, images]);

  useEffect(() => {
    const onKey = (e) => {
      const a = activeRef.current;
      if (e.key === 'Escape') {
        if (a !== null) setActive(null);
        else closeRef.current();
      } else if (a !== null && e.key === 'ArrowRight') {
        setActive((i) => (i + 1) % images.length);
      } else if (a !== null && e.key === 'ArrowLeft') {
        setActive((i) => (i - 1 + images.length) % images.length);
      }
    };
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prev;
    };
  }, [images.length]);

  const cur = active !== null ? images[active] : null;
  const step = (d) => (e) => {
    e.stopPropagation();
    setActive((i) => (i + d + images.length) % images.length);
  };

  return createPortal(
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal viewer" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <h3>
              {sale.nickname} · {sale.game}
            </h3>
            <div className="muted">
              {fmtDateTime(sale.sold_at)}
              {sale.server ? ` · ${sale.server}` : ''} · {fmt2(sale.amount)} {sale.currency}
            </div>
            {sale.note && <div className="viewer-note">{sale.note}</div>}
          </div>
          <button type="button" className="ghost icon-btn" onClick={onClose} aria-label={tr("SalesHistory.close")}>
            ×
          </button>
        </div>

        {images.length > 0 && (
          <div className="viewer-grid">
            {images.map((f, i) => (
              <button
                key={f.id}
                type="button"
                className="viewer-item"
                title={`${f.name} · ${fmtSize(f.size)}`}
                onClick={() => urls[f.id] && setActive(i)}
              >
                {urls[f.id] ? <img src={urls[f.id]} alt={f.name} /> : <span className="viewer-loading">…</span>}
              </button>
            ))}
          </div>
        )}
        {failed && <div className="error">{tr("SalesHistory.some_images_could_not_be")}</div>}

        {others.length > 0 && (
          <div className="file-list">
            {others.map((f) => (
              <button key={f.id} type="button" className="file-chip" onClick={() => downloadFile(sale.id, f)}>
                ⬇ {f.name} <span className="muted">{fmtSize(f.size)}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {cur && urls[cur.id] && (
        <div
          className="lightbox"
          onClick={(e) => {
            e.stopPropagation();
            setActive(null);
          }}
        >
          <button type="button" className="ghost icon-btn lb-close" onClick={() => setActive(null)} aria-label={tr("SalesHistory.close")}>
            ×
          </button>
          {images.length > 1 && (
            <button type="button" className="lb-nav prev" onClick={step(-1)} aria-label={tr("SalesHistory.previous")}>
              ‹
            </button>
          )}
          <img src={urls[cur.id]} alt={cur.name} onClick={(e) => e.stopPropagation()} />
          {images.length > 1 && (
            <button type="button" className="lb-nav next" onClick={step(1)} aria-label={tr("SalesHistory.next")}>
              ›
            </button>
          )}
          <div className="lb-bar" onClick={(e) => e.stopPropagation()}>
            <span>
              {cur.name} · {active + 1}/{images.length}
            </span>
            <button type="button" onClick={() => downloadFile(sale.id, cur)}>
              {tr("SalesHistory.download")}
            </button>
          </div>
        </div>
      )}
    </div>,
    document.body
  );
}

export default function SalesHistory() {
  const [sales, setSales] = useState(null);
  const [error, setError] = useState('');
  const [game, setGame] = useState('');
  const [q, setQ] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [shots, setShots] = useState('');
  const [sort, setSort] = useState('date_desc');
  const [viewer, setViewer] = useState(null);
  const closeViewer = useCallback(() => setViewer(null), []);

  const load = useCallback(async () => {
    try {
      setSales(await api.sales());
      setError('');
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const games = useMemo(
    () => [...new Set((sales || []).map((s) => s.game))].sort((a, b) => a.localeCompare(b, 'ru')),
    [sales]
  );

  const list = useMemo(() => {
    let r = sales || [];
    if (game) r = r.filter((s) => s.game === game);
    const t = q.trim().toLowerCase();
    if (t) {
      r = r.filter((s) =>
        [s.nickname, s.server, s.login, s.currency, s.note].some((v) => (v || '').toLowerCase().includes(t))
      );
    }
    if (from) r = r.filter((s) => new Date(s.sold_at) >= new Date(`${from}T00:00:00`));
    if (to) r = r.filter((s) => new Date(s.sold_at) <= new Date(`${to}T23:59:59.999`));
    if (shots === 'with') r = r.filter((s) => s.files.length > 0);
    if (shots === 'without') r = r.filter((s) => s.files.length === 0);
    return [...r].sort(SORTS[sort].fn);
  }, [sales, game, q, from, to, shots, sort]);

  const totalUah = list.reduce((s, x) => s + x.uah, 0);
  const totalUsd = round2(list.reduce((s, x) => s + x.usd, 0));
  const anyUsd = list.some((x) => x.usd_rate > 0);
  const filtered = Boolean(game || q.trim() || from || to || shots);

  const reset = () => {
    setGame('');
    setQ('');
    setFrom('');
    setTo('');
    setShots('');
    setSort('date_desc');
  };

  // Undoing a sale is available for a day while the account exists: the amount returns to "Gross"
  const canUndo = (s) => s.account_id && Date.now() - new Date(s.sold_at).getTime() < 24 * 3600 * 1000;
  const undo = async (s) => {
    const msg = tr("SalesHistory.undo_the_sale_and_return", { p0: fmtAmount(s.amount, s.rate_unit), currency: s.currency, nickname: s.nickname });
    if (!confirm(msg)) return;
    try {
      await api.undoSale(s.id);
      await load();
    } catch (err) {
      alert(err.message);
    }
  };

  const remove = async (s) => {
    const msg = tr("SalesHistory.delete_the_sale_record_together", { nickname: s.nickname, game: s.game });
    if (!confirm(msg)) return;
    try {
      await api.deleteSale(s.id);
      await load();
    } catch (err) {
      alert(err.message);
    }
  };

  if (error) {
    return (
      <div className="card error-card">
        <strong>{tr("SalesHistory.could_not_load_the_history")} {error}</strong>
        <button onClick={load}>{tr("SalesHistory.retry")}</button>
      </div>
    );
  }
  if (!sales) return <div className="empty">{tr("SalesHistory.loading")}</div>;

  return (
    <>
      <div className="card filters">
        <div className="filter-grid">
          <label className="field">
            {tr("SalesHistory.game")}
            <select value={game} onChange={(e) => setGame(e.target.value)}>
              <option value="">{tr("SalesHistory.all_games")}</option>
              {games.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {tr("SalesHistory.search")}
            <input
              placeholder={tr("SalesHistory.account_server_login_comment")}
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </label>
          <label className="field">
            {tr("SalesHistory.from_date")}
            <DatePicker value={from} onChange={setFrom} max={to || undefined} />
          </label>
          <label className="field">
            {tr("SalesHistory.to_date")}
            <DatePicker value={to} onChange={setTo} min={from || undefined} />
          </label>
          <label className="field">
            {tr("SalesHistory.screenshots")}
            <select value={shots} onChange={(e) => setShots(e.target.value)}>
              <option value="">{tr("SalesHistory.all")}</option>
              <option value="with">{tr("SalesHistory.with_screenshots")}</option>
              <option value="without">{tr("SalesHistory.without_screenshots")}</option>
            </select>
          </label>
          <label className="field">
            {tr("SalesHistory.sorting")}
            <select value={sort} onChange={(e) => setSort(e.target.value)}>
              {Object.entries(SORTS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="chips">
          {PERIODS.map((p) => {
            const r = presetRange(p.key);
            return (
              <button
                key={p.key}
                type="button"
                className={`chip ${from === r.from && to === r.to ? 'on' : ''}`}
                onClick={() => {
                  setFrom(r.from);
                  setTo(r.to);
                }}
              >
                {p.label}
              </button>
            );
          })}
          {filtered && (
            <button type="button" className="chip" onClick={reset}>
              {tr("SalesHistory.reset_filters")}
            </button>
          )}
        </div>
      </div>

      <div className="hist-stats">
        <div className="stat">
          <div className="muted">{tr("SalesHistory.sales")}</div>
          <div className="stat-value">{list.length}</div>
        </div>
        <div className="stat">
          <div className="muted">{tr("SalesHistory.total_uah")}</div>
          <div className="stat-value">{fmt2(totalUah)}</div>
        </div>
        <div className="stat">
          <div className="muted">{tr("SalesHistory.total")}</div>
          <div className="stat-value">{anyUsd ? fmt2(totalUsd) : '—'}</div>
        </div>
      </div>

      {sales.length === 0 ? (
        <div className="card empty">
          {tr("SalesHistory.there_are_no_sales_yet")}
        </div>
      ) : list.length === 0 ? (
        <div className="card empty">{tr("SalesHistory.nothing_found_for_the_selected")}</div>
      ) : (
        <div className="card">
          <div className="table-wrap">
            <table className="history-table stack">
              <colgroup>
                {[9, 7, 6, 16, 7, 8, 8, 9, 7, 7, 6, 6, 4].map((w, i) => (
                  <col key={i} style={{ width: `${w}%` }} />
                ))}
              </colgroup>
              <thead>
                <tr>
                  <th>{tr("SalesHistory.date")}</th>
                  <th>{tr("SalesHistory.game")}</th>
                  <th>{tr("SalesHistory.server")}</th>
                  <th>{tr("SalesHistory.account")}</th>
                  <th>{tr("SalesHistory.currency")}</th>
                  <th title={tr("SalesHistory.how_much_was_in_stock")}>{tr("SalesHistory.sold")}</th>
                  <th title={tr("SalesHistory.after_the_auction_fee")}>{tr("SalesHistory.net")}</th>
                  <th title={tr("SalesHistory.the_rate_at_the_time")}>{tr("SalesHistory.rate")}</th>
                  <th>{tr("SalesHistory.rub")}</th>
                  <th>{tr("SalesHistory.uah")}</th>
                  <th>$</th>
                  <th>{tr("SalesHistory.shots")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {list.map((s) => (
                  <tr key={s.id}>
                    <td data-label={tr("SalesHistory.date")} className="c-date" title={fmtDateTime(s.sold_at)}>
                      <div className="dt-date">{fmtDate(s.sold_at)}</div>
                      <div className="dt-time muted">{fmtTime(s.sold_at)}</div>
                    </td>
                    <td data-label={tr("SalesHistory.game")}>{s.game}</td>
                    <td data-label={tr("SalesHistory.server")}>{s.server || '—'}</td>
                    <td className="c-nick">
                      <strong>{s.nickname}</strong>
                      {s.note && (
                        <div className="muted small note-line" title={s.note}>
                          {s.note}
                        </div>
                      )}
                    </td>
                    <td data-label={tr("SalesHistory.currency")}>{s.currency}</td>
                    <td data-label={tr("SalesHistory.sold")} className="num">{fmtAmount(s.amount, s.rate_unit)}</td>
                    <td data-label={tr("SalesHistory.net")} className="num">{fmtAmount(s.net, s.rate_unit)}</td>
                    <td data-label={tr("SalesHistory.rate")} className="num">
                      {s.rate ? (
                        <>
                          {fmtRate(s.rate)}
                          <span className="muted unit-suffix">{currencySymbol(s.rate_currency)}{unitSuffix(s.rate_unit)}</span>
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td data-label={tr("SalesHistory.rub")} className="num c-hmoney">{fmtMoney(s.rub, s.rate_unit)}</td>
                    <td data-label={tr("SalesHistory.uah")} className="num uah c-hmoney">{fmtMoney(s.uah, s.rate_unit)}</td>
                    <td data-label="$" className="num c-hmoney">{s.usd_rate > 0 ? fmt2(s.usd) : '—'}</td>
                    <td data-label={tr("SalesHistory.shots")} className="c-shots">
                      {s.files.length > 0 ? (
                        <button type="button" className="shots-btn" onClick={() => setViewer(s)}>
                          <IconClip /> {s.files.length}
                        </button>
                      ) : (
                        <span className="muted">—</span>
                      )}
                      {canUndo(s) && (
                        <button type="button" className="ghost undo-btn" title={tr("SalesHistory.undo_the_sale_return_the")} onClick={() => undo(s)}>
                          {tr("SalesHistory.undo")}
                        </button>
                      )}
                    </td>
                    <td className="c-actions">
                      <button type="button" className="ghost" title={tr("SalesHistory.delete_the_record")} onClick={() => remove(s)}>
                        ×
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {viewer && <FilesViewer sale={viewer} onClose={closeViewer} />}
    </>
  );
}
