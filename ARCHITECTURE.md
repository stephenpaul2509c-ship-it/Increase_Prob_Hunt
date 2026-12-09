# AI Job Hunter — Complete System Architecture & Onboarding Guide

> **Purpose of this document:** Self-contained technical reference for starting a new conversation/context thread. Reading this file gives full visibility into the codebase, architecture, data flow, security model, deployment setup, and current operational state.

---

## 1. Project Overview & Candidate Profile

An autonomous, multi-platform, dual-track AI job-hunting and application system built for **Stephen Paul R** (1 YOE Computer Vision, Machine Learning, GeoAI Engineer & AI Data Training Specialist).

### Core Capabilities
1. **Multi-Platform Scraping (Cloud + Residential + Direct ATS):** Collects fresh openings across LinkedIn, Internshala, Foundit, Naukri, Indeed, JSearch, and direct Greenhouse/Lever/Ashby company boards.
2. **Dual-Track Isolation:** Strictly separates **Engineering** roles from **Data Annotation / RLHF / AI Training** roles and dispatches them to two separate Telegram bots with zero cross-contamination.
3. **AI Scoring & ATS Resume Booster:** Uses Gemini (`gemini-3.8-flash` / `gemini-3.1-flash-lite` / `gemini-3.6-flash`) with NVIDIA NIM fallback (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`) to score roles against [`resume_data.py`](resume_data.py), enforce a strict `>= 90%` match threshold, identify missing ATS keywords, and generate copy-ready resume bullets.
4. **Interactive Telegram Dual-Bot Workflow:** Delivers HTML cards with inline buttons (`1-Tap Apply`, `ATS Resume Builder`, `Recruiter Search`, `Reject Job`) and supports live `hunt` / `/reject <reason>` commands via [`bot.py`](bot.py).
5. **Authenticated Web Dashboard & Live ATS Resume Builder:** Hosted via [`dashboard_server.py`](dashboard_server.py) (local + Render) with owner login, CSRF protection, AmbitionBox company intelligence, email reply tracking, and a live PDF/text ATS resume editor ([`web/resume-builder.html`](web/resume-builder.html)).
6. **Transactional Persistence:** Uses [`storage.py`](storage.py) (PostgreSQL via `DATABASE_URL` in production, SQLite `job_hunter.sqlite3` locally) with atomic application claims and duplicate prevention.

---

## 2. Current Operational & Git State (Read This First!)

When picking up work in a new thread, keep these two important facts in mind:

1. **Uncommitted Modular Refactor in Local Workspace:**
   - A major architectural upgrade exists in the local working tree (`d:\Agent\ai-job-hunter`) and has **not yet been committed/pushed** to `origin/main`.
   - This local refactor introduced:
     - Transactional DB storage ([`storage.py`](storage.py), [`DATABASE_SETUP.md`](DATABASE_SETUP.md))
     - Direct ATS scrapers ([`ats_scraper.py`](ats_scraper.py), [`ats_boards.json`](ats_boards.json), [`ATS_SETUP.md`](ATS_SETUP.md))
     - Modular domain services (`job_identity.py`, `job_matching.py`, `application_service.py`, `reply_service.py`, `analytics.py`, `feedback.py`, `run_tracking.py`, `runtime_services.py`)
     - Owner authentication & CSRF protection ([`dashboard_auth.py`](dashboard_auth.py), [`web/auth.js`](web/auth.js), [`ADMIN_SETUP.md`](ADMIN_SETUP.md))
     - Offline test suites (`test_persistence.py`, `test_dashboard_security.py`, `check_frontend.py`)
   - **Important:** Check `DATABASE_SETUP.md` and `ADMIN_SETUP.md` before pushing/deploying to Render or GitHub Actions, because the refactored cloud code intentionally fails startup if `DATABASE_URL` or dashboard owner credentials are missing.

2. **GitHub Actions Cloud Runner Status:**
   - `.github/workflows/daily_jobs.yml` is triggered ~11–12 times/day (hourly 9 AM – 7 PM IST) by `cron-job.org` via `workflow_dispatch`.
   - As of `2026-11-24`, `origin/main` is a **private** repo that hit GitHub Actions' free 2,000 min/month / `$0` spending limit (jobs fail in ~2 seconds before starting with a GitHub billing annotation).
   - **Resolution options:** Switch repo visibility to Public (unlimited free Actions minutes), raise the GitHub Billing spending limit / reduce `cron-job.org` frequency, or run locally / via self-hosted runner.

3. **Python Environment (Windows):**
   - Always run commands with the project virtual environment: `.\.venv\Scripts\python.exe` (system `D:\conda\python.exe` lacks project dependencies).

---

## 3. High-Level System Architecture

```mermaid
flowchart TD
    subgraph SOURCES ["1. Multi-Source Job Ingestion"]
        CLOUD_SCRAPERS["☁️ Cloud Scrapers (hunter.py)<br/>LinkedIn Guest API, Internshala, Foundit, JSearch"]
        ATS_SCRAPER["🏢 Direct ATS (ats_scraper.py)<br/>Greenhouse, Lever, Ashby (ats_boards.json)"]
        LOCAL_SCRAPERS["🏠 Residential IP (local_scraper.py)<br/>Naukri (Playwright), Indeed (JobSpy)"]
    end

    CLOUD_SCRAPERS & ATS_SCRAPER & LOCAL_SCRAPERS --> FILTER["🛡️ Track Classification & 4-Layer Filter<br/>(utils.py + job_identity.py)"]

    FILTER -->|track == 'engineering'| ENG["⚙️ Engineering Pool<br/>CV, ML, DL, GeoAI, RAG"]
    FILTER -->|track == 'annotation'| ANN["🏷️ Annotation Pool<br/>Data Annotation, RLHF, AI Trainer"]

    ENG & ANN --> MATCH["🧠 LLM Evaluation & Validation<br/>(hunter.py + job_matching.py)<br/>Gemini 3.8 Flash -> 3.1 Flash-Lite -> NVIDIA NIM"]

    MATCH -->|">=90% Match"| DISPATCH["📲 Dual-Bot Telegram Dispatcher"]
    DISPATCH -->|Engineering| BOT1["🤖 Stephen Job Hunt Bot<br/>(TELEGRAM_BOT_TOKEN)"]
    DISPATCH -->|Annotation| BOT2["🤖 Annotation Hunter Bot<br/>(TELEGRAM_ANNOTATION_BOT_TOKEN)"]

    BOT1 & BOT2 <-->|Commands /hunt, /reject| LISTENER["🎧 bot.py (Dual Polling Threads)"]
    BOT1 & BOT2 -->|Action Links| WEB["🌐 dashboard_server.py + dashboard_auth.py<br/>Web UI, Resume Builder, 1-Click Confirm"]

    subgraph SERVICES ["Domain Services & Persistence"]
        APP["📤 application_service.py<br/>Transactional SMTP Claims (email_sender.py)"]
        REPLY["📥 reply_service.py<br/>IMAP Reply Scanner (email_reply_checker.py)"]
        FB["🚫 feedback.py<br/>Track-Scoped Rejection Rules"]
        DB["🗄️ storage.py (Repository)<br/>PostgreSQL (DATABASE_URL) / SQLite (local)"]
    end

    LISTENER & WEB & MATCH --> APP & REPLY & FB
    APP & REPLY & FB & FILTER --> DB
```

---

## 4. Directory & Module Map

### Core Pipeline & Scrapers
| File | Role |
| :--- | :--- |
| [`hunter.py`](hunter.py) | Main orchestrator: coordinates scraping, deduplication, LLM scoring (`match_jobs_with_gemini`, `match_annotation_jobs_with_gemini`), Telegram HTML card dispatch (`send_telegram_alert`), and CLI/env track routing (`run_hunt`, `main`). |
| [`local_scraper.py`](local_scraper.py) | Residential-IP scrapers: `fetch_naukri_jobs` (Playwright Chromium) and `fetch_indeed_jobs` (JobSpy), with per-category limits and track-specific URLs/queries. |
| [`ats_scraper.py`](ats_scraper.py) | Public read-only ATS board collector (`fetch_ats_jobs`) for Greenhouse, Lever, and Ashby configured via [`ats_boards.json`](ats_boards.json). |
| [`utils.py`](utils.py) | Shared rules & helpers: `classify_job_track`, `is_unwanted_job`, `extract_valid_recruiter_email` (blocks disability/accommodation/support inboxes), `detect_apply_type`, `clean_job_text`, `clean_company_name`, `atomic_write_json`, `merge_history_dicts`. |
| [`resume_data.py`](resume_data.py) | Candidate resume text, skills, experience, and portfolio links used by LLM prompts and the Resume Builder. |
| [`Stephen_Paul_R_Resume.pdf`](Stephen_Paul_R_Resume.pdf) | Resume PDF attached to automated/confirmed recruiter application emails. |

### Domain Services & Persistence
| File | Role |
| :--- | :--- |
| [`storage.py`](storage.py) | Transactional storage `Repository` (`PostgreSQL` when `DATABASE_URL` is set, `job_hunter.sqlite3` locally). Implements optimistic/transactional snapshots, `ConflictError`, `load_history`, `save_history`, `reconcile`. |
| [`runtime_services.py`](runtime_services.py) | Compatibility layer exposing `load_applied_history`, `save_applied_history`, `sync_applied_history_with_git`, `auto_commit_push_history`, `safe_git_pull_rebase`. |
| [`job_identity.py`](job_identity.py) | Canonical listing identity & deduplication: `platform`, `extract_job_id`, `clean_job_url`, `job_key`, `job_clone_key`, `make_job_key`, `is_job_already_shown`. |
| [`job_matching.py`](job_matching.py) | Validates LLM-generated matches against trusted scraped fields (`validated_matches`, `manual_review_cards`, `match_jobs`). |
| [`application_service.py`](application_service.py) | Durable transactional SMTP claim lifecycle (`application_id`, `send_once`, `match_reply`, `record_reply`) preventing duplicate sends across concurrent workers. |
| [`reply_service.py`](reply_service.py) | Read-only IMAP scanner (`check_replies`) matching recruiter replies strictly by Message-ID / In-Reply-To / References headers. |
| [`analytics.py`](analytics.py) | Dashboard data projection (`consolidated`) joining jobs, applications, and statuses. |
| [`feedback.py`](feedback.py) | Unified track-scoped adaptive rejection rules (`normalize_feedback`, `match_feedback`, `reject_job`). |
| [`run_tracking.py`](run_tracking.py) | `@observed` decorator persisting run metrics and distinguishing `empty_or_no_delivery` outcomes. |

### Telegram Bot, Email & Web Dashboard
| File | Role |
| :--- | :--- |
| [`bot.py`](bot.py) | Multi-threaded Telegram long-polling listener (`listen_for_messages`, `listen_for_bot`) running Engineering and Annotation bots concurrently; handles `hunt`/`/hunt`, `/reject <reason>`, swipe-replies, and syncs rejections to dashboard. |
| [`email_sender.py`](email_sender.py) | Gmail SMTP (`smtp.gmail.com:587`) sender (`send_application_email`) with PDF attachment and Message-ID tracking. |
| [`email_reply_checker.py`](email_reply_checker.py) | IMAP polling helper (`check_for_recruiter_replies`) and Telegram reply alert dispatcher. |
| [`dashboard_server.py`](dashboard_server.py) | `ThreadedHTTPServer` + `DashboardHandler` serving the UI, analytics API, AmbitionBox cache, email confirmation/dispatch, reply checking, and Gemini-powered ATS Resume Builder APIs. |
| [`dashboard_auth.py`](dashboard_auth.py) | Owner authentication (`AuthStore`, `AuthenticatedDashboardMixin`): salted `scrypt` password hashing, 8-hour in-memory sessions, 5-attempt/15-min lockout, CSRF tokens, and 10-min one-time action confirmations. |
| [`web/index.html`](web/index.html), [`web/resume-builder.html`](web/resume-builder.html), [`web/auth.js`](web/auth.js) | Frontend UI for job tracking, multi-track filtering, adaptive rules, and live interactive ATS Resume Builder. |
| [`verify_ambitionbox.py`](verify_ambitionbox.py) | Populates/verifies [`ambitionbox_cache.json`](ambitionbox_cache.json) with company ratings and salary/review metadata. |

### Ops, Setup, Migrations & Tests
| File | Role |
| :--- | :--- |
| [`.github/workflows/daily_jobs.yml`](.github/workflows/daily_jobs.yml) | Cloud runner (`ubuntu-latest`): runs `hunter.py` with `ENABLE_LOCAL_SCRAPERS=false`, `ENABLE_ATS_SCRAPER=true`, `workflow_dispatch` track dropdown (`all`, `engineering`, `annotation`). |
| [`.github/workflows/local_jobs.yml`](.github/workflows/local_jobs.yml) | Self-hosted PC runner (`hourly 9 AM–6 PM IST`): runs `local_scraper.py` via `hunter.py` with `LOCAL_ONLY_SCRAPERS=true`. |
| [`render.yaml`](render.yaml), [`Procfile`](Procfile), [`requirements-dashboard.txt`](requirements-dashboard.txt) | Render web service deployment configuration for `dashboard_server.py`. |
| [`START_BOT.bat`](START_BOT.bat), [`START_DASHBOARD.bat`](START_DASHBOARD.bat), [`START_JOB_HUNTER.bat`](START_JOB_HUNTER.bat), [`RUN_ONCE.bat`](RUN_ONCE.bat) | Windows one-click launchers. |
| [`migrate_history.py`](migrate_history.py), [`backup_history.py`](backup_history.py), [`cleanup_history.py`](cleanup_history.py), [`configure_dashboard_admin.py`](configure_dashboard_admin.py) | DB migration from `applied_history.json`, private snapshot export, read-only storage audit, and admin password setup. |
| [`test_persistence.py`](test_persistence.py), [`test_dashboard_security.py`](test_dashboard_security.py), [`check_frontend.py`](check_frontend.py) | Offline unit/integration test suites (SQLite transactions, identity, security/CSRF/auth, JS syntax). |

---

## 5. Dual-Track Routing & 4-Layer Isolation

The system enforces strict separation between **Engineering** (`track="engineering"`) and **Data Annotation / AI Training** (`track="annotation"`):

1. **Layer 1 — Pre-Filter Gate ([`utils.py`](utils.py)):**
   - `classify_job_track(title, company, description)` checks known annotation companies (`ANNOTATION_COMPANIES`: Innodata, Scale AI, Outlier, Alignerr, TELUS International, Welocalize, Mercor, Appen, etc.) and annotation keywords (`ANNOTATION_KEYWORDS`) before engineering keywords (`POSITIVE_TECHNICAL_KEYWORDS`).
   - `is_unwanted_job(..., track="engineering")` explicitly rejects any job classified as `annotation`, and vice-versa.
2. **Layer 2 — Engineering Prompt Hard Reject ([`hunter.py`](hunter.py)):**
   - `match_jobs_with_gemini` instructs the LLM to zero-tolerance reject Data Annotation, Labeling, RLHF, and AI Trainer roles.
3. **Layer 3 — Strict Track Partitioning ([`hunter.py`](hunter.py)):**
   - `engineering_jobs = [j for j in unseen_jobs if j.get("track") == "engineering"]`
   - `annotation_jobs = [j for j in unseen_jobs if j.get("track") == "annotation"]`
4. **Layer 4 — Token & Card-Level Dispatch Guardrails ([`hunter.py`](hunter.py)):**
   - `send_telegram_alert(..., track="annotation")` **never** falls back to `TELEGRAM_BOT_TOKEN`. If `TELEGRAM_ANNOTATION_BOT_TOKEN` is unset, annotation dispatch is skipped.
   - Each parsed card is re-checked with `classify_job_track` right before Telegram delivery; cross-track cards are dropped.

---

## 6. Web Dashboard & Security Model

### Key HTTP Endpoints ([`dashboard_server.py`](dashboard_server.py))
- **Pages:** `/`, `/index.html`, `/resume-builder.html`, `/login`
- **Read APIs:** `/api/data`, `/api/export`, `/api/feedback`, `/api/resume/base`, `/api/resume/tailored`
- **Mutation APIs (Session + CSRF required):**
  - `POST /api/track` — update job status/notes/interview date
  - `POST /api/feedback`, `POST /api/feedback/delete` — manage track-scoped adaptive rejection rules (bot sync allowed via `DASHBOARD_BOT_SYNC_TOKEN` on `/api/reject-job`)
  - `POST /api/check_replies`, `POST /api/sync` — IMAP reply scan & history sync
  - `POST /api/resume/analyze-ats`, `POST /api/resume/suggest-paragraph`, `POST /api/resume/save-tailored` — ATS keyword highlighting, LLM paragraph tailoring, and tailored resume persistence
- **Telegram Action Confirmation Routes (Login + 10-min one-time confirmation):**
  - `/api/send-email` — transactional SMTP claim + email dispatch
  - `/api/quick-applied` — mark job applied from Telegram card button

### Security Model ([`dashboard_auth.py`](dashboard_auth.py), [`ADMIN_SETUP.md`](ADMIN_SETUP.md))
- Local owner credentials live in `.dashboard_auth.json` (gitignored); production uses `DASHBOARD_ADMIN_USERNAME` + `DASHBOARD_PASSWORD_HASH`.
- Server refuses startup if owner credentials (or `DATABASE_URL` in cloud mode) are missing.
- All requests capped at 1 MiB; query strings omitted from HTTP logs; same-origin + CSRF enforced.

---

## 7. Environment Variables & Secrets

| Variable | Where Used | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | `hunter.py`, `dashboard_server.py` | Google Gemini API key |
| `GEMINI_MODEL` | `hunter.py` | Primary model (default `gemini-3.8-flash`) |
| `NVIDIA_API_KEY` / `NVIDIA_MODEL` | `hunter.py` | Tertiary LLM fallback (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`) |
| `TELEGRAM_BOT_TOKEN` | `hunter.py`, `bot.py`, `email_reply_checker.py` | Primary Engineering Hunter bot token |
| `TELEGRAM_CHAT_ID` | `hunter.py`, `bot.py` | Authorized Telegram user chat ID |
| `TELEGRAM_ANNOTATION_BOT_TOKEN` | `hunter.py`, `bot.py` | Annotation Hunter bot token (`@Annotation_hunter_25_bot`) |
| `TELEGRAM_ANNOTATION_CHAT_ID` | `hunter.py`, `bot.py` | Annotation chat ID (defaults to `TELEGRAM_CHAT_ID`) |
| `DATABASE_URL` | `storage.py`, Workflows, Render | PostgreSQL URL for shared cross-device state (local dev falls back to `job_hunter.sqlite3`) |
| `SENDER_EMAIL` / `GMAIL_APP_PASSWORD` | `email_sender.py`, `email_reply_checker.py` | Gmail SMTP & IMAP credentials |
| `RAPIDAPI_KEY` | `hunter.py` | JSearch API key |
| `LOOKBACK_SECONDS` | `hunter.py` | Freshness window in seconds (default `14400`–`18000`) |
| `ENABLE_LOCAL_SCRAPERS` / `LOCAL_ONLY_SCRAPERS` | `hunter.py` | Controls Naukri/Indeed local Playwright/JobSpy execution |
| `ENABLE_ATS_SCRAPER` / `ATS_LOOKBACK_HOURS` | `ats_scraper.py` | Controls Greenhouse/Lever/Ashby collection |
| `HUNT_TRACK` | `hunter.py` | `all`, `engineering`, or `annotation` |
| `DASHBOARD_ADMIN_USERNAME` / `DASHBOARD_PASSWORD_HASH` | `dashboard_auth.py` | Render owner login credentials |
| `DASHBOARD_PUBLIC_ORIGIN` / `DASHBOARD_COOKIE_SECURE` | `dashboard_auth.py` | Cookie/origin security for Render |
| `DASHBOARD_BOT_SYNC_TOKEN` | `bot.py`, `dashboard_server.py` | Shared secret for bot-to-dashboard rejection sync |

---

## 8. Common Commands & Offline Verification

Run all commands from `d:\Agent\ai-job-hunter`:

```powershell
# 1. Run offline regression tests (no external network/SMTP/Telegram calls)
.\.venv\Scripts\python.exe -m unittest test_persistence test_dashboard_security -q

# 2. Syntax-check frontend inline JS
.\.venv\Scripts\python.exe check_frontend.py

# 3. Safe read-only ATS board smoke test
.\.venv\Scripts\python.exe ats_scraper.py

# 4. Run manual hunt by track
.\.venv\Scripts\python.exe hunter.py --track=engineering
.\.venv\Scripts\python.exe hunter.py --track=annotation

# 5. Start Dual Telegram Bot Listener / Web Dashboard
.\.venv\Scripts\python.exe bot.py
.\.venv\Scripts\python.exe dashboard_server.py

# 6. Migrate legacy JSON to DB (preview then apply locally)
.\.venv\Scripts\python.exe migrate_history.py
.\.venv\Scripts\python.exe migrate_history.py --local --apply
```
