"""Sample NoSQL operations (insert / filter / update / error case) against the TinyDB document store; writes evidence/nosql."""
import os, sys, json, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.environ['HEALTHLINK_NOSQL'] = os.path.join(tempfile.mkdtemp(), 'events.json'); import nosql_store as n, tinydb
log = {'engine': f'TinyDB {tinydb.__version__} (document store, embedded JSON file)', 'collection': 'notification_events', 'ops': {}}
i1 = n.log_event('booking_confirmation', 7, '09171234567', 'msg', 'simulated', {'ref': 'AP-1', 'service': 'GC', 'day': '2026-12-04', 'slot': '09:00'})
i2 = n.log_event('queue_call', 7, '09171234567', 'msg', 'simulated', {'code': 'GC-001', 'counter': '2'}); log['ops']['TC-NOSQL-01 insert'] = {'doc_ids': [i1, i2], 'sample': n.find(limit=1)[0]}
log['ops']['TC-NOSQL-02 filter'] = {'event=queue_call': [dict(d, doc_id=d.doc_id) for d in n.find(event='queue_call')], 'patient_id=7 count': len(n.find(patient_id=7))}
n.set_status(i1, 'sent'); log['ops']['TC-NOSQL-03 update'] = {'status_after': next(d['status'] for d in n.find(event='booking_confirmation'))}
try: n.set_status(i1, 'bogus')
except ValueError as e: log['ops']['TC-NOSQL-03 error case'] = {'rejected': str(e)}
os.makedirs(os.path.join(ROOT, 'evidence', 'nosql'), exist_ok=True); json.dump(log, open(os.path.join(ROOT, 'evidence', 'nosql', 'E-NOSQL-01_operations.json'), 'w'), indent=1, default=str); print(json.dumps(log, indent=1, default=str)[:600])
