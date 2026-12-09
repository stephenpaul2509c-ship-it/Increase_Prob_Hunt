"""Persist run outcomes without claiming an empty scraper succeeded."""
import functools
import uuid
from storage import Repository, now


def observed(operation):
    @functools.wraps(operation)
    def wrapped(*args, **kwargs):
        ident=uuid.uuid4().hex
        Repository().mutate(lambda h:h['runs'].update({ident:{'id':ident,'operation':operation.__name__,'started_at':now(),'status':'running'}}))
        try:
            result=operation(*args, **kwargs)
            status='completed' if result else 'empty_or_no_delivery'
            count=len(result) if isinstance(result,list) else None
        except Exception:
            Repository().mutate(lambda h:h['runs'][ident].update(status='failed',finished_at=now()))
            raise
        Repository().mutate(lambda h:h['runs'][ident].update(status=status,count=count,finished_at=now()))
        return result
    return wrapped
