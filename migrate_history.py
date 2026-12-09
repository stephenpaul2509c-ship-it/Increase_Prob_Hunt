"""Preview/import legacy JSON into an empty database; source file stays untouched."""
import argparse
import json
from pathlib import Path
from job_identity import job_key, clean_job_url
from feedback import normalize_feedback
from storage import Repository, empty_history
from dotenv import load_dotenv


def convert(data):
    result = empty_history()
    # Keep original records for audit/recovery; never infer application links from company alone.
    for name in ('applied_emails', 'tailored_resumes', 'applications', 'deliveries', 'runs', 'reply_events'):
        result[name] = data.get(name, {})
    aliases = {}
    candidates = {}
    for old_key, old in data.get('shown_jobs', {}).items():
        if not isinstance(old, dict):
            continue
        record = dict(old)
        link = record.get('link') or record.get('direct_link') or ''
        key = job_key(record.get('title',''), record.get('company',''), link)
        record.update(id=key, link=clean_job_url(link), clean_url=clean_job_url(link))
        aliases[old_key] = key
        if link:
            aliases[link] = key
            aliases[clean_job_url(link)] = key
        for alias in (record.get('job_id'), 'id_' + str(record.get('job_id','')),
                      record.get('title','').lower() + '__' + record.get('company','').lower()):
            if alias:
                candidates.setdefault(alias,set()).add(key)
        previous = result['shown_jobs'].get(key)
        if previous is None or len(record.get('description','')) > len(previous.get('description','')):
            result['shown_jobs'][key] = record
    aliases.update({alias:next(iter(keys)) for alias,keys in candidates.items() if len(keys)==1})
    result['tailored_resumes'] = {aliases.get(key,key):value for key,value in data.get('tailored_resumes',{}).items()}
    for key, value in data.get('job_tracker', {}).items():
        target = aliases.get(key, key)
        prior = result['job_tracker'].get(target, {})
        if str(value.get('updated_at','')) >= str(prior.get('updated_at','')):
            result['job_tracker'][target] = value
    # Only exact title+company matches can attach legacy emails; ambiguity stays unassigned.
    for email, record in result['applied_emails'].items():
        matches = [k for k,v in result['shown_jobs'].items() if record.get('role') and record.get('company') and v.get('title','').casefold() == record.get('role','').casefold() and v.get('company','').casefold() == record.get('company','').casefold()]
        key = matches[0] if len(matches) == 1 else ''
        import hashlib
        app_id = 'legacy:' + hashlib.sha256((email + '\0' + record.get('applied_at','')).encode()).hexdigest()[:24]
        result['applications'][app_id] = {**record, 'id':app_id, 'job_id':key, 'recipient':email, 'status':'sent', 'legacy':True, 'needs_review':not bool(key)}
    result['adaptive_feedback'] = normalize_feedback(data.get('adaptive_feedback',{}))
    result['migration'] = {'version':1, 'legacy_unassigned_applications':sum(not v.get('job_id') for v in result['applications'].values())}
    return result


def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', default=str(Path(__file__).with_name('applied_history.json')))
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--local', action='store_true', help='Use the local SQLite database, ignoring DATABASE_URL')
    args = parser.parse_args()
    data = convert(json.loads(Path(args.source).read_text(encoding='utf-8')))
    print(json.dumps({k:len(v) for k,v in data.items() if isinstance(v,dict)}, indent=2))
    if args.apply:
        def import_once(history):
            if history.get('migration') or any(history.get(k) for k in ('shown_jobs','applications','job_tracker')):
                raise RuntimeError('Database is not empty. Import refused; existing records preserved.')
            history.update(data)
        Repository(str(Path(__file__).with_name('job_hunter.sqlite3')) if args.local else None).mutate(import_once)
        print('Imported successfully. Original JSON is unchanged.')
    else:
        print('Preview only. Use --apply after backing up the source and configuring DATABASE_URL.')


if __name__ == '__main__':
    main()
