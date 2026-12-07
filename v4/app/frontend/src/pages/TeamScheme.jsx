import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';

// Живая схема команды агентов: обновляется каждые 5 с (статус ПК) и 15 с (ИИ-агенты).
// Цвета: зелёный - работает, синий - занят сейчас, жёлтый - нужно внимание, красный - проблема, серый - выключен/нет данных.
const GAME_TITLES = { rf: 'RF Online', vampir: 'Vampir', l2m: 'Lineage2M' };
const LEVEL = { off: 'выкл', watch: 'наблюдает', suggest: 'спрашивает вас', learn: 'учится', auto: 'сам' };
const mmss = (s) => `${Math.floor((s || 0) / 60)}:${String(Math.round((s || 0) % 60)).padStart(2, '0')}`;

const ago = (iso) => {
  if (!iso) return '';
  const t = typeof iso === 'number' ? iso : Date.parse(iso);
  if (!t) return '';
  const m = Math.round((Date.now() - t) / 60000);
  return m < 1 ? 'только что' : m < 60 ? `${m} мин назад` : m < 1440 ? `${Math.round(m / 60)} ч назад` : `${Math.round(m / 1440)} дн назад`;
};

function Node({ x, y, w = 200, h = 62, title, line, color }) {
  return (
    <g transform={`translate(${x},${y})`}>
      <rect width={w} height={h} rx="10" className={`ts-node ts-${color}`} />
      <text x="12" y="24" className="ts-title">{title}</text>
      <text x="12" y="46" className="ts-line">{String(line || '').slice(0, 34)}</text>
    </g>
  );
}

const Edge = ({ x1, y1, x2, y2, live }) => <line x1={x1} y1={y1} x2={x2} y2={y2} className={live ? 'ts-edge live' : 'ts-edge'} />;

export default function TeamScheme({ st }) {
  const [agents, setAgents] = useState([]);
  const [sb, setSb] = useState(null);
  useEffect(() => {
    let alive = true;
    const get = () => api.scoreboard().then((r) => alive && setSb(r)).catch(() => {});
    get();
    const t = setInterval(get, 60000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  const load = useCallback(async () => {
    try {
      setAgents(await api.aiAgents());
    } catch {
      /* позже */
    }
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  const h = st?.health || {};
  const t = h.team || {};
  const online = !!st?.online;
  const stale = h.at && Date.now() - h.at > 5 * 60 * 1000;
  const state = st?.state || '';
  const busy = state.startsWith('busy:') ? state.slice(5) : t.busy || '';
  const lv = Object.fromEntries(agents.map((a) => [a.agent, a]));
  const ai = (name) => lv[name] || {};

  // --- узлы
  const disp = !online
    ? { color: 'red', line: 'агент выключен' }
    : state.startsWith('pause:')
      ? { color: 'yellow', line: `«я играю» до ${state.slice(6)}` }
      : busy
        ? { color: 'blue', line: `занят: ${busy}` }
        : { color: 'green', line: 'ждёт команд' };

  const games = ['rf', 'vampir', 'l2m'].map((g) => {
    const n = t.windows?.[g];
    const miss = t.watch_missing?.[g] || [];
    const maint = (t.scout?.maintenance || []).some((m) => String(m).toLowerCase().startsWith(g.slice(0, 2)));
    const active = busy === g || ['full', 'check', 'diamonds', 'collect', 'offline_send'].includes(busy);
    return {
      g,
      color: maint ? 'yellow' : active ? 'blue' : n == null ? 'grey' : miss.length ? 'yellow' : n > 0 ? 'green' : 'grey',
      line: maint ? 'техработы' : n == null ? 'нет данных' : `окон ${n}` + (miss.length ? `, нет: ${miss.slice(0, 2).join(', ')}` : ''),
    };
  });

  const op = ai('operator');
  const col = ai('collector');
  const off = ai('offline');
  const fixer = ai('fixer');
  const tester = t.tester || {};
  const analyst = t.analyst || {};
  const pred = t.predictor || {};
  const crew = t.crew || {};
  const sd = t.safedel || {};
  const aiOk = h.ai === 'готов';
  const nodesAi = [
    { title: 'Оператор', color: op.level === 'off' ? 'grey' : op.unchecked ? 'yellow' : 'green',
      line: `${LEVEL[op.level] || '—'}` + (op.unchecked ? ` · ждут ответа ${op.unchecked}` : ` · выучено ${op.learned || 0}`) },
    { title: 'Ремонтник якорей', color: t.fixer?.pending ? 'yellow' : fixer.level === 'off' ? 'grey' : 'green',
      line: t.fixer?.pending ? `ждёт «Принять»: ${t.fixer.pending}` : 'картинки в порядке' },
    { title: 'Тестировщик', color: tester.bad || tester.text_bad || tester.reh_bad ? 'red' : tester.total ? 'green' : 'grey',
      line: tester.total ? [`экраны ${tester.total - (tester.bad || 0)}/${tester.total}`,
        tester.text_total ? `текст ${tester.text_total - (tester.text_bad || 0)}/${tester.text_total}` : null,
        tester.reh_total ? `репетиции ${tester.reh_total - (tester.reh_bad || 0)}/${tester.reh_total}` : null]
        .filter(Boolean).join(' · ') : 'копит экраны' },
    { title: 'Разбор сбоев', color: analyst.warnings ? 'yellow' : analyst.at ? 'green' : 'grey',
      line: analyst.at ? (analyst.warnings ? `${analyst.run}: ${analyst.warnings} предупр.` : `${analyst.run}: чисто`) : 'ждёт прогона' },
    { title: 'Предсказатель', color: pred.warnings ? 'yellow' : pred.at ? 'green' : 'grey',
      line: pred.at ? (pred.warnings ? `предупреждений ${pred.warnings}` : 'рисков не видно') : 'раз в сутки' },
    { title: 'Разведчик', color: (t.scout?.maintenance || []).length ? 'yellow' : 'green',
      line: (t.scout?.maintenance || []).length ? `техработы: ${t.scout.maintenance.join(', ')}`
        : t.scout?.last ? `проверил ${t.scout.last.at}: ${t.scout.last.new ? `новых ${t.scout.last.new}` : 'нового нет'}` : 'техработ нет' },
    { title: 'Сборщик наград', color: busy === 'collect' ? 'blue' : col.level === 'off' ? 'grey' : 'green',
      line: busy === 'collect' ? 'собирает награды' : `${col.level === 'auto' ? 'сам' : col.level === 'off' ? 'выкл' : 'учится'}`
        + (t.collector?.last ? ` · сбор ${String(t.collector.last).slice(5).split('-').reverse().join('.')}` : ' · ещё не собирал') },
    { title: 'Разборщик логов', color: !crew.reader_at ? 'grey' : crew.reader_keys ? 'yellow' : 'green',
      line: crew.reader_at ? `${crew.reader_at.slice(5)} · замечаний ${crew.reader_keys || 0}` : 'ждёт прогона' },
    { title: 'Кладовщик', color: crew.stock ? 'green' : 'grey',
      line: crew.stock ? `аккаунтов ${crew.stock}${crew.stock_at ? ` · ${crew.stock_at.slice(5, 16)}` : ''}` : 'ждёт разбора сумки' },
    { title: 'Сверщик времени', color: crew.time ? 'green' : 'grey', line: crew.time || 'нет данных' },
    { title: 'Офлайн-кач', color: busy === 'offline_send' ? 'blue' : off.level === 'off' ? 'grey' : 'green',
      line: busy === 'offline_send' ? 'отправляет окна в офлайн'
        : `в офлайне: ${t.offline?.n ?? '—'}${t.offline_last ? ` · ${t.offline_last.at} ${t.offline_last.text}` : ''}` },
  ];
  const lf = sb?.last_full;
  const wk = sb?.week_full;
  const gpu = h.gpu || {};
  const warn = h.reboot_pending || gpu.temp >= 85 || h.ram >= 92 || (h.disk_free_gb != null && h.disk_free_gb < 10);
  const nodesSvc = [
    { title: 'Сторож ПК', color: stale ? 'grey' : warn ? 'yellow' : 'green',
      line: gpu.temp != null ? `GPU ${Math.round(gpu.temp)}° · ${Math.round(gpu.power || 0)} Вт · RAM ${Math.round(h.ram || 0)}%` : 'нет данных' },
    { title: 'Нейросеть (Ollama)', color: aiOk ? 'green' : h.ai ? 'red' : 'grey', line: h.ai || 'нет данных' },
    { title: 'Секретарь', color: 'green', line: t.quiet ? `тихие часы · в сводке ${t.queue || 0}` : `в сводке ${t.queue || 0}` },
    { title: 'Бэкап базы', color: t.backup ? 'green' : 'yellow', line: t.backup ? t.backup.slice(0, 16) : 'ещё не было' },
    { title: 'Деплоер', color: !t.deploy?.at ? 'grey' : t.deploy.ok ? 'green' : 'red',
      line: t.deploy?.at ? `${t.deploy.at.slice(5).replace('-', '.')} · ${t.deploy.ok ? 'обновлено' : 'сбой, откатил'}` : 'обновлений не было' },
    { title: 'Охранник удаления', color: sd.on === false ? 'red' : sd.n ? 'green' : 'green',
      line: sd.on === false ? 'ВЫКЛЮЧЕН (delete = off)' : `журнал: ${sd.n || 0} зап.${sd.last ? ` · ${sd.last.slice(5, 16)}` : ''}` },
    { title: 'Табло качества', color: !lf ? 'grey' : wk && lf.guesses > (wk.guesses || 0) * 1.2 ? 'yellow' : 'green',
      line: lf ? `цикл ${mmss(lf.secs)} · угадываний ${lf.guesses}` : 'ждёт полного цикла' },
  ];

  // --- раскладка (viewBox 1000 x 520)
  const W = 1000;
  const top = { x: 400, y: 20 };
  const gx = [130, 400, 670];
  const col4 = (i) => 20 + (i % 4) * 245;
  const row = (y0, i) => y0 + Math.floor(i / 4) * 72;
  const aiRows = Math.ceil(nodesAi.length / 4);
  const svcY = 255 + aiRows * 72 + 20;
  const H = svcY + Math.ceil(nodesSvc.length / 4) * 72 + 40;
  return (
    <div className="card team-scheme">
      <h3>Схема команды агентов · вживую</h3>
      <div className="muted ts-legend">
        <span className="ts-dot ts-green" /> работает <span className="ts-dot ts-blue" /> занят сейчас{' '}
        <span className="ts-dot ts-yellow" /> нужно внимание <span className="ts-dot ts-red" /> проблема{' '}
        <span className="ts-dot ts-grey" /> выкл/нет данных · {h.at ? `ПК: ${ago(h.at)}` : 'ПК ещё не присылал данные'}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="ts-svg" role="img" aria-label="Схема команды агентов">
        {/* диспетчер -> игры */}
        {gx.map((x, i) => (
          <Edge key={i} x1={top.x + 100} y1={top.y + 62} x2={x + 100} y2={130} live={games[i].color === 'blue'} />
        ))}
        {/* диспетчер -> ИИ и службы */}
        <Edge x1={top.x + 100} y1={top.y + 62} x2={500} y2={250} live={false} />
        <Node x={top.x} y={top.y} title="Диспетчер (агент v3)" line={disp.line} color={disp.color} />
        {games.map((g, i) => (
          <Node key={g.g} x={gx[i]} y={130} title={GAME_TITLES[g.g]} line={g.line} color={g.color} />
        ))}
        <text x="20" y="245" className="ts-group">ИИ-агенты</text>
        {nodesAi.map((n, i) => (
          <Node key={n.title} x={col4(i)} y={row(255, i)} w={235} title={n.title} line={n.line} color={n.color} />
        ))}
        <text x="20" y={svcY - 10} className="ts-group">Службы</text>
        {nodesSvc.map((n, i) => (
          <Node key={n.title} x={col4(i)} y={row(svcY, i)} w={235} title={n.title} line={n.line} color={n.color} />
        ))}
        <text x="20" y={H - 10} className="ts-foot">Обновляется каждые 5 с · данные агента приходят раз в минуту и в начале/конце каждого прогона</text>
      </svg>
    </div>
  );
}
