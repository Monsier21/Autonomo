CREATE TABLE IF NOT EXISTS users (
  id            SERIAL PRIMARY KEY,
  username      VARCHAR(50)  NOT NULL UNIQUE,
  password_hash TEXT         NOT NULL,
  fee_percent   NUMERIC(5,2) NOT NULL DEFAULT 10,    -- fee, % (gross -> net)
  rub_to_uah    NUMERIC(10,4) NOT NULL DEFAULT 0.52, -- 1 ruble = N UAH
  usd_rate      NUMERIC(10,4) NOT NULL DEFAULT 0,    -- 1 dollar = N UAH (0 = not set)
  created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- User's game account
CREATE TABLE IF NOT EXISTS game_accounts (
  id         SERIAL PRIMARY KEY,
  user_id    INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game       VARCHAR(100) NOT NULL,
  nickname   VARCHAR(100) NOT NULL,
  login      VARCHAR(100),
  server     VARCHAR(100),
  notes      TEXT,
  created_at TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- Currency inside a game account: amount = "gross", rate = rate (rubles per unit)
CREATE TABLE IF NOT EXISTS currencies (
  id         SERIAL PRIMARY KEY,
  account_id INTEGER       NOT NULL REFERENCES game_accounts(id) ON DELETE CASCADE,
  name       VARCHAR(50)   NOT NULL,
  amount     NUMERIC(18,4) NOT NULL DEFAULT 0,
  rate       NUMERIC(18,4) NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ   NOT NULL DEFAULT now(),
  UNIQUE (account_id, name)
);

-- Auction fee per game (if there is no row, users.fee_percent is used)
CREATE TABLE IF NOT EXISTS game_settings (
  user_id     INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game        VARCHAR(100) NOT NULL,
  fee_percent NUMERIC(5,2) NOT NULL,
  rate        NUMERIC(18,4) NOT NULL DEFAULT 0,  -- FP rate: rubles per rate unit (rate_unit)
  rate_unit   INTEGER       NOT NULL DEFAULT 1,  -- rate unit: 1 (piece), 1000 (1k) or 1000000 (1kk)
  PRIMARY KEY (user_id, game)
);

CREATE INDEX IF NOT EXISTS idx_accounts_user ON game_accounts(user_id);
CREATE INDEX IF NOT EXISTS idx_currencies_account ON currencies(account_id);

-- Sales history: a snapshot of the row and calculation at the time of the sale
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
  rate_unit   INTEGER       NOT NULL DEFAULT 1,
  rub_to_uah  NUMERIC(10,4) NOT NULL,
  usd_rate    NUMERIC(10,4) NOT NULL,
  note        TEXT,
  sold_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_sales_user_date ON sales(user_id, sold_at DESC);

-- Screenshots and files of a sale (up to 10 per sale)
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
