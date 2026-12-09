# Current persistence workflow

Use [DATABASE_SETUP.md](DATABASE_SETUP.md) for the current deployment process.
Render, the PC worker and GitHub Actions share `DATABASE_URL`. Git is used for
source code only. The older JSON synchronization instructions below are retained
as historical context, not deployment steps for this revision.

---

# 🚀 AI Job Hunter: Architecture & Complete Workflow

An autonomous, multi-platform, dual-track AI talent agent built specifically for **Stephen Paul R** (1 YOE Computer Vision, Machine Learning, GeoAI Engineer & AI Data Training Specialist).

The system continuously scans the Indian tech ecosystem, eliminates stale listings, isolates engineering developer roles from data annotation/RLHF pipelines, evaluates candidate alignment with multi-LLM redundancy, optimizes resumes with an integrated ATS keyword booster, delivers real-time Telegram cards across dedicated dual bots, and synchronizes state with a cloud dashboard.

---

## 📑 Table of Contents
1. [System Architecture Diagram](#-system-architecture-diagram)
2. [Dual-Track Architecture & Strict Isolation](#-dual-track-architecture--strict-isolation)
3. [End-to-End Workflow Pipeline](#-end-to-end-workflow-pipeline)
4. [Component Breakdown](#-component-breakdown)
5. [Multi-Platform Scraping Engine](#-multi-platform-scraping-engine)
6. [AI Matching & Multi-Cloud Fallback](#-ai-matching--multi-cloud-fallback)
7. [Telegram Dual-Bot Alerting & Card Design](#-telegram-dual-bot-alerting--card-design)
8. [Cloud Analytics Dashboard & Live ATS Resume Builder](#-cloud-analytics-dashboard--live-ats-resume-builder)
9. [Configuration & Environment Variables](#-configuration--environment-variables)
10. [Local Development & Troubleshooting](#-local-development--troubleshooting)

---

## 🏛️ System Architecture Diagram

```mermaid
flowchart TD
    subgraph INGESTION ["1. Ingestion Engine (Residential & Cloud Scrapers)"]
        direction TB
        subgraph CLOUD ["☁️ GitHub Actions Cloud Runner"]
            C1["🌐 LinkedIn Guest API (<5h lookback)"]
            C2["🏢 Direct Company ATS APIs"]
            C3["🌐 Optional JSearch API"]
        end
        subgraph LOCAL ["🏠 Local Self-Hosted Runner (Residential IP)"]
            C4["🌐 Naukri Scraper (Playwright / Chromium)"]
            C5["🌐 Indeed Scraper (JobSpy)"]
        end
    end

    C1 & C2 & C3 & C4 & C5 --> D["🛡️ Track Classification & 4-Layer Isolation<br/>(utils.classify_job_track & is_unwanted_job)"]

    subgraph ROUTING ["2. Dual-Track Isolation Pipeline"]
        D -->|track == 'engineering'| ENG_POOL["⚙️ Engineering Candidate Pool<br/>(Computer Vision, ML, Deep Learning, GeoAI, RAG)"]
        D -->|track == 'annotation'| ANN_POOL["🏷️ Annotation Candidate Pool<br/>(Data Annotation, RLHF, AI Trainer, Model Eval)"]
    end

    subgraph AI_EVAL ["3. AI Matching & ATS Optimization"]
        ENG_POOL --> GEM_ENG["🧠 Gemini 3.8 Flash (Engineering Prompt)<br/>Strict >=90% Score & CV/ML Focus"]
        ANN_POOL --> GEM_ANN["🧠 Gemini 3.8 Flash (AI Training Prompt)<br/>Strict >=90% Score & Geospatial/RLHF Focus"]
        GEM_ENG -.->|Failover| GEM_LITE1["⚡ Gemini 3.1 Flash-Lite"]
        GEM_ANN -.->|Failover| GEM_LITE2["⚡ Gemini 3.1 Flash-Lite"]
        GEM_ENG --> ATS_BOOST["🤖 Built-in ATS Keyword & Bullet Booster"]
    end

    subgraph DISPATCH ["4. Dual-Bot Telegram Dispatch (Zero Cross-Contamination)"]
        GEM_ENG --> BOT_ENG["🤖 Stephen Job Hunt Bot<br/>(TELEGRAM_BOT_TOKEN)"]
        GEM_ANN --> BOT_ANN["🤖 Annotation Hunter Bot<br/>(TELEGRAM_ANNOTATION_BOT_TOKEN)"]
        ATS_BOOST --> BOT_ENG
        ATS_BOOST --> BOT_ANN
    end

    subgraph ACTIONS ["5. Interactive Actions & Cloud Sync"]
        BOT_ENG & BOT_ANN --> BTN_APPLY["⚡ 1-Tap Apply (Website / Email / Easy Apply)"]
        BOT_ENG & BOT_ANN --> BTN_RESUME["📄 Live Web ATS Resume Builder"]
        BOT_ENG & BOT_ANN --> BTN_REJECT["🚫 Reject & Record Adaptive Rule (/reject)"]
        BOT_ENG & BOT_ANN --> DASH["📊 Live Analytics Dashboard (dashboard_server.py)"]
    end

    subgraph PERSISTENCE ["6. Thread-Safe Atomic Persistence"]
        BTN_APPLY & BTN_REJECT & BOT_ENG & BOT_ANN --> ATOMIC["🔒 utils.atomic_write_json()<br/>applied_history.json"]
        ATOMIC --> GIT_SYNC["🔄 Git Pull Rebase & Push [skip ci]"]
    end
```

---

## 🎯 Dual-Track Architecture & Strict Isolation

The system separates jobs into two autonomous pipelines to ensure complete clarity and relevance:

### 1. Engineering Track (`track="engineering"`)
* **Target Roles:** Computer Vision Engineer, Machine Learning Engineer, Deep Learning Engineer, GeoAI Specialist, RAG/LLM Developer, AI Systems Engineer.
* **Core Keywords:** `computer vision`, `opencv`, `yolo`, `segmentation`, `pytorch`, `tensorflow`, `geoai`, `gis`, `remote sensing`, `gdal`, `rasterio`, `rag`, `llm`.
* **Destination:** **Stephen Job Hunt Telegram Bot** (`TELEGRAM_BOT_TOKEN`).
* **Evaluation Profile:** Highlights Stephen's 1 YOE production experience at Geosavvy, PyTorch/OpenCV pipeline optimization, GeoTIFF processing, and vector database retrieval.

### 2. Data Annotation & AI Training Track (`track="annotation"`)
* **Target Roles:** Data Annotator, AI Model Trainer, RLHF Specialist, Prompt Evaluator, Model Quality Analyst, LiDAR/Image/Video Labeling Specialist, Spatial Reasoning Evaluator.
* **Core Keywords:** `data annotat`, `annotation`, `image labeling`, `video labeling`, `ai trainer`, `rlhf`, `llm evaluator`, `model evaluation`, `spatial reasoning`, `gis annotator`.
* **Destination:** **Annotation Hunter Telegram Bot** (`TELEGRAM_ANNOTATION_BOT_TOKEN`, `@Annotation_hunter_25_bot`).
* **Evaluation Profile:** Highlights Stephen's hands-on expertise in Geospatial Reasoning, Remote Sensing digitization, Computer Vision dataset curation, RLHF/LLM evaluation, and Python automation.

### 🛡️ 4-Layer Isolation Guardrails
To prevent data annotation jobs from ever leaking into the Stephen Job Hunt bot (and vice-versa):
1. **Pre-Filter Domain Gate (`utils.py`):** `is_unwanted_job(..., track="engineering")` automatically drops any role matching Data Annotation or RLHF keywords before LLM scoring.
2. **LLM Hard Reject Rule (`hunter.py`):** The Engineering Gemini prompt includes a zero-tolerance instruction immediately disqualifying any annotation, labeling, or RLHF role.
3. **Strict Track Partitioning (`hunter.py`):** `engineering_jobs = [j for j in unseen_jobs if j.get("track") == "engineering"]` enforces strict equality rather than exclusion.
4. **Token & Card-Level Guardrails (`hunter.py`):** `send_telegram_alert()` refuses to fall back to `TELEGRAM_BOT_TOKEN` for annotation jobs. If `TELEGRAM_ANNOTATION_BOT_TOKEN` is missing, the annotation dispatch is safely skipped rather than routed to the wrong bot.

---

## 🔄 End-to-End Workflow Pipeline

### Step 1: Clean Architectural Division of Labor
To eliminate IP blocking, runner collisions, and duplicate alerts:
* **Cloud Runner (`daily_jobs.yml` on Ubuntu):**
  * Scrapes **LinkedIn**, optionally queries **JSearch**, and reads public
    **Greenhouse**, **Lever**, and **Ashby** company job-board APIs
    (`ENABLE_LOCAL_SCRAPERS="false"`).
  * Direct ATS jobs are restricted to targeted titles, India/global locations,
    and a verified freshness window before entering the shared filters.
  * Automatically supplements the annotation track with remote AI data firms (*TELUS Digital*, *Welocalize*, *Alignerr*, *Scale AI*, *Outlier*).
* **Local Self-Hosted Runner (`START_BOT.bat` / `local_jobs.yml` on Windows):**
  * Scrapes **Naukri** (Playwright + Chromium) and **Indeed** (python-jobspy) using your local residential IP.
  * Employs category-level pagination limits (`max_per_category`) to ensure balanced scraping without starving later categories.
* **Unified Sync via Git:** Both runners pull and push [`applied_history.json`](file:///d:/Agent/ai-job-hunter/applied_history.json) to `origin/main` using UTF-8 safe subprocess handling.

### Step 2: Pre-Filtering & Anti-Spam Gate
* Evaluated by `is_unwanted_job()` in `utils.py`:
  * Drops Senior, Lead, Staff, Principal, and 3+ YOE listings.
  * Drops PhD/Doctorate requirements and academic teaching faculty positions.
  * Drops unrelated tech (SEO, Django, IoT, Flutter, Web designer, QA, SAP, DevOps).
  * Strips invalid recruiter emails (disability, accommodation, support, helpdesk, legal, compliance, billing).

### Step 3: Persistent 4-Layer De-Duplication
* Normalized unique key generation via `make_job_key(title, company, link)`.
* Checks `shown_jobs` and `job_tracker` in `applied_history.json`:
  * Matched by platform numeric Job IDs, canonical URLs, exact title/company keys, and fuzzy normalized pairs.
  * Never delivers duplicate cards, saving candidate time and API quota.

### Step 4: AI Matching & Multi-Cloud Redundancy (Strict 90%+ Gate)
* Models to try in priority order:
  1. `gemini-3.8-flash` (Primary, ultra-fast generation)
  2. `gemini-3.1-flash-lite` (High availability fallback)
  3. `gemini-3.6-flash` (Secondary backup)
  4. NVIDIA NIM Cloud (`meta/llama-3.2-11b-vision-instruct` tertiary failover)
* Computes realistic match percentages (90% to 100% only; anything below 90% is discarded).

### Step 5: Built-in ATS Keyword & Resume Booster
* Compares candidate resume against the opening's explicit requirements.
* Identifies 2–4 missing high-impact technical keywords (e.g. `TensorRT`, `ONNX`, `YOLOv8`, `PyTorch`, `CUDA`, `Docker`).
* Formulates a copy-ready, bullet-pointed impact statement for immediate insertion into candidate resume.

### Step 6: Automated Recruiter Outreach
* Detects verified recruiter emails and validates local-part address against spam blocks.
* Auto-dispatches tailored applications with [`Stephen_Paul_R_Resume.pdf`](file:///d:/Agent/ai-job-hunter/Stephen_Paul_R_Resume.pdf) attached via `smtp.gmail.com:587`.
* Suppresses repeat emails if previously contacted.

### Step 7: Dual-Bot Telegram Delivery & Action Buttons
* Renders cleanly formatted HTML job cards with inline keyboards:
  * `[ ⚡ Apply / Easy Apply / Recruiter Email ]`
  * `[ 📄 ATS Resume Builder ]` (links directly to live web resume modifier)
  * `[ 👤 Find Recruiter on LinkedIn ]`
  * `[ 🚫 Reject Job ]` (records adaptive rejection rule)

### Step 8: Thread-Safe Atomic Persistence
* Writes updates using `atomic_write_json()` in `utils.py`: writes to `.tmp` file and atomically replaces destination under a `threading.Lock()`.
* Automatically commits and pushes `applied_history.json` to GitHub with `[skip ci]`.

---

## 📂 Component Breakdown

| File | Purpose |
| :--- | :--- |
| [`hunter.py`](file:///d:/Agent/ai-job-hunter/hunter.py) | Main orchestration engine: scrapers, prompt construction, LLM failover, ATS booster, Telegram alert generation, and git synchronization. |
| [`utils.py`](file:///d:/Agent/ai-job-hunter/utils.py) | Centralized shared helper library: `classify_job_track()`, `is_unwanted_job()`, `extract_valid_recruiter_email()`, `detect_apply_type()`, and `atomic_write_json()`. |
| [`local_scraper.py`](file:///d:/Agent/ai-job-hunter/local_scraper.py) | Residential IP scraping engine for Naukri (Playwright Chromium) and Indeed (JobSpy) with track-specific URL routing. |
| [`bot.py`](file:///d:/Agent/ai-job-hunter/bot.py) | Multi-threaded long-polling listener running both Engineering and Annotation Telegram bots concurrently. |
| [`dashboard_server.py`](file:///d:/Agent/ai-job-hunter/dashboard_server.py) | FastAPI/Flask web analytics dashboard, live ATS resume builder backend, AmbitionBox company ratings, and rejection API. |
| [`START_BOT.bat`](file:///d:/Agent/ai-job-hunter/START_BOT.bat) | One-click Windows batch launcher running dual bot listeners inside virtualenv. |
| [`email_sender.py`](file:///d:/Agent/ai-job-hunter/email_sender.py) | Gmail SMTP client: dynamic recruiter pitch generation and PDF resume attachment. |
| [`resume_data.py`](file:///d:/Agent/ai-job-hunter/resume_data.py) | Canonical text representation of Stephen's resume, technical skills, project highlights, and portfolio links. |
| [`applied_history.json`](file:///d:/Agent/ai-job-hunter/applied_history.json) | Persistent JSON database storing contacted recruiters (`applied_emails`), shown cards (`shown_jobs`), tracker states, and adaptive feedback rules. |
| [`.github/workflows/daily_jobs.yml`](file:///d:/Agent/ai-job-hunter/.github/workflows/daily_jobs.yml) | Cloud CI/CD workflow running 24/7 on `ubuntu-latest` with track dropdown inputs (`workflow_dispatch`). |
| [`.github/workflows/local_jobs.yml`](file:///d:/Agent/ai-job-hunter/.github/workflows/local_jobs.yml) | Self-hosted runner workflow running scheduled hourly checks on Windows PC. |

---

## 🤖 Telegram Dual-Bot Commands & Interactive Cards

### Dual-Bot Command Reference

| Command | Engineering Bot (`TELEGRAM_BOT_TOKEN`) | Annotation Bot (`TELEGRAM_ANNOTATION_BOT_TOKEN`) |
| :--- | :--- | :--- |
| `hunt` or `/hunt` | Scrapes & scores fresh **Computer Vision / ML / GeoAI** roles | Scrapes & scores fresh **Data Annotation / RLHF / AI Trainer** roles |
| `/reject <reason>` | Records rejection rule scoped to **Engineering** track | Records rejection rule scoped to **Annotation** track |
| Swipe-reply to Card | Dislikes opening and extracts company/title rule | Dislikes opening and extracts company/title rule |
| `/start` or `/help` | Explains engineering commands & links live dashboard | Explains annotation commands & links live dashboard |

### Card Format Example (Engineering Track)

```html
🎯 94% MATCH • Junior Computer Vision Engineer
🏢 InovarTech • 📍 Hyderabad (Hybrid)
📌 Platform: LinkedIn
⚡ Application: Easy Apply
⏰ Posted: 45 minutes ago

💡 Why You Fit:
• 1 YOE production experience deploying OpenCV & PyTorch segmentation pipelines on GeoTIFF imagery.
• Direct experience serving FastAPI inference endpoints with Docker containerization.

🤖 ATS Resume Booster:
• Missing ATS Keywords: ONNX, TensorRT, Docker, CUDA
• Ready-to-Paste Bullet (Tap to copy):
• Accelerated deep-learning segmentation models by converting weights to ONNX & TensorRT, achieving 2.4x faster CUDA inference in containerized Docker environments.

📧 Recruiter Email: hr@inovartech.com

✉️ Instant Recruiter Note (Tap to copy):
Hi InovarTech Team! I'm Stephen Paul R, GeoAI/ML Engineer at Geosavvy (1 YOE) building CV & RAG systems. I'd love to connect regarding your Junior Computer Vision Engineer opening! Projects: http://portfolio-stephen-d0cbd.web.app/

👤 Find & Message Recruiter on LinkedIn
🔗 Apply Directly on LinkedIn
```

---

## 📊 Cloud Analytics Dashboard & Live ATS Resume Builder

The web dashboard ([`dashboard_server.py`](file:///d:/Agent/ai-job-hunter/dashboard_server.py)) provides a 24/7 management portal:

1. **Multi-Track Filter Tabs:** Switch between `[All Jobs]`, `[Engineering Roles]`, and `[Data Annotation / RLHF]`.
2. **AmbitionBox Intelligence:** Displays authentic company ratings, salary ranges, and employee reviews.
3. **Interactive ATS Resume Builder:**
   - Tap `[ 📄 ATS Resume Builder ]` on any Telegram card to load the role into the web builder.
   - Highlights required keywords and suggests paragraph replacements using Gemini.
   - Allows live text editing, keyword density verification, and PDF export.
4. **Adaptive Feedback Management:** View, edit, or remove learned negative rules created via Telegram `/reject` commands.

---

## 🔒 Configuration & Environment Variables

| Variable | Required | Description |
| :--- | :---: | :--- |
| `GEMINI_API_KEY` | **Yes** | Google AI Studio key for `gemini-3.8-flash` and `gemini-3.1-flash-lite`. |
| `TELEGRAM_BOT_TOKEN` | **Yes** | Telegram Bot Token for primary Engineering Hunter. |
| `TELEGRAM_CHAT_ID` | **Yes** | Target recipient chat ID. |
| `TELEGRAM_ANNOTATION_BOT_TOKEN` | **Yes** | Telegram Bot Token for Annotation Hunter (`@Annotation_hunter_25_bot`). |
| `TELEGRAM_ANNOTATION_CHAT_ID` | Optional | Target chat ID for annotation alerts (defaults to `TELEGRAM_CHAT_ID`). |
| `GEMINI_MODEL` | Optional | Primary Gemini model (defaults to `gemini-3.8-flash`). |
| `HUNT_TRACK` | Optional | Scraper track filter: `all`, `engineering`, or `annotation` (default: `all`). |
| `SENDER_EMAIL` | Optional | Gmail address used for automated recruiter outreach. |
| `GMAIL_APP_PASSWORD` | Optional | 16-character Google App Password for SMTP access. |
| `NVIDIA_API_KEY` | Optional | NVIDIA NIM API key for multi-cloud LLM failover. |
| `RAPIDAPI_KEY` | Optional | RapidAPI key for JSearch aggregator. |
| `LOOKBACK_SECONDS` | Optional | Lookback window for fresh postings (default: `14400` = past 4 hours). |
| `SCAN_INTERVAL_MINUTES` | Optional | Local batch interval (default: `15`). The laptop must remain awake. |
| `NAUKRI_JOB_AGE_DAYS` | Optional | Naukri server-side freshness filter (default: `1`, maximum: `3`). |
| `NAUKRI_SAME_DAY_ONLY` | Optional | Keep only minute/hour/today labels (default: `true`). |
| `NAUKRI_EXPERIENCE_YEARS` | Optional | Candidate-experience filter sent to Naukri (default: `1`, maximum: `2`). |
| `INDEED_HOURS_OLD` | Optional | Indeed freshness window in hours (default: `24`). |
| `ENABLE_ATS_SCRAPER` | Optional | Enable public Greenhouse/Lever/Ashby collection in cloud mode (default: `true`). |
| `ATS_LOOKBACK_HOURS` | Optional | Direct ATS freshness window (default: `72`, maximum: `336`). |
| `ATS_INCLUDE_UNDATED` | Optional | Include ATS jobs with no source date (default: `false`; normally keep disabled). |
| `ATS_MAX_RESULTS` | Optional | Maximum fresh ATS jobs passed to matching per scan (default: `60`). |

---

## 🛠️ Local Development & Manual Testing

### 1. Launch Dual Telegram Bots
Double-click [`START_BOT.bat`](file:///d:/Agent/ai-job-hunter/START_BOT.bat) or run:
```powershell
cd d:\Agent\ai-job-hunter
.\.venv\Scripts\python.exe bot.py
```

### 2. Run Isolated Manual Hunt
```powershell
# Hunt Engineering roles only
.\.venv\Scripts\python.exe hunter.py --track=engineering

# Hunt Data Annotation & RLHF roles only
.\.venv\Scripts\python.exe hunter.py --track=annotation

# Hunt Both tracks with dual-bot dispatch
.\.venv\Scripts\python.exe hunter.py --track=all
```

### 3. Launch Live Web Dashboard & Resume Builder
```powershell
cd d:\Agent\ai-job-hunter
.\.venv\Scripts\python.exe dashboard_server.py
```
Open browser to `http://localhost:5050` or your Render cloud deployment URL.

### 4. Trigger GitHub Actions Cloud Run
- Go to [GitHub Actions](https://github.com/stephenpaul2509c-ship-it/ai-job-hunter/actions) ➔ **Daily AI & CV Job Hunter (India)**.
- Click **Run workflow** ➔ Select track (`all`, `engineering`, or `annotation`) ➔ Click green button.
