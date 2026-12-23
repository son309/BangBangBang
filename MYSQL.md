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

The first start imports `data/bangbang.sqlite3` into the empty MySQL schema.
For an existing SQLite save, set `BB_SQLITE_IMPORT_SOURCE` to that file **before
first start**. Once `_bb_schema` records a verified import, the backend uses
MySQL only and never re-seeds player progress. A nonempty unmarked target is
rejected. An interrupted import can retry empty tables; player rows and the
completed marker commit together. Keep the original source as a backup.

The Windows portable launcher also requires these MySQL settings and installed
Python packages. The older embedded Python distribution does not automatically
include newly added packages; the standard Python command above is supported.

## Railway

The existing `bangbang-server` uses `BB_MYSQL_URL=${{MySQL.MYSQL_URL}}` over the
private Railway network. A separate official MySQL service has its own persistent
volume at `/var/lib/mysql`. No public database TCP proxy is required.

On first migration deployment the old volume-mounted game process stops, then
startup snapshots `/persist/bangbang.sqlite3` to
`/persist/bangbang-before-mysql.sqlite3`, imports the live source, and checks every
table's row count, canonical content checksum and declared foreign-key relation.
Only a successful import starts the game. Existing usernames, password hashes,
profile IDs, progress, soft-deletion flags and receipts are preserved.

MySQL uses InnoDB transactions. A MySQL advisory write lock preserves the game's
previous single-writer contract for profile allocation and multi-table rewards.
Existing schema/index declarations are skipped without executing DDL inside
transactions, avoiding MySQL's implicit DDL commits. The mail metadata trigger
uses native MySQL BEFORE INSERT semantics.

## Backups and recovery

Use `mysqldump --single-transaction --routines --triggers` with credentials passed
through a private option file, or Railway MySQL volume backups. Copying the old
SQLite file does **not** back up new MySQL progress. Do not commit live database
exports, passwords or `.env` to GitHub. GitHub contains code and the original
import seed, not a synchronized production database.

The pre-migration SQLite volume is retained for recovery. After MySQL accepts
new gameplay writes, rolling back to SQLite would lose those new writes; perform
an explicit reverse data transfer before any such rollback.

## Tests

Use a disposable MySQL/MariaDB instance with CREATE DATABASE permission:

```
BB_TEST_MYSQL_URL=mysql://root:password@127.0.0.1:3306/ python -m unittest discover -s tests -p 'test_*.py' -v
```

Every fixture creates and drops a uniquely named `bb_test_…` schema. Tests never
fall back to `BB_MYSQL_URL` when `BB_TEST_MYSQL_URL` is missing. Without it the
integration suite is skipped. Never point this setting at production credentials.
