import React, { useRef, useState } from 'react';
import { api } from '../api.js';

import { tr } from '../i18n';
// A copy of all data in one file (JSON) and loading it back. Loading deletes nothing.
export default function DataBackup({ onImported }) {
  const fileRef = useRef(null);
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);

  const exportAll = async () => {
    setBusy(true);
    setMsg('');
    try {
      const blob = await api.exportData();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `game-tracker-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      setMsg(tr("DataBackup.file_saved_sale_screenshots_are"));
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };

  const onFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    let data;
    try {
      data = JSON.parse(await f.text());
    } catch {
      setMsg(tr("DataBackup.could_not_read_the_file"));
      return;
    }
    const n = Array.isArray(data.accounts) ? data.accounts.length : 0;
    if (!confirm(tr("DataBackup.load_data_from_the_file", { n }))) return;
    setBusy(true);
    setMsg('');
    try {
      const r = await api.importData(data);
      setMsg(tr("DataBackup.done_accounts_added_updated_sales", { accounts_new: r.accounts_new, accounts_updated: r.accounts_updated, sales_new: r.sales_new, history_new: r.history_new }));
      await onImported();
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card data-backup">
      <h3>{tr("DataBackup.data_copy")}</h3>
      <p className="muted">{tr("DataBackup.download_all_accounts_settings_sales")}</p>
      <div className="data-backup-btns">
        <button type="button" className="ghost" onClick={exportAll} disabled={busy}>{tr("DataBackup.download_a_copy")}</button>
        <button type="button" className="ghost" onClick={() => fileRef.current?.click()} disabled={busy}>{tr("DataBackup.load_from_a_file")}</button>
        <input ref={fileRef} type="file" accept="application/json,.json" hidden onChange={onFile} />
      </div>
      {msg && <div className="muted data-backup-msg">{msg}</div>}
    </div>
  );
}
