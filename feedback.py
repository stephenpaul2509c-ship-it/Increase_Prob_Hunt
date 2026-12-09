"""One scoped rule representation, shared by the dashboard and hunter."""
import uuid
import copy
from storage import now


def normalize_feedback(adaptive):
    rules = copy.deepcopy(adaptive.get('rules', []))
    for rule in rules:
        rule.setdefault('id', uuid.uuid4().hex)
        rule.setdefault('track', 'all')
    for field, kind in [('blocked_companies','company'), ('blocked_titles','role'), ('blocked_keywords','keyword')]:
        for pattern in adaptive.get(field, []):
            if not any(r.get('type') == kind and r.get('pattern','').casefold() == str(pattern).casefold() for r in rules):
                rules.append({'id': uuid.uuid4().hex, 'type': kind, 'pattern': str(pattern), 'track': 'all', 'reason':'Migrated global preference'})
    return {'rules':rules, 'blocked_companies':[], 'blocked_titles':[], 'blocked_keywords':[]}


def match_feedback(title, company, description, adaptive, track):
    values = {'role': (title or '').casefold(), 'company': (company or '').casefold(),
              'keyword': ' '.join((title or '', company or '', description or '')).casefold()}
    for rule in normalize_feedback(adaptive or {})['rules']:
        if rule.get('track', 'all') not in ('', 'all', track):
            continue
        kind = rule.get('type')
        text = values.get(kind, '')
        patterns = str(rule.get('pattern','')).casefold().split(',') if kind == 'keyword' else [str(rule.get('pattern','')).casefold()]
        if text and any(p.strip() and p.strip() in text for p in patterns):
            return True, rule.get('reason') or f'Blocked {kind}: {rule.get("pattern")}'
    return False, ''


def reject_job(history, job_id, title, company, reason, kind='single', track='engineering'):
    if kind not in ('single','role','company','keyword') or track not in ('engineering','annotation','all'):
        raise ValueError('Invalid rejection type or track')
    history.setdefault('job_tracker', {}).setdefault(job_id, {}).update({
        'status':'flagged', 'flag_reason':reason, 'flag_rule_type':kind, 'track':track, 'updated_at':now()})
    adaptive = normalize_feedback(history.get('adaptive_feedback', {}))
    if kind != 'single':
        pattern = company if kind == 'company' else title
        if not pattern.strip():
            raise ValueError('A nonempty rule pattern is required')
        if not any(r.get('type') == kind and r.get('pattern') == pattern and r.get('track') == track for r in adaptive['rules']):
            adaptive['rules'].append({'id':uuid.uuid4().hex, 'type':kind,'pattern':pattern,'reason':reason,'track':track,'source_job_id':job_id,'created_at':now()})
    history['adaptive_feedback'] = adaptive

