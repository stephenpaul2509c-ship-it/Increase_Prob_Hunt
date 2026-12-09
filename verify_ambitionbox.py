import json
import re
import os
import urllib.parse
import urllib.request
import concurrent.futures

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(BASE_DIR, "ambitionbox_cache.json")

def clean_company_slug(comp):
    c = (comp or "").lower().strip()
    c = re.sub(r'\(.*?\)', '', c)
    c = re.sub(r'\b(pvt\.?\s*ltd\.?|private\s+limited|ltd\.?|limited|inc\.?|llc|llp|india)\b', '', c, flags=re.IGNORECASE)
    c = c.replace('&', 'and')
    slug = re.sub(r'[^a-z0-9]+', '-', c).strip('-')
    return slug

def verify_company(comp):
    slug = clean_company_slug(comp)
    if not slug:
        return comp, slug, False
    url = f"https://www.ambitionbox.com/reviews/{slug}-reviews"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        res = urllib.request.urlopen(req, timeout=3.5)
        return comp, slug, (res.status == 200)
    except Exception:
        return comp, slug, False

def build_cache():
    cache = {}
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    history_file = os.path.join(BASE_DIR, "applied_history.json")
    with open(history_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    shown = data.get("shown_jobs", {})
    emails = data.get("applied_emails", {})

    all_companies = set()
    for v in shown.values():
        if isinstance(v, dict) and v.get("company"):
            all_companies.add(v["company"].strip())
    for e in emails.values():
        if isinstance(e, dict) and e.get("company"):
            all_companies.add(e["company"].strip())

    to_check = [c for c in all_companies if c not in cache]
    print(f"Total companies: {len(all_companies)}, Cached: {len(cache)}, To check: {len(to_check)}")

    if to_check:
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
            for comp, slug, exists in executor.map(verify_company, to_check):
                if exists:
                    rev_url = f"https://www.ambitionbox.com/reviews/{slug}-reviews"
                    int_url = f"https://www.ambitionbox.com/interviews/{slug}-interview-questions"
                else:
                    rev_url = f"https://www.google.com/search?q={urllib.parse.quote(comp + ' AmbitionBox reviews rating')}"
                    int_url = f"https://www.google.com/search?q={urllib.parse.quote(comp + ' interview questions AmbitionBox Glassdoor')}"

                cache[comp] = {
                    "slug": slug,
                    "exists": exists,
                    "reviews_url": rev_url,
                    "interviews_url": int_url
                }

        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)

    verified_count = sum(1 for v in cache.values() if v.get("exists"))
    print(f"Done! Verified {verified_count}/{len(cache)} companies directly on AmbitionBox.")

if __name__ == "__main__":
    build_cache()

