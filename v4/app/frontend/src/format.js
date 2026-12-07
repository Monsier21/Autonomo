export const fmt2 = (n) =>
  Number(n).toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const fmt0 = (n) => Number(n).toLocaleString('ru-RU', { maximumFractionDigits: 0 });

// Суммы «Грязными»/«Чистыми»: при курсе «за 1 шт» — целое число (математическое округление),
// при курсе «за 1к»/«за 1кк» — один знак после запятой.
export const fmtAmount = (n, unit) => {
  const digits = Number(unit) === 1 ? 0 : 1;
  return Number(n).toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false });
};
// Та же точность, что и fmtAmount, но как число — для полей ввода и сравнений
// (чтобы «Чистыми к продаже» по умолчанию совпадало с тем, что показано в сводке).
export const roundAmount = (n, unit) => {
  const digits = Number(unit) === 1 ? 0 : 1;
  const k = 10 ** digits;
  return Math.round((Number(n) || 0) * k) / k;
};
// Руб/Грн: при курсе «за 1 шт» — целое число (как и раньше), при «за 1к»/«за 1кк» — до 2 знаков после запятой,
// иначе маленькие суммы (ввод курса в сокращённом виде, напр. «1» = 1кк) округлялись бы в 0 и выглядели сломанными.
export const fmtMoney = (n, unit) => {
  const digits = Number(unit) === 1 ? 0 : 2;
  return Number(n).toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });
};
export const fmtRate = (n) => Number(n).toLocaleString('ru-RU', { maximumFractionDigits: 4 });
// Доллары показываем, только когда задан курс доллара (иначе вместо 0,00 стоит прочерк)
export const fmtUsd = (n, settings) =>
  Number(settings.usd_rate) > 0 || settings.rate_currency === 'USD' ? fmt2(n) : '—';

export const fmtDateTime = (iso) =>
  new Date(iso).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });

export const fmtSize = (bytes) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} КБ` : `${(bytes / 1024 / 1024).toFixed(1)} МБ`;

// Цена за единицу валюты: крупные суммы без копеек, мелкие (доли рубля) с четырьмя значащими цифрами
export const fmtPrice = (n) => {
  const v = Number(n);
  if (!Number.isFinite(v) || v === 0) return '0';
  const abs = Math.abs(v);
  const opts =
    abs >= 1000 ? { maximumFractionDigits: 0 } : abs >= 1 ? { maximumFractionDigits: 2 } : { maximumSignificantDigits: 4 };
  return v.toLocaleString('ru-RU', opts);
};

// Дата и время отдельно: в истории они стоят на двух строках
export const fmtDate = (iso) =>
  new Date(iso).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
export const fmtTime = (iso) =>
  new Date(iso).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
