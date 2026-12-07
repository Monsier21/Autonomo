require('dotenv').config();
const express = require('express');
const cors = require('cors');
const bcrypt = require('bcryptjs');
const jwt = require('jsonwebtoken');
const pool = require('./db');
const auth = require('./auth');
const multer = require('multer');
const { calc, grossFromNet } = require('./calc');

const app = express();
app.use(cors());
app.use(express.json({ limit: '30mb' })); // a large limit is needed for importing a data copy

// Forward errors of async handlers to the common handler so the server does not crash
const wrap = (fn) => (req, res, next) => Promise.resolve(fn(req, res, next)).catch(next);

const sign = (userId) =>
  jwt.sign({ sub: userId }, process.env.JWT_SECRET, { expiresIn: '7d' });

// Idempotent migration: adds new fields to an already existing database
async function migrate() {
  await pool.query(`
    ALTER TABLE IF EXISTS agent_runs ADD COLUMN IF NOT EXISTS metrics JSONB;
    ALTER TABLE users ADD COLUMN IF NOT EXISTS fee_percent NUMERIC(5,2) NOT NULL DEFAULT 10;
    ALTER TABLE users ADD COLUMN IF NOT EXISTS rub_to_uah NUMERIC(10,4) NOT NULL DEFAULT 0.52;
    ALTER TABLE users ADD COLUMN IF NOT EXISTS usd_rate NUMERIC(10,4) NOT NULL DEFAULT 0;
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS login VARCHAR(100);
    ALTER TABLE currencies ADD COLUMN IF NOT EXISTS rate NUMERIC(18,4) NOT NULL DEFAULT 0;
    ALTER TABLE currencies ALTER COLUMN amount TYPE NUMERIC(18,4);
    CREATE TABLE IF NOT EXISTS game_settings (
      user_id     INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      game        VARCHAR(100) NOT NULL,
      fee_percent NUMERIC(5,2) NOT NULL,
      PRIMARY KEY (user_id, game)
    );
    ALTER TABLE game_settings ADD COLUMN IF NOT EXISTS rate NUMERIC(18,4) NOT NULL DEFAULT 0;
    -- FP rate unit: 1 (per 1 piece), 1000 (per 1k) or 1000000 (per 1kk)
    ALTER TABLE game_settings ADD COLUMN IF NOT EXISTS rate_unit INTEGER NOT NULL DEFAULT 1;
    -- Rate currency: RUB, UAH or USD
    ALTER TABLE game_settings ADD COLUMN IF NOT EXISTS rate_currency VARCHAR(3) NOT NULL DEFAULT 'RUB';
    ALTER TABLE sales ADD COLUMN IF NOT EXISTS rate_currency VARCHAR(3) NOT NULL DEFAULT 'RUB';
    -- Own FP rate of a game server (optional; if not set - the game's common rate). Unit and currency - as for the game.
    CREATE TABLE IF NOT EXISTS server_rates (
      user_id INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      game    VARCHAR(100) NOT NULL,
      server  VARCHAR(100) NOT NULL,
      rate    NUMERIC(18,4) NOT NULL,
      PRIMARY KEY (user_id, game, server)
    );
    -- Game tab order and "favorites" (they come first)
    ALTER TABLE game_settings ADD COLUMN IF NOT EXISTS sort_order INTEGER;
    ALTER TABLE game_settings ADD COLUMN IF NOT EXISTS favorite BOOLEAN NOT NULL DEFAULT false;
    -- Diamond measurement history (written by the script on the PC, only when the number changed)
    CREATE TABLE IF NOT EXISTS diamonds_history (
      id            SERIAL PRIMARY KEY,
      account_id    INTEGER       NOT NULL REFERENCES game_accounts(id) ON DELETE CASCADE,
      currency_name VARCHAR(50)   NOT NULL,
      amount        NUMERIC(18,4) NOT NULL,
      recorded_at   TIMESTAMPTZ   NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS idx_diamonds_history_acc ON diamonds_history(account_id, recorded_at);
    -- Local AI agents: each one's trust level and the journal of their decisions (you review - they learn from your rating)
    CREATE TABLE IF NOT EXISTS ai_agents (
      agent  VARCHAR(30) PRIMARY KEY,
      level  VARCHAR(10) NOT NULL DEFAULT 'watch'
    );
    CREATE TABLE IF NOT EXISTS ai_decisions (
      id          SERIAL PRIMARY KEY,
      agent       VARCHAR(30) NOT NULL,
      key         VARCHAR(80),
      created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      mode        VARCHAR(10) NOT NULL,
      status      VARCHAR(12) NOT NULL DEFAULT 'new',
      question    TEXT,
      answer      JSONB,
      correction  JSONB,
      note        TEXT,
      image       TEXT,
      decided_at  TIMESTAMPTZ
    );
    CREATE INDEX IF NOT EXISTS idx_ai_decisions_agent ON ai_decisions(agent, id);
    -- Learned rules of the AI operator ("this text on the screen -> press this button"): visible and deletable in the app
    CREATE TABLE IF NOT EXISTS ai_rules (
      id          SERIAL PRIMARY KEY,
      agent       VARCHAR(30) NOT NULL DEFAULT 'operator',
      game        VARCHAR(20) NOT NULL,
      trigger     TEXT NOT NULL,
      button      VARCHAR(80) NOT NULL,
      hits        INTEGER NOT NULL DEFAULT 1,
      active      BOOLEAN NOT NULL DEFAULT false,
      created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      UNIQUE (agent, game, trigger, button)
    );
    INSERT INTO ai_agents (agent, level) VALUES ('scout', 'watch'), ('collector', 'watch'), ('operator', 'auto'), ('fixer', 'suggest') ON CONFLICT DO NOTHING;
    -- Collector: own trust level per game (the starting value is the current common one)
    INSERT INTO ai_agents (agent, level) SELECT g.name, a.level FROM ai_agents a, (VALUES ('collector_rf'), ('collector_vampir'), ('collector_l2m')) AS g(name) WHERE a.agent = 'collector' ON CONFLICT DO NOTHING;
    -- Account registry on the PC: which launcher profile (1, 2) an account has and whether its farming is on
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS pc_slot SMALLINT;
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS pc_enabled BOOLEAN NOT NULL DEFAULT true;
    -- Offline farming: the account's window is closed on purpose (the game farms offline) - the agent does not open it until this time
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS offline_until TIMESTAMPTZ;
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS offline_reason TEXT;
    -- Account queue on the PC (1, 2, 3...): in this order the agent launches, checks and reads diamonds
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS pc_order SMALLINT;
    -- Offline reserve: how long the game lets you farm without a window (the agent reads it from the game screen)
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS offline_left_min SMALLINT;
    ALTER TABLE game_accounts ADD COLUMN IF NOT EXISTS offline_left_at TIMESTAMPTZ;
    -- Reward Collector skills: the agent sends the list, you set the checkboxes (enabled NULL - as the agent's default)
    CREATE TABLE IF NOT EXISTS collector_skills (
      game       VARCHAR(20) NOT NULL,
      skill      VARCHAR(40) NOT NULL,
      title      TEXT NOT NULL,
      status     VARCHAR(10) NOT NULL DEFAULT 'learn',
      sort       INTEGER NOT NULL DEFAULT 0,
      enabled    BOOLEAN,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (game, skill)
    );
    -- Skill mode: off - disabled, learn - learning (asks), auto - does it itself (only it runs on schedule)
    ALTER TABLE collector_skills ADD COLUMN IF NOT EXISTS mode VARCHAR(8);
    UPDATE collector_skills cs SET mode = CASE
      WHEN cs.enabled IS FALSE OR cs.status = 'record' THEN 'off'
      WHEN cs.status = 'ready' AND (SELECT level FROM ai_agents WHERE agent = 'collector_' || cs.game) = 'auto' THEN 'auto'
      ELSE 'learn' END WHERE cs.mode IS NULL;
    -- Scenario builder: for each mode (morning - morning and auto-collect, collect - manual collect) the disabled games and skills
    CREATE TABLE IF NOT EXISTS scenario_config (
      mode       VARCHAR(20) PRIMARY KEY,
      games_off  TEXT[] NOT NULL DEFAULT '{}',
      skills_off TEXT[] NOT NULL DEFAULT '{}',
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    ALTER TABLE scenario_config ADD COLUMN IF NOT EXISTS game_order TEXT[] NOT NULL DEFAULT '{}';
    -- Agent v3 on the PC: the command queue from the app, runs and their events (a feed with snapshots)
    CREATE TABLE IF NOT EXISTS agent_commands (
      id          SERIAL PRIMARY KEY,
      kind        VARCHAR(20) NOT NULL,
      status      VARCHAR(12) NOT NULL DEFAULT 'queued',
      created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      started_at  TIMESTAMPTZ,
      finished_at TIMESTAMPTZ,
      ok          BOOLEAN,
      summary     TEXT
    );
    CREATE TABLE IF NOT EXISTS agent_runs (
      id          SERIAL PRIMARY KEY,
      kind        VARCHAR(20),
      source      VARCHAR(80),
      started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
      finished_at TIMESTAMPTZ,
      ok          BOOLEAN,
      ready       INTEGER,
      total       INTEGER,
      summary     TEXT
    );
    ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS metrics JSONB;
    -- command parameters (offline_send: which accounts to send offline)
    ALTER TABLE agent_commands ADD COLUMN IF NOT EXISTS args JSONB;
    -- offline on schedule: time (PC local time), weekdays (1 - Mon), accounts ([] - all open windows)
    CREATE TABLE IF NOT EXISTS offline_schedule (
      id         SERIAL PRIMARY KEY,
      time_hm    VARCHAR(5) NOT NULL,
      days       INT[] NOT NULL DEFAULT '{1,2,3,4,5,6,7}',
      accounts   JSONB NOT NULL DEFAULT '[]',
      enabled    BOOLEAN NOT NULL DEFAULT true,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE TABLE IF NOT EXISTS agent_events (
      id      SERIAL PRIMARY KEY,
      run_id  INTEGER NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
      ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
      level   VARCHAR(10),
      game    VARCHAR(10),
      client  INTEGER,
      msg     TEXT,
      image   TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_agent_events_run ON agent_events(run_id, id);
    -- When the account's diamonds were last read by the script and when they were last NOT read (and why)
    CREATE TABLE IF NOT EXISTS diamonds_status (
      account_id  INTEGER PRIMARY KEY REFERENCES game_accounts(id) ON DELETE CASCADE,
      ok_at       TIMESTAMPTZ,
      fail_at     TIMESTAMPTZ,
      fail_reason VARCHAR(200)
    );
    -- Script reports of diamond reading (the last ~40 runs, for debugging)
    CREATE TABLE IF NOT EXISTS diamonds_reports (
      id         SERIAL PRIMARY KEY,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      html       TEXT        NOT NULL
    );

    -- Sales history: a snapshot of the row and calculation at the time of the sale.
    -- account_id is nulled when the account is deleted, while the history record itself stays.
    CREATE TABLE IF NOT EXISTS sales (
      id          SERIAL PRIMARY KEY,
      user_id     INTEGER       NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      account_id  INTEGER       REFERENCES game_accounts(id) ON DELETE SET NULL,
      game        VARCHAR(100)  NOT NULL,
      server      VARCHAR(100),
      nickname    VARCHAR(100)  NOT NULL,
      login       VARCHAR(100),
      currency    VARCHAR(50)   NOT NULL,
      amount      NUMERIC(18,4) NOT NULL,
      net         NUMERIC(18,4) NOT NULL,
      rub         NUMERIC(18,2) NOT NULL,
      uah         NUMERIC(18,2) NOT NULL,
      usd         NUMERIC(18,2) NOT NULL,
      fee_percent NUMERIC(5,2)  NOT NULL,
      rate        NUMERIC(18,4) NOT NULL,
      rub_to_uah  NUMERIC(10,4) NOT NULL,
      usd_rate    NUMERIC(10,4) NOT NULL,
      note        TEXT,
      sold_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
    );
    ALTER TABLE sales ADD COLUMN IF NOT EXISTS rate_unit INTEGER NOT NULL DEFAULT 1;
    CREATE INDEX IF NOT EXISTS idx_sales_user_date ON sales(user_id, sold_at DESC);

    -- Screenshots and files of a sale are stored right in the database (they go into pg_dump and the Docker volume)
    CREATE TABLE IF NOT EXISTS sale_files (
      id         SERIAL PRIMARY KEY,
      sale_id    INTEGER      NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
      filename   VARCHAR(255) NOT NULL,
      mime       VARCHAR(100) NOT NULL,
      size       INTEGER      NOT NULL,
      data       BYTEA        NOT NULL,
      created_at TIMESTAMPTZ  NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS idx_sale_files_sale ON sale_files(sale_id);
  `);
}

// Moves the rates once from the old currency records to the game rate (only where the game rate is still 0).
// Separate from migrate(), so that a failed move does not prevent the server from starting.
async function backfillGameRates() {
  try {
    await pool.query(`
      INSERT INTO game_settings (user_id, game, fee_percent, rate)
      SELECT a.user_id, a.game, u.fee_percent, MAX(c.rate)
        FROM game_accounts a
        JOIN users u ON u.id = a.user_id
        JOIN currencies c ON c.account_id = a.id
       WHERE c.rate > 0
       GROUP BY a.user_id, a.game, u.fee_percent
      ON CONFLICT (user_id, game) DO UPDATE SET rate = EXCLUDED.rate WHERE game_settings.rate = 0
    `);
  } catch (e) {
    console.warn('Не удалось перенести курсы из старых записей:', e.message);
  }
}

// ---------- Authorization ----------
app.post('/api/auth/register', wrap(async (req, res) => {
  const { username, password } = req.body || {};
  if (!username || !password || password.length < 8) {
    return res.status(400).json({ error: 'Нужны логин и пароль (минимум 8 символов)' });
  }
  try {
    const hash = await bcrypt.hash(password, 10);
    const { rows } = await pool.query(
      'INSERT INTO users (username, password_hash) VALUES ($1, $2) RETURNING id, username',
      [username.trim(), hash]
    );
    res.status(201).json({ token: sign(rows[0].id), user: rows[0] });
  } catch (e) {
    if (e.code === '23505') return res.status(409).json({ error: 'Такой логин уже занят' });
    throw e;
  }
}));

app.post('/api/auth/login', wrap(async (req, res) => {
  const { username, password } = req.body || {};
  const { rows } = await pool.query('SELECT * FROM users WHERE username = $1', [username]);
  const user = rows[0];
  if (!user || !(await bcrypt.compare(password || '', user.password_hash))) {
    return res.status(401).json({ error: 'Неверный логин или пароль' });
  }
  res.json({ token: sign(user.id), user: { id: user.id, username: user.username } });
}));

// ---------- Calculation settings ----------
app.get('/api/settings', auth, wrap(async (req, res) => {
  const { rows } = await pool.query(
    'SELECT username, fee_percent, rub_to_uah, usd_rate FROM users WHERE id = $1',
    [req.userId]
  );
  if (!rows[0]) return res.status(401).json({ error: 'Пользователь не найден' });
  // Fees per game: { "Game name": percent }
  const fees = await pool.query(
    'SELECT game, fee_percent, rate, rate_unit, rate_currency, sort_order, favorite FROM game_settings WHERE user_id = $1',
    [req.userId]
  );
  const game_fees = {};
  const game_rates = {};
  const game_units = {};
  const game_order = {};
  const game_favs = {};
  const game_currencies = {};
  const srv = await pool.query('SELECT game, server, rate FROM server_rates WHERE user_id = $1', [req.userId]);
  const server_rates = {}; // { game: { server: rate } }
  for (const r of srv.rows) (server_rates[r.game] ||= {})[r.server] = Number(r.rate);
  for (const f of fees.rows) {
    game_currencies[f.game] = f.rate_currency; // rate currency: RUB, UAH, USD
    if (f.sort_order !== null) game_order[f.game] = Number(f.sort_order);
    if (f.favorite) game_favs[f.game] = true;
    game_fees[f.game] = Number(f.fee_percent);
    game_rates[f.game] = Number(f.rate); // FP rate of the game
    game_units[f.game] = Number(f.rate_unit); // rate unit: 1, 1000 or 1000000
  }

  res.json({
    username: rows[0].username,
    fee_percent: Number(rows[0].fee_percent), // default fee
    rub_to_uah: Number(rows[0].rub_to_uah),
    usd_rate: Number(rows[0].usd_rate), // how many hryvnias in one dollar, 0 = not set
    game_fees,
    game_rates,
    server_rates,
    game_units,
    game_currencies,
    game_order, // tab order: { game: number }
    game_favs, // favorite games: { game: true }
  });
}));

app.put('/api/settings', auth, wrap(async (req, res) => {
  const fee = Number(req.body?.fee_percent);
  const rate = Number(req.body?.rub_to_uah);
  // The dollar rate is optional: if not passed, it stays as it was
  const usd = req.body?.usd_rate == null ? null : Number(req.body.usd_rate);
  if (!(fee >= 0 && fee < 100) || !(rate > 0) || (usd !== null && !(usd >= 0))) {
    return res.status(400).json({
      error: 'Комиссия: от 0 до 99.99, курс руб→грн: больше 0, курс доллара: не меньше 0',
    });
  }
  await pool.query(
    'UPDATE users SET fee_percent = $1, rub_to_uah = $2, usd_rate = COALESCE($4::numeric, usd_rate) WHERE id = $3',
    [fee, rate, req.userId, usd]
  );
  res.json({ fee_percent: fee, rub_to_uah: rate, usd_rate: usd });
}));

// ---------- Games (pages) and the auction fee of each game ----------
// Create a game or change its auction fee and FP rate
app.put('/api/game-fee', auth, wrap(async (req, res) => {
  const game = String(req.body?.game ?? '').trim();
  const fee = Number(req.body?.fee_percent);
  const rate = Number(req.body?.rate ?? 0);
  // The rate unit is optional: if not passed, it stays as it was (for a new game it is "per 1 piece")
  const unit = req.body?.rate_unit == null ? null : Number(req.body.rate_unit);
  const currency = req.body?.rate_currency == null ? null : String(req.body.rate_currency).toUpperCase();
  if (currency !== null && !['RUB', 'UAH', 'USD'].includes(currency)) {
    return res.status(400).json({ error: 'Валюта курса: RUB, UAH или USD' });
  }
  if (!game || game.length > 100 || !(fee >= 0 && fee < 100) || !(rate >= 0)) {
    return res.status(400).json({ error: 'Нужны название игры, комиссия от 0 до 99.99 и курс ФП не меньше 0' });
  }
  if (unit !== null && ![1, 1000, 1000000].includes(unit)) {
    return res.status(400).json({ error: 'Единица курса: 1 (шт), 1000 (1к) или 1000000 (1кк)' });
  }
  const saved = await pool.query(
    `INSERT INTO game_settings (user_id, game, fee_percent, rate, rate_unit, rate_currency)
     VALUES ($1, $2, $3, $4, COALESCE($5::int, 1), COALESCE($6::varchar, 'RUB'))
     ON CONFLICT (user_id, game) DO UPDATE
       SET fee_percent = EXCLUDED.fee_percent,
           rate = EXCLUDED.rate,
           rate_unit = COALESCE($5::int, game_settings.rate_unit),
           rate_currency = COALESCE($6::varchar, game_settings.rate_currency)
     RETURNING rate_unit, rate_currency`,
    [req.userId, game, fee, rate, unit, currency]
  );
  res.json({ game, fee_percent: fee, rate, rate_unit: Number(saved.rows[0].rate_unit), rate_currency: saved.rows[0].rate_currency });
}));

// Character transfer: change only the account's server (nick, login, diamonds and history are not touched;
// past sales keep the old server - that is how it was at the time of the sale)
app.put('/api/accounts/:id/server', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'Аккаунт не найден' });
  const server = String(req.body?.server ?? '').trim().slice(0, 100) || null;
  const { rows } = await pool.query(
    'UPDATE game_accounts SET server = $1 WHERE id = $2 AND user_id = $3 RETURNING id, game, server',
    [server, req.params.id, req.userId]);
  if (!rows.length) return res.status(404).json({ error: 'Аккаунт не найден' });
  res.json(rows[0]);
}));

// Rename a game's server for all its accounts (for example, merging servers). The server's own rate
// moves with it; if the new name already has a rate, that one stays.
app.put('/api/servers/rename', auth, wrap(async (req, res) => {
  const game = String(req.body?.game ?? '').trim();
  const from = String(req.body?.from ?? '').trim();
  const to = String(req.body?.to ?? '').trim();
  if (!game || !from || !to || to.length > 100) return res.status(400).json({ error: 'Нужны игра, старое и новое название сервера' });
  if (from === to) return res.json({ moved: 0 });
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const m = await client.query('UPDATE game_accounts SET server = $4 WHERE user_id = $1 AND game = $2 AND server = $3',
      [req.userId, game, from, to]);
    await client.query(
      `INSERT INTO server_rates (user_id, game, server, rate)
         SELECT user_id, game, $4, rate FROM server_rates WHERE user_id = $1 AND game = $2 AND server = $3
       ON CONFLICT (user_id, game, server) DO NOTHING`, [req.userId, game, from, to]);
    await client.query('DELETE FROM server_rates WHERE user_id = $1 AND game = $2 AND server = $3', [req.userId, game, from]);
    await client.query('COMMIT');
    res.json({ moved: m.rowCount });
  } catch (e) {
    await client.query('ROLLBACK');
    throw e;
  } finally {
    client.release();
  }
}));

// FP rate of a specific game server: rate > 0 - own rate, 0 or empty - the game's common rate again
app.put('/api/server-rate', auth, wrap(async (req, res) => {
  const game = String(req.body?.game ?? '').trim();
  const server = String(req.body?.server ?? '').trim();
  const raw = req.body?.rate;
  const rate = raw === '' || raw == null ? 0 : Number(raw);
  if (!game || !server || game.length > 100 || server.length > 100 || !(rate >= 0)) {
    return res.status(400).json({ error: 'Нужны игра, сервер и курс не меньше 0' });
  }
  if (rate > 0) {
    await pool.query(
      `INSERT INTO server_rates (user_id, game, server, rate) VALUES ($1, $2, $3, $4)
       ON CONFLICT (user_id, game, server) DO UPDATE SET rate = EXCLUDED.rate`, [req.userId, game, server, rate]);
  } else {
    await pool.query('DELETE FROM server_rates WHERE user_id = $1 AND game = $2 AND server = $3', [req.userId, game, server]);
  }
  res.json({ game, server, rate });
}));

// Order of the game tabs and favorites: { order: [names in order], favorites: [names] }
app.put('/api/games/layout', auth, wrap(async (req, res) => {
  const order = Array.isArray(req.body?.order) ? req.body.order.map((x) => String(x).trim()) : null;
  const favorites = Array.isArray(req.body?.favorites) ? req.body.favorites.map((x) => String(x).trim()) : [];
  if (!order || order.length > 200 || order.some((g) => !g || g.length > 100)) {
    return res.status(400).json({ error: 'Нужен список игр по порядку' });
  }
  const favSet = new Set(favorites);
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    for (let i = 0; i < order.length; i++) {
      await client.query(
        `INSERT INTO game_settings (user_id, game, fee_percent, sort_order, favorite)
         SELECT $1::int, $2::varchar, fee_percent, $3::int, $4::boolean FROM users WHERE id = $1::int
         ON CONFLICT (user_id, game) DO UPDATE SET sort_order = EXCLUDED.sort_order, favorite = EXCLUDED.favorite`,
        [req.userId, order[i], i, favSet.has(order[i])]
      );
    }
    await client.query('COMMIT');
  } catch (e) {
    await client.query('ROLLBACK');
    throw e;
  } finally {
    client.release();
  }
  res.json({ ok: true });
}));

// Delete a game together with all its accounts and currencies (currencies are deleted by cascade)
app.delete('/api/games', auth, wrap(async (req, res) => {
  const game = String(req.query.game ?? '').trim();
  if (!game) return res.status(400).json({ error: 'Нужно название игры' });
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    await client.query('DELETE FROM game_accounts WHERE user_id = $1 AND game = $2', [req.userId, game]);
    await client.query('DELETE FROM game_settings WHERE user_id = $1 AND game = $2', [req.userId, game]);
    await client.query('DELETE FROM server_rates WHERE user_id = $1 AND game = $2', [req.userId, game]);
    await client.query('COMMIT');
  } catch (e) {
    await client.query('ROLLBACK');
    throw e;
  } finally {
    client.release();
  }
  res.status(204).end();
}));

// ---------- Game accounts ----------
app.get('/api/accounts', auth, wrap(async (req, res) => {
  const { rows } = await pool.query(
    `SELECT a.id, a.game, a.nickname, a.login, a.server, a.notes,
            COALESCE(json_agg(json_build_object('id', c.id, 'name', c.name,
                                                'amount', c.amount,
                                                'updated_at', c.updated_at)
                     ORDER BY c.name) FILTER (WHERE c.id IS NOT NULL), '[]') AS currencies,
            ds.ok_at AS diamonds_ok_at, ds.fail_at AS diamonds_fail_at, ds.fail_reason AS diamonds_fail_reason
       FROM game_accounts a
       LEFT JOIN currencies c ON c.account_id = a.id
       LEFT JOIN diamonds_status ds ON ds.account_id = a.id
      WHERE a.user_id = $1
      GROUP BY a.id, ds.ok_at, ds.fail_at, ds.fail_reason
      ORDER BY a.game, a.server NULLS LAST, a.nickname`,
    [req.userId]
  );
  res.json(rows);
}));

app.post('/api/accounts', auth, wrap(async (req, res) => {
  const { game, nickname, login, server, notes } = req.body || {};
  if (!game || !nickname) return res.status(400).json({ error: 'Нужны игра и аккаунт' });
  const { rows } = await pool.query(
    `INSERT INTO game_accounts (user_id, game, nickname, login, server, notes)
     VALUES ($1, $2, $3, $4, $5, $6) RETURNING *`,
    [req.userId, game.trim(), nickname.trim(), login?.trim() || null, server?.trim() || null, notes || null]
  );
  res.status(201).json({ ...rows[0], currencies: [] });
}));

app.put('/api/accounts/:id', auth, wrap(async (req, res) => {
  const { game, nickname, login, server, notes } = req.body || {};
  if (!game || !nickname) return res.status(400).json({ error: 'Нужны игра и аккаунт' });
  const { rows } = await pool.query(
    `UPDATE game_accounts SET game = $1, nickname = $2, login = $3, server = $4, notes = $5
      WHERE id = $6 AND user_id = $7 RETURNING *`,
    [game.trim(), nickname.trim(), login?.trim() || null, server?.trim() || null, notes || null, req.params.id, req.userId]
  );
  if (!rows[0]) return res.status(404).json({ error: 'Аккаунт не найден' });
  res.json(rows[0]);
}));

app.delete('/api/accounts/:id', auth, wrap(async (req, res) => {
  const { rowCount } = await pool.query(
    'DELETE FROM game_accounts WHERE id = $1 AND user_id = $2',
    [req.params.id, req.userId]
  );
  if (!rowCount) return res.status(404).json({ error: 'Аккаунт не найден' });
  res.status(204).end();
}));

// ---------- Currency ----------
// Check that the account belongs to the current user
async function ownsAccount(userId, accountId) {
  const { rowCount } = await pool.query(
    'SELECT 1 FROM game_accounts WHERE id = $1 AND user_id = $2',
    [accountId, userId]
  );
  return rowCount > 0;
}

// Add a currency record or update the amount ("gross"). An account can have only one record.
// The rate is now common for the game (game_settings.rate), so it is not stored here.
app.put('/api/accounts/:id/currencies', auth, wrap(async (req, res) => {
  const { name, amount } = req.body || {};
  const amt = Number(amount);
  if (!name || !String(name).trim() || Number.isNaN(amt)) {
    return res.status(400).json({ error: 'Нужны название валюты и количество (число)' });
  }
  if (!(await ownsAccount(req.userId, req.params.id))) {
    return res.status(404).json({ error: 'Аккаунт не найден' });
  }
  const cleanName = String(name).trim();
  const other = await pool.query(
    'SELECT 1 FROM currencies WHERE account_id = $1 AND name <> $2 LIMIT 1',
    [req.params.id, cleanName]
  );
  if (other.rowCount > 0) {
    return res.status(409).json({ error: 'У аккаунта уже есть запись, измените её или удалите' });
  }
  const { rows } = await pool.query(
    `INSERT INTO currencies (account_id, name, amount) VALUES ($1, $2, $3)
     ON CONFLICT (account_id, name)
     DO UPDATE SET amount = EXCLUDED.amount, updated_at = now()
     RETURNING id, name, amount`,
    [req.params.id, cleanName, amt]
  );
  res.json(rows[0]);
}));

app.delete('/api/accounts/:id/currencies/:currencyId', auth, wrap(async (req, res) => {
  if (!(await ownsAccount(req.userId, req.params.id))) {
    return res.status(404).json({ error: 'Аккаунт не найден' });
  }
  await pool.query('DELETE FROM currencies WHERE id = $1 AND account_id = $2', [
    req.params.currencyId,
    req.params.id,
  ]);
  res.status(204).end();
}));

// ---------- Sales and screenshots ----------
const upload = multer({
  storage: multer.memoryStorage(),
  limits: { files: 10, fileSize: 10 * 1024 * 1024 },
});

const isId = (v) => /^\d{1,9}$/.test(String(v));
const INLINE_TYPES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp', 'image/bmp']);

// multer gives the file name in latin1 encoding: restore normal UTF-8 (Cyrillic in names)
function fileName(raw) {
  const name = String(raw || 'file');
  const fixed = Buffer.from(name, 'latin1').toString('utf8');
  return (fixed.includes('�') ? name : fixed).replace(/[\\/\0]/g, '_').slice(0, 255) || 'file';
}

// Record a sale: saves a snapshot of the row and calculation, deducts the sold part from "Gross"
// (or zeroes it entirely if net is not passed / equals the whole available amount), attaches up to 10 files.
// The calculation is done here, on the server, at the current fee and rates.
app.post('/api/sales', auth, upload.array('files', 10), wrap(async (req, res) => {
  if (!isId(req.body.currency_id)) {
    return res.status(400).json({ error: 'Не указана запись для продажи' });
  }
  const note = String(req.body.note ?? '').trim().slice(0, 1000) || null;

  const client = await pool.connect();
  try {
    await client.query('BEGIN');

    const cur = await client.query(
      `SELECT c.id, c.name, c.amount, a.id AS account_id, a.game, a.server, a.nickname, a.login
         FROM currencies c
         JOIN game_accounts a ON a.id = c.account_id
        WHERE c.id = $1 AND a.user_id = $2
          FOR UPDATE OF c`,
      [req.body.currency_id, req.userId]
    );
    const row = cur.rows[0];
    if (!row) {
      await client.query('ROLLBACK');
      return res.status(404).json({ error: 'Запись не найдена' });
    }
    const amount = Number(row.amount);
    if (!(amount > 0)) {
      await client.query('ROLLBACK');
      return res.status(409).json({ error: 'Нечего продавать: «Грязными» уже 0' });
    }

    const p = await client.query(
      `SELECT u.fee_percent AS default_fee, u.rub_to_uah, u.usd_rate,
              gs.fee_percent AS game_fee, gs.rate AS game_rate, gs.rate_unit AS game_unit, gs.rate_currency AS game_currency
         FROM users u
         LEFT JOIN game_settings gs ON gs.user_id = u.id AND gs.game = $2
        WHERE u.id = $1`,
      [req.userId, row.game]
    );
    const s = p.rows[0];
    const sr = row.server ? await client.query(
      'SELECT rate FROM server_rates WHERE user_id = $1 AND game = $2 AND server = $3', [req.userId, row.game, row.server]) : { rows: [] };
    const fee = Number(s.game_fee ?? s.default_fee);
    const rate = sr.rows.length ? Number(sr.rows[0].rate) : Number(s.game_rate ?? 0);   // server rate, otherwise the game rate
    const rateUnit = Number(s.game_unit ?? 1) || 1;
    const rateCurrency = s.game_currency || 'RUB';
    const rubToUah = Number(s.rub_to_uah);
    const usdRate = Number(s.usd_rate);

    // Full available "Net" amount - to cap the requested partial sale from above
    const fullR = calc({ gross: amount, rate, rateUnit, feePercent: fee, rubToUah, usdRate, rateCurrency });

    let soldGross = amount;
    const rawNet = req.body.net;
    if (rawNet !== undefined && rawNet !== null && rawNet !== '') {
      const requestedNet = Number(rawNet);
      if (!Number.isFinite(requestedNet) || requestedNet <= 0) {
        await client.query('ROLLBACK');
        return res.status(400).json({ error: '«Чистыми» должно быть больше 0' });
      }
      const clampedNet = Math.min(requestedNet, fullR.net);
      soldGross = Math.min(grossFromNet(clampedNet, fee), amount);
      // The "Sold" window shows "Net" rounded (to whole numbers at a per-1-piece rate, otherwise to 0.1):
      // if the requested value is within this rounding of the full amount, it is a full sale
      const tol = (rateUnit === 1 ? 0.5 : 0.05) + 0.0001;
      if (requestedNet >= fullR.net - tol) soldGross = amount;
    }
    soldGross = Math.round(soldGross * 10000) / 10000;
    let remaining = Math.round((amount - soldGross) * 10000) / 10000;
    // A leftover cent from rounding counts as a full sale, so as not to leave "dust"
    if (remaining <= 0.0001) {
      remaining = 0;
      soldGross = amount;
    }

    const r = calc({ gross: soldGross, rate, rateUnit, feePercent: fee, rubToUah, usdRate, rateCurrency });

    const sale = await client.query(
      `INSERT INTO sales (user_id, account_id, game, server, nickname, login, currency,
                          amount, net, rub, uah, usd, fee_percent, rate, rate_unit, rub_to_uah, usd_rate, note, rate_currency)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19)
       RETURNING id`,
      [req.userId, row.account_id, row.game, row.server, row.nickname, row.login, row.name,
       soldGross, r.net, r.rub, r.uah, r.usd, fee, rate, rateUnit, rubToUah, usdRate, note, rateCurrency]
    );
    const saleId = sale.rows[0].id;

    for (const f of req.files || []) {
      await client.query(
        `INSERT INTO sale_files (sale_id, filename, mime, size, data) VALUES ($1,$2,$3,$4,$5)`,
        [saleId, fileName(f.originalname), String(f.mimetype || 'application/octet-stream').slice(0, 100), f.size, f.buffer]
      );
    }

    await client.query('UPDATE currencies SET amount = $2, updated_at = now() WHERE id = $1', [row.id, remaining]);
    await client.query('COMMIT');
    res.status(201).json({ id: saleId });
  } catch (e) {
    await client.query('ROLLBACK').catch(() => {});
    throw e;
  } finally {
    client.release();
  }
}));

// Sales history (without file contents, only their list)
app.get('/api/sales', auth, wrap(async (req, res) => {
  const { rows } = await pool.query(
    `SELECT s.id, s.account_id, s.game, s.server, s.nickname, s.login, s.currency,
            s.amount, s.net, s.rub, s.uah, s.usd,
            s.fee_percent, s.rate, s.rate_unit, s.rate_currency, s.rub_to_uah, s.usd_rate, s.note, s.sold_at,
            COALESCE((SELECT json_agg(json_build_object('id', f.id, 'name', f.filename,
                                                        'mime', f.mime, 'size', f.size) ORDER BY f.id)
                        FROM sale_files f WHERE f.sale_id = s.id), '[]') AS files
       FROM sales s
      WHERE s.user_id = $1
      ORDER BY s.sold_at DESC, s.id DESC`,
    [req.userId]
  );
  const num = (v) => Number(v);
  res.json(
    rows.map((r) => ({
      ...r,
      amount: num(r.amount),
      net: num(r.net),
      rub: num(r.rub),
      uah: num(r.uah),
      usd: num(r.usd),
      fee_percent: num(r.fee_percent),
      rate: num(r.rate),
      rate_unit: num(r.rate_unit),
      rub_to_uah: num(r.rub_to_uah),
      usd_rate: num(r.usd_rate),
    }))
  );
}));

// Sale file. The frontend requests it with a token and shows it through a blob.
// Only raster images may be shown directly in the browser, everything else is served as a download.
app.get('/api/sales/:id/files/:fileId', auth, wrap(async (req, res) => {
  if (!isId(req.params.id) || !isId(req.params.fileId)) {
    return res.status(404).json({ error: 'Файл не найден' });
  }
  const { rows } = await pool.query(
    `SELECT f.filename, f.mime, f.data
       FROM sale_files f
       JOIN sales s ON s.id = f.sale_id
      WHERE f.id = $1 AND s.id = $2 AND s.user_id = $3`,
    [req.params.fileId, req.params.id, req.userId]
  );
  const f = rows[0];
  if (!f) return res.status(404).json({ error: 'Файл не найден' });

  const inline = INLINE_TYPES.has(f.mime);
  res.setHeader('Content-Type', inline ? f.mime : 'application/octet-stream');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader(
    'Content-Disposition',
    `${inline ? 'inline' : 'attachment'}; filename*=UTF-8''${encodeURIComponent(f.filename)}`
  );
  res.send(f.data);
}));

// Delete a sale record together with its screenshots (the "Gross" value is not returned)
app.delete('/api/sales/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'Продажа не найдена' });
  const { rowCount } = await pool.query('DELETE FROM sales WHERE id = $1 AND user_id = $2', [
    req.params.id,
    req.userId,
  ]);
  if (!rowCount) return res.status(404).json({ error: 'Продажа не найдена' });
  res.status(204).end();
}));

// ---------- Diamond update by the script on the PC ----------
// A separate route with its own token (DIAMONDS_TOKEN). Changes ONLY the amount
// in an already existing currency record of the account; creates and deletes nothing,
// sales, settings and other data are not affected.
const crypto = require('crypto');
app.put('/api/diamonds', wrap(async (req, res) => {
  const expected = process.env.DIAMONDS_TOKEN || '';
  const got = String(req.headers['x-diamonds-token'] || '');
  const a = Buffer.from(got);
  const b = Buffer.from(expected);
  if (!expected || a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
    return res.status(401).json({ error: 'Недействительный токен' });
  }
  const { game, nickname, amount } = req.body || {};
  const amt = Number(amount);
  if (!game || !nickname || !Number.isInteger(amt) || amt < 0 || amt > 100000000) {
    return res.status(400).json({ error: 'Нужны game, nickname и целое amount от 0' });
  }
  const acc = await pool.query(
    'SELECT id FROM game_accounts WHERE game = $1 AND nickname = $2',
    [String(game).trim(), String(nickname).trim()]
  );
  if (acc.rowCount !== 1) {
    return res.status(404).json({ error: `Аккаунт не найден или неоднозначен (${acc.rowCount})` });
  }
  const cur = await pool.query('SELECT id FROM currencies WHERE account_id = $1', [acc.rows[0].id]);
  if (cur.rowCount !== 1) {
    return res.status(409).json({ error: 'У аккаунта нет единственной записи валюты' });
  }
  const { rows } = await pool.query(
    'UPDATE currencies SET amount = $2, updated_at = now() WHERE id = $1 RETURNING name, amount',
    [cur.rows[0].id, amt]
  );
  // History: write a measurement only if the number differs from the previous measurement of this account
  await pool.query(
    `INSERT INTO diamonds_history (account_id, currency_name, amount)
     SELECT $1::int, $2::varchar, $3::numeric
      WHERE NOT EXISTS (
        SELECT 1 FROM (SELECT amount FROM diamonds_history WHERE account_id = $1::int
                        ORDER BY recorded_at DESC, id DESC LIMIT 1) l
         WHERE l.amount = $3::numeric)`,
    [acc.rows[0].id, rows[0].name, amt]
  );
  await pool.query(
    `INSERT INTO diamonds_status (account_id, ok_at) VALUES ($1, now())
     ON CONFLICT (account_id) DO UPDATE SET ok_at = now()`,
    [acc.rows[0].id]
  );
  res.json({ account_id: acc.rows[0].id, name: rows[0].name, amount: rows[0].amount });
}));

// The script reports that the account's diamonds were NOT read (the number in the cabinet is then marked as unverified).
// The amount does not change.
app.put('/api/diamonds/fail', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { game, nickname, reason } = req.body || {};
  if (!game || !nickname) return res.status(400).json({ error: 'Нужны game и nickname' });
  const acc = await pool.query(
    'SELECT id FROM game_accounts WHERE game = $1 AND nickname = $2',
    [String(game).trim(), String(nickname).trim()]
  );
  if (acc.rowCount !== 1) {
    return res.status(404).json({ error: `Аккаунт не найден или неоднозначен (${acc.rowCount})` });
  }
  await pool.query(
    `INSERT INTO diamonds_status (account_id, fail_at, fail_reason) VALUES ($1, now(), $2)
     ON CONFLICT (account_id) DO UPDATE SET fail_at = now(), fail_reason = $2`,
    [acc.rows[0].id, String(reason || '').slice(0, 200)]
  );
  res.json({ ok: true });
}));

// The script asks what is currently recorded for the account: a read 0 is justified only if it is already 0 here
// (full sale or manual edit). Read only.
app.get('/api/agent/diamonds/current', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const game = String(req.query.game || '').trim();
  const nickname = String(req.query.nickname || '').trim();
  if (!game || !nickname) return res.status(400).json({ error: 'Нужны game и nickname' });
  const { rows } = await pool.query(
    `SELECT a.id, c.amount,
            (SELECT MAX(s.sold_at) FROM sales s WHERE s.account_id = a.id) AS last_sale
       FROM game_accounts a
       LEFT JOIN currencies c ON c.account_id = a.id
      WHERE a.game = $1 AND a.nickname = $2`,
    [game, nickname]
  );
  if (rows.length !== 1 || rows[0].amount === null) {
    return res.status(404).json({ error: `Аккаунт или запись валюты не найдены или неоднозначны (${rows.length})` });
  }
  res.json({ amount: Number(rows[0].amount), last_sale: rows[0].last_sale });
}));

// Diamond measurement history of one account (in ascending time order)
app.get('/api/accounts/:id/history', auth, wrap(async (req, res) => {
  if (!isId(req.params.id) || !(await ownsAccount(req.userId, req.params.id))) {
    return res.status(404).json({ error: 'Аккаунт не найден' });
  }
  const { rows } = await pool.query(
    `SELECT currency_name AS name, amount, recorded_at FROM diamonds_history
      WHERE account_id = $1 ORDER BY recorded_at, id LIMIT 2000`,
    [req.params.id]
  );
  res.json(rows.map((r) => ({ ...r, amount: Number(r.amount) })));
}));

// ---------- Undo a sale: returns the sold amount to "Gross" and removes the record from the history ----------
app.post('/api/sales/:id/undo', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'Продажа не найдена' });
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const sq = await client.query('SELECT * FROM sales WHERE id = $1 AND user_id = $2 FOR UPDATE', [
      req.params.id,
      req.userId,
    ]);
    const sale = sq.rows[0];
    if (!sale) {
      await client.query('ROLLBACK');
      return res.status(404).json({ error: 'Продажа не найдена' });
    }
    if (Date.now() - new Date(sale.sold_at).getTime() > 24 * 3600 * 1000) {
      await client.query('ROLLBACK');
      return res.status(409).json({ error: 'Отменить можно только в течение суток после продажи' });
    }
    if (!sale.account_id) {
      await client.query('ROLLBACK');
      return res.status(409).json({ error: 'Аккаунт уже удалён, вернуть сумму некуда' });
    }
    const upd = await client.query(
      'UPDATE currencies SET amount = amount + $3 WHERE account_id = $1 AND name = $2 RETURNING id',
      [sale.account_id, sale.currency, sale.amount]
    );
    if (!upd.rowCount) {
      await client.query('INSERT INTO currencies (account_id, name, amount) VALUES ($1, $2, $3)', [
        sale.account_id,
        sale.currency,
        sale.amount,
      ]);
    }
    await client.query('DELETE FROM sales WHERE id = $1', [sale.id]);
    await client.query('COMMIT');
    res.json({ ok: true, amount: Number(sale.amount), currency: sale.currency });
  } catch (e) {
    await client.query('ROLLBACK').catch(() => {});
    throw e;
  } finally {
    client.release();
  }
}));

// ---------- Export and import of all data (JSON, without screenshots) ----------
app.get('/api/export', auth, wrap(async (req, res) => {
  const uid = req.userId;
  const srates = await pool.query('SELECT game, server, rate FROM server_rates WHERE user_id = $1 ORDER BY game, server', [uid]);
  const [u, gs, acc, cur, sales, dh] = await Promise.all([
    pool.query('SELECT fee_percent, rub_to_uah, usd_rate FROM users WHERE id = $1', [uid]),
    pool.query(
      'SELECT game, fee_percent, rate, rate_unit, rate_currency, sort_order, favorite FROM game_settings WHERE user_id = $1 ORDER BY game',
      [uid]
    ),
    pool.query('SELECT id, game, server, nickname, login, notes, created_at FROM game_accounts WHERE user_id = $1 ORDER BY id', [uid]),
    pool.query(
      `SELECT c.account_id, c.name, c.amount, c.rate, c.updated_at FROM currencies c
         JOIN game_accounts a ON a.id = c.account_id WHERE a.user_id = $1 ORDER BY c.id`,
      [uid]
    ),
    pool.query(
      `SELECT game, server, nickname, login, currency, amount, net, rub, uah, usd, fee_percent, rate, rate_unit,
              rate_currency, rub_to_uah, usd_rate, note, sold_at
         FROM sales WHERE user_id = $1 ORDER BY sold_at, id`,
      [uid]
    ),
    pool.query(
      `SELECT a.game, a.server, a.nickname, h.currency_name, h.amount, h.recorded_at
         FROM diamonds_history h JOIN game_accounts a ON a.id = h.account_id
        WHERE a.user_id = $1 ORDER BY h.recorded_at, h.id`,
      [uid]
    ),
  ]);
  const curBy = new Map();
  for (const c of cur.rows) {
    if (!curBy.has(c.account_id)) curBy.set(c.account_id, []);
    curBy.get(c.account_id).push({ name: c.name, amount: Number(c.amount), rate: Number(c.rate), updated_at: c.updated_at });
  }
  const out = {
    app: 'game-tracker',
    version: 1,
    exported_at: new Date().toISOString(),
    note: 'Скриншоты продаж в файл не входят (они сохраняются в резервных копиях базы).',
    settings: u.rows[0],
    game_settings: gs.rows,
    server_rates: srates.rows.map((r) => ({ game: r.game, server: r.server, rate: Number(r.rate) })),
    accounts: acc.rows.map((a) => ({
      game: a.game, server: a.server, nickname: a.nickname, login: a.login, notes: a.notes,
      created_at: a.created_at, currencies: curBy.get(a.id) || [],
    })),
    sales: sales.rows,
    diamonds_history: dh.rows,
  };
  res.setHeader('Content-Disposition', `attachment; filename="game-tracker-${new Date().toISOString().slice(0, 10)}.json"`);
  res.json(out);
}));

// Import "add and update": deletes nothing. Accounts are matched by game + server + nick,
// found ones get their amount and rate updated, missing ones are created; sales and diamond measurements are added if they are not there yet.
app.post('/api/import', auth, wrap(async (req, res) => {
  const d = req.body;
  if (!d || d.app !== 'game-tracker' || !Array.isArray(d.accounts)) {
    return res.status(400).json({ error: 'Это не файл копии Game Tracker' });
  }
  const uid = req.userId;
  const str = (v, n) => (v == null || v === '' ? null : String(v).slice(0, n));
  const stats = { accounts_new: 0, accounts_updated: 0, sales_new: 0, history_new: 0, games: 0 };
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    if (d.settings && Number(d.settings.rub_to_uah) > 0) {
      await client.query('UPDATE users SET fee_percent = $2, rub_to_uah = $3, usd_rate = $4 WHERE id = $1', [
        uid, Number(d.settings.fee_percent) || 0, Number(d.settings.rub_to_uah), Number(d.settings.usd_rate) || 0,
      ]);
    }
    for (const g of d.game_settings || []) {
      if (!g.game) continue;
      const cur = ['RUB', 'UAH', 'USD'].includes(g.rate_currency) ? g.rate_currency : 'RUB';
      await client.query(
        `INSERT INTO game_settings (user_id, game, fee_percent, rate, rate_unit, rate_currency, sort_order, favorite)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
         ON CONFLICT (user_id, game) DO UPDATE SET fee_percent = EXCLUDED.fee_percent, rate = EXCLUDED.rate,
           rate_unit = EXCLUDED.rate_unit, rate_currency = EXCLUDED.rate_currency,
           sort_order = EXCLUDED.sort_order, favorite = EXCLUDED.favorite`,
        [uid, String(g.game).slice(0, 100), Number(g.fee_percent) || 0, Number(g.rate) || 0,
         [1, 1000, 1000000].includes(Number(g.rate_unit)) ? Number(g.rate_unit) : 1, cur,
         g.sort_order == null ? null : Number(g.sort_order), !!g.favorite]
      );
      stats.games++;
    }
    for (const r of d.server_rates || []) {
      if (!r.game || !r.server || !(Number(r.rate) > 0)) continue;
      await client.query(
        `INSERT INTO server_rates (user_id, game, server, rate) VALUES ($1,$2,$3,$4)
         ON CONFLICT (user_id, game, server) DO UPDATE SET rate = EXCLUDED.rate`,
        [uid, String(r.game).slice(0, 100), String(r.server).slice(0, 100), Number(r.rate)]);
    }
    const idByKey = new Map();
    const key = (game, server, nick) => `${game}|${server || ''}|${nick}`;
    for (const a of d.accounts) {
      if (!a.game || !a.nickname) continue;
      const game = String(a.game).slice(0, 100);
      const nick = String(a.nickname).slice(0, 100);
      const server = str(a.server, 100);
      let id;
      const ex = await client.query(
        `SELECT id FROM game_accounts WHERE user_id = $1 AND game = $2 AND nickname = $3 AND COALESCE(server,'') = $4 ORDER BY id LIMIT 1`,
        [uid, game, nick, server || '']
      );
      if (ex.rowCount) {
        id = ex.rows[0].id;
        stats.accounts_updated++;
      } else {
        const ins = await client.query(
          'INSERT INTO game_accounts (user_id, game, server, nickname, login, notes) VALUES ($1,$2,$3,$4,$5,$6) RETURNING id',
          [uid, game, server, nick, str(a.login, 100), a.notes == null ? null : String(a.notes)]
        );
        id = ins.rows[0].id;
        stats.accounts_new++;
      }
      idByKey.set(key(game, server, nick), id);
      for (const c of a.currencies || []) {
        if (!c.name) continue;
        await client.query(
          `INSERT INTO currencies (account_id, name, amount, rate) VALUES ($1,$2,$3,$4)
           ON CONFLICT (account_id, name) DO UPDATE SET amount = EXCLUDED.amount, rate = EXCLUDED.rate`,
          [id, String(c.name).slice(0, 50), Number(c.amount) || 0, Number(c.rate) || 0]
        );
      }
    }
    for (const s of d.sales || []) {
      if (!s.game || !s.nickname || !s.currency || !s.sold_at) continue;
      const accId = idByKey.get(key(s.game, str(s.server, 100), s.nickname)) || null;
      const r = await client.query(
        `INSERT INTO sales (user_id, account_id, game, server, nickname, login, currency, amount, net, rub, uah, usd,
                            fee_percent, rate, rate_unit, rate_currency, rub_to_uah, usd_rate, note, sold_at)
         SELECT $1::int,$2::int,$3::varchar,$4::varchar,$5::varchar,$6::varchar,$7::varchar,$8::numeric,$9::numeric,$10::numeric,$11::numeric,$12::numeric,
                $13::numeric,$14::numeric,$15::int,$16::varchar,$17::numeric,$18::numeric,$19::text,$20::timestamptz
          WHERE NOT EXISTS (SELECT 1 FROM sales WHERE user_id = $1::int AND date_trunc('milliseconds', sold_at) = $20::timestamptz AND game = $3::varchar
                              AND nickname = $5::varchar AND currency = $7::varchar AND amount = $8::numeric)`,
        [uid, accId, String(s.game).slice(0, 100), str(s.server, 100), String(s.nickname).slice(0, 100), str(s.login, 100),
         String(s.currency).slice(0, 50), Number(s.amount) || 0, Number(s.net) || 0, Number(s.rub) || 0, Number(s.uah) || 0,
         Number(s.usd) || 0, Number(s.fee_percent) || 0, Number(s.rate) || 0, Number(s.rate_unit) || 1,
         ['RUB', 'UAH', 'USD'].includes(s.rate_currency) ? s.rate_currency : 'RUB', Number(s.rub_to_uah) || 0,
         Number(s.usd_rate) || 0, s.note == null ? null : String(s.note), s.sold_at]
      );
      stats.sales_new += r.rowCount;
    }
    for (const h of d.diamonds_history || []) {
      const accId = idByKey.get(key(h.game, str(h.server, 100), h.nickname));
      if (!accId || !h.recorded_at) continue;
      const r = await client.query(
        `INSERT INTO diamonds_history (account_id, currency_name, amount, recorded_at)
         SELECT $1::int, $2::varchar, $3::numeric, $4::timestamptz
          WHERE NOT EXISTS (SELECT 1 FROM diamonds_history WHERE account_id = $1::int AND date_trunc('milliseconds', recorded_at) = $4::timestamptz)`,
        [accId, String(h.currency_name || '').slice(0, 50), Number(h.amount) || 0, h.recorded_at]
      );
      stats.history_new += r.rowCount;
    }
    await client.query('COMMIT');
    res.json({ ok: true, ...stats });
  } catch (e) {
    await client.query('ROLLBACK').catch(() => {});
    throw e;
  } finally {
    client.release();
  }
}));

// ---------- "Update diamonds" button in the cabinet ----------
// The button only puts a request in the queue (in memory, nothing is written to the DB). The script on the PC asks every few seconds
// /api/diamonds/pending with its token, reads the games itself and sends the numbers via PUT /api/diamonds.
const diamondsJob = { status: 'idle', requestedAt: null, startedAt: null, finishedAt: null, result: null };
const diamondsTokenOk = (req) => {
  const expected = process.env.DIAMONDS_TOKEN || '';
  const got = String(req.headers['x-diamonds-token'] || '');
  const a = Buffer.from(got);
  const b = Buffer.from(expected);
  return !!expected && a.length === b.length && crypto.timingSafeEqual(a, b);
};
const diamondsView = () => {
  const now = Date.now();
  let status = diamondsJob.status;
  if (status === 'queued' && now - diamondsJob.requestedAt > 10 * 60 * 1000) status = 'timeout'; // the script did not respond
  if (status === 'running' && now - diamondsJob.startedAt > 15 * 60 * 1000) status = 'timeout';
  return { ...diamondsJob, status };
};
app.post('/api/diamonds/request', auth, wrap(async (req, res) => {
  const v = diamondsView();
  // "Running" for more than 3 minutes - the run most likely broke off (the script was closed/hung): a new request is queued again
  const stale = v.status === 'running' && Date.now() - v.startedAt > 3 * 60 * 1000;
  if (!stale && (v.status === 'queued' || v.status === 'running')) return res.json(v);
  Object.assign(diamondsJob, { status: 'queued', requestedAt: Date.now(), startedAt: null, finishedAt: null, result: null });
  res.json(diamondsView());
}));
app.get('/api/diamonds/status', auth, wrap(async (req, res) => {
  res.json(diamondsView());
}));
app.get('/api/diamonds/pending', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (diamondsView().status === 'queued') {
    diamondsJob.status = 'running';
    diamondsJob.startedAt = Date.now();
    return res.json({ pending: true });
  }
  res.json({ pending: false });
}));
app.post('/api/diamonds/done', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { ok, sent, total } = req.body || {};
  Object.assign(diamondsJob, {
    status: 'done',
    finishedAt: Date.now(),
    result: { ok: !!ok, sent: Number(sent) || 0, total: Number(total) || 0 },
  });
  res.json({ ok: true });
}));

// ---------- Agent v3 on the PC ----------
// The agent holds the /api/agent/next request for up to 25 s: a command from the app reaches the PC immediately (no polling every 5 minutes).
const AGENT_KINDS = ['full', 'check', 'rf', 'vampir', 'l2m', 'pause1', 'pause2', 'pause4', 'resume', 'stop', 'offline_closed', 'collect', 'offline_send'];
const agentState = { lastSeen: 0, state: '', health: null };
app.get('/api/agent/next', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const wait = Math.min(Number(req.query.wait) || 0, 25) * 1000;
  const t0 = Date.now();
  agentState.lastSeen = Date.now();
  agentState.state = String(req.query.state || '').slice(0, 40);
  // the agent is free, but the command is still "running" - so the agent was closed mid-run and had no time
  // to report. Close it, otherwise the app button would hand out this "hung" command instead of a new one
  if (agentState.state === 'idle') {
    await pool.query(`UPDATE agent_commands SET status = 'done', ok = false, finished_at = now(),
                        summary = 'прервано: агент был перезапущен'
                       WHERE status = 'running' AND started_at < now() - interval '60 seconds'`);
    // and the run in the "Runs" list that therefore stayed "in progress…"
    await pool.query(`UPDATE agent_runs SET finished_at = now(), ok = false, summary = 'прервано: агент был перезапущен'
                       WHERE finished_at IS NULL AND started_at < now() - interval '60 seconds'`);
  }
  let closed = false;
  // the agent's connection broke off (the agent was closed) - no longer count it as "online"
  res.on('close', () => { closed = true; });
  for (;;) {
    if (closed) return undefined; // do not take the command - the next request of a live agent will get it
    const { rows } = await pool.query(
      `UPDATE agent_commands SET status = 'running', started_at = now()
        WHERE id = (SELECT id FROM agent_commands WHERE status = 'queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING id, kind, args`
    );
    agentState.lastSeen = Date.now();
    if (rows.length) return res.json({ command: rows[0] });
    // "Update diamonds" pressed: tell the agent right away (the request is picked up and run by the first script version the agent starts)
    const dj = diamondsView();
    const dmark = dj.status === 'queued' ? String(dj.requestedAt) : '';
    if (dmark && dmark !== String(req.query.dseen || '')) return res.json({ command: null, diamonds: dmark });
    if (closed || Date.now() - t0 >= wait) return res.json({ command: null });
    await new Promise((r) => setTimeout(r, 1000));
  }
}));
app.post('/api/agent/commands/:id/done', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет команды' });
  const { ok, summary } = req.body || {};
  await pool.query(`UPDATE agent_commands SET status = 'done', finished_at = now(), ok = $2, summary = $3 WHERE id = $1`,
    [req.params.id, !!ok, String(summary || '').slice(0, 1000)]);
  res.json({ ok: true });
}));
app.post('/api/agent/runs', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { kind, source } = req.body || {};
  await pool.query(`DELETE FROM agent_runs WHERE started_at < now() - interval '30 days'`);
  const { rows } = await pool.query('INSERT INTO agent_runs (kind, source) VALUES ($1, $2) RETURNING id',
    [String(kind || '').slice(0, 20), String(source || '').slice(0, 80)]);
  res.json({ id: rows[0].id });
}));
app.post('/api/agent/runs/:id/events', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет прогона' });
  const e = req.body || {};
  await pool.query(
    'INSERT INTO agent_events (run_id, ts, level, game, client, msg, image) VALUES ($1, COALESCE($2::timestamptz, now()), $3, $4, $5, $6, $7)',
    [req.params.id, e.ts || null, String(e.level || 'info').slice(0, 10), e.game ? String(e.game).slice(0, 10) : null,
      Number.isInteger(e.client) ? e.client : null, String(e.msg || '').slice(0, 2000),
      typeof e.image === 'string' && e.image.length < 600000 ? e.image : null]
  );
  res.json({ ok: true });
}));
app.post('/api/agent/runs/:id/finish', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет прогона' });
  const { ok, summary, ready, total, metrics } = req.body || {};
  const m = metrics && typeof metrics === 'object' && JSON.stringify(metrics).length < 20000 ? metrics : null;
  await pool.query('UPDATE agent_runs SET finished_at = now(), ok = $2, summary = $3, ready = $4, total = $5, metrics = $6 WHERE id = $1',
    [req.params.id, !!ok, String(summary || '').slice(0, 2000), Number.isInteger(ready) ? ready : null, Number.isInteger(total) ? total : null, m]);
  res.json({ ok: true });
}));

// ---------- Quality board: fast, accurate, learning, autonomous ----------
// The last full cycle against the average of the 7 days before it; guesses/learning/interventions - per day;
// weak spots - the most frequent guesses over the week (what to fix first).
// "by text" is not a guess (old records kept it among the guesses - not counted)
const sumObj = (o) => Object.entries(o || {}).reduce((a, [k, v]) => a + (k === 'by_text' ? 0 : Number(v) || 0), 0);
const textOf = (m) => Number(m?.text ?? m?.guess?.by_text ?? 0);
async function scoreboard() {
  const { rows } = await pool.query(
    `SELECT id, kind, source, started_at, finished_at, ok, ready, total, metrics FROM agent_runs
      WHERE metrics IS NOT NULL AND started_at > now() - interval '15 days' ORDER BY started_at`);
  const now = Date.now(), DAY = 86400000;
  const full = rows.filter((r) => r.kind === 'full' && r.metrics && r.metrics.secs > 0);
  const last = full[full.length - 1] || null;
  const prev = last ? full.filter((r) => r.id !== last.id && new Date(r.started_at) > new Date(last.started_at) - 7 * DAY) : [];
  const avg = (arr) => (arr.length ? Math.round(arr.reduce((a, v) => a + v, 0) / arr.length) : null);
  const stageNames = last ? Object.keys(last.metrics.stages || {}) : [];
  const fullView = (r) => r && ({ id: r.id, at: r.started_at, secs: r.metrics.secs, ready: r.ready, total: r.total,
    stages: r.metrics.stages || {}, clients: r.metrics.clients || {},
    guess: Object.fromEntries(Object.entries(r.metrics.guess || {}).filter(([k]) => k !== 'by_text')),
    guesses: sumObj(r.metrics.guess), text: textOf(r.metrics) });
  const days = [];
  const kyivDay = (t) => new Date(t).toLocaleDateString('en-CA', { timeZone: 'Europe/Kyiv' });
  for (let i = 13; i >= 0; i -= 1) {
    const day = kyivDay(now - i * DAY);
    const rs = rows.filter((r) => kyivDay(r.started_at) === day);
    const add = (key) => rs.reduce((acc, r) => { for (const [k, v] of Object.entries(r.metrics[key] || {})) if (k !== 'by_text') acc[k] = (acc[k] || 0) + (Number(v) || 0); return acc; }, {});
    days.push({ day, runs: rs.length, fails: rs.filter((r) => r.ok === false).length,
      guess: add('guess'), learn: add('learn'), human: add('human') });
  }
  const weekRuns = rows.filter((r) => new Date(r.started_at) > now - 7 * DAY);
  const weak = {};
  for (const r of weekRuns) for (const [k, n] of (r.metrics.weak || [])) if (!k.includes('по тексту')) weak[k] = (weak[k] || 0) + (Number(n) || 0);
  return {
    last_full: fullView(last),
    week_full: prev.length ? { runs: prev.length, secs: avg(prev.map((r) => r.metrics.secs)),
      guesses: avg(prev.map((r) => sumObj(r.metrics.guess))),
      stages: Object.fromEntries(stageNames.map((n) => [n, avg(prev.map((r) => (r.metrics.stages || {})[n]).filter((v) => v != null))])) } : null,
    days,
    weak: Object.entries(weak).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([k, n]) => ({ k, n })),
  };
}
// one-off backfill: the agent computes metrics of old runs from its journal
app.get('/api/agent/runs/nometrics', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query(`SELECT id, kind, started_at, finished_at FROM agent_runs
     WHERE metrics IS NULL AND finished_at IS NOT NULL AND started_at > now() - interval '15 days' ORDER BY id`);
  res.json(rows);
}));
app.post('/api/agent/runs/:id/metrics', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет прогона' });
  const m = req.body && typeof req.body === 'object' && JSON.stringify(req.body).length < 20000 ? req.body : null;
  if (!m) return res.status(400).json({ error: 'нет метрик' });
  await pool.query('UPDATE agent_runs SET metrics = $2 WHERE id = $1 AND metrics IS NULL', [req.params.id, m]);
  res.json({ ok: true });
}));
app.get('/api/agent/scoreboard', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  res.json(await scoreboard());
}));
// The PC watchdog sends a health snapshot every 5 minutes (only the last one is kept - for the "PC" page)
app.post('/api/agent/health', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const b = req.body || {};
  const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : null);
  const g = b.gpu && typeof b.gpu === 'object' ? b.gpu : null;
  agentState.health = {
    at: Date.now(),
    gpu: g ? { pstate: String(g.pstate || '').slice(0, 4), power: num(g.power), temp: num(g.temp), util: num(g.util),
               vram_used: num(g.vram_used), vram_total: num(g.vram_total) } : null,
    cpu: num(b.cpu), ram: num(b.ram), disk_free_gb: num(b.disk_free_gb), reboot_pending: !!b.reboot_pending,
    uptime_h: num(b.uptime_h), game_windows: num(b.game_windows), ai: b.ai == null ? null : String(b.ai).slice(0, 120),
    // state of the agent team for the live scheme in the app
    team: b.team && typeof b.team === 'object' && JSON.stringify(b.team).length < 8000 ? b.team : null,
    // which accounts have a window open on the PC: {'game|nick': true/false} - the app shows "window closed" instead of "farming"
    windows: b.windows && typeof b.windows === 'object' && JSON.stringify(b.windows).length < 6000 ? b.windows : null,
  };
  res.json({ ok: true });
}));

// Rows (game, server) -> [{game, accounts, gross, net, ..., servers: [{server, accounts, gross, net, ...}]}]
function byServer(rows, extra = () => ({})) {
  const out = new Map();
  const r2 = (v) => Math.round(Number(v) * 100) / 100;
  for (const r of rows) {
    const s = { server: r.server, accounts: r.accounts, gross: Number(r.gross), net: r2(r.net), ...extra(r) };
    const g = out.get(r.game) || { game: r.game, accounts: 0, gross: 0, net: 0, servers: [] };
    g.accounts += s.accounts;
    g.gross += s.gross;
    g.net = r2(g.net + s.net);
    for (const [k, v] of Object.entries(extra(r))) g[k] = k === 'delta' ? (g[k] || 0) + v : v;   // sum - only the change
    g.servers.push(s);
    out.set(r.game, g);
  }
  return [...out.values()];
}

// Morning summary of the Secretary: diamonds per game with the change over a day and the agent's runs over a day
app.get('/api/agent/digest', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const games = await pool.query(
    `WITH accs AS (
       SELECT a.id, a.game, COALESCE(NULLIF(a.server, ''), '—') AS server, c.amount AS cur, COALESCE(gs.fee_percent, u.fee_percent) AS fee
         FROM game_accounts a
         JOIN currencies c ON c.account_id = a.id
         JOIN users u ON u.id = a.user_id
         LEFT JOIN game_settings gs ON gs.user_id = a.user_id AND gs.game = a.game
        WHERE a.game IN (SELECT a2.game FROM game_accounts a2 JOIN diamonds_status ds ON ds.account_id = a2.id)),
     past AS (
       SELECT DISTINCT ON (h.account_id) h.account_id, h.amount
         FROM diamonds_history h
        WHERE h.recorded_at <= now() - interval '24 hours'
        ORDER BY h.account_id, h.recorded_at DESC, h.id DESC)
     SELECT accs.game, accs.server, COUNT(*)::int AS accounts, SUM(accs.cur) AS gross,
            SUM(accs.cur * (1 - accs.fee / 100)) AS net, SUM(accs.cur - COALESCE(past.amount, accs.cur)) AS delta
       FROM accs LEFT JOIN past ON past.account_id = accs.id
      GROUP BY accs.game, accs.server ORDER BY accs.game, accs.server`
  );
  const runs = await pool.query(
    `SELECT kind, source, started_at, ok, summary FROM agent_runs
      WHERE started_at > now() - interval '24 hours' AND finished_at IS NOT NULL ORDER BY started_at`
  );
  const names = { full: 'полный цикл', check: 'проверка', diamonds: 'алмазы', rf: 'RF', vampir: 'Vampir', l2m: 'L2M' };
  const hm = (d) => new Date(d).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Kyiv' });
  res.json({
    games: byServer(games.rows, (r) => ({ delta: Number(r.delta) })),
    runs: {
      total: runs.rows.length,
      failed: runs.rows.filter((r) => r.ok === false)
        .map((r) => `${hm(r.started_at)} ${names[r.kind] || r.kind}: ${String(r.summary || '').slice(0, 120)}`),
    },
  });
}));

// ---------- Account registry on the PC ----------
// The agent takes from here which launcher profiles to start and check. An account without a profile (pc_slot empty) is not touched by the agent.
const PC_SLOTS = [1, 2]; // so far the launchers support 2 profiles per game; the third - after the agent learns to pick it
app.get('/api/agent/accounts', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query(
    `SELECT id, game, nickname, server, pc_slot AS slot, pc_enabled AS enabled, pc_order AS ord, offline_left_min, offline_left_at,
            CASE WHEN offline_until > now() THEN offline_until END AS offline_until,
            CASE WHEN offline_until > now() THEN offline_reason END AS offline_reason,
            CASE WHEN offline_until <= now() AND offline_until > now() - interval '3 days' THEN offline_until END AS offline_ended,
            -- only the part of the e-mail before @ (no domain): the agent uses it to recognize the row in the Purple gear menu, where the e-mail is hidden by asterisks
            lower(split_part(COALESCE(login, ''), '@', 1)) AS login_local
       FROM game_accounts
      WHERE pc_slot IS NOT NULL ORDER BY game, pc_slot`);
  res.json(rows);
}));
// Offline farming: the agent sets (you closed the window) or removes an account's offline. hours: number of hours or null - remove
app.put('/api/agent/accounts/offline', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const b = req.body || {};
  if (!isId(String(b.id))) return res.status(400).json({ error: 'нужен id' });
  const h = b.hours === null || b.hours === undefined ? null : Number(b.hours);
  if (h !== null && !(h > 0 && h <= 48)) return res.status(400).json({ error: 'hours: 0..48 или null' });
  const { rows } = await pool.query(
    `UPDATE game_accounts SET offline_until = CASE WHEN $2::float IS NULL THEN NULL ELSE now() + make_interval(secs => $2::float * 3600) END,
            offline_reason = CASE WHEN $2::float IS NULL THEN NULL ELSE $3 END
      WHERE id = $1 RETURNING offline_until`, [b.id, h, String(b.reason || '').slice(0, 200)]);
  if (!rows.length) return res.status(404).json({ error: 'нет аккаунта' });
  res.json({ ok: true, offline_until: rows[0].offline_until });
}));
app.put('/api/agent/accounts/offline_left', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const b = req.body || {};
  const m = Number(b.minutes);
  if (!isId(String(b.id)) || !(m >= 1 && m <= 1440)) return res.status(400).json({ error: 'нужны id и minutes 1..1440' });
  await pool.query('UPDATE game_accounts SET offline_left_min = $2, offline_left_at = now() WHERE id = $1', [b.id, Math.round(m)]);
  res.json({ ok: true });
}));
// ---------- Reward Collector skills ----------
app.post('/api/agent/collector/catalog', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const items = Array.isArray((req.body || {}).skills) ? req.body.skills.slice(0, 100) : [];
  let i = 0;
  for (const it of items) {
    i += 1;
    if (!it.game || !it.id) continue;
    await pool.query(
      `INSERT INTO collector_skills (game, skill, title, status, sort, mode) VALUES ($1, $2, $3, $4, $5, $6)
       ON CONFLICT (game, skill) DO UPDATE SET title = EXCLUDED.title, status = EXCLUDED.status, sort = EXCLUDED.sort`,
      [String(it.game).slice(0, 20), String(it.id).slice(0, 40), String(it.title || it.id).slice(0, 200),
       ['ready', 'learn', 'record'].includes(it.status) ? it.status : 'learn', i,
       it.status === 'record' ? 'off' : 'learn']);
  }
  res.json({ ok: true });
}));
app.get('/api/agent/collector/skills', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query('SELECT game, skill, mode FROM collector_skills WHERE mode IS NOT NULL');
  res.json(Object.fromEntries(rows.map((r) => [`${r.game}.${r.skill}`, r.mode])));
}));
app.get('/api/collector/skills', auth, wrap(async (req, res) => {
  const { rows } = await pool.query('SELECT game, skill, title, status, enabled, mode FROM collector_skills ORDER BY sort');
  res.json(rows);
}));
app.post('/api/collector/skills', auth, wrap(async (req, res) => {
  const b = req.body || {};
  if (!b.game || !b.skill || !['off', 'learn', 'auto'].includes(b.mode)) return res.status(400).json({ error: 'нужны game, skill, mode (off/learn/auto)' });
  await pool.query('UPDATE collector_skills SET mode = $3, enabled = $4, updated_at = now() WHERE game = $1 AND skill = $2 AND status <> \'record\'',
    [String(b.game), String(b.skill), b.mode, b.mode !== 'off']);
  res.json({ ok: true });
}));
// Scenario builder (stage 1): modes morning (morning and auto-collect) and collect (manual collect)
const SCEN_MODES = ['morning', 'collect'];
const scenRows = async () => {
  const { rows } = await pool.query('SELECT mode, games_off, skills_off, game_order FROM scenario_config');
  const out = Object.fromEntries(SCEN_MODES.map((m) => [m, { games_off: [], skills_off: [], game_order: [] }]));
  rows.forEach((r) => { if (out[r.mode]) out[r.mode] = { games_off: r.games_off, skills_off: r.skills_off, game_order: r.game_order }; });
  return out;
};
app.get('/api/agent/scenarios', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  res.json(await scenRows());
}));
app.get('/api/scenarios', auth, wrap(async (req, res) => res.json(await scenRows())));
app.post('/api/scenarios', auth, wrap(async (req, res) => {
  const b = req.body || {};
  if (!SCEN_MODES.includes(b.mode)) return res.status(400).json({ error: 'mode: morning или collect' });
  const clean = (a) => (Array.isArray(a) ? a.map(String).filter((x) => /^[a-z0-9_.]{1,60}$/.test(x)).slice(0, 200) : []);
  await pool.query(
    `INSERT INTO scenario_config (mode, games_off, skills_off, game_order) VALUES ($1, $2, $3, $4)
     ON CONFLICT (mode) DO UPDATE SET games_off = EXCLUDED.games_off, skills_off = EXCLUDED.skills_off,
       game_order = EXCLUDED.game_order, updated_at = now()`,
    [b.mode, clean(b.games_off), clean(b.skills_off), clean(b.game_order).filter((x) => ['rf', 'vampir', 'l2m'].includes(x))]);
  res.json({ ok: true });
}));
// Initial queue from the agent's config.ini - only for accounts that have no queue yet
app.post('/api/agent/accounts/order', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const items = Array.isArray((req.body || {}).items) ? req.body.items.slice(0, 50) : [];
  let set = 0;
  for (const it of items) {
    const ord = Number(it.ord);
    if (!isId(String(it.id)) || !(ord >= 1 && ord <= 50)) continue;
    const r = await pool.query('UPDATE game_accounts SET pc_order = $2 WHERE id = $1 AND pc_order IS NULL', [it.id, ord]);
    set += r.rowCount;
  }
  res.json({ set });
}));
// First markup: the agent sends its current layout (from diamonds.txt) - set only where there is no profile yet
app.post('/api/agent/accounts/seed', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const items = Array.isArray((req.body || {}).items) ? req.body.items.slice(0, 50) : [];
  let set = 0;
  for (const it of items) {
    const slot = Number(it.slot);
    if (!PC_SLOTS.includes(slot) || !it.game || !it.nickname) continue;
    const r = await pool.query(
      `UPDATE game_accounts SET pc_slot = $3 WHERE game = $1 AND nickname = $2 AND pc_slot IS NULL
          AND NOT EXISTS (SELECT 1 FROM game_accounts b WHERE b.game = $1 AND b.pc_slot = $3)`,
      [String(it.game), String(it.nickname), slot]);
    set += r.rowCount;
  }
  res.json({ set });
}));
app.get('/api/pc/accounts', auth, wrap(async (req, res) => {
  const { rows } = await pool.query(
    `SELECT id, game, nickname, server, pc_slot AS slot, pc_enabled AS enabled, pc_order AS ord, offline_left_min, offline_left_at,
            CASE WHEN offline_until > now() THEN offline_until END AS offline_until,
            CASE WHEN offline_until > now() THEN offline_reason END AS offline_reason,
            -- offline ended, the window is not set up yet: show red in the app until "Window set up" is pressed
            CASE WHEN offline_until <= now() AND offline_until > now() - interval '3 days' THEN offline_until END AS offline_ended
       FROM game_accounts
      WHERE user_id = $1 ORDER BY game, pc_slot NULLS LAST, nickname`, [req.userId]);
  res.json(rows);
}));
app.post('/api/pc/accounts/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет аккаунта' });
  const b = req.body || {};
  const hasSlot = Object.prototype.hasOwnProperty.call(b, 'slot');
  const slot = !hasSlot || b.slot === null || b.slot === '' ? null : Number(b.slot);
  // 0 - "I open it myself": the agent does not launch but checks and repairs; a game can have any number of such accounts
  if (slot !== null && slot !== 0 && !PC_SLOTS.includes(slot)) return res.status(400).json({ error: 'профиль: 0, 1 или 2' });
  const acc = await pool.query('SELECT id, game FROM game_accounts WHERE id = $1 AND user_id = $2', [req.params.id, req.userId]);
  if (!acc.rowCount) return res.status(404).json({ error: 'нет аккаунта' });
  if (slot) {
    // the profile is taken by another account of this game - free it (swap)
    await pool.query(`UPDATE game_accounts SET pc_slot = NULL WHERE game = $1 AND pc_slot = $2 AND id <> $3 AND user_id = $4`,
      [acc.rows[0].game, slot, req.params.id, req.userId]);
  }
  await pool.query(
    `UPDATE game_accounts SET pc_slot = CASE WHEN $4 THEN $2::smallint ELSE pc_slot END,
            pc_enabled = COALESCE($3, pc_enabled) WHERE id = $1`,
    [req.params.id, slot, typeof b.enabled === 'boolean' ? b.enabled : null, hasSlot]);
  if (Object.prototype.hasOwnProperty.call(b, 'order')) {
    // queue: the place is taken by another account of this game - swap
    const ord = b.order === null ? null : Number(b.order);
    if (ord !== null && !(ord >= 1 && ord <= 50)) return res.status(400).json({ error: 'очередь: 1..50' });
    const cur = await pool.query('SELECT pc_order FROM game_accounts WHERE id = $1', [req.params.id]);
    if (ord !== null) {
      await pool.query('UPDATE game_accounts SET pc_order = $1 WHERE game = $2 AND user_id = $3 AND pc_order = $4 AND id <> $5',
        [cur.rows[0]?.pc_order ?? null, acc.rows[0].game, req.userId, ord, req.params.id]);
    }
    await pool.query('UPDATE game_accounts SET pc_order = $2 WHERE id = $1', [req.params.id, ord]);
  }
  if (Object.prototype.hasOwnProperty.call(b, 'offline_hours')) {
    // "💤 offline" / "return" in the app: null - remove offline (the agent opens the window on the nearest check)
    const h = b.offline_hours === null ? null : Number(b.offline_hours);
    if (h !== null && !(h > 0 && h <= 48)) return res.status(400).json({ error: 'офлайн: 1..48 часов' });
    await pool.query(
      `UPDATE game_accounts SET offline_until = CASE WHEN $2::float IS NULL THEN NULL ELSE now() + make_interval(secs => $2::float * 3600) END,
              offline_reason = CASE WHEN $2::float IS NULL THEN NULL ELSE 'поставлено в приложении' END WHERE id = $1`,
      [req.params.id, h]);
  }
  res.json({ ok: true });
}));

// ---------- Local AI agents: control and learning ----------
// Trust levels: off - disabled; watch - only observes (the decision is recorded, nothing is done);
// suggest - suggests and waits for your "correct"; auto - acts by itself, you check afterwards.
// Learning: decisions you marked "correct" or fixed are remembered by the agent and taken from memory in a similar situation.
const AI_LEVELS = ['off', 'watch', 'suggest', 'auto'];
const AI_STATUSES = ['right', 'wrong', 'fixed'];
const aiText = (v, n) => (v == null ? null : String(v).slice(0, n));
const aiJson = (v) => (v && typeof v === 'object' && JSON.stringify(v).length < 20000 ? v : null);
app.get('/api/agent/ai/levels', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query('SELECT agent, level FROM ai_agents');
  res.json(Object.fromEntries(rows.map((r) => [r.agent, r.level])));
}));
app.post('/api/agent/ai/decisions', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const b = req.body || {};
  const agent = aiText(b.agent, 30);
  if (!agent) return res.status(400).json({ error: 'нужен agent' });
  await pool.query(`INSERT INTO ai_agents (agent) VALUES ($1) ON CONFLICT DO NOTHING`, [agent]);
  await pool.query(`DELETE FROM ai_decisions WHERE created_at < now() - interval '60 days' AND status IN ('new', 'right')`);
  const image = typeof b.image === 'string' && b.image.length < 400000 ? b.image : null;
  const { rows } = await pool.query(
    `INSERT INTO ai_decisions (agent, key, mode, question, answer, note, image) VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id`,
    [agent, aiText(b.key, 80), AI_LEVELS.includes(b.mode) ? b.mode : 'watch', aiText(b.question, 4000), aiJson(b.answer),
     aiText(b.note, 1000), image]
  );
  res.json({ id: rows[0].id });
}));
app.get('/api/agent/ai/decisions/:id', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет решения' });
  const { rows } = await pool.query('SELECT id, status, answer, correction, note FROM ai_decisions WHERE id = $1', [req.params.id]);
  if (!rows.length) return res.status(404).json({ error: 'нет решения' });
  res.json(rows[0]);
}));
// Agent memory: everything you confirmed or fixed (the latest per key)
app.get('/api/agent/ai/memory', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const agent = aiText(req.query.agent, 30) || '';
  const { rows } = await pool.query(
    `SELECT DISTINCT ON (key) key, status, answer, correction, note, question FROM ai_decisions
      WHERE agent = $1 AND key IS NOT NULL AND status IN ('right', 'wrong', 'fixed')
      ORDER BY key, decided_at DESC NULLS LAST, id DESC`, [agent]);
  res.json(rows);
}));
// Operator rules: the agent reads the active ones and reports successful presses; a rule becomes active
// only after 2 successful applications (one random "helped" does not teach forever)
app.get('/api/agent/ai/rules', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query('SELECT id, game, trigger, button, hits, active FROM ai_rules ORDER BY id');
  res.json(rows);
}));
app.post('/api/agent/ai/rules', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const b = req.body || {};
  const game = aiText(b.game, 20), trigger = aiText(b.trigger, 400), button = aiText(b.button, 80);
  if (!game || !trigger || !button) return res.status(400).json({ error: 'нужны game, trigger, button' });
  const { rows } = await pool.query(
    `INSERT INTO ai_rules (game, trigger, button) VALUES ($1, $2, $3)
     ON CONFLICT (agent, game, trigger, button) DO UPDATE SET hits = ai_rules.hits + 1, updated_at = now(),
       active = ai_rules.hits + 1 >= 2
     RETURNING id, hits, active`, [game, trigger, button]);
  res.json(rows[0]);
}));
// --- for the app
app.get('/api/ai/rules', auth, wrap(async (req, res) => {
  const { rows } = await pool.query('SELECT * FROM ai_rules ORDER BY active DESC, updated_at DESC LIMIT 200');
  res.json(rows);
}));
app.delete('/api/ai/rules/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет правила' });
  await pool.query('DELETE FROM ai_rules WHERE id = $1', [req.params.id]);
  res.json({ ok: true });
}));
// "Forget" your answer (the agent memory takes only confirmed decisions - the deleted one is no longer applied)
app.delete('/api/ai/decisions/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет решения' });
  await pool.query('DELETE FROM ai_decisions WHERE id = $1', [req.params.id]);
  res.json({ ok: true });
}));
app.get('/api/ai/agents', auth, wrap(async (req, res) => {
  const { rows } = await pool.query(
    `SELECT a.agent, a.level,
            COUNT(d.id) FILTER (WHERE d.status = 'new')::int AS unchecked,
            COUNT(d.id) FILTER (WHERE d.status IN ('right', 'fixed'))::int AS learned,
            COUNT(d.id) FILTER (WHERE d.status = 'right')::int AS right_cnt,
            COUNT(d.id) FILTER (WHERE d.status IN ('wrong', 'fixed'))::int AS wrong_cnt
       FROM ai_agents a LEFT JOIN ai_decisions d ON d.agent = a.agent
      GROUP BY a.agent, a.level ORDER BY a.agent`);
  res.json(rows);
}));
app.post('/api/ai/agents/:agent/level', auth, wrap(async (req, res) => {
  const level = String((req.body || {}).level || '');
  if (!AI_LEVELS.includes(level)) return res.status(400).json({ error: 'неизвестный уровень' });
  await pool.query(`INSERT INTO ai_agents (agent, level) VALUES ($1, $2) ON CONFLICT (agent) DO UPDATE SET level = $2`,
    [aiText(req.params.agent, 30), level]);
  res.json({ ok: true });
}));
app.get('/api/ai/decisions', auth, wrap(async (req, res) => {
  const only = req.query.status === 'new';
  const { rows } = await pool.query(
    // picture - only for questions awaiting an answer (otherwise megabytes of screenshots went out every 6 s)
    `SELECT id, agent, key, created_at, mode, status, question, answer, correction, note, decided_at,
            CASE WHEN status = 'new' THEN image END AS image
       FROM ai_decisions ${only ? "WHERE status = 'new'" : ''} ORDER BY id DESC LIMIT 50`);
  res.json(rows);
}));
app.post('/api/ai/decisions/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет решения' });
  const b = req.body || {};
  if (!AI_STATUSES.includes(b.status)) return res.status(400).json({ error: 'статус: right, wrong или fixed' });
  await pool.query(
    `UPDATE ai_decisions SET status = $2, correction = $3, note = COALESCE($4, note), decided_at = now() WHERE id = $1`,
    [req.params.id, b.status, b.status === 'fixed' ? aiJson(b.correction) : null, aiText(b.note, 1000)]);
  res.json({ ok: true });
}));

// Diamond totals per game (gross and net - minus the game's fee, as in the cabinet) - for the Telegram message.
// Games whose accounts the script updates are taken; all accounts of these games are included in the sum.
app.get('/api/agent/diamond-totals', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query(
    `SELECT a.game, COALESCE(NULLIF(a.server, ''), '—') AS server, COUNT(DISTINCT a.id)::int AS accounts, SUM(c.amount) AS gross,
            SUM(c.amount * (1 - COALESCE(gs.fee_percent, u.fee_percent) / 100)) AS net,
            MAX(COALESCE(gs.fee_percent, u.fee_percent)) AS fee
       FROM game_accounts a
       JOIN currencies c ON c.account_id = a.id
       JOIN users u ON u.id = a.user_id
       LEFT JOIN game_settings gs ON gs.user_id = a.user_id AND gs.game = a.game
      WHERE a.game IN (SELECT a2.game FROM game_accounts a2 JOIN diamonds_status ds ON ds.account_id = a2.id)
      GROUP BY a.game, 2 ORDER BY a.game, 2`
  );
  res.json(byServer(rows, (r) => ({ fee: Number(r.fee) })));
}));
// --- for the cabinet
// offline: [{game, nick}] - only known games, no junk
function offAccounts(list) {
  if (!Array.isArray(list)) return [];
  return list.filter((a) => a && ['rf', 'vampir', 'l2m'].includes(a.game) && String(a.nick || '').trim())
    .slice(0, 40).map((a) => ({ game: a.game, nick: String(a.nick).trim().slice(0, 60) }));
}
app.post('/api/agent/commands', auth, wrap(async (req, res) => {
  const kind = String((req.body || {}).kind || '');
  if (!AGENT_KINDS.includes(kind)) return res.status(400).json({ error: 'Неизвестная команда' });
  const accounts = (kind === 'offline_send' || kind === 'collect') ? offAccounts((req.body.args || {}).accounts) : [];
  const force = kind === 'collect' && !!(req.body.args || {}).force;
  const cargs = force ? { accounts, force: true } : { accounts };
  if (accounts.length) {
    // specific windows: each button is its own command (but the same one pressed twice is one)
    const same = await pool.query(`SELECT * FROM agent_commands WHERE status IN ('queued','running') AND kind = $1
                                    AND args = $2::jsonb ORDER BY id DESC LIMIT 1`, [kind, JSON.stringify(cargs)]);
    if (same.rows.length) return res.json(same.rows[0]);
    const { rows } = await pool.query('INSERT INTO agent_commands (kind, args) VALUES ($1, $2) RETURNING *',
      [kind, JSON.stringify(cargs)]);
    return res.json(rows[0]);
  }
  const busy = await pool.query(`SELECT * FROM agent_commands WHERE status IN ('queued','running') AND kind = $1 ORDER BY id DESC LIMIT 1`, [kind]);
  if (busy.rows.length) return res.json(busy.rows[0]);
  const { rows } = await pool.query('INSERT INTO agent_commands (kind) VALUES ($1) RETURNING *', [kind]);
  res.json(rows[0]);
}));
// ---------- Offline on schedule ----------
function offRule(b) {
  const t = String(b?.time || '');
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(t)) return { error: 'Время: ЧЧ:ММ' };
  const days = [...new Set((Array.isArray(b?.days) ? b.days : []).map(Number).filter((d) => d >= 1 && d <= 7))].sort();
  if (!days.length) return { error: 'Выберите хотя бы один день' };
  return { time: t, days, accounts: offAccounts(b?.accounts), enabled: b?.enabled !== false };
}
const offRow = (r) => ({ id: r.id, time: r.time_hm, days: r.days, accounts: r.accounts || [], enabled: r.enabled });
app.get('/api/offline-schedule', auth, wrap(async (req, res) => {
  const { rows } = await pool.query('SELECT * FROM offline_schedule ORDER BY time_hm, id');
  res.json(rows.map(offRow));
}));
app.post('/api/offline-schedule', auth, wrap(async (req, res) => {
  const r = offRule(req.body);
  if (r.error) return res.status(400).json(r);
  const { rows } = await pool.query(
    'INSERT INTO offline_schedule (time_hm, days, accounts, enabled) VALUES ($1, $2, $3, $4) RETURNING *',
    [r.time, r.days, JSON.stringify(r.accounts), r.enabled]);
  res.json(offRow(rows[0]));
}));
app.put('/api/offline-schedule/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет правила' });
  const r = offRule(req.body);
  if (r.error) return res.status(400).json(r);
  const { rows } = await pool.query(
    'UPDATE offline_schedule SET time_hm = $2, days = $3, accounts = $4, enabled = $5 WHERE id = $1 RETURNING *',
    [req.params.id, r.time, r.days, JSON.stringify(r.accounts), r.enabled]);
  if (!rows.length) return res.status(404).json({ error: 'нет правила' });
  res.json(offRow(rows[0]));
}));
app.delete('/api/offline-schedule/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет правила' });
  await pool.query('DELETE FROM offline_schedule WHERE id = $1', [req.params.id]);
  res.json({ ok: true });
}));
app.get('/api/agent/offline-schedule', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { rows } = await pool.query('SELECT * FROM offline_schedule WHERE enabled ORDER BY time_hm, id');
  res.json(rows.map(offRow));
}));
app.get('/api/agent/status', auth, wrap(async (req, res) => {
  // the command "hung" (the PC was turned off mid-run) - after 2 hours count it as failed
  await pool.query(`UPDATE agent_commands SET status = 'done', ok = false, summary = 'нет ответа от ПК'
                     WHERE status IN ('queued','running') AND created_at < now() - interval '2 hours'`);
  const cmds = await pool.query('SELECT * FROM agent_commands ORDER BY id DESC LIMIT 5');
  // the agent re-asks the server every ≤25 s: silence longer than 40 s means it is switched off
  res.json({ online: Date.now() - agentState.lastSeen < 40000, lastSeen: agentState.lastSeen || null,
    state: agentState.state, health: agentState.health, commands: cmds.rows });
}));
app.get('/api/scoreboard', auth, wrap(async (req, res) => {
  res.json(await scoreboard());
}));
app.get('/api/agent/runs', auth, wrap(async (req, res) => {
  const { rows } = await pool.query('SELECT * FROM agent_runs ORDER BY id DESC LIMIT 40');
  res.json(rows);
}));
app.get('/api/agent/runs/:id', auth, wrap(async (req, res) => {
  if (!isId(req.params.id)) return res.status(404).json({ error: 'нет прогона' });
  const run = await pool.query('SELECT * FROM agent_runs WHERE id = $1', [req.params.id]);
  if (!run.rows.length) return res.status(404).json({ error: 'нет прогона' });
  const ev = await pool.query('SELECT id, ts, level, game, client, msg, image FROM agent_events WHERE run_id = $1 ORDER BY id LIMIT 1000', [req.params.id]);
  res.json({ ...run.rows[0], events: ev.rows });
}));

// ---------- "Restart cycle" button (launching games on the PC) ----------
// As with diamonds: the button puts a request in the queue (in memory). On the PC a scheduler task (full_v2.ahk /tick) fires every 5 minutes,
// asks /api/cycle/pending and starts a full cycle, then reports the result.
const cycleJob = { status: 'idle', requestedAt: null, startedAt: null, finishedAt: null, result: null };
const cycleView = () => {
  const now = Date.now();
  let status = cycleJob.status;
  if (status === 'queued' && now - cycleJob.requestedAt > 15 * 60 * 1000) status = 'timeout';
  if (status === 'running' && now - cycleJob.startedAt > 90 * 60 * 1000) status = 'timeout';
  return { ...cycleJob, status };
};
app.post('/api/cycle/request', auth, wrap(async (req, res) => {
  const v = cycleView();
  if (v.status === 'queued' || v.status === 'running') return res.json(v);
  Object.assign(cycleJob, { status: 'queued', requestedAt: Date.now(), startedAt: null, finishedAt: null, result: null });
  res.json(cycleView());
}));
app.get('/api/cycle/status', auth, wrap(async (req, res) => {
  res.json(cycleView());
}));
app.get('/api/cycle/pending', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  if (cycleView().status === 'queued') {
    cycleJob.status = 'running';
    cycleJob.startedAt = Date.now();
    return res.json({ pending: true });
  }
  res.json({ pending: false });
}));
app.post('/api/cycle/done', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const { ok, ready, total, summary } = req.body || {};
  Object.assign(cycleJob, {
    status: 'done',
    finishedAt: Date.now(),
    result: { ok: !!ok, ready: Number(ready) || 0, total: Number(total) || 0, summary: String(summary || '').slice(0, 500) },
  });
  res.json({ ok: true });
}));

// Diamond reports: the script on the PC sends ready HTML (base64), the app shows it in a window (works from a phone too).
// The last 40 runs are kept - so that what went wrong in earlier runs can be analyzed.
app.post('/api/diamonds/report', wrap(async (req, res) => {
  if (!diamondsTokenOk(req)) return res.status(401).json({ error: 'Недействительный токен' });
  const b64 = String((req.body || {}).b64 || '');
  if (!b64) return res.status(400).json({ error: 'Пустой отчёт' });
  await pool.query('INSERT INTO diamonds_reports (html) VALUES ($1)', [Buffer.from(b64, 'base64').toString('utf8')]);
  await pool.query('DELETE FROM diamonds_reports WHERE id NOT IN (SELECT id FROM diamonds_reports ORDER BY id DESC LIMIT 40)');
  res.json({ ok: true });
}));
app.get('/api/diamonds/reports', auth, wrap(async (req, res) => {
  const r = await pool.query('SELECT id, created_at FROM diamonds_reports ORDER BY id DESC');
  res.json(r.rows);
}));
app.get('/api/diamonds/report', auth, wrap(async (req, res) => {
  const id = parseInt(req.query.id, 10);
  const r = Number.isInteger(id)
    ? await pool.query('SELECT id, created_at, html FROM diamonds_reports WHERE id = $1', [id])
    : await pool.query('SELECT id, created_at, html FROM diamonds_reports ORDER BY id DESC LIMIT 1');
  if (!r.rows.length) return res.status(404).json({ error: 'Отчётов пока нет - обновите алмазы' });
  res.json(r.rows[0]);
}));

// Common error handler
app.use((err, req, res, next) => {
  if (err instanceof multer.MulterError) {
    const messages = {
      LIMIT_FILE_SIZE: 'Файл больше 10 МБ',
      LIMIT_FILE_COUNT: 'Можно прикрепить не больше 10 файлов',
      LIMIT_UNEXPECTED_FILE: 'Можно прикрепить не больше 10 файлов',
    };
    return res.status(400).json({ error: messages[err.code] || 'Не удалось принять файлы' });
  }
  console.error(err);
  res.status(500).json({ error: 'Ошибка сервера' });
});

const port = process.env.PORT || 4000;
// The DB may still be starting (after a PC/Docker reboot it recovers): wait for it instead of crashing
async function startWithRetry() {
  for (let attempt = 1; ; attempt++) {
    try {
      await migrate();
      return;
    } catch (e) {
      if (attempt >= 60) throw e;
      console.error(`База данных пока недоступна (${e.message}), попытка ${attempt}/60, повтор через 3 с`);
      await new Promise((r) => setTimeout(r, 3000));
    }
  }
}
startWithRetry()
  .then(backfillGameRates)
  .then(() => app.listen(port, () => console.log(`API запущен на http://localhost:${port}`)))
  .catch((e) => {
    console.error('Не удалось подключиться к базе данных:', e.message);
    process.exit(1);
  });
