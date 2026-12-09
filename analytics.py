"""Dashboard projection with per-listing application and status associations."""
from collections import Counter
from urllib.parse import quote
from job_identity import job_key, safe_url, platform
from feedback import match_feedback

STATUSES = {'alerted', 'applied', 'replied', 'interview', 'offer', 'rejected', 'flagged', 'bounced'}


def consolidated(data, track='all'):
    applications = list(data.get('applications', {}).values())
    jobs = []
    for key, record in data.get('shown_jobs', {}).items():
        link = safe_url(record.get('link',''))
        ident = record.get('id') or job_key(record.get('title',''), record.get('company',''), link)
        tracker = data.get('job_tracker', {}).get(ident, {})
        apps = [a for a in applications if a.get('job_id') == ident and a.get('status') == 'sent']
        app = max(apps, key=lambda a:a.get('applied_at',''), default={})
        title, company = record.get('title',''), record.get('company','')
        job_track = record.get('track','engineering')
        status = tracker.get('status') or ('applied' if app else 'alerted')
        flagged, reason = match_feedback(title, company, record.get('description',''), data.get('adaptive_feedback',{}), job_track)
        if flagged and status in ('alerted','flagged'):
            status = 'flagged'
        search = 'https://www.google.com/search?q=' + quote(company + ' reviews salary')
        interviews = 'https://www.google.com/search?q=' + quote(company + ' ' + title + ' interview questions')
        jobs.append({**record, 'id':ident, 'title':title, 'company':company, 'link':link,
            'track':job_track, 'status':status, 'platform':record.get('source') or platform(link).title(),
            'role_applied':app.get('role',title), 'email_subject':app.get('subject',''),
            'description':record.get('description',''), 'description_snippet':record.get('description',''),
            'pitch':app.get('pitch',''), 'has_email':bool(record.get('recruiter_email') or app.get('recipient')),
            'recruiter_email':record.get('recruiter_email') or app.get('recipient'),
            'email_applied_at':app.get('applied_at'), 'recruiter_reply':tracker.get('recruiter_reply'),
            'notes':tracker.get('notes',''), 'interview_date':tracker.get('interview_date',''),
            'updated_at':tracker.get('updated_at',record.get('shown_at','')), 'shown_at':record.get('shown_at',''),
            'date':record.get('shown_at','')[:10] or 'Unknown', 'location':record.get('location') or 'Unknown',
            'apply_type':record.get('apply_type') or 'Unknown', 'is_flagged':status == 'flagged',
            'flag_reason':tracker.get('flag_reason') or reason, 'flag_rule_type':tracker.get('flag_rule_type',''),
            'company_tier':'Unknown', 'company_scale':'Not verified', 'ambitionbox_is_verified':False,
            'ambitionbox_reviews_url':search, 'ambitionbox_interviews_url':interviews,
            'ambitionbox_search_url':search, 'ambitionbox_interview_search_url':interviews,
            'glassdoor_url':search, 'google_interview_prep_url':interviews})
    jobs.sort(key=lambda j:j.get('shown_at',''), reverse=True)
    track_counts = dict(Counter(j['track'] for j in jobs)); track_counts['all'] = len(jobs)
    selected = [j for j in jobs if track == 'all' or j['track'] == track]
    status_counts = {s:0 for s in STATUSES}; status_counts.update(Counter(j['status'] for j in selected))
    return {'jobs':selected, 'summary':{'total_jobs':len(selected),
        'total_emails_sent':sum(a.get('status') == 'sent' for a in applications),
        'platform_counts':dict(Counter(j['platform'] for j in selected)),
        'date_counts':dict(Counter(j['date'] for j in selected)), 'status_counts':status_counts,
        'apply_type_counts':dict(Counter(j['apply_type'] for j in selected)), 'track_counts':track_counts,
        'selected_track':track, 'active_callbacks':sum(status_counts[s] for s in ('replied','interview','offer')),
        'adaptive_rules_count':len(data.get('adaptive_feedback',{}).get('rules',[])),
        'adaptive_feedback':data.get('adaptive_feedback',{}),
        'unassigned_legacy_applications':sum(not a.get('job_id') for a in applications)},
        'runs':sorted(data.get('runs',{}).values(), key=lambda r:r.get('started_at',''), reverse=True)[:20],
        'local_ip':'localhost', 'port':5050}
