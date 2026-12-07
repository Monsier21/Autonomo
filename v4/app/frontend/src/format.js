import { tr, locale } from './i18n';
export const fmt2 = (n) =>
  Number(n).toLocaleString(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const fmt0 = (n) => Number(n).toLocaleString(locale(), { maximumFractionDigits: 0 });

// "Gross"/"Net" amounts: at a per-1-piece rate - a whole number (mathematical rounding),
// at a per-1k/per-1kk rate - one decimal place.
export const fmtAmount = (n, unit) => {
  const digits = Number(unit) === 1 ? 0 : 1;
  return Number(n).toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false });
};
// The same precision as fmtAmount, but as a number - for input fields and comparisons
// (so that "Net to sell" by default matches what the summary shows).
export const roundAmount = (n, unit) => {
  const digits = Number(unit) === 1 ? 0 : 1;
  const k = 10 ** digits;
  return Math.round((Number(n) || 0) * k) / k;
};
// Rub/UAH: at a per-1-piece rate - a whole number (as before), at per-1k/per-1kk - up to 2 decimals,
// otherwise small amounts (a rate typed in abbreviated form, e.g. "1" = 1kk) would be rounded to 0 and look broken.
export const fmtMoney = (n, unit) => {
  const digits = Number(unit) === 1 ? 0 : 2;
  return Number(n).toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });
};
export const fmtRate = (n) => Number(n).toLocaleString(locale(), { maximumFractionDigits: 4 });
// Dollars are shown only when the dollar rate is set (otherwise a dash instead of 0.00)
export const fmtUsd = (n, settings) =>
  Number(settings.usd_rate) > 0 || settings.rate_currency === 'USD' ? fmt2(n) : '—';

export const fmtDateTime = (iso) =>
  new Date(iso).toLocaleString(locale(), {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });

export const fmtSize = (bytes) =>
  bytes < 1024 * 1024 ? tr("format.kb", { p0: Math.max(1, Math.round(bytes / 1024)) }) : tr("format.mb", { p0: (bytes / 1024 / 1024).toFixed(1) });

// Price per currency unit: large sums without cents, small ones (fractions of a ruble) with four significant digits
export const fmtPrice = (n) => {
  const v = Number(n);
  if (!Number.isFinite(v) || v === 0) return '0';
  const abs = Math.abs(v);
  const opts =
    abs >= 1000 ? { maximumFractionDigits: 0 } : abs >= 1 ? { maximumFractionDigits: 2 } : { maximumSignificantDigits: 4 };
  return v.toLocaleString(locale(), opts);
};

// Date and time separately: in the history they are on two lines
export const fmtDate = (iso) =>
  new Date(iso).toLocaleDateString(locale(), { day: '2-digit', month: '2-digit', year: 'numeric' });
export const fmtTime = (iso) =>
  new Date(iso).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
