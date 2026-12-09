from job_identity import extract_job_id, clean_job_url, make_job_key
"""
utils.py
Centralized helper functions, domain filtering, thread-safe JSON persistence,
and recruiter email validation for Stephen's AI Job Hunter.
"""

import os
import re
import json
import threading
import urllib.parse
from datetime import datetime

# Global lock for thread-safe JSON file writes
_JSON_LOCK = threading.Lock()

# Generic companies that should never be used for fuzzy or subject matching
GENERIC_COMPANIES = {
    "hiring team", "client", "hiring company", "stealth indian startup",
    "confidential", "stealth", "india", "talent acquisition", "recruiting team",
    "consultant", "human resources", "hr team"
}

# -------------------------------------------------------------------------
# Thread-safe Atomic JSON Storage
# -------------------------------------------------------------------------

def atomic_write_json(filepath, data, indent=2):
    """
    Atomically and thread-safely write data to a JSON file.
    Uses a temporary file, flushes/fsyncs to disk, and atomic os.replace()
    to guarantee no corruption from concurrent workers or sudden crashes.
    """
    with _JSON_LOCK:
        dir_name = os.path.dirname(os.path.abspath(filepath))
        base_name = os.path.basename(filepath)
        tmp_path = os.path.join(dir_name, f".{base_name}.tmp_{threading.get_ident()}_{int(datetime.now().timestamp()*1000)}")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=indent, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, filepath)
            return True
        except Exception as e:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            raise e


def merge_history_dicts(base_dict, incoming_dict):
    """
    Deep-merge two applied_history data dictionaries cleanly in memory.
    Used for conflict resolution and cross-process history synchronization.
    """
    merged = {
        "applied_emails": {},
        "shown_jobs": {},
        "job_tracker": {},
        "tailored_resumes": {},
        "adaptive_feedback": {
            "blocked_companies": [],
            "blocked_titles": [],
            "blocked_keywords": [],
            "rules": []
        }
    }

    base = base_dict if isinstance(base_dict, dict) else {}
    inc = incoming_dict if isinstance(incoming_dict, dict) else {}

    # 1. Merge applied_emails
    all_emails = set(base.get("applied_emails", {}).keys()) | set(inc.get("applied_emails", {}).keys())
    for em in all_emails:
        b_val = base.get("applied_emails", {}).get(em)
        i_val = inc.get("applied_emails", {}).get(em)
        if b_val and not i_val:
            merged["applied_emails"][em] = b_val
        elif i_val and not b_val:
            merged["applied_emails"][em] = i_val
        else:
            # Pick newer applied_at
            b_at = b_val.get("applied_at", "")
            i_at = i_val.get("applied_at", "")
            merged["applied_emails"][em] = i_val if str(i_at) >= str(b_at) else b_val

    # 2. Merge shown_jobs
    all_jobs = set(base.get("shown_jobs", {}).keys()) | set(inc.get("shown_jobs", {}).keys())
    for jk in all_jobs:
        b_val = base.get("shown_jobs", {}).get(jk)
        i_val = inc.get("shown_jobs", {}).get(jk)
        if b_val and not i_val:
            merged["shown_jobs"][jk] = b_val
        elif i_val and not b_val:
            merged["shown_jobs"][jk] = i_val
        else:
            b_at = b_val.get("shown_at", "") if isinstance(b_val, dict) else ""
            i_at = i_val.get("shown_at", "") if isinstance(i_val, dict) else ""
            merged["shown_jobs"][jk] = i_val if str(i_at) >= str(b_at) else b_val

    # 3. Merge job_tracker (keep record with newest updated_at timestamp)
    all_tracker = set(base.get("job_tracker", {}).keys()) | set(inc.get("job_tracker", {}).keys())
    for tk in all_tracker:
        b_val = base.get("job_tracker", {}).get(tk)
        i_val = inc.get("job_tracker", {}).get(tk)
        if b_val and not i_val:
            merged["job_tracker"][tk] = b_val
        elif i_val and not b_val:
            merged["job_tracker"][tk] = i_val
        else:
            b_up = b_val.get("updated_at", "") if isinstance(b_val, dict) else ""
            i_up = i_val.get("updated_at", "") if isinstance(i_val, dict) else ""
            merged["job_tracker"][tk] = i_val if str(i_up) >= str(b_up) else b_val

    # 4. Merge tailored_resumes
    all_tailored = set(base.get("tailored_resumes", {}).keys()) | set(inc.get("tailored_resumes", {}).keys())
    for trk in all_tailored:
        b_val = base.get("tailored_resumes", {}).get(trk)
        i_val = inc.get("tailored_resumes", {}).get(trk)
        if b_val and not i_val:
            merged["tailored_resumes"][trk] = b_val
        elif i_val and not b_val:
            merged["tailored_resumes"][trk] = i_val
        else:
            b_up = b_val.get("updated_at", "") if isinstance(b_val, dict) else ""
            i_up = i_val.get("updated_at", "") if isinstance(i_val, dict) else ""
            merged["tailored_resumes"][trk] = i_val if str(i_up) >= str(b_up) else b_val

    # 5. Merge adaptive_feedback
    b_af = base.get("adaptive_feedback", {})
    i_af = inc.get("adaptive_feedback", {})

    b_comps = b_af.get("blocked_companies", []) if isinstance(b_af, dict) else []
    i_comps = i_af.get("blocked_companies", []) if isinstance(i_af, dict) else []
    merged["adaptive_feedback"]["blocked_companies"] = sorted(list({str(c).strip() for c in (b_comps + i_comps) if str(c).strip()}))

    b_titles = b_af.get("blocked_titles", []) if isinstance(b_af, dict) else []
    i_titles = i_af.get("blocked_titles", []) if isinstance(i_af, dict) else []
    merged["adaptive_feedback"]["blocked_titles"] = sorted(list({str(t).strip() for t in (b_titles + i_titles) if str(t).strip()}))

    b_keys = b_af.get("blocked_keywords", []) if isinstance(b_af, dict) else []
    i_keys = i_af.get("blocked_keywords", []) if isinstance(i_af, dict) else []
    merged["adaptive_feedback"]["blocked_keywords"] = sorted(list({str(k).strip() for k in (b_keys + i_keys) if str(k).strip()}))

    b_rules = b_af.get("rules", []) if isinstance(b_af, dict) else []
    i_rules = i_af.get("rules", []) if isinstance(i_af, dict) else []
    seen_rule_sigs = set()
    combined_rules = []
    for r in (b_rules + i_rules):
        if not isinstance(r, dict):
            continue
        sig = r.get("id") or f"{r.get('type')}_{r.get('pattern')}".lower().strip()
        if sig not in seen_rule_sigs:
            seen_rule_sigs.add(sig)
            combined_rules.append(r)
    merged["adaptive_feedback"]["rules"] = combined_rules

    return merged


# -------------------------------------------------------------------------
# Recruiter Email Extraction & Validation (Bug #1 Fix)
# -------------------------------------------------------------------------

IGNORED_EMAIL_DOMAINS = [
    'example.com', 'schema.org', 'w3.org', 'sentry.io', 'linkedin.com',
    'naukri.com', 'indeed.com', 'internshala.com', 'foundit.in', 'domain.com',
    'yoursite.com', 'google.com', 'apple.com', 'microsoft.com', 'github.com'
]

DISALLOWED_EMAIL_KEYWORDS = [
    'disability', 'accommodation', 'accommodations', 'accessibility', 'ada',
    'adastaffing', 'applicationhelp', 'support', 'helpdesk', 'help', 'privacy',
    'legal', 'compliance', 'security', 'abuse', 'noreply', 'no-reply',
    'donotreply', 'press', 'media', 'investor', 'billing', 'sales', 'marketing',
    'orders', 'customercare'
]

def extract_valid_recruiter_email(text):
    """
    Extract a single authentic direct recruiter/HR contact email from text.
    Rejects job portal domains, generic customer support, compliance,
    and disability accommodation inboxes.
    """
    if not text:
        return None

    all_emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', text)
    for raw_email in all_emails:
        email_clean = raw_email.strip().lower().rstrip('.,;:)]}')
        if '@' not in email_clean:
            continue

        parts = email_clean.split('@')
        if len(parts) != 2:
            continue
        local_part, domain_part = parts[0], parts[1]

        # Basic length checks
        if len(local_part) < 2 or len(domain_part) < 3:
            continue

        # Check ignored domains
        if any(d in domain_part for d in IGNORED_EMAIL_DOMAINS):
            continue

        # Strictly reject disability, accommodation, support, and non-recruiter inboxes
        full_addr = email_clean
        if any(kw in local_part or kw in full_addr for kw in DISALLOWED_EMAIL_KEYWORDS):
            continue

        # Must look like a genuine email format
        if re.match(r'^[a-z0-9_.+-]+@[a-z0-9-]+\.[a-z0-9-.]+$', email_clean):
            return email_clean

    return None


# -------------------------------------------------------------------------
# URL and Identifier Extraction
# -------------------------------------------------------------------------







def clean_job_text(text):
    """Remove noise words and normalize title for fuzzy matching."""
    if not text:
        return ""
    t = text.lower()
    t = re.sub(r'\([^\)]*\)', '', t)
    t = re.sub(r'\[[^\]]*\]', '', t)
    noise = [
        'urgent requirement', 'hiring for', 'immediate joiner', 'fresher', 'freshers',
        'internship', 'intern', '0-2 years', '1-2 years', '1-3 years', '0-1 years',
        '1 year experience', '2 years experience', 'remote', 'hybrid', 'on-site', 'onsite',
        'full-time', 'part-time', 'india', 'bengaluru', 'bangalore', 'chennai', 'hyderabad',
        'pune', 'delhi', 'noida', 'gurugram', 'gurgaon', 'mumbai', 'coimbatore'
    ]
    for w in noise:
        t = re.sub(rf'\b{re.escape(w)}\b', '', t)
    return re.sub(r'[^a-z0-9]', '', t)


def clean_company_name(comp):
    """Normalize company name by stripping legal suffixes and noise."""
    if not comp:
        return ""
    c = comp.lower()
    noise = [
        'private limited', 'pvt ltd', 'pvt. ltd.', 'technologies', 'technology',
        'solutions', 'services', 'llc', 'inc', 'corp', 'india', 'ltd', 'limited'
    ]
    for w in noise:
        c = re.sub(rf'\b{re.escape(w)}\b', '', c)
    return re.sub(r'[^a-z0-9]', '', c)





# -------------------------------------------------------------------------
# Apply Route Classification
# -------------------------------------------------------------------------

def detect_apply_type(url="", description="", source="", raw_obj=None):
    """
    Detect whether a job has 'Easy Apply' (in-portal 1-click apply)
    or 'Company Website' (redirects to external career portal / ATS).
    """
    if raw_obj and isinstance(raw_obj, dict):
        if raw_obj.get("apply_type"):
            return raw_obj["apply_type"]
        if raw_obj.get("is_direct_apply") is True or raw_obj.get("job_apply_is_direct") is True:
            return "Easy Apply"
        if raw_obj.get("is_direct_apply") is False and raw_obj.get("job_apply_is_direct") is False:
            return "Company Website"

    url_low = (url or "").lower()
    desc_low = (description or "").lower()
    source_low = (source or "").lower()

    # Known external ATS & career portal domains
    external_ats_indicators = [
        "myworkdayjobs.com", "workday.com", "greenhouse.io", "lever.co",
        "smartrecruiters.com", "taleo.net", "icims.com", "successfactors.com",
        "brassring.com", "jobvite.com", "applytojob.com", "bamboohr.com",
        "ashbyhq.com", "breezy.hr", "workable.com", "recruitee.com",
        "ultipro.com", "adp.com", "phenompeople.com", "eightfold.ai"
    ]
    for ats in external_ats_indicators:
        if ats in url_low or ats in desc_low:
            return "Company Website"

    if "apply on company website" in desc_low or "redirects to company" in desc_low or "apply on company site" in desc_low:
        return "Company Website"
    if "easy apply" in desc_low or "easily apply" in desc_low or "quick apply" in desc_low or "1-click apply" in desc_low:
        return "Easy Apply"

    if "internshala" in source_low or "internshala.com" in url_low:
        return "Easy Apply"

    if "foundit" in source_low or "foundit.in" in url_low or "monster" in source_low:
        if "foundit.in" in url_low:
            return "Easy Apply"
        return "Company Website"

    if "linkedin" in source_low or "linkedin.com" in url_low:
        if "linkedin.com/jobs/view" in url_low:
            return "Easy Apply"
        return "Company Website"

    if "naukri" in source_low or "naukri.com" in url_low:
        if "naukri.com/job-listings" in url_low:
            return "Easy Apply"
        return "Company Website"

    if "indeed" in source_low or "indeed.com" in url_low:
        if "indeed.com" in url_low:
            return "Easy Apply"
        return "Company Website"

    return "Company Website"


# -------------------------------------------------------------------------
# Core Domain Filtering & Negative Patterns (Bug #3 Fix)
# -------------------------------------------------------------------------

# Positive technical domain gate keywords (Engineering Track)
POSITIVE_TECHNICAL_KEYWORDS = [
    "computer vision", "vision", "image processing", "video analytics",
    "opencv", "yolo", "object detection", "segmentation", "machine learning",
    "deep learning", "artificial intelligence", "ai/ml", "ai engineer",
    "ml engineer", "data scientist", "data science", "generative ai",
    "genai", "llm", "rag", "nlp", "agentic", "ai agent", "geospatial",
    "geoai", "gis", "remote sensing", "gdal", "rasterio", "geopandas",
    "pytorch", "tensorflow"
]

# Dedicated Data Annotation & AI Training Track Keywords
ANNOTATION_KEYWORDS = [
    "data annotat", "annotat", "image labeling", "video labeling", "lidar annotation",
    "bounding box", "polygon annotation", "semantic segmentation labeling", "ai trainer",
    "ai training", "rlhf", "llm evaluator", "model evaluation", "spatial reasoning evaluation",
    "data specialist", "gis annotator", "geospatial reasoning", "prompt evaluator",
    "red teaming", "quality analyst - ai", "data curator", "datarater",
    "data labeler", "data labeller", "image labeler", "image labeller", "video labeler",
    "labeling specialist", "labelling specialist", "annotation specialist", "ai data specialist",
    "metadata specialist"
]

# Known AI Data / RLHF / Model Evaluation Companies
ANNOTATION_COMPANIES = [
    "innodata", "invisible technologies", "invisible tech", "alignerr", "appen",
    "telus international", "scale ai", "outlier", "outlier.ai", "remoterasks",
    "mercor", "turing", "soul ai", "centific", "shaip", "sama", "imerit",
    "cloudworker", "welocalize", "rws", "lxt"
]

UNWANTED_TITLE_REGEX_WORDS = [
    # Explicit word-boundary negative blocks requested
    r'seo', r'link\s+building', r'customer\s+success', r'growth\s+specialist',
    r'business\s+development', r'bde', r'sales', r'iot', r'internet\s+of\s+things',
    r'django', r'php', r'wordpress', r'laravel', r'ruby', r'ios', r'android',
    r'flutter', r'react\s+native', r'mobile\s+application', r'mechatronics',
    r'vfx', r'video\s+editor', r'creative\s+artist', r'web\s+designer',
    r'ui/ux', r'ui\s*/\s*ux', r'data\s+entry', r'order\s+processing',
    r'qa', r'testing', r'tester', r'sap',
    r'oracle', r'salesforce', r'devops', r'network\s+engineer',
    r'system\s+administrator', r'business\s+analyst', r'product\s+manager',
    r'scrum\s+master',

    # Seniority & academic blocks
    r'phd', r'ph\.?d', r'doctorate', r'postdoc', r'postdoctoral',
    r'senior', r'sr\.?', r'lead', r'principal', r'staff',
    r'architect', r'manager', r'director', r'head\s+of', r'vp',

    # Non-vision hardware robotics blocks
    r'robotics', r'robotic', r'ros', r'ros2',

    # Non-ML general tech blocks
    r'telecaller', r'content\s+writer', r'full\s*stack', r'frontend',
    r'front-end', r'java\s+developer', r'dotnet', r'\.net',

    # Experience level gate: 3+ years
    r'3\+\s*(?:years?|yrs?|yoe)', r'4\+\s*(?:years?|yrs?|yoe)',
    r'5\+\s*(?:years?|yrs?|yoe)', r'[6-9]\+\s*(?:years?|yrs?|yoe)',
    r'10\+\s*(?:years?|yrs?|yoe)',
    r'(?:3|4|5|6|7|8|10)\s*-\s*\d+\s*(?:years?|yrs?|yoe)'
]

ACADEMIC_TEACHING_PATTERNS = [
    r'\bprofessor\b', r'\bprof\b', r'\blecturer\b', r'\bfaculty\b',
    r'\bteacher\b', r'\btutor\b', r'\bschool\s+instructor\b',
    r'\bcoding\s+trainer\b', r'\bacademic\s+trainer\b',
    r'\bclassroom\s+trainer\b'
]

UNWANTED_COMPANY_PATTERNS = [
    r'\b(?:university|vidyapeetham|vidyapeeth|vidyalaya|college|polytechnic|csir|drdo|icmr|iit|nit|iiit|bits\s+pilani)\b',
    r'\b(?:institute\s+of\s+(?:technology|science|engineering|medical|higher|advanced))\b'
]

UNWANTED_DESC_PATTERNS = [
    r'\bph\.?d\.?\s+(?:in|required|holder|degree|candidate)\b',
    r'\bdoctorate\s+(?:in|required|degree)\b',
    r'\brequires?\s+ph\.?d\b',
    r'\bminimum\s+(?:3|4|5|6|7|8|10)\s+years\b',
    r'\bat\s+least\s+(?:3|4|5|6|7|8|10)\s+years\b',
    r'\b(?:3|4|5|6|7|8|10)\+\s+years\s+(?:of\s+)?experience\b',
    r'\bhardware\s+robotics\b', r'\bros2?\s+simulation\b'
]

_ADAPTIVE_CACHE = None
_ADAPTIVE_MTIME = 0

def get_adaptive_feedback_rules(history_file=None):
    from storage import load_history
    from feedback import normalize_feedback
    return normalize_feedback(load_history()['adaptive_feedback'])

def classify_job_track(title, company="", description=""):
    """
    Classify a job into 'annotation' or 'engineering'.
    Returns 'annotation', 'engineering', or 'other'.
    """
    title_low = (title or "").lower()
    comp_low = (company or "").lower()
    desc_low = (description or "").lower()
    full_text = f"{title_low} {comp_low} {desc_low}"

    # A software role at an annotation employer remains an engineering role.
    if any(kw in title_low for kw in ANNOTATION_KEYWORDS):
        return 'annotation'
    if any(re.search(r'\b' + re.escape(kw) + r'\b', title_low) for kw in POSITIVE_TECHNICAL_KEYWORDS):
        return 'engineering'

    # 1. Check known AI Data / RLHF / Evaluation companies
    if any(c in comp_low for c in ANNOTATION_COMPANIES):
        return "annotation"

    # 2. Check dedicated annotation / AI trainer keywords
    for kw in ANNOTATION_KEYWORDS:
        if kw in title_low or kw in desc_low:
            return "annotation"

    # 3. Check engineering keywords
    has_eng = any(
        re.search(rf'\b{re.escape(kw)}\b', full_text) if " " not in kw else kw in full_text
        for kw in POSITIVE_TECHNICAL_KEYWORDS
    )
    if has_eng:
        return "engineering"

    return "other"

def is_unwanted_job(title, company="", description="", adaptive_rules=None, track=None):
    """
    Comprehensive job filter supporting both Engineering and Annotation tracks:
    1. Checks adaptive feedback rules (scoped to track).
    2. Enforces academic / university employer block (unless verified annotation platform).
    3. Blocks classroom teaching / academic tutoring (differentiated from AI Model Trainer / RLHF).
    4. Enforces word-boundary negative title blocks (e.g., SEO, Django, IoT, QA, 3+ YOE).
    5. Enforces negative description blocks (3+ YOE, PhD requirements).
    6. Positive Domain Gate: Must classify as 'engineering' or 'annotation'.
    """
    if adaptive_rules is None:
        adaptive_rules = get_adaptive_feedback_rules()

    title_clean = (title or "").strip()
    comp_clean = (company or "").strip()
    desc_clean = (description or "").strip()

    title_lower = title_clean.lower()
    comp_lower = comp_clean.lower()
    desc_lower = desc_clean.lower()
    full_text = f"{title_lower} {comp_lower} {desc_lower}"

    current_track = track or classify_job_track(title, company, description)

    # 0. Strict Track Isolation Gate: Prevent cross-track contamination
    if track == "engineering":
        classified = classify_job_track(title, company, description)
        if classified == "annotation":
            return True, f"Track Isolation: Annotation role '{title_clean}' excluded from Engineering track"
    elif track == "annotation":
        classified = classify_job_track(title, company, description)
        if classified == "engineering":
            return True, f"Track Isolation: Engineering role '{title_clean}' excluded from Annotation track"

    from feedback import match_feedback
    blocked, reason = match_feedback(title, company, description, adaptive_rules, current_track)
    if blocked:
        return True, reason

    # 2. Academic / University Employer Block (unless verified annotation platform)
    if current_track != "annotation" or not any(c in comp_lower for c in ANNOTATION_COMPANIES):
        for c_pat in UNWANTED_COMPANY_PATTERNS:
            if re.search(c_pat, comp_lower):
                return True, f"Academic / University Employer blocked: '{comp_clean}'"

    # 3. Classroom Teaching / Academic Faculty Block (differentiated from AI Model Trainer / RLHF)
    for t_pat in ACADEMIC_TEACHING_PATTERNS:
        if re.search(t_pat, title_lower):
            return True, f"Academic Teaching / Classroom Faculty blocked: '{t_pat}' in '{title_clean}'"

    # 4. Negative Title Patterns (Word-boundary matching)
    for w_pat in UNWANTED_TITLE_REGEX_WORDS:
        pattern = rf'\b{w_pat}\b'
        if re.search(pattern, title_lower):
            # Special exemption: do not block 'quality analyst - ai' or 'ai trainer'
            if "quality analyst" in w_pat and "ai" in title_lower:
                continue
            return True, f"Title matched unwanted pattern: '{w_pat}' in '{title_clean}'"

    # 5. Negative Description Patterns
    for d_pat in UNWANTED_DESC_PATTERNS:
        if re.search(d_pat, full_text):
            return True, f"Description matched unwanted pattern: '{d_pat}'"

    # 6. Positive Technical / Annotation Domain Gate
    if current_track not in ["engineering", "annotation"]:
        return True, "Positive Domain Gate: Role does not match core CV/ML/GeoAI engineering or AI data training domain"

    return False, ""
