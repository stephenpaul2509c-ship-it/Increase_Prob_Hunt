from run_tracking import observed
from job_identity import job_key, job_clone_key
from runtime_services import load_applied_history, save_applied_history, sync_applied_history_with_git, auto_commit_push_history
from job_identity import is_job_already_shown
import os
import sys
import time
import re
import json
import urllib.parse
import concurrent.futures
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from google import genai
from resume_data import FULL_RESUME_TEXT, CANDIDATE_NAME
from email_sender import send_application_email
from utils import (
    atomic_write_json,
    merge_history_dicts,
    extract_valid_recruiter_email,
    detect_apply_type,
    extract_job_id,
    clean_job_url,
    clean_job_text,
    clean_company_name,
    make_job_key,
    classify_job_track,
    is_unwanted_job,
    get_adaptive_feedback_rules,
    GENERIC_COMPANIES
)

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Load environment variables
load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_ANNOTATION_BOT_TOKEN = os.getenv("TELEGRAM_ANNOTATION_BOT_TOKEN")
TELEGRAM_ANNOTATION_CHAT_ID = os.getenv("TELEGRAM_ANNOTATION_CHAT_ID") or TELEGRAM_CHAT_ID
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY")
NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY")

# Lookback window for ultra-fresh jobs (18000s = past 5 hours; catches jobs posted within 1-4 hours)
LOOKBACK_SECONDS = os.getenv("LOOKBACK_SECONDS", "18000")

# Human-in-the-loop email gate (default: false)
AUTO_SEND_EMAILS = os.getenv("AUTO_SEND_EMAILS", "false").lower() in ("true", "1", "yes")
RENDER_API_BASE = os.getenv("RENDER_API_BASE", "https://ai-job-hunter-ohij.onrender.com")

# Persistent applied recruiter history
HISTORY_FILE = os.path.join(os.path.dirname(__file__), "applied_history.json")











# Search queries for fresh Indian tech roles (strictly targeting Junior / Associate / 0-2 yrs / 1 YOE)
SEARCH_QUERIES = [
    "Junior Computer Vision Engineer",
    "Associate Computer Vision Engineer",
    "Computer Vision Engineer 1 year experience",
    "Junior Machine Learning Engineer",
    "Associate Machine Learning Engineer",
    "Machine Learning Engineer 1 year experience",
    "Junior AI ML Engineer",
    "Associate AI Engineer",
    "GeoAI Engineer",
    "Geospatial Machine Learning Engineer",
    "Junior RAG LLM Engineer",
    "Junior Python AI Developer"
]

# Dedicated search queries for Data Annotation, AI Training & RLHF roles
ANNOTATION_SEARCH_QUERIES = [
    "Data Annotator Computer Vision",
    "Geospatial Data Annotator GIS",
    "AI Trainer RLHF Python",
    "Spatial Reasoning AI Evaluator",
    "Computer Vision Data Labeling Specialist",
    "Remote AI Data Specialist India"
]

def validate_env():
    """Verify that required environment variables are set."""
    missing = []
    if not GEMINI_API_KEY or "your_second_gemini_api_key_here" in GEMINI_API_KEY:
        missing.append("GEMINI_API_KEY")
    if not TELEGRAM_BOT_TOKEN or "your_second_telegram_bot_token_here" in TELEGRAM_BOT_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not TELEGRAM_CHAT_ID:
        missing.append("TELEGRAM_CHAT_ID")
    
    if missing:
        print(f"❌ Error: Missing configuration values in ai-job-hunter/.env: {', '.join(missing)}")
        print("👉 Please update your ai-job-hunter/.env file with your new credentials.")
        sys.exit(1)

    if TELEGRAM_ANNOTATION_BOT_TOKEN:
        print("🤖 [Dual-Bot Mode Active] Telegram Annotation Bot configured and ready.")


def fetch_job_details(job_id, headers):
    """Fetch full job description text, detect Easy Apply vs Company Website, and extract direct recruiter/HR emails if present."""
    if not job_id:
        return "", None, None
    try:
        url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
        resp = requests.get(url, headers=headers, timeout=6)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            desc_elem = soup.select_one(".show-more-less-html__markup") or soup.select_one(".description__text")
            desc_text = desc_elem.get_text(separator=" ", strip=True) if desc_elem else resp.text

            # Check Easy Apply indicators on LinkedIn
            is_easy_apply = bool(
                soup.select_one(".apply-button--easy-apply")
                or soup.select_one("[data-is-easy-apply='true']")
                or soup.select_one(".jobs-apply-button--easy-apply")
                or ("easy apply" in resp.text.lower() and "apply on company website" not in resp.text.lower())
            )

            recruiter_email = extract_valid_recruiter_email(desc_text)
            snippet = desc_text.replace('\n', ' ').strip()
            apply_type = "Easy Apply" if is_easy_apply else "Company Website"
            return snippet, recruiter_email, apply_type
    except Exception:
        pass
    return "", None, None

@observed
def fetch_internshala_jobs(max_per_category=6, track="all"):
    """Fetch fresh Indian tech & annotation openings directly from Internshala (0-2 YOE focused)."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"
    }
    categories = [
        "computer-vision",
        "artificial-intelligence-ai",
        "machine-learning"
    ]
    jobs = []
    seen = set()
    print("🔎 Scanning Internshala for fresh 0-2 YOE AI/CV/ML & Annotation jobs...")

    for cat in categories:
        url = f"https://internshala.com/jobs/{cat}-jobs/"
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                continue
            
            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select(".individual_internship")
            count = 0

            for card in cards:
                title_elem = card.select_one(".job-internship-name")
                company_elem = card.select_one(".company-name")
                location_elem = card.select_one(".locations")
                link_elem = card.select_one("a.job-title-href") or card.select_one("a")
                
                if not title_elem or not company_elem:
                    continue

                title = title_elem.get_text(strip=True)
                company = company_elem.get_text(strip=True)
                location = location_elem.get_text(strip=True) if location_elem else "India"
                raw_href = link_elem["href"] if link_elem and "href" in link_elem.attrs else ""
                direct_link = f"https://internshala.com{raw_href}" if raw_href.startswith("/") else raw_href

                key = f"{title.lower()}_{company.lower()}"
                if key in seen:
                    continue
                seen.add(key)

                desc_elem = card.select_one(".job_description") or card.select_one(".other_detail_item")
                desc = desc_elem.get_text(separator=" ", strip=True) if desc_elem else f"{title} opportunity at {company}"

                job_track = classify_job_track(title, company, desc)
                if track != "all" and job_track != track:
                    continue

                # Strict filter: skip senior roles, PhD, robotics, academic faculty, etc.
                bad_job, bad_reason = is_unwanted_job(title, company, desc, track=job_track)
                if bad_job:
                    continue

                # Extract recruiter email if present in description
                recruiter_email = extract_valid_recruiter_email(desc)
                if recruiter_email:
                    print(f"    ⭐ Recruiter Email Found (Internshala): {recruiter_email} for '{title}' at {company}")

                recruiter_link = f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(company + ' talent acquisition OR technical recruiter')}"

                jobs.append({
                    "title": title,
                    "company": company,
                    "location": location,
                    "source": "Internshala",
                    "apply_type": "Easy Apply",
                    "posted_time": "Date not verified",
                    "direct_link": direct_link,
                    "description_snippet": desc,
                    "recruiter_email": recruiter_email,
                    "recruiter_link": recruiter_link,
                    "track": job_track
                })
                count += 1
                if count >= max_per_category:
                    break

            print(f"  ✓ Internshala: Found {count} openings for '{cat}'")
            time.sleep(0.5)
        except Exception as e:
            print(f"  ⚠️ Error scraping Internshala '{cat}': {e}")

    return jobs

@observed
def fetch_jsearch_jobs(max_results=10, track="all"):
    """Fetch fresh openings across Indeed, Naukri & Glassdoor via JSearch API if RAPIDAPI_KEY is configured."""
    if not RAPIDAPI_KEY or "your_" in RAPIDAPI_KEY:
        return []

    print("🔎 Scanning Indeed & Naukri via JSearch aggregator...")
    url = "https://jsearch.p.rapidapi.com/search"
    headers = {
        "X-RapidAPI-Key": RAPIDAPI_KEY,
        "X-RapidAPI-Host": "jsearch.p.rapidapi.com"
    }
    
    if track == "engineering":
        queries = [
            "Junior Computer Vision Engineer India",
            "Junior Machine Learning Engineer India",
            "AI ML Engineer India"
        ]
    elif track == "annotation":
        queries = [
            "Data Annotator Computer Vision India",
            "AI Trainer RLHF India",
            "Geospatial Data Annotator India"
        ]
    else:
        queries = [
            "Junior Computer Vision Engineer India",
            "Junior Machine Learning Engineer India",
            "Data Annotator Computer Vision India",
            "AI Trainer RLHF India"
        ]
    
    jobs = []
    seen = set()

    for q in queries:
        params = {
            "query": q,
            "page": "1",
            "num_pages": "1",
            "date_posted": "all"
        }
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            if resp.status_code != 200:
                print(f"  ⚠️ JSearch '{q}' returned status {resp.status_code}")
                continue
            
            data = resp.json()
            raw_jobs = data.get("data", [])
            count = 0

            for j in raw_jobs:
                title = j.get("job_title", "").strip()
                company = j.get("employer_name", "").strip()
                direct_link = j.get("job_apply_link", "") or j.get("job_google_link", "")
                publisher = j.get("job_publisher", "Job Board").strip()

                if "naukri" in publisher.lower():
                    source_name = "Naukri"
                elif "indeed" in publisher.lower():
                    source_name = "Indeed"
                elif "glassdoor" in publisher.lower():
                    source_name = "Glassdoor"
                elif "linkedin" in publisher.lower():
                    source_name = "LinkedIn"
                else:
                    source_name = publisher

                if not title or not company or not direct_link:
                    continue

                key = f"{title.lower()}_{company.lower()}"
                if key in seen:
                    continue
                seen.add(key)

                city = j.get("job_city", "")
                state = j.get("job_state", "")
                country = j.get("job_country", "India")
                location = f"{city}, {state}".strip(", ") if city else country
                desc = j.get("job_description", "")

                job_track = classify_job_track(title, company, desc)
                if track != "all" and job_track != track:
                    continue

                # Strict filter: skip senior roles, PhD, robotics, academic faculty, etc.
                bad_job, bad_reason = is_unwanted_job(title, company, desc, track=job_track)
                if bad_job:
                    continue

                recruiter_email = extract_valid_recruiter_email(desc)
                recruiter_link = f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(company + ' talent acquisition OR technical recruiter')}"
                apply_type = detect_apply_type(url=direct_link, description=desc, source=source_name, raw_obj=j)

                jobs.append({
                    "title": title,
                    "company": company,
                    "location": location,
                    "source": source_name,
                    "apply_type": apply_type,
                    "posted_time": "Date not verified",
                    "direct_link": direct_link,
                    "description_snippet": desc,
                    "recruiter_email": recruiter_email,
                    "recruiter_link": recruiter_link,
                    "track": job_track
                })
                count += 1
                if count >= 4:
                    break

            print(f"  ✓ JSearch: Found {count} openings from '{q}'")
            time.sleep(1.0)
        except Exception as e:
            print(f"  ⚠️ Error calling JSearch for '{q}': {e}")

    return jobs

@observed
def fetch_foundit_jobs(max_per_query=3, track="all"):
    """Fetch fresh 0-2 YOE Indian tech openings directly from Foundit (Monster India)."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "*/*",
        "Referer": "https://www.foundit.in/"
    }
    if track == "engineering":
        queries = ["computer vision", "junior machine learning", "ai engineer"]
    elif track == "annotation":
        queries = ["data annotator", "ai trainer rlhf", "geospatial annotator"]
    else:
        queries = ["computer vision", "junior machine learning", "data annotator", "ai trainer"]
        
    jobs = []
    seen = set()
    print("🔎 Scanning Foundit (Monster India) for fresh 0-2 YOE tech & annotation roles...")

    for q in queries:
        encoded_q = urllib.parse.quote(q)
        url = f"https://www.foundit.in/middleware/jobsearch?sort=1&limit=8&query={encoded_q}&experienceRanges=0~2"
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                continue
            data = resp.json().get("jobSearchResponse", {}).get("data", [])
            count = 0
            for item in data:
                title = item.get("title", "").strip()
                company = item.get("companyName") or "Hiring Company"
                if not title:
                    continue

                key = f"{title.lower()}_{company.lower()}"
                if key in seen:
                    continue
                seen.add(key)

                loc = item.get("locations") or "India"
                if isinstance(loc, list):
                    loc_strs = [l.get("city", "") for l in loc if isinstance(l, dict)]
                    loc = ", ".join(loc_strs) if loc_strs else "India"

                url_path = item.get("seoJdUrl") or item.get("jdUrl") or ""
                direct_link = item.get("applyUrl") or (f"https://www.foundit.in{url_path}" if url_path else "https://www.foundit.in")
                posted_time = item.get("postedAt") or "Date not verified"
                skills = item.get("skills", "")

                job_track = classify_job_track(title, company, skills)
                if track != "all" and job_track != track:
                    continue

                # Strict filter: skip senior roles, PhD, robotics, academic faculty, etc.
                bad_job, bad_reason = is_unwanted_job(title, company, skills, track=job_track)
                if bad_job:
                    continue

                recruiter_link = f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(company + ' talent acquisition OR technical recruiter')}"
                apply_type = detect_apply_type(url=direct_link, description=skills, source="Foundit", raw_obj=item)

                jobs.append({
                    "title": title,
                    "company": company,
                    "location": loc,
                    "source": "Foundit",
                    "apply_type": apply_type,
                    "posted_time": posted_time,
                    "direct_link": direct_link,
                    "description_snippet": f"Skills: {skills[:400]}" if skills else f"{title} at {company}",
                    "recruiter_email": None,
                    "recruiter_link": recruiter_link,
                    "track": job_track
                })
                count += 1
                if count >= max_per_query:
                    break
            print(f"  ✓ Foundit: Found {count} openings for '{q}'")
            time.sleep(0.5)
        except Exception as e:
            print(f"  ⚠️ Error calling Foundit for '{q}': {e}")

    return jobs

@observed
def fetch_linkedin_jobs(max_per_query=5, track="all"):
    """Scrape LinkedIn with ultra-fresh lookback window (< 5 hours)."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"
    }
    jobs = []
    seen = set()
    print(f"🔎 Scanning LinkedIn for fresh tech & annotation roles (past {int(LOOKBACK_SECONDS)//3600} hours)...")

    if track == "engineering":
        target_queries = SEARCH_QUERIES
    elif track == "annotation":
        target_queries = ANNOTATION_SEARCH_QUERIES
    else:
        # Balanced query mix across engineering and annotation tracks
        target_queries = SEARCH_QUERIES[:6] + ANNOTATION_SEARCH_QUERIES[:4]

    for query in target_queries:
        encoded_query = urllib.parse.quote(query)
        url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={encoded_query}&location=India&f_TPR=r{LOOKBACK_SECONDS}"
        
        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code == 429:
                time.sleep(3)
                resp = requests.get(url, headers=headers, timeout=12)

            if resp.status_code != 200:
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            job_cards = soup.select("li")
            count = 0

            for card in job_cards:
                title_elem = card.select_one(".base-search-card__title")
                company_elem = card.select_one(".base-search-card__subtitle")
                location_elem = card.select_one(".job-search-card__location")
                link_elem = card.select_one(".base-card__full-link") or card.select_one("a")

                if not title_elem or not company_elem:
                    continue

                title = title_elem.get_text(strip=True)
                company = company_elem.get_text(strip=True)
                location = location_elem.get_text(strip=True) if location_elem else "India (Remote / Hybrid / On-site)"
                link = link_elem["href"].split("?")[0] if link_elem and "href" in link_elem.attrs else ""

                unique_key = f"{title.lower()}_{company.lower()}"
                if unique_key in seen:
                    continue
                seen.add(unique_key)

                # Extract relative post time
                time_elem = card.select_one("time")
                posted_time = time_elem.get_text(strip=True) if time_elem else "Date not verified"

                # Extract numeric job_id from URL
                job_id_match = re.search(r'-(\d+)(?:\?|$)', link) or re.search(r'/(\d+)(?:\?|$)', link)
                job_id = job_id_match.group(1) if job_id_match else None

                # Fetch full job description & extract recruiter email
                desc_snippet, recruiter_email, li_apply_type = fetch_job_details(job_id, headers)
                apply_type = li_apply_type or detect_apply_type(url=link, description=desc_snippet, source="LinkedIn")

                job_track = classify_job_track(title, company, desc_snippet)
                if track != "all" and job_track != track:
                    continue

                # Strict filter: skip senior roles, PhD, robotics, academic faculty, etc.
                bad_job, bad_reason = is_unwanted_job(title, company, desc_snippet, track=job_track)
                if bad_job:
                    continue

                if recruiter_email:
                    print(f"    ⭐ Recruiter Email Found: {recruiter_email} for '{title}' at {company}")

                recruiter_link = f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(company + ' talent acquisition OR technical recruiter')}"

                jobs.append({
                    "title": title,
                    "company": company,
                    "location": location,
                    "source": "LinkedIn",
                    "apply_type": apply_type,
                    "posted_time": posted_time,
                    "direct_link": link,
                    "description_snippet": desc_snippet,
                    "recruiter_email": recruiter_email,
                    "recruiter_link": recruiter_link,
                    "track": job_track
                })
                count += 1
                if count >= max_per_query:
                    break

            time.sleep(0.5)
        except Exception as e:
            print(f"  ⚠️ Error fetching LinkedIn for '{query}': {e}")

    return jobs

def fetch_india_jobs(max_per_query=5, track="all"):
    """Fetch fresh job postings from India across target platforms concurrently."""
    all_jobs = []
    seen = set()

    local_only = (
        os.getenv("LOCAL_ONLY_SCRAPERS", "false").lower() in ("true", "1", "yes")
        or os.getenv("SCRAPE_MODE", "").lower() in ("local_only", "naukri_indeed_only", "self_hosted")
    )

    if local_only:
        print("🏠 [LOCAL / SELF-HOSTED MODE] Scraping EXCLUSIVELY Naukri & Indeed (residential IP)...")
        print("   (Cloud GitHub Actions handles LinkedIn, optional JSearch & direct company ATS boards)")
        try:
            from local_scraper import fetch_all_local_jobs
            local_jobs = fetch_all_local_jobs(track=track)
            for lj in local_jobs:
                j_track = lj.get("track") or classify_job_track(lj.get("title", ""), lj.get("company", ""), lj.get("description_snippet", ""))
                lj["track"] = j_track
                if track != "all" and j_track != track:
                    continue

                bad_job, bad_reason = is_unwanted_job(lj.get("title", ""), lj.get("company", ""), lj.get("description_snippet", ""), track=j_track)
                if bad_job:
                    continue
                unique_key = job_key(lj["title"], lj["company"], lj.get("direct_link", ""))
                if unique_key not in seen:
                    seen.add(unique_key)
                    all_jobs.append(lj)
        except Exception as e:
            print(f"  ❌ Error running local scrapers (Naukri/Indeed): {e}")

        counts_by_source = {}
        for j in all_jobs:
            s = j.get("source", "Other")
            counts_by_source[s] = counts_by_source.get(s, 0) + 1
        summary_str = ", ".join([f"{k}: {v}" for k, v in counts_by_source.items()])
        print(f"📊 Total unique fresh jobs found (Local Mode): {len(all_jobs)} ({summary_str})")
        return all_jobs

    ats_only = (
        os.getenv("ATS_ONLY_SCRAPERS", "false").lower() in ("true", "1", "yes")
        or os.getenv("SCRAPE_MODE", "").lower() == "ats_only"
    )
    if ats_only:
        print("⚡ [FAST ATS MODE] Scanning ONLY direct company ATS boards (Greenhouse / Lever / Ashby)...")
        try:
            from ats_scraper import fetch_ats_jobs
            for aj in fetch_ats_jobs(track=track):
                j_track = aj.get("track") or classify_job_track(aj.get("title", ""), aj.get("company", ""), aj.get("description_snippet", ""))
                aj["track"] = j_track
                if track != "all" and j_track != track:
                    continue
                bad_job, _ = is_unwanted_job(aj.get("title", ""), aj.get("company", ""), aj.get("description_snippet", ""), track=j_track)
                if bad_job:
                    continue
                unique_key = job_key(aj["title"], aj["company"], aj.get("direct_link", ""))
                if unique_key not in seen:
                    seen.add(unique_key)
                    all_jobs.append(aj)
        except Exception as e:
            print(f"  ❌ Error running fast ATS scraper: {e}")
        print(f"📊 Total unique fresh jobs found (Fast ATS Mode): {len(all_jobs)}")
        return all_jobs

    # Public ATS APIs are cloud-safe and do not require browser automation.
    print("🚀 Running concurrent scrapers across LinkedIn, JSearch, and direct company ATS boards...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        f_li = executor.submit(fetch_linkedin_jobs, max_per_query, track)
        f_jsearch = executor.submit(fetch_jsearch_jobs, 10, track)
        if os.getenv("ENABLE_ATS_SCRAPER", "true").lower() in ("true", "1", "yes"):
            from ats_scraper import fetch_ats_jobs
            f_ats = executor.submit(fetch_ats_jobs, track)
        else:
            f_ats = None

        tasks = [
            ("LinkedIn", f_li),
            ("JSearch", f_jsearch),
            ("Company ATS", f_ats)
        ]
        for src_name, fut in tasks:
            if fut is None:
                continue
            try:
                batch = fut.result()
                for j in (batch or []):
                    unique_key = job_key(j["title"], j["company"], j.get("direct_link", ""))
                    if unique_key not in seen:
                        seen.add(unique_key)
                        all_jobs.append(j)
            except Exception as e:
                print(f"  ⚠️ {src_name} fetch error: {e}")

    # Fetch Naukri & Indeed directly via local scrapers if active
    try:
        if os.getenv("ENABLE_LOCAL_SCRAPERS", "true").lower() in ("true", "1", "yes"):
            from local_scraper import fetch_all_local_jobs
            local_jobs = fetch_all_local_jobs(track=track)
            for lj in local_jobs:
                j_track = lj.get("track") or classify_job_track(lj.get("title", ""), lj.get("company", ""), lj.get("description_snippet", ""))
                lj["track"] = j_track
                if track != "all" and j_track != track:
                    continue

                bad_job, bad_reason = is_unwanted_job(lj.get("title", ""), lj.get("company", ""), lj.get("description_snippet", ""), track=j_track)
                if bad_job:
                    continue
                unique_key = job_key(lj["title"], lj["company"], lj.get("direct_link", ""))
                if unique_key not in seen:
                    seen.add(unique_key)
                    all_jobs.append(lj)
    except Exception as e:
        print(f"  ℹ️ Local scrapers skipped / not active: {e}")

    # Ensure every single job has a valid apply_type and track
    for j in all_jobs:
        if not j.get("apply_type"):
            j["apply_type"] = detect_apply_type(url=j.get("direct_link", ""), description=j.get("description_snippet", ""), source=j.get("source", ""))
        if not j.get("track"):
            j["track"] = classify_job_track(j.get("title", ""), j.get("company", ""), j.get("description_snippet", ""))

    counts_by_source = {}
    for j in all_jobs:
        s = j.get("source", "Other")
        counts_by_source[s] = counts_by_source.get(s, 0) + 1
    summary_str = ", ".join([f"{k}: {v}" for k, v in counts_by_source.items()])
    print(f"📊 Total unique fresh jobs found: {len(all_jobs)} ({summary_str})")

    return all_jobs

def _model_candidates(primary, env_name, defaults):
    configured = [m.strip() for m in os.getenv(env_name, '').split(',') if m.strip()]
    return list(dict.fromkeys([primary, *configured, *defaults]))


def _safe_model_error(exc):
    message = re.sub(r'(?i)(key=)[^&\s]+', r'\1[redacted]', str(exc))
    return f"{type(exc).__name__}: {message[:500]}"


def generate_with_nvidia(prompt, model=None):
    """Generate through an available, configurable NVIDIA NIM model."""
    if not NVIDIA_API_KEY:
        raise ValueError("NVIDIA_API_KEY is not configured.")

    active_model = model or NVIDIA_MODEL
    print(f"⚡ Trying NVIDIA NIM fallback ({active_model})...")
    url = "https://integrate.api.nvidia.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {NVIDIA_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": active_model,
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.2,
        "max_tokens": 3800
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=90)
    if resp.status_code != 200:
        raise RuntimeError(f"NVIDIA NIM {active_model} error ({resp.status_code}): {resp.text[:500]}")
    
    data = resp.json()
    choices = data.get("choices", [])
    if choices and "message" in choices[0] and choices[0]["message"].get("content"):
        return choices[0]["message"]["content"]
    raise RuntimeError(f"NVIDIA NIM {active_model} returned no message content")


def generate_with_available_model(prompt):
    """Try configured Gemini and NVIDIA models, logging every failed attempt."""
    errors = []
    gemini_models = _model_candidates(
        GEMINI_MODEL,
        'GEMINI_MODELS',
        ['gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite'],
    )
    if GEMINI_API_KEY:
        client = genai.Client(api_key=GEMINI_API_KEY)
        for model in gemini_models:
            try:
                print(f"🧠 Trying Gemini matcher ({model})...")
                response = client.chats.create(model=model).send_message(prompt)
                if response and response.text:
                    return response.text
                raise RuntimeError('empty response')
            except Exception as exc:
                detail = _safe_model_error(exc)
                errors.append(f"Gemini {model}: {detail}")
                print(f"  ⚠ Gemini {model} failed: {detail}")

    nvidia_models = _model_candidates(
        NVIDIA_MODEL,
        'NVIDIA_MODELS',
        ['nvidia/nemotron-3-nano-omni-30b-a3b-reasoning', 'nvidia/nemotron-3.5-bolt-e4b'],
    )
    if NVIDIA_API_KEY:
        for model in nvidia_models:
            try:
                return generate_with_nvidia(prompt, model=model)
            except Exception as exc:
                detail = _safe_model_error(exc)
                errors.append(f"NVIDIA {model}: {detail}")
                print(f"  ⚠ NVIDIA {model} failed: {detail}")

    if not errors:
        raise RuntimeError('No Gemini or NVIDIA API credentials are configured')
    raise RuntimeError('All configured AI matchers failed. ' + ' | '.join(errors))

def match_jobs_with_gemini(jobs):
    from job_matching import match_jobs
    return match_jobs(jobs, FULL_RESUME_TEXT, generate_with_available_model, 'engineering')

def match_annotation_jobs_with_gemini(jobs):
    from job_matching import match_jobs
    return match_jobs(jobs, FULL_RESUME_TEXT, generate_with_available_model, 'annotation')

def clean_telegram_html(text):
    """Sanitize and clean up HTML tags and links for Telegram."""
    import re
    # Fix any markdown links accidentally inside href: href="[http...](http...)" -> href="http..."
    def fix_href(match):
        raw_url = match.group(1)
        url_match = re.search(r'https?://[^\s"\'\]\)]+', raw_url)
        if url_match:
            return f'href="{url_match.group(0)}"'
        return f'href="{raw_url}"'

    text = re.sub(r'href=["\'](.*?)["\']', fix_href, text)

    # Convert any leftover markdown bold **text** to <b>text</b>
    text = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', text)
    return text

def send_telegram_alert(raw_text, target_chat_id=None, jobs=None, bot_token=None, track="engineering"):
    """Send job alert to Telegram cleanly, sending header and individual job cards."""
    import re
    if track == "annotation":
        if not bot_token and not TELEGRAM_ANNOTATION_BOT_TOKEN:
            print("🛑 Guardrail: Refusing to dispatch Annotation alert to Stephen Job Hunt bot because TELEGRAM_ANNOTATION_BOT_TOKEN is not configured!")
            return
        active_token = bot_token or TELEGRAM_ANNOTATION_BOT_TOKEN
        recipient = target_chat_id or TELEGRAM_ANNOTATION_CHAT_ID or TELEGRAM_CHAT_ID
    else:
        active_token = bot_token or TELEGRAM_BOT_TOKEN
        recipient = target_chat_id or TELEGRAM_CHAT_ID
    print(f"📲 Dispatching Job Alert ({track} track) to Telegram ({recipient})...")
    url = f"https://api.telegram.org/bot{active_token}/sendMessage"

    # Build lookup map for guaranteed posted time & platform attribution
    jobs_lookup = {}
    if jobs:
        for j in jobs:
            _, bk, _ = make_job_key(j.get('title', ''), j.get('company', ''), j.get('direct_link', ''))
            jobs_lookup[bk] = j
            if j.get('direct_link'):
                jobs_lookup[j['direct_link']] = j

    cleaned_text = clean_telegram_html(raw_text)
    today_str = datetime.now().strftime("%A, %B %d, %Y")

    # Split into individual job cards if delimited, else split cleanly by separator
    cards = [c.strip() for c in re.split(r'===JOB===|(?=🎯\s*<b>)', cleaned_text) if c.strip()]

    # Filter out empty or header-only fragments
    job_cards = [c for c in cards if "MATCH" in c or "MANUAL REVIEW" in c]

    # If no job cards were parsed, treat cleaned_text as single card
    if not job_cards:
        job_cards = [cleaned_text]

    # 1. Process email applications with persistent de-duplication
    applied_history = load_applied_history()
    already_applied_db = applied_history.setdefault("applied_emails", {})
    shown_jobs = applied_history.setdefault("shown_jobs", {})
    skipped_duplicates = []
    processed_cards = []
    sent_applications = []
    prepared_clone_keys = set()

    for card in job_cards:
        manual_review = "MANUAL REVIEW" in card
        # Scored cards keep the strict gate (80%+ allowed for Early ATS alerts; auto-email remains 90%+). Manual cards never trigger email.
        is_early_ats = "EARLY ATS" in card
        score_m = re.search(r'(\d{1,3})%\s*(?:MATCH|EARLY ATS)', card)
        if score_m:
            match_score = int(score_m.group(1))
            min_allowed = 80 if is_early_ats else 90
            if not min_allowed <= match_score <= 100:
                print(f"  ⏭️ Skipping card: Match score {match_score}% is below {min_allowed}% threshold.")
                continue
        elif manual_review:
            match_score = None
        else:
            continue  # Unscored model output is not a valid match

        # Resolve matched_j FIRST before email and formatting logic
        matched_j = None
        card_urls = re.findall(r'href=["\'](https?://[^"\']+)["\']', card)
        for u in card_urls:
            import html
            u_clean = clean_job_url(html.unescape(u))
            u_id = extract_job_id(u)
            for raw_j in (jobs or []):
                raw_url = raw_j.get("direct_link", "")
                if clean_job_url(raw_url) == u_clean :
                    matched_j = raw_j
                    break
            if matched_j:
                break

        title_m = (re.search(r'(?:MATCH|EARLY ATS|MANUAL REVIEW)\s*[•—:]\s*<b>?([^<\n]+)', card)
                   or re.search(r'(?:MATCH|EARLY ATS|MANUAL REVIEW)\s*[•—:]\s*([^<\n]+)', card))
        comp_m = re.search(r'🏢\s*<b>([^<]+)</b>', card)
        t_str = title_m.group(1).strip() if title_m else ""
        c_str = comp_m.group(1).strip() if comp_m else ""

        if not matched_j:
            continue  # Never act on an unrecognized model-generated listing

        # Strict Card-Level Track Isolation: Never send annotation jobs to Engineering bot or vice-versa
        c_title = (matched_j.get("title") if matched_j else t_str) or ""
        c_comp = (matched_j.get("company") if matched_j else c_str) or ""
        c_desc = (matched_j.get("description_snippet") if matched_j else "") or ""
        c_track = classify_job_track(c_title, c_comp, c_desc)

        if track == "engineering" and c_track == "annotation":
            print(f"🛑 Guardrail: Dropped annotation card '{c_title}' from Engineering bot alert!")
            continue
        elif track == "annotation" and c_track == "engineering":
            print(f"🛑 Guardrail: Dropped engineering card '{c_title}' from Annotation bot alert!")
            continue

        # Extract role_name, company_name, d_url, and job_desc from matched_j first
        if matched_j:
            role_name = matched_j.get("title") or t_str or ("Data Annotation Specialist" if track == "annotation" else "AI / Machine Learning Engineer")
            company_name = matched_j.get("company") or c_str or "your organization"
            d_url = matched_j.get("direct_link") or (card_urls[0] if card_urls else "")
            job_desc = matched_j.get("description_snippet") or f"{role_name} at {company_name}"
            app_type = matched_j.get("apply_type")
        else:
            role_name = t_str or ("Data Annotation Specialist" if track == "annotation" else "AI / Machine Learning Engineer")
            company_name = c_str or "your organization"
            d_url = card_urls[0] if card_urls else ""
            job_desc = f"{role_name} at {company_name}"
            app_type = None

        # A board can publish the same opening under several recruiter names/IDs.
        # Suppress those clones both against history and within this outgoing batch.
        location = matched_j.get("location", "") if matched_j else ""
        is_duplicate, duplicate_reason = is_job_already_shown(
            role_name, company_name, d_url, shown_jobs, location
        )
        clone_key = job_clone_key(role_name, company_name, location)
        if is_duplicate or (clone_key and clone_key in prepared_clone_keys):
            reason = duplicate_reason or "Duplicate role/company/location in this batch"
            print(f"  ⏭️ Skipping duplicate card '{role_name}' at {company_name}: {reason}")
            continue
        if clone_key:
            prepared_clone_keys.add(clone_key)

        # Clean / normalize company name so we NEVER generate "Dear Hiring Team at Hiring Team"
        c_clean = clean_company_name(company_name)
        if not company_name or c_clean in GENERIC_COMPANIES:
            company_name_for_email = "your organization"
        else:
            company_name_for_email = company_name

        if not app_type:
            app_type = detect_apply_type(url=d_url, description=card, source=matched_j.get("source", "") if matched_j else "")

        updated_card = card

        # Inject Track Badge if not already present
        track_badge = "🏷️ <b>Track:</b> Data Annotation & AI Training" if track == "annotation" else "🏷️ <b>Track:</b> AI / ML Engineering"
        if "Track:" not in updated_card:
            if "MATCH" in updated_card:
                updated_card = re.sub(r'(🎯[^\n]*)', r'\1\n' + track_badge, updated_card, count=1)
            else:
                updated_card = track_badge + "\n" + updated_card

        if "⏰" not in updated_card:
            post_t = matched_j.get("posted_time", "Date not verified") if matched_j else "Date not verified"
            src_t = matched_j.get("source", "Job Board") if matched_j else "Job Board"
            extra = ""
            if "Platform:" not in updated_card and "Source:" not in updated_card:
                extra += f"\n📌 <b>Platform:</b> {src_t}"
            if "Application:" not in updated_card:
                extra += f"\n⚡ <b>Application:</b> {app_type} (In-app apply)" if app_type == "Easy Apply" else "\n🔗 <b>Application:</b> Redirects to Company Website"
            extra += f"\n⏰ <b>Posted:</b> {post_t}"

            if "🏢" in updated_card:
                updated_card = re.sub(r'(🏢\s*<b>[^<]+</b>[^\n]*)', r'\1' + extra, updated_card, count=1)
            else:
                updated_card = extra.strip() + "\n" + updated_card
        elif "Application:" not in updated_card:
            app_line = f"\n⚡ <b>Application:</b> {app_type} (In-app apply)" if app_type == "Easy Apply" else "\n🔗 <b>Application:</b> Redirects to Company Website"
            if "📌 <b>Platform:</b>" in updated_card:
                updated_card = re.sub(r'(📌\s*<b>Platform:</b>[^\n]*)', r'\1' + app_line, updated_card, count=1)
            elif "🏢" in updated_card:
                updated_card = re.sub(r'(🏢\s*<b>[^<]+</b>[^\n]*)', r'\1' + app_line, updated_card, count=1)
            else:
                updated_card = app_line.strip() + "\n" + updated_card

        target_email = extract_valid_recruiter_email(matched_j.get("recruiter_email", ""))
        if not target_email and matched_j:
            scraped_email = extract_valid_recruiter_email(matched_j.get("recruiter_email", ""))
            if scraped_email:
                target_email = scraped_email
                if "Recruiter Email:" not in updated_card:
                    updated_card += f"\n📧 <b>Recruiter Email:</b> <code>{scraped_email}</code>"

        card_cold_email = None
        custom_pitch = ""

        if target_email:
            # Extract pitch cleanly (avoiding the email code block)
            pitch_match = re.search(r'Recruiter Pitch[^\n]*\n<code>(.*?)</code>', card, re.DOTALL)
            if not pitch_match:
                code_blocks = re.findall(r'<code>(.*?)</code>', card, re.DOTALL)
                non_email_blocks = [cb for cb in code_blocks if "@" not in cb]
                custom_pitch = non_email_blocks[-1].strip() if non_email_blocks else "I am writing to express my interest in this role."
            else:
                custom_pitch = pitch_match.group(1).strip()

            # Recruiter De-Duplication Check: Never email the same recruiter twice
            from application_service import application_id
            existing_application = applied_history.get("applications", {}).get(application_id(job_key(role_name, company_name, d_url), target_email), {})
            if existing_application.get("status") in ("sent", "sending", "uncertain"):
                record = existing_application
                raw_date = record.get("applied_at", "")
                try:
                    dt = datetime.fromisoformat(raw_date)
                    date_str = dt.strftime("%d %b %Y")
                except Exception:
                    date_str = raw_date[:10] if raw_date else "previously"
                updated_card += f"\n\n⏭️ <b>Already Applied:</b> Recruiter <code>{target_email}</code> was previously contacted on {date_str}. Skipped re-sending email."
                skipped_duplicates.append(target_email)
                print(f"  ⏭️ Skipping duplicate email to {target_email} (already contacted on {date_str})")
            elif manual_review:
                updated_card += (
                    f"\n\n📧 <b>Verified Recruiter Email:</b> <code>{target_email}</code>\n"
                    "Tap <b>[📧 Approve & Send Cold Email]</b> below to review and confirm the email. "
                    "Nothing is sent automatically."
                )
                card_cold_email = target_email
                print(f"  ℹ Manual-review card: attaching confirmed-send button for {target_email}; automatic email remains disabled")
            elif match_score is None or not 90 <= match_score <= 100:
                updated_card += f"\n\nℹ️ <b>Manual Review (Match {match_score}% &lt; 90% Gate):</b> Auto-apply skipped. Recruiter email <code>{target_email}</code> provided for direct pitch."
                print(f"  ℹ️ Skipped auto-apply to {target_email} (Match: {match_score}% is below 90% threshold)")
            elif not AUTO_SEND_EMAILS:
                # Human-in-the-loop: Do not auto-send email blindly!
                updated_card += f"\n\n📧 <b>Direct Recruiter Email Found:</b> <code>{target_email}</code>\nTap <b>[📧 Approve & Send Cold Email]</b> below to review and dispatch cold pitch with 1 tap."
                card_cold_email = target_email
                print(f"  📧 Recruiter email found ({target_email}); AUTO_SEND_EMAILS=False -> attaching 1-tap approval button.")
            else:
                from application_service import send_once
                sent, reason = send_once(job_key(role_name, company_name, d_url), target_email, role_name, company_name_for_email, custom_pitch, send_application_email)
                if sent:
                    updated_card += f"\n\n📧 <b>Auto-Applied via Email (Match: {match_score}% ≥ 90%):</b> Resume PDF & Portfolio sent to <code>{target_email}</code>!"
                    already_applied_db[target_email] = {
                        "role": role_name,
                        "company": company_name_for_email,
                        "applied_at": datetime.now().isoformat(),
                        "pitch": custom_pitch,
                        "match_score": match_score,
                        "description": job_desc
                    }
                    save_applied_history(applied_history)
                    sent_applications.append({
                        "email": target_email,
                        "role": role_name,
                        "company": company_name_for_email,
                        "status": "Sent"
                    })
                else:
                    updated_card += f"\n\n⚠️ <b>Auto-Apply Note:</b> Could not dispatch email ({reason}). You can email <code>{target_email}</code> directly."
                    sent_applications.append({
                        "email": target_email,
                        "role": role_name,
                        "company": company_name_for_email,
                        "status": f"Failed ({reason})"
                    })

        processed_cards.append({
            "card_text": updated_card,
            "matched_j": matched_j,
            "role_name": role_name,
            "company_name": company_name,
            "d_url": d_url,
            "card_cold_email": card_cold_email,
            "custom_pitch": custom_pitch
        })

    if not processed_cards:
        print(f"ℹ️ Zero jobs in this batch ({track}) met the strict 90%+ match threshold. Zero noise dispatched.")
        today_str = datetime.now().strftime("%A, %B %d, %Y")
        no_qual_msg = (
            f"💼 <b>Stephen's Job Hunter Update ({'Data Annotation & RLHF' if track == 'annotation' else 'AI / ML Engineering'})</b>\n"
            f"<i>{today_str}</i>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Scanned fresh roles across India (configured lookback; posting dates may be unavailable).\n"
            f"🛡️ <b>Strict 90%+ Gate Active:</b> No roles met the exact 90%+ match threshold.\n"
            f"✨ <i>Zero noise dispatched! Next live scan scheduled automatically.</i>"
        )
        payload = {
            "chat_id": recipient,
            "text": no_qual_msg,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True}
        }
        try:
            requests.post(url, json=payload, timeout=15)
        except Exception:
            pass
        return 0

    # 2. Send Header Message with Outreach Summary and Portals
    if processed_cards:
        successful_apps = [a for a in sent_applications if a['status'] == 'Sent']
        if successful_apps:
            outreach_lines = "\n".join([f"• <code>{a['email']}</code> ({a['role']} at {a['company']})" for a in successful_apps])
            outreach_summary = (
                f"📊 <b>Today's Recruiter Outreach:</b>\n"
                f"✉️ <b>New Applications Sent: {len(successful_apps)}</b>\n"
                f"{outreach_lines}\n"
            )
        else:
            outreach_summary = (
                f"📊 <b>Today's Recruiter Outreach:</b>\n"
                f"✉️ <b>New Applications Sent: 0</b>\n"
                f"• <i>No new uncontacted direct HR emails in this batch.</i>\n"
            )

        dedup_info = f"🛡️ <b>Recruiter De-Duplication Active:</b> {len(already_applied_db)} contacted recruiters in history (no duplicates).\n"
        if skipped_duplicates:
            dedup_info += f"⏭️ <i>Skipped {len(skipped_duplicates)} previously contacted recruiter(s) in this run.</i>\n"

        if track == "annotation":
            header_msg = (
                f"💼 <b>Stephen's AI Data Annotation & RLHF Job Hunter</b>\n"
                f"<i>{today_str} • {len(processed_cards)} Reviewable Roles (review posting dates)</i>\n"
                f"🏷️ <b>Track:</b> Data Annotation & AI Training\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{outreach_summary}"
                f"{dedup_info}"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌐 <b>1-Click Direct Portals (RLHF & Annotation):</b>\n"
                f"• <a href='https://www.alignerr.com/'>Alignerr</a> • <a href='https://outlier.ai/'>Outlier</a> • <a href='https://scale.com/'>Scale AI</a>\n"
                f"• <a href='https://www.invisibletech.com/'>Invisible Technologies</a> • <a href='https://www.appen.com/'>Appen</a> • <a href='https://www.mercor.com/'>Mercor</a>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━"
            )
        else:
            header_msg = (
                f"💼 <b>Stephen's Multi-Platform Job Hunter</b>\n"
                f"<i>{today_str} • {len(processed_cards)} Reviewable Roles (review posting dates)</i>\n"
                f"🏷️ <b>Track:</b> AI / ML Engineering\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{outreach_summary}"
                f"{dedup_info}"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌐 <b>1-Click Direct Portals (0-2 YOE Fresh):</b>\n"
                f"• <a href='https://www.naukri.com/computer-vision-engineer-jobs-in-india?experience=1'>Naukri: CV & ML (1 YOE)</a>\n"
                f"• <a href='https://in.indeed.com/jobs?q=junior+machine+learning+engineer&l=India'>Indeed: Junior ML</a>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🏢 <b>Fast-Track Talent Networks:</b>\n"
                f"• <a href='https://india.randstadenterprise.talent-community.com/'>Randstad Community</a> • <a href='https://cutshort.io/'>Cutshort</a> • <a href='https://www.instahyre.com/'>Instahyre</a>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━"
            )
        
        payload = {
            "chat_id": recipient,
            "text": header_msg,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True}
        }
        try:
            requests.post(url, json=payload, timeout=15)
            time.sleep(0.5)
        except Exception as e:
            print(f"  ❌ Error sending header: {e}")

    # 3. Send each job as an individual card with quick action buttons
    delivered_count = 0
    for i, c_data in enumerate(processed_cards, 1):
        card = c_data["card_text"]
        matched_j = c_data["matched_j"]
        r_name = c_data["role_name"]
        c_name = c_data["company_name"]
        d_url = c_data["d_url"]
        card_cold_email = c_data["card_cold_email"]
        custom_pitch = c_data["custom_pitch"]

        # Construct 1-click Applied button URL & quick action buttons
        ident = job_key(r_name, c_name, d_url)
        quick_apply_endpoint = (
            f"{RENDER_API_BASE}/api/quick-applied?"
            f"id={urllib.parse.quote(ident)}&title={urllib.parse.quote(r_name)}&comp={urllib.parse.quote(c_name)}"
        )
        quick_reject_endpoint = (
            f"{RENDER_API_BASE}/reject?"
            f"id={urllib.parse.quote(ident)}&title={urllib.parse.quote(r_name)}&comp={urllib.parse.quote(c_name)}&track={urllib.parse.quote(track)}"
        )
        tailor_resume_endpoint = (
            f"{RENDER_API_BASE}/resume-builder.html?"
            f"jobId={urllib.parse.quote(ident)}"
        )

        button_row_1 = []
        if d_url:
            button_row_1.append({"text": "🌐 Open Job Post", "url": d_url})
        button_row_1.append({"text": "✅ Mark as Applied", "url": quick_apply_endpoint})

        button_row_2 = [
            {"text": "🚫 Reject Job", "url": quick_reject_endpoint},
            {"text": "🎯 Tailor Resume", "url": tailor_resume_endpoint}
        ]

        if card_cold_email:
            send_email_endpoint = (
                f"{RENDER_API_BASE}/api/send-email?"
                f"id={urllib.parse.quote(ident)}&email={urllib.parse.quote(card_cold_email)}&"
                f"title={urllib.parse.quote(r_name)}&comp={urllib.parse.quote(c_name)}&"
                f"pitch={urllib.parse.quote(custom_pitch[:500])}"
            )
            button_row_2.insert(0, {"text": "📧 Approve & Send Cold Email", "url": send_email_endpoint})

        inline_keyboard = [
            button_row_1,
            button_row_2,
            [{"text": "📊 Live Analytics Dashboard", "url": RENDER_API_BASE}]
        ]

        payload = {
            "chat_id": recipient,
            "text": card,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {
                "inline_keyboard": inline_keyboard
            }
        }

        delivered = False
        try:
            res = requests.post(url, json=payload, timeout=15)
            data = res.json()
            if data.get("ok"):
                print(f"  ✓ Card {i}/{len(processed_cards)} delivered")
                delivered = True
            else:
                plain_text = re.sub(r'<[^>]+>', '', card)
                payload["text"] = plain_text
                payload.pop("parse_mode", None)
                payload["reply_markup"] = {"inline_keyboard": inline_keyboard}
                fb_res = requests.post(url, json=payload, timeout=15)
                if fb_res.status_code == 200 and fb_res.json().get("ok"):
                    delivered = True
                print(f"  Card {i}/{len(processed_cards)} fallback: {'delivered' if delivered else 'rejected'}")
        except Exception as e:
            print(f"  ❌ Error sending card {i}: {e}")
        
        # Store under canonical_key with track info
        if delivered and r_name and c_name:
            jid = extract_job_id(d_url)
            curl = clean_job_url(d_url)
            _, base_key, canonical_key = make_job_key(r_name, c_name, d_url)
            app_type = matched_j.get("apply_type") if matched_j else detect_apply_type(url=d_url, description=card, source="")

            record_entry = {
                "title": r_name,
                "company": c_name,
                "link": d_url,
                "job_id": jid,
                "clean_url": curl,
                "shown_at": datetime.now().isoformat(),
                "description": matched_j.get("description_snippet", "") if matched_j else "",
                "source": matched_j.get("source", "") if matched_j else "",
                "apply_type": app_type,
                "track": track,
                "recruiter_email": matched_j.get("recruiter_email", ""),
                "location": matched_j.get("location", ""),
                "source_job_id": matched_j.get("source_job_id", ""),
                "source_published_at": matched_j.get("source_published_at", ""),
                "first_seen_at": matched_j.get("first_seen_at", ""),
                "ats": matched_j.get("ats", ""),
            }
            shown_jobs[canonical_key] = record_entry
            tracker = applied_history.setdefault("job_tracker", {})
            if canonical_key not in tracker:
                tracker[canonical_key] = {}
            tracker[canonical_key]["track"] = track

        if delivered:
            delivered_count += 1
            save_applied_history(applied_history)
        time.sleep(0.4) # Polite pacing to respect Telegram rate limits

    # Persist updated history of shown jobs & applied recruiters
    save_applied_history(applied_history)
    auto_commit_push_history()
    print(f"Delivered {delivered_count} of {len(processed_cards)} prepared cards")
    return delivered_count


@observed
def run_hunt(target_chat_id=None, track="all"):
    """Run full job hunt with dual-track routing, card de-duplication and dual-bot dispatch."""
    validate_env()
    recipient = target_chat_id or TELEGRAM_CHAT_ID

    # Auto-sync persistent history with origin/main so local & cloud stay 100% unified
    sync_applied_history_with_git()

    jobs = fetch_india_jobs(max_per_query=6, track=track)
    
    if not jobs:
        print(f"⚠️ No fresh jobs found for track '{track}' in this lookback window. Check search parameters.")
        return False

    # Job Card De-Duplication: Never show the same job card again
    applied_history = load_applied_history()
    shown_jobs = applied_history.get("shown_jobs", {})

    unseen_jobs = []
    skipped_count = 0
    unwanted_count = 0
    batch_clone_keys = set()
    for j in jobs:
        j_track = j.get("track") or classify_job_track(j['title'], j['company'], j.get('description_snippet', ''))
        j["track"] = j_track
        bad_job, bad_reason = is_unwanted_job(j['title'], j['company'], j.get('description_snippet', ''), track=j_track)
        if bad_job:
            unwanted_count += 1
            continue

        location = j.get('location', '')
        is_already, reason = is_job_already_shown(
            j['title'], j['company'], j.get('direct_link', ''), shown_jobs, location
        )
        if is_already:
            skipped_count += 1
            continue
        clone_key = job_clone_key(j['title'], j['company'], location)
        if clone_key and clone_key in batch_clone_keys:
            skipped_count += 1
            continue
        if clone_key:
            batch_clone_keys.add(clone_key)
        unseen_jobs.append(j)

    if unwanted_count:
        print(f"🛡️ Strict Filter: Dropped {unwanted_count} roles matching negative rules before LLM scoring.")
    print(f"🛡️ Job Card De-Duplication: Filtered out {skipped_count} jobs already shown. {len(unseen_jobs)} brand new unseen jobs ready for matching.")

    if not unseen_jobs:
        print(f"ℹ️ All scraped openings ({track}) were already shown in previous batches today. Zero duplicate cards sent.")
        today_str = datetime.now().strftime("%A, %B %d, %Y")
        no_dup_msg = (
            f"💼 <b>Stephen's Job Hunter Update</b>\n"
            f"<i>{today_str}</i>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Scanned {len(jobs)} active tech openings ({track} track) across India (configured lookback; posting dates may be unavailable).\n"
            f"All currently available roles were already shown in previous alerts.\n"
            f"✨ <i>Zero duplicate cards dispatched! Next live scan scheduled automatically.</i>"
        )
        if track == "annotation":
            if not TELEGRAM_ANNOTATION_BOT_TOKEN:
                return True
            active_token = TELEGRAM_ANNOTATION_BOT_TOKEN
            target_chat = target_chat_id or TELEGRAM_ANNOTATION_CHAT_ID or TELEGRAM_CHAT_ID
        else:
            active_token = TELEGRAM_BOT_TOKEN
            target_chat = target_chat_id or TELEGRAM_CHAT_ID
        url = f"https://api.telegram.org/bot{active_token}/sendMessage"
        try:
            requests.post(url, json={"chat_id": target_chat, "text": no_dup_msg, "parse_mode": "HTML"}, timeout=15)
        except Exception:
            pass
        return True

    # Split unseen_jobs into engineering and annotation tracks (Strict Track Isolation)
    engineering_jobs = [j for j in unseen_jobs if j.get("track") == "engineering"]
    annotation_jobs = [j for j in unseen_jobs if j.get("track") == "annotation"]

    success = False

    # 1. Dispatch Engineering Jobs (Strictly to Stephen Job Hunt bot)
    if (track in ("all", "engineering")) and engineering_jobs:
        print(f"⚙️ Processing {len(engineering_jobs)} Engineering jobs...")
        try:
            curated_digest = match_jobs_with_gemini(engineering_jobs)
            delivered_count = send_telegram_alert(curated_digest, target_chat_id=recipient, jobs=engineering_jobs, bot_token=TELEGRAM_BOT_TOKEN, track="engineering")
            success = bool(delivered_count) or success
        except Exception as e:
            print(f"❌ Error during engineering job matching/dispatch: {e}")

    # 2. Dispatch Annotation Jobs (Strictly to Annotation Bot - NEVER to Stephen Job Hunt bot)
    if (track in ("all", "annotation")) and annotation_jobs:
        print(f"🏷️ Processing {len(annotation_jobs)} Data Annotation / RLHF jobs...")
        if not TELEGRAM_ANNOTATION_BOT_TOKEN:
            print("⚠️ TELEGRAM_ANNOTATION_BOT_TOKEN is not configured. SKIPPING annotation dispatch to ensure zero annotation cards reach the Stephen Job Hunt bot!")
        else:
            annot_token = TELEGRAM_ANNOTATION_BOT_TOKEN
            annot_chat = TELEGRAM_ANNOTATION_CHAT_ID or TELEGRAM_CHAT_ID
            try:
                annotation_digest = match_annotation_jobs_with_gemini(annotation_jobs)
                delivered_count = send_telegram_alert(annotation_digest, target_chat_id=annot_chat, jobs=annotation_jobs, bot_token=annot_token, track="annotation")
                success = bool(delivered_count) or success
            except Exception as e:
                print(f"❌ Error during annotation job matching/dispatch: {e}")

    return success

def main():
    track = os.getenv("HUNT_TRACK") or "all"
    for arg in sys.argv[1:]:
        if arg.startswith("--track="):
            track = arg.split("=", 1)[1].strip()
        elif arg.lower() in ("all", "engineering", "annotation"):
            track = arg.lower().strip()
    return 0 if run_hunt(track=track) else 1

if __name__ == "__main__":
    raise SystemExit(main())


