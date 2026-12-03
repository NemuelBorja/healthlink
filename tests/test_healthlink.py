"""Automated test suite (MySQL). Test IDs (TC-*) match the report's master test matrix. Run: pytest -v tests/
Runs against a throw-away schema built by conftest.py; the real schema is never modified."""
import datetime as dt, os, pytest
import mysql.connector
from conftest import A, H, PW, SRC_DB, TEST_DB, client, P, sql, raw, mkpat
import ha
TOMORROW = (dt.date.today() + dt.timedelta(days=1)).isoformat()
def pat(n, mobile='09171234567'): return {'full_name': f'Test Patient {n}', 'birthdate': '1990-01-01', 'mobile': mobile}
def need_dump_tools():
    try: ha._tool('mysqldump'); ha._tool('mysql')
    except RuntimeError as e: pytest.skip(str(e))

# ---------------- functional ----------------
def test_TC_FR_01_booking_creates_appointment_sms_and_audit():
    r = P(client(), '/api/public/book', {'service_id': 1, 'day': TOMORROW, 'slot': '08:00', **pat('A1')}); assert r.status_code in (200, 201), r.get_json()
    assert sql("SELECT COUNT(*) FROM appointments WHERE `day`=? AND slot='08:00'", (TOMORROW,))[0][0] == 1
    assert sql("SELECT COUNT(*) FROM sms_outbox WHERE event='booking_confirmation'")[0][0] >= 1
    assert sql("SELECT COUNT(*) FROM audit_log WHERE action='public_booking'")[0][0] >= 1
def test_TC_FR_02_slot_capacity_enforced():
    codes = [P(client(), '/api/public/book', {'service_id': 1, 'day': TOMORROW, 'slot': '09:00', **pat(f'C{i}')}).status_code for i in range(4)]   # capacity is 3
    assert codes[:3] == [codes[0]] * 3 and codes[0] in (200, 201) and codes[3] == 409
def test_TC_FR_03_queue_call_and_done_creates_visit():
    r = raw(); r.execute("SELECT close_time FROM services WHERE id=2"); orig = r.cur.fetchone()[0]
    r.execute("UPDATE services SET close_time='23:59' WHERE id=2")       # the service closes at 16:00; keep this test independent of the time of day it runs
    try: s = client('staff1'); t = P(client(), '/api/public/ticket', {'service_id': 2, **pat('Q1')}).get_json()['code']
    finally: r.execute("UPDATE services SET close_time=? WHERE id=2", (orig,)); r.close()
    assert P(s, '/api/queue/call', {'service_id': 2, 'counter': '1'}).get_json()['code'] == t
    tid = sql('SELECT id FROM tickets WHERE code=?', (t,))[0][0]; assert P(s, f'/api/queue/{tid}/done').status_code == 200
    assert sql('SELECT COUNT(*) FROM visits WHERE ticket_id=?', (tid,))[0][0] == 1
def test_TC_FR_04_duplicate_booking_same_day_rejected():
    j = {'service_id': 3, 'day': TOMORROW, 'slot': '08:00', **pat('D1')}; assert P(client(), '/api/public/book', j).status_code in (200, 201)
    assert P(client(), '/api/public/book', {**j, 'slot': '08:30'}).status_code == 409
def test_TC_FR_05_module_dependency_rules():
    a = client('admin'); r = P(a, '/api/admin/centers', {'name': 'Dependency Test Center', 'barangay': 'Test', 'modules': ['appointments']}); assert r.status_code == 400
    r = P(a, '/api/admin/centers', {'name': 'Dependency OK Center', 'barangay': 'Test', 'modules': ['patients', 'appointments']}); assert r.status_code == 201
    cid = r.get_json()['id']; assert P(a, f'/api/admin/centers/{cid}/modules/patients/toggle').status_code == 409     # appointments depends on patients

# ---------------- security ----------------
ALLOW = {  # (method, url): roles allowed
 ('GET', '/api/queue'): {'admin', 'manager1', 'staff1'}, ('GET', '/api/patients'): {'admin', 'manager1', 'staff1'},
 ('GET', '/api/reports'): {'admin', 'manager1'}, ('GET', '/api/sms'): {'admin', 'manager1'}, ('GET', '/api/advisories'): {'admin', 'manager1'},
 ('GET', '/api/bi'): {'admin', 'manager1'}, ('GET', '/api/audit'): {'admin'}, ('GET', '/api/users'): {'admin'}, ('GET', '/api/admin/centers'): {'admin'}}
@pytest.mark.parametrize('route', sorted(ALLOW))
def test_TC_SEC_01_rbac_matrix(route):
    m, url = route
    for user in PW:
        code = client(user).get(url).status_code; allowed = user in ALLOW[route]
        assert (code == 200) if allowed else (code == 403), f'{user} {url} -> {code}'
    assert client().get(url).status_code == 401
def test_TC_SEC_01b_denied_attempt_is_audited():
    client('staff1').get('/api/reports'); assert sql("SELECT COUNT(*) FROM audit_log WHERE action='access_denied'")[0][0] >= 1
def test_TC_SEC_02_injection_attempts_change_nothing():
    before = sql('SELECT COUNT(*) FROM patients')[0][0]; s = client('staff1')
    for bad in ["' OR 1=1 --", "'; DROP TABLE patients; --", '" UNION SELECT password_hash FROM users --']:
        assert s.get('/api/patients', query_string={'q': bad}).status_code == 200
        assert client().get('/api/public/ticket/' + bad.replace('/', '')).status_code in (200, 404)
        assert P(client(), '/api/login', {'username': bad, 'password': bad}).status_code == 401
    assert sql('SELECT COUNT(*) FROM patients')[0][0] == before and sql("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='patients'")[0][0] == 1
def test_TC_SEC_03_transaction_rolls_back_on_failure(monkeypatch):
    def boom(*a, **k): raise RuntimeError('simulated SMS failure')
    monkeypatch.setattr(A, 'send_sms', boom); n = sql('SELECT COUNT(*) FROM appointments')[0][0]; p = sql('SELECT COUNT(*) FROM patients')[0][0]
    c = A.app.test_client(); c.application.config['PROPAGATE_EXCEPTIONS'] = False
    r = P(c, '/api/public/book', {'service_id': 4, 'day': TOMORROW, 'slot': '10:00', **pat('R1')}); assert r.status_code == 500
    assert sql('SELECT COUNT(*) FROM appointments')[0][0] == n and sql('SELECT COUNT(*) FROM patients')[0][0] == p
def test_TC_SEC_04_audit_records_login_and_actions():
    client('manager1'); assert sql("SELECT COUNT(*) FROM audit_log WHERE action='login'")[0][0] >= 3
    r = sql('SELECT ip, `at`, row_hash FROM audit_log ORDER BY id DESC LIMIT 1')[0]; assert r[1] and len(r[2]) == 64
def test_TC_SEC_05_audit_log_append_only_and_chain_verifies():
    c = raw(); P(client('admin'), '/api/users', {'username': 'x', 'password': 'short', 'full_name': 'x', 'role': 'staff'})
    for stmt in ("UPDATE audit_log SET action='x'", 'DELETE FROM audit_log'):
        with pytest.raises(mysql.connector.Error, match='append-only'): c.execute(stmt)
    c.close(); assert client('admin').get('/api/audit/verify').get_json()['ok'] is True
def test_TC_SEC_05b_tampering_is_detected():
    client('admin'); c = raw()
    pre = A.verify_audit(); assert pre['ok'] is True, f'audit chain was already invalid before tampering: {pre}'
    first = c.execute("SELECT id, action FROM audit_log WHERE row_hash<>'' ORDER BY id LIMIT 1").fetchone(); tid, orig = first
    c.execute('DROP TRIGGER trg_audit_no_update')                                  # attacker with DDL rights removes the guard...
    try:
        c.execute("UPDATE audit_log SET action='tampered' WHERE id=?", (tid,))
        res = A.verify_audit(); assert res['ok'] is False and res.get('broken_at_id') == tid, res    # ...but the hash chain exposes the change
        c.execute('UPDATE audit_log SET action=? WHERE id=?', (orig, tid))
    finally:
        c.execute("CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON audit_log FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='audit_log is append-only'"); c.close()
    post = A.verify_audit(); assert post['ok'] is True, f'chain still invalid after restoring row {tid} (original action {orig!r}): {post}'
def test_TC_SEC_06_passwords_hashed_and_policy_enforced():
    for (h,) in sql('SELECT password_hash FROM users'): assert h.startswith(('scrypt:', 'pbkdf2:')) and 'Passw0rd' not in h
    assert P(client('admin'), '/api/users', {'username': 'weak', 'password': 'short', 'full_name': 'W', 'role': 'staff'}).status_code == 400
def test_TC_SEC_07_csrf_header_required():
    assert A.app.test_client().post('/api/login', json={'username': 'admin', 'password': 'x'}).status_code == 403
def test_TC_SEC_11_https_mode_sets_secure_cookie_and_hsts(monkeypatch):
    monkeypatch.setattr(A, 'TLS_ON', False)
    monkeypatch.setitem(A.app.config, 'SESSION_COOKIE_SECURE', False)
    c = A.app.test_client()
    r0 = P(c, '/api/login', {'username': 'admin', 'password': PW['admin']})
    assert r0.status_code == 200 and 'Strict-Transport-Security' not in r0.headers and 'Secure' not in r0.headers.get('Set-Cookie', '')   # plain-HTTP mode
    monkeypatch.setattr(A, 'TLS_ON', True); monkeypatch.setitem(A.app.config, 'SESSION_COOKIE_SECURE', True)
    r = P(A.app.test_client(), '/api/login', {'username': 'admin', 'password': PW['admin']})
    assert r.status_code == 200 and 'max-age=' in r.headers.get('Strict-Transport-Security', '')
    assert 'Secure' in r.headers.get('Set-Cookie', '') and 'HttpOnly' in r.headers.get('Set-Cookie', '')
def test_TC_SEC_08_db_rejects_invalid_mobile():
    c = raw()
    with pytest.raises(mysql.connector.Error, match='invalid mobile'): c.execute("INSERT INTO patients(patient_no,full_name,birthdate,mobile,created_at) VALUES('X','N','2000-01-01','12345','now')")
    c.close()
def test_TC_SEC_09_db_enforces_capacity_even_if_app_check_bypassed():
    c = raw(); pid = mkpat(c, 9); d = '2030-01-01'
    for i in range(2): c.execute("INSERT INTO appointments(ref,patient_id,service_id,`day`,slot,status,created_at) VALUES(?,?,3,?,'08:00','booked','n')", (f'CAP{i}', pid, d))   # capacity 2
    with pytest.raises(mysql.connector.Error, match='capacity'): c.execute("INSERT INTO appointments(ref,patient_id,service_id,`day`,slot,status,created_at) VALUES('CAP9',?,3,?,'08:00','booked','n')", (pid, d))
    c.close()
def test_TC_SEC_10_finished_ticket_cannot_be_reopened():
    c = raw(); pid = mkpat(c, 10); c.execute("INSERT INTO tickets(code,service_id,`day`,seq,patient_id,status,created_at) VALUES('ZZ-1',1,'2030-01-02',1,?,'done','n')", (pid,))
    with pytest.raises(mysql.connector.Error, match='cannot be reopened'): c.execute("UPDATE tickets SET status='waiting' WHERE code='ZZ-1'")
    c.close()

# ---------------- performance (index regression) ----------------
def test_TC_PERF_01_hot_queries_use_indexes():
    idx = {(r[0], r[1]) for r in sql('SELECT index_name, column_name FROM information_schema.statistics WHERE table_schema=DATABASE() AND seq_in_index=1')}
    for want in (('ix_patients_name_bd', 'full_name'), ('ix_visits_day_service', 'day'), ('ix_visits_patient_day', 'patient_id'), ('ix_tickets_day', 'day'), ('ix_appt_day_status', 'day')): assert want in idx, want
    # Plans are only meaningful on realistic volumes (the test schema is nearly empty), so check them on the real schema, read-only.
    c = ha.connect(SRC_DB); k = c.cursor()
    try:
        k.execute('SELECT COUNT(*) FROM visits'); n = k.fetchone()[0]
        if n < 1000: pytest.skip('real schema has too few visits for a meaningful plan check')
        def key(q, p):
            k.execute('EXPLAIN ' + q, p); cols = [d[0] for d in k.description]; return ' '.join(str(dict(zip(cols, r)).get('key')) for r in k.fetchall())
        k.execute('SELECT MAX(`day`) FROM visits'); hi = dt.date.fromisoformat(k.fetchone()[0]); lo = (hi - dt.timedelta(days=29)).isoformat()
        k.execute('SELECT full_name,birthdate,id FROM patients LIMIT 1'); nm, bd, pid = k.fetchone()
        assert 'name_birthdate' in key('SELECT * FROM patients WHERE full_name=%s AND birthdate=%s', (nm, bd)) or 'ix_patients_name_bd' in key('SELECT * FROM patients WHERE full_name=%s AND birthdate=%s', (nm, bd))
        assert 'ix_visits_day_service' in key('SELECT service_id,COUNT(*) FROM visits WHERE `day` BETWEEN %s AND %s GROUP BY service_id', (lo, hi.isoformat()))
        assert 'ix_visits_patient_day' in key('SELECT `day` FROM visits WHERE patient_id=%s ORDER BY `day`', (pid,))
    finally: k.close(); c.close()

# ---------------- high availability ----------------
def test_TC_DR_01_backup_restore_roundtrip(tmp_path):
    need_dump_tools(); R = TEST_DB + '_restore'
    try:
        b = ha.backup(TEST_DB, str(tmp_path / 'b')); r = ha.restore(b['path'], R, TEST_DB)
        assert r['checksum_ok'] and r['integrity_check'] == 'ok' and ha.compare(TEST_DB, R)['identical']
    finally: ha.drop_schema(R)
def test_TC_DR_01b_corrupt_backup_is_refused(tmp_path):
    need_dump_tools(); b = ha.backup(TEST_DB, str(tmp_path / 'b')); open(b['path'], 'ab').write(b'x')
    with pytest.raises(RuntimeError): ha.restore(b['path'], TEST_DB + '_restore', TEST_DB)
    assert not ha.schema_exists(TEST_DB + '_restore')
def test_TC_DR_03_replica_detects_divergence():
    need_dump_tools(); R = TEST_DB + '_replica'
    try:
        ha.replicate(TEST_DB, R); assert ha.compare(TEST_DB, R)['identical']
        c = raw(); c.execute("INSERT INTO sms_outbox(mobile,event,message,status,created_at) VALUES('09171234567','t','m','simulated','n')"); c.close()
        assert not ha.compare(TEST_DB, R)['identical']
    finally: ha.drop_schema(R)

# ---------------- ETL ----------------
def test_TC_ETL_01_reconciliation_and_idempotence():
    import etl; r1 = etl.run(); assert all(x['pass'] for x in r1['reconciliation']), r1['reconciliation']
    r2 = etl.run(); assert r2['loaded_visits'] == r1['loaded_visits']
    assert sql('SELECT COUNT(*) FROM fact_visits')[0][0] == r1['loaded_visits'] and sql('SELECT COUNT(*) FROM dim_service')[0][0] >= 3
def test_TC_ETL_02_warehouse_is_deidentified():
    import etl; etl.run(); cols = {r[0] for r in sql('SHOW COLUMNS FROM dim_patient')}
    assert not ({'full_name', 'mobile', 'birthdate'} & cols)
def test_TC_ETL_03_bad_rows_are_rejected_not_loaded():
    import etl; c = raw(); pid = mkpat(c, 33)
    c.execute("INSERT INTO appointments(ref,patient_id,service_id,`day`,slot,status,created_at) VALUES('BAD1',?,1,'not-a-date','08:00','cancelled','n')", (pid,)); c.close()
    r = etl.run(); assert r['rejected'] >= 1 and all(x['pass'] for x in r['reconciliation'])
def test_TC_ETL_04_bi_endpoint_returns_three_plus_visuals():
    d = client('manager1').get('/api/bi').get_json(); assert sum(1 for k in ('visits_by_service', 'monthly_visits', 'avg_wait_by_service', 'no_show_rate_monthly') if k in d) >= 3

# ---------------- NoSQL ----------------
def test_TC_NOSQL_01_event_document_inserted_on_booking():
    import nosql_store as n; before = n.count(); P(client(), '/api/public/book', {'service_id': 1, 'day': TOMORROW, 'slot': '11:00', **pat('N1')}); assert n.count() == before + 1
    d = n.find(event='booking_confirmation', limit=1)[0]; assert d['payload']['service'] == 'GC' and len(d['mobile_last4']) == 4 and 'mobile' not in d
def test_TC_NOSQL_02_query_filter_by_event():
    import nosql_store as n; assert all(d['event'] == 'booking_confirmation' for d in n.find(event='booking_confirmation'))
    assert client('manager1').get('/api/events').get_json()['total'] >= 1 and client('staff1').get('/api/events').status_code == 403
def test_TC_NOSQL_03_update_and_error_case():
    import nosql_store as n; did = n.find(limit=1)[0].doc_id; n.set_status(did, 'sent'); assert n.find(limit=1)[0]['status'] == 'sent'
    with pytest.raises(ValueError): n.set_status(did, 'bogus')
    with pytest.raises(KeyError): n.set_status(999999, 'sent')

# ---------------- stored procedures (migration 005) ----------------
def need_procedures():
    n = sql("SELECT COUNT(*) FROM information_schema.routines WHERE routine_schema=%s AND routine_name IN ('sp_book_appointment','sp_complete_ticket')", (TEST_DB,))[0][0]
    if n < 2: pytest.skip('apply db/migrations/mysql/005_stored_procedures.sql to the source schema first')
def test_TC_SP_01_booking_procedure_inserts_and_rejects_duplicate():
    need_procedures(); r = raw(); pid = mkpat(r, 'SP1')
    try:
        r.execute('CALL sp_book_appointment(?,?,?,?,?,?,@aid)', ('AP-SP0001', pid, 4, TOMORROW, '14:00', 'n')); aid = r.execute('SELECT @aid').fetchone()[0]
        assert sql('SELECT status FROM appointments WHERE id=?', (aid,))[0][0] == 'booked'
        with pytest.raises(mysql.connector.Error, match='already has a booking'): r.execute('CALL sp_book_appointment(?,?,?,?,?,?,@aid)', ('AP-SP0002', pid, 4, TOMORROW, '14:30', 'n'))
        assert sql('SELECT COUNT(*) FROM appointments WHERE patient_id=?', (pid,))[0][0] == 1          # the rejected call changed nothing
    finally: r.close()
def test_TC_SP_02_booking_procedure_enforces_slot_capacity():
    need_procedures(); r = raw(); cap = sql('SELECT capacity_per_slot FROM services WHERE id=4')[0][0]
    try:
        for i in range(cap): r.execute('CALL sp_book_appointment(?,?,?,?,?,?,@aid)', (f'AP-SPC{i}', mkpat(r, f'SP2{i}'), 4, TOMORROW, '15:00', 'n'))
        with pytest.raises(mysql.connector.Error, match='slot capacity exceeded'): r.execute('CALL sp_book_appointment(?,?,?,?,?,?,@aid)', ('AP-SPCX', mkpat(r, 'SP2x'), 4, TOMORROW, '15:00', 'n'))
        assert sql("SELECT COUNT(*) FROM appointments WHERE service_id=4 AND `day`=? AND slot='15:00'", (TOMORROW,))[0][0] == cap
    finally: r.close()
def test_TC_SP_03_complete_ticket_procedure_creates_visit_once():
    need_procedures()
    r = raw()
    pid = mkpat(r, 'SP3')
    uid = sql(
        'SELECT MIN(id) FROM users WHERE center_id IS NOT NULL'
    )[0][0]
    try:
        r.execute("INSERT INTO tickets(code,service_id,`day`,seq,patient_id,status,counter,created_at,called_at) VALUES('SP-900',4,?,900,?,'called','1','n','n')", (TOMORROW, pid)); tid = r.cur.lastrowid
        r.execute('CALL sp_complete_ticket(?,?,?,@vid)', (tid, uid, 'n')); vid = r.execute('SELECT @vid').fetchone()[0]
        assert sql('SELECT ticket_id FROM visits WHERE id=?', (vid,))[0][0] == tid and sql('SELECT status FROM tickets WHERE id=?', (tid,))[0][0] == 'done'
        with pytest.raises(mysql.connector.Error, match='only a called ticket'): r.execute('CALL sp_complete_ticket(?,?,?,@vid)', (tid, uid, 'n'))
        with pytest.raises(mysql.connector.Error, match='ticket not found'): r.execute('CALL sp_complete_ticket(?,?,?,@vid)', (0, uid, 'n'))
        assert sql('SELECT COUNT(*) FROM visits WHERE ticket_id=?', (tid,))[0][0] == 1
    finally: r.close()