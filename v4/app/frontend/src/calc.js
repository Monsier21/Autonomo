const round2 = (n) => Math.round(n * 100) / 100;

// Единицы, в которых задаётся курс ФП: за 1 шт, за 1к (1 000) или за 1кк (1 000 000).
// Количество «Грязными» вводится в этих же единицах (например, 12,47 при курсе за 1кк = 12,47 кк).
export const RATE_UNITS = [
  { value: 1, label: 'за 1 шт', short: '1 шт', suffix: '' },
  { value: 1000, label: 'за 1к', short: '1к', suffix: '/1к' },
  { value: 1000000, label: 'за 1кк', short: '1кк', suffix: '/1кк' },
];

// Комиссия аукциона конкретной игры; если для игры не задана, берётся комиссия по умолчанию
export function feeFor(game, settings) {
  const fees = settings.game_fees || {};
  return fees[game] !== undefined ? fees[game] : settings.fee_percent;
}

// Курс ФП игры (руб за единицу курса); если не задан, 0. С сервером - свой курс сервера, если он задан
export function rateFor(game, settings, server) {
  const own = server ? ((settings.server_rates || {})[game] || {})[server] : undefined;
  if (Number(own) > 0) return Number(own);
  const rates = settings.game_rates || {};
  return rates[game] !== undefined ? rates[game] : 0;
}

// Свой ли курс у сервера (а не общий курс игры)
export const hasServerRate = (game, server, settings) =>
  !!server && Number(((settings.server_rates || {})[game] || {})[server]) > 0;

// Серверы игры по аккаунтам: [{ server, accounts: [...] }], без сервера - «—» в конце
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

// Валюта курса игры: RUB (по умолчанию), UAH или USD
export const RATE_CURRENCIES = [
  { value: 'RUB', label: 'руб', symbol: '₽' },
  { value: 'UAH', label: 'грн', symbol: '₴' },
  { value: 'USD', label: 'доллар', symbol: '$' },
];
export function currencyFor(game, settings) {
  const c = (settings.game_currencies || {})[game];
  return RATE_CURRENCIES.some((x) => x.value === c) ? c : 'RUB';
}
export const currencySymbol = (c) => RATE_CURRENCIES.find((x) => x.value === c)?.symbol || '₽';

// Единица курса ФП игры: 1 (шт), 1000 (1к) или 1000000 (1кк); по умолчанию 1
export function unitFor(game, settings) {
  const units = settings.game_units || {};
  const u = Number(units[game]);
  return u > 0 ? u : 1;
}

// Пометка единицы для таблицы: пусто для «за 1 шт», иначе «/1к» или «/1кк»
export const unitSuffix = (unit) => RATE_UNITS.find((x) => x.value === Number(unit))?.suffix || '';

// Грязными -> Чистыми (минус комиссия) -> Руб (по курсу ФП) -> Грн (по курсу руб→грн) -> Доллары (грн ÷ курс доллара).
// Округление: чистыми и доллары всегда до 2 знаков. Руб и грн — до целых при курсе «за 1 шт» (как раньше),
// а при курсе «за 1к»/«за 1кк» — до 2 знаков после запятой: суммы вводятся в сокращённом виде (например,
// «1» при курсе за 1кк значит 1 000 000), и округление до целых рублей/гривен часто обнуляло бы результат.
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
  // Сумма в валюте курса (руб, грн или доллары), остальные считаются через общие курсы
  // k = сколько грн в одном рубле, u = сколько грн в одном долларе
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

// Обратный расчёт: сколько «Грязными» нужно продать, чтобы получить заданную сумму «Чистыми»
// (используется в окне «Продано» при частичной продаже). При комиссии 100% и выше возвращает 0.
export function grossFromNet(net, feePercent) {
  const n = Number(net) || 0;
  const fee = Number(feePercent) || 0;
  const factor = 1 - fee / 100;
  if (factor <= 0) return 0;
  return round2(n / factor);
}

// Суммы руб, грн и долларов по списку аккаунтов: у каждой игры своя комиссия, курс ФП и его единица
export function totals(accounts, settings) {
  let rub = 0;
  let uah = 0;
  let usd = 0;
  for (const a of accounts) {
    const fee = feeFor(a.game, settings);
    const rate = rateFor(a.game, settings, a.server);   // у сервера может быть свой курс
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

// Общие суммы «Грязными» и «Чистыми» по аккаунтам, отдельно для каждой валюты (названия валют могут отличаться).
// «Чистыми» суммируются по строкам так же, как считаются в таблице (каждая строка округлена до 2 знаков).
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
