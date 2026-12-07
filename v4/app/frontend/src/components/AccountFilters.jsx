import React from 'react';

const DAY = 24 * 3600 * 1000;

export const EMPTY_FILTERS = { q: '', server: '', mode: 'all' };

// Фильтры списка аккаунтов (на стороне браузера, данные не меняются)
export function applyFilters(accounts, f) {
  const t = f.q.trim().toLowerCase();
  return accounts.filter((a) => {
    if (f.server && (a.server || '') !== f.server) return false;
    if (t && ![a.nickname, a.server, a.login, a.notes].some((v) => (v || '').toLowerCase().includes(t))) return false;
    const total = a.currencies.reduce((s, c) => s + Number(c.amount || 0), 0);
    if (f.mode === 'filled' && !(total > 0)) return false;
    if (f.mode === 'empty' && total > 0) return false;
    if (f.mode === 'stale') {
      const last = a.currencies[0]?.updated_at ? new Date(a.currencies[0].updated_at).getTime() : 0;
      if (Date.now() - last < DAY) return false;
    }
    return true;
  });
}

const MODES = [
  ['all', 'Все'],
  ['filled', 'С суммой'],
  ['empty', 'Пустые'],
  ['stale', 'Не обновлялись > суток'],
];

export default function AccountFilters({ accounts, value, onChange, shown, others = [], hrefFor }) {
  const servers = [...new Set(accounts.map((a) => a.server || '').filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ru'));
  const active = value.q || value.server || value.mode !== 'all';
  const set = (patch) => onChange({ ...value, ...patch });
  return (
    <div className="card acc-filters">
      <div className="acc-filters-row">
        <input
          type="search"
          placeholder="Поиск по всем играм: ник, сервер, логин"
          value={value.q}
          onChange={(e) => set({ q: e.target.value })}
        />
        {servers.length > 1 && (
          <select value={value.server} onChange={(e) => set({ server: e.target.value })} aria-label="Сервер">
            <option value="">Все серверы</option>
            {servers.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        )}
      </div>
      <div className="chips">
        {MODES.map(([k, label]) => (
          <button key={k} type="button" className={`chip ${value.mode === k ? 'on' : ''}`} onClick={() => set({ mode: k })}>
            {label}
          </button>
        ))}
        {active && (
          <button type="button" className="chip" onClick={() => onChange(EMPTY_FILTERS)}>Сбросить</button>
        )}
        <span className="muted acc-filters-count">Показано {shown} из {accounts.length}</span>
      </div>
      {others.length > 0 && (
        <div className="acc-others">
          <div className="muted">Найдено в других играх: {others.length}</div>
          <div className="acc-others-list">
            {others.slice(0, 12).map((a) => (
              <a
                key={a.id}
                className="chip"
                href={hrefFor ? hrefFor(a.game) : '#'}
                onClick={() => {
                  try { sessionStorage.setItem('gt_search_q', value.q); } catch { /* ignore */ }
                }}
              >
                <b>{a.nickname}</b> · {a.game}{a.server ? ` · ${a.server}` : ''}
              </a>
            ))}
            {others.length > 12 && <span className="muted">и ещё {others.length - 12}</span>}
          </div>
        </div>
      )}
    </div>
  );
}
