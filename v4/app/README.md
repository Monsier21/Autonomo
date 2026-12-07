# Game Tracker

A personal cabinet for tracking game accounts and in-game currency.
Stack: Node.js + Express, React (Vite), PostgreSQL in Docker.

## Running

### 1. Database (Docker)

```bash
cp .env.example .env        # change the password if you like
docker compose up -d db
```

The tables are created automatically from `db/init.sql` on the first start.
Data is kept in the Docker volume `pgdata` and survives a container restart.

### 2. Backend

```bash
cd backend
cp .env.example .env        # the password in DATABASE_URL must match the root .env
npm install
npm run dev                 # http://localhost:4000
```

Be sure to replace `JWT_SECRET` with a long random string.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev                 # http://localhost:5173
```

Open http://localhost:5173, register and add accounts.

## API

| Method | Path | Description |
|---|---|---|
| POST | `/api/auth/register` | Registration |
| POST | `/api/auth/login` | Login, returns a JWT |
| GET | `/api/accounts` | Accounts with currencies |
| POST | `/api/accounts` | New account |
| PUT | `/api/accounts/:id` | Update an account |
| DELETE | `/api/accounts/:id` | Delete an account |
| PUT | `/api/accounts/:id/currencies` | Add a currency or update the amount |
| DELETE | `/api/accounts/:id/currencies/:currencyId` | Delete a currency |
| GET | `/api/settings` | Rub→UAH and $→UAH rates, default fee, fees and FP rates per game |
| PUT | `/api/settings` | Change the rub→UAH and $→UAH rates and the default fee |
| PUT | `/api/game-fee` | Create a game or change its auction fee |
| DELETE | `/api/games?game=...` | Delete a game with all accounts and currencies |
| POST | `/api/sales` | Sale (multipart: `currency_id`, `note`, up to 10 `files`). Zeroes "Gross", saves a calculation snapshot |
| GET | `/api/sales` | Sales history with the file list |
| GET | `/api/sales/:id/files/:fileId` | Sale file (owner only, with a token) |
| DELETE | `/api/sales/:id` | Delete a sale record together with its files |

## Sales and screenshots

- The "Sold" button in an account row zeroes "Gross" and records the sale in the "Sales history".
- You can attach 0 to 10 files to a sale (up to 10 MB each): paste from the clipboard (Ctrl+V), drag in or pick.
- Files are stored in the database itself (table `sale_files`), so they go into `pg_dump` and the Docker volume.
- The sale is calculated on the server at the fee and rates of the moment of the sale and does not change when they are edited later.

## Announcements

The page shows links to the official announcement boards and a feed from `frontend/src/data/announcements.json`.
Add to it only what is confirmed on the publisher's official site:

```json
{
  "checked_at": "2026-10-27",
  "items": [
    {
      "game": "AION 2",
      "type": "server",
      "title": "Announcement title",
      "date": "2026-11-05",
      "summary": "Briefly, what opens",
      "source_name": "NC official site",
      "source_url": "https://aion2.plaync.com/..."
    }
  ]
}
```

`type`: `server` (new server), `release` (release) or `other`. Entries without `source_url` are not shown, past dates are hidden.

All routes except `/auth/*` require the header `Authorization: Bearer <token>`.

## FP rate and prices per 1 piece / 1k / 1kk

In the game header the FP rate is set in rubles per the chosen unit: per 1 piece, per 1k (1,000) or per 1kk (1,000,000).
The unit is stored in `game_settings.rate_unit` (1, 1000 or 1000000; default 1, so old calculations do not change)
and remembered in every sale (`sales.rate_unit`). "Gross" and "Net" are entered in the same units as the rate
(for example, 12.47 at a per-1kk rate means 12.47 million), so `rub = net × rate` - without division.

Next to the rate field a "Price per currency unit" table is computed automatically: the same rate converted
to 1 piece / 1k / 1kk (just a different amount of currency, the rate itself does not change) - in rubles, hryvnias and dollars.

At the top of the game page the "Gross" and "Net" sums over all accounts are shown (per currency), as well as UAH and $.
In the accounts table the "Gross" and "Net" columns have a copy button: only values
above zero go to the clipboard (zero and empty rows are skipped), one number per row, with a decimal comma - convenient
to paste into Excel.

## Useful

- Do not store game account passwords in the app, only the nick, server and notes.
- Reset the database completely: `docker compose down -v`.
- Inspect the data: `docker exec -it game-tracker-db psql -U gametracker`.
