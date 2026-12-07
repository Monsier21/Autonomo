import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { calc, grossFromNet } from '../calc.js';
import { fmtAmount, fmtMoney, fmtSize, fmtUsd, roundAmount } from '../format.js';

const MAX_FILES = 10;
const MAX_SIZE = 10 * 1024 * 1024;
const PREVIEWABLE = /^image\/(png|jpeg|gif|webp|bmp)$/;

// "Sold" window: shows what will be recorded and accepts 0–10 optional files.
// Files can be pasted from the clipboard (Ctrl+V), dragged in or picked. The sale is recorded by the confirmation button.
export default function SoldModal({ account, currency, settings, onClose, onDone }) {
  const [items, setItems] = useState([]); // { id, file, url }
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [drag, setDrag] = useState(false);
  const inputRef = useRef(null);
  const itemsRef = useRef([]);
  const seq = useRef(0);
  const busyRef = useRef(false);
  const closeRef = useRef(onClose);
  busyRef.current = busy;
  closeRef.current = onClose;

  const fullGross = Number(currency.amount) || 0;
  const fullR = calc({
    gross: fullGross,
    rate: settings.rate,
    rateUnit: settings.rate_unit,
    rateCurrency: settings.rate_currency,
    feePercent: settings.fee_percent,
    rubToUah: settings.rub_to_uah,
    usdRate: settings.usd_rate,
  });

  // How much "Net" we sell - by default the whole available amount (as if selling everything),
  // rounded the same way as shown in the table and the summary (otherwise the field and the summary differ
  // by cents: for example, summary 18.3 and field 18.27). The input maximum is the same rounded number.
  const netCap = roundAmount(fullR.net, settings.rate_unit);
  const [netValue, setNetValue] = useState(String(netCap));
  const netNum = Number(String(netValue).replace(',', '.'));
  const netValid = Number.isFinite(netNum) && netNum > 0 && netNum <= netCap + 0.005;

  // If the full (rounded) "Net" value is entered - sell all "Gross" without the rounding remainder
  const isFull = netValid && netNum >= netCap - 1e-9;
  const soldGross = netValid ? (isFull ? fullGross : Math.min(grossFromNet(netNum, settings.fee_percent), fullGross)) : 0;
  const r = calc({
    gross: soldGross,
    rate: settings.rate,
    rateUnit: settings.rate_unit,
    rateCurrency: settings.rate_currency,
    feePercent: settings.fee_percent,
    rubToUah: settings.rub_to_uah,
    usdRate: settings.usd_rate,
  });
  const remainingGross = Math.max(0, Math.round((fullGross - soldGross) * 10000) / 10000);
  const isPartial = netValid && remainingGross > 0.0001;
  const remainingR = isPartial
    ? calc({
        gross: remainingGross,
        rate: settings.rate,
        rateUnit: settings.rate_unit,
    rateCurrency: settings.rate_currency,
        feePercent: settings.fee_percent,
        rubToUah: settings.rub_to_uah,
        usdRate: settings.usd_rate,
      })
    : null;

  const addFiles = useCallback((fileList) => {
    const incoming = Array.from(fileList || []);
    if (!incoming.length) return;
    const next = [...itemsRef.current];
    let over = 0;
    let big = 0;
    for (const f of incoming) {
      if (next.length >= MAX_FILES) {
        over += 1;
        continue;
      }
      if (f.size > MAX_SIZE) {
        big += 1;
        continue;
      }
      seq.current += 1;
      // Screenshots from the clipboard arrive named image.png, give them a clear name
      const file =
        !f.name || f.name === 'image.png'
          ? new File([f], `screenshot-${seq.current}.png`, { type: f.type || 'image/png' })
          : f;
      next.push({ id: seq.current, file, url: PREVIEWABLE.test(file.type) ? URL.createObjectURL(file) : null });
    }
    itemsRef.current = next;
    setItems(next);
    const msgs = [];
    if (over) msgs.push(`Максимум ${MAX_FILES} файлов, лишних пропущено: ${over}`);
    if (big) msgs.push(`Файлов больше 10 МБ пропущено: ${big}`);
    setError(msgs.join('. '));
  }, []);

  const removeItem = (id) => {
    const target = itemsRef.current.find((i) => i.id === id);
    if (target?.url) URL.revokeObjectURL(target.url);
    const next = itemsRef.current.filter((i) => i.id !== id);
    itemsRef.current = next;
    setItems(next);
    setError('');
  };

  useEffect(() => {
    const onPaste = (e) => {
      const files = e.clipboardData?.files;
      if (files && files.length) {
        e.preventDefault();
        addFiles(files);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape' && !busyRef.current) closeRef.current();
    };
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    document.addEventListener('paste', onPaste);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('paste', onPaste);
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
      itemsRef.current.forEach((i) => i.url && URL.revokeObjectURL(i.url));
    };
  }, [addFiles]);

  const confirmSale = async () => {
    if (!netValid) {
      setError(`Введите «Чистыми» от 0 до ${fmtAmount(netCap, settings.rate_unit)}`);
      return;
    }
    setBusy(true);
    setError('');
    try {
      const fd = new FormData();
      fd.append('currency_id', String(currency.id));
      if (!isFull) fd.append('net', String(netNum));
      if (note.trim()) fd.append('note', note.trim());
      for (const it of items) fd.append('files', it.file, it.file.name);
      const res = await api.sell(fd);
      onDone(res);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  const stop = (e) => e.preventDefault();

  return createPortal(
    <div className="modal-overlay" role="dialog" aria-modal="true" onDragOver={stop} onDrop={stop}>
      <div className="modal">
        <div className="modal-head">
          <div>
            <h3>Продано</h3>
            <div className="muted">
              {account.nickname} · {account.game}
              {account.server ? ` · ${account.server}` : ''}
            </div>
          </div>
          <button type="button" className="ghost icon-btn" onClick={onClose} disabled={busy} aria-label="Закрыть">
            ×
          </button>
        </div>

        <label className="field sale-net-field">
          Чистыми к продаже
          <input
            type="number"
            step="any"
            value={netValue}
            onChange={(e) => setNetValue(e.target.value)}
            max={netCap}
            min={0}
          />
        </label>

        <div className="sale-summary">
          <div>
            <span className="muted">Грязными</span>
            <b>{netValid ? fmtAmount(soldGross, settings.rate_unit) : '—'}</b>
          </div>
          <div>
            <span className="muted">Чистыми</span>
            <b>{netValid ? fmtAmount(r.net, settings.rate_unit) : '—'}</b>
          </div>
          <div>
            <span className="muted">Руб</span>
            <b>{netValid ? fmtMoney(r.rub, settings.rate_unit) : '—'}</b>
          </div>
          <div>
            <span className="muted">Грн</span>
            <b>{netValid ? fmtMoney(r.uah, settings.rate_unit) : '—'}</b>
          </div>
          <div>
            <span className="muted">$</span>
            <b>{netValid ? fmtUsd(r.usd, settings) : '—'}</b>
          </div>
        </div>

        {!netValid && (
          <p className="modal-warn">Чистыми должно быть больше 0 и не больше {fmtAmount(netCap, settings.rate_unit)} (вся доступная сумма).</p>
        )}
        {netValid && isPartial && (
          <p className="modal-hint">
            Продаём часть: «Грязными» уменьшится на {fmtAmount(soldGross, settings.rate_unit)}, остаток{' '}
            {fmtAmount(remainingGross, settings.rate_unit)} ({fmtAmount(remainingR.net, settings.rate_unit)} чистыми)
            останется доступен для следующей продажи. Запись попадёт в «Историю продаж».
          </p>
        )}
        {netValid && !isPartial && (
          <p className="modal-hint">После подтверждения «Грязными» станет 0, а продажа попадёт в «Историю продаж».</p>
        )}
        {!Number(settings.rate) && (
          <p className="modal-warn">Курс игры не задан: руб, грн и $ в истории сохранятся нулевыми.</p>
        )}

        <input
          placeholder="Комментарий (необязательно)"
          value={note}
          maxLength={1000}
          onChange={(e) => setNote(e.target.value)}
        />

        <div
          className={`dropzone ${drag ? 'drag' : ''}`}
          role="button"
          tabIndex={0}
          onClick={() => inputRef.current?.click()}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            addFiles(e.dataTransfer.files);
          }}
        >
          <div className="dz-title">Скриншоты и файлы · необязательно</div>
          <div className="muted">
            Вставьте из буфера (Ctrl+V), перетащите сюда или нажмите, чтобы выбрать · {items.length}/{MAX_FILES}
          </div>
          <input
            ref={inputRef}
            type="file"
            multiple
            hidden
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = '';
            }}
          />
        </div>

        {items.length > 0 && (
          <div className="thumbs">
            {items.map((it) => (
              <div className="thumb" key={it.id} title={`${it.file.name} · ${fmtSize(it.file.size)}`}>
                {it.url ? (
                  <img src={it.url} alt={it.file.name} />
                ) : (
                  <div className="file-ico">{(it.file.name.split('.').pop() || 'файл').slice(0, 5).toUpperCase()}</div>
                )}
                <div className="thumb-name">{it.file.name}</div>
                <button type="button" className="thumb-x" onClick={() => removeItem(it.id)} aria-label="Убрать файл">
                  ×
                </button>
              </div>
            ))}
          </div>
        )}

        {error && <div className="error">{error}</div>}

        <div className="modal-actions">
          <button type="button" className="ghost" onClick={onClose} disabled={busy}>
            Отмена
          </button>
          <button type="button" className="btn-sold big" onClick={confirmSale} disabled={busy || !netValid}>
            {busy ? 'Сохраняю…' : '✓ Подтвердить продажу'}
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
