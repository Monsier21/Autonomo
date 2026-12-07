import React, { useEffect, useRef, useState } from 'react';
import { IconCheck, IconCopy } from './Icons.jsx';
import { calc, feeFor } from '../calc.js';

import { tr } from '../i18n';
async function copyText(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  // Fallback for browsers without the Clipboard API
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

// Copies the "Gross" (field="gross") or "Net" (field="net") column over all
// currencies of all accounts of the game, one value per row, in table order.
// Only values above zero go to the clipboard - zero and negative ones are skipped.
// Decimal comma, so that pasting into Excel with a Russian/Ukrainian locale gives numbers right away.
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

  const columnLabel = label || (field === 'net' ? tr("CopyColumnButton.net") : tr("CopyColumnButton.gross"));

  return (
    <>
      <button
        type="button"
        className={`copy-btn ${state?.ok ? 'done' : ''}`}
        onClick={copy}
        title={tr("CopyColumnButton.copy_the_column_only_values", { columnLabel })}
        aria-label={tr("CopyColumnButton.copy_the_column", { columnLabel })}
      >
        {state?.ok ? <IconCheck /> : <IconCopy />}
      </button>
      {state && (
        <span className={`copy-toast ${state.ok ? '' : 'err'}`}>
          {state.ok ? tr("CopyColumnButton.copied", { count: state.count }) : tr("CopyColumnButton.could_not_copy")}
        </span>
      )}
    </>
  );
}
