import React, { useRef, useState } from 'react';
import { api } from '../api.js';

// Копия всех данных одним файлом (JSON) и загрузка обратно. Загрузка ничего не удаляет.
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
      setMsg('Файл сохранён. Скриншоты продаж в него не входят: они лежат в резервных копиях базы.');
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
      setMsg('Не удалось прочитать файл: это не JSON.');
      return;
    }
    const n = Array.isArray(data.accounts) ? data.accounts.length : 0;
    if (!confirm(`Загрузить данные из файла (аккаунтов: ${n})?\nНичего не удаляется: найденные аккаунты обновятся по количеству, недостающие добавятся.`)) return;
    setBusy(true);
    setMsg('');
    try {
      const r = await api.importData(data);
      setMsg(`Готово: аккаунтов добавлено ${r.accounts_new}, обновлено ${r.accounts_updated}, продаж добавлено ${r.sales_new}, замеров ${r.history_new}.`);
      await onImported();
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card data-backup">
      <h3>Копия данных</h3>
      <p className="muted">Скачайте все аккаунты, настройки, продажи и историю алмазов одним файлом или загрузите такой файл на другом компьютере.</p>
      <div className="data-backup-btns">
        <button type="button" className="ghost" onClick={exportAll} disabled={busy}>Скачать копию</button>
        <button type="button" className="ghost" onClick={() => fileRef.current?.click()} disabled={busy}>Загрузить из файла</button>
        <input ref={fileRef} type="file" accept="application/json,.json" hidden onChange={onFile} />
      </div>
      {msg && <div className="muted data-backup-msg">{msg}</div>}
    </div>
  );
}
