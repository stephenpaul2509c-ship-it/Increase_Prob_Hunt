from runtime_services import load_history_raw, save_history_raw, auto_commit_push_history, safe_git_pull_rebase
"""
dashboard_server.py
Lightweight Analytical Dashboard Server for Stephen's AI Job Hunter.
Serves responsive web interface and REST APIs for tracking jobs, applications, and recruiter replies.
Can be accessed locally on laptop (http://localhost:5050) and on mobile phone via Wi-Fi.
"""

import os
import sys
import json
import socket
import re
import html
import urllib.parse
from http.server import HTTPServer, SimpleHTTPRequestHandler
from socketserver import ThreadingMixIn
from datetime import datetime
import time
import requests
from dotenv import load_dotenv
from dashboard_auth import AuthenticatedDashboardMixin, AuthStore, ACTION_LOCK

from utils import (
    atomic_write_json,
    merge_history_dicts,
    extract_valid_recruiter_email,
    detect_apply_type,
    clean_company_name,
    classify_job_track,
    GENERIC_COMPANIES
)

# Load environment variables
load_dotenv()

from resume_data import BASE_STRUCTURED_RESUME, CANDIDATE_NAME, FULL_RESUME_TEXT

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PORT = int(os.environ.get("PORT", 5050))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HISTORY_FILE = os.path.join(BASE_DIR, "applied_history.json")
AMBITIONBOX_CACHE_FILE = os.path.join(BASE_DIR, "ambitionbox_cache.json")
WEB_DIR = os.path.join(BASE_DIR, "web")
TELEGRAM_ANNOTATION_BOT_TOKEN = os.getenv("TELEGRAM_ANNOTATION_BOT_TOKEN")
TELEGRAM_ANNOTATION_CHAT_ID = os.getenv("TELEGRAM_ANNOTATION_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID", "")

def load_ambitionbox_cache():
    """Load cached AmbitionBox URL verification status."""
    if os.path.exists(AMBITIONBOX_CACHE_FILE):
        try:
            with open(AMBITIONBOX_CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def get_local_ip():
    """Retrieve machine local IPv4 address for mobile access."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not actually connect; used to determine outbound interface IP
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = '127.0.0.1'
    finally:
        s.close()
    return ip





def send_telegram_rejection_notification(title, company, reason, block_type="role", track="engineering"):
    """Send immediate rejection confirmation and reason back to Stephen's Telegram chat."""
    token = TELEGRAM_ANNOTATION_BOT_TOKEN if track == "annotation" and TELEGRAM_ANNOTATION_BOT_TOKEN else os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = TELEGRAM_ANNOTATION_CHAT_ID if track == "annotation" and TELEGRAM_ANNOTATION_CHAT_ID else os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or "your_" in token:
        print("⚠️ Telegram token missing; skipped Telegram rejection alert.")
        return False
        
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    scope_str = "🏢 Block entire company" if block_type == "company" else ("🚫 Block matching title pattern" if block_type == "role" else "🎯 Reject this single opening")
    track_str = "Data Annotation & AI Training" if track == "annotation" else "AI / ML Engineering"
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
    
    msg = (
        f"🚫 <b>Job Rejected & Feedback Recorded</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏷️ <b>Track:</b> {track_str}\n"
        f"🎯 <b>Role:</b> {title or 'Target Job'}\n"
        f"🏢 <b>Company:</b> {company or 'Target Company'}\n"
        f"📝 <b>Rejection Reason:</b> <i>{reason}</i>\n"
        f"🛡️ <b>Action:</b> {scope_str}\n"
        f"⏰ <b>Logged:</b> {now_str}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✨ <i>AI Hunter learned your {track} feedback! Future runs will automatically filter out matching roles.</i>\n\n"
        f"📊 <a href='https://ai-job-hunter-ohij.onrender.com'>Open Live Analytics Dashboard</a>"
    )
    payload = {
        "chat_id": chat_id,
        "text": msg,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True}
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        if r.status_code == 200:
            print(f"📲 Telegram rejection notification dispatched to {chat_id} for '{title}' at {company} ({track} track)")
            return True
        else:
            print(f"⚠️ Telegram API returned {r.status_code}: {r.text}")
            return False
    except Exception as e:
        print(f"⚠️ Failed to send Telegram rejection notification: {e}")
        return False




# ATS Keyword Taxonomy for CV / ML / GeoAI / RAG roles
ATS_KEYWORD_TAXONOMY = {
    "Computer Vision": [
        "OpenCV", "Computer Vision", "Object Detection", "Image Segmentation", "YOLO", "YOLOv8", "YOLOv9",
        "Semantic Segmentation", "Instance Segmentation", "GeoTIFF", "Satellite Imagery", "MediaPipe",
        "Edge Detection", "Feature Extraction", "OCR", "Pillow", "Albumentations", "Image Processing",
        "Image Classification", "Point Cloud", "LiDAR", "PyTorch"
    ],
    "Machine Learning & Deep Learning": [
        "Python", "PyTorch", "TensorFlow", "Keras", "Scikit-Learn", "CNN", "Convolutional Neural Networks",
        "Deep Learning", "Machine Learning", "Hyperparameter Tuning", "Cross-Validation", "Model Optimization",
        "Random Forest", "XGBoost", "LightGBM", "Classification", "Regression", "Clustering", "Transfer Learning",
        "Loss Functions", "Backpropagation", "Data Augmentation", "NumPy", "Pandas"
    ],
    "Geospatial & GeoAI": [
        "GDAL", "GeoPandas", "Rasterio", "QGIS", "PostGIS", "Shapely", "Fiona", "GIS", "Spatial Analysis",
        "Remote Sensing", "Coordinate Reference System", "CRS", "GeoJSON", "Shapefile", "Cadastral", "DEM",
        "Vector Data", "Raster Data"
    ],
    "LLM, GenAI & RAG": [
        "LLM", "RAG", "Retrieval-Augmented Generation", "ChromaDB", "Vector Database", "Vector Search",
        "Embeddings", "LangChain", "LlamaIndex", "Hugging Face", "Transformers", "Prompt Engineering",
        "NVIDIA NIM", "Llama", "Chainlit", "OpenAI", "Gemini", "Context Window", "Cosine Similarity", "Fine-Tuning"
    ],
    "MLOps, Backend & Tools": [
        "Docker", "FastAPI", "Flask", "REST API", "SQL", "PostgreSQL", "Git", "GitHub", "Linux",
        "CI/CD", "AWS", "GCP", "Kubernetes", "ONNX", "TensorRT", "CUDA", "PyQt5", "Microservices"
    ]
}

def extract_ats_keywords_from_text(text):
    """Extract known ATS technical keywords and frameworks from text."""
    if not text:
        return []
    text_lower = f" {text.lower()} "
    found = []
    seen = set()
    for category, kws in ATS_KEYWORD_TAXONOMY.items():
        for kw in kws:
            pattern = r'(?<![a-zA-Z0-9])' + re.escape(kw.lower()) + r'(?![a-zA-Z0-9])'
            if re.search(pattern, text_lower):
                if kw.lower() not in seen:
                    seen.add(kw.lower())
                    found.append(kw)
    return found

def resume_data_to_text(resume_data):
    """Flatten structured resume data into full text for keyword matching."""
    parts = []
    if not resume_data or not isinstance(resume_data, dict):
        return FULL_RESUME_TEXT
    pers = resume_data.get("personal", {})
    parts.append(pers.get("title", ""))
    parts.append(resume_data.get("summary", ""))
    skills = resume_data.get("skills", {})
    if isinstance(skills, dict):
        for v in skills.values():
            parts.append(str(v))
    elif isinstance(skills, list):
        parts.extend([str(s) for s in skills])
    for exp in resume_data.get("experience", []):
        parts.append(exp.get("role", ""))
        parts.append(exp.get("company", ""))
        for b in exp.get("bullets", []):
            parts.append(b)
    for proj in resume_data.get("projects", []):
        parts.append(proj.get("title", ""))
        parts.append(proj.get("technologies", ""))
        for b in proj.get("bullets", []):
            parts.append(b)
    for edu in resume_data.get("education", []):
        parts.append(edu.get("degree", ""))
        parts.append(edu.get("institution", ""))
        parts.append(edu.get("coursework", ""))
    return " \n ".join(parts)

def analyze_ats_fit(job_desc, resume_data, job_title="", company=""):
    """
    Compare JD against candidate resume:
    Extract matched keywords, missing high-impact keywords, and compute ATS score.
    """
    resume_text = resume_data_to_text(resume_data)
    resume_kws = set(k.lower() for k in extract_ats_keywords_from_text(resume_text))
    
    combined_jd = f"{job_title} {job_desc}"
    jd_kws = extract_ats_keywords_from_text(combined_jd)
    
    matched = []
    missing = []
    seen = set()
    
    for kw in jd_kws:
        kw_low = kw.lower()
        if kw_low in seen:
            continue
        seen.add(kw_low)
        if kw_low in resume_kws:
            matched.append(kw)
        else:
            missing.append(kw)
            
    total_relevant = len(matched) + len(missing)
    score = round(100 * len(matched) / total_relevant) if total_relevant else None

    return {
        "score": score,
        "method": "Keyword coverage, not an employer ATS prediction",
        "matched_keywords": matched,
        "missing_keywords": missing,
        "total_jd_keywords": total_relevant,
        "match_ratio": round(len(matched) / max(1, total_relevant), 2),
        "role_context": f"{job_title} at {company}" if (job_title or company) else "Target Role"
    }

def highlight_keywords_in_html(text, keywords):
    """Wrap keywords in glowing mark tag with ats-highlight class."""
    if not text or not keywords:
        return html.escape(text or "")
    result = html.escape(text)
    sorted_kws = sorted(set(keywords), key=lambda x: len(x), reverse=True)
    for kw in sorted_kws:
        if not kw or len(kw.strip()) < 2:
            continue
        pattern = re.compile(rf'(?<![a-zA-Z0-9])({re.escape(kw)})(?![a-zA-Z0-9])', re.IGNORECASE)
        result = pattern.sub(r'<mark class="ats-highlight">\1</mark>', result)
    return result

def parse_llm_json(raw_text):
    """Robustly extract and parse JSON object from LLM response."""
    if not raw_text:
        return None
    cleaned = re.sub(r'^```(?:json)?\s*', '', raw_text.strip(), flags=re.MULTILINE)
    cleaned = re.sub(r'\s*```$', '', cleaned.strip(), flags=re.MULTILINE)
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    start = cleaned.find('{')
    end = cleaned.rfind('}')
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start:end+1]
        try:
            return json.loads(candidate)
        except Exception:
            s_match = re.search(r'"suggested_text"\s*:\s*"((?:[^"\\]|\\.)*)"', candidate)
            e_match = re.search(r'"explanation"\s*:\s*"((?:[^"\\]|\\.)*)"', candidate)
            if s_match:
                return {
                    "suggested_text": s_match.group(1),
                    "explanation": e_match.group(1) if e_match else ""
                }
    return None

def suggest_tailored_paragraph(section_id, current_text, target_keywords, job_title='', company='', job_description='', custom_instruction=''):
    if isinstance(target_keywords, str):
        target_keywords = [k.strip() for k in target_keywords.split(',') if k.strip()]
    supported = [k for k in (target_keywords or []) if k.casefold() in current_text.casefold()]
    missing = [k for k in (target_keywords or []) if k not in supported]
    return {'suggested_text':current_text, 'highlighted_html':highlight_keywords_in_html(current_text,supported),
            'included_keywords':supported, 'requires_evidence':missing,
            'explanation':'Original claims preserved. Add verified experience before including missing skills: ' + ', '.join(missing)}


def get_consolidated_jobs(track_filter='all'):
    from analytics import consolidated
    return consolidated(load_history_raw(), track_filter)


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """Handle multiple concurrent connections (e.g. phone + desktop)."""
    daemon_threads = True
    allow_reuse_address = True


class DashboardHandler(AuthenticatedDashboardMixin, SimpleHTTPRequestHandler):
    """Custom HTTP handler serving dashboard and REST endpoints."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def handle_dashboard_get(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            index_path = os.path.join(WEB_DIR, "index.html")
            if os.path.exists(index_path):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                with open(index_path, "rb") as f:
                    self.wfile.write(f.read())
                return
            else:
                self.send_error(404, "Dashboard HTML not found")
                return

        elif path in ["/resume-builder", "/resume-builder.html"]:
            builder_path = os.path.join(WEB_DIR, "resume-builder.html")
            if os.path.exists(builder_path):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                with open(builder_path, "rb") as f:
                    self.wfile.write(f.read())
                return
            else:
                self.send_error(404, "Resume Builder HTML not found")
                return

        elif path == "/api/resume/base":
            payload = json.dumps(BASE_STRUCTURED_RESUME).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        elif path == "/api/resume/tailored":
            qs = urllib.parse.parse_qs(parsed.query)
            job_id = qs.get("jobId", [""])[0] or qs.get("id", [""])[0]
            from job_identity import job_key
            if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                job_id = job_key(link=job_id)
            raw_data = load_history_raw()
            tailored_resumes = raw_data.get("tailored_resumes", {})
            draft = tailored_resumes.get(job_id) if job_id else None
            
            resp_data = {
                "is_saved_draft": bool(draft),
                "job_id": job_id,
                "resume_data": draft.get("resume_data") if draft else BASE_STRUCTURED_RESUME,
                "ats_score": draft.get("ats_score", None) if draft else None,
                "updated_at": draft.get("updated_at", None) if draft else None
            }
            payload = json.dumps(resp_data).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        elif path == "/api/data":
            qs = urllib.parse.parse_qs(parsed.query)
            track_filter = qs.get("track", ["all"])[0].lower().strip()
            data = get_consolidated_jobs(track_filter=track_filter)
            payload = json.dumps(data).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        elif path == "/api/export":
            qs = urllib.parse.parse_qs(parsed.query)
            track_filter = qs.get("track", ["all"])[0].lower().strip()
            data = get_consolidated_jobs(track_filter=track_filter)
            jobs = data["jobs"]
            # Generate CSV format
            import csv
            import io
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["Title", "Company", "Track", "Platform", "Date", "Status", "Recruiter Email", "Link", "Notes", "Interview Date"])
            for j in jobs:
                writer.writerow([
                    j["title"], j["company"], j.get("track", "engineering"), j["platform"], j["date"],
                    j["status"], j["recruiter_email"] or "", j["link"],
                    j["notes"] or "", j["interview_date"] or ""
                ])
            csv_bytes = output.getvalue().encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f"attachment; filename=job_hunter_export_{datetime.now().strftime('%Y%m%d')}.csv")
            self.send_header("Content-Length", str(len(csv_bytes)))
            self.end_headers()
            self.wfile.write(csv_bytes)
            return

        elif path == "/api/feedback":
            raw_data = load_history_raw()
            adaptive = raw_data.get("adaptive_feedback", {
                "blocked_companies": [],
                "blocked_titles": [],
                "blocked_keywords": [],
                "rules": []
            })
            payload = json.dumps({"adaptive_feedback": adaptive}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        elif path == "/api/send-email":
            from email_sender import send_application_email

            qs = urllib.parse.parse_qs(parsed.query)
            job_id = qs.get("id", [""])[0]
            from job_identity import job_key
            if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                job_id = job_key(link=job_id)
            email_param = qs.get("email", [""])[0]
            title = qs.get("title", ["AI / Machine Learning Engineer"])[0]
            comp = qs.get("comp", ["your organization"])[0]
            pitch = qs.get("pitch", [""])[0]

            valid_email = extract_valid_recruiter_email(email_param)
            if not valid_email:
                err_html = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>⚠️ Invalid Recruiter Email | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>body {{ font-family: sans-serif; background-color: #030712; color: #f1f5f9; }}</style>
</head>
<body class="min-h-screen flex items-center justify-center p-4">
  <div class="max-w-md w-full bg-slate-900 border border-amber-500/40 rounded-3xl p-6 text-center space-y-4">
    <div class="text-4xl">⚠️</div>
    <h1 class="text-xl font-bold text-white">Invalid or Blocked Email</h1>
    <p class="text-sm text-slate-300">The email address <code>{html.escape(email_param)}</code> is either generic, an automated support desk, or invalid.</p>
    <a href="/" class="inline-block px-4 py-2 bg-indigo-600 rounded-xl text-white font-semibold text-xs">Return to Dashboard</a>
  </div>
</body>
</html>"""
                err_bytes = err_html.encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(err_bytes)))
                self.end_headers()
                self.wfile.write(err_bytes)
                return

            # Clean company name so we avoid "Dear Hiring Team at Hiring Team"
            c_clean = clean_company_name(comp)
            clean_comp = "your organization" if (not comp or c_clean in GENERIC_COMPANIES) else comp

            from application_service import send_once
            from job_identity import job_key
            if job_id.startswith(('https://', 'http://')):
                job_id = job_key(title, comp, job_id)
                from job_identity import job_key
                if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                    job_id = job_key(link=job_id)
            record = load_history_raw().get('shown_jobs', {}).get(job_id)
            if not record:
                self.reply(400, 'Unknown job. Open this action from the current dashboard.')
                return
            title, clean_comp = record['title'], record['company']
            custom_pitch = pitch or 'Please consider my attached resume for this position.'
            sent, reason = send_once(job_id, valid_email, title, clean_comp, custom_pitch, send_application_email)
            if reason == 'Application already sent or awaiting delivery reconciliation':
                self.reply(409, reason)
                return
            now_str = datetime.now().strftime('%d %b %Y, %I:%M %p')
            if sent:
                # Render HTML success card
                html_resp = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>📧 Cold Email Dispatched | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>body {{ font-family: 'Plus Jakarta Sans', sans-serif; background-color: #030712; color: #f1f5f9; }}</style>
</head>
<body class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-slate-950 via-slate-900 to-emerald-950/40">
  <div class="max-w-md w-full bg-slate-900/95 border border-emerald-500/40 rounded-3xl p-6 sm:p-8 shadow-2xl backdrop-blur-xl text-center space-y-5">
    <div class="w-16 h-16 sm:w-20 sm:h-20 mx-auto rounded-2xl bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center text-emerald-400 text-3xl sm:text-4xl shadow-lg shadow-emerald-500/10">
      📧
    </div>
    <div class="space-y-1.5">
      <span class="inline-block px-3 py-1 rounded-full text-xs font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
        COLD EMAIL SENT • PDF ATTACHED
      </span>
      <h1 class="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
        Cold Email Dispatched!
      </h1>
      <p class="text-xs sm:text-sm text-slate-300">
        Your tailored pitch and Resume PDF were dispatched to recruiter.
      </p>
    </div>
    <div class="bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-left space-y-2">
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Recruiter</div>
        <div class="text-sm font-bold text-emerald-400 truncate font-mono">{html.escape(valid_email)}</div>
      </div>
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Role & Company</div>
        <div class="text-xs font-semibold text-slate-200 truncate">{html.escape(title)} at {html.escape(clean_comp)}</div>
      </div>
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Time</div>
        <div class="text-xs text-slate-400">{now_str}</div>
      </div>
    </div>
    <div class="space-y-2 pt-1">
      <a href="/" class="w-full inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-500 hover:to-indigo-400 text-white font-bold text-xs shadow-lg shadow-indigo-600/25 transition active:scale-[0.98]">
        📊 Open Live Analytics Dashboard
      </a>
    </div>
    <div class="text-[11px] text-slate-500">Stephen's AI Job Hunter • Automated Dispatch</div>
  </div>
</body>
</html>"""
                resp_bytes = html_resp.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(resp_bytes)))
                self.end_headers()
                self.wfile.write(resp_bytes)
                return
            else:
                mailto_url = f"mailto:{urllib.parse.quote(valid_email)}?subject={urllib.parse.quote(f'Application: {title} - Stephen Paul R')}&body={urllib.parse.quote(custom_pitch)}"
                fail_html = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>⚠️ Email Dispatch Failed | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>body {{ font-family: sans-serif; background-color: #030712; color: #f1f5f9; }}</style>
</head>
<body class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-slate-950 via-slate-900 to-rose-950/40">
  <div class="max-w-md w-full bg-slate-900/95 border border-rose-500/40 rounded-3xl p-6 sm:p-8 shadow-2xl text-center space-y-5">
    <div class="text-4xl">⚠️</div>
    <h1 class="text-xl sm:text-2xl font-extrabold text-white">Email Dispatch Failed</h1>
    <p class="text-xs sm:text-sm text-slate-300">Could not dispatch automatic email ({html.escape(str(reason))}).</p>
    <div class="bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-left space-y-2">
      <div class="text-xs font-mono text-slate-300">Recipient: {html.escape(valid_email)}</div>
      <div class="text-xs text-slate-400">Role: {html.escape(title)} at {html.escape(clean_comp)}</div>
    </div>
    <div class="space-y-2 pt-2">
      <a href="{mailto_url}" class="w-full inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs shadow-lg transition">
        ✉️ Email Recruiter Directly in Mail App
      </a>
      <a href="/" class="w-full inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs transition">
        Return to Dashboard
      </a>
    </div>
  </div>
</body>
</html>"""
                resp_bytes = fail_html.encode("utf-8")
                self.send_response(500)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(resp_bytes)))
                self.end_headers()
                self.wfile.write(resp_bytes)
                return

        elif path == "/api/quick-applied":
            qs = urllib.parse.parse_qs(parsed.query)
            job_id = qs.get("id", [""])[0]
            from job_identity import job_key
            if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                job_id = job_key(link=job_id)
            title = qs.get("title", [""])[0]
            comp = qs.get("comp", [""])[0]

            if not job_id and not title:
                self.send_error(400, "Missing job id or title")
                return

            raw_data = load_history_raw()
            tracker = raw_data.setdefault("job_tracker", {})

            now_iso = datetime.now().isoformat()
            now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
            notes_text = f"Marked as applied via Telegram quick button on {now_str}"

            # 1. Update by job_id
            if job_id:
                existing = tracker.get(job_id, {})
                existing["status"] = "applied"
                existing["notes"] = notes_text
                existing["updated_at"] = now_iso
                tracker[job_id] = existing

            # 2. Update canonical key title__company so it matches regardless of URL variation
            if title and comp:
                combo_key = f"{title.lower()}__{comp.lower()}"
                combo_existing = tracker.get(combo_key, {})
                combo_existing["status"] = "applied"
                combo_existing["notes"] = notes_text
                combo_existing["updated_at"] = now_iso
                tracker[combo_key] = combo_existing

            save_history_raw(raw_data)
            auto_commit_push_history()

            # Return JSON if requested
            accept_header = self.headers.get("Accept", "")
            if "application/json" in accept_header:
                resp = json.dumps({
                    "success": True,
                    "id": job_id,
                    "title": title,
                    "company": comp,
                    "status": "applied",
                    "updated_at": now_iso
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            # Render responsive, dark-mode mobile confirmation card
            job_title_display = title or "Target Job Opening"
            comp_display = comp or "Hiring Company"
            view_job_btn = f'<a href="{job_id}" target="_blank" rel="noopener noreferrer" class="w-full inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white font-semibold text-xs border border-slate-700/60 transition">🌐 View Job Posting</a>' if (job_id and job_id.startswith('http')) else ''

            html_page = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>✅ Application Logged | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
  <style>
    body {{
      font-family: 'Plus Jakarta Sans', sans-serif;
      background-color: #030712;
      color: #f1f5f9;
    }}
  </style>
</head>
<body class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-slate-950 via-slate-900 to-indigo-950/40">
  <div class="max-w-md w-full bg-slate-900/95 border border-emerald-500/40 rounded-3xl p-6 sm:p-8 shadow-2xl backdrop-blur-xl text-center space-y-6">
    <div class="w-16 h-16 sm:w-20 sm:h-20 mx-auto rounded-2xl bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center text-emerald-400 text-3xl sm:text-4xl shadow-lg shadow-emerald-500/10">
      ✅
    </div>

    <div class="space-y-2">
      <span class="inline-block px-3 py-1 rounded-full text-xs font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
        STATUS UPDATED • APPLIED
      </span>
      <h1 class="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
        Marked as Applied!
      </h1>
      <p class="text-xs sm:text-sm text-slate-300">
        Your application status was recorded and synchronized to your live cloud analytics dashboard.
      </p>
    </div>

    <div class="bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-left space-y-2.5">
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Role Title</div>
        <div class="text-sm font-bold text-white truncate">{html.escape(str(job_title_display))}</div>
      </div>
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Company</div>
        <div class="text-xs font-semibold text-indigo-300 truncate">{html.escape(str(comp_display))}</div>
      </div>
      <div class="pt-2 border-t border-slate-800/80 flex items-center justify-between text-[11px] text-slate-400">
        <span>Logged At:</span>
        <span class="font-mono text-emerald-400">{now_str}</span>
      </div>
    </div>

    <div class="space-y-2.5 pt-2">
      <a href="/" class="w-full inline-flex items-center justify-center gap-2 px-5 py-3.5 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-500 hover:to-indigo-400 text-white font-bold text-sm shadow-lg shadow-indigo-600/25 transition active:scale-[0.98]">
        📊 Open Live Analytics Dashboard
      </a>
      {view_job_btn}
    </div>

    <div class="text-[11px] text-slate-500">
      Stephen's AI Job Hunter • Cloud Sync Active
    </div>
  </div>
</body>
</html>
"""
            page_bytes = html_page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page_bytes)))
            self.end_headers()
            self.wfile.write(page_bytes)
            return

        elif path in ["/reject", "/api/quick-reject"]:
            qs = urllib.parse.parse_qs(parsed.query)
            job_id = qs.get("id", [""])[0]
            from job_identity import job_key
            if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                job_id = job_key(link=job_id)
            title = qs.get("title", [""])[0]
            comp = qs.get("comp", [""])[0]
            reason = qs.get("reason", [""])[0].strip()
            block_type = qs.get("type", ["role"])[0].strip()
            track = qs.get("track", ["engineering"])[0].strip()

            # If reason is already provided in query parameters, process it immediately!
            if reason:
                now_iso = datetime.now().isoformat()
                now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
                raw_data = load_history_raw()
                tracker = raw_data.setdefault("job_tracker", {})
                adaptive = raw_data.setdefault("adaptive_feedback", {
                    "blocked_companies": [],
                    "blocked_titles": [],
                    "blocked_keywords": [],
                    "rules": []
                })

                # 1. Update tracker
                notes_text = f"🚫 Disliked & Rejected via Telegram on {now_str}: {reason}"
                if job_id:
                    existing = tracker.get(job_id, {})
                    existing["status"] = "flagged"
                    existing["flag_reason"] = reason
                    existing["flag_rule_type"] = block_type
                    existing["track"] = track
                    existing["notes"] = notes_text
                    existing["updated_at"] = now_iso
                    tracker[job_id] = existing

                if title and comp:
                    combo_key = f"{title.lower()}__{comp.lower()}"
                    combo_existing = tracker.get(combo_key, {})
                    combo_existing["status"] = "flagged"
                    combo_existing["flag_reason"] = reason
                    combo_existing["flag_rule_type"] = block_type
                    combo_existing["track"] = track
                    combo_existing["notes"] = notes_text
                    combo_existing["updated_at"] = now_iso
                    tracker[combo_key] = combo_existing

                # 2. Add adaptive rule if block_type is role or company
                if block_type == "company" and comp:
                    comps = adaptive.setdefault("blocked_companies", [])
                    if comp not in comps:
                        comps.append(comp)
                    rule_pattern = comp
                elif block_type == "role" and title:
                    titles = adaptive.setdefault("blocked_titles", [])
                    if title not in titles:
                        titles.append(title)
                    rule_pattern = title
                else:
                    rule_pattern = title or comp or "Rejected opening"

                if block_type in ["role", "company"]:
                    import time
                    rule_id = f"rule_{int(time.time())}_{abs(hash(rule_pattern))%10000}"
                    adaptive.setdefault("rules", []).append({
                        "id": rule_id,
                        "type": block_type,
                        "pattern": rule_pattern,
                        "reason": reason,
                        "track": track,
                        "track": payload.get("track") or raw_data.get("shown_jobs", {}).get(job_id, {}).get("track", "all"),
                    "source_job_id": job_id or "",
                        "source_title": title,
                        "source_company": comp,
                        "created_at": now_iso
                    })

                save_history_raw(raw_data)
                import threading
                threading.Thread(target=auto_commit_push_history, daemon=True).start()

                # 3. Send Telegram confirmation message
                threading.Thread(target=send_telegram_rejection_notification, args=(title, comp, reason, block_type, track), daemon=True).start()

                html_success = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🚫 Job Rejected | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>body {{ font-family: 'Plus Jakarta Sans', sans-serif; background-color: #030712; color: #f1f5f9; }}</style>
</head>
<body class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-slate-950 via-slate-900 to-rose-950/40">
  <div class="max-w-md w-full bg-slate-900/95 border border-rose-500/40 rounded-3xl p-6 sm:p-8 shadow-2xl backdrop-blur-xl text-center space-y-5">
    <div class="w-16 h-16 sm:w-20 sm:h-20 mx-auto rounded-2xl bg-rose-500/20 border border-rose-500/40 flex items-center justify-center text-rose-400 text-3xl sm:text-4xl shadow-lg shadow-rose-500/10">
      🚫
    </div>
    <div class="space-y-1.5">
      <span class="inline-block px-3 py-1 rounded-full text-xs font-bold bg-rose-500/15 text-rose-400 border border-rose-500/30">
        REJECTED & BLOCKED
      </span>
      <h1 class="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
        Feedback Recorded!
      </h1>
      <p class="text-xs sm:text-sm text-slate-300">
        Sent confirmation to your Telegram. AI Hunter will automatically filter out future matches.
      </p>
    </div>
    <div class="bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-left space-y-2">
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Role</div>
        <div class="text-sm font-bold text-white truncate">{html.escape(str(title or 'Target Job'))}</div>
      </div>
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Company</div>
        <div class="text-xs font-semibold text-rose-300 truncate">{html.escape(str(comp or 'Target Company'))}</div>
      </div>
      <div class="pt-2 border-t border-slate-800/80">
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Reason</div>
        <div class="text-xs text-slate-200 italic">"{html.escape(str(reason))}"</div>
      </div>
    </div>
    <div class="space-y-2 pt-1">
      <a href="/" class="w-full inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-500 hover:to-indigo-400 text-white font-bold text-xs shadow-lg shadow-indigo-600/25 transition active:scale-[0.98]">
        📊 Open Live Analytics Dashboard
      </a>
    </div>
    <div class="text-[11px] text-slate-500">Stephen's AI Job Hunter • Telegram Sync Active</div>
  </div>
</body>
</html>"""
                page_bytes = html_success.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page_bytes)))
                self.end_headers()
                self.wfile.write(page_bytes)
                return

            # If reason is NOT provided, show the interactive Reject & Tell Reason screen!
            job_title_display = title or "Target Job Opening"
            comp_display = comp or "Hiring Company"
            escaped_id = urllib.parse.quote(job_id)
            escaped_title = urllib.parse.quote(title)
            escaped_comp = urllib.parse.quote(comp)

            html_form = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🚫 Reject Job & Tell Reason | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>
    body {{ font-family: 'Plus Jakarta Sans', sans-serif; background-color: #030712; color: #f1f5f9; }}
    .reason-btn.active {{
      background-color: rgba(244, 63, 94, 0.25) !important;
      border-color: #f43f5e !important;
      color: #ffffff !important;
    }}
  </style>
</head>
<body class="min-h-screen flex items-center justify-center p-3 sm:p-4 bg-gradient-to-b from-slate-950 via-slate-900 to-rose-950/40">
  <div class="max-w-md w-full bg-slate-900/95 border border-rose-500/40 rounded-3xl p-5 sm:p-7 shadow-2xl backdrop-blur-xl space-y-4">
    
    <div class="text-center space-y-1">
      <div class="w-12 h-12 mx-auto rounded-2xl bg-rose-500/20 border border-rose-500/40 flex items-center justify-center text-rose-400 text-2xl shadow-lg shadow-rose-500/10">
        🚫
      </div>
      <h1 class="text-lg sm:text-xl font-extrabold text-white tracking-tight">
        Reject Job & Tell Reason
      </h1>
      <p class="text-xs text-slate-400">
        Teach AI Hunter why you dislike this role. A confirmation will be sent to your Telegram.
      </p>
    </div>

    <!-- Job Info Pill -->
    <div class="bg-slate-950/80 border border-slate-800 rounded-2xl p-3.5 space-y-1 text-left">
      <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Opening</div>
      <div class="text-sm font-bold text-white truncate">{html.escape(str(job_title_display))}</div>
      <div class="text-xs font-semibold text-rose-300 truncate">🏢 {html.escape(str(comp_display))}</div>
    </div>

    <form method="POST" action="/api/reject-job" class="space-y-3.5">
      <input type="hidden" name="id" value="{escaped_id}">
      <input type="hidden" name="title" value="{escaped_title}">
      <input type="hidden" name="comp" value="{escaped_comp}">
      <input type="hidden" name="track" value="{html.escape(track)}">

      <!-- Quick 1-Tap Reasons -->
      <div>
        <label class="block text-[11px] uppercase font-bold text-slate-300 tracking-wider mb-1.5">
          Choose Reason:
        </label>
        <div class="grid grid-cols-2 gap-1.5 text-left">
          <button type="button" onclick="selectReason('🏛️ Academic / University Research', this)" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">🏛️ Academic / Research</button>
          <button type="button" onclick="selectReason('⚠️ Wrong Domain / Not CV & ML', this)" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">⚠️ Wrong Domain</button>
          <button type="button" onclick="selectReason('🚫 Requires 3+ YOE / Too Senior', this)" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">🚫 Too Senior (3+ YOE)</button>
          <button type="button" onclick="selectReason('🏢 Block Company Entirely', this); selectBlockType('company')" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">🏢 Block Company</button>
          <button type="button" onclick="selectReason('👨‍🏫 Trainer / Teaching Position', this)" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">👨‍🏫 Teaching/Trainer</button>
          <button type="button" onclick="selectReason('🤖 Hardware Robotics / Non-Vision', this)" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">🤖 Robotics Hardware</button>
          <button type="button" onclick="selectReason('💸 Low Quality / Unpaid Opening', this)" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">💸 Unpaid/Low Quality</button>
          <button type="button" onclick="selectReason('', this); document.getElementById('reasonInput').focus()" class="reason-btn px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-300 hover:text-white hover:border-slate-700 transition">✍️ Other (Custom)</button>
        </div>
      </div>

      <!-- Custom Reason Input -->
      <div>
        <label class="block text-[11px] uppercase font-bold text-slate-300 tracking-wider mb-1">
          Tell Detailed Reason (or edit above):
        </label>
        <textarea id="reasonInput" name="reason" rows="2" placeholder="Tell reason why you are rejecting this role..." required class="w-full bg-slate-950 border border-slate-700 rounded-xl p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-rose-500 font-sans resize-none"></textarea>
      </div>

      <!-- Block Scope -->
      <div>
        <label class="block text-[11px] uppercase font-bold text-slate-300 tracking-wider mb-1">
          Future Filter Action:
        </label>
        <select id="blockTypeSelect" name="type" class="w-full bg-slate-950 border border-slate-700 rounded-xl px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-rose-500">
          <option value="role" selected>🚫 Block future jobs with similar title pattern</option>
          <option value="company">🏢 Block this entire company permanently</option>
          <option value="single">🎯 Reject this single card only (do not block pattern)</option>
        </select>
      </div>

      <!-- Submit Button -->
      <button type="submit" class="w-full py-3 rounded-xl bg-gradient-to-r from-rose-600 to-red-600 hover:from-rose-500 hover:to-red-500 text-white font-bold text-xs shadow-lg shadow-rose-600/30 transition active:scale-[0.98] flex items-center justify-center gap-1.5">
        <span>🚫 Confirm Rejection & Alert Telegram</span>
      </button>

      <div class="text-center pt-1">
        <a href="/" class="text-[11px] text-slate-500 hover:text-slate-300 transition">Cancel & Return to Dashboard</a>
      </div>
    </form>

  </div>

  <script>
    function selectReason(text, btn) {{
      document.getElementById('reasonInput').value = text;
      document.querySelectorAll('.reason-btn').forEach(function(b) {{ b.classList.remove('active'); }});
      if (btn) btn.classList.add('active');
    }}
    function selectBlockType(val) {{
      document.getElementById('blockTypeSelect').value = val;
    }}
  </script>
</body>
</html>"""
            page_bytes = html_form.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page_bytes)))
            self.end_headers()
            self.wfile.write(page_bytes)
            return

        # Fallback to serving static files from web/
        return SimpleHTTPRequestHandler.do_GET(self)

    def handle_dashboard_post(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/track":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
                job_id = payload.get("id")
                from job_identity import job_key
                if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                    job_id = job_key(link=job_id)
                new_status = payload.get("status")
                from analytics import STATUSES
                if new_status is not None and new_status not in STATUSES:
                    self.send_error(400, 'Invalid status')
                    return
                notes = payload.get("notes")
                interview_date = payload.get("interview_date")

                if not job_id:
                    self.send_error(400, "Missing job id")
                    return

                raw_data = load_history_raw()
                tracker = raw_data.setdefault("job_tracker", {})

                existing = tracker.get(job_id, {})
                if new_status:
                    existing["status"] = new_status
                if notes is not None:
                    existing["notes"] = notes
                if interview_date is not None:
                    existing["interview_date"] = interview_date
                existing["updated_at"] = datetime.now().isoformat()

                tracker[job_id] = existing
                save_history_raw(raw_data)

                resp = json.dumps({"success": True, "updated": existing}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error saving track status: {e}")
                return

        elif path == "/api/feedback":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
                job_id = payload.get("id") or payload.get("job_id")
                from job_identity import job_key
                if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                    job_id = job_key(link=job_id)
                rule_type = payload.get("type", "role")  # 'role', 'company', 'keyword'
                pattern = (payload.get("pattern") or "").strip()
                reason = (payload.get("reason") or "Flagged by user").strip()
                title = payload.get("title", "")
                company = payload.get("company", "")

                if not pattern:
                    self.send_error(400, "Missing pattern for adaptive feedback")
                    return

                raw_data = load_history_raw()
                adaptive = raw_data.setdefault("adaptive_feedback", {
                    "blocked_companies": [],
                    "blocked_titles": [],
                    "blocked_keywords": [],
                    "rules": []
                })

                import time
                rule_id = f"rule_{int(time.time())}_{abs(hash(pattern))%10000}"
                new_rule = {
                    "id": rule_id,
                    "type": rule_type,
                    "pattern": pattern,
                    "reason": reason,
                    "track": payload.get("track") or raw_data.get("shown_jobs", {}).get(job_id, {}).get("track", "all"),
                    "source_job_id": job_id or "",
                    "source_title": title,
                    "source_company": company,
                    "created_at": datetime.now().isoformat()
                }
                adaptive.setdefault("rules", []).append(new_rule)

                # Mark specific job in tracker if provided
                if job_id:
                    tracker = raw_data.setdefault("job_tracker", {})
                    track_rec = tracker.get(job_id, {})
                    track_rec["status"] = "flagged"
                    track_rec["flag_reason"] = reason
                    track_rec["flag_rule_type"] = rule_type
                    track_rec["notes"] = f"🚫 Disliked & Blocked ({rule_type}): {reason}"
                    track_rec["updated_at"] = datetime.now().isoformat()
                    tracker[job_id] = track_rec

                save_history_raw(raw_data)

                # Synchronize git in background
                import threading
                threading.Thread(target=auto_commit_push_history, daemon=True).start()

                resp = json.dumps({"success": True, "rule": new_rule, "message": f"Rule '{pattern}' saved & will block future matches!"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error saving adaptive feedback: {e}")
                return

        elif path == "/api/feedback/delete":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
                rule_id = payload.get("id") or payload.get("rule_id")
                pattern = payload.get("pattern")
                rule_type = payload.get("type")

                raw_data = load_history_raw()
                adaptive = raw_data.setdefault("adaptive_feedback", {
                    "blocked_companies": [],
                    "blocked_titles": [],
                    "blocked_keywords": [],
                    "rules": []
                })

                rules = adaptive.get("rules", [])
                if not rule_id:
                    self.send_error(400, 'A rule ID is required')
                    return
                adaptive["rules"] = [r for r in rules if r.get("id") != rule_id]

                if pattern:
                    p_low = pattern.lower().strip()
                    if rule_type == "company" or not rule_type:
                        adaptive["blocked_companies"] = [c for c in adaptive.get("blocked_companies", []) if c.lower().strip() != p_low]
                    if rule_type == "role" or not rule_type:
                        adaptive["blocked_titles"] = [t for t in adaptive.get("blocked_titles", []) if t.lower().strip() != p_low]
                    if rule_type == "keyword" or not rule_type:
                        adaptive["blocked_keywords"] = [k for k in adaptive.get("blocked_keywords", []) if k.lower().strip() != p_low]

                save_history_raw(raw_data)

                import threading
                threading.Thread(target=auto_commit_push_history, daemon=True).start()

                resp = json.dumps({"success": True, "message": "Rule unblocked successfully"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error deleting adaptive rule: {e}")
                return

        elif path == "/api/check_replies":
            try:
                from email_reply_checker import check_for_recruiter_replies
                result = check_for_recruiter_replies(send_telegram=True)
                if result.get("new_replies", 0) > 0:
                    import threading
                    threading.Thread(target=auto_commit_push_history, daemon=True).start()
                resp = json.dumps({"success": True, "result": result}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error checking email replies: {e}")
                return

        elif path == "/api/sync":
            # Pull latest git state from origin/main
            try:
                success, output = safe_git_pull_rebase()
                resp = json.dumps({"success": success, "output": output}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Git pull error: {e}")
                return

        elif path == "/api/resume/analyze-ats":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
                job_desc = payload.get("job_description", "")
                job_title = payload.get("job_title", "")
                company = payload.get("company", "")
                resume_data = payload.get("resume_data") or BASE_STRUCTURED_RESUME

                analysis = analyze_ats_fit(job_desc, resume_data, job_title, company)
                resp = json.dumps(analysis).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error analyzing ATS fit: {e}")
                return

        elif path == "/api/resume/suggest-paragraph":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
                section_id = payload.get("section_id", "bullet")
                current_text = payload.get("current_text", "")
                target_keywords = payload.get("target_keywords", [])
                job_title = payload.get("job_title", "")
                company = payload.get("company", "")
                job_description = payload.get("job_description", "")
                custom_instruction = payload.get("custom_instruction", "")

                result = suggest_tailored_paragraph(
                    section_id=section_id,
                    current_text=current_text,
                    target_keywords=target_keywords,
                    job_title=job_title,
                    company=company,
                    job_description=job_description,
                    custom_instruction=custom_instruction
                )
                resp = json.dumps(result).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error generating paragraph suggestion: {e}")
                return

        elif path == "/api/resume/save-tailored":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
                job_id = payload.get("job_id") or f"custom_{int(time.time())}"
                company = payload.get("company", "Target Company")
                title = payload.get("title", "Target Role")
                resume_data = payload.get("resume_data")
                ats_score = payload.get("ats_score", 0)

                if not resume_data:
                    self.send_error(400, "Missing resume_data")
                    return

                raw_data = load_history_raw()
                tailored = raw_data.setdefault("tailored_resumes", {})
                now_iso = datetime.now().isoformat()
                tailored[job_id] = {
                    "job_id": job_id,
                    "company": company,
                    "title": title,
                    "resume_data": resume_data,
                    "ats_score": ats_score,
                    "updated_at": now_iso
                }
                save_history_raw(raw_data)

                # Push to git in background
                import threading
                threading.Thread(target=auto_commit_push_history, daemon=True).start()

                resp = json.dumps({"success": True, "job_id": job_id, "updated_at": now_iso}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            except Exception as e:
                self.send_error(500, f"Error saving tailored resume: {e}")
                return

        elif path in ["/api/reject-job", "/api/quick-reject"]:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            
            content_type = self.headers.get("Content-Type", "")
            if "application/json" in content_type:
                try:
                    payload = json.loads(body)
                except Exception:
                    payload = {}
            else:
                parsed_form = urllib.parse.parse_qs(body)
                payload = {
                    "id": parsed_form.get("id", [""])[0],
                    "title": parsed_form.get("title", [""])[0],
                    "comp": parsed_form.get("comp", [""])[0],
                    "reason": parsed_form.get("reason", [""])[0],
                    "type": parsed_form.get("type", ["role"])[0],
                    "track": parsed_form.get("track", ["engineering"])[0]
                }

            job_id = urllib.parse.unquote(payload.get("id") or payload.get("job_id") or "")
            from job_identity import job_key
            if isinstance(job_id, str) and job_id.startswith(('https://','http://')):
                job_id = job_key(link=job_id)
            title = urllib.parse.unquote(payload.get("title") or "")
            comp = urllib.parse.unquote(payload.get("comp") or payload.get("company") or "")
            reason = (payload.get("reason") or "Disliked by candidate").strip()
            block_type = (payload.get("type") or "role").strip()
            track = (payload.get("track") or "engineering").strip()

            now_iso = datetime.now().isoformat()
            now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
            raw_data = load_history_raw()
            from feedback import reject_job
            try:
                reject_job(raw_data, job_id, title, comp, reason, block_type, track)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return

            save_history_raw(raw_data)
            import threading
            threading.Thread(target=auto_commit_push_history, daemon=True).start()

            # 3. Send Telegram confirmation message
            threading.Thread(target=send_telegram_rejection_notification, args=(title, comp, reason, block_type, track), daemon=True).start()

            # Return JSON if requested
            accept_header = self.headers.get("Accept", "")
            if "application/json" in accept_header or "application/json" in content_type:
                resp = json.dumps({
                    "success": True,
                    "job_id": job_id,
                    "title": title,
                    "company": comp,
                    "reason": reason,
                    "status": "flagged",
                    "updated_at": now_iso
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            # Render HTML confirmation
            html_success = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<script src="/auth.js" defer></script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🚫 Job Rejected | Stephen's Job Hunter</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>body {{ font-family: 'Plus Jakarta Sans', sans-serif; background-color: #030712; color: #f1f5f9; }}</style>
</head>
<body class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-slate-950 via-slate-900 to-rose-950/40">
  <div class="max-w-md w-full bg-slate-900/95 border border-rose-500/40 rounded-3xl p-6 sm:p-8 shadow-2xl backdrop-blur-xl text-center space-y-5">
    <div class="w-16 h-16 sm:w-20 sm:h-20 mx-auto rounded-2xl bg-rose-500/20 border border-rose-500/40 flex items-center justify-center text-rose-400 text-3xl sm:text-4xl shadow-lg shadow-rose-500/10">
      🚫
    </div>
    <div class="space-y-1.5">
      <span class="inline-block px-3 py-1 rounded-full text-xs font-bold bg-rose-500/15 text-rose-400 border border-rose-500/30">
        REJECTED & BLOCKED
      </span>
      <h1 class="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
        Feedback Recorded!
      </h1>
      <p class="text-xs sm:text-sm text-slate-300">
        Sent confirmation to your Telegram. AI Hunter will automatically filter out future matches.
      </p>
    </div>
    <div class="bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-left space-y-2">
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Role</div>
        <div class="text-sm font-bold text-white truncate">{html.escape(str(title or 'Target Job'))}</div>
      </div>
      <div>
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Company</div>
        <div class="text-xs font-semibold text-rose-300 truncate">{html.escape(str(comp or 'Target Company'))}</div>
      </div>
      <div class="pt-2 border-t border-slate-800/80">
        <div class="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Reason</div>
        <div class="text-xs text-slate-200 italic">"{html.escape(str(reason))}"</div>
      </div>
    </div>
    <div class="space-y-2 pt-1">
      <a href="/" class="w-full inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-500 hover:to-indigo-400 text-white font-bold text-xs shadow-lg shadow-indigo-600/25 transition active:scale-[0.98]">
        📊 Open Live Analytics Dashboard
      </a>
    </div>
    <div class="text-[11px] text-slate-500">Stephen's AI Job Hunter • Telegram Sync Active</div>
  </div>
</body>
</html>"""
            page_bytes = html_success.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page_bytes)))
            self.end_headers()
            self.wfile.write(page_bytes)
            return

        self.send_error(404, "Not Found")







def background_email_reply_worker():
    """Periodically check inbox for recruiter responses every 10 minutes."""
    import time
    while True:
        try:
            time.sleep(600)  # every 10 minutes
            from email_reply_checker import check_for_recruiter_replies
            res = check_for_recruiter_replies(send_telegram=True)
            if res.get("new_replies", 0) > 0:
                print(f"[{datetime.now().strftime('%H:%M:%S')}] 📬 Found {res['new_replies']} new recruiter replies! Alerted on Telegram & synced.")
                auto_commit_push_history()
        except Exception as e:
            pass

def run_server():
    """Start threaded server, launch auto-sync thread, and print access URLs."""
    DashboardHandler.auth = AuthStore()
    load_history_raw()
    local_ip = get_local_ip()
    server_address = ('0.0.0.0', PORT)
    httpd = ThreadedHTTPServer(server_address, DashboardHandler)

    import threading

    # Launch background email reply checker worker
    reply_thread = threading.Thread(target=background_email_reply_worker, daemon=True)
    reply_thread.start()

    print("\n" + "="*70)
    print("      🚀 STEPHEN'S AI JOB HUNTER - ANALYTICAL DASHBOARD SERVER")
    print("="*70)
    print(f"  💻 Laptop Access  : http://localhost:{PORT}")
    print(f"  📱 Phone Access   : http://{local_ip}:{PORT}")
    print("="*70)
    print("  Shared database: workers and dashboard read current records directly")
    print("  ✓ Press Ctrl+C in this terminal anytime to stop the server.")
    print("="*70 + "\n")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n🛑 Shutting down dashboard server cleanly...")
        httpd.server_close()
        sys.exit(0)

if __name__ == "__main__":
    run_server()

