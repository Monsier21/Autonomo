import React, { useEffect, useRef, useState, useCallback } from 'react';
import { api, getToken, setToken, clearToken } from './api.js';
import { calc, totals, feeFor, rateFor, unitFor, unitSuffix, currencySums, RATE_UNITS, RATE_CURRENCIES, currencyFor, currencySymbol, hasServerRate, serverGroups } from './calc.js';

import { fmt2, fmt0, fmtRate, fmtUsd, fmtAmount, fmtMoney } from './format.js';
import SoldModal from './components/SoldModal.jsx';
import RateCandles from './components/RateCandles.jsx';
import CopyColumnButton from './components/CopyColumnButton.jsx';
import { IconHistory, IconMegaphone, IconSave, IconCheck, IconChart } from './components/Icons.jsx';
import UndoSnackbar from './components/UndoSnackbar.jsx';
import AccountFilters, { applyFilters, EMPTY_FILTERS } from './components/AccountFilters.jsx';
import EarningsChart from './components/EarningsChart.jsx';
import DiamondsHistory from './components/DiamondsHistory.jsx';
import DataBackup from './components/DataBackup.jsx';
import Reports from './pages/Reports.jsx';
import GameTabs from './components/GameTabs.jsx';
import SalesHistory from './pages/SalesHistory.jsx';
import Announcements from './pages/Announcements.jsx';
import AgentPage from './pages/AgentPage.jsx';

import { tr, getLang, setLang, locale } from './i18n';
// ---------- Simple navigation via #hash ----------
const gamePath = (g) => `#/game/${encodeURIComponent(g)}`;
// Switching between tabs without reloading the page: on iPhone (an app from the "Home" screen) links #...
// sometimes reloaded the whole app - hence the black flash and the "jump" of an empty interface.
// So we change the address via history.pushState and report it ourselves.
const NAV_EVENT = 'gt-nav';
const go = (hash) => {
  if (window.location.hash === hash || (hash === '#/' && !window.location.hash)) return;
  window.history.pushState(null, '', hash);
  window.dispatchEvent(new Event(NAV_EVENT));
};

function useHash() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    // intercept all links like href="#/..." and switch the tab without browser navigation
    const onClick = (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest && e.target.closest('a[href^="#/"]');
      if (!a) return;
      e.preventDefault();
      go(a.getAttribute('href'));
    };
    window.addEventListener('hashchange', onChange);
    window.addEventListener('popstate', onChange);
    window.addEventListener(NAV_EVENT, onChange);
    document.addEventListener('click', onClick);
    return () => {
      window.removeEventListener('hashchange', onChange);
      window.removeEventListener('popstate', onChange);
      window.removeEventListener(NAV_EVENT, onChange);
      document.removeEventListener('click', onClick);
    };
  }, []);
  return hash;
}

// Last loaded cabinet data: when the app opens, draw it right away and pull the fresh data in the background.
// This way there is no empty screen and no "jump" of the game tabs while loading.
const CACHE_KEY = 'gt_cache_v1';
const readCache = () => {
  try {
    return JSON.parse(localStorage.getItem(CACHE_KEY) || 'null');
  } catch {
    return null;
  }
};
const writeCache = (data) => {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify(data));
  } catch {
    /* storage is full - just no cache */
  }
};

function parseHash(hash) {
  const m = hash.match(/^#\/game\/(.+)$/);
  if (m) return { page: 'game', game: decodeURIComponent(m[1]) };
  if (hash === '#/new') return { page: 'new' };
  if (hash === '#/history') return { page: 'history' };
  if (hash === '#/reports') return { page: 'reports' };
  if (hash === '#/announcements') return { page: 'announcements' };
  if (hash === '#/pc') return { page: 'pc' };
  return { page: 'overview' };
}

// ---------- Login ----------
function AuthForm({ onAuth }) {
  const [mode, setMode] = useState('login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    try {
      const fn = mode === 'login' ? api.login : api.register;
      const { token, user } = await fn(username, password);
      setToken(token);
      onAuth(user);
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="auth-wrap">
      <form className="card auth" onSubmit={submit}>
        <button className="ghost lang-btn auth-lang" title="Language: RU / EN" aria-label="Language" onClick={() => setLang(getLang() === 'ru' ? 'en' : 'ru')}>{getLang() === 'ru' ? 'RU' : 'EN'}</button>
        <h1>Autonomo</h1>
        <p className="muted">{mode === 'login' ? tr("App.sign_in_to_your_cabinet") : tr("App.creating_a_cabinet")}</p>
        <input placeholder={tr("App.login")} value={username} onChange={(e) => setUsername(e.target.value)} required />
        <input
          type="password"
          placeholder={tr("App.password_at_least_8_characters")}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        {error && <div className="error">{error}</div>}
        <button type="submit">{mode === 'login' ? tr("App.sign_in") : tr("App.register")}</button>
        <button type="button" className="link" onClick={() => setMode(mode === 'login' ? 'register' : 'login')}>
          {mode === 'login' ? tr("App.no_account_register") : tr("App.already_have_a_cabinet_sign")}
        </button>
      </form>
    </div>
  );
}

// ---------- Common settings: currency rates and the default fee ----------
function GlobalSettings({ settings, onSaved }) {
  const [fee, setFee] = useState(String(settings.fee_percent));
  const [rate, setRate] = useState(String(settings.rub_to_uah));
  const [usd, setUsd] = useState(settings.usd_rate ? String(settings.usd_rate) : '');
  const dirty =
    Number(fee) !== Number(settings.fee_percent) ||
    Number(rate) !== Number(settings.rub_to_uah) ||
    Number(usd) !== Number(settings.usd_rate);

  const save = async () => {
    try {
      await api.saveSettings(Number(fee), Number(rate), Number(usd));
      onSaved();
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <details className="card settings-fold">
      <summary>
        <span className="sf-title">{tr("App.rates_and_fee")}</span>
        <span className="muted sf-sum">
          1 ₽ = {settings.rub_to_uah} {tr("App.uah_1")} {settings.usd_rate || '—'} {tr("App.uah")} {settings.fee_percent}%
        </span>
      </summary>
      <div className="settings">
      <label>
        {tr("App.1_rub_uah")}
        <input type="number" step="any" value={rate} onChange={(e) => setRate(e.target.value)} />
      </label>
      <label>
        {tr("App.1_uah")}
        <input type="number" step="any" value={usd} onChange={(e) => setUsd(e.target.value)} />
      </label>
      <label>
        {tr("App.default_fee")}
        <input type="number" step="any" value={fee} onChange={(e) => setFee(e.target.value)} />
      </label>
      {dirty && <button onClick={save}>{tr("App.save")}</button>}
      <span className="muted formula">
        {tr("App.the_rub_uah_and_uah")}
      </span>
      </div>
    </details>
  );
}

// FP rate with the unit label: "/1k" or "/1kk" (no label for "per 1 piece")
function RateText({ rate, unit, currency }) {
  if (!rate) return '—';
  const suffix = unitSuffix(unit);
  return (
    <>
      {fmtRate(rate)}
      <span className="muted unit-suffix">{currencySymbol(currency)}{suffix}</span>
    </>
  );
}

// ---------- Table rows ----------
// settings here already contains the fee (fee_percent) and the FP rate (rate) of exactly this game
function CurrencyRow({ account, currency, settings, lead, onRemove, removeTitle, onChange, toggle }) {
  const [gross, setGross] = useState(String(currency.amount));
  const [soldOpen, setSoldOpen] = useState(false);
  const dirty = Number(gross) !== Number(currency.amount);
  const { net, rub, uah, usd } = calc({
    gross,
    rate: settings.rate,
    rateUnit: settings.rate_unit,
    rateCurrency: settings.rate_currency,
    feePercent: settings.fee_percent,
    rubToUah: settings.rub_to_uah,
    usdRate: settings.usd_rate,
  });

  const save = async () => {
    try {
      await api.setCurrency(account.id, currency.name, gross);
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <>
    <tr>
      {lead}
      <td data-label={tr("App.currency")} className="c-cur">{currency.name}<DiamondsStamp account={account} /></td>
      <td data-label={tr("App.gross")} className="c-gross">
        <input type="number" inputMode="decimal" step="any" value={gross} onChange={(e) => setGross(e.target.value)} />
      </td>
      <td data-label={tr("App.net")} className="c-net num">{fmtAmount(net, settings.rate_unit)}</td>
      <td data-label={tr("App.rate")} className="c-rate num"><RateText rate={settings.rate} unit={settings.rate_unit} currency={settings.rate_currency} /></td>
      <td data-label={tr("App.rub")} className="c-rub num">{fmtMoney(rub, settings.rate_unit)}</td>
      <td data-label={tr("App.uah_2")} className="c-grn num uah">{fmtMoney(uah, settings.rate_unit)}</td>
      <td data-label="$" className="c-usd num">{fmtUsd(usd, settings)}</td>
      <td className="c-actions">
        <div className="actions">
          <button
            className={`icon-only btn-save ${dirty ? '' : 'invisible'}`}
            title={tr("App.save")}
            aria-label={tr("App.save")}
            disabled={!dirty}
            tabIndex={dirty ? 0 : -1}
            onClick={save}
          >
            <IconSave />
          </button>
          <button
            className="btn-sold"
            disabled={dirty || !(Number(currency.amount) > 0)}
            title={
              dirty
                ? tr("App.save_the_changes_first")
                : Number(currency.amount) > 0
                  ? tr("App.record_the_sale_and_zero")
                  : tr("App.nothing_to_sell_gross_0")
            }
            onClick={() => setSoldOpen(true)}
          >
            <IconCheck /> {tr("App.sold")}
          </button>
          {toggle}
          <button className="ghost icon-only btn-del" title={removeTitle} aria-label={removeTitle} onClick={onRemove}>×</button>
        </div>
      </td>
    </tr>
    {soldOpen && (
      <SoldModal
        account={account}
        currency={currency}
        settings={settings}
        onClose={() => setSoldOpen(false)}
        onDone={(res) => {
          setSoldOpen(false);
          window.dispatchEvent(new CustomEvent('sale-done', { detail: { id: res?.id, text: tr("App.sold_2", { nickname: account.nickname }) } }));
          onChange();
        }}
      />
    )}
    </>
  );
}

function AddCurrencyRow({ account, settings, lead, onRemove, onChange }) {
  const [name, setName] = useState('');
  const [gross, setGross] = useState('');
  const { net, rub, uah, usd } = calc({
    gross,
    rate: settings.rate,
    rateUnit: settings.rate_unit,
    rateCurrency: settings.rate_currency,
    feePercent: settings.fee_percent,
    rubToUah: settings.rub_to_uah,
    usdRate: settings.usd_rate,
  });

  const add = async () => {
    if (!name.trim()) return;
    try {
      await api.setCurrency(account.id, name, gross || 0);
      setName('');
      setGross('');
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };
  const onEnter = (e) => {
    if (e.key === 'Enter') add();
  };

  return (
    <tr className="add-row">
      {lead}
      <td data-label={tr("App.currency")} className="c-cur">
        <input placeholder={tr("App.currency")} value={name} onChange={(e) => setName(e.target.value)} onKeyDown={onEnter} />
      </td>
      <td data-label={tr("App.gross")} className="c-gross">
        <input type="number" inputMode="decimal" step="any" placeholder={tr("App.gross")} value={gross} onChange={(e) => setGross(e.target.value)} onKeyDown={onEnter} />
      </td>
      <td data-label={tr("App.net")} className="c-net num muted">{gross ? fmtAmount(net, settings.rate_unit) : '—'}</td>
      <td data-label={tr("App.rate")} className="c-rate num muted"><RateText rate={settings.rate} unit={settings.rate_unit} currency={settings.rate_currency} /></td>
      <td data-label={tr("App.rub")} className="c-rub num muted">{gross && settings.rate ? fmtMoney(rub, settings.rate_unit) : '—'}</td>
      <td data-label={tr("App.uah_2")} className="c-grn num muted">{gross && settings.rate ? fmtMoney(uah, settings.rate_unit) : '—'}</td>
      <td data-label="$" className="c-usd num muted">{gross && settings.rate && settings.usd_rate ? fmt2(usd) : '—'}</td>
      <td className="c-actions">
        <div className="actions">
          <button className="icon-only" onClick={add} title={tr("App.add_a_record")}>+</button>
          <button className="ghost icon-only btn-del" title={tr("App.delete_account")} aria-label={tr("App.delete_account")} onClick={onRemove}>×</button>
        </div>
      </td>
    </tr>
  );
}

// An account has one data row. The cross at the end of the row deletes the whole account.
// "Updated 5 min ago": shows when the account's number was last updated; older than a day - highlighted
function updatedAgo(iso) {
  if (!iso) return null;
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  let text;
  if (mins < 1) text = tr("App.just_now");
  else if (mins < 60) text = tr("App.min_ago", { mins });
  else if (mins < 60 * 24) text = tr("App.h_ago", { p0: Math.floor(mins / 60) });
  else text = tr("App.d_ago", { p0: Math.floor(mins / (60 * 24)) });
  return { text, old: mins >= 60 * 24 };
}

// Account server: ✎ - move the character to another server (transfer). Nick, diamonds and history stay,
// past sales keep the old server, from now on the new server's rate is used
function ServerCell({ account, servers, onChange }) {
  const [edit, setEdit] = useState(false);
  const [val, setVal] = useState(account.server || '');
  const listId = `srv-${account.game}`.replace(/\W+/g, '_');
  const save = async () => {
    const v = val.trim();
    if (v === (account.server || '')) { setEdit(false); return; }
    if (!window.confirm(tr("App.move_to_server", { nickname: account.nickname, p1: v || tr("App.no_server") }))) return;
    try {
      await api.setAccountServer(account.id, v);
      setEdit(false);
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };
  if (!edit) {
    return (
      <span className="srv-cell">
        {account.server || '—'}
        <button type="button" className="ghost icon-only srv-edit" title={tr("App.change_server_transfer")} aria-label={tr("App.change_server")}
          onClick={() => { setVal(account.server || ''); setEdit(true); }}>✎</button>
      </span>
    );
  }
  return (
    <span className="srv-cell editing">
      <input autoFocus list={listId} value={val} onChange={(e) => setVal(e.target.value)} placeholder={tr("App.server")}
        onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEdit(false); }} />
      <datalist id={listId}>{servers.map((x) => <option key={x} value={x} />)}</datalist>
      <button type="button" className="icon-only" title={tr("App.save")} aria-label={tr("App.save")} onClick={save}><IconSave /></button>
      <button type="button" className="ghost icon-only" title={tr("App.cancel")} aria-label={tr("App.cancel")} onClick={() => setEdit(false)}>×</button>
    </span>
  );
}

function AccountBody({ account, settings: gameSettings, servers = [], onChange }) {
  // a server may have its own rate - the account row, "Sold" and the totals are computed by it
  const settings = { ...gameSettings, rate: rateFor(account.game, gameSettings, account.server) };
  const cur = account.currencies;
  const span = Math.max(cur.length, 1);
  const [confirmDel, setConfirmDel] = useState(false);
  const [histOpen, setHistOpen] = useState(false);
  // On narrow screens the card is collapsed into a row by default (server, nick, gross, net, "Sold"); on wide ones this changes nothing
  const [expanded, setExpanded] = useState(false);

  // The cross only opens the confirmation row; deletion is a separate "Delete" button
  const removeAccount = async () => {
    try {
      await api.deleteAccount(account.id);
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };

  // Extra records (left over from old versions where an account could have several currencies)
  // are deleted one by one
  const removeRecord = async (c) => {
    try {
      await api.deleteCurrency(account.id, c.id);
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };

  const lead = (
    <>
      <td rowSpan={span} data-label={tr("App.server")} className="acc-cell c-server"><ServerCell account={account} servers={servers} onChange={onChange} /></td>
      <td rowSpan={span} className="acc-cell c-nick">
        <strong>{account.nickname}</strong>
        {cur.length > 0 && (
          <button type="button" className="hist-icon" title={tr("App.measurement_chart")} aria-label={tr("App.measurement_chart")}
            onClick={() => setHistOpen(true)}>📈</button>
        )}
        {account.notes && <div className="muted small">{account.notes}</div>}
        {(() => {
          const u = updatedAgo(cur[0]?.updated_at);
          return u && (
            <div className={`small updated-ago ${u.old ? 'stale' : 'muted'}`} title={tr("App.when_the_account_s_number")}>
              {tr("App.updated")} {u.text}
            </div>
          );
        })()}
      </td>
      <td rowSpan={span} data-label={tr("App.login")} className="acc-cell c-login">{account.login || '—'}</td>
    </>
  );

  return (
    <tbody className={cur.length > 0 ? (expanded ? 'acc-open' : 'acc-collapsed') : undefined}>
      {cur.map((c, i) => (
        <CurrencyRow
          key={`${c.id}-${c.amount}`}
          account={account}
          currency={c}
          settings={settings}
          lead={i === 0 ? lead : null}
          onRemove={i === 0 ? () => setConfirmDel(true) : () => removeRecord(c)}
          removeTitle={i === 0 ? tr("App.delete_account") : tr("App.delete_the_extra_record")}
          onChange={onChange}
          toggle={i === 0 ? (
            <button
              type="button"
              className="ghost icon-only acc-toggle"
              aria-expanded={expanded}
              title={expanded ? tr("App.collapse") : tr("App.details")}
              aria-label={expanded ? tr("App.collapse") : tr("App.details")}
              onClick={() => setExpanded((v) => !v)}
            >
              <span className={`chev ${expanded ? 'open' : ''}`}>▾</span>
            </button>
          ) : null}
        />
      ))}
      {cur.length === 0 && (
        <AddCurrencyRow
          account={account}
          settings={settings}
          lead={lead}
          onRemove={() => setConfirmDel(true)}
          onChange={onChange}
        />
      )}
      {histOpen && <DiamondsHistory account={account} onClose={() => setHistOpen(false)} />}
      {confirmDel && (
        <tr className="del-confirm">
          <td colSpan={11}>
            <span>{tr("App.delete_account")} <b>{account.nickname}</b> {tr("App.together_with_its_data_this")}</span>
            <div className="del-confirm-btns">
              <button type="button" className="ghost" onClick={() => setConfirmDel(false)}>{tr("App.cancel")}</button>
              <button type="button" className="danger-solid" onClick={removeAccount}>{tr("App.delete")}</button>
            </div>
          </td>
        </tr>
      )}
    </tbody>
  );
}

function AccountsTable({ accounts, settings, servers = [], onChange }) {
  return (
    <div className="card">
      <div className="table-wrap">
        <table className="accounts-table stack">
          <colgroup>
            {[7, 11, 15, 7, 10, 10, 8, 6, 6, 6, 14].map((w, i) => (
              <col key={i} style={{ width: `${w}%` }} />
            ))}
          </colgroup>
          <thead>
            <tr data-copy-title={tr("App.copy_column")}>
              <th>{tr("App.server")}</th>
              <th>{tr("App.account")}</th>
              <th>{tr("App.login")}</th>
              <th>{tr("App.currency")}</th>
              <th>
                <div className="th-copy">
                  <span data-pre={tr("App.copy_pre")} data-pre-short={tr("App.copy_pre_short")} title={tr("App.how_much_is_in_stock")}>{tr("App.gross")}</span>
                  <CopyColumnButton accounts={accounts} settings={settings} field="gross" />
                </div>
              </th>
              <th>
                <div className="th-copy">
                  <span data-pre={tr("App.copy_pre")} data-pre-short={tr("App.copy_pre_short")} title={tr("App.how_much_can_be_sold")}>{tr("App.net")}</span>
                  <CopyColumnButton accounts={accounts} settings={settings} field="net" />
                </div>
              </th>
              <th title={tr("App.the_server_s_rate_if")}>{tr("App.rate")}</th>
              <th>{tr("App.rub")}</th>
              <th>{tr("App.uah_2")}</th>
              <th title={tr("App.uah_dollar_rate_set_on")}>$</th>
              <th />
            </tr>
          </thead>
          {accounts.map((a) => (
            <AccountBody key={a.id} account={a} settings={settings} servers={servers} onChange={onChange} />
          ))}
        </table>
      </div>
    </div>
  );
}

// ---------- Button with the "New account" dropdown menu (the game is set by the page) ----------
function AddAccountMenu({ game, onAdded }) {
  const empty = { server: '', nickname: '', login: '', notes: '' };
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(empty);
  const ref = useRef(null);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  // Close the menu on a click outside and on Esc
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const submit = async (e) => {
    e.preventDefault();
    try {
      await api.addAccount({ ...form, game });
      setForm(empty);
      setOpen(false);
      onAdded();
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <div className="dropdown" ref={ref}>
      <button type="button" className="btn-primary" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="plus">+</span>
        {tr("App.new_account")}
        <span className={`chev ${open ? 'open' : ''}`}>▾</span>
      </button>
      {open && (
        <form className="dropdown-panel" onSubmit={submit}>
          <h3>{tr("App.new_account_2")} {game}</h3>
          <div className="add-grid">
            <input autoFocus placeholder={tr("App.server")} value={form.server} onChange={set('server')} />
            <input placeholder={tr("App.account_nick")} value={form.nickname} onChange={set('nickname')} required />
            <input placeholder={tr("App.login_steam")} value={form.login} onChange={set('login')} />
            <input placeholder={tr("App.notes_no_passwords")} value={form.notes} onChange={set('notes')} />
          </div>
          <div className="panel-actions">
            <button type="submit">{tr("App.add")}</button>
          </div>
        </form>
      )}
    </div>
  );
}

// ---------- Game page ----------
// Auction fee and FP rate (with the unit: per 1 piece / 1k / 1kk) - saved with one "Save" button
function GameParams({ game, fee, rate, unit, currency, onSaved }) {
  const [feeValue, setFeeValue] = useState(String(fee));
  const [rateValue, setRateValue] = useState(rate ? String(rate) : '');
  const [unitValue, setUnitValue] = useState(unit);
  const [currencyValue, setCurrencyValue] = useState(currency);
  const dirty =
    Number(feeValue) !== Number(fee) ||
    Number(rateValue) !== Number(rate) ||
    Number(unitValue) !== Number(unit) ||
    currencyValue !== currency;

  const save = async () => {
    try {
      await api.saveGameFee(game, Number(feeValue), Number(rateValue), Number(unitValue), currencyValue);
      onSaved();
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <div className="params-wrap">
      <div className="box-head">{tr("App.parameters")}</div>
      <div className="fee-form">
        <label>
          {tr("App.auction_fee")}
          <input type="number" step="any" value={feeValue} onChange={(e) => setFeeValue(e.target.value)} />
        </label>
        <div className="rate-field">
          <span>{tr("App.rate")}</span>
          <div className="rate-row">
            <input type="number" step="any" value={rateValue} onChange={(e) => setRateValue(e.target.value)} />
            <select className="cur-select" value={currencyValue} onChange={(e) => setCurrencyValue(e.target.value)} aria-label={tr("App.rate_currency")}>
              {RATE_CURRENCIES.map((c) => (
                <option key={c.value} value={c.value}>{c.symbol} {c.label}</option>
              ))}
            </select>
            <select value={unitValue} onChange={(e) => setUnitValue(Number(e.target.value))}>
              {RATE_UNITS.map((u) => (
                <option key={u.value} value={u.value}>{u.label}</option>
              ))}
            </select>
          </div>
        </div>
        <div className="fee-form-tail">
          {dirty && <button onClick={save}>{tr("App.save")}</button>}
          {!Number(rate) && !dirty && <span className="muted">{tr("App.set_the_fp_rate_so")}</span>}
        </div>
      </div>
    </div>
  );
}

// Server rate: empty - the game's common rate; own number - this server is computed by it
function ServerRateInput({ game, server, settings, gameRate, onSaved }) {
  const own = hasServerRate(game, server, settings) ? String(((settings.server_rates || {})[game] || {})[server]) : '';
  const [v, setV] = useState(own);
  useEffect(() => setV(own), [own]);
  const dirty = (v.trim() === '' ? 0 : Number(v)) !== (own ? Number(own) : 0);
  const save = async () => {
    try {
      await api.saveServerRate(game, server, v.trim() === '' ? 0 : Number(v));
      onSaved();
    } catch (err) {
      alert(err.message);
    }
  };
  return (
    <span className="srv-rate">
      <input type="number" step="any" inputMode="decimal" value={v} placeholder={gameRate ? tr("App.common", { gameRate }) : tr("App.common_2")}
        onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && dirty && save()} aria-label={tr("App.server_rate", { server })} />
      {dirty && <button type="button" className="icon-only" title={tr("App.save_the_server_rate")} aria-label={tr("App.save")} onClick={save}><IconSave /></button>}
    </span>
  );
}

// Totals per game server: accounts, gross/net, UAH, $ and the server's own rate; a click on a server - filter
function ServersBlock({ game, accounts, settings, gameSettings, active, onPick, onChange }) {
  const groups = serverGroups(accounts);
  if (!groups.some((g) => g.server)) return null;
  const unit = gameSettings.rate_unit;
  const rename = async (server, n) => {
    const to = (window.prompt(tr("App.new_name_for_the_server", { server, n }), server) || '').trim();
    if (!to || to === server) return;
    try {
      await api.renameServer(game, server, to);
      if (active === server) onPick(to);
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };
  return (
    <div className="card servers-card">
      <div className="box-head">{tr("App.servers")}</div>
      <div className="table-wrap">
        <table className="stack servers-table">
          <thead>
            <tr><th>{tr("App.server")}</th><th>{tr("App.acc")}</th><th>{tr("App.gross")}</th><th>{tr("App.net")}</th><th>{tr("App.rate")}</th><th>{tr("App.uah_2")}</th><th>$</th></tr>
          </thead>
          <tbody>
            {groups.map(({ server, accounts: list }) => {
              const sums = currencySums(list, settings);
              const t = totals(list, settings);
              return (
                <tr key={server || '-'} className={active === server && server ? 'on' : ''}>
                  <td className="c-nick">
                    {server ? (
                      <>
                        <button type="button" className="link-btn" title={active === server ? tr("App.show_all_servers") : tr("App.show_only_this_server")}
                          onClick={() => onPick(active === server ? '' : server)}>{server}</button>
                        <button type="button" className="ghost icon-only srv-edit" title={tr("App.rename_the_server")} aria-label={tr("App.rename_the_server")}
                          onClick={() => rename(server, list.length)}>✎</button>
                      </>
                    ) : <span className="muted">{tr("App.no_server")}</span>}
                  </td>
                  <td data-label={tr("App.acc")} className="num">{list.length}</td>
                  <td data-label={tr("App.gross")} className="num">{sums.map((x) => <div key={x.name}>{fmtAmount(x.gross, unit)} <span className="gt-name">{x.name}</span></div>)}</td>
                  <td data-label={tr("App.net")} className="num">{sums.map((x) => <div key={x.name}>{fmtAmount(x.net, unit)} <span className="gt-name">{x.name}</span></div>)}</td>
                  <td data-label={tr("App.rate")} className="num">
                    {server ? <ServerRateInput game={game} server={server} settings={settings} gameRate={gameSettings.rate} onSaved={onChange} />
                      : <RateText rate={gameSettings.rate} unit={unit} currency={gameSettings.rate_currency} />}
                  </td>
                  <td data-label={tr("App.uah_2")} className="num uah">{fmtMoney(t.uah, unit)}</td>
                  <td data-label="$" className="num">{fmtUsd(t.usd, gameSettings)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function GamePage({ game, accounts, allAccounts = [], settings, onChange }) {
  const fee = feeFor(game, settings);
  const rate = rateFor(game, settings);
  const unit = unitFor(game, settings);
  const currency = currencyFor(game, settings);
  const gameSettings = { ...settings, fee_percent: fee, rate, rate_unit: unit, rate_currency: currency };
  // Search from another game: the query arrives via sessionStorage when following a link from the results
  const [filters, setFilters] = useState(() => {
    let q = '';
    try { q = sessionStorage.getItem('gt_search_q') || ''; sessionStorage.removeItem('gt_search_q'); } catch { /* ignore */ }
    return q ? { ...EMPTY_FILTERS, q } : EMPTY_FILTERS;
  });
  const shown = applyFilters(accounts, filters);
  // a server is selected - the totals on top and the rate candles are for this server
  const scope = filters.server ? accounts.filter((a) => (a.server || '') === filters.server) : accounts;
  const total = totals(scope, settings);
  const sums = currencySums(scope, settings);
  const scopeRate = filters.server ? rateFor(game, settings, filters.server) : rate;
  const servers = serverGroups(accounts).map((g) => g.server).filter(Boolean);
  // Matches of the query in the other games
  const others = filters.q.trim()
    ? applyFilters(allAccounts.filter((a) => a.game !== game), { ...EMPTY_FILTERS, q: filters.q })
    : [];

  const removeGame = async () => {
    try {
      await api.deleteGame(game);
      go('#/');
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <>
      <div className="card game-top">
        <div className="game-grid">
          <div className="game-left">
            <h2>{game}</h2>
            <GameParams key={`${fee}-${rate}-${unit}-${currency}`} game={game} fee={fee} rate={rate} unit={unit} currency={currency} onSaved={onChange} />
          </div>
          <div className="game-side">
            {filters.server && (
              <div className="gt-scope">
                {tr("App.server")} <b>{filters.server}</b>
                <button type="button" className="ghost small" onClick={() => setFilters({ ...filters, server: '' })}>{tr("App.all_servers")}</button>
              </div>
            )}
            <div className="game-total">
              <div className="gt-item">
                <span className="gt-label">{tr("App.gross")}</span>
                {sums.length ? (
                  sums.map((x) => (
                    <span className="gt-value" key={x.name}>
                      {fmtAmount(x.gross, unit)} <span className="gt-name">{x.name}</span>
                    </span>
                  ))
                ) : (
                  <span className="gt-value">0</span>
                )}
              </div>
              <div className="gt-item">
                <span className="gt-label">{tr("App.net")}</span>
                {sums.length ? (
                  sums.map((x) => (
                    <span className="gt-value" key={x.name}>
                      {fmtAmount(x.net, unit)} <span className="gt-name">{x.name}</span>
                    </span>
                  ))
                ) : (
                  <span className="gt-value">0</span>
                )}
              </div>
              <div className="gt-item">
                <span className="gt-label">{tr("App.uah_2")}</span>
                <span className="gt-value">{fmtMoney(total.uah, unit)}</span>
              </div>
              <div
                className="gt-item"
                title={settings.usd_rate ? undefined : tr("App.set_the_dollar_rate_on")}
              >
                <span className="gt-label">$</span>
                <span className="gt-value">{fmtUsd(total.usd, gameSettings)}</span>
              </div>
            </div>
            <RateCandles key={`${game}-${scopeRate}-${unit}-${currency}-${filters.server}`} game={game} rate={scopeRate} unit={unit} currency={currency} server={filters.server} />
          </div>
        </div>
      </div>

      <ServersBlock game={game} accounts={accounts} settings={settings} gameSettings={gameSettings}
        active={filters.server} onPick={(sv) => setFilters({ ...filters, server: sv })} onChange={onChange} />

      <AddAccountMenu game={game} onAdded={onChange} />

      {allAccounts.length > 2 && (
        <AccountFilters accounts={accounts} value={filters} onChange={setFilters} shown={shown.length} others={others} hrefFor={gamePath} />
      )}
      {accounts.length > 0 ? (
        shown.length > 0 ? (
          <AccountsTable accounts={shown} settings={gameSettings} servers={servers} onChange={onChange} />
        ) : (
          <div className="empty">{tr("App.nothing_found_for_the_selected")}</div>
        )
      ) : (
        <div className="empty">{tr("App.there_are_no_accounts_in")}</div>
      )}

      <DangerZone game={game} accountsCount={accounts.length} onDelete={removeGame} />
    </>
  );
}

// Game deletion is hidden at the bottom of the page and requires typing the game name
function DangerZone({ game, accountsCount, onDelete }) {
  const [typed, setTyped] = useState('');
  const ok = typed.trim() === game;
  return (
    <details className="danger-zone">
      <summary>{tr("App.deleting_the_game_section")}</summary>
      <div className="danger-body">
        <p className="muted">
          {tr("App.game")}{game}{tr("App.will_be_deleted_together_with")}{accountsCount}{tr("App.and_all_records_this_cannot")}
        </p>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={game} aria-label={tr("App.game_name_for_confirmation")} />
        <button type="button" className="danger-solid" disabled={!ok} onClick={onDelete}>{tr("App.delete_game")}</button>
      </div>
    </details>
  );
}

// ---------- New game ----------
function NewGame({ games, settings, onCreated }) {
  const [name, setName] = useState('');
  const [fee, setFee] = useState(String(settings.fee_percent));
  const [rate, setRate] = useState('');
  const [unit, setUnit] = useState(1);
  const [currency, setCurrency] = useState('RUB');

  const submit = async (e) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    if (games.includes(trimmed)) {
      alert(tr("App.such_a_game_already_exists"));
      return;
    }
    try {
      await api.saveGameFee(trimmed, Number(fee), Number(rate), Number(unit), currency);
      await onCreated();
      go(gamePath(trimmed));
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <form className="card new-game" onSubmit={submit}>
      <h3>{tr("App.new_game")}</h3>
      <label>
        {tr("App.name")}
        <input value={name} onChange={(e) => setName(e.target.value)} required />
      </label>
      <label>
        {tr("App.auction_fee")}
        <input type="number" step="any" value={fee} onChange={(e) => setFee(e.target.value)} required />
      </label>
      <div className="rate-field">
        <span>{tr("App.rate")}</span>
        <div className="rate-row">
          <input type="number" step="any" value={rate} onChange={(e) => setRate(e.target.value)} />
          <select className="cur-select" value={currency} onChange={(e) => setCurrency(e.target.value)} aria-label={tr("App.rate_currency")}>
            {RATE_CURRENCIES.map((c) => (
              <option key={c.value} value={c.value}>{c.symbol} {c.label}</option>
            ))}
          </select>
          <select value={unit} onChange={(e) => setUnit(Number(e.target.value))}>
            {RATE_UNITS.map((u) => (
              <option key={u.value} value={u.value}>{u.label}</option>
            ))}
          </select>
        </div>
      </div>
      <button type="submit">{tr("App.create")}</button>
    </form>
  );
}

// ---------- Overview: summary over all games ----------
let salesMemo = null; // sales since the last opening of the "Overview" - the chart appears at once, without a drop
function Overview({ games, accounts, settings, onSaved }) {
  const total = totals(accounts, settings);
  const [sales, setSales] = useState(salesMemo);
  useEffect(() => {
    let alive = true;
    api
      .sales()
      .then((r) => {
        salesMemo = r;
        if (alive) setSales(r);
      })
      .catch(() => alive && setSales((v) => v || []));
    return () => {
      alive = false;
    };
  }, [accounts]);

  return (
    <>
      <div className="totals">
        <div className="stat">
          <div className="muted">{tr("App.total_uah")}</div>
          <div className="stat-value">{fmt2(total.uah)}</div>
        </div>
        <div className="stat">
          <div className="muted">{tr("App.total")}</div>
          <div className="stat-value">{fmtUsd(total.usd, settings)}</div>
        </div>
      </div>

      <GlobalSettings
        key={`${settings.fee_percent}-${settings.rub_to_uah}-${settings.usd_rate}`}
        settings={settings}
        onSaved={onSaved}
      />

      {sales && sales.length > 0 && <EarningsChart sales={sales} />}

      {games.length === 0 ? (
        <div className="card empty">{tr("App.there_are_no_games_yet")}</div>
      ) : (
        <div className="card">
          <div className="table-wrap">
            <table className="stack overview-table">
              <thead>
                <tr>
                  <th>{tr("App.game_2")}</th>
                  <th>{tr("App.fee")}</th>
                  <th>{tr("App.rate")}</th>
                  <th>{tr("App.accounts")}</th>
                  <th>{tr("App.rub")}</th>
                  <th>{tr("App.uah_2")}</th>
                  <th>$</th>
                </tr>
              </thead>
              <tbody>
                {games.map((g) => {
                  const list = accounts.filter((a) => a.game === g);
                  const t = totals(list, settings);
                  const r = rateFor(g, settings);
                  const u = unitFor(g, settings);
                  const groups = serverGroups(list).filter((x) => x.server);
                  const subs = groups.length > 1 ? serverGroups(list) : [];
                  return (
                    <React.Fragment key={g}>
                    <tr>
                      <td className="c-nick"><a className="overview-link" href={gamePath(g)}>{g}</a></td>
                      <td data-label={tr("App.fee")} className="num">{feeFor(g, settings)}</td>
                      <td data-label={tr("App.rate")} className="c-rate num"><RateText rate={r} unit={u} currency={currencyFor(g, settings)} /></td>
                      <td data-label={tr("App.accounts")} className="num">{list.length}</td>
                      <td data-label={tr("App.rub")} className="c-rub num">{fmtMoney(t.rub, u)}</td>
                      <td data-label={tr("App.uah_2")} className="c-grn num uah">{fmtMoney(t.uah, u)}</td>
                      <td data-label="$" className="c-usd num">{fmtUsd(t.usd, settings)}</td>
                    </tr>
                    {subs.map(({ server, accounts: sl }) => {
                      const st = totals(sl, settings);
                      return (
                        <tr key={`${g}|${server}`} className="ov-sub">
                          <td className="c-nick"><span className="muted">└</span> {server || tr("App.no_server")}</td>
                          <td data-label={tr("App.fee")} className="num muted">{feeFor(g, settings)}</td>
                          <td data-label={tr("App.rate")} className="c-rate num"><RateText rate={rateFor(g, settings, server)} unit={u} currency={currencyFor(g, settings)} /></td>
                          <td data-label={tr("App.accounts")} className="num">{sl.length}</td>
                          <td data-label={tr("App.rub")} className="c-rub num">{fmtMoney(st.rub, u)}</td>
                          <td data-label={tr("App.uah_2")} className="c-grn num uah">{fmtMoney(st.uah, u)}</td>
                          <td data-label="$" className="c-usd num">{fmtUsd(st.usd, settings)}</td>
                        </tr>
                      );
                    })}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <DataBackup onImported={onSaved} />
    </>
  );
}

// When the account's diamonds were last read by the script (or that it could not read) - so that an old number does not look fresh
function DiamondsStamp({ account }) {
  const ok = account.diamonds_ok_at ? new Date(account.diamonds_ok_at) : null;
  const fail = account.diamonds_fail_at ? new Date(account.diamonds_fail_at) : null;
  if (!ok && !fail) return null;
  const full = (d) => d.toLocaleString(locale(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  // short: today - only the time, otherwise "27.11 13:33"; details - in a tooltip
  const short = (d) => (new Date().toDateString() === d.toDateString()
    ? d.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' })
    : `${full(d).replace(',', '')}`);
  if (fail && (!ok || fail > ok)) {
    return (
      <span className="dstamp bad"
        title={tr("App.not_read", { when: full(fail), since: ok ? tr("App.number_from", { when: full(ok) }) : '', why: account.diamonds_fail_reason ? ` (${account.diamonds_fail_reason})` : '' })}>
        ⚠ {short(fail)}
      </span>
    );
  }
  const old = Date.now() - ok.getTime() > 24 * 3600 * 1000;
  return <span className={`dstamp${old ? ' old' : ''}`} title={tr("App.updated_2", { p0: full(ok) })}>{short(ok)}</span>;
}

// ---------- "Update diamonds" button ----------
// Puts a request to the script on the PC, which reads diamonds from already open games. Only the amount changes.
function DiamondsButton({ onUpdated }) {
  const [job, setJob] = useState(null);
  const [err, setErr] = useState('');
  const busy = job && (job.status === 'queued' || job.status === 'running');
  const wasBusy = useRef(false);

  useEffect(() => {
    if (!busy) return undefined;
    const poll = async () => {
      try {
        setJob(await api.diamondsStatus());
      } catch {
        /* the next attempt later */
      }
    };
    const t = setInterval(poll, 3000);
    // While the tab is in the background the browser slows timers down a lot - on return to the tab refresh the status at once
    const onBack = () => {
      if (document.visibilityState === 'visible') poll();
    };
    document.addEventListener('visibilitychange', onBack);
    window.addEventListener('focus', onBack);
    return () => {
      clearInterval(t);
      document.removeEventListener('visibilitychange', onBack);
      window.removeEventListener('focus', onBack);
    };
  }, [busy]);

  useEffect(() => {
    if (wasBusy.current && job && job.status === 'done') onUpdated();
    wasBusy.current = !!busy;
  }, [busy, job, onUpdated]);

  const [report, setReport] = useState(null);
  const [reportList, setReportList] = useState([]);
  const loadReport = async (id) => {
    setErr('');
    try {
      setReport(await api.diamondsReport(id));
    } catch (e) {
      setErr(e.message);
    }
  };
  const openReport = async () => {
    await loadReport();
    try {
      setReportList(await api.diamondsReports());
    } catch {
      setReportList([]);
    }
  };

  const click = async () => {
    setErr('');
    try {
      // the request is picked up at once by the v3 agent on the PC (without opening gamelauncher:// and browser confirmations)
      setJob(await api.diamondsRequest());
    } catch (e) {
      setErr(e.message);
    }
  };

  let text = '';
  if (err) text = err;
  else if (job?.status === 'queued') text = tr("App.waiting_for_the_script_on");
  else if (job?.status === 'running') text = tr("App.reading_diamonds_from_the_games");
  else if (job?.status === 'done' && job.result) text = tr("App.done_updated_of", { sent: job.result.sent, total: job.result.total });
  else if (job?.status === 'timeout') text = tr("App.the_pc_did_not_respond");

  return (
    <div className="diamonds-refresh">
      <button className="ghost" onClick={click} disabled={busy}>{tr("App.update_diamonds")}</button>
      {report && (
        <div className="modal-overlay" role="dialog" aria-modal="true" onClick={() => setReport(null)}>
          <div className="modal report-modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3>{tr("App.diamond_report")}</h3>
              <button type="button" className="ghost" onClick={() => setReport(null)}>{tr("App.close")}</button>
            </div>
            {reportList.length > 1 && (
              <select className="report-select" value={report.id} onChange={(e) => loadReport(e.target.value)}>
                {reportList.map((r) => (
                  <option key={r.id} value={r.id}>{new Date(r.created_at).toLocaleString(locale())}</option>
                ))}
              </select>
            )}
            <iframe title={tr("App.diamond_report")} className="report-frame" srcDoc={report.html} />
          </div>
        </div>
      )}
      <div className="diamonds-info">
        {text && <span className="muted diamonds-status">{text}</span>}
        {job?.status === 'done' && (
          <button type="button" className="diamonds-report-link link-btn" onClick={openReport}>{tr("App.report")}</button>
        )}
      </div>
    </div>
  );
}

// ---------- Cabinet ----------
function Dashboard({ user, onLogout }) {
  const cached = useRef(readCache()).current;
  const [accounts, setAccounts] = useState(cached?.accounts || []);
  const [settings, setSettings] = useState(cached?.settings || {
    fee_percent: 10,
    rub_to_uah: 0.52,
    usd_rate: 0,
    game_fees: {},
    game_rates: {},
    game_units: {},
    game_currencies: {},
    game_order: {},
    game_favs: {},
  });
  const [loaded, setLoaded] = useState(!!cached);
  const [loadError, setLoadError] = useState('');
  const hash = useHash();
  const route = parseHash(hash);

  const load = useCallback(async () => {
    try {
      const [a, s] = await Promise.all([api.accounts(), api.settings()]);
      setAccounts(a);
      setSettings(s);
      setLoaded(true);
      setLoadError('');
      writeCache({ accounts: a, settings: s });
    } catch (err) {
      if (err.status === 401) onLogout();
      else setLoadError(err.message);
    }
  }, [onLogout]);

  useEffect(() => {
    load();
  }, [load]);

  // Games: those created with their own settings, plus those that already have accounts
  // Order: favorites first, then by manual order, then alphabetically
  const favMap = settings.game_favs || {};
  const orderMap = settings.game_order || {};
  const games = [...new Set([...Object.keys(settings.game_fees || {}), ...accounts.map((a) => a.game)])].sort(
    (a, b) =>
      (favMap[b] ? 1 : 0) - (favMap[a] ? 1 : 0) ||
      (orderMap[a] ?? 1e9) - (orderMap[b] ?? 1e9) ||
      a.localeCompare(b, 'ru')
  );
  const favs = games.filter((g) => favMap[g]);

  const gameFound = route.page === 'game' && games.includes(route.game);
  const activePage = route.page === 'game' && !gameFound ? 'overview' : route.page;

  return (
    <div className="container">
      <div className="hero-glow" aria-hidden="true">
        <img src="/hero-spikes.png" alt="" />
      </div>
      <header>
        <h1>{tr("App.personal_cabinet")}</h1>
        <div className="header-right">
          <button className={`ghost pc-btn ${activePage === 'pc' ? 'active' : ''}`} onClick={() => go('#/pc')}>{tr("App.pc")}</button>
          <span className="muted">{user?.username || settings.username}</span>
          <button className="ghost lang-btn" title="Language: RU / EN" aria-label="Language" onClick={() => setLang(getLang() === 'ru' ? 'en' : 'ru')}>{getLang() === 'ru' ? 'RU' : 'EN'}</button>
          <button className="ghost refresh-btn" title={tr("App.refresh_the_interface_pull_the")} aria-label={tr("App.refresh_the_interface")}
            onClick={() => window.location.reload()}><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 4v5h-5"/></svg></button>
          <button className="ghost" onClick={onLogout}>{tr("App.log_out")}</button>
        </div>
      </header>

      <nav className="tabs">
        <div className="tab-group">
          <a href="#/" className={activePage === 'overview' ? 'active' : ''}>{tr("App.overview")}</a>
          <GameTabs games={games} favs={favs} hrefFor={gamePath} activeGame={gameFound ? route.game : null} onSaved={load} />
        </div>
        <div className="tab-group">
          <a href="#/reports" className={`tab-feature ${activePage === 'reports' ? 'active' : ''}`}>
            <IconChart /> {tr("App.reports")}
          </a>
          <a href="#/history" className={`tab-feature ${activePage === 'history' ? 'active' : ''}`}>
            <IconHistory /> {tr("App.sales_history")}
          </a>
          <a href="#/announcements" className={`tab-feature ${activePage === 'announcements' ? 'active' : ''}`}>
            <IconMegaphone /> {tr("App.announcements")}
          </a>
          <a href="#/new" className={`tab-add ${activePage === 'new' ? 'active' : ''}`}>
            <span className="tab-plus">+</span> {tr("App.game_2")}
          </a>
        </div>
      </nav>

      {loadError && (
        <div className="card error-card">
          <strong>{tr("App.could_not_load_the_data")} {loadError}</strong>
          <div className="muted">
            {tr("App.check_that_the_backend_is")}
          </div>
          <button onClick={load}>{tr("App.retry")}</button>
        </div>
      )}

      {loaded && activePage === 'overview' && (
        <Overview games={games} accounts={accounts} settings={settings} onSaved={load} />
      )}
      {loaded && activePage === 'new' && (
        <NewGame games={games} settings={settings} onCreated={load} />
      )}
      {activePage === 'history' && <SalesHistory />}
      {activePage === 'reports' && <Reports />}
      <UndoSnackbar onUndone={load} />
      {activePage === 'announcements' && <Announcements />}
      {activePage === 'pc' && <AgentPage diamonds={<DiamondsButton onUpdated={load} />} />}
      {loaded && activePage === 'game' && (
        <GamePage
          key={route.game}
          game={route.game}
          accounts={accounts.filter((a) => a.game === route.game)}
          allAccounts={accounts}
          settings={settings}
          onChange={load}
        />
      )}
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState(null);
  const [authed, setAuthed] = useState(!!getToken());

  const logout = useCallback(() => {
    clearToken();
    try {
      localStorage.removeItem(CACHE_KEY);
    } catch {
      /* nothing */
    }
    setUser(null);
    setAuthed(false);
  }, []);

  if (!authed) {
    return (
      <AuthForm
        onAuth={(u) => {
          setUser(u);
          setAuthed(true);
        }}
      />
    );
  }
  return <Dashboard user={user} onLogout={logout} />;
}
