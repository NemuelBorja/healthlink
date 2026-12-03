"""NoSQL use case: document store (TinyDB, embedded JSON) for notification events.
Why not SQL alone: events have different payload shapes per event type (booking, queue call, ...), are append-heavy and are only read for
analytics/troubleshooting. SQL table sms_outbox stays the source of truth; this collection is a best-effort denormalised copy (mobile masked)."""
import os, threading, datetime as dt
try:
    from tinydb import TinyDB, Query
except ImportError:           # optional dependency: the app keeps working without it
    TinyDB = None
_lock = threading.Lock()
def path(): return os.environ.get('HEALTHLINK_NOSQL', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'healthlink_events.json'))
def available(): return TinyDB is not None
def _col(): return TinyDB(path()).table('notification_events')

def log_event(event, patient_id, mobile, message, status, payload=None):
    if not TinyDB: return None
    doc = {'event': event, 'patient_id': patient_id, 'mobile_last4': (mobile or '')[-4:], 'message_len': len(message or ''),
           'status': status, 'payload': payload or {}, 'created_at': dt.datetime.now().isoformat(timespec='seconds')}
    with _lock: return _col().insert(doc)

def find(event=None, patient_id=None, limit=50, tenant_id=None):
    if not TinyDB: return []
    with _lock:
        docs = _col().all()
        if event: docs = [d for d in docs if d.get('event') == event]
        if patient_id: docs = [d for d in docs if d.get('patient_id') == patient_id]
        if tenant_id is not None: docs = [d for d in docs if (d.get('payload') or {}).get('tenant_id') == tenant_id]
    return docs[-limit:][::-1]

def set_status(doc_id, status):
    if status not in ('simulated', 'queued', 'sent', 'failed'): raise ValueError('invalid status')
    with _lock:
        if not _col().contains(doc_id=doc_id): raise KeyError(doc_id)
        _col().update({'status': status}, doc_ids=[doc_id])

def count(tenant_id=None):
    if not TinyDB: return 0
    with _lock:
        docs = _col().all()
        if tenant_id is not None:
            docs = [d for d in docs if (d.get('payload') or {}).get('tenant_id') == tenant_id]
        return len(docs)
