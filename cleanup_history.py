"""Read-only storage audit; never rewrites application history."""
import json
from dotenv import load_dotenv
from storage import load_history
from job_identity import job_key


def cleanup():
    load_dotenv()
    history = load_history()
    groups = {}
    for ident, job in history['shown_jobs'].items():
        key = job_key(job.get('title',''),job.get('company',''),job.get('link',''))
        groups.setdefault(key, []).append(ident)
    print(json.dumps({
        'mode':'audit_only',
        'jobs':len(history['shown_jobs']),
        'duplicate_groups':sum(len(ids)>1 for ids in groups.values()),
        'applications':len(history['applications']),
        'unassigned_applications':sum(not a.get('job_id') for a in history['applications'].values()),
        'pending_delivery_review':sum(a.get('status') in ('sending','uncertain') for a in history['applications'].values()),
    }, indent=2))
    print('No records changed. Use migrate_history.py for the initial legacy import.')


if __name__ == '__main__':
    cleanup()
