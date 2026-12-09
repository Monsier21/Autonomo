import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api.js';
import './agent.css';
import TeamScheme from './TeamScheme.jsx';

import { tr, locale, srv } from '../i18n';
// "PC" page: the v3 agent on the computer - status, commands and the feed of runs with screenshots.
const KINDS = [
  { kind: 'check', label: tr("AgentPage.check_the_games"), hint: tr("AgentPage.working_windows_are_not_touched") },
  { kind: 'full', label: tr("AgentPage.full_cycle"), hint: tr("AgentPage.rf_vampir_lineage2m_from_scratch") },
  { kind: 'rf', label: tr("AgentPage.rf_only") },
  { kind: 'vampir', label: tr("AgentPage.vampir_only") },
  { kind: 'l2m', label: tr("AgentPage.lineage2m_only") },
  { kind: 'offline_send', label: tr("AgentPage.all_windows_to_offline"), hint: tr("AgentPage.the_agent_sends_open_windows") },
  { kind: 'collect', label: tr("AgentPage.collect_rewards"), hint: tr("AgentPage.events_mail_achievements_allowed_purchas") },
];
const TITLES = { offline_send: tr("AgentPage.windows_to_offline"), collect: tr("AgentPage.reward_collection"), full: tr("AgentPage.full_cycle"), check: tr("AgentPage.check"), rf: 'RF', vampir: 'Vampir', l2m: 'Lineage2M', diamonds: tr("AgentPage.diamonds"), watchdog: tr("AgentPage.watchdog"),
  pause1: tr("AgentPage.i_am_playing_1_h"), pause2: tr("AgentPage.i_am_playing_2_h"), pause4: tr("AgentPage.i_am_playing_4_h"), resume: tr("AgentPage.cancel_the_pause"), stop: tr("AgentPage.stop") };
const fmt = (d) => (d ? new Date(d).toLocaleString(locale(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '');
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
  if (diff === 1) return tr("AgentPage.yesterday", { hm });
  return `${pad(t.getDate())}.${pad(t.getMonth() + 1)} ${hm}`;
};
const SOURCES = { 'ежедневно после сброса': tr("AgentPage.daily"), 'по кнопке из приложения': tr("AgentPage.from_the_app"), 'утренний автозапуск': tr("AgentPage.autostart"), 'сторож': tr("AgentPage.watchdog_2"), 'вручную': tr("AgentPage.from_the_pc") };
const src = (s) => SOURCES[s] || s || '';
const memo = { st: null, runs: null };
// PC watchdog: one line about the computer's health (graphics card, memory, disk, Windows Update)
const healthText = (h) => {
  const parts = [];
  if (h.gpu) parts.push(tr("AgentPage.graphics_card_c_w", { pstate: h.gpu.pstate, p1: Math.round(h.gpu.temp || 0), p2: Math.round(h.gpu.power || 0) }));
  if (h.ram != null) parts.push(tr("AgentPage.memory", { p0: Math.round(h.ram) }));
  if (h.disk_free_gb != null) parts.push(tr("AgentPage.disk_gb_free", { p0: Math.round(h.disk_free_gb) }));
  return parts.join(' · ');
};
const healthWarn = (h) => {
  const w = [];
  if (h.reboot_pending) w.push(tr("AgentPage.windows_is_waiting_for_a"));
  if (h.gpu && h.gpu.temp >= 85) w.push(tr("AgentPage.the_graphics_card_is_hot"));
  if (h.ram >= 92) w.push(tr("AgentPage.low_ram"));
  if (h.disk_free_gb != null && h.disk_free_gb < 10) w.push(tr("AgentPage.low_disk_space"));
  if (h.gpu && h.gpu.pstate === 'P0' && h.game_windows === 0 && (h.gpu.util || 0) < 5) w.push(tr("AgentPage.the_graphics_card_does_not"));
  return w;
}; // last state - when the tab is reopened without "…" and jumps

// ---------- Local AI agents: trust level and review of their decisions (they learn from your ratings) ----------
const AI_NAMES = { offline: tr("AgentPage.offline_farming_closed_windows"), operator: tr("AgentPage.operator_unfamiliar_screens"), fixer: tr("AgentPage.anchor_repairer_after_game_updates"), scout: tr("AgentPage.scout_game_maintenance"), collector: tr("AgentPage.reward_collector"),  };
const AI_LEVELS = [
  ['off', tr("AgentPage.off")],
  ['watch', tr("AgentPage.observes")],
  ['suggest', tr("AgentPage.suggests")],
  ['auto', tr("AgentPage.auto")],
];
const AI_HINT = {
  off: tr("AgentPage.does_not_work"),
  watch: tr("AgentPage.only_records_what_it_would"),
  suggest: tr("AgentPage.waits_for_your_correct_then"),
  auto: tr("AgentPage.acts_by_itself_you_check"),
};
const STATUS_TEXT = { new: tr("AgentPage.not_checked"), right: tr("AgentPage.correct"), wrong: tr("AgentPage.wrong"), fixed: tr("AgentPage.fixed") };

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
        <span className="muted"> · {new Date(d.created_at).toLocaleString(locale(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>
        <span className="muted"> · {STATUS_TEXT[d.status] || d.status}</span>
      </div>
      {d.image && <img src={`data:image/jpeg;base64,${d.image}`} alt="" />}
      {d.question && <div className="ai-q muted">{String(d.question).slice(0, 300)}</div>}
      <div className="ai-a">
        → <b>{a.action || tr("AgentPage.answer_not_recognized")}</b>
        {a.args && Object.keys(a.args).length > 0 && <span className="muted"> {JSON.stringify(a.args)}</span>}
        {a.why && <div className="muted">{tr("AgentPage.why")} {a.why}</div>}
        {d.note && <div className="muted">{d.note}</div>}
      </div>
      {d.status === 'new' && Array.isArray(a.options) && (
        <div className="ai-ask">
          <div><b>{tr("AgentPage.the_agent_waits_for_your")}</b></div>
          <input className="ai-note" placeholder={tr("AgentPage.comment_optional_why_so")} value={note}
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
              {o.id === a.suggested ? tr("AgentPage.the_ai_advises") : ''}
            </button>
          ))}
        </div>
      )}
      {d.status === 'new' && !Array.isArray(a.options) && !fix && (
        <div className="ai-btns">
          <button disabled={busy} onClick={() => judge('right')}>{tr("AgentPage.correct_2")}</button>
          <button className="ghost" disabled={busy} onClick={() => setFix(true)}>{tr("AgentPage.wrong_fix")}</button>
        </div>
      )}
      {fix && (
        <div className="ai-fix">
          <input placeholder={tr("AgentPage.the_correct_action_if_you")} value={action} onChange={(e) => setAction(e.target.value)} />
          <input placeholder={tr("AgentPage.comment_for_the_agent_what")} value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="ai-btns">
            <button
              disabled={busy}
              onClick={() =>
                action.trim()
                  ? judge('fixed', { correction: { action: action.trim(), args: a.args || {} }, note: note || null })
                  : judge('wrong', { note: note || null })
              }
            >
              {tr("AgentPage.save")}
            </button>
            <button className="ghost" onClick={() => setFix(false)}>{tr("AgentPage.cancel")}</button>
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
        <button className="ghost dec-close" onClick={() => setOpen(false)}>{tr("AgentPage.collapse")}</button>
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
const SKILL_STATUS = { ready: ['chip-ok', tr("AgentPage.ready")], learn: ['chip-sleep', tr("AgentPage.collected")], record: ['chip-mute', tr("AgentPage.needs_a_recording")] };
const SKILL_GAMES = [['rf', 'RF Online'], ['vampir', 'Vampir'], ['l2m', 'Lineage2M']];
const SKILL_MODES = [['off', tr("AgentPage.off")], ['learn', tr("AgentPage.learning")], ['auto', tr("AgentPage.auto")]];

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
      <div className="sec-head"><h3>{tr("AgentPage.reward_collector_skills")}</h3></div>
      {err && <div className="error">{err}</div>}
      {!rows.length && <div className="muted">{tr("AgentPage.the_list_appears_after_the")}</div>}
      {SKILL_GAMES.map(([gid, title]) => {
        const list = rows.filter((r) => r.game === gid);
        if (!list.length) return null;
        const cnt = (m) => list.filter((r) => modeOf(r) === m).length;
        return (
          <details key={gid} className="pc-game" open>
            <summary>
              <b>{title}</b>
              <span className="muted">{tr("AgentPage.auto")} {cnt('auto')} {tr("AgentPage.learning_2")} {cnt('learn')} {tr("AgentPage.off_2")} {cnt('off')}</span>
            </summary>
            <div className="skill-bulk">
              {tr("AgentPage.for_all_in_the_game")}{' '}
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
        <summary>{tr("AgentPage.how_it_works")}</summary>
        <div className="muted">
          <b>{tr("AgentPage.off")}</b> {tr("AgentPage.the_skill_is_skipped")} <b>{tr("AgentPage.learning")}</b> {tr("AgentPage.the_agent_does_it_only")}
          <b> {tr("AgentPage.auto")}</b> {tr("AgentPage.the_agent_does_the_learned")}
        </div>
      </details>
    </div>
  );
}

// ---------- Scenario builder: what the morning / auto-collect and manual collect do (turn off a game or a single skill) ----------
const SCEN_MODES = [
  ['morning', tr("AgentPage.morning_and_auto_collect"), tr("AgentPage.morning_start_after_the_pc")],
  ['collect', tr("AgentPage.manual_collect"), tr("AgentPage.the_collect_rewards_button_and")],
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
  if (!cfg) return <div className="card"><div className="muted">{err || tr("AgentPage.loading")}</div></div>;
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
      <div className="sec-head"><h3>{tr("AgentPage.scenarios")}</h3></div>
      {err && <div className="error">{err}</div>}
      <div className="seg">
        {SCEN_MODES.map(([id, t]) => <button key={id} className={mode === id ? 'on' : ''} onClick={() => setMode(id)}>{t}</button>)}
      </div>
      <div className="muted" style={{ margin: '6px 0 10px' }}>{SCEN_MODES.find((m) => m[0] === mode)[2]}{tr("AgentPage.changes_take_effect_at_once")}</div>
      {order.map((gid) => [gid, SKILL_GAMES.find((x) => x[0] === gid)[1]]).map(([gid, title], idx) => {
        const gameOn = !cur.games_off.includes(gid);
        const list = skills.filter((r) => r.game === gid && !String(r.skill).startsWith('offline') && r.status !== 'record');
        return (
          <div key={gid} className="pc-game">
            <label className="skill-row">
              <span className="skill-title"><b>{idx + 1}. {title}</b>{gameOn ? '' : tr("AgentPage.disabled_in_this_scenario")}</span>
              <span className="scen-move">
                <button type="button" className="ghost small" disabled={idx === 0} onClick={(e) => { e.preventDefault(); move(gid, -1); }} title={tr("AgentPage.earlier_in_the_queue")}>↑</button>
                <button type="button" className="ghost small" disabled={idx === order.length - 1} onClick={(e) => { e.preventDefault(); move(gid, 1); }} title={tr("AgentPage.later_in_the_queue")}>↓</button>
              </span>
              <input type="checkbox" checked={gameOn} onChange={() => toggleGame(gid)} />
            </label>
            {gameOn && list.map((r) => {
              const key = `${gid}.${r.skill}`;
              const on = !cur.skills_off.includes(key);
              const off = (r.mode || 'learn') === 'off';
              return (
                <label key={key} className={`skill-row ${on && !off ? '' : 'dim'}`} style={{ paddingLeft: 14 }}>
                  <span className="skill-title">{r.title}{off ? tr("AgentPage.disabled_in_skills") : ''}</span>
                  <input type="checkbox" checked={on} onChange={() => toggleSkill(key)} />
                </label>
              );
            })}
          </div>
        );
      })}
      <details className="hint">
        <summary>{tr("AgentPage.how_it_works")}</summary>
        <div className="muted">
          {tr("AgentPage.a_cleared_checkbox_the_game")}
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
          <h3>{tr("AgentPage.trust_levels")}</h3>
          <span className="muted">{tr("AgentPage.neural_network")} {health?.ai || tr("AgentPage.no_data")}</span>
        </div>
        {agents.filter((r) => !String(r.agent).startsWith('collector')).map((r) => (
          <div key={r.agent} className="ai-agent">
            <div className="ai-agent-name">
              <b>{AI_NAMES[r.agent] || r.agent}</b>
              <div className="muted">
                {tr("AgentPage.learned")} {r.learned}
                {r.right_cnt + r.wrong_cnt > 0 && tr("AgentPage.accuracy", { p0: Math.round((100 * r.right_cnt) / (r.right_cnt + r.wrong_cnt)) })}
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
          <summary>{tr("AgentPage.what_the_levels_mean")}</summary>
          {AI_LEVELS.map(([lv, label]) => (
            <div key={lv} className="muted"><b>{label}</b> - {AI_HINT[lv]}</div>
          ))}
        </details>
        <AiLearned decs={decs} onChange={reload} />
      </div>
      <div className="card">
        <div className="sec-head">
          <h3>{tr("AgentPage.decision_history")}</h3>
          <select value={agentF} onChange={(e) => { setAgentF(e.target.value); setMore(20); }}>
            <option value="">{tr("AgentPage.all_agents")}</option>
            {[...new Set(decs.map((d) => d.agent))].map((a) => (
              <option key={a} value={a}>{(AI_NAMES[a] || a).split(':')[0]}</option>
            ))}
          </select>
        </div>
        {hist.length === 0 && <div className="muted">{tr("AgentPage.no_decisions_yet")}</div>}
        <div className="dec-list">
          {hist.slice(0, more).map((d) => <DecisionRow key={d.id} d={d} onDone={reload} />)}
        </div>
        {hist.length > more && (
          <button className="ghost more" onClick={() => setMore(more + 30)}>{tr("AgentPage.show_more")}{hist.length - more})</button>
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
    a.action === 'click' ? tr("AgentPage.press", { p0: a.args?.text ?? '№' + a.args?.n }) : a.action === 'wait' ? tr("AgentPage.wait") : a.action;
  return (
    <details className="ai-learned" onToggle={(e) => setOpen(e.target.open)}>
      <summary>{tr("AgentPage.what_was_learned_rules_and")}</summary>
      <div className="muted">{tr("AgentPage.a_rule_becomes_working_after")}</div>
      {rules.length === 0 && <div className="muted">{tr("AgentPage.no_rules_yet")}</div>}
      {rules.map((r) => (
        <div key={r.id} className="ai-rule">
          <span>
            {r.active ? '✅' : '⏳'} {r.game}{tr("AgentPage.on_the_screen")}{r.trigger.slice(0, 80)}» → «{r.button}{tr("AgentPage.applied")} {r.hits}
          </span>
          <button className="ghost" onClick={async () => { await api.aiRuleDelete(r.id); load(); }}>{tr("AgentPage.delete")}</button>
        </div>
      ))}
      {answers.length > 0 && <div className="ai-sub muted">{tr("AgentPage.your_answers_the_agent_repeats")}</div>}
      {answers.map((d) => (
        <div key={d.id} className="ai-rule">
          <span>
            {AI_NAMES[d.agent] || d.agent}: {String(d.question || '').slice(0, 70)} → {label(act(d))}
          </span>
          <button className="ghost" onClick={async () => { await api.aiForget(d.id); onChange(); }}>{tr("AgentPage.forget")}</button>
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
const slotLabel = (s, gid) => (s === null ? tr("AgentPage.not_on_the_pc") : s === 0 ? (gid === 'l2m' ? 'Purple 2' : tr("AgentPage.i_open_it_myself")) : tr("AgentPage.profile", { s }));
// account state for the chip: on - farming, sleep - offline farming, off - disabled, none - not on the PC
// open: the account's window is open on the PC (per the agent); false - no window, no offline: this is not "farming"
const accState = (r, open) => (r.slot === null ? 'none' : !r.enabled ? 'off' : r.offline_until ? 'sleep' : r.offline_ended ? 'ended' : open === false ? 'closed' : 'on');
const STATE_CHIP = { closed: ['chip-closed', tr("AgentPage.window_closed")], on: ['chip-ok', tr("AgentPage.farming")], off: ['chip-mute', tr("AgentPage.off_3")], none: ['chip-mute', tr("AgentPage.not_on_the_pc")] };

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
const hmLeft = (min) => tr("AgentPage.h", { p0: Math.floor(min / 60), p1: min % 60 ? tr("AgentPage.min", { p0: min % 60 }) : '' });

// Offline farming hint in the account row (the reserve refresh time is the same for all games - 03:00 UTC):
// farming - how much reserve is available and when it is best to go offline to stand exactly until the refresh (minutes, no seconds);
// already offline - a green frame if it stands until the refresh or longer, red if it will drop out earlier
const offlineHint = (r, gid, state, now = Date.now()) => {
  const R = nextRefresh(now);
  if (!isFinite(R)) return null;
  if (state === 'sleep') {
    const ok = new Date(r.offline_until).getTime() >= R;
    return { frame: ok ? 'ok' : 'bad', text: ok ? tr("AgentPage.enough_until_the_refresh", { p0: hm(R) }) : tr("AgentPage.will_drop_out_before_the", { p0: hm(R) }) };
  }
  if (state !== 'on') return null;
  const lastR = R - 86400000;
  const fresh = r.offline_left_min && r.offline_left_at && new Date(r.offline_left_at).getTime() >= lastR;
  const mins = fresh ? r.offline_left_min : 8 * 60;   // without a reading - the game's limit is 8 h per day (your message of 01.12)
  const start = R - mins * 60000;
  const when = start <= now ? tr("AgentPage.can_go_now") : tr("AgentPage.go_offline_at", { p0: hm(Math.ceil(start / 60000) * 60000) });
  return { frame: null, text: tr("AgentPage.reserve", { p0: fresh ? '' : '≈', p1: hmLeft(Math.round(mins)), when }) };
};

function AccRow({ r, gid, set, count, sendOff, sent, picked, togglePick, winOpen }) {
  const [open, setOpen] = useState(false);
  const s = accState(r, winOpen);
  const hint = offlineHint(r, gid, s);
  const [cls0, text] = s === 'sleep' ? ['chip-sleep', tr("AgentPage.until", { p0: hm(r.offline_until), p1: lastsToRefresh(r.offline_until) ? ' ✓' : '' })]
    : s === 'ended' ? ['chip-ended', tr("AgentPage.ended", { p0: hm(r.offline_ended) })] : STATE_CHIP[s];
  const cls = hint && hint.frame ? `${cls0} frame-${hint.frame}` : cls0;
  return (
    <div className={`acc ${open ? 'open' : ''}`}>
      <div className="acc-line">
        {r.slot !== null && togglePick ? (
          <input type="checkbox" className="acc-pick" checked={!!picked} title={tr("AgentPage.select_the_window_for_the")}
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
            title={tr("AgentPage.send_this_window_to_offline")}
            onClick={() => sendOff([{ game: gid, nick: r.nickname }], r.nickname)}>{sent ? '⏳' : '💤'}</button>
        ) : <span className="acc-off-gap" />}
      </div>
      {open && (
        <div className="acc-edit">
          <div className="muted">{tr("AgentPage.where_to_launch")}</div>
          <div className="seg">
            {[null, 1, 2, 0].map((x) => (
              <button key={String(x)} className={r.slot === x ? 'on' : ''} onClick={() => set(r.id, { slot: x })}>
                {slotLabel(x, gid)}
              </button>
            ))}
          </div>
          {gid === 'l2m' && r.slot !== null && (
            <>
              <div className="muted">{tr("AgentPage.queue_in_this_order_the")}</div>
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
                {r.enabled ? tr("AgentPage.turn_farming_off") : tr("AgentPage.turn_farming_on")}
              </button>
              {r.enabled && r.offline_ended && !r.offline_until && (
                <button className="ghost" onClick={() => set(r.id, { offline_hours: null })}>{tr("AgentPage.window_set_up")}</button>
              )}
              {r.enabled && (r.offline_until ? (
                <button className="ghost" onClick={() => set(r.id, { offline_hours: null })}>{tr("AgentPage.return_from_offline")}</button>
              ) : (
                <button className="ghost" title={tr("AgentPage.the_window_is_already_closed")}
                  onClick={() => set(r.id, { offline_hours: Math.round(offHours(r, gid) * 100) / 100 })}>
                  {tr("AgentPage.mark_offline")} {leftFresh(r) ? hmLeft(r.offline_left_min) : tr("AgentPage.h_2", { p0: OFFLINE_H[gid] || 8 })} {tr("AgentPage.window_closed_2")}
                </button>
              ))}
            </div>
          )}
          {r.offline_reason && r.offline_until && <div className="muted">{tr("AgentPage.offline")} {srv(r.offline_reason)}</div>}
          {r.offline_left_min && (
            <div className="muted">
              {tr("AgentPage.game_offline_reserve")} {hmLeft(r.offline_left_min)} {tr("AgentPage.read")} {hm(r.offline_left_at)}{leftFresh(r) ? '' : tr("AgentPage.outdated")})
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const DAYS = [tr("AgentPage.mon"), tr("AgentPage.tue"), tr("AgentPage.wed"), tr("AgentPage.thu"), tr("AgentPage.fri"), tr("AgentPage.sat"), tr("AgentPage.sun")];
const daysLabel = (d) => (d.length === 7 ? tr("AgentPage.every_day") : d.join(',') === '1,2,3,4,5' ? tr("AgentPage.weekdays")
  : d.join(',') === '6,7' ? tr("AgentPage.weekends") : d.map((x) => DAYS[x - 1]).join(' '));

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
        <button className={all ? 'on' : ''} onClick={() => setAll(true)}>{tr("AgentPage.all_open_windows")}</button>
        <button className={!all ? 'on' : ''} onClick={() => setAll(false)}>{tr("AgentPage.selected")}</button>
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
        <button onClick={save} disabled={!days.length || (!all && !pick.size)}>{tr("AgentPage.save")}</button>
        <button className="ghost" onClick={onCancel}>{tr("AgentPage.cancel")}</button>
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
  const who = (r) => (r.accounts.length ? r.accounts.map((a) => `${SHORT[a.game] || a.game} ${a.nick}`).join(', ') : tr("AgentPage.all_open_windows_2"));
  return (
    <details className="pc-game off-sched" open={!!(rules && rules.length)}>
      <summary>
        <b>{tr("AgentPage.offline_on_schedule")}</b>
        <span className="muted">{rules ? (rules.filter((r) => r.enabled).length ? tr("AgentPage.rules", { length: rules.filter((r) => r.enabled).length }) : tr("AgentPage.no_rules")) : '…'}</span>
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
              {r.enabled ? tr("AgentPage.off") : tr("AgentPage.on")}</button>
            <button className="ghost small" onClick={() => setEdit(r.id)}>{tr("AgentPage.edit")}</button>
            <button className="ghost small" onClick={() => window.confirm(tr("AgentPage.delete_the_rule", { time: r.time })) && run(() => api.offScheduleDel(r.id))}>✕</button>
          </span>
        </div>
      )))}
      {edit === 'new' ? (
        <OffRuleEdit accs={accs} onCancel={() => setEdit(null)} onSave={(b) => run(() => api.offScheduleAdd(b))} />
      ) : (
        <button className="ghost small" onClick={() => setEdit('new')}>{tr("AgentPage.rule")}</button>
      )}
      <div className="muted off-note">
        {tr("AgentPage.time_is_by_the_pc")}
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
    if (!window.confirm(accounts ? tr("AgentPage.send_to_offline_farming_the", { label })
      : tr("AgentPage.send_all_open_game_windows"))) return;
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
        <h3>{tr("AgentPage.accounts_on_the_pc")}</h3>
      </div>
      <div className="pc-actions">
        <button className="ghost small" title={tr("AgentPage.the_agent_will_send_all")}
          onClick={() => sendOff(null)}>{tr("AgentPage.all_to_offline")}</button>
        <button className="ghost small" title={tr("AgentPage.the_windows_are_already_closed")}
          onClick={async () => {
            setErr('');
            try { await api.agentCommand('offline_closed'); setTimeout(reload, 4000); } catch (e) { setErr(e.message); }
          }}>{tr("AgentPage.closed_mark")}</button>
        {nPicked > 0 && (
          <>
            <button className="small" title={tr("AgentPage.closed_windows_start_by_themselves")}
              onClick={() => runPicked(false)}>{tr("AgentPage.run_the_selected")}{nPicked})</button>
            <button className="ghost small" title={tr("AgentPage.run_even_if_the_window")}
              onClick={() => runPicked(true)}>{tr("AgentPage.anyway")}</button>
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
                {act.length} {tr("AgentPage.on_the_pc")} {allOk ? tr("AgentPage.all_farm") : tr("AgentPage.farming_2", { on })}{sleep ? ` · 💤 ${sleep}` : ''}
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
        <summary>{tr("AgentPage.how_profiles_and_offline_work")}</summary>
        <div className="muted">
          {tr("AgentPage.queue_l2m_number_1_2")}
        </div>
        <div className="muted">
          {tr("AgentPage.offline_farming_the_window_is")} {OFFLINE_H.l2m} {tr("AgentPage.h_rf_and_vampir")} {OFFLINE_H.rf} {tr("AgentPage.h_and_when_the_time")}
        </div>
      </details>
    </div>
  );
}

// ---------- Journal: runs by day, the "failures only" filter, details with screenshots ----------
const dayKey = (d) => {
  const t = new Date(d);
  const diff = Math.round((new Date(new Date().toDateString()) - new Date(t.toDateString())) / 86400000);
  return diff === 0 ? tr("AgentPage.today") : diff === 1 ? tr("AgentPage.yesterday_2") : t.toLocaleDateString(locale(), { day: 'numeric', month: 'long' });
};
// 09.12: a run stopped by the owner (Stop / F12) is not a failure - the agent writes "остановлено вручную" in its summary
const isStopped = (r) => !!r.finished_at && !r.ok && /^(остановлено вручную|stopped by)/i.test(r.summary || '');
const isBad = (r) => !!r.finished_at && !r.ok && !isStopped(r);
const runRes = (r) => (r.finished_at ? (isStopped(r) ? tr("AgentPage.stopped_by_you") : r.total ? `${r.ok ? '✓' : '✗'} ${r.ready}/${r.total}` : r.ok ? tr("AgentPage.ok") : tr("AgentPage.failure")) : tr("AgentPage.in_progress"));
const runCls = (r) => (r.finished_at ? (r.ok ? 'ok' : isStopped(r) ? 'live' : 'bad') : 'live');

function Journal({ runs, open, setOpen, setBig }) {
  const [bad, setBad] = useState(false);
  const [more, setMore] = useState({});
  const list = bad ? runs.filter(isBad) : runs;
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
        <h3>{tr("AgentPage.runs")}</h3>
        <label className="muted toggle"><input type="checkbox" checked={bad} onChange={(e) => setBad(e.target.checked)} /> {tr("AgentPage.failures_only")}</label>
      </div>
      {groups.map(([day, rs], gi) => (
        <details key={day} className="run-day" open={gi === 0 && !bad ? true : bad}>
          <summary className="run-day-title muted">
            <span>{day}</span>
            <span className="run-day-sum">
              {rs.length} · {rs.filter(isBad).length ? `✗ ${rs.filter(isBad).length}` : '✓'}
            </span>
          </summary>
          {(more[day] ? rs : rs.slice(0, 8)).map((r) => (
            <React.Fragment key={r.id}>
              <button type="button" className={`run-row ${open?.id === r.id ? 'sel' : ''}`} aria-expanded={open?.id === r.id}
                onClick={() => toggle(r)}>
                <span className="run-time">{when(r.started_at).replace(/^(вчера|yesterday) /, '')}</span>
                <span className="run-kind">{TITLES[r.kind] || r.kind} <span className={`run-chev ${open?.id === r.id ? 'open' : ''}`}>▾</span></span>
                <span className={`run-res ${runCls(r)}`}>{runRes(r)}</span>
                <span className="run-src muted">{src(r.source)}</span>
              </button>
              {open?.id === r.id && (
                <div className="run-detail">
                  {open.summary && <div className="muted run-sum">{srv(open.summary)}</div>}
                  <div className="agent-events">
                    {open.events.map((e) => (
                      <div key={e.id} className={`ev ev-${e.level}`}>
                        <span className="ev-time">{new Date(e.ts).toLocaleTimeString(locale())}</span>
                        <span className="ev-msg">{e.msg}</span>
                        {e.image && <img src={`data:image/jpeg;base64,${e.image}`} alt="" onClick={() => setBig(e.image)} />}
                      </div>
                    ))}
                  </div>
                  <button type="button" className="ghost small run-close" onClick={() => setOpen(null)}>{tr("AgentPage.collapse_2")}</button>
                </div>
              )}
            </React.Fragment>
          ))}
          {rs.length > 8 && !more[day] && (
            <button type="button" className="ghost small more" onClick={() => setMore({ ...more, [day]: true })}>
              {tr("AgentPage.show_more_2")} {rs.length - 8}
            </button>
          )}
        </details>
      ))}
      {!list.length && <div className="muted">{bad ? tr("AgentPage.no_failures") : tr("AgentPage.no_runs_yet")}</div>}
    </div>
  );
}

// ---------- Control panel: status, questions to you, main buttons, the last run ----------
// ---------- Quality board: fast, accurate, learning, autonomous ----------
const GUESS_L = { blind: tr("AgentPage.blind"), retry: tr("AgentPage.retries"), unknown: tr("AgentPage.not_recognized"), ai: tr("AgentPage.called_the_ai"), fail: tr("AgentPage.failures") };
const HUMAN_L = { asked: tr("AgentPage.questions_to_you"), stop: tr("AgentPage.manual_stops"), manual: tr("AgentPage.requests_to_do_it_manually") };
const mmss = (s) => (s == null ? '—' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`);
const total = (o) => Object.entries(o || {}).reduce((a, [k, v]) => a + (k === 'by_text' ? 0 : Number(v) || 0), 0);
const WEAK_RX = [[/вслепую/, tr("AgentPage.blind_click")], [/экономии не открылось|-й попытки/, tr("AgentPage.sleep_not_on_the_first")],
  [/ИИ Оператор/, tr("AgentPage.called_the_ai")], [/не узнан/, tr("AgentPage.screen_not_recognized")], [/ПРОВАЛ/, tr("AgentPage.failure_2")], [/попытка/, tr("AgentPage.repeated_attempt")]];
function weakLabel(k) {
  const game = /Lineage2M/.test(k) ? 'L2M' : /RF Online/.test(k) ? 'RF' : /Vampir/.test(k) ? 'Vampir' : '';
  const scr = (k.match(/'([a-z0-9_]+)'/) || [])[1];
  const what = (WEAK_RX.find(([rx]) => rx.test(k)) || [null, k.slice(0, 60)])[1];
  return [[game, scr].filter(Boolean).join(' '), what].filter(Boolean).join(': ');
}
function Delta({ now, base, unit = 'num', lowerBetter = true }) {
  if (now == null || base == null) return null;
  const d = now - base;
  if (Math.abs(d) < (unit === 'time' ? 15 : 1)) return <span className="sb-d muted">{tr("AgentPage.as_usual")}</span>;
  const good = lowerBetter ? d < 0 : d > 0;
  const txt = unit === 'time' ? mmss(Math.abs(d)) : Math.abs(Math.round(d));
  return <span className={`sb-d ${good ? 'good' : 'bad'}`}>{d < 0 ? '−' : '+'}{txt} {tr("AgentPage.to_the_week")}</span>;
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
    return <div className="card sb"><h3>{tr("AgentPage.board")}</h3><div className="muted small-t">{tr("AgentPage.metrics_will_appear_after_the")}</div></div>;
  }
  return (
    <div className="card sb">
      <div className="sec-head">
        <h3>{tr("AgentPage.board")}</h3>
        {lf && <span className="muted small-t">{tr("AgentPage.full_cycle_2")} {new Date(lf.at).toLocaleString(locale(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>}
      </div>
      <div className="sb-grid">
        <div className="sb-tile">
          <div className="sb-t">{tr("AgentPage.speed")}</div>
          <b>{lf ? mmss(lf.secs) : '—'}</b>
          <Delta now={lf?.secs} base={wk?.secs} unit="time" />
          {lf && (
            <details>
              <summary className="muted small-t">{tr("AgentPage.stages")}</summary>
              {Object.entries(lf.stages || {}).map(([n, v]) => (
                <div key={n} className="sb-row small-t"><span>{n}</span><span>{mmss(v)}{wk?.stages?.[n] != null && <span className="muted"> / {mmss(wk.stages[n])}</span>}</span></div>
              ))}
              {wk && <div className="muted small-t">{tr("AgentPage.vs_the_weekly_average")}{wk.runs})</div>}
            </details>
          )}
        </div>
        <div className="sb-tile">
          <div className="sb-t">{tr("AgentPage.accuracy_2")}</div>
          <b>{lf ? lf.guesses : '—'}</b>
          <span className="muted small-t">{tr("AgentPage.guesses_per_cycle")}</span>
          <Delta now={lf?.guesses} base={wk?.guesses} />
          <div className="sb-bars" title={tr("AgentPage.guesses_by_day_7_days")}>
            {days.map((d) => <i key={d.day} style={{ height: `${Math.max(4, (total(d.guess) / gMax) * 100)}%` }} />)}
          </div>
          {lf && (
            <details>
              <summary className="muted small-t">{tr("AgentPage.from_what")}</summary>
              {Object.entries(lf.guess || {}).filter(([k, v]) => v && GUESS_L[k]).map(([k, v]) => (
                <div key={k} className="sb-row small-t"><span>{GUESS_L[k]}</span><span>{v}</span></div>
              ))}
              {lf.text > 0 && (
                <div className="sb-row small-t muted" title={tr("AgentPage.the_screen_was_recognized_by")}>
                  <span>{tr("AgentPage.recognized_by_text_normal")}</span><span>{lf.text}</span>
                </div>
              )}
            </details>
          )}
        </div>
        <div className="sb-tile">
          <div className="sb-t">{tr("AgentPage.learning_3")}</div>
          <b>{learnWeek.n}</b>
          <span className="muted small-t">{tr("AgentPage.new_rules_this_week")}</span>
          <span className="muted small-t">{tr("AgentPage.learned_applied")} {learnWeek.r}</span>
        </div>
        <div className="sb-tile">
          <div className="sb-t">{tr("AgentPage.autonomy")}</div>
          <b>{humToday}</b>
          <span className="muted small-t">{tr("AgentPage.your_interventions_today")}</span>
          <Delta now={humToday} base={humAvg} />
          {humToday > 0 && (
            <details>
              <summary className="muted small-t">{tr("AgentPage.which")}</summary>
              {Object.entries(today.human || {}).filter(([, v]) => v).map(([k, v]) => (
                <div key={k} className="sb-row small-t"><span>{HUMAN_L[k] || k}</span><span>{v}</span></div>
              ))}
            </details>
          )}
        </div>
      </div>
      {(sb.weak || []).length > 0 && (
        <div className="sb-weak">
          <div className="muted small-t">{tr("AgentPage.what_to_fix_first_this")}</div>
          {sb.weak.slice(0, 5).map((w) => (
            <div key={w.k} className="sb-row small-t" title={w.k}><span>{weakLabel(w.k)}</span><span className="muted">×{w.n}</span></div>
          ))}
        </div>
      )}
    </div>
  );
}

const TABS = [
  ['pult', tr("AgentPage.control_panel")],
  ['acc', tr("AgentPage.accounts")],
  ['scen', tr("AgentPage.scenarios_2")],
  ['ai', tr("AgentPage.ai_team")],
  ['log', tr("AgentPage.journal")],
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
    if (kind === 'full' && !window.confirm(tr("AgentPage.start_the_full_cycle_all"))) return;
    if (kind === 'offline_send' && !window.confirm(tr("AgentPage.send_all_open_game_windows"))) return;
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
  const recentBad = runs.slice(0, 10).filter(isBad).length;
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
      ? tr("AgentPage.online", { p0: st.state && st.state !== 'idle'
          ? ' · ' + (paused ? tr("AgentPage.i_am_playing_until", { p0: st.state.slice(6) }) : st.state.replace('busy:', tr("AgentPage.busy")))
          : tr("AgentPage.waiting") })
      : tr("AgentPage.agent_is_off", { p0: st.lastSeen ? tr("AgentPage.was_online") + when(st.lastSeen) : '' })
    : tr("AgentPage.checking");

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
                <div className={`agent-online ${st?.online ? 'on' : 'off'}`}>{tr("AgentPage.agent")} {statusLine}</div>
                {pending && (
                  <div className="muted small-t">
                    «{TITLES[pending.kind] || pending.kind}»: {pending.status === 'running' ? tr("AgentPage.running") : st && !st.online ? tr("AgentPage.will_run_when_the_agent") : tr("AgentPage.waiting_for_the_pc")}
                  </div>
                )}
              </div>
              {busy && <button className="agent-stop small" onClick={() => send('stop')}>{tr("AgentPage.stop_2")}</button>}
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
                  {warns.length ? `⚠️ ${warns.join(' · ')}` : tr("AgentPage.pc_is_fine")}
                </summary>
                <div className="muted small-t">
                  {healthText(st.health)}{Date.now() - st.health.at > 15 * 60 * 1000 && tr("AgentPage.data_is_outdated")}
                </div>
              </details>
            )}
            {err && <div className="error">{err}</div>}
          </div>

          {asks.length > 0 && (
            <details className="card asks">
              <summary><b>{tr("AgentPage.your_decision_is_needed")} {asks.length}</b></summary>
              {asks.map((d) => <AiDecision key={d.id} d={d} onDone={loadDecs} />)}
            </details>
          )}

          <div className="card">
            <div className="pult-main">
              <button onClick={() => send('check')} disabled={!!pending} title={KINDS[0].hint}>{tr("AgentPage.check_the_games")}</button>
              <div className="pult-diamonds">{diamonds}</div>
            </div>
            <div className="pult-more">
              <details className="drop">
                <summary>{tr("AgentPage.run")}</summary>
                <div className="drop-list">
                  {KINDS.filter((k) => k.kind !== 'check').map((k) => (
                    <button key={k.kind} className="ghost" title={k.hint || ''} onClick={() => send(k.kind)} disabled={!!pending}>{k.label}</button>
                  ))}
                </div>
              </details>
              <details className="drop">
                <summary>{paused ? tr("AgentPage.until_2", { p0: st.state.slice(6) }) : tr("AgentPage.i_am_playing")}</summary>
                <div className="drop-list">
                  {[['pause1', tr("AgentPage.1_hour")], ['pause2', tr("AgentPage.2_hours")], ['pause4', tr("AgentPage.4_hours")]].map(([k, l]) => (
                    <button key={k} className="ghost" onClick={() => send(k)} disabled={!!pending}>{tr("AgentPage.pause_for")} {l}</button>
                  ))}
                  {paused && <button onClick={() => send('resume')} disabled={!!pending}>{tr("AgentPage.cancel_the_pause")}</button>}
                </div>
              </details>
            </div>
          </div>

          {runs.length > 0 && (
            <div className="card">
              <div className="sec-head">
                <h3>{tr("AgentPage.latest")}</h3>
                <button className="ghost small" onClick={() => setTab('log')}>{tr("AgentPage.the_whole_journal")}</button>
              </div>
              {runs.slice(0, 3).map((r) => (
                <button type="button" key={r.id} className="run-row"
                  onClick={async () => { setOpen(await api.agentRun(r.id)); setTab('log'); }}>
                  <span className="run-time">{when(r.started_at)}</span>
                  <span className="run-kind">{TITLES[r.kind] || r.kind}</span>
                  <span className={`run-res ${runCls(r)}`}>{runRes(r)}</span>
                </button>
              ))}
              {lastRun && lastRun.summary && <div className="muted small-t run-sum">{String(srv(lastRun.summary)).slice(0, 220)}</div>}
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
