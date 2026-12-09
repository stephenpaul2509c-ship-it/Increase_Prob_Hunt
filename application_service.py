"""Durable SMTP claims and exact reply-thread association."""
import hashlib
import re
from email.utils import make_msgid
from storage import Repository, now


def application_id(job_id, recipient):
    return 'app:' + hashlib.sha256((job_id + '\0' + recipient.casefold()).encode()).hexdigest()[:32]


def send_once(job_id, recipient, title, company, pitch, sender):
    repo = Repository()
    ident = application_id(job_id, recipient)
    def claim(data):
        if any(a.get('job_id') == job_id and a.get('recipient','').casefold() == recipient.casefold() and a.get('status') in ('sending','sent','uncertain') for a in data['applications'].values()):
            return False
        previous = data['applications'].get(ident)
        if previous and previous.get('status') in ('sending','sent','uncertain'):
            return False
        data['applications'][ident] = {'id':ident, 'job_id':job_id, 'recipient':recipient,
            'role':title, 'company':company, 'pitch':pitch, 'status':'sending',
            'message_id':make_msgid(domain='job-hunter.local'), 'started_at':now()}
        return True
    if not repo.mutate(claim):
        return False, 'Application already sent or awaiting delivery reconciliation'
    app = repo.load()['applications'][ident]
    try:
        ok, reason = sender(recipient, title, company, pitch, message_id=app['message_id'])
    except Exception:
        ok, reason = False, 'uncertain: delivery outcome unavailable'
    def finish(data):
        rec = data['applications'][ident]
        rec.update(status='sent' if ok else ('uncertain' if reason.startswith('uncertain:') else 'failed'), updated_at=now(), result=reason)
        if ok:
            rec['applied_at'] = now()
            tracker = data['job_tracker'].setdefault(job_id,{})
            if tracker.get('status','alerted') in ('alerted','applied'):
                tracker.update(status='applied', updated_at=now())
    repo.mutate(finish)
    return ok, reason


def match_reply(headers, applications):
    references = set(re.findall(r'<[^>]+>', str(headers.get('In-Reply-To','')) + ' ' + str(headers.get('References',''))))
    matches = [a for a in applications.values() if a.get('message_id') in references and a.get('job_id')]
    # Sender/company fallback is intentionally not an application identity.
    return matches[0] if len(matches) == 1 else None


def record_reply(application, message_id, reply, kind='replied'):
    def update(data):
        if message_id in data['reply_events']:
            return False
        data['reply_events'][message_id] = {'application_id':application['id'],'job_id':application['job_id'], 'kind':kind, 'reply':reply, 'detected_at':now()}
        tracker = data['job_tracker'].setdefault(application['job_id'],{})
        current = tracker.get('status','applied')
        if current in ('alerted','applied') and kind in ('replied','bounced'):
            tracker['status'] = kind
        if kind == 'replied':
            tracker['recruiter_reply'] = reply
        tracker['updated_at'] = now()
        return True
    return Repository().mutate(update)
