CREATE TABLE IF NOT EXISTS users (
  id            SERIAL PRIMARY KEY,
  username      VARCHAR(50)  NOT NULL UNIQUE,
  password_hash TEXT         NOT NULL,
  fee_percent   NUMERIC(5,2) NOT NULL DEFAULT 10,    -- комиссия, % (грязными -> чистыми)
  rub_to_uah    NUMERIC(10,4) NOT NULL DEFAULT 0.52, -- 1 руб = N грн
  usd_rate      NUMERIC(10,4) NOT NULL DEFAULT 0,    -- 1 доллар = N грн (0 = не задан)
  created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- Игровой аккаунт пользователя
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

-- Валюта внутри игрового аккаунта: amount = "грязными", rate = курс (руб за единицу)
CREATE TABLE IF NOT EXISTS currencies (
  id         SERIAL PRIMARY KEY,
  account_id INTEGER       NOT NULL REFERENCES game_accounts(id) ON DELETE CASCADE,
  name       VARCHAR(50)   NOT NULL,
  amount     NUMERIC(18,4) NOT NULL DEFAULT 0,
  rate       NUMERIC(18,4) NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ   NOT NULL DEFAULT now(),
  UNIQUE (account_id, name)
);

-- Комиссия аукциона по каждой игре (если строки нет, берётся users.fee_percent)
CREATE TABLE IF NOT EXISTS game_settings (
  user_id     INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  game        VARCHAR(100) NOT NULL,
  fee_percent NUMERIC(5,2) NOT NULL,
  rate        NUMERIC(18,4) NOT NULL DEFAULT 0,  -- курс ФП: руб за единицу курса (rate_unit)
  rate_unit   INTEGER       NOT NULL DEFAULT 1,  -- единица курса: 1 (шт), 1000 (1к) или 1000000 (1кк)
  PRIMARY KEY (user_id, game)
);

CREATE INDEX IF NOT EXISTS idx_accounts_user ON game_accounts(user_id);
CREATE INDEX IF NOT EXISTS idx_currencies_account ON currencies(account_id);

-- История продаж: снимок строки и расчёта на момент продажи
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

-- Скриншоты и файлы к продаже (до 10 на продажу)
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
