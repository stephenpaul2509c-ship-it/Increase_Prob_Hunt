# Shared history rollout

This change is local only until you choose to deploy it. PostgreSQL is required
for Render and GitHub Actions. Without `DATABASE_URL`, desktop development uses
the ignored `job_hunter.sqlite3` file; that file does not synchronize computers.

## Local preview

Stop old workers before migrating so they cannot keep writing the legacy file.
Make a private backup of `applied_history.json`. Then run from this directory:

```powershell
.\.venv\Scripts\python.exe migrate_history.py
.\.venv\Scripts\python.exe migrate_history.py --local --apply
.\.venv\Scripts\python.exe dashboard_server.py
```

The first command only reports counts. Import refuses a nonempty database and
leaves the source JSON untouched. Listing IDs include the platform and retain
Indeed query IDs. Ambiguous historical email applications remain unassigned
instead of marking every job at a company as applied. Existing messages without
stored Message-ID references cannot be safely linked to later replies.

## Hosted rollout, when ready

1. Create a PostgreSQL database with your chosen provider and configure backups.
2. Add its connection URL as `DATABASE_URL` in local `.env`, Render Environment,
   and the GitHub Actions repository secret. PC and GitHub need an externally
   reachable URL. Use the provider's TLS configuration. Never commit the URL.
3. Install `requirements.txt` locally. Render only needs
   `requirements-dashboard.txt`; its blueprint build command has been updated.
   Existing Render services must also update the Build Command in Settings.
4. Stop all legacy scheduled workers. Preview and apply the JSON migration once
   with the shared `DATABASE_URL` set. Check job counts and unassigned applications.
5. Deploy the code, retaining the authentication variables in `ADMIN_SETUP.md`.
   Restart the PC worker and configure the GitHub secret before enabling runs.
6. Verify a status change on one client appears on the other. Runtime workers
   now write to the database, never commit/pull/push history through Git.

Do not deploy this revision before configuring the database: startup deliberately
fails on cloud hosts without shared storage. Keep the private original JSON for
rollback. Returning to old code requires stopping new workers and exporting a
current snapshot; the original JSON will not include subsequent database changes.
Use `python backup_history.py` to export a consistent private snapshot. These
files match `history-backup*.json` and are ignored by Git. Store backups privately.

## Delivery and operational limits

Application claims are transactional and scoped to job plus recipient. A crash or
timeout during SMTP leaves a `sending` or `uncertain` record, which blocks automatic
retry. Check Gmail Sent and reconcile that record before retrying; exactly-once
delivery cannot be guaranteed by SMTP. Do not simply delete pending claims.

Dashboard sessions are still held in memory and expire on process restart. Run a
single dashboard process. Database operations serialize through a transaction lock,
appropriate for this personal application; high-volume use needs indexed queries
and smaller transactions. Scrapers can still return empty results after upstream
errors, so run records explicitly call that outcome `empty_or_no_delivery`.

Offline tests cover SQLite transactions, concurrency, migration, authentication,
matching validation and reply association. Hosted PostgreSQL and live third-party
delivery must be verified after configuration; offline tests do not prove those
integrations work.
