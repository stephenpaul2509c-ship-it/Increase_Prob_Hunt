"""
local_scraper.py
Local scraping engine for Naukri and Indeed using residential IP and Chrome.
Runs on Windows PC (local runner) to cleanly bypass Cloudflare and Akamai anti-bot barriers.
"""

import os
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from utils import (
    extract_valid_recruiter_email,
    is_unwanted_job,
    detect_apply_type,
    classify_job_track
)

ANNOTATION_SEARCH_QUERIES = [
    "Data Annotator Computer Vision",
    "Geospatial Data Annotator GIS",
    "AI Trainer RLHF Python",
    "Spatial Reasoning AI Evaluator",
    "Computer Vision Data Labeling Specialist",
    "Remote AI Data Specialist India"
]

def extract_emails_from_text(text):
    """Extract candidate recruiter/HR emails using centralized validator."""
    return extract_valid_recruiter_email(text)


def _positive_int_env(name, default, minimum=1, maximum=120000):
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


def naukri_search_urls(track="all"):
    """Build last-24-hour Naukri searches ordered by newest posting first."""
    age_days = _positive_int_env("NAUKRI_JOB_AGE_DAYS", 1, 1, 3)
    experience = _positive_int_env("NAUKRI_EXPERIENCE_YEARS", 1, 0, 2)
    engineering = [
        ("AI Engineer", "artificial-intelligence-engineer-jobs-in-india"),
        ("Machine Learning Engineer", "machine-learning-engineer-jobs-in-india"),
        ("Computer Vision Engineer", "computer-vision-engineer-jobs-in-india"),
        ("Generative AI Engineer", "generative-ai-engineer-jobs-in-india"),
        ("GeoAI / Geospatial AI", "geoai-jobs-in-india"),
        ("Python AI Automation", "python-automation-engineer-jobs-in-india"),
    ]
    annotation = [
        ("Data Annotator", "data-annotator-jobs-in-india"),
        ("AI Trainer", "ai-trainer-jobs-in-india"),
        ("RLHF Evaluator", "rlhf-jobs-in-india"),
        ("Image Annotation", "image-annotation-jobs-in-india"),
        ("GIS Annotator", "gis-annotation-jobs-in-india"),
    ]
    selected = engineering if track == "engineering" else annotation if track == "annotation" else engineering + annotation
    result = []
    for label, slug in selected:
        query = urllib.parse.urlencode({"experience": experience, "jobAge": age_days, "sort": "f"})
        result.append((label, f"https://www.naukri.com/{slug}?{query}"))
    return result


def naukri_posted_age(raw_posted):
    """Return a display label, approximate minutes, and whether it is same-day."""
    raw = " ".join(str(raw_posted or "").strip().split())
    value = raw.casefold()
    if not value:
        return "Date not verified", 10**9, False
    if "just now" in value or "few minute" in value:
        return "Just now (Ultra-Fresh)", 0, True
    match = re.search(r"(\d+)\s*(?:minute|min)s?", value)
    if match:
        minutes = int(match.group(1))
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago (Ultra-Fresh)", minutes, True
    if "few hour" in value:
        return "Few hours ago (Ultra-Fresh)", 120, True
    match = re.search(r"(\d+)\s*(?:hour|hr)s?", value)
    if match:
        hours = int(match.group(1))
        return f"{hours} hour{'s' if hours != 1 else ''} ago (Fresh)", hours * 60, hours < 24
    if "today" in value:
        return "Today (Fresh)", 12 * 60, True
    match = re.search(r"(\d+)\s*day", value)
    if match:
        days = int(match.group(1))
        return f"{days} day{'s' if days != 1 else ''} ago", days * 24 * 60, False
    return raw, 10**9, False



def fetch_naukri_jobs(max_results=20, track="all"):
    """Fetch newest-first, same-day 0-2 YOE AI jobs from Naukri via Playwright."""
    jobs = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  ⚠️ Playwright not installed. Skipping local Naukri scraper.")
        return jobs

    search_urls = naukri_search_urls(track)
    same_day_only = os.getenv("NAUKRI_SAME_DAY_ONLY", "true").lower() in ("true", "1", "yes")
    page_wait_ms = _positive_int_env("NAUKRI_PAGE_WAIT_MS", 1800, 800, 10000)

    seen_links = set()
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(
                    channel='chrome',
                    headless=True,
                    args=['--disable-blink-features=AutomationControlled']
                )
            except Exception:
                browser = p.chromium.launch(
                    headless=True,
                    args=['--disable-blink-features=AutomationControlled']
                )
            context = browser.new_context(
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36'
            )
            page = context.new_page()

            max_per_category = max(3, (max_results + len(search_urls) - 1) // len(search_urls))
            for category, url in search_urls:
                cat_count = 0
                try:
                    page.goto(url, timeout=25000, wait_until='domcontentloaded')
                    page.wait_for_timeout(page_wait_ms)

                    articles = page.query_selector_all('.cust-job-tuple, .srp-jobtuple-wrapper')
                    for a in articles:
                        title_el = a.query_selector('a.title')
                        comp_el = a.query_selector('a.comp-name') or a.query_selector('.comp-name')
                        exp_el = a.query_selector('.exp-wrap')
                        loc_el = a.query_selector('.loc-wrap')
                        desc_el = a.query_selector('.job-desc') or a.query_selector('.row6')
                        time_el = a.query_selector('.job-post-day')

                        title = title_el.inner_text().strip() if title_el else ''
                        link = title_el.get_attribute('href') if title_el else ''
                        if not title or not link or link in seen_links:
                            continue
                        seen_links.add(link)

                        company = comp_el.inner_text().strip() if comp_el else 'Hiring Company'
                        exp = exp_el.inner_text().strip() if exp_el else '1 YOE'
                        loc = loc_el.inner_text().strip() if loc_el else 'India'
                        desc = desc_el.inner_text().strip() if desc_el else ''
                        raw_posted = time_el.inner_text().strip() if time_el else ''

                        job_track = classify_job_track(title, company, desc)
                        if track != "all" and job_track != track:
                            continue

                        unwanted, _ = is_unwanted_job(title, company, f"{desc} {exp}", track=job_track)
                        if unwanted:
                            continue

                        # jobAge=1 is the server-side gate. This label gate makes
                        # same-day delivery explicit and preserves newest-first order.
                        posted_str, freshness_minutes, is_same_day = naukri_posted_age(raw_posted)
                        if same_day_only and not is_same_day:
                            continue

                        # Check for recruiter email
                        recruiter_email = extract_valid_recruiter_email(desc)
                        query_enc = urllib.parse.quote(f"{company} recruiter {title} India")
                        recruiter_link = f"https://www.linkedin.com/search/results/people/?keywords={query_enc}"
                        apply_type = detect_apply_type(url=link, description=desc, source="Naukri")

                        jobs.append({
                            "title": title,
                            "company": company,
                            "location": loc,
                            "direct_link": link,
                            "apply_type": apply_type,
                            "recruiter_link": recruiter_link,
                            "recruiter_email": recruiter_email,
                            "description_snippet": f"{desc} | Experience: {exp}",
                            "source": "Naukri",
                            "posted_time": posted_str,
                            "_freshness_minutes": freshness_minutes,
                            "track": job_track
                        })
                        cat_count += 1
                        if cat_count >= max_per_category:
                            break
                except Exception as ex:
                    print(f"  ⚠️ Error scraping Naukri {category}: {ex}")

            browser.close()
    except Exception as e:
        print(f"  ⚠️ Naukri scraper error: {e}")

    jobs.sort(key=lambda job: job.pop("_freshness_minutes", 10**9))
    print(f"  ✓ Naukri (Local Playwright): {len(jobs)} same-day jobs extracted, newest first")
    return jobs


def fetch_indeed_jobs(max_results=20, track="all"):
    """Fetch last-24-hour AI and annotation jobs from Indeed via JobSpy."""
    jobs = []
    try:
        from jobspy import scrape_jobs
    except ImportError:
        print("  ⚠️ python-jobspy not installed. Skipping local Indeed scraper.")
        return jobs

    if track == "engineering":
        search_terms = [
            "computer vision engineer",
            "machine learning engineer",
            "junior ai engineer",
            "deep learning engineer",
            "geoai engineer"
        ]
    elif track == "annotation":
        search_terms = [
            "data annotator",
            "ai trainer rlhf",
            "image labeling specialist",
            "spatial reasoning ai evaluator",
            "remote ai data specialist"
        ]
    else:
        search_terms = [
            "computer vision engineer",
            "machine learning engineer",
            "geoai engineer",
            "data annotator",
            "ai trainer rlhf"
        ]

    for term in search_terms:
        try:
            wanted_count = max(4, max_results // len(search_terms))
            df = scrape_jobs(
                site_name=["indeed"],
                search_term=term,
                location="India",
                results_wanted=wanted_count,
                hours_old=_positive_int_env("INDEED_HOURS_OLD", 24, 1, 72),
                country_indeed='india'
            )
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    title = str(row.get('title') or '').strip()
                    company = str(row.get('company') or 'Hiring Company').strip()
                    location = str(row.get('location') or 'India').strip()
                    link = str(row.get('job_url') or '').strip()
                    desc = str(row.get('description') or '').strip()
                    date_posted = row.get('date_posted')

                    if not title or not link or link == 'nan':
                        continue

                    job_track = classify_job_track(title, company, desc)
                    if track != "all" and job_track != track:
                        continue

                    unwanted, _ = is_unwanted_job(title, company, desc, track=job_track)
                    if unwanted:
                        continue

                    # Exact relative time calculation & strict freshness filter
                    if date_posted is not None:
                        try:
                            if isinstance(date_posted, str):
                                dp = datetime.strptime(str(date_posted)[:10], "%Y-%m-%d").date()
                            else:
                                dp = date_posted
                            delta_days = (datetime.now().date() - dp).days
                            if delta_days == 0:
                                posted_str = "Today (Fresh)"
                            elif delta_days == 1:
                                posted_str = "1 day ago"
                            elif delta_days == 2:
                                posted_str = "2 days ago"
                            elif delta_days == 3:
                                posted_str = "3 days ago"
                            else:
                                # Older than 3 days: skip completely!
                                continue
                        except Exception:
                            posted_str = "Date not verified"
                    else:
                        posted_str = "Date not verified"

                    recruiter_email = extract_valid_recruiter_email(desc)
                    query_enc = urllib.parse.quote(f"{company} recruiter {title} India")
                    recruiter_link = f"https://www.linkedin.com/search/results/people/?keywords={query_enc}"
                    apply_type = detect_apply_type(url=link, description=desc, source="Indeed", raw_obj={"is_direct_apply": bool(row.get('is_direct_apply'))})

                    jobs.append({
                        "title": title,
                        "company": company,
                        "location": location,
                        "direct_link": link,
                        "apply_type": apply_type,
                        "recruiter_link": recruiter_link,
                        "recruiter_email": recruiter_email,
                        "description_snippet": desc[:600].replace('\n', ' '),
                        "source": "Indeed",
                        "posted_time": posted_str,
                        "track": job_track
                    })
        except Exception as ex:
            print(f"  ⚠️ Error scraping Indeed for '{term}': {ex}")

    print(f"  ✓ Indeed (Local JobSpy): {len(jobs)} jobs extracted from the configured 24-hour window")
    return jobs


def fetch_all_local_jobs(track="all"):
    """Fetch combined fresh listings from Naukri and Indeed."""
    print(f"🏠 Running Local Scrapers for track '{track}' (Naukri via Playwright + Indeed via JobSpy)...")
    # These sources are independent. Running them together avoids making fresh
    # Naukri results wait for every Indeed query (or vice versa).
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="local-job-source") as pool:
        naukri_future = pool.submit(fetch_naukri_jobs, max_results=30, track=track)
        indeed_future = pool.submit(fetch_indeed_jobs, max_results=20, track=track)
        try:
            naukri = naukri_future.result()
        except Exception as exc:
            print(f"  ⚠️ Naukri local source failed: {exc}")
            naukri = []
        try:
            indeed = indeed_future.result()
        except Exception as exc:
            print(f"  ⚠️ Indeed local source failed: {exc}")
            indeed = []
    combined = naukri + indeed
    print(f"✅ Local Scrapers finished: {len(combined)} total jobs collected ({len(naukri)} Naukri, {len(indeed)} Indeed)")
    return combined

if __name__ == "__main__":
    results = fetch_all_local_jobs()
    print(f"\nTotal collected: {len(results)}")
    for j in results[:4]:
        print(f"• [{j['source'].upper()}] {j['title']} at {j['company']} ({j['location']})")
        print(f"  Link: {j['direct_link']}")
        if j['recruiter_email']:
            print(f"  Recruiter Email: {j['recruiter_email']}")
