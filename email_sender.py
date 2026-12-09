import os
import sys
import smtplib
import html
import ssl
from email.utils import make_msgid
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv()

SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
try:
    from resume_data import CANDIDATE_NAME as _CANDIDATE_NAME, CANDIDATE_PHONE as _CANDIDATE_PHONE, CANDIDATE_LOCATION as _CANDIDATE_LOCATION
except Exception:
    _CANDIDATE_NAME, _CANDIDATE_PHONE, _CANDIDATE_LOCATION = "Candidate", "", ""
SENDER_NAME = os.getenv("CANDIDATE_NAME") or _CANDIDATE_NAME
SENDER_PHONE = os.getenv("CANDIDATE_PHONE") or _CANDIDATE_PHONE
SENDER_LOCATION = os.getenv("CANDIDATE_LOCATION") or _CANDIDATE_LOCATION
PORTFOLIO_URL = "http://portfolio-stephen-d0cbd.web.app/"
GITHUB_URL = "https://github.com/stephenpaul2509c-ship-it"
LINKEDIN_URL = "https://linkedin.com/in/stephenpaul296103267"
DEFAULT_RESUME_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Stephen_Paul_R_Resume.pdf")

def send_application_email(recipient_email, job_title, company_name, custom_pitch, resume_path=None, message_id=None):
    """Automatically send a professional job application email with attached resume."""
    if resume_path is None:
        resume_path = DEFAULT_RESUME_PATH

    if not GMAIL_APP_PASSWORD or GMAIL_APP_PASSWORD == "your_gmail_app_password_here":
        print(f"  ℹ️ Auto-email skipped: GMAIL_APP_PASSWORD not set in .env")
        return False, "GMAIL_APP_PASSWORD not configured"

    from utils import extract_valid_recruiter_email
    if extract_valid_recruiter_email(recipient_email) != recipient_email or any(c in recipient_email + job_title for c in '\r\n'):
        return False, "Invalid recipient email"

    if not os.path.isfile(resume_path):
        return False, "Resume attachment is missing; email was not sent"

    subject = f"Application: {job_title} - Stephen Paul R (1 YOE | CV, ML & GenAI)"
    company_name, job_title = map(html.escape, (company_name, job_title))

    # HTML Email body
    body_html = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333333; line-height: 1.6;">
        <p>Dear Hiring Team at <strong>{company_name}</strong>,</p>

        <p>I'm Stephen Paul, a 2025 B.Tech graduate in AI &amp; Data Science, currently working as a GeoAI Engineer at Geosavvy Private Limited. I'm applying for the <strong>{job_title}</strong> role.</p>

        <p>At Geosavvy, I train and improve computer vision models, integrate them into user-friendly apps, and build AutoCAD automation tools that remove repetitive manual drawing work.</p>

        <p>Outside work, I built and deployed an AI Job Hunter for my own job search. It finds jobs across platforms, uses LLMs to evaluate them, tracks applications and recruiter replies, and has a web dashboard. I also built an ATS Resume Studio that tailors resumes to job descriptions, with email automation. These projects gave me hands-on experience connecting services, orchestrating workflows across cloud and local environments, managing state, and deploying a real application.</p>

        <p>My complete resume is attached to this email for your review. You can also explore my live projects and code here:</p>
        <ul>
            <li>🌐 <strong>Portfolio:</strong> <a href="{PORTFOLIO_URL}">{PORTFOLIO_URL}</a></li>
            <li>💻 <strong>GitHub:</strong> <a href="{GITHUB_URL}">{GITHUB_URL}</a></li>
            <li>🔗 <strong>LinkedIn:</strong> <a href="{LINKEDIN_URL}">{LINKEDIN_URL}</a></li>
        </ul>

        <p>I would welcome the opportunity to discuss how my skill set can contribute to your team.</p>

        <p>Best regards,<br>
        <strong>{SENDER_NAME}</strong><br>
        {f"{SENDER_LOCATION}<br>" if SENDER_LOCATION else ""}
        {f"Phone: {SENDER_PHONE}<br>" if SENDER_PHONE else ""}
        Email: {SENDER_EMAIL}
        </p>
    </body>
    </html>
    """

    msg = MIMEMultipart()
    msg["From"] = f"{SENDER_NAME} <{SENDER_EMAIL}>"
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg["Message-ID"] = message_id or make_msgid()
    msg.attach(MIMEText(body_html, "html"))

    # Attach Resume PDF
    if os.path.exists(resume_path):
        with open(resume_path, "rb") as f:
            pdf_attachment = MIMEApplication(f.read(), _subtype="pdf")
            pdf_attachment.add_header("Content-Disposition", "attachment", filename="Stephen Paul R - AI Engineer Resume.pdf")
            msg.attach(pdf_attachment)
    else:
        print(f"  ⚠️ Warning: Resume file '{resume_path}' not found. Sending email without attachment.")

    sending = False
    server = None
    try:
        print(f"  📤 Sending automated email application to {recipient_email}...")
        server = smtplib.SMTP("smtp.gmail.com", 587, timeout=15)
        server.starttls(context=ssl.create_default_context())
        server.login(SENDER_EMAIL, GMAIL_APP_PASSWORD)
        sending = True
        server.send_message(msg)
        print(f"  ✅ Email successfully sent to {recipient_email}!")
        return True, "Success"
    except Exception as e:
        print(f"  ❌ Failed to send email to {recipient_email}: {e}")
        return False, ('uncertain: check Sent mail before retrying' if sending else 'SMTP connection or authentication failed')
    finally:
        if server is not None:
            try:
                server.close()
            except Exception:
                pass

