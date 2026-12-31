# MySQL — Bang Bang

All runtime persistence now uses MySQL: accounts and sessions, characters and
wallets, inventory and tanks, Guilds, ranks and match history, mailbox receipts,
shared events, and native configuration catalogs. The backend uses PyMySQL.
The SQL boundary parses existing static game queries with SQLGlot, converts
upserts and identifiers to MySQL, and binds player values separately.

## Run locally

1. Install Python 3.12+ and MySQL 9, or use Docker Compose for the database.
2. Copy `.env.example` to `.env`. Choose a local MySQL root password and put the
   same password in `BB_MYSQL_URL`. URL-encode special characters in the URL.
3. With Docker: `docker compose up -d mysql`. With an existing MySQL server:
   create an empty database named `bangbang` with `utf8mb4_bin` collation and set
   `BB_MYSQL_URL=mysql://user:password@127.0.0.1:3306/bangbang`.
4. Run `python -m pip install -r requirements.txt`.
5. Run `python server/app.py --html5-local --bind 127.0.0.1 --port 18083`.
6. Open `http://127.0.0.1:18083/html5/`. Management is `/admin/` and retains its
   separate `BB_DASHBOARD_USERNAME`, `BB_DASHBOARD_PASSWORD_SALT` and
   `BB_DASHBOARD_PASSWORD_HASH` configuration.

The first start initializes an empty MySQL schema from `data/mysql_seed/`.
This is a compressed native MySQL seed package with checksummed table rows,
binary values and native DDL. Existing initialized MySQL databases are never
reseeded or reset. Nonempty unmarked target tables are rejected. Player rows
and the completed marker commit in one transaction.

The Windows portable launcher also requires these MySQL settings and installed
Python packages. The older embedded Python distribution does not automatically
include newly added packages; the standard Python command above is supported.

## Railway

The existing `bangbang-server` uses `BB_MYSQL_URL=${{MySQL.MYSQL_URL}}` over the
private Railway network. A separate official MySQL service has its own persistent
volume at `/var/lib/mysql`. No public database TCP proxy is required.

Production startup requires the existing initialized MySQL database. It does
not import old database files or fall back to a local database. Retired files
on the former game volume are removed only after MySQL validation succeeds.

MySQL uses InnoDB transactions. A MySQL advisory write lock preserves the game's
previous single-writer contract for profile allocation and multi-table rewards.
Existing schema/index declarations are skipped without executing DDL inside
transactions, avoiding MySQL's implicit DDL commits. The mail metadata trigger
uses native MySQL BEFORE INSERT semantics.

## Backups and recovery

Use `mysqldump --single-transaction --routines --triggers` with credentials passed
through a private option file, or Railway MySQL volume backups. Do not commit live database
exports, passwords or `.env` to GitHub. GitHub contains code and the original
import seed, not a synchronized production database.

## Tests

Use a disposable MySQL/MariaDB instance with CREATE DATABASE permission:

```
BB_TEST_MYSQL_URL=mysql://root:password@127.0.0.1:3306/ python -m unittest discover -s tests -p 'test_*.py' -v
```

Every fixture creates and drops a uniquely named `bb_test_…` schema. Tests never
fall back to `BB_MYSQL_URL` when `BB_TEST_MYSQL_URL` is missing. Without it the
integration suite is skipped. Never point this setting at production credentials.

## Private local accounts

The factory seed now contains no game accounts, characters, owned tanks,
Guilds, ranking entries, match history or account administration receipts.
Only anonymous starter templates and native configuration are retained.

For a loopback development database, run `python server/setup_local.py --url
mysql://user:password@127.0.0.1:3306/bangbang --reset-local` and enter the admin
and player passwords when prompted. This replaces only the explicitly selected
local schema, creates player `son`, and configures management user `admin` in
private `.env`. The helper refuses remote hosts and system databases. Omitting
`--reset-local` refuses an existing schema. Do not use this helper for Railway.
The `.env` file is ignored by Git and is never included in deployments.

## New-player progression

Only newly created characters receive progression version 1. They start at
account level 1 with zero EXP, no VIP or premium currency, the native level-1
Iron Man tank, the default Ash outfit and an empty collection. Bots default to
level 1. PvE clears, skills/builds and equipment begin empty; chapter stages
unlock through the existing clear requirements. Existing characters, including
`son`, are never reset or converted by startup or login.

Account EXP uses `CharLevelTemplate_table.xml` thresholds through level 40.
Completed PvP matches grant the map's native `fExp` and `iGolden`. Successful
solo clears use the existing first solo settlement row (165 EXP and 500 Bạc)
as a repeatable baseline reward; this does not implement the original daily
bonus calendar. Training rooms, forfeits and failed PvE runs grant no account
EXP. The level and wallet commit atomically with the result; a per-run receipt
prevents duplicate rewards. Native character sync updates the level/EXP display
without needing to sign in again. Tests use disposable MySQL schemas only.

## Direct Railway game URL

The root `Dockerfile` lets Railway detect the container build directly. The
service retains the real game readiness healthcheck. `.dockerignore` limits the build context to
deployment inputs, excluding local credentials, database files and Git history.

The same game service serves the HTML5 frontend, assets, APIs and native
WebSocket bridge. Open `https://bangbang-server-production.up.railway.app/`;
the root redirects to `/html5/`. No separate frontend service or Sites gateway
is required for this URL.

Set `BB_PUBLIC_ORIGIN` to the exact HTTPS origin of the Railway domain. Optional
`BB_ADDITIONAL_ORIGINS` is a comma-separated list of explicitly trusted legacy
origins. Each browser request must still pair its Origin with the same Host;
this does not enable cross-origin cookies or wildcard CORS. Browser WebSockets
use the page's own hostname and `wss:` automatically. Management remains at
`/admin/`, with the existing independent administrator credentials.

Production startup waits up to 120 seconds for transient MySQL connection
failures while a database wakes. Invalid credentials or an uninitialized schema
fail immediately; startup never resets or initializes the production database.
