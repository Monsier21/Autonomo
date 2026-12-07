import React, { useState } from 'react';
import { api } from '../api.js';

// Вкладки игр: обычный режим (избранные идут первыми, со звёздочкой) и режим «Порядок»:
// перетаскивание за ⋮⋮ (мышь и касание) и звёздочка «избранное». Сохраняется кнопкой «Готово».
export default function GameTabs({ games, favs, hrefFor, activeGame, onSaved }) {
  const [edit, setEdit] = useState(false);
  const [order, setOrder] = useState([]);
  const [favSet, setFavSet] = useState(new Set());
  const [dragging, setDragging] = useState(null);
  const [saving, setSaving] = useState(false);

  const start = () => {
    setOrder(games.slice());
    setFavSet(new Set(favs));
    setEdit(true);
  };

  const done = async () => {
    setSaving(true);
    try {
      const finalOrder = [...order.filter((g) => favSet.has(g)), ...order.filter((g) => !favSet.has(g))];
      await api.saveGameLayout(finalOrder, [...favSet]);
      setEdit(false);
      await onSaved();
    } catch (err) {
      alert(err.message);
    } finally {
      setSaving(false);
    }
  };

  const toggleFav = (g) => {
    const next = new Set(favSet);
    if (next.has(g)) next.delete(g);
    else next.add(g);
    // игра встаёт на границу «избранные / остальные»
    const rest = order.filter((x) => x !== g);
    setOrder([...rest.filter((x) => next.has(x)), g, ...rest.filter((x) => !next.has(x))]);
    setFavSet(next);
  };

  const onMove = (g) => (e) => {
    if (dragging !== g) return;
    const el = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-game]');
    if (!el) return;
    const target = el.getAttribute('data-game');
    // переставлять можно только внутри своей группы (избранные / остальные)
    if (target === g || favSet.has(target) !== favSet.has(g)) return;
    setOrder((o) => {
      const a = o.slice();
      a.splice(o.indexOf(g), 1);
      a.splice(o.indexOf(target), 0, g);
      return a;
    });
  };

  if (!edit) {
    return (
      <>
        {games.map((g) => (
          <a key={g} href={hrefFor(g)} className={g === activeGame ? 'active' : ''}>
            {favs.includes(g) && <span className="fav-star" aria-hidden="true">★</span>}
            {g}
          </a>
        ))}
        <button type="button" className="tab-edit-btn" onClick={start} title="Порядок вкладок и избранное" aria-label="Порядок вкладок и избранное">
          ⇅
        </button>
      </>
    );
  }

  return (
    <>
      {order.map((g) => (
        <div key={g} data-game={g} className={`tab-edit-item ${dragging === g ? 'dragging' : ''}`}>
          <span
            className="drag-handle"
            title="Перетащите"
            onPointerDown={(e) => {
              e.preventDefault();
              e.currentTarget.setPointerCapture(e.pointerId);
              setDragging(g);
            }}
            onPointerMove={onMove(g)}
            onPointerUp={() => setDragging(null)}
            onPointerCancel={() => setDragging(null)}
          >
            ⋮⋮
          </span>
          <span className="tab-edit-name">{g}</span>
          <button
            type="button"
            className={`star-btn ${favSet.has(g) ? 'on' : ''}`}
            onClick={() => toggleFav(g)}
            aria-label={favSet.has(g) ? 'Убрать из избранного' : 'В избранное'}
            title={favSet.has(g) ? 'Убрать из избранного' : 'В избранное'}
          >
            {favSet.has(g) ? '★' : '☆'}
          </button>
        </div>
      ))}
      <button type="button" className="tab-edit-done" onClick={done} disabled={saving}>Готово</button>
      <div className="tab-edit-hint muted">Тяните за ⋮⋮, чтобы поменять порядок. Звёздочка - избранные, они идут первыми.</div>
    </>
  );
}
