import React from 'react';
import { IconExternal, IconMegaphone } from '../components/Icons.jsx';
import feed from '../data/announcements.json';
import './announcements.css';

// Official publisher announcement boards. The addresses are taken from the official sites themselves
// (AION 2 and Lineage2M: links from the NC site navigation; RAVEN2 and RF Online Next: the official Netmarble forum).
const SOURCES = [
  {
    game: 'AION 2',
    publisher: 'NC',
    links: [
      { label: 'Объявления', url: 'https://aion2.plaync.com/en-us/board/notice/list' },
      { label: 'Обновления', url: 'https://aion2.plaync.com/en-us/board/update/list' },
    ],
  },
  {
    game: 'Lineage2M',
    publisher: 'NC · NA/EU',
    links: [
      { label: 'Объявления', url: 'https://lineage2m.plaync.com/naeu/board/notice/list' },
      { label: 'Обновления', url: 'https://lineage2m.plaync.com/naeu/board/update/list' },
    ],
  },
  {
    game: 'RAVEN2',
    publisher: 'Netmarble',
    links: [{ label: 'Объявления', url: 'https://forum.netmarble.com/raven2_gb/list/27/1' }],
  },
  {
    game: 'RF Online Next',
    publisher: 'Netmarble',
    links: [{ label: 'Объявления', url: 'https://forum.netmarble.com/rfonlinenext_gl/list/13/1' }],
  },
];

const TYPES = {
  server: 'Новый сервер',
  release: 'Релиз',
  other: 'Другое',
};

const MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];

// 'YYYY-MM-DD' -> local date without a time zone shift
const parseDay = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || '');
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
};

const daysLeft = (d) => {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((d - today) / 86400000);
};

const leftLabel = (n) => {
  if (n === 0) return 'сегодня';
  if (n === 1) return 'завтра';
  return `через ${n} дн.`;
};

function SourceCard({ s }) {
  return (
    <div className="card ann-source">
      <div>
        <div className="ann-game">{s.game}</div>
        <div className="muted">{s.publisher}</div>
      </div>
      <div className="ann-links">
        {s.links.map((l) => (
          <a key={l.url} className="ann-link" href={l.url} target="_blank" rel="noopener noreferrer">
            {l.label} <IconExternal />
          </a>
        ))}
      </div>
    </div>
  );
}

function Item({ it }) {
  const d = parseDay(it.date);
  return (
    <div className="card ann-item">
      <div className="ann-date">
        {d ? (
          <>
            <b>{d.getDate()}</b>
            <span>{MONTHS[d.getMonth()]}</span>
          </>
        ) : (
          <span>дата не объявлена</span>
        )}
      </div>
      <div className="ann-body">
        <div className="ann-top">
          <span className={`ann-pill ${it.type || 'other'}`}>{TYPES[it.type] || TYPES.other}</span>
          <span className="muted">{it.game}</span>
          {d && <span className="muted">· {leftLabel(daysLeft(d))}</span>}
        </div>
        <div className="ann-title">{it.title}</div>
        {it.summary && <div className="muted">{it.summary}</div>}
        <a className="ann-link" href={it.source_url} target="_blank" rel="noopener noreferrer">
          Источник: {it.source_name} <IconExternal />
        </a>
      </div>
    </div>
  );
}

export default function Announcements() {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  // Show only entries with an official link; hide past dates
  const items = (feed.items || [])
    .filter((it) => it.source_url && it.source_name)
    .filter((it) => {
      const d = parseDay(it.date);
      return !d || d >= today;
    })
    .sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'));

  return (
    <>
      <div className="card ann-head">
        <div className="ann-icon">
          <IconMegaphone />
        </div>
        <div>
          <h2>Анонсы</h2>
          <div className="muted">
            Открытие серверов и релизы MMORPG. Показываю только то, что подтверждено на официальных сайтах
            издателей, с датой и ссылкой на источник.
            {feed.checked_at ? ` Лента проверена: ${feed.checked_at}.` : ''}
          </div>
        </div>
      </div>

      {items.length > 0 ? (
        <div className="ann-list">
          {items.map((it, i) => (
            <Item key={`${it.source_url}-${i}`} it={it} />
          ))}
        </div>
      ) : (
        <div className="card ann-empty">
          <b>Подтверждённых анонсов в ленте пока нет.</b>
          <div className="muted">
            Официальные доски объявлений издателей подгружают список скриптами, поэтому автоматически прочитать
            оттуда даты не получилось, а непроверенную информацию я не показываю. Свежие объявления открываются по
            ссылкам ниже. Подтверждённые записи (дата и официальная ссылка) добавляются в файл{' '}
            <code>frontend/src/data/announcements.json</code>.
          </div>
        </div>
      )}

      <h3 className="ann-sub">Официальные источники</h3>
      <div className="ann-grid">
        {SOURCES.map((s) => (
          <SourceCard key={s.game} s={s} />
        ))}
      </div>
    </>
  );
}
