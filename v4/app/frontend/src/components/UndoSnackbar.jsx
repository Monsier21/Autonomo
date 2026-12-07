import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';

import { tr } from '../i18n';
// Popup after a sale: for 20 seconds you can press "Undo" (return the amount to "Gross").
// A sale announces itself with the 'sale-done' event ({ id, text }).
export default function UndoSnackbar({ onUndone }) {
  const [item, setItem] = useState(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);

  useEffect(() => {
    const onSale = (e) => {
      if (!e.detail?.id) return;
      setItem(e.detail);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setItem(null), 20000);
    };
    window.addEventListener('sale-done', onSale);
    return () => {
      window.removeEventListener('sale-done', onSale);
      clearTimeout(timer.current);
    };
  }, []);

  if (!item) return null;

  const undo = async () => {
    setBusy(true);
    try {
      await api.undoSale(item.id);
      setItem(null);
      await onUndone();
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="undo-snack" role="status">
      <span>{item.text}</span>
      <button type="button" className="undo-snack-btn" onClick={undo} disabled={busy}>{tr("UndoSnackbar.undo")}</button>
      <button type="button" className="undo-snack-x" onClick={() => setItem(null)} aria-label={tr("UndoSnackbar.close")}>×</button>
    </div>
  );
}
