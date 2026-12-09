"""Compatibility entry points while UI routes migrate to repository services."""
from storage import load_history, save_history

load_history_raw = load_applied_history = load_history
def save_history_raw(snapshot):
    from feedback import normalize_feedback
    snapshot['adaptive_feedback'] = normalize_feedback(snapshot.get('adaptive_feedback', {}))
    return save_history(snapshot)


save_applied_history = save_history_raw


def auto_commit_push_history():
    """Persistence is transactional; Git is no longer a database transport."""
    return True


def sync_applied_history_with_git():
    load_history()
    return True


def safe_git_pull_rebase():
    load_history()
    return True, 'Shared database is reachable. Dashboard reads current records directly.'
