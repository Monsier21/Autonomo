import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';

import { tr } from '../i18n';
// Live scheme of the agent team: updates every 5 s (PC status) and 15 s (AI agents).
// Colors: green - working, blue - busy now, yellow - needs attention, red - problem, gray - disabled/no data.
const GAME_TITLES = { rf: 'RF Online', vampir: 'Vampir', l2m: 'Lineage2M' };
const LEVEL = { off: tr("TeamScheme.off"), watch: tr("TeamScheme.observes"), suggest: tr("TeamScheme.asks_you"), learn: tr("TeamScheme.learning"), auto: tr("TeamScheme.auto") };
const mmss = (s) => `${Math.floor((s || 0) / 60)}:${String(Math.round((s || 0) % 60)).padStart(2, '0')}`;

const ago = (iso) => {
  if (!iso) return '';
  const t = typeof iso === 'number' ? iso : Date.parse(iso);
  if (!t) return '';
  const m = Math.round((Date.now() - t) / 60000);
  return m < 1 ? tr("TeamScheme.just_now") : m < 60 ? tr("TeamScheme.min_ago", { m }) : m < 1440 ? tr("TeamScheme.h_ago", { p0: Math.round(m / 60) }) : tr("TeamScheme.d_ago", { p0: Math.round(m / 1440) });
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
      /* later */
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

  // --- nodes
  const disp = !online
    ? { color: 'red', line: tr("TeamScheme.agent_is_off") }
    : state.startsWith('pause:')
      ? { color: 'yellow', line: tr("TeamScheme.i_am_playing_until", { p0: state.slice(6) }) }
      : busy
        ? { color: 'blue', line: tr("TeamScheme.busy", { busy }) }
        : { color: 'green', line: tr("TeamScheme.waiting_for_commands") };

  const games = ['rf', 'vampir', 'l2m'].map((g) => {
    const n = t.windows?.[g];
    const miss = t.watch_missing?.[g] || [];
    const maint = (t.scout?.maintenance || []).some((m) => String(m).toLowerCase().startsWith(g.slice(0, 2)));
    const active = busy === g || ['full', 'check', 'diamonds', 'collect', 'offline_send'].includes(busy);
    return {
      g,
      color: maint ? 'yellow' : active ? 'blue' : n == null ? 'grey' : miss.length ? 'yellow' : n > 0 ? 'green' : 'grey',
      line: maint ? tr("TeamScheme.maintenance") : n == null ? tr("TeamScheme.no_data") : tr("TeamScheme.windows", { n }) + (miss.length ? tr("TeamScheme.missing", { p0: miss.slice(0, 2).join(', ') }) : ''),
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
    { title: tr("TeamScheme.operator"), color: op.level === 'off' ? 'grey' : op.unchecked ? 'yellow' : 'green',
      line: `${LEVEL[op.level] || '—'}` + (op.unchecked ? tr("TeamScheme.awaiting_answers", { unchecked: op.unchecked }) : tr("TeamScheme.learned", { p0: op.learned || 0 })) },
    { title: tr("TeamScheme.anchor_repairer"), color: t.fixer?.pending ? 'yellow' : fixer.level === 'off' ? 'grey' : 'green',
      line: t.fixer?.pending ? tr("TeamScheme.waits_for_accept", { pending: t.fixer.pending }) : tr("TeamScheme.images_are_fine") },
    { title: tr("TeamScheme.tester"), color: tester.bad || tester.text_bad || tester.reh_bad ? 'red' : tester.total ? 'green' : 'grey',
      line: tester.total ? [tr("TeamScheme.screens", { p0: tester.total - (tester.bad || 0), total: tester.total }),
        tester.text_total ? tr("TeamScheme.text", { p0: tester.text_total - (tester.text_bad || 0), text_total: tester.text_total }) : null,
        tester.reh_total ? tr("TeamScheme.rehearsals", { p0: tester.reh_total - (tester.reh_bad || 0), reh_total: tester.reh_total }) : null]
        .filter(Boolean).join(' · ') : tr("TeamScheme.collecting_screens") },
    { title: tr("TeamScheme.failure_analyzer"), color: analyst.warnings ? 'yellow' : analyst.at ? 'green' : 'grey',
      line: analyst.at ? (analyst.warnings ? tr("TeamScheme.warnings", { run: analyst.run, warnings: analyst.warnings }) : tr("TeamScheme.clean", { run: analyst.run })) : tr("TeamScheme.waiting_for_a_run") },
    { title: tr("TeamScheme.predictor"), color: pred.warnings ? 'yellow' : pred.at ? 'green' : 'grey',
      line: pred.at ? (pred.warnings ? tr("TeamScheme.warnings_2", { warnings: pred.warnings }) : tr("TeamScheme.no_risks_seen")) : tr("TeamScheme.once_a_day") },
    { title: tr("TeamScheme.scout"), color: (t.scout?.maintenance || []).length ? 'yellow' : 'green',
      line: (t.scout?.maintenance || []).length ? tr("TeamScheme.maintenance_2", { p0: t.scout.maintenance.join(', ') })
        : t.scout?.last ? tr("TeamScheme.checked", { at: t.scout.last.at, p1: t.scout.last.new ? tr("TeamScheme.new", { new: t.scout.last.new }) : tr("TeamScheme.nothing_new") }) : tr("TeamScheme.no_maintenance") },
    { title: tr("TeamScheme.reward_collector"), color: busy === 'collect' ? 'blue' : col.level === 'off' ? 'grey' : 'green',
      line: busy === 'collect' ? tr("TeamScheme.collecting_rewards") : `${col.level === 'auto' ? tr("TeamScheme.auto") : col.level === 'off' ? tr("TeamScheme.off") : tr("TeamScheme.learning")}`
        + (t.collector?.last ? tr("TeamScheme.collection", { p0: String(t.collector.last).slice(5).split('-').reverse().join('.') }) : tr("TeamScheme.has_not_collected_yet")) },
    { title: tr("TeamScheme.log_analyzer"), color: !crew.reader_at ? 'grey' : crew.reader_keys ? 'yellow' : 'green',
      line: crew.reader_at ? tr("TeamScheme.remarks", { p0: crew.reader_at.slice(5), p1: crew.reader_keys || 0 }) : tr("TeamScheme.waiting_for_a_run") },
    { title: tr("TeamScheme.storekeeper"), color: crew.stock ? 'green' : 'grey',
      line: crew.stock ? tr("TeamScheme.accounts", { stock: crew.stock, p1: crew.stock_at ? ` · ${crew.stock_at.slice(5, 16)}` : '' }) : tr("TeamScheme.waiting_for_the_bag_analysis") },
    { title: tr("TeamScheme.timekeeper"), color: crew.time ? 'green' : 'grey', line: crew.time || tr("TeamScheme.no_data") },
    { title: tr("TeamScheme.offline_farming"), color: busy === 'offline_send' ? 'blue' : off.level === 'off' ? 'grey' : 'green',
      line: busy === 'offline_send' ? tr("TeamScheme.sends_windows_to_offline")
        : tr("TeamScheme.offline", { p0: t.offline?.n ?? '—', p1: t.offline_last ? ` · ${t.offline_last.at} ${t.offline_last.text}` : '' }) },
  ];
  const lf = sb?.last_full;
  const wk = sb?.week_full;
  const gpu = h.gpu || {};
  const warn = h.reboot_pending || gpu.temp >= 85 || h.ram >= 92 || (h.disk_free_gb != null && h.disk_free_gb < 10);
  const nodesSvc = [
    { title: tr("TeamScheme.pc_watchdog"), color: stale ? 'grey' : warn ? 'yellow' : 'green',
      line: gpu.temp != null ? tr("TeamScheme.gpu_w_ram", { p0: Math.round(gpu.temp), p1: Math.round(gpu.power || 0), p2: Math.round(h.ram || 0) }) : tr("TeamScheme.no_data") },
    { title: tr("TeamScheme.neural_network_ollama"), color: aiOk ? 'green' : h.ai ? 'red' : 'grey', line: h.ai || tr("TeamScheme.no_data") },
    { title: tr("TeamScheme.secretary"), color: 'green', line: t.quiet ? tr("TeamScheme.quiet_hours_in_the_summary", { p0: t.queue || 0 }) : tr("TeamScheme.in_the_summary", { p0: t.queue || 0 }) },
    { title: tr("TeamScheme.database_backup"), color: t.backup ? 'green' : 'yellow', line: t.backup ? t.backup.slice(0, 16) : tr("TeamScheme.none_yet") },
    { title: tr("TeamScheme.deployer"), color: !t.deploy?.at ? 'grey' : t.deploy.ok ? 'green' : 'red',
      line: t.deploy?.at ? `${t.deploy.at.slice(5).replace('-', '.')} · ${t.deploy.ok ? tr("TeamScheme.updated") : tr("TeamScheme.failed_rolled_back")}` : tr("TeamScheme.no_updates") },
    { title: tr("TeamScheme.deletion_guard"), color: sd.on === false ? 'red' : sd.n ? 'green' : 'green',
      line: sd.on === false ? tr("TeamScheme.disabled_delete_off") : tr("TeamScheme.journal_rec", { p0: sd.n || 0, p1: sd.last ? ` · ${sd.last.slice(5, 16)}` : '' }) },
    { title: tr("TeamScheme.quality_board"), color: !lf ? 'grey' : wk && lf.guesses > (wk.guesses || 0) * 1.2 ? 'yellow' : 'green',
      line: lf ? tr("TeamScheme.cycle_guesses", { p0: mmss(lf.secs), guesses: lf.guesses }) : tr("TeamScheme.waiting_for_a_full_cycle") },
  ];

  // --- layout (viewBox 1000 x 520)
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
      <h3>{tr("TeamScheme.agent_team_scheme_live")}</h3>
      <div className="muted ts-legend">
        <span className="ts-dot ts-green" /> {tr("TeamScheme.working")} <span className="ts-dot ts-blue" /> {tr("TeamScheme.busy_now")}{' '}
        <span className="ts-dot ts-yellow" /> {tr("TeamScheme.needs_attention")} <span className="ts-dot ts-red" /> {tr("TeamScheme.problem")}{' '}
        <span className="ts-dot ts-grey" /> {tr("TeamScheme.off_no_data")} {h.at ? tr("TeamScheme.pc", { p0: ago(h.at) }) : tr("TeamScheme.the_pc_has_not_sent")}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="ts-svg" role="img" aria-label={tr("TeamScheme.agent_team_scheme")}>
        {/* dispatcher -> games */}
        {gx.map((x, i) => (
          <Edge key={i} x1={top.x + 100} y1={top.y + 62} x2={x + 100} y2={130} live={games[i].color === 'blue'} />
        ))}
        {/* dispatcher -> AI and services */}
        <Edge x1={top.x + 100} y1={top.y + 62} x2={500} y2={250} live={false} />
        <Node x={top.x} y={top.y} title={tr("TeamScheme.dispatcher_agent_v3")} line={disp.line} color={disp.color} />
        {games.map((g, i) => (
          <Node key={g.g} x={gx[i]} y={130} title={GAME_TITLES[g.g]} line={g.line} color={g.color} />
        ))}
        <text x="20" y="245" className="ts-group">{tr("TeamScheme.ai_agents")}</text>
        {nodesAi.map((n, i) => (
          <Node key={n.title} x={col4(i)} y={row(255, i)} w={235} title={n.title} line={n.line} color={n.color} />
        ))}
        <text x="20" y={svcY - 10} className="ts-group">{tr("TeamScheme.services")}</text>
        {nodesSvc.map((n, i) => (
          <Node key={n.title} x={col4(i)} y={row(svcY, i)} w={235} title={n.title} line={n.line} color={n.color} />
        ))}
        <text x="20" y={H - 10} className="ts-foot">{tr("TeamScheme.updates_every_5_s_agent")}</text>
      </svg>
    </div>
  );
}
