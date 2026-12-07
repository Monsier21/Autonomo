import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api.js';
import './agent.css';
import TeamScheme from './TeamScheme.jsx';

// "PC" page: the v3 agent on the computer - status, commands and the feed of runs with screenshots.
const KINDS = [
  { kind: 'check', label: 'Проверить игры', hint: 'работающие окна не трогаются, чинятся только упавшие' },
  { kind: 'full', label: 'Полный цикл', hint: 'RF, Vampir, Lineage2M с нуля' },
  { kind: 'rf', label: 'Только RF' },
  { kind: 'vampir', label: 'Только Vampir' },
  { kind: 'l2m', label: 'Только Lineage2M' },
  { kind: 'offline_send', label: '💤 Все окна - в офлайн', hint: 'агент сам отправит открытые окна в офлайн-кач с точным временем из игры' },
  { kind: 'collect', label: '🎁 Собрать награды', hint: 'события, почта, достижения, разрешённые покупки - во всех окнах' },
];
const TITLES = { offline_send: 'Окна в офлайн', collect: 'Сбор наград', full: 'Полный цикл', check: 'Проверка', rf: 'RF', vampir: 'Vampir', l2m: 'Lineage2M', diamonds: 'Алмазы', watchdog: 'Сторож',
  pause1: 'Я играю 1 ч', pause2: 'Я играю 2 ч', pause4: 'Я играю 4 ч', resume: 'Снять паузу', stop: 'Стоп' };
const fmt = (d) => (d ? new Date(d).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '');
const pad = (n) => String(n).padStart(2, '0');
// Short for the list: "18:15" today, "yesterday 18:15", otherwise "25.11 18:15"
const when = (d) => {
  if (!d) return '';
  const t = new Date(d);
  const now = new Date();
  const hm = `${pad(t.getHours())}:${pad(t.getMinutes())}`;
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(t)) / 86400000);
  if (diff === 0) return hm;
  if (diff === 1) return `вчера ${hm}`;
  return `${pad(t.getDate())}.${pad(t.getMonth() + 1)} ${hm}`;
};
const SOURCES = { 'ежедневно после сброса': '🎁 ежедневно', 'по кнопке из приложения': '📱 из приложения', 'утренний автозапуск': '🌅 автозапуск', 'сторож': '🛡 сторож', 'вручную': '🖥 с ПК' };
const src = (s) => SOURCES[s] || s || '';
const memo = { st: null, runs: null };
// PC watchdog: one line about the computer's health (graphics card, memory, disk, Windows Update)
const healthText = (h) => {
  const parts = [];
  if (h.gpu) parts.push(`видеокарта ${h.gpu.pstate} · ${Math.round(h.gpu.temp || 0)} °C · ${Math.round(h.gpu.power || 0)} Вт`);
  if (h.ram != null) parts.push(`память ${Math.round(h.ram)}%`);
  if (h.disk_free_gb != null) parts.push(`диск ${Math.round(h.disk_free_gb)} ГБ свободно`);
  return parts.join(' · ');
};
const healthWarn = (h) => {
  const w = [];
  if (h.reboot_pending) w.push('Windows ждёт перезагрузку');
  if (h.gpu && h.gpu.temp >= 85) w.push('видеокарта горячая');
  if (h.ram >= 92) w.push('мало оперативной памяти');
  if (h.disk_free_gb != null && h.disk_free_gb < 10) w.push('мало места на диске');
  if (h.gpu && h.gpu.pstate === 'P0' && h.game_windows === 0 && (h.gpu.util || 0) < 5) w.push('видеокарта не сбрасывает частоты');
  return w;
}; // last state - when the tab is reopened without "…" and jumps

// ---------- Local AI agents: trust level and review of their decisions (they learn from your ratings) ----------
const AI_NAMES = { offline: 'Офлайн-кач: закрытые окна', operator: 'Оператор: незнакомые экраны', fixer: 'Ремонтник якорей (после обновлений игр)', scout: 'Разведчик: техработы игр', collector: 'Сборщик наград',  };
const AI_LEVELS = [
  ['off', 'Выкл'],
  ['watch', 'Наблюдает'],
  ['suggest', 'Предлагает'],
  ['auto', 'Сам'],
];
const AI_HINT = {
  off: 'не работает',
  watch: 'только записывает, что сделал бы',
  suggest: 'ждёт вашего «верно», потом делает сам',
  auto: 'действует сам, вы проверяете потом',
};
const STATUS_TEXT = { new: 'не проверено', right: '✓ верно', wrong: '✗ неверно', fixed: '✏ исправлено' };

function AiDecision({ d, onDone }) {
  const [fix, setFix] = useState(false);
  const [action, setAction] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const judge = async (status, extra = {}) => {
    setBusy(true);
    try {
      await api.aiJudge(d.id, { status, ...extra });
      onDone();
    } finally {
      setBusy(false);
    }
  };
  const a = d.answer || {};
  return (
    <div className={`ai-dec ai-${d.status}`}>
      <div className="ai-dec-head">
        <b>{AI_NAMES[d.agent] || d.agent}</b>
        <span className="muted"> · {new Date(d.created_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>
        <span className="muted"> · {STATUS_TEXT[d.status] || d.status}</span>
      </div>
      {d.image && <img src={`data:image/jpeg;base64,${d.image}`} alt="" />}
      {d.question && <div className="ai-q muted">{String(d.question).slice(0, 300)}</div>}
      <div className="ai-a">
        → <b>{a.action || 'ответ не распознан'}</b>
        {a.args && Object.keys(a.args).length > 0 && <span className="muted"> {JSON.stringify(a.args)}</span>}
        {a.why && <div className="muted">почему: {a.why}</div>}
        {d.note && <div className="muted">{d.note}</div>}
      </div>
      {d.status === 'new' && Array.isArray(a.options) && (
        <div className="ai-ask">
          <div><b>🙋 Агент ждёт вашего ответа - что сделать?</b></div>
          <input className="ai-note" placeholder="комментарий (необязательно): почему так" value={note}
            onChange={(e) => setNote(e.target.value)} maxLength={200} />
          {a.options.map((o) => (
            <button
              key={o.id}
              className={o.id === a.suggested ? '' : 'ghost'}
              disabled={busy}
              onClick={() =>
                o.id === a.suggested ? judge('right', { note: note.trim() || null })
                  : judge('fixed', { correction: { action: o.action, args: o.args || {} }, note: note.trim() || null })
              }
            >
              {o.label}
              {o.id === a.suggested ? ' (советует ИИ)' : ''}
            </button>
          ))}
        </div>
      )}
      {d.status === 'new' && !Array.isArray(a.options) && !fix && (
        <div className="ai-btns">
          <button disabled={busy} onClick={() => judge('right')}>✓ Верно</button>
          <button className="ghost" disabled={busy} onClick={() => setFix(true)}>✗ Неверно / исправить</button>
        </div>
      )}
      {fix && (
        <div className="ai-fix">
          <input placeholder="правильное действие (если знаете), например click_text" value={action} onChange={(e) => setAction(e.target.value)} />
          <input placeholder="комментарий для агента: что было не так" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="ai-btns">
            <button
              disabled={busy}
              onClick={() =>
                action.trim()
                  ? judge('fixed', { correction: { action: action.trim(), args: a.args || {} }, note: note || null })
                  : judge('wrong', { note: note || null })
              }
            >
              Сохранить
            </button>
            <button className="ghost" onClick={() => setFix(false)}>Отмена</button>
          </div>
        </div>
      )}
    </div>
  );
}


// An agent decision in one line; a tap - the full card with the picture and buttons
function DecisionRow({ d, onDone }) {
  const [open, setOpen] = useState(false);
  const a = d.answer || {};
  const q = String(d.question || '').split('\n')[0];
  if (open) {
    return (
      <div className="dec-open">
        <AiDecision d={d} onDone={onDone} />
        <button className="ghost dec-close" onClick={() => setOpen(false)}>свернуть</button>
      </div>
    );
  }
  return (
    <button type="button" className={`dec-row dec-${d.status}`} onClick={() => setOpen(true)}>
      <span className="dec-time">{when(d.created_at)}</span>
      <span className="dec-text">
        <b>{(AI_NAMES[d.agent] || d.agent).split(':')[0]}</b> {q.slice(0, 90)}
      </span>
      <span className="dec-act">{a.action || '?'}</span>
    </button>
  );
}

// ---------- Reward Collector: skills per game (a mode for each skill: Off / Learning / Auto) ----------
const SKILL_STATUS = { ready: ['chip-ok', 'готов'], learn: ['chip-sleep', 'собран'], record: ['chip-mute', 'нужна запись'] };
const SKILL_GAMES = [['rf', 'RF Online'], ['vampir', 'Vampir'], ['l2m', 'Lineage2M']];
const SKILL_MODES = [['off', 'Выкл'], ['learn', 'Учится'], ['auto', 'Сам']];

function CollectorSkills() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState('');
  const load = useCallback(async () => {
    try { setRows(await api.collectorSkills()); } catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const modeOf = (r) => (r.status === 'record' ? 'off' : r.mode || 'learn');
  const setMode = async (r, mode) => {
    if (r.status === 'record' || modeOf(r) === mode) return;
    setRows((x) => x.map((y) => (y.game === r.game && y.skill === r.skill ? { ...y, mode } : y)));
    try { await api.collectorSkillSet({ game: r.game, skill: r.skill, mode }); } catch (e) { setErr(e.message); load(); }
  };
  const setAll = async (gid, mode) => {
    for (const r of rows.filter((y) => y.game === gid && y.status !== 'record')) await setMode(r, mode);
  };
  return (
    <div className="card skills">
      <div className="sec-head"><h3>🎁 Сборщик наград: навыки</h3></div>
      {err && <div className="error">{err}</div>}
      {!rows.length && <div className="muted">Список появится после первого запуска агента (он сам пришлёт навыки).</div>}
      {SKILL_GAMES.map(([gid, title]) => {
        const list = rows.filter((r) => r.game === gid);
        if (!list.length) return null;
        const cnt = (m) => list.filter((r) => modeOf(r) === m).length;
        return (
          <details key={gid} className="pc-game" open>
            <summary>
              <b>{title}</b>
              <span className="muted">Сам {cnt('auto')} · Учится {cnt('learn')} · Выкл {cnt('off')}</span>
            </summary>
            <div className="skill-bulk">
              Всем в игре:{' '}
              {SKILL_MODES.map(([m, t]) => (
                <button key={m} className="mode-btn" onClick={() => setAll(gid, m)}>{t}</button>
              ))}
            </div>
            {list.map((r) => {
              const [cls, text] = SKILL_STATUS[r.status] || SKILL_STATUS.learn;
              const cur = modeOf(r);
              return (
                <div key={r.skill} className={`skill-row ${r.status === 'record' ? 'dim' : ''}`}>
                  <span className="skill-title">{r.title}</span>
                  {r.status === 'record' ? <span className={`chip ${cls}`}>{text}</span> : <span className="skill-modes">
                    {SKILL_MODES.map(([m, t]) => (
                      <button
                        key={m}
                        className={`mode-btn mode-${m} ${cur === m ? 'active' : ''}`}
                        disabled={r.status === 'record'}
                        onClick={() => setMode(r, m)}
                      >{t}</button>
                    ))}
                  </span>}
                </div>
              );
            })}
          </details>
        );
      })}
      <details className="hint" open>
        <summary>ⓘ Как это работает</summary>
        <div className="muted">
          <b>Выкл</b> - навык пропускается. <b>Учится</b> - агент делает его только когда вы запускаете сбор вручную и
          спрашивает в приложении про каждое новое действие; после двух ваших «да» действие считается выученным.
          <b> Сам</b> - выученное агент делает сам, и только такие навыки идут по расписанию (после сброса, когда вас нет за ПК).
          Когда все действия навыка выучены, переключайте его в «Сам». «Нужна запись» - покажите навык один раз:
          трей → «Записать сценарий показом».
        </div>
      </details>
    </div>
  );
}

// ---------- Scenario builder: what the morning / auto-collect and manual collect do (turn off a game or a single skill) ----------
const SCEN_MODES = [
  ['morning', 'Утро и авто-сбор', 'Утренний запуск после включения ПК и сбор по расписанию (без вас)'],
  ['collect', 'Ручной сбор', 'Кнопка «Собрать награды» и «Прогнать» выбранных окон'],
];

function Scenarios() {
  const [mode, setMode] = useState('morning');
  const [cfg, setCfg] = useState(null);
  const [skills, setSkills] = useState([]);
  const [err, setErr] = useState('');
  useEffect(() => {
    (async () => {
      try { setCfg(await api.scenarios()); setSkills(await api.collectorSkills()); } catch (e) { setErr(e.message); }
    })();
  }, []);
  if (!cfg) return <div className="card"><div className="muted">{err || 'Загрузка...'}</div></div>;
  const cur = { games_off: [], skills_off: [], game_order: [], ...(cfg[mode] || {}) };
  const order = [...cur.game_order.filter((g) => SKILL_GAMES.some((x) => x[0] === g)), ...SKILL_GAMES.map((x) => x[0]).filter((g) => !cur.game_order.includes(g))];
  const move = (gid, d) => {
    const i = order.indexOf(gid);
    const j = i + d;
    if (j < 0 || j >= order.length) return;
    const o = [...order];
    [o[i], o[j]] = [o[j], o[i]];
    save({ ...cur, game_order: o });
  };
  const save = async (next) => {
    const prev = cfg;
    setCfg({ ...cfg, [mode]: next });
    try { await api.scenarioSet({ mode, ...next }); setErr(''); } catch (e) { setErr(e.message); setCfg(prev); }
  };
  const toggleGame = (gid) => save({ ...cur, games_off: cur.games_off.includes(gid) ? cur.games_off.filter((x) => x !== gid) : [...cur.games_off, gid] });
  const toggleSkill = (key) => save({ ...cur, skills_off: cur.skills_off.includes(key) ? cur.skills_off.filter((x) => x !== key) : [...cur.skills_off, key] });
  return (
    <div className="card skills">
      <div className="sec-head"><h3>🧩 Сценарии</h3></div>
      {err && <div className="error">{err}</div>}
      <div className="seg">
        {SCEN_MODES.map(([id, t]) => <button key={id} className={mode === id ? 'on' : ''} onClick={() => setMode(id)}>{t}</button>)}
      </div>
      <div className="muted" style={{ margin: '6px 0 10px' }}>{SCEN_MODES.find((m) => m[0] === mode)[2]}. Изменения действуют сразу, перезапуск агента не нужен.</div>
      {order.map((gid) => [gid, SKILL_GAMES.find((x) => x[0] === gid)[1]]).map(([gid, title], idx) => {
        const gameOn = !cur.games_off.includes(gid);
        const list = skills.filter((r) => r.game === gid && !String(r.skill).startsWith('offline') && r.status !== 'record');
        return (
          <div key={gid} className="pc-game">
            <label className="skill-row">
              <span className="skill-title"><b>{idx + 1}. {title}</b>{gameOn ? '' : ' · выключена в этом сценарии'}</span>
              <span className="scen-move">
                <button type="button" className="ghost small" disabled={idx === 0} onClick={(e) => { e.preventDefault(); move(gid, -1); }} title="Раньше в очереди">↑</button>
                <button type="button" className="ghost small" disabled={idx === order.length - 1} onClick={(e) => { e.preventDefault(); move(gid, 1); }} title="Позже в очереди">↓</button>
              </span>
              <input type="checkbox" checked={gameOn} onChange={() => toggleGame(gid)} />
            </label>
            {gameOn && list.map((r) => {
              const key = `${gid}.${r.skill}`;
              const on = !cur.skills_off.includes(key);
              const off = (r.mode || 'learn') === 'off';
              return (
                <label key={key} className={`skill-row ${on && !off ? '' : 'dim'}`} style={{ paddingLeft: 14 }}>
                  <span className="skill-title">{r.title}{off ? ' · выключен в «Навыках»' : ''}</span>
                  <input type="checkbox" checked={on} onChange={() => toggleSkill(key)} />
                </label>
              );
            })}
          </div>
        );
      })}
      <details className="hint">
        <summary>ⓘ Как это работает</summary>
        <div className="muted">
          Галочка снята - игра или навык в этом сценарии пропускается. «Навыки» (Выкл / Учится / Сам) работают как раньше:
          навык, выключенный там, не запустится ни в одном сценарии. Для утра выключенная игра не запускается при старте ПК;
          остальные игры идут как обычно. Стрелки ↑↓ задают очередность игр: при запуске и в сборе первой идёт верхняя. Проверка навыка из трея сценарии не учитывает.
        </div>
      </details>
    </div>
  );
}

// ---------- AI team: scheme, trust levels, what was learned, decision history ----------
function AiPanel({ health, decs, reload }) {
  const [agents, setAgents] = useState(aiMemo.agents || []);
  const [more, setMore] = useState(20);
  const [agentF, setAgentF] = useState('');
  const loadAgents = useCallback(async () => {
    try {
      const a = await api.aiAgents();
      aiMemo.agents = a;
      setAgents(a);
    } catch {
      /* later */
    }
  }, []);
  useEffect(() => {
    loadAgents();
    const t = setInterval(loadAgents, 15000);
    return () => clearInterval(t);
  }, [loadAgents]);
  const setLevel = async (agent, level) => {
    setAgents((x) => x.map((r) => (r.agent === agent ? { ...r, level } : r)));
    await api.aiSetLevel(agent, level);
    loadAgents();
  };
  const hist = decs.filter((d) => !isAsk(d) && (!agentF || d.agent === agentF));
  return (
    <>
      <div className="card ai-panel">
        <div className="sec-head">
          <h3>Уровни доверия</h3>
          <span className="muted">нейросеть: {health?.ai || 'нет данных'}</span>
        </div>
        {agents.filter((r) => !String(r.agent).startsWith('collector')).map((r) => (
          <div key={r.agent} className="ai-agent">
            <div className="ai-agent-name">
              <b>{AI_NAMES[r.agent] || r.agent}</b>
              <div className="muted">
                выучено {r.learned}
                {r.right_cnt + r.wrong_cnt > 0 && ` · точность ${Math.round((100 * r.right_cnt) / (r.right_cnt + r.wrong_cnt))}%`}
              </div>
            </div>
            <select value={r.level} onChange={(e) => setLevel(r.agent, e.target.value)} title={AI_HINT[r.level]}>
              {AI_LEVELS.map(([lv, label]) => (
                <option key={lv} value={lv}>{label}</option>
              ))}
            </select>
          </div>
        ))}
        <details className="hint">
          <summary>ⓘ Что значат уровни</summary>
          {AI_LEVELS.map(([lv, label]) => (
            <div key={lv} className="muted"><b>{label}</b> - {AI_HINT[lv]}</div>
          ))}
        </details>
        <AiLearned decs={decs} onChange={reload} />
      </div>
      <div className="card">
        <div className="sec-head">
          <h3>История решений</h3>
          <select value={agentF} onChange={(e) => { setAgentF(e.target.value); setMore(20); }}>
            <option value="">все агенты</option>
            {[...new Set(decs.map((d) => d.agent))].map((a) => (
              <option key={a} value={a}>{(AI_NAMES[a] || a).split(':')[0]}</option>
            ))}
          </select>
        </div>
        {hist.length === 0 && <div className="muted">Решений пока нет.</div>}
        <div className="dec-list">
          {hist.slice(0, more).map((d) => <DecisionRow key={d.id} d={d} onDone={reload} />)}
        </div>
        {hist.length > more && (
          <button className="ghost more" onClick={() => setMore(more + 30)}>показать ещё ({hist.length - more})</button>
        )}
      </div>
    </>
  );
}
const aiMemo = { agents: null };
const isAsk = (d) => d.status === 'new' && d.answer && Array.isArray(d.answer.options) && d.answer.options.length > 0;

// ---------- What the AI agents learned: rules and your answers that the agent applies by itself (can be deleted) ----------
function AiLearned({ decs, onChange }) {
  const [rules, setRules] = useState([]);
  const [open, setOpen] = useState(false);
  const load = useCallback(async () => {
    try {
      setRules(await api.aiRules());
    } catch {
      /* later */
    }
  }, []);
  useEffect(() => {
    if (open) load();
  }, [open, load]);
  const answers = (decs || []).filter((d) => d.status === 'right' || d.status === 'fixed');
  const act = (d) => (d.status === 'fixed' ? d.correction : d.answer) || {};
  const label = (a) =>
    a.action === 'click' ? `нажать «${a.args?.text ?? '№' + a.args?.n}»` : a.action === 'wait' ? 'подождать' : a.action;
  return (
    <details className="ai-learned" onToggle={(e) => setOpen(e.target.open)}>
      <summary>Чему научились (правила и ваши ответы) - проверить и удалить лишнее</summary>
      <div className="muted">Правило становится рабочим после 2 удачных применений. Удалённое агент больше не применяет.</div>
      {rules.length === 0 && <div className="muted">Правил пока нет.</div>}
      {rules.map((r) => (
        <div key={r.id} className="ai-rule">
          <span>
            {r.active ? '✅' : '⏳'} {r.game}: на экране «{r.trigger.slice(0, 80)}» → «{r.button}» · применено {r.hits}
          </span>
          <button className="ghost" onClick={async () => { await api.aiRuleDelete(r.id); load(); }}>удалить</button>
        </div>
      ))}
      {answers.length > 0 && <div className="ai-sub muted">Ваши ответы (агент повторяет их на том же экране):</div>}
      {answers.map((d) => (
        <div key={d.id} className="ai-rule">
          <span>
            {AI_NAMES[d.agent] || d.agent}: {String(d.question || '').slice(0, 70)} → {label(act(d))}
          </span>
          <button className="ghost" onClick={async () => { await api.aiForget(d.id); onChange(); }}>забыть</button>
        </div>
      ))}
    </details>
  );
}


// ---------- Account registry on the PC: launcher profile, farming and offline farming ----------
const PC_GAMES = [
  ['rf', 'RF Online'],
  ['vampir', 'Vampir'],
  ['l2m', 'Lineage2M'],
];
const SHORT = { rf: 'RF', vampir: 'Vampir', l2m: 'L2M' };
const pcGame = (name) => {
  const n = String(name || '').toLowerCase().replace(/\s/g, '');
  return PC_GAMES.map(([id]) => id).find((id) => n.startsWith(id)) || null;
};
// default offline farming: this much the game farms without a window
const OFFLINE_H = { l2m: 12, rf: 8, vampir: 8 };
const hm = (t) => {
  const d = new Date(t);
  const today = new Date().toDateString() === d.toDateString();
  return today ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : `${pad(d.getDate())}.${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const slotLabel = (s, gid) => (s === null ? 'не на ПК' : s === 0 ? (gid === 'l2m' ? 'Purple 2' : 'открываю сам') : `профиль ${s}`);
// account state for the chip: on - farming, sleep - offline farming, off - disabled, none - not on the PC
// open: the account's window is open on the PC (per the agent); false - no window, no offline: this is not "farming"
const accState = (r, open) => (r.slot === null ? 'none' : !r.enabled ? 'off' : r.offline_until ? 'sleep' : r.offline_ended ? 'ended' : open === false ? 'closed' : 'on');
const STATE_CHIP = { closed: ['chip-closed', 'окно закрыто'], on: ['chip-ok', 'фармит'], off: ['chip-mute', 'выключен'], none: ['chip-mute', 'не на ПК'] };

// exact offline reserve from the game screen (if read within the last 36 h), otherwise - the game's default
const leftFresh = (r) => r.offline_left_min && r.offline_left_at && Date.now() - new Date(r.offline_left_at) < 36 * 3600 * 1000;
const offHours = (r, gid) => (leftFresh(r) ? r.offline_left_min / 60 : OFFLINE_H[gid] || 8);
// Offline reserve refresh of the game: server time UTC+2 without daylight saving, reset at 05:00 server = 03:00 UTC
// (Kyiv 05:00 in winter and 06:00 in summer; source - the official page of the official updates page).
// Checked against earlier readings: one account's reserve at 07:11 and at 08:06 Kyiv time is the same (8 h 49) - both after the 05:00 reset, it fits.
const OFFLINE_REFRESH_UTC = { h: 3, m: 0 };
const nextRefresh = (now = Date.now()) => {
  if (!OFFLINE_REFRESH_UTC) return Infinity;
  const d = new Date(now);
  const t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), OFFLINE_REFRESH_UTC.h, OFFLINE_REFRESH_UTC.m);
  return t > now ? t : t + 86400000;
};
// whether the offline is enough to last until the reserve refresh (an estimate: the character may be killed, then there is more reserve)
const lastsToRefresh = (until) => new Date(until).getTime() >= nextRefresh();
const hmLeft = (min) => `${Math.floor(min / 60)} ч${min % 60 ? ` ${min % 60} мин` : ''}`;

// Offline farming hint in the account row (the reserve refresh time is the same for all games - 03:00 UTC):
// farming - how much reserve is available and when it is best to go offline to stand exactly until the refresh (minutes, no seconds);
// already offline - a green frame if it stands until the refresh or longer, red if it will drop out earlier
const offlineHint = (r, gid, state, now = Date.now()) => {
  const R = nextRefresh(now);
  if (!isFinite(R)) return null;
  if (state === 'sleep') {
    const ok = new Date(r.offline_until).getTime() >= R;
    return { frame: ok ? 'ok' : 'bad', text: ok ? `хватит до обновления ${hm(R)}` : `вылетит раньше обновления ${hm(R)}` };
  }
  if (state !== 'on') return null;
  const lastR = R - 86400000;
  const fresh = r.offline_left_min && r.offline_left_at && new Date(r.offline_left_at).getTime() >= lastR;
  const mins = fresh ? r.offline_left_min : 8 * 60;   // without a reading - the game's limit is 8 h per day (your message of 01.12)
  const start = R - mins * 60000;
  const when = start <= now ? 'можно уходить сейчас' : `уход в офлайн в ${hm(Math.ceil(start / 60000) * 60000)}`;
  return { frame: null, text: `запас ${fresh ? '' : '≈'}${hmLeft(Math.round(mins))} · ${when}` };
};

function AccRow({ r, gid, set, count, sendOff, sent, picked, togglePick, winOpen }) {
  const [open, setOpen] = useState(false);
  const s = accState(r, winOpen);
  const hint = offlineHint(r, gid, s);
  const [cls0, text] = s === 'sleep' ? ['chip-sleep', `💤 до ${hm(r.offline_until)}${lastsToRefresh(r.offline_until) ? ' ✓' : ''}`]
    : s === 'ended' ? ['chip-ended', `⏰ кончился ${hm(r.offline_ended)}`] : STATE_CHIP[s];
  const cls = hint && hint.frame ? `${cls0} frame-${hint.frame}` : cls0;
  return (
    <div className={`acc ${open ? 'open' : ''}`}>
      <div className="acc-line">
        {r.slot !== null && togglePick ? (
          <input type="checkbox" className="acc-pick" checked={!!picked} title="Выбрать окно для прогона наград"
            onChange={() => togglePick(gid, r.nickname)} />
        ) : <span className="acc-pick-gap" />}
        <button type="button" className="acc-row" onClick={() => setOpen(!open)}>
          <span className={`acc-nick ${s === 'none' || s === 'off' ? 'dim' : ''}`}>
            {gid === 'l2m' && r.slot !== null && <span className="acc-ord">{r.ord || '–'}</span>}
            {r.nickname}
            {r.server && <span className="acc-srv muted"> · {r.server}</span>}
          </span>
          <span className="acc-slot muted">{slotLabel(r.slot, gid)}</span>
          <span className={`chip ${cls}`}>{text}</span>
          {hint && <span className={`acc-offinfo ${hint.frame ? `t-${hint.frame}` : ''}`}>{hint.text}</span>}
        </button>
        {s === 'on' ? (
          <button type="button" className={`ghost acc-off ${sent ? 'sent' : ''}`} disabled={sent}
            title="Отправить это окно в офлайн-кач: агент сам нажмёт кнопки офлайна в игре"
            onClick={() => sendOff([{ game: gid, nick: r.nickname }], r.nickname)}>{sent ? '⏳' : '💤'}</button>
        ) : <span className="acc-off-gap" />}
      </div>
      {open && (
        <div className="acc-edit">
          <div className="muted">Где запускать</div>
          <div className="seg">
            {[null, 1, 2, 0].map((x) => (
              <button key={String(x)} className={r.slot === x ? 'on' : ''} onClick={() => set(r.id, { slot: x })}>
                {slotLabel(x, gid)}
              </button>
            ))}
          </div>
          {gid === 'l2m' && r.slot !== null && (
            <>
              <div className="muted">Очередь: в этом порядке агент запускает, проверяет и читает алмазы</div>
              <div className="seg seg-ord">
                {Array.from({ length: Math.max(count, r.ord || 0) }, (_, i) => i + 1).map((n) => (
                  <button key={n} className={r.ord === n ? 'on' : ''} onClick={() => set(r.id, { order: n })}>{n}</button>
                ))}
              </div>
            </>
          )}
          {r.slot !== null && (
            <div className="acc-actions">
              <button className="ghost" onClick={() => set(r.id, { enabled: !r.enabled })}>
                {r.enabled ? 'Выключить фарм' : 'Включить фарм'}
              </button>
              {r.enabled && r.offline_ended && !r.offline_until && (
                <button className="ghost" onClick={() => set(r.id, { offline_hours: null })}>Завёл окно</button>
              )}
              {r.enabled && (r.offline_until ? (
                <button className="ghost" onClick={() => set(r.id, { offline_hours: null })}>Вернуть из офлайна</button>
              ) : (
                <button className="ghost" title="Окно уже закрыто вами - только отметить, агент окно не трогает"
                  onClick={() => set(r.id, { offline_hours: Math.round(offHours(r, gid) * 100) / 100 })}>
                  Отметить офлайн {leftFresh(r) ? hmLeft(r.offline_left_min) : `${OFFLINE_H[gid] || 8} ч`} (окно закрыто)
                </button>
              ))}
            </div>
          )}
          {r.offline_reason && r.offline_until && <div className="muted">офлайн: {r.offline_reason}</div>}
          {r.offline_left_min && (
            <div className="muted">
              запас офлайна по игре: {hmLeft(r.offline_left_min)} (прочитано {hm(r.offline_left_at)}{leftFresh(r) ? '' : ', устарело'})
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const daysLabel = (d) => (d.length === 7 ? 'каждый день' : d.join(',') === '1,2,3,4,5' ? 'будни'
  : d.join(',') === '6,7' ? 'выходные' : d.map((x) => DAYS[x - 1]).join(' '));

// offline rule: time, days, all windows or selected accounts
function OffRuleEdit({ init, accs, onSave, onCancel }) {
  const [time, setTime] = useState(init?.time || '23:00');
  const [days, setDays] = useState(init?.days || [1, 2, 3, 4, 5, 6, 7]);
  const [all, setAll] = useState(!(init?.accounts || []).length);
  const [pick, setPick] = useState(new Set((init?.accounts || []).map((a) => `${a.game}|${a.nick}`)));
  const tog = (k) => { const n = new Set(pick); n.has(k) ? n.delete(k) : n.add(k); setPick(n); };
  const save = () => onSave({ time, days, enabled: init?.enabled !== false,
    accounts: all ? [] : [...pick].map((k) => { const [game, ...n] = k.split('|'); return { game, nick: n.join('|') }; }) });
  return (
    <div className="off-edit">
      <div className="off-edit-row">
        <input type="time" value={time} onChange={(e) => setTime(e.target.value)} />
        <div className="seg">
          {DAYS.map((d, i) => (
            <button key={d} className={days.includes(i + 1) ? 'on' : ''}
              onClick={() => setDays(days.includes(i + 1) ? days.filter((x) => x !== i + 1) : [...days, i + 1].sort())}>{d}</button>
          ))}
        </div>
      </div>
      <div className="seg">
        <button className={all ? 'on' : ''} onClick={() => setAll(true)}>Все открытые окна</button>
        <button className={!all ? 'on' : ''} onClick={() => setAll(false)}>Выбранные</button>
      </div>
      {!all && PC_GAMES.map(([gid, title]) => {
        const list = accs.filter((r) => pcGame(r.game) === gid && r.slot !== null);
        if (!list.length) return null;
        return (
          <div key={gid} className="off-pick">
            <span className="muted">{SHORT[gid]}</span>
            {list.map((r) => {
              const k = `${gid}|${r.nickname}`;
              return <button key={k} className={`chip ${pick.has(k) ? 'chip-sleep' : 'chip-mute'}`} onClick={() => tog(k)}>{r.nickname}</button>;
            })}
          </div>
        );
      })}
      <div className="acc-actions">
        <button onClick={save} disabled={!days.length || (!all && !pick.size)}>Сохранить</button>
        <button className="ghost" onClick={onCancel}>Отмена</button>
      </div>
    </div>
  );
}

function OfflineSchedule({ accs, setErr }) {
  const [rules, setRules] = useState(null);
  const [edit, setEdit] = useState(null); // 'new' | id
  const load = async () => { try { setRules(await api.offSchedule()); } catch (e) { setErr(e.message); } };
  useEffect(() => { load(); }, []);
  const run = async (fn) => { setErr(''); try { await fn(); setEdit(null); await load(); } catch (e) { setErr(e.message); } };
  const who = (r) => (r.accounts.length ? r.accounts.map((a) => `${SHORT[a.game] || a.game} ${a.nick}`).join(', ') : 'все открытые окна');
  return (
    <details className="pc-game off-sched" open={!!(rules && rules.length)}>
      <summary>
        <b>💤 Офлайн по расписанию</b>
        <span className="muted">{rules ? (rules.filter((r) => r.enabled).length ? `правил: ${rules.filter((r) => r.enabled).length}` : 'нет правил') : '…'}</span>
      </summary>
      {(rules || []).map((r) => (edit === r.id ? (
        <OffRuleEdit key={r.id} init={r} accs={accs} onCancel={() => setEdit(null)}
          onSave={(b) => run(() => api.offScheduleSet(r.id, b))} />
      ) : (
        <div key={r.id} className={`off-rule ${r.enabled ? '' : 'dim'}`}>
          <b>{r.time}</b>
          <span className="muted">{daysLabel(r.days)} · {who(r)}</span>
          <span className="off-rule-act">
            <button className="ghost small" onClick={() => run(() => api.offScheduleSet(r.id, { ...r, enabled: !r.enabled }))}>
              {r.enabled ? 'Выкл' : 'Вкл'}</button>
            <button className="ghost small" onClick={() => setEdit(r.id)}>Изменить</button>
            <button className="ghost small" onClick={() => window.confirm(`Удалить правило ${r.time}?`) && run(() => api.offScheduleDel(r.id))}>✕</button>
          </span>
        </div>
      )))}
      {edit === 'new' ? (
        <OffRuleEdit accs={accs} onCancel={() => setEdit(null)} onSave={(b) => run(() => api.offScheduleAdd(b))} />
      ) : (
        <button className="ghost small" onClick={() => setEdit('new')}>+ Правило</button>
      )}
      <div className="muted off-note">
        Время - по часам ПК. Если ПК в это время занят, отправка начнётся в течение 30 мин. По расписанию агент
        нажимает только выученное (2 ваших «да»): невыученное окно пропускает и пишет в Telegram. Закрытые окна
        пропускаются, в паузе «я играю» правило не срабатывает.
      </div>
    </details>
  );
}

function PcAccounts({ rows, reload, err, setErr, health }) {
  // windows on the PC per the agent (fresh, not older than 5 minutes)
  const wins = health?.windows && Date.now() - health.at < 5 * 60 * 1000 ? health.windows : null;
  const winOf = (gid, r) => (wins ? wins[`${gid}|${r.nickname}`] : undefined);
  const [sent, setSent] = useState({}); // nick -> time of the 💤 press
  const sendOff = async (accounts, label) => {
    if (!window.confirm(accounts ? `Отправить ${label} в офлайн-кач? Окно закроется, игра продолжит фармить без него.`
      : 'Отправить все открытые окна игр в офлайн-кач? Окна закроются, игры продолжат фармить без них.')) return;
    setErr('');
    try {
      await api.agentCommand('offline_send', accounts ? { accounts } : undefined);
      setSent((p) => ({ ...p, ...(accounts ? Object.fromEntries(accounts.map((a) => [`${a.game}|${a.nick}`, Date.now()])) : { all: Date.now() }) }));
      setTimeout(reload, 15000);
    } catch (e) {
      setErr(e.message);
    }
  };
  const isSent = (gid, nick) => Date.now() - (sent[`${gid}|${nick}`] || 0) < 120000;
  const [picked, setPicked] = useState({}); // 'game|nick' -> true: windows selected for the reward run
  const togglePick = (g, n) => setPicked((p) => ({ ...p, [`${g}|${n}`]: !p[`${g}|${n}`] }));
  const pickedList = () => PC_GAMES.flatMap(([gid]) => rows.filter((r) => pcGame(r.game) === gid && r.slot !== null
    && picked[`${gid}|${r.nickname}`]).sort((a, b) => (a.ord || 99) - (b.ord || 99)).map((r) => ({ game: gid, nick: r.nickname })));
  const runPicked = async (force) => {
    const accounts = pickedList();
    if (!accounts.length) return;
    setErr('');
    try {
      await api.agentCommand('collect', force ? { accounts, force: true } : { accounts });
      setPicked({});
    } catch (e) {
      setErr(e.message);
    }
  };
  const nPicked = Object.values(picked).filter(Boolean).length;
  const set = async (id, body) => {
    setErr('');
    try {
      await api.pcAccountSet(id, body);
      await reload();
    } catch (e) {
      setErr(e.message);
    }
  };
  return (
    <div className="card pc-accounts">
      <div className="sec-head">
        <h3>Аккаунты на ПК</h3>
      </div>
      <div className="pc-actions">
        <button className="ghost small" title="Агент сам отправит все открытые окна в офлайн-кач"
          onClick={() => sendOff(null)}>💤 Все в офлайн</button>
        <button className="ghost small" title="Окна уже закрыты вами - только отметить офлайн, без нажатий в игре"
          onClick={async () => {
            setErr('');
            try { await api.agentCommand('offline_closed'); setTimeout(reload, 4000); } catch (e) { setErr(e.message); }
          }}>Закрытые → отметить</button>
        {nPicked > 0 && (
          <>
            <button className="small" title="Закрытые окна запустятся сами (L2M - из Purple, RF и Vampir - из лаунчера); уже прогнанные в эти игровые сутки пропускаются; порядок - как в «Очереди»"
              onClick={() => runPicked(false)}>▶ Прогнать выбранные ({nPicked})</button>
            <button className="ghost small" title="Прогнать, даже если окно уже прогонялось в эти игровые сутки"
              onClick={() => runPicked(true)}>Всё равно</button>
          </>
        )}
      </div>
      {err && <div className="error">{err}</div>}
      {PC_GAMES.map(([gid, title]) => {
        const list = rows.filter((r) => pcGame(r.game) === gid)
          .sort((a, b) => (a.slot === null) - (b.slot === null) || (a.ord || 99) - (b.ord || 99));
        if (!list.length) return null;
        const act = list.filter((r) => r.slot !== null);
        const on = act.filter((r) => accState(r, winOf(gid, r)) === 'on').length;
        const sleep = act.filter((r) => accState(r, winOf(gid, r)) === 'sleep').length;
        const allOk = on === act.length;
        return (
          <details key={gid} className="pc-game" open={!allOk || gid === 'l2m'}>
            <summary>
              <b>{title}</b>
              <span className="muted">
                {act.length} на ПК · {allOk ? 'все фармят' : `фармят ${on}`}{sleep ? ` · 💤 ${sleep}` : ''}
              </span>
            </summary>
            {list.map((r) => <AccRow key={r.id} r={r} gid={gid} set={set} count={act.length}
              sendOff={sendOff} sent={isSent(gid, r.nickname)}
              picked={picked[`${gid}|${r.nickname}`]} togglePick={togglePick} winOpen={winOf(gid, r)} />)}
          </details>
        );
      })}
      <OfflineSchedule accs={rows} setErr={setErr} />
      <details className="hint">
        <summary>ⓘ Как работают профили и офлайн</summary>
        <div className="muted">
          Очередь (L2M): номер 1, 2, 3… - в этом порядке агент запускает окна, проверяет их и читает алмазы; номер
          меняется местами с тем, у кого он был. Профиль 1 и 2 - агент сам запускает их в лаунчере (у L2M профиль 1 -
          основной аккаунт Purple, без него Purple не даёт запускать остальные). Lineage2M «Purple 2» - аккаунты из шестерёнки Purple: агент
          запускает их по очереди и перезапускает, если окно закрылось. «Открываю сам» (RF, Vampir) - окно открываете вы,
          агент проверяет и чинит. Ник в приложении должен совпадать с ником в заголовке окна. Выключенный аккаунт агент не трогает.
        </div>
        <div className="muted">
          💤 Офлайн-кач: окно закрыто намеренно - агент его не открывает, не читает алмазы и не считает сбоем (L2M {OFFLINE_H.l2m} ч,
          RF и Vampir {OFFLINE_H.rf} ч), а когда время выйдет - откроет сам. Закрыли окна вручную - «Закрытые → отметить». Отправить открытые окна (агент сам нажмёт кнопки офлайна) - 💤 в строке аккаунта или «Все в офлайн».
        </div>
      </details>
    </div>
  );
}

// ---------- Journal: runs by day, the "failures only" filter, details with screenshots ----------
const dayKey = (d) => {
  const t = new Date(d);
  const diff = Math.round((new Date(new Date().toDateString()) - new Date(t.toDateString())) / 86400000);
  return diff === 0 ? 'Сегодня' : diff === 1 ? 'Вчера' : t.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
};
const runRes = (r) => (r.finished_at ? (r.total ? `${r.ok ? '✓' : '✗'} ${r.ready}/${r.total}` : r.ok ? '✓ ок' : '✗ сбой') : 'идёт…');
const runCls = (r) => (r.finished_at ? (r.ok ? 'ok' : 'bad') : 'live');

function Journal({ runs, open, setOpen, setBig }) {
  const [bad, setBad] = useState(false);
  const [more, setMore] = useState({});
  const list = bad ? runs.filter((r) => r.finished_at && !r.ok) : runs;
  const groups = [];
  list.forEach((r) => {
    const k = dayKey(r.started_at);
    if (!groups.length || groups[groups.length - 1][0] !== k) groups.push([k, []]);
    groups[groups.length - 1][1].push(r);
  });
  // run details - right under its row; a second tap on the row or "collapse" - close
  const toggle = async (r) => {
    if (open?.id === r.id) { setOpen(null); return; }
    setOpen(await api.agentRun(r.id));
  };
  return (
    <div className="card">
      <div className="sec-head">
        <h3>Прогоны</h3>
        <label className="muted toggle"><input type="checkbox" checked={bad} onChange={(e) => setBad(e.target.checked)} /> только сбои</label>
      </div>
      {groups.map(([day, rs], gi) => (
        <details key={day} className="run-day" open={gi === 0 && !bad ? true : bad}>
          <summary className="run-day-title muted">
            <span>{day}</span>
            <span className="run-day-sum">
              {rs.length} · {rs.filter((r) => r.finished_at && !r.ok).length ? `✗ ${rs.filter((r) => r.finished_at && !r.ok).length}` : '✓'}
            </span>
          </summary>
          {(more[day] ? rs : rs.slice(0, 8)).map((r) => (
            <React.Fragment key={r.id}>
              <button type="button" className={`run-row ${open?.id === r.id ? 'sel' : ''}`} aria-expanded={open?.id === r.id}
                onClick={() => toggle(r)}>
                <span className="run-time">{when(r.started_at).replace('вчера ', '')}</span>
                <span className="run-kind">{TITLES[r.kind] || r.kind} <span className={`run-chev ${open?.id === r.id ? 'open' : ''}`}>▾</span></span>
                <span className={`run-res ${runCls(r)}`}>{runRes(r)}</span>
                <span className="run-src muted">{src(r.source)}</span>
              </button>
              {open?.id === r.id && (
                <div className="run-detail">
                  {open.summary && <div className="muted run-sum">{open.summary}</div>}
                  <div className="agent-events">
                    {open.events.map((e) => (
                      <div key={e.id} className={`ev ev-${e.level}`}>
                        <span className="ev-time">{new Date(e.ts).toLocaleTimeString('ru-RU')}</span>
                        <span className="ev-msg">{e.msg}</span>
                        {e.image && <img src={`data:image/jpeg;base64,${e.image}`} alt="" onClick={() => setBig(e.image)} />}
                      </div>
                    ))}
                  </div>
                  <button type="button" className="ghost small run-close" onClick={() => setOpen(null)}>▴ свернуть</button>
                </div>
              )}
            </React.Fragment>
          ))}
          {rs.length > 8 && !more[day] && (
            <button type="button" className="ghost small more" onClick={() => setMore({ ...more, [day]: true })}>
              показать ещё {rs.length - 8}
            </button>
          )}
        </details>
      ))}
      {!list.length && <div className="muted">{bad ? 'Сбоев нет.' : 'Прогонов пока нет.'}</div>}
    </div>
  );
}

// ---------- Control panel: status, questions to you, main buttons, the last run ----------
// ---------- Quality board: fast, accurate, learning, autonomous ----------
const GUESS_L = { blind: 'вслепую', retry: 'повторы', unknown: 'не узнан', ai: 'звал ИИ', fail: 'провалы' };
const HUMAN_L = { asked: 'вопросы тебе', stop: 'ручные стопы', manual: 'просьбы сделать вручную' };
const mmss = (s) => (s == null ? '—' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`);
const total = (o) => Object.entries(o || {}).reduce((a, [k, v]) => a + (k === 'by_text' ? 0 : Number(v) || 0), 0);
const WEAK_RX = [[/вслепую/, 'клик вслепую'], [/экономии не открылось|-й попытки/, 'сон не с первого раза'],
  [/ИИ Оператор/, 'звал ИИ'], [/не узнан/, 'экран не узнан'], [/ПРОВАЛ/, 'провал'], [/попытка/, 'повторная попытка']];
function weakLabel(k) {
  const game = /Lineage2M/.test(k) ? 'L2M' : /RF Online/.test(k) ? 'RF' : /Vampir/.test(k) ? 'Vampir' : '';
  const scr = (k.match(/'([a-z0-9_]+)'/) || [])[1];
  const what = (WEAK_RX.find(([rx]) => rx.test(k)) || [null, k.slice(0, 60)])[1];
  return [[game, scr].filter(Boolean).join(' '), what].filter(Boolean).join(': ');
}
function Delta({ now, base, unit = 'num', lowerBetter = true }) {
  if (now == null || base == null) return null;
  const d = now - base;
  if (Math.abs(d) < (unit === 'time' ? 15 : 1)) return <span className="sb-d muted">≈ как обычно</span>;
  const good = lowerBetter ? d < 0 : d > 0;
  const txt = unit === 'time' ? mmss(Math.abs(d)) : Math.abs(Math.round(d));
  return <span className={`sb-d ${good ? 'good' : 'bad'}`}>{d < 0 ? '−' : '+'}{txt} к неделе</span>;
}
function Scoreboard() {
  const [sb, setSb] = useState(memo.sb || null);
  useEffect(() => {
    let alive = true;
    const get = async () => {
      try {
        const r = await api.scoreboard();
        memo.sb = r;
        if (alive) setSb(r);
      } catch { /* later */ }
    };
    get();
    const t = setInterval(get, 60000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  if (!sb) return null;
  const lf = sb.last_full;
  const wk = sb.week_full;
  const days = (sb.days || []).slice(-7);
  const today = days[days.length - 1] || {};
  const week = days.slice(0, -1);
  const humToday = total(today.human);
  const humAvg = week.length ? week.reduce((a, d) => a + total(d.human), 0) / week.length : null;
  const learnWeek = days.reduce((a, d) => ({ n: a.n + ((d.learn || {}).new || 0), r: a.r + ((d.learn || {}).reused || 0) }), { n: 0, r: 0 });
  const gMax = Math.max(1, ...days.map((d) => total(d.guess)));
  if (!lf && !days.some((d) => d.runs)) {
    return <div className="card sb"><h3>📊 Табло</h3><div className="muted small-t">Метрики появятся после первого прогона с новой версией агента.</div></div>;
  }
  return (
    <div className="card sb">
      <div className="sec-head">
        <h3>📊 Табло</h3>
        {lf && <span className="muted small-t">полный цикл {new Date(lf.at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>}
      </div>
      <div className="sb-grid">
        <div className="sb-tile">
          <div className="sb-t">⚡ Скорость</div>
          <b>{lf ? mmss(lf.secs) : '—'}</b>
          <Delta now={lf?.secs} base={wk?.secs} unit="time" />
          {lf && (
            <details>
              <summary className="muted small-t">этапы</summary>
              {Object.entries(lf.stages || {}).map(([n, v]) => (
                <div key={n} className="sb-row small-t"><span>{n}</span><span>{mmss(v)}{wk?.stages?.[n] != null && <span className="muted"> / {mmss(wk.stages[n])}</span>}</span></div>
              ))}
              {wk && <div className="muted small-t">через / — среднее за неделю ({wk.runs})</div>}
            </details>
          )}
        </div>
        <div className="sb-tile">
          <div className="sb-t">🎯 Точность</div>
          <b>{lf ? lf.guesses : '—'}</b>
          <span className="muted small-t">угадываний за цикл</span>
          <Delta now={lf?.guesses} base={wk?.guesses} />
          <div className="sb-bars" title="угадывания по дням, 7 дней">
            {days.map((d) => <i key={d.day} style={{ height: `${Math.max(4, (total(d.guess) / gMax) * 100)}%` }} />)}
          </div>
          {lf && (
            <details>
              <summary className="muted small-t">из чего</summary>
              {Object.entries(lf.guess || {}).filter(([k, v]) => v && GUESS_L[k]).map(([k, v]) => (
                <div key={k} className="sb-row small-t"><span>{GUESS_L[k]}</span><span>{v}</span></div>
              ))}
              {lf.text > 0 && (
                <div className="sb-row small-t muted" title="Экран узнан по надписи (сон L2M, выбор персонажа) - это не угадывание">
                  <span>узнал по тексту (норма)</span><span>{lf.text}</span>
                </div>
              )}
            </details>
          )}
        </div>
        <div className="sb-tile">
          <div className="sb-t">🧠 Обучение</div>
          <b>{learnWeek.n}</b>
          <span className="muted small-t">новых правил за неделю</span>
          <span className="muted small-t">применено выученного: {learnWeek.r}</span>
        </div>
        <div className="sb-tile">
          <div className="sb-t">🙋 Автономность</div>
          <b>{humToday}</b>
          <span className="muted small-t">твоих вмешательств сегодня</span>
          <Delta now={humToday} base={humAvg} />
          {humToday > 0 && (
            <details>
              <summary className="muted small-t">какие</summary>
              {Object.entries(today.human || {}).filter(([, v]) => v).map(([k, v]) => (
                <div key={k} className="sb-row small-t"><span>{HUMAN_L[k] || k}</span><span>{v}</span></div>
              ))}
            </details>
          )}
        </div>
      </div>
      {(sb.weak || []).length > 0 && (
        <div className="sb-weak">
          <div className="muted small-t">🔧 Что чинить первым (за неделю)</div>
          {sb.weak.slice(0, 5).map((w) => (
            <div key={w.k} className="sb-row small-t" title={w.k}><span>{weakLabel(w.k)}</span><span className="muted">×{w.n}</span></div>
          ))}
        </div>
      )}
    </div>
  );
}

const TABS = [
  ['pult', 'Пульт'],
  ['acc', 'Аккаунты'],
  ['scen', 'Сценарии'],
  ['ai', 'Команда ИИ'],
  ['log', 'Журнал'],
];
const TAB_KEY = 'pcTab';

export default function AgentPage({ diamonds }) {
  const [st, setSt] = useState(memo.st);
  const [runs, setRuns] = useState(memo.runs || []);
  const [decs, setDecs] = useState(memo.decs || []);
  const [rows, setRows] = useState(memo.rows || []);
  const [open, setOpen] = useState(null);
  const [err, setErr] = useState('');
  const [accErr, setAccErr] = useState('');
  const [big, setBig] = useState(null);
  const [tab, setTabState] = useState(() => {
    try { return localStorage.getItem(TAB_KEY) || 'pult'; } catch { return 'pult'; }
  });
  const setTab = (t) => {
    setTabState(t);
    try { localStorage.setItem(TAB_KEY, t); } catch { /* private mode */ }
  };

  const load = useCallback(async () => {
    try {
      const [s, r] = await Promise.all([api.agentStatus(), api.agentRuns()]);
      memo.st = s;
      memo.runs = r;
      setSt(s);
      setRuns(r);
      setErr('');
    } catch (e) {
      setErr(e.message);
    }
  }, []);
  const loadDecs = useCallback(async () => {
    try {
      const d = await api.aiDecisions();
      memo.decs = d;
      setDecs(d);
    } catch {
      /* later */
    }
  }, []);
  const loadRows = useCallback(async () => {
    try {
      const r = await api.pcAccounts();
      memo.rows = r;
      setRows(r);
    } catch (e) {
      setAccErr(e.message);
    }
  }, []);

  useEffect(() => {
    load();
    loadDecs();
    loadRows();
    const t1 = setInterval(load, 5000);
    const t2 = setInterval(loadDecs, 6000);
    const t3 = setInterval(loadRows, 30000);
    return () => [t1, t2, t3].forEach(clearInterval);
  }, [load, loadDecs, loadRows]);

  // there is a question for you - go straight to the Control panel (once when the page opens)
  const asks = decs.filter(isAsk);
  const jumped = React.useRef(false);
  useEffect(() => {
    if (!jumped.current && memo.decs) {
      jumped.current = true;
      if (asks.length) setTab('pult');
    }
  }, [asks.length]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return undefined;
    const live = !open.finished_at;
    const t = live ? setInterval(async () => setOpen(await api.agentRun(open.id)), 4000) : null;
    return () => t && clearInterval(t);
  }, [open]);

  const send = async (kind) => {
    if (kind === 'full' && !window.confirm('Запустить полный цикл? Все три игры будут пройдены заново (работающие окна тоже).')) return;
    if (kind === 'offline_send' && !window.confirm('Отправить все открытые окна игр в офлайн-кач? Окна закроются, игры продолжат фармить без них.')) return;
    try {
      await api.agentCommand(kind);
      load();
    } catch (e) {
      setErr(e.message);
    }
  };

  const pending = (st?.commands || []).find((c) => (c.status === 'queued' || c.status === 'running') && c.kind !== 'stop');
  const busy = st?.state?.startsWith('busy') || pending;
  const paused = st?.state?.startsWith('pause:');
  const warns = st?.health ? healthWarn(st.health) : [];
  const lastRun = runs.find((r) => ['check', 'full', 'rf', 'vampir', 'l2m'].includes(r.kind) && r.finished_at);
  const recentBad = runs.slice(0, 10).filter((r) => r.finished_at && !r.ok).length;
  // windows on the PC per the agent (as in the "Accounts" tab): a window that dropped out is not counted as "farming"
  const wins = st?.health?.windows && Date.now() - st.health.at < 5 * 60 * 1000 ? st.health.windows : null;
  const gameSum = PC_GAMES.map(([gid]) => {
    const act = rows.filter((r) => pcGame(r.game) === gid && r.slot !== null && r.enabled)
      .map((r) => accState(r, wins ? wins[`${gid}|${r.nickname}`] : undefined));
    return { gid, on: act.filter((x) => x === 'on').length, sleep: act.filter((x) => x === 'sleep').length,
      closed: act.filter((x) => x === 'closed' || x === 'ended').length };
  }).filter((g) => g.on + g.sleep + g.closed > 0);

  const statusLine = st
    ? st.online
      ? `на связи${st.state && st.state !== 'idle'
          ? ' · ' + (paused ? `⏸ «я играю» до ${st.state.slice(6)}` : st.state.replace('busy:', 'занят: '))
          : ' · ждёт'}`
      : `агент выключен${st.lastSeen ? ' · был ' + when(st.lastSeen) : ''}`
    : 'проверяю…';

  return (
    <div className="agent-page">
      <div className="pc-tabs">
        {TABS.map(([id, label]) => (
          <button key={id} className={tab === id ? 'on' : ''} onClick={() => setTab(id)}>
            {label}
            {id === 'pult' && asks.length > 0 && <span className="badge">{asks.length}</span>}
            {id === 'log' && recentBad > 0 && <span className="badge bad">{recentBad}</span>}
          </button>
        ))}
      </div>

      {tab === 'pult' && (
        <>
          <div className="card pult-head">
            <div className="sec-head">
              <div>
                <div className={`agent-online ${st?.online ? 'on' : 'off'}`}>● Агент {statusLine}</div>
                {pending && (
                  <div className="muted small-t">
                    «{TITLES[pending.kind] || pending.kind}»: {pending.status === 'running' ? 'выполняется' : st && !st.online ? 'выполнится, когда агент запустится' : 'ждёт ПК'}
                  </div>
                )}
              </div>
              {busy && <button className="agent-stop small" onClick={() => send('stop')}>⏹ Стоп</button>}
            </div>
            {gameSum.length > 0 && (
              <div className="game-sum">
                {gameSum.map((g) => (
                  <button key={g.gid} type="button" className="gs" onClick={() => setTab('acc')}>
                    <span className="muted">{SHORT[g.gid]}</span>
                    <b>{g.on}{g.sleep ? <span className="gs-sleep"> · 💤{g.sleep}</span> : ''}{g.closed ? <span className="gs-closed"> · ⚠️{g.closed}</span> : ''}</b>
                  </button>
                ))}
              </div>
            )}
            {st?.health && (
              <details className="hint">
                <summary className={warns.length ? 'agent-warn' : ''}>
                  {warns.length ? `⚠️ ${warns.join(' · ')}` : '🖥 ПК в порядке'}
                </summary>
                <div className="muted small-t">
                  {healthText(st.health)}{Date.now() - st.health.at > 15 * 60 * 1000 && ' · данные устарели'}
                </div>
              </details>
            )}
            {err && <div className="error">{err}</div>}
          </div>

          {asks.length > 0 && (
            <details className="card asks">
              <summary><b>❓ Нужно ваше решение · {asks.length}</b></summary>
              {asks.map((d) => <AiDecision key={d.id} d={d} onDone={loadDecs} />)}
            </details>
          )}

          <div className="card">
            <div className="pult-main">
              <button onClick={() => send('check')} disabled={!!pending} title={KINDS[0].hint}>Проверить игры</button>
              <div className="pult-diamonds">{diamonds}</div>
            </div>
            <div className="pult-more">
              <details className="drop">
                <summary>Запустить ▾</summary>
                <div className="drop-list">
                  {KINDS.filter((k) => k.kind !== 'check').map((k) => (
                    <button key={k.kind} className="ghost" title={k.hint || ''} onClick={() => send(k.kind)} disabled={!!pending}>{k.label}</button>
                  ))}
                </div>
              </details>
              <details className="drop">
                <summary>{paused ? `⏸ до ${st.state.slice(6)} ▾` : 'Я играю ▾'}</summary>
                <div className="drop-list">
                  {[['pause1', '1 час'], ['pause2', '2 часа'], ['pause4', '4 часа']].map(([k, l]) => (
                    <button key={k} className="ghost" onClick={() => send(k)} disabled={!!pending}>Пауза на {l}</button>
                  ))}
                  {paused && <button onClick={() => send('resume')} disabled={!!pending}>Снять паузу</button>}
                </div>
              </details>
            </div>
          </div>

          {runs.length > 0 && (
            <div className="card">
              <div className="sec-head">
                <h3>Последнее</h3>
                <button className="ghost small" onClick={() => setTab('log')}>весь журнал</button>
              </div>
              {runs.slice(0, 3).map((r) => (
                <button type="button" key={r.id} className="run-row"
                  onClick={async () => { setOpen(await api.agentRun(r.id)); setTab('log'); }}>
                  <span className="run-time">{when(r.started_at)}</span>
                  <span className="run-kind">{TITLES[r.kind] || r.kind}</span>
                  <span className={`run-res ${runCls(r)}`}>{runRes(r)}</span>
                </button>
              ))}
              {lastRun && lastRun.summary && <div className="muted small-t run-sum">{String(lastRun.summary).slice(0, 220)}</div>}
            </div>
          )}
          <Scoreboard />
        </>
      )}

      {tab === 'acc' && <PcAccounts rows={rows} reload={loadRows} err={accErr} setErr={setAccErr} health={st?.health} />}

      {tab === 'scen' && <Scenarios />}

      {tab === 'ai' && (
        <>
          <CollectorSkills />
          <TeamScheme st={st} />
          <AiPanel health={st?.health} decs={decs} reload={loadDecs} />
        </>
      )}

      {tab === 'log' && <Journal runs={runs} open={open} setOpen={setOpen} setBig={setBig} />}

      {big && (
        <div className="modal-overlay" onClick={() => setBig(null)}>
          <img className="agent-big" src={`data:image/jpeg;base64,${big}`} alt="" />
        </div>
      )}
    </div>
  );
}
