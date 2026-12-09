"""Read-only mailbox scanning; only explicit email-thread references link a reply."""
import email
import imaplib
from datetime import datetime, timedelta
from application_service import match_reply, record_reply
from storage import load_history


def check_replies(send_telegram=True):
    from email_reply_checker import SENDER_EMAIL, GMAIL_APP_PASSWORD, clean_body_text, decode_mime_words, send_telegram_reply_alert
    if not GMAIL_APP_PASSWORD:
        return {'success':False, 'new_replies':0, 'message':'GMAIL_APP_PASSWORD is not configured'}
    applications = load_history()['applications']
    replies = []
    mail = None
    try:
        mail = imaplib.IMAP4_SSL('imap.gmail.com', 993, timeout=20)
        mail.login(SENDER_EMAIL, GMAIL_APP_PASSWORD)
        mail.select('INBOX', readonly=True)
        status, ids = mail.search(None, 'SINCE', (datetime.now()-timedelta(days=14)).strftime('%d-%b-%Y'))
        if status != 'OK':
            raise RuntimeError('Mailbox search failed')
        for ident in (ids[0] or b'').split()[-120:]:
            status, parts = mail.fetch(ident, '(BODY.PEEK[])')
            if status != 'OK':
                continue
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if not raw:
                continue
            msg = email.message_from_bytes(raw)
            app = match_reply(msg, applications)
            message_id = msg.get('Message-ID')
            if not app or not message_id:
                continue
            text = clean_body_text(msg)
            if isinstance(text, tuple):
                text = text[0]
            subject = decode_mime_words(msg.get('Subject',''))
            sender = msg.get('From','')
            kind = 'replied'
            if any(s in sender.lower() for s in ('mailer-daemon','postmaster')):
                kind = 'bounced'
            elif msg.get('Auto-Submitted','no').lower() != 'no' or any(s in subject.lower() for s in ('automatic reply','out of office','auto-response')):
                kind = 'acknowledgement'
            reply = {'from':sender, 'subject':subject, 'date':msg.get('Date',''), 'body_snippet':str(text)[:1000], 'message_id':message_id, 'matched_by':'thread_reference'}
            if record_reply(app, message_id, reply, kind):
                replies.append(reply)
                if send_telegram and kind == 'replied':
                    send_telegram_reply_alert(app.get('company',''), app.get('role',''), sender, str(text)[:500], reply['date'])
        return {'success':True, 'new_replies':len(replies), 'replies':replies, 'message':'Mailbox scan completed'}
    except (OSError, imaplib.IMAP4.error, RuntimeError):
        return {'success':False, 'new_replies':len(replies), 'message':'Mailbox scan failed; check mailbox configuration and logs'}
    finally:
        if mail:
            try:
                mail.logout()
            except Exception:
                pass
