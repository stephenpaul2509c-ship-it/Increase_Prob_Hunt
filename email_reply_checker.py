import os
import sys
import re
import json
import imaplib
import email
from email.header import decode_header
from datetime import datetime, timedelta
from dotenv import load_dotenv
import requests
from utils import atomic_write_json, GENERIC_COMPANIES, clean_company_name

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv()

SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
HISTORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "applied_history.json")





def decode_mime_words(raw_header):
    """Safely decode encoded email header string (UTF-8, ISO-8859, etc.)."""
    if not raw_header:
        return ""
    decoded_fragments = decode_header(raw_header)
    result = []
    for frag, enc in decoded_fragments:
        if isinstance(frag, bytes):
            try:
                result.append(frag.decode(enc or "utf-8", errors="replace"))
            except Exception:
                result.append(frag.decode("latin1", errors="replace"))
        else:
            result.append(str(frag))
    return "".join(result)


def extract_email_address(raw_from):
    """Extract clean lowercase email address from From header like 'Jane Doe <jane@corp.com>'."""
    if not raw_from:
        return ""
    match = re.search(r'<([^>]+)>', raw_from)
    if match:
        return match.group(1).strip().lower()
    match2 = re.search(r'[\w\.-]+@[\w\.-]+', raw_from)
    if match2:
        return match2.group(0).strip().lower()
    return raw_from.strip().lower()


import html

def clean_body_text(msg):
    """Extract plain text or HTML body from email message, stripping quotes and tags."""
    body_text = ""
    try:
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                cdispo = str(part.get("Content-Disposition", ""))
                if "attachment" in cdispo:
                    continue
                if ctype == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        body_text = payload.decode(charset, errors="replace")
                        break
                elif ctype == "text/html" and not body_text:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        raw_html = payload.decode(charset, errors="replace")
                        clean_html = re.sub(r'<style[^>]*>.*?</style>', '', raw_html, flags=re.DOTALL)
                        clean_html = re.sub(r'<script[^>]*>.*?</script>', '', clean_html, flags=re.DOTALL)
                        clean_html = re.sub(r'<[^>]+>', ' ', clean_html)
                        body_text = clean_html
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                body_text = payload.decode(charset, errors="replace")
    except Exception as e:
        body_text = f"Error reading email body: {e}"

    # Strip quoted reply chains (e.g. "On Oct 10 ... wrote:", "> ", etc.)
    lines = body_text.splitlines()
    cleaned_lines = []
    for line in lines:
        stripped = line.strip()
        if re.match(r'^-{3,}.*Original Message.*-{3,}', stripped, re.IGNORECASE):
            break
        if re.search(r'On\s+.*(?:wrote:|wrote\s*$)', stripped, re.IGNORECASE) or re.search(r'On\s+.*\d{4}.*@', stripped, re.IGNORECASE):
            break
        if re.match(r'^From:\s+.*Stephen Paul.*', stripped, re.IGNORECASE):
            break
        if stripped.startswith(">"):
            continue
        cleaned_lines.append(line)

    full_text = "\n".join(cleaned_lines).strip()
    full_text = re.sub(r'\n{3,}', '\n\n', full_text)

    # Make compact snippet (first 350 chars)
    snippet = " ".join(full_text.split())[:350]
    return full_text, snippet


def send_telegram_reply_alert(company, role, sender_email, snippet, reply_date=""):
    """Notify Stephen instantly on Telegram when a recruiter replies."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    safe_company = html.escape(str(company))
    safe_role = html.escape(str(role))
    safe_sender = html.escape(str(sender_email))
    safe_date = html.escape(str(reply_date or "Just now"))
    safe_snippet = html.escape(str(snippet))

    text = (
        f"🎉 <b>RECRUITER REPLY RECEIVED!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏢 <b>Company:</b> {safe_company}\n"
        f"💼 <b>Role:</b> {safe_role}\n"
        f"📧 <b>From:</b> <code>{safe_sender}</code>\n"
        f"⏰ <b>Received:</b> {safe_date}\n\n"
        f"💬 <b>Recruiter's Message:</b>\n"
        f"<i>\"{safe_snippet}\"</i>\n\n"
        f"✨ <i>Updated live in your Analytics Dashboard as 🟢 Recruiter Replied!</i>"
    )
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        resp = requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"}, timeout=12)
        if resp.status_code == 200:
            print(f"🚀 Telegram alert delivered to Stephen for {safe_company}!")
        else:
            print(f"⚠️ Telegram alert failed ({resp.status_code}): {resp.text}")
    except Exception as e:
        print(f"⚠️ Telegram alert network error: {e}")


def check_for_recruiter_replies(send_telegram=True):
    from reply_service import check_replies
    return check_replies(send_telegram)


if __name__ == "__main__":
    print("📬 Checking Gmail inbox for recruiter replies...")
    res = check_for_recruiter_replies(send_telegram=False)
    print(json.dumps(res, indent=2))

