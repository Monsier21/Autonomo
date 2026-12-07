import React, { useEffect, useRef, useState } from 'react';
import { IconCheck, IconCopy } from './Icons.jsx';
import { calc, feeFor } from '../calc.js';

async function copyText(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  // Запасной вариант для браузеров без Clipboard API
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand('copy');
  ta.remove();
  if (!ok) throw new Error('copy failed');
}

// Копирует столбец «Грязными» (field="gross") или «Чистыми» (field="net") по всем
// валютам всех аккаунтов игры, по одному значению на строку, в порядке таблицы.
// В буфер попадают только значения больше нуля — нулевые и отрицательные пропускаются.
// Десятичная запятая, чтобы вставка в Excel с русской/украинской локалью сразу давала числа.
export default function CopyColumnButton({ accounts, settings, field = 'gross', label }) {
  const [state, setState] = useState(null); // null | { ok, count }
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const copy = async () => {
    const values = [];
    for (const a of accounts) {
      const fee = feeFor(a.game, settings);
      for (const c of a.currencies) {
        const gross = Number(c.amount) || 0;
        const value = field === 'net' ? calc({ gross, feePercent: fee }).net : gross;
        if (value > 0) values.push(value);
      }
    }
    const lines = values.map((v) => String(v).replace('.', ','));
    try {
      await copyText(lines.join('\n'));
      setState({ ok: true, count: lines.length });
    } catch {
      setState({ ok: false, count: 0 });
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState(null), 1800);
  };

  const columnLabel = label || (field === 'net' ? 'Чистыми' : 'Грязными');

  return (
    <>
      <button
        type="button"
        className={`copy-btn ${state?.ok ? 'done' : ''}`}
        onClick={copy}
        title={`Скопировать столбец «${columnLabel}» (только значения больше нуля)`}
        aria-label={`Скопировать столбец «${columnLabel}»`}
      >
        {state?.ok ? <IconCheck /> : <IconCopy />}
      </button>
      {state && (
        <span className={`copy-toast ${state.ok ? '' : 'err'}`}>
          {state.ok ? `Скопировано: ${state.count}` : 'Не удалось скопировать'}
        </span>
      )}
    </>
  );
}
