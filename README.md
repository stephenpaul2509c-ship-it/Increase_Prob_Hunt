# Local improvement revision

The current revision uses transactional PostgreSQL for shared history and SQLite
for offline development. Read [DATABASE_SETUP.md](DATABASE_SETUP.md) before
deployment; earlier JSON/Git synchronization instructions below are historical.
Workers no longer push history commits. Authentication remains required.

Matching now validates JSON scores and source quotes, application records are
per job/recipient, and replies require email-thread references. The resume score
is keyword coverage (unknown without keywords), not a prediction of employer ATS
acceptance. The resume editor preserves existing claims instead of inventing
experience for missing skills. PDF export uses Print → Save as PDF for text output.
Gemini and NVIDIA matcher models are configurable with `GEMINI_MODEL`,
`GEMINI_MODELS`, `NVIDIA_MODEL`, and `NVIDIA_MODELS`. If every configured model
fails, trusted listing fields are sent as manual-review cards; those cards never
enable automatic email.

Local Naukri searches use the last-one-day freshness filter, request newest-first
ordering, and retain same-day labels (minutes, hours, or today). Keep
`START_JOB_HUNTER.bat` open while the laptop is awake; it scans every 15 minutes
by default. Set `SCAN_INTERVAL_MINUTES`, `NAUKRI_JOB_AGE_DAYS`,
`NAUKRI_SAME_DAY_ONLY`, `NAUKRI_EXPERIENCE_YEARS`, or `INDEED_HOURS_OLD` before
launching the batch file to override those defaults.

The cloud scan also reads fresh, published roles directly from configured
Greenhouse, Lever, and Ashby company boards. It uses public JSON job-board APIs,
not Google result scraping, and keeps unknown-date listings out by default. See
[direct ATS setup](ATS_SETUP.md) to manage companies, freshness, and location
controls.

---

# 💼 Dual-Track AI & Computer Vision Job Hunter Bot (India)

Dashboard access now requires an owner login. See [admin setup and deployment](ADMIN_SETUP.md)
for local login, Render secrets, session behavior, and offline security tests.

Personalized, autonomous AI talent agent and recruiter for **Stephen Paul R**. 
Continuously scans the Indian tech ecosystem across two isolated pipelines:
1. **Engineering Track:** Computer Vision, Machine Learning, Deep Learning, GeoAI & RAG roles (delivered to **Stephen Job Hunt Bot**).
2. **Data Annotation & AI Training Track:** Data Annotation, RLHF, AI Trainer, Model Evaluation & LiDAR/Image Labeling roles (delivered to **@Annotation_hunter_25_bot**).

Powered by **Gemini 3.8 Flash** with multi-cloud fallback, built-in ATS keyword resume boosting, one-tap mobile copy bullets, AmbitionBox intelligence, and a 24/7 Web Analytics Dashboard.

---

## 📁 Project Structure

```
ai-job-hunter/
├── .env                  # API keys, Gemini model config & Telegram bot tokens
├── .gitignore            # Protects secrets & environment files from git
├── hunter.py             # Main Orchestration Engine (Scrapers, Gemini, Telegram dispatch)
├── utils.py              # Shared library (Track classification, atomic JSON, spam email filters)
├── local_scraper.py      # Local Naukri (Playwright) & Indeed (JobSpy) engine
├── bot.py                # Dual Telegram Bot long-polling listener (Engineering + Annotation)
├── dashboard_server.py   # Web Analytics Dashboard, AmbitionBox intelligence & ATS Builder API
├── email_sender.py       # Automated recruiter outreach & PDF resume attacher
├── resume_data.py        # Canonical resume profile, skills & portfolio links
├── START_BOT.bat         # One-click Windows batch launcher for dual bots
├── WORKFLOW.md           # 📘 Comprehensive Architecture & Complete Workflow
├── applied_history.json  # Persistent JSON database (tracker, shown jobs, adaptive rules)
├── requirements.txt      # Python dependencies
└── .github/
    └── workflows/
        ├── daily_jobs.yml # Cloud runner (LinkedIn, JSearch, direct company ATS)
        └── local_jobs.yml # Self-hosted runner (Naukri & Indeed on local IP)
```

---

## 📖 Complete Documentation & Architecture

For full details on the dual-track routing, 4-layer isolation guardrails, triple-cloud LLM fallback, ATS Resume Booster, and web dashboard, see **[WORKFLOW.md](WORKFLOW.md)**.

---

## ⚡ Setup: Add Your Credentials to `.env`

Open [`ai-job-hunter/.env`](file:///d:/Agent/ai-job-hunter/.env) and configure:
1. `GEMINI_API_KEY`: Google AI Studio Key.
2. `TELEGRAM_BOT_TOKEN`: Token for primary Engineering Hunter Bot.
3. `TELEGRAM_ANNOTATION_BOT_TOKEN`: Token for Annotation Hunter Bot (`@Annotation_hunter_25_bot`).
4. `TELEGRAM_CHAT_ID`: Your Telegram chat ID.

---

## 🚀 Running the System

### 1. Launch Both Telegram Bots Locally
Double-click [`START_BOT.bat`](START_BOT.bat) or run:
```powershell
.\.venv\Scripts\python.exe bot.py
```

### 2. Run Manual Scrape & Evaluation
```powershell
# Hunt Engineering roles only
.\.venv\Scripts\python.exe hunter.py --track=engineering

# Hunt Data Annotation / RLHF roles only
.\.venv\Scripts\python.exe hunter.py --track=annotation

# Hunt Both tracks with dual-bot dispatch
.\.venv\Scripts\python.exe hunter.py --track=all
```

### 3. Launch Web Dashboard & ATS Resume Builder
```powershell
.\.venv\Scripts\python.exe dashboard_server.py
```
Open `http://localhost:5050` in your browser.
