import os
import re
import sys
import time
import json
import threading
import requests
from datetime import datetime
from dotenv import load_dotenv
from hunter import run_hunt, validate_env
from utils import atomic_write_json

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_ANNOTATION_BOT_TOKEN = os.getenv("TELEGRAM_ANNOTATION_BOT_TOKEN")
TELEGRAM_ANNOTATION_CHAT_ID = os.getenv("TELEGRAM_ANNOTATION_CHAT_ID") or TELEGRAM_CHAT_ID

RENDER_API_BASE = os.getenv("RENDER_API_BASE", "https://ai-job-hunter-ohij.onrender.com")
HISTORY_FILE = "applied_history.json"
_HUNT_LOCK = threading.Lock()

def send_reply(chat_id, text, bot_token=None):
    """Send an immediate confirmation text to the user via the appropriate bot."""
    token = bot_token or TELEGRAM_BOT_TOKEN
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"Error sending reply: {e}")

def extract_job_from_card(card_text):
    """Extract role title, company name, and job identifier from card text."""
    if not card_text:
        return None, None, None

    title = None
    company = None
    job_url = None

    # Match Title
    m_title = re.search(r'(?:MATCH\s*[•—:]|Role:\s*)\s*<b>?([^<\n\r]+)', card_text, re.IGNORECASE)
    if m_title:
        title = m_title.group(1).strip()

    # Match Company
    m_comp = re.search(r'(?:🏢|Company:\s*)\s*<b>?([^<\n\r]+)', card_text, re.IGNORECASE)
    if m_comp:
        company = m_comp.group(1).strip()

    # Match Job Link
    urls = re.findall(r'https?://[^\s<>"\'\)]+', card_text)
    for u in urls:
        if "onrender.com" not in u and "google.com" not in u and "t.me" not in u and "linkedin.com/search" not in u:
            job_url = u
            break

    return title, company, job_url

def get_latest_shown_job(track='engineering'):
    from storage import load_history
    jobs = [(k,v) for k,v in load_history()['shown_jobs'].items() if v.get('track','engineering') == track]
    if not jobs:
        return None
    key, value = max(jobs, key=lambda item:item[1].get('shown_at',''))
    return {**value, 'id':key, 'link':value.get('link','')}

def record_rejection_in_history(job_id, title, comp, reason, block_type='role', track='engineering'):
    from storage import Repository
    from feedback import reject_job
    from job_identity import job_key
    ident = job_key(title, comp, job_id) if str(job_id).startswith(('http://','https://')) else job_id
    Repository().mutate(lambda history: reject_job(history, ident, title, comp, reason, block_type, track))

def _hunt_worker(target_chat_id, user_name, bot_token=None, track="engineering"):
    """Background worker executing run_hunt asynchronously to avoid blocking Telegram polling."""
    try:
        success = run_hunt(target_chat_id=target_chat_id, track=track)
        if not success:
            send_reply(target_chat_id, f"⚠️ No new openings matched in the {track} track. Try again later today!", bot_token=bot_token)
    except Exception as e:
        print(f"❌ Error during background hunt execution ({track}): {e}")
        send_reply(target_chat_id, f"⚠️ Error running {track} job hunt: {e}", bot_token=bot_token)
    finally:
        _HUNT_LOCK.release()

def listen_for_bot(bot_token, authorized_chat_id, track="engineering"):
    """Long-polling loop for an individual Telegram bot (Engineering or Annotation)."""
    track_label = "Data Annotation & AI Training" if track == "annotation" else "AI / ML Engineering"
    base_url = f"https://api.telegram.org/bot{bot_token}"
    print(f"🤖 [{track.upper()} BOT] Started listening for {track_label} commands...")

    last_update_id = 0

    while True:
        try:
            url = f"{base_url}/getUpdates?offset={last_update_id}&timeout=25"
            response = requests.get(url, timeout=30)
            data = response.json()

            if not data.get("ok"):
                time.sleep(2)
                continue

            for update in data.get("result", []):
                last_update_id = update["update_id"] + 1
                message = update.get("message", {})
                chat = message.get("chat", {})
                chat_id = str(chat.get("id", ""))
                raw_text = (message.get("text") or "").strip()
                text_low = raw_text.lower()

                if not raw_text:
                    continue

                # Strict Chat-ID Authentication
                if str(chat_id) != str(authorized_chat_id):
                    print(f"⛔ [{track.upper()} BOT] Unauthorized update from chat ID {chat_id} ignored (expected {authorized_chat_id}).")
                    continue

                user_name = chat.get("first_name", "Stephen")
                print(f"📩 [{track.upper()} BOT] Received message: '{raw_text}' from {user_name}")

                # 1. Trigger Live Hunt for this Track
                if text_low in ["hunt", "/hunt", "jobs", "/jobs"]:
                    if not _HUNT_LOCK.acquire(blocking=False):
                        send_reply(
                            chat_id,
                            f"⏳ <b>A Job Hunt is already running in the background!</b>\n"
                            f"Please wait a moment for the current search and scoring to complete.",
                            bot_token=bot_token
                        )
                    else:
                        send_reply(
                            chat_id,
                            f"🚀 <b>Live {track_label} Hunter triggered, {user_name}!</b>\n"
                            f"<i>Scanning live {track} openings in the background. Fresh cards will arrive shortly...</i>",
                            bot_token=bot_token
                        )
                        t = threading.Thread(target=_hunt_worker, args=(chat_id, user_name, bot_token, track), daemon=True)
                        t.start()

                # 2. Reject Job via Telegram Reply or /reject Command
                elif (
                    text_low.startswith("/reject") or
                    text_low.startswith("reject") or
                    text_low.startswith("/dislike") or
                    text_low.startswith("dislike") or
                    text_low.startswith("/block") or
                    text_low.startswith("block") or
                    message.get("reply_to_message")
                ):
                    reply_msg = message.get("reply_to_message")
                    reply_text = (reply_msg.get("text") or reply_msg.get("caption") or "") if reply_msg else ""

                    card_title, card_comp, card_url = extract_job_from_card(reply_text)
                    
                    if not card_title and not card_comp:
                        latest_job = get_latest_shown_job(track)
                        if latest_job:
                            card_title = latest_job.get("title", "")
                            card_comp = latest_job.get("company", "")
                            card_url = latest_job.get("link", "") or latest_job.get("id", "")

                    clean_reason = raw_text
                    for pfx in ["/reject", "reject:", "reject", "/dislike", "dislike:", "dislike", "/block", "block:", "block"]:
                        if clean_reason.lower().startswith(pfx):
                            clean_reason = clean_reason[len(pfx):].strip()
                            break
                    clean_reason = clean_reason.strip(" :-,\t\n")

                    if not clean_reason and not reply_msg:
                        send_reply(
                            chat_id,
                            f"💡 <b>How to Reject a {track_label} Job Card:</b>\n\n"
                            f"1️⃣ <b>1-Tap Web:</b> Tap <code>[ 🚫 Reject Job ]</code> button directly on the card.\n"
                            f"2️⃣ <b>Reply to Card:</b> Swipe reply to any job card and type your reason.\n"
                            f"3️⃣ <b>Command:</b> Type <code>/reject &lt;reason&gt;</code> to reject the latest role!",
                            bot_token=bot_token
                        )
                        continue

                    if not clean_reason:
                        clean_reason = "Disliked by candidate"

                    block_type = "company" if ("company" in text_low or "block company" in clean_reason.lower()) else "role"
                    scope_label = "🏢 Block entire company" if block_type == "company" else "🚫 Block matching title pattern"

                    job_id = card_url or f"{(card_title or 'job').lower()}__{(card_comp or 'comp').lower()}"

                    # Record rejection scoped to this track
                    record_rejection_in_history(job_id, card_title, card_comp, clean_reason, block_type, track=track)

                    send_reply(
                        chat_id,
                        f"🚫 <b>Job Rejected & Feedback Recorded!</b>\n"
                        f"━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🏷️ <b>Track:</b> {track_label}\n"
                        f"🎯 <b>Role:</b> {card_title or 'Target Opening'}\n"
                        f"🏢 <b>Company:</b> {card_comp or 'Target Company'}\n"
                        f"📝 <b>Reason:</b> <i>{clean_reason}</i>\n"
                        f"🛡️ <b>Action:</b> {scope_label}\n"
                        f"━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"✨ <i>AI Hunter learned your {track} preference, {user_name}! Future runs will filter out matching roles.</i>\n\n"
                        f"📊 <a href='{RENDER_API_BASE}'>Open Live Cloud Analytics Dashboard</a>",
                        bot_token=bot_token
                    )

                # 3. Help & Introduction
                elif text_low in ["/start", "hello", "hi", "/help"]:
                    if track == "annotation":
                        send_reply(
                            chat_id,
                            f"👋 <b>Hi {user_name}! I am your AI Data Annotation & RLHF Job Hunter Bot.</b>\n\n"
                            f"🎯 <b>Commands:</b>\n"
                            f"• <code>hunt</code> — Search fresh Data Annotation, RLHF & AI Training jobs\n"
                            f"• <code>/reject &lt;reason&gt;</code> — Reject role & teach AI your preferences\n"
                            f"• Reply to any job card with a reason to filter it out\n\n"
                            f"📊 <a href='{RENDER_API_BASE}'>View 24/7 Cloud Dashboard</a>",
                            bot_token=bot_token
                        )
                    else:
                        send_reply(
                            chat_id,
                            f"👋 <b>Hi {user_name}! I am your AI Job Hunter Bot.</b>\n\n"
                            f"🎯 <b>Commands:</b>\n"
                            f"• <code>hunt</code> — Instantly search & score fresh CV/ML/GeoAI jobs\n"
                            f"• <code>/reject &lt;reason&gt;</code> — Reject role & teach AI your preferences\n"
                            f"• Reply to any job card with a reason to filter it out\n\n"
                            f"📊 <a href='{RENDER_API_BASE}'>View 24/7 Cloud Dashboard</a>",
                            bot_token=bot_token
                        )

                else:
                    send_reply(
                        chat_id,
                        f"💡 Type <code>hunt</code> to search for live {track_label} jobs, or type <code>/reject &lt;reason&gt;</code> to filter roles!",
                        bot_token=bot_token
                    )

        except requests.exceptions.Timeout:
            continue
        except requests.exceptions.ConnectionError:
            time.sleep(3)
        except Exception as e:
            print(f"⚠️ Error in {track} listener loop: {e}")
            time.sleep(2)

def listen_for_messages():
    """Start listener threads for Engineering Bot and Annotation Bot concurrently."""
    validate_env()
    print("🤖 Launching Dual-Bot Listeners...")

    threads = []

    # 1. Spawn Engineering Bot thread
    t_eng = threading.Thread(
        target=listen_for_bot,
        args=(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, "engineering"),
        name="EngineeringBotThread",
        daemon=True
    )
    t_eng.start()
    threads.append(t_eng)
    print(f"✓ Engineering Bot listening on Chat ID {TELEGRAM_CHAT_ID}")

    # 2. Spawn Annotation Bot thread if configured
    if TELEGRAM_ANNOTATION_BOT_TOKEN:
        t_ann = threading.Thread(
            target=listen_for_bot,
            args=(TELEGRAM_ANNOTATION_BOT_TOKEN, TELEGRAM_ANNOTATION_CHAT_ID, "annotation"),
            name="AnnotationBotThread",
            daemon=True
        )
        t_ann.start()
        threads.append(t_ann)
        print(f"✓ Annotation Bot listening on Chat ID {TELEGRAM_ANNOTATION_CHAT_ID}")

    # Keep main thread alive
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping bot listeners.")

if __name__ == "__main__":
    listen_for_messages()
