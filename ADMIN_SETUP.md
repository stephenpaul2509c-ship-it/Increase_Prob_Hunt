# Dashboard owner login

The existing local owner is configured in `.dashboard_auth.json` (ignored by Git).
Only a salted scrypt password hash is stored. Start or restart the dashboard with
`START_DASHBOARD.bat`, then visit `http://localhost:5050/login`.

All dashboard pages and APIs require an owner session. Sessions expire after eight
hours, are held in server memory, and are invalidated by restart or sign-out.
This implementation is intended for one dashboard process. Five failed owner login
attempts trigger a 15-minute account-wide cooldown; this also means an attacker can
temporarily lock the account by submitting bad passwords.

## Render deployment

Local ignored files are not deployed. Set these environment variables on Render
before deploying the updated code:

| Variable | Value |
| --- | --- |
| `DASHBOARD_ADMIN_USERNAME` | The username from local `.dashboard_auth.json` |
| `DASHBOARD_PASSWORD_HASH` | The complete `password_hash` value from that file, including `$` separators |
| `DASHBOARD_PUBLIC_ORIGIN` | The exact HTTPS dashboard origin, without a trailing path |
| `DASHBOARD_COOKIE_SECURE` | `true` |
| `DATABASE_URL` | PostgreSQL connection URL for the shared database; see `DATABASE_SETUP.md` |
| `DASHBOARD_BOT_SYNC_TOKEN` | The matching value from local `.env`; share only with the trusted bot process |

The server refuses startup without owner credentials. Secure cookies are enabled
automatically on Render or when the configured public origin uses HTTPS. Local
HTTP uses HttpOnly, SameSite=Lax cookies without Secure so localhost login works.
Use HTTPS whenever accessing the dashboard over an untrusted network.

The bot sync token only authorizes POST `/api/reject-job`; it cannot read the
dashboard, send applications, or invoke Git synchronization. Keep it out of URLs.

## Changing the password

Run the following from the project directory. It prompts without echoing the
password and updates the ignored local hash file. Update the Render hash separately
and restart the dashboard to revoke existing sessions.

```powershell
.\.venv\Scripts\python.exe configure_dashboard_admin.py
```

## Action protections

- API mutations require a session and a CSRF token; cross-origin access is disabled.
- Telegram email and quick-status links open a confirmation page after login.
- Confirmations expire after ten minutes and can be used once. The email route also
  claims each job/recipient application transactionally before SMTP. Concurrent
  workers cannot claim the same send. Uncertain sends require reconciliation.
  See `DATABASE_SETUP.md` for migration and delivery limitations.
- Requests are limited to 1 MiB. Query strings are omitted from HTTP logs.
- Git synchronization only performs a fast-forward pull on a clean checkout. Local
  edits or branch divergence cause a reported failure; no hard reset is performed.

## Offline verification

```powershell
.\.venv\Scripts\python.exe -m unittest test_dashboard_security -q
```

Tests run a temporary loopback HTTP server and mock email delivery and state writes.
They do not send email/Telegram messages or modify application history.
