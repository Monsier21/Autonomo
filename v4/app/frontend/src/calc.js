import { tr } from './i18n';
const round2 = (n) => Math.round(n * 100) / 100;

// Units in which the FP rate is set: per 1 piece, per 1k (1,000) or per 1kk (1,000,000).
// The "Gross" amount is entered in the same units (for example, 12.47 at a per-1kk rate = 12.47 kk).
export const RATE_UNITS = [
  { value: 1, label: tr("calc.per_1_pc"), short: tr("calc.1_pc"), suffix: '' },
  { value: 1000, label: tr("calc.per_1k"), short: tr("calc.1k"), suffix: tr("calc.1k_2") },
  { value: 1000000, label: tr("calc.per_1kk"), short: tr("calc.1kk"), suffix: tr("calc.1kk_2") },
];

// Auction fee of a specific game; if the game has none, the default fee is used
export function feeFor(game, settings) {
  const fees = settings.game_fees || {};
  return fees[game] !== undefined ? fees[game] : settings.fee_percent;
}

// FP rate of the game (rubles per rate unit); 0 if not set. With a server - the server's own rate, if set
export function rateFor(game, settings, server) {
  const own = server ? ((settings.server_rates || {})[game] || {})[server] : undefined;
  if (Number(own) > 0) return Number(own);
  const rates = settings.game_rates || {};
  return rates[game] !== undefined ? rates[game] : 0;
}

// Whether the server has its own rate (rather than the game's common rate)
export const hasServerRate = (game, server, settings) =>
  !!server && Number(((settings.server_rates || {})[game] || {})[server]) > 0;

// Game servers by accounts: [{ server, accounts: [...] }], those without a server - "—" at the end
export function serverGroups(accounts) {
  const map = new Map();
  for (const a of accounts) {
    const k = (a.server || '').trim();
    if (!map.has(k)) map.set(k, []);
    map.get(k).push(a);
  }
  return [...map.entries()]
    .sort(([a], [b]) => (!a) - (!b) || a.localeCompare(b, 'ru'))
    .map(([server, list]) => ({ server, accounts: list }));
}

// Rate currency of the game: RUB (default), UAH or USD
export const RATE_CURRENCIES = [
  { value: 'RUB', label: tr("calc.rub"), symbol: '₽' },
  { value: 'UAH', label: tr("calc.uah"), symbol: '₴' },
  { value: 'USD', label: tr("calc.dollar"), symbol: '$' },
];
export function currencyFor(game, settings) {
  const c = (settings.game_currencies || {})[game];
  return RATE_CURRENCIES.some((x) => x.value === c) ? c : 'RUB';
}
export const currencySymbol = (c) => RATE_CURRENCIES.find((x) => x.value === c)?.symbol || '₽';

// FP rate unit of the game: 1 (piece), 1000 (1k) or 1000000 (1kk); default 1
export function unitFor(game, settings) {
  const units = settings.game_units || {};
  const u = Number(units[game]);
  return u > 0 ? u : 1;
}

// Unit label for the table: empty for "per 1 piece", otherwise "/1k" or "/1kk"
export const unitSuffix = (unit) => RATE_UNITS.find((x) => x.value === Number(unit))?.suffix || '';

// Gross -> Net (minus the fee) -> Rub (at the FP rate) -> UAH (at the rub→UAH rate) -> Dollars (UAH ÷ dollar rate).
// Rounding: net and dollars are always to 2 decimals. Rub and UAH are whole numbers at a per-1-piece rate (as before),
// and at a per-1k/per-1kk rate they are to 2 decimals: amounts are typed in abbreviated form (for example,
// "1" at a per-1kk rate means 1,000,000), and rounding to whole rubles/hryvnias would often zero the result.
export function calc({ gross, rate, rateUnit, feePercent, rubToUah, usdRate, rateCurrency }) {
  const g = Number(gross) || 0;
  const r = Number(rate) || 0;
  const fee = Number(feePercent) || 0;
  const k = Number(rubToUah) || 0;
  const u = Number(usdRate) || 0;
  const digits = Number(rateUnit) === 1 ? 0 : 2;
  const p = 10 ** digits;

  const net = round2(g * (1 - fee / 100));
  const cur = rateCurrency || 'RUB';
  // Amount in the rate currency (rub, UAH or dollars); the others are computed through the common rates
  // k = UAH per one ruble, u = UAH per one dollar
  if (cur === 'UAH') {
    const uah = Math.round(net * r * p) / p;
    const rub = k > 0 ? Math.round((uah / k) * p) / p : 0;
    const usd = u > 0 ? round2(uah / u) : 0;
    return { net, rub, uah, usd };
  }
  if (cur === 'USD') {
    const usd = round2(net * r);
    const uah = u > 0 ? Math.round(usd * u * p) / p : 0;
    const rub = u > 0 && k > 0 ? Math.round((uah / k) * p) / p : 0;
    return { net, rub, uah, usd };
  }
  const rub = Math.round(net * r * p) / p;
  const uah = Math.round(rub * k * p) / p;
  const usd = u > 0 ? round2(uah / u) : 0;
  return { net, rub, uah, usd };
}

// Reverse calculation: how much "Gross" must be sold to get the given "Net" amount
// (used in the "Sold" window for a partial sale). At a fee of 100% or more it returns 0.
export function grossFromNet(net, feePercent) {
  const n = Number(net) || 0;
  const fee = Number(feePercent) || 0;
  const factor = 1 - fee / 100;
  if (factor <= 0) return 0;
  return round2(n / factor);
}

// Rub, UAH and dollar sums over a list of accounts: each game has its own fee, FP rate and its unit
export function totals(accounts, settings) {
  let rub = 0;
  let uah = 0;
  let usd = 0;
  for (const a of accounts) {
    const fee = feeFor(a.game, settings);
    const rate = rateFor(a.game, settings, a.server);   // a server may have its own rate
    const rateUnit = unitFor(a.game, settings);
    const rateCurrency = currencyFor(a.game, settings);
    for (const c of a.currencies) {
      const r = calc({
        gross: c.amount,
        rate,
        rateUnit,
        rateCurrency,
        feePercent: fee,
        rubToUah: settings.rub_to_uah,
        usdRate: settings.usd_rate,
      });
      rub += r.rub;
      uah += r.uah;
      usd += r.usd;
    }
  }
  return { rub, uah, usd: round2(usd) };
}

// Total "Gross" and "Net" over the accounts, separately for each currency (currency names may differ).
// "Net" is summed row by row exactly as in the table (each row rounded to 2 decimals).
export function currencySums(accounts, settings) {
  const map = new Map();
  for (const a of accounts) {
    const fee = feeFor(a.game, settings);
    for (const c of a.currencies) {
      const gross = Number(c.amount) || 0;
      const { net } = calc({ gross, feePercent: fee });
      const sum = map.get(c.name) || { name: c.name, gross: 0, net: 0 };
      sum.gross += gross;
      sum.net += net;
      map.set(c.name, sum);
    }
  }
  return [...map.values()].map((s) => ({ ...s, gross: round2(s.gross), net: round2(s.net) }));
}
