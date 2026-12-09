"""Transactional shared storage. PostgreSQL in production, SQLite for local use.

Legacy callers receive a snapshot; save applies only their edits, never overwrites
unrelated concurrent changes. Conflicting edits fail explicitly for caller retry.
"""
import copy
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from datetime import datetime, timezone

COLLECTIONS = ('shown_jobs', 'job_tracker', 'applied_emails', 'tailored_resumes',
               'applications', 'deliveries', 'runs', 'reply_events', 'ats_seen')


def now():
    return datetime.now(timezone.utc).isoformat()


def empty_history():
    return {**{name: {} for name in COLLECTIONS}, 'adaptive_feedback': {
        'blocked_companies': [], 'blocked_titles': [], 'blocked_keywords': [], 'rules': []}}


class ConflictError(RuntimeError):
    pass


class Snapshot(dict):
    def __init__(self, data):
        super().__init__(data)
        self.baseline = copy.deepcopy(data)


def reconcile(before, edited, current, path='history'):
    if before == edited:
        return copy.deepcopy(current)
    if isinstance(before, dict) and isinstance(edited, dict) and isinstance(current, dict):
        result = copy.deepcopy(current)
        for key in before.keys() | edited.keys():
            if key not in edited:
                if key in current and current[key] != before[key]:
                    raise ConflictError(f'Concurrent deletion conflict: {path}/{key}')
                result.pop(key, None)
            elif key not in before:
                if key in current and current[key] != edited[key]:
                    raise ConflictError(f'Concurrent creation conflict: {path}/{key}')
                result[key] = copy.deepcopy(edited[key])
            elif before[key] != edited[key]:
                if key not in current:
                    raise ConflictError(f'Record was deleted: {path}/{key}')
                result[key] = reconcile(before[key], edited[key], current[key], f'{path}/{key}')
        return result
    if isinstance(before, list) and isinstance(edited, list) and isinstance(current, list):
        # Rules are records with stable IDs. Merge unrelated edits and preserve deletions.
        if all(isinstance(v, dict) and v.get('id') for v in before + edited + current):
            return list(reconcile({v['id']: v for v in before}, {v['id']: v for v in edited},
                                  {v['id']: v for v in current}, path).values())
    if current != before and current != edited:
        raise ConflictError(f'Concurrent edit conflict: {path}')
    return copy.deepcopy(edited)


def _normalize_db_url(raw_url: str | None) -> str | None:
    if not raw_url:
        return raw_url
    url = str(raw_url).strip()
    if url.startswith("psql "):
        url = url[5:].strip()
    if url.startswith("DATABASE_URL="):
        url = url.split("=", 1)[1].strip()
    url = url.strip("'\"")
    if url.startswith(("postgres://", "postgresql://")):
        parts = urlsplit(url)
        query_pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False) if k != "channel_binding"]
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_pairs), parts.fragment))
    return url


class Repository:
    def __init__(self, url=None):
        self.url = _normalize_db_url(url or os.getenv('DATABASE_URL') or os.getenv('JOB_HUNTER_DB'))
        if not self.url:
            if os.getenv('RENDER') or os.getenv('GITHUB_ACTIONS'):
                raise RuntimeError('DATABASE_URL is required on Render and cloud runners; ephemeral storage is unsafe.')
            self.url = str(Path(__file__).with_name('job_hunter.sqlite3'))
        self.postgres = self.url.startswith(('postgres://', 'postgresql://'))

    @contextmanager
    def connection(self):
        if self.postgres:
            import psycopg
            conn = psycopg.connect(self.url, connect_timeout=10)
        else:
            conn = sqlite3.connect(self.url.removeprefix('sqlite:///'), timeout=20)
            conn.execute('PRAGMA busy_timeout=20000')
            conn.execute('BEGIN IMMEDIATE')
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def execute(self, conn, sql, args=()):
        return conn.execute(sql.replace('?', '%s') if self.postgres else sql, args)

    def initialize(self, conn):
        if self.postgres:
            # Also serialize first-time DDL across independently starting workers.
            conn.execute('SELECT pg_advisory_xact_lock(782104251)')
        conn.execute('CREATE TABLE IF NOT EXISTS repository_meta (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)')
        conn.execute('INSERT INTO repository_meta VALUES (1, 0) ON CONFLICT (id) DO NOTHING')
        # Serialize read/modify/write across all processes, including SMTP claims.
        conn.execute('SELECT revision FROM repository_meta WHERE id=1' + (' FOR UPDATE' if self.postgres else ''))
        conn.execute('CREATE TABLE IF NOT EXISTS records (collection TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(collection,id))')
        conn.execute('CREATE TABLE IF NOT EXISTS audit_events (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL)')

    def read(self, conn):
        result = empty_history()
        for collection, key, data in conn.execute('SELECT collection,id,data FROM records'):
            if collection == 'metadata':
                result[key] = json.loads(data)
            else:
                result.setdefault(collection, {})[key] = json.loads(data)
        return result

    def write(self, conn, old, new):
        def flatten(data):
            rows = {}
            for collection, value in data.items():
                if collection in COLLECTIONS:
                    for key, record in value.items():
                        rows[(collection, key)] = record
                else:
                    rows[('metadata', collection)] = value
            return rows
        previous, updated = flatten(old), flatten(new)
        for collection, key in previous.keys() - updated.keys():
            self.execute(conn, 'DELETE FROM records WHERE collection=? AND id=?', (collection, key))
            import uuid
            self.execute(conn, 'INSERT INTO audit_events VALUES(?,?,?)', (uuid.uuid4().hex, now(), json.dumps({'collection':collection, 'id':key, 'before':previous[(collection,key)], 'after':None})))
        for (collection, key), value in updated.items():
            if previous.get((collection, key)) == value:
                continue
            self.execute(conn, 'INSERT INTO records(collection,id,data) VALUES(?,?,?) ON CONFLICT(collection,id) DO UPDATE SET data=excluded.data',
                         (collection, key, json.dumps(value, ensure_ascii=False)))
            if collection in ('job_tracker', 'applications', 'deliveries'):
                import uuid
                self.execute(conn, 'INSERT INTO audit_events VALUES(?,?,?)', (uuid.uuid4().hex, now(), json.dumps({'collection': collection, 'id': key, 'before': previous.get((collection,key)), 'after': value})))
        conn.execute('UPDATE repository_meta SET revision=revision+1 WHERE id=1')

    def load(self):
        with self.connection() as conn:
            self.initialize(conn)
            return Snapshot(self.read(conn))

    def save(self, snapshot):
        if not isinstance(snapshot, Snapshot):
            raise TypeError('Save requires a repository snapshot; use mutate or explicit migration.')
        with self.connection() as conn:
            self.initialize(conn)
            current = self.read(conn)
            updated = reconcile(snapshot.baseline, dict(snapshot), current)
            self.write(conn, current, updated)
        # Preserve references held by batch workers to nested dictionaries. The
        # snapshot remains their view; future saves reconcile against fresh state.
        snapshot.baseline = copy.deepcopy(dict(snapshot))
        return True

    def mutate(self, operation):
        with self.connection() as conn:
            self.initialize(conn)
            before = self.read(conn)
            after = copy.deepcopy(before)
            result = operation(after)
            self.write(conn, before, after)
            return result


def load_history():
    return Repository().load()


def save_history(snapshot):
    return Repository().save(snapshot)
