import React, { useState } from 'react';
import { api } from '../api.js';

import { tr } from '../i18n';
// Game tabs: normal mode (favorites first, with a star) and "Order" mode:
// dragging by ⋮⋮ (mouse and touch) and the "favorite" star. Saved with the "Done" button.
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
    // the game lands on the border "favorites / others"
    const rest = order.filter((x) => x !== g);
    setOrder([...rest.filter((x) => next.has(x)), g, ...rest.filter((x) => !next.has(x))]);
    setFavSet(next);
  };

  const onMove = (g) => (e) => {
    if (dragging !== g) return;
    const el = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-game]');
    if (!el) return;
    const target = el.getAttribute('data-game');
    // reordering is possible only inside one's own group (favorites / others)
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
        <button type="button" className="tab-edit-btn" onClick={start} title={tr("GameTabs.tab_order_and_favorites")} aria-label={tr("GameTabs.tab_order_and_favorites")}>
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
            title={tr("GameTabs.drag")}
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
            aria-label={favSet.has(g) ? tr("GameTabs.remove_from_favorites") : tr("GameTabs.add_to_favorites")}
            title={favSet.has(g) ? tr("GameTabs.remove_from_favorites") : tr("GameTabs.add_to_favorites")}
          >
            {favSet.has(g) ? '★' : '☆'}
          </button>
        </div>
      ))}
      <button type="button" className="tab-edit-done" onClick={done} disabled={saving}>{tr("GameTabs.done")}</button>
      <div className="tab-edit-hint muted">{tr("GameTabs.drag_by_to_change_the")}</div>
    </>
  );
}
