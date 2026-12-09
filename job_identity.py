"""Platform-aware listing identity and conservative duplicate-ad detection."""
import hashlib
import html
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode


def safe_url(value):
    try:
        p = urlsplit((value or '').strip())
        if p.scheme.lower() not in ('http', 'https') or not p.hostname or p.username or p.password:
            return ''
        if any(ord(c) < 32 for c in value):
            return ''
        return value.strip()
    except (ValueError, TypeError):
        return ''


def clean_job_url(value):
    value = safe_url(value)
    if not value:
        return ''
    p = urlsplit(value)
    host = p.netloc.lower()
    if p.hostname == 'linkedin.com' or p.hostname.endswith('.linkedin.com'):
        host = 'www.linkedin.com'
    tracking = {'trk', 'trackingid', 'refid', 'ref', 'source', 'from', 'campaign', 'gclid', 'fbclid'}
    query = sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                   if not k.lower().startswith('utm_') and k.lower() not in tracking)
    return urlunsplit((p.scheme.lower(), host, p.path.rstrip('/'), urlencode(query), ''))


def platform(url):
    host = (urlsplit(safe_url(url)).hostname or '').lower()
    for domain, name in [('linkedin.com','linkedin'), ('indeed.com','indeed'), ('naukri.com','naukri'),
                         ('internshala.com','internshala'), ('foundit.in','foundit'),
                         ('greenhouse.io','greenhouse'), ('lever.co','lever'), ('ashbyhq.com','ashby')]:
        if host == domain or host.endswith('.' + domain):
            return name
    return host or 'unknown'


def extract_job_id(url):
    if not safe_url(url):
        return ''
    p = urlsplit(url)
    query = dict(parse_qsl(p.query))
    if platform(url) == 'indeed':
        return query.get('jk') or query.get('vjk') or ''
    for key in ('jobId', 'job_id', 'jobid', 'gh_jid'):
        if query.get(key):
            return query[key]
    uuid_match = re.search(r'/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:/apply)?/?$', p.path, re.I)
    if uuid_match:
        return uuid_match.group(1).lower()
    match = re.search(r'(?:/|-)(\d{6,})(?:/)?$', p.path)
    return match.group(1) if match else ''


def job_key(title='', company='', link=''):
    ident = extract_job_id(link)
    if ident:
        return f'{platform(link)}:{ident}'
    normalized = clean_job_url(link)
    if normalized:
        return 'url:' + hashlib.sha256(normalized.encode()).hexdigest()[:24]
    return 'title:' + hashlib.sha256((title.casefold().strip() + '\0' + company.casefold().strip()).encode()).hexdigest()[:24]


def _identity_text(value):
    """Normalize visible listing text without using model-generated content."""
    value = unicodedata.normalize('NFKC', html.unescape(str(value or ''))).casefold()
    value = re.sub(r'[^a-z0-9]+', ' ', value)
    return ' '.join(value.split())


def normalized_job_title(title):
    """Remove common recruiter/repost noise while retaining the actual role name."""
    value = unicodedata.normalize('NFKC', html.unescape(str(title or ''))).casefold()
    # Naukri clones often append the individual recruiter to an otherwise identical title.
    value = re.sub(r'\s*[-\u2013\u2014|:]\s*(?:hr|recruiter|contact person)\b.*$', ' ', value)
    # Remove parenthetical freshness/hiring labels, not skill or discipline qualifiers.
    noise = r'(?:freshers?|fresh graduates?|only|urgent|hiring|immediate joiners?|walk[ -]?in|0\s*(?:to|-)\s*2\s*years?)'
    value = re.sub(r'\((?=[^)]*(?:fresher|urgent|hiring|joiner|walk[ -]?in|only))[^)]*\)', ' ', value)
    value = re.sub(rf'\b{noise}\b', ' ', value)
    return _identity_text(value)


def job_clone_key(title='', company='', location=''):
    """Identify cloned ads that have different platform IDs but the same opening.

    Location is deliberately part of the key so the same employer can advertise the
    same role in different cities without one opening hiding the other.
    """
    role = normalized_job_title(title)
    employer = _identity_text(company)
    place = _identity_text(location)
    # Requiring a location keeps this rule conservative: two separately identified
    # remote/unspecified listings may really be different teams or engagements.
    if not role or not employer or not place:
        return ''
    raw = role + '\0' + employer + '\0' + place
    return 'clone:' + hashlib.sha256(raw.encode()).hexdigest()[:24]


def make_job_key(title, company, link=''):
    base = re.sub('[^a-z0-9]', '', title.lower()) + '_' + re.sub('[^a-z0-9]', '', company.lower())
    return job_key(title, company, link), base, job_key(title, company, link)


def is_job_already_shown(title, company, link, shown_jobs, location=''):
    key = job_key(title, company, link)
    if key in shown_jobs:
        return True, 'Canonical listing ID'
    clone = job_clone_key(title, company, location)
    for record in shown_jobs.values():
        if not isinstance(record, dict):
            continue
        original = record.get('link') or record.get('direct_link') or ''
        if key == job_key(record.get('title',''), record.get('company',''), original):
            return True, 'Canonical listing identity'
        existing_clone = job_clone_key(record.get('title', ''), record.get('company', ''), record.get('location', ''))
        if clone and existing_clone and clone == existing_clone:
            return True, 'Duplicate role/company/location advertisement'
    return False, ''
