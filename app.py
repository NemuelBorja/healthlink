"""Healthlink: multi-tenant daily advisory, appointments, queue, SMS outbox and patient records.
Run: pip install flask mysql-connector-python python-dotenv && python app.py
"""

import os
import re
import secrets
import hashlib
import datetime as dt
import json

from types import SimpleNamespace
from contextlib import contextmanager
from functools import wraps
from flask import has_request_context

import mysql.connector
import database
import nosql_store

from flask import Flask, g, request, session, jsonify, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash


BASE = os.path.dirname(os.path.abspath(__file__))
CENTER = os.environ.get('HEALTHLINK_CENTER', 'Paso de Blas Health Station')
MAX_ADVANCE_DAYS = 30
SMS_PROVIDER = os.environ.get('HEALTHLINK_SMS_PROVIDER', '')

app = Flask(
    __name__,
    static_folder=os.path.join(BASE, 'static'),
    static_url_path='/static'
)

kf = os.path.join(BASE, 'secret.key')

if os.environ.get('HEALTHLINK_SECRET'):
    app.secret_key = os.environ['HEALTHLINK_SECRET']
else:
    if not os.path.exists(kf):
        with open(kf, 'w') as f:
            f.write(secrets.token_hex(32))

    with open(kf) as f:
        app.secret_key = f.read().strip()

# Browser <-> app transport security. Set HEALTHLINK_TLS_CERT and HEALTHLINK_TLS_KEY (PEM files; `python tools/make_dev_cert.py` creates a
# self-signed pair for local use) to serve HTTPS directly. Set HEALTHLINK_BEHIND_TLS_PROXY=1 when a reverse proxy terminates TLS in front of the app.
# In either case the session cookie gets the Secure flag and every response carries Strict-Transport-Security. Neither set = plain HTTP (local only).
TLS_CERT, TLS_KEY = os.environ.get('HEALTHLINK_TLS_CERT'), os.environ.get('HEALTHLINK_TLS_KEY')
if bool(TLS_CERT) != bool(TLS_KEY):
    raise RuntimeError('Set both HEALTHLINK_TLS_CERT and HEALTHLINK_TLS_KEY, or neither')
if TLS_CERT and not (os.path.isfile(TLS_CERT) and os.path.isfile(TLS_KEY)):
    raise RuntimeError(f'TLS certificate or key file not found: {TLS_CERT}, {TLS_KEY}')
TLS_ON = bool(TLS_CERT) or os.environ.get('HEALTHLINK_BEHIND_TLS_PROXY') == '1'

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=TLS_ON
)


@app.after_request
def _transport_headers(resp):
    if TLS_ON:
        resp.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    return resp

@app.after_request
def prevent_authenticated_page_cache(response):
    """Prevent browsers from restoring stale authenticated pages."""
    if session.get('uid'):
        response.headers['Cache-Control'] = (
            'no-store, no-cache, must-revalidate, private'
        )
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'

    return response

class Err(Exception):
    def __init__(self, msg, code=400):
        self.msg = msg
        self.code = code


def err(msg, code=400):
    raise Err(msg, code)


@app.errorhandler(Err)
def _e(e):
    return jsonify(error=e.msg), e.code


# ---------------------------------------------------------------------
# MySQL database helpers
# ---------------------------------------------------------------------

def db():
    """Get the request-scoped MySQL connection."""
    if 'db' not in g:
        g.db = database.get_db()

    return g.db


@app.teardown_appcontext
def _close(_):
    """Return the request's connection to the MySQL connection pool."""
    conn = g.pop('db', None)

    if conn is not None:
        try:
            if conn.in_transaction:
                conn.rollback()
        finally:
            conn.close()


TENANT_TABLES = (
    'services', 'availability', 'advisories', 'patients', 'appointments',
    'tickets', 'visits', 'sms_outbox', 'audit_log'
)


def _tenant_sql(sql):
    """Apply row-level tenant predicates to every tenant-owned table read/write.

    SELECTs are rewritten as filtered derived tables, including nested SELECTs.
    UPDATE/DELETE statements receive a tenant predicate. Super Admin operational
    screens use their selected center; platform administration remains global. INSERT ownership is
    enforced by migration 006 triggers using the connection tenant variables.
    """
    if not getattr(g, 'tenant_context_ready', False):
        return sql
    if re.match(r'\s*SELECT\b', sql, re.I):
        for table in TENANT_TABLES:
            pattern = re.compile(
                r'\b(FROM|JOIN)\s+' + re.escape(table) +
                r'(?:\s+(?:AS\s+)?(?!WHERE\b|JOIN\b|LEFT\b|RIGHT\b|INNER\b|OUTER\b|ON\b|GROUP\b|ORDER\b|LIMIT\b|HAVING\b|UNION\b)([a-zA-Z_][a-zA-Z0-9_]*))?', re.I
            )
            def replace(match):
                alias = match.group(2)
                if alias and alias.upper() in {'WHERE','JOIN','LEFT','RIGHT','INNER','OUTER','ON','GROUP','ORDER','LIMIT','HAVING','UNION'}:
                    alias = None
                alias = alias or table
                alias_sql = ' ' + alias
                return (match.group(1) + ' (SELECT * FROM ' + table +
                        ' WHERE tenant_id=@healthlink_tenant_id)' + alias_sql)
            sql = pattern.sub(replace, sql)
    else:
        m = re.match(r'\s*(UPDATE|DELETE\s+FROM)\s+(' + '|'.join(TENANT_TABLES) + r')\b', sql, re.I)
        if m:
            table = m.group(2)
            predicate = 'tenant_id=@healthlink_tenant_id'
            if re.search(r'\bWHERE\b', sql, re.I):
                sql = re.sub(r'\bWHERE\b', 'WHERE ' + predicate + ' AND ', sql, count=1, flags=re.I)
            else:
                sql += ' WHERE ' + predicate
    return sql


def _execute(cursor, sql, args):
    if getattr(g, 'tenant_context_ready', False):
        cursor.execute('SET @healthlink_tenant_id=%s, @healthlink_super=%s',
                       (getattr(g, 'tenant_id', None), int(bool(getattr(g, 'is_super_admin', False)))))
        sql = _tenant_sql(sql)
    cursor.execute(sql.replace('?', '%s'), args)


def q(sql, a=()):
    """Execute a tenant-scoped SELECT and return all rows as dictionaries."""
    cursor = db().cursor(dictionary=True)
    try:
        _execute(cursor, sql, a)
        return cursor.fetchall()
    finally:
        cursor.close()


def one(sql, a=()):
    """Execute a tenant-scoped SELECT and return one row as a dictionary."""
    cursor = db().cursor(dictionary=True)
    try:
        _execute(cursor, sql, a)
        return cursor.fetchone()
    finally:
        cursor.close()


def ex(sql, a=()):
    """Execute a tenant-validated write query and return insert metadata."""
    cursor = db().cursor()
    try:
        _execute(cursor, sql, a)
        return SimpleNamespace(lastrowid=cursor.lastrowid, rowcount=cursor.rowcount)
    finally:
        cursor.close()


@contextmanager
def tx():
    """Manage a MySQL transaction."""
    conn = db()

    if conn.in_transaction:
        raise RuntimeError(
            'A transaction is already active on this connection.'
        )

    conn.start_transaction()

    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


now = lambda: dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
today = lambda: dt.date.today().isoformat()


# ---------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------

def _hash(prev, uid, action, entity, eid, detail, at):
    value = f'{prev}|{uid}|{action}|{entity}|{eid}|{detail}|{at}'
    return hashlib.sha256(value.encode()).hexdigest()


def audit(action, entity=None, eid=None, detail=None):
    """
    Append a hash-chained audit row.

    Each row_hash covers the previous row_hash.
    Starts and commits its own transaction only when one is not
    already active.
    """
    conn = db()
    own = not conn.in_transaction

    if own:
        conn.start_transaction()

    try:
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(
                """
                SELECT row_hash
                FROM audit_log
                WHERE tenant_id <=> %s
                AND row_hash <> ''
                ORDER BY id DESC
                LIMIT 1
                """,
                (getattr(g, 'tenant_id', None),)
            )
            last = cur.fetchone()
        finally:
            cur.close()

        prev = last['row_hash'] if last else '0' * 64

        uid = session.get('uid')
        at = now()
        ip = request.remote_addr if request else None

        row_hash = _hash(
            prev,
            uid,
            action,
            entity,
            eid,
            detail,
            at
        )

        ex(
            '''
            INSERT INTO audit_log
                (user_id, action, entity, entity_id, detail, ip,
                 at, prev_hash, row_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                uid,
                action,
                entity,
                eid,
                detail,
                ip,
                at,
                prev,
                row_hash
            )
        )

        if own:
            conn.commit()

    except BaseException:
        if own:
            conn.rollback()
        raise


def verify_audit(path=None):
    """
    Verify the MySQL audit hash chain.

    During an authenticated request, verify only the current tenant,
    unless the requester is a super admin.

    Outside a request, verify all tenants. This supports internal
    integrity checks and automated tests.
    """
    conn = database.get_db()
    cursor = conn.cursor(dictionary=True, buffered=True)

    try:
        in_request = has_request_context()

        tenant_id = getattr(g, 'tenant_id', None) if in_request else None
        is_super_admin = (
            bool(getattr(g, 'is_super_admin', False))
            if in_request else True
        )

        cursor.execute(
            'SET @healthlink_tenant_id=%s, @healthlink_super=%s',
            (tenant_id, int(is_super_admin))
        )

        if is_super_admin:
            cursor.execute(
                """
                SELECT *
                FROM audit_log
                WHERE row_hash <> ''
                ORDER BY tenant_id, id
                """
            )
        else:
            cursor.execute(
                """
                SELECT *
                FROM audit_log
                WHERE tenant_id = %s AND row_hash <> ''
                ORDER BY id
                """,
                (tenant_id,)
            )

        previous_by_tenant = {}
        checked = 0

        for row in cursor:
            tenant_key = row.get('tenant_id')
            previous = previous_by_tenant.get(tenant_key, '0' * 64)

            expected = _hash(
                previous,
                row['user_id'],
                row['action'],
                row['entity'],
                row['entity_id'],
                row['detail'],
                row['at']
            )

            if row['prev_hash'] != previous or row['row_hash'] != expected:
                return {
                    'ok': False,
                    'broken_at_id': row['id'],
                    'checked': checked
                }

            previous_by_tenant[tenant_key] = row['row_hash']
            checked += 1

        return {'ok': True, 'checked': checked}

    finally:
        try:
            cursor.close()
        finally:
            if conn.in_transaction:
                conn.rollback()


# ---------------------------------------------------------------------
# Request security and permissions
# ---------------------------------------------------------------------

@app.before_request
def _csrf():
    if (
        request.method in ('POST', 'PUT', 'DELETE')
        and request.headers.get('X-Requested-With') != 'healthlink'
    ):
        err('Invalid request.', 403)


ROLE_PERMS = {
    'super_admin': {'*'},
    'center_admin': {'ops', 'advisory', 'sms', 'reports', 'bi'},
    'staff': {'ops'},
}


def can(perm, role=None):
    permissions = ROLE_PERMS.get(role or session.get('role'), set())
    return '*' in permissions or perm in permissions


def login_required(perm='ops'):
    """Enforce authentication and role permission before tenant-scoped work."""
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not session.get('uid'):
                err('Please sign in.', 401)
            if not can(perm or 'ops'):
                audit('access_denied', 'permission', None, f'{perm} via {request.path}')
                err('You do not have permission for this.', 403)
            return f(*a, **k)
        return w
    return deco



@app.before_request
def _resolve_tenant_context():
    """Resolve tenant from the authenticated identity or public center selector."""

    # Homepage and static assets do not need tenant resolution.
    if request.endpoint in ('index', 'static'):
        g.tenant_context_ready = False
        return

    g.tenant_context_ready = True

    role = session.get('role')
    g.is_super_admin = role == 'super_admin'

    # Authenticated users are restricted to their assigned health center.
    if session.get('uid') and not g.is_super_admin:
        g.tenant_id = session.get('center_id')

        if not g.tenant_id:
            err('Your account is not assigned to a health center.', 403)

        return

    # Public visitors and Super Admin operational screens select an active center.
    requested = (
        request.args.get('center')
        or request.headers.get('X-Healthlink-Center')
        or os.environ.get('HEALTHLINK_CENTER', CENTER)
    ).strip()

    conn = db()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute(
            """
            SELECT id, name, code, status
            FROM centers
            WHERE (code=%s OR name=%s)
              AND status='active'
            LIMIT 1
            """,
            (requested, requested)
        )

        center = cur.fetchone()

        if not center:
            cur.execute(
                """
                SELECT id, name, code, status
                FROM centers
                WHERE status='active'
                ORDER BY id
                LIMIT 1
                """
            )
            center = cur.fetchone()

    finally:
        cur.close()

    if not center:
        err('No active health center is configured.', 503)

    g.tenant_id = center['id']
    g.public_center = center



def body():
    return request.get_json(force=True, silent=True) or {}


# ---------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------

def mobile(v):
    v = re.sub(r'[\s-]', '', v or '')

    if re.fullmatch(r'\+639\d{9}', v):
        v = '0' + v[3:]

    if not re.fullmatch(r'09\d{9}', v):
        err(
            'Enter a valid Philippine mobile number (09XXXXXXXXX).'
        )

    return v


def send_sms(pid, mob, event, msg, meta=None):
    """
    Queue an SMS notification.

    An empty SMS_PROVIDER means simulated delivery.
    No real SMS is sent by this implementation.
    """
    status = 'simulated' if not SMS_PROVIDER else 'queued'

    ex(
        '''
        INSERT INTO sms_outbox
            (patient_id, mobile, event, message, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ''',
        (pid, mob, event, msg, status, now())
    )

    try:
        nosql_store.log_event(
            event,
            pid,
            mob,
            msg,
            status,
            {**(meta or {}), 'tenant_id': getattr(g, 'tenant_id', None)}
        )
    except Exception:
        pass


def deps_of(mid):
    return [
        r['depends_on']
        for r in q(
            'SELECT depends_on FROM module_dependencies WHERE module_id=?',
            (mid,)
        )
    ]


def get_patient(d):
    name = ' '.join((d.get('full_name') or '').split())
    bd = d.get('birthdate') or ''

    if not 3 <= len(name) <= 100:
        err('Enter the patient\'s full name.')

    try:
        birthdate = dt.date.fromisoformat(bd)
    except ValueError:
        err('Enter a valid birthdate.')

    if birthdate > dt.date.today():
        err('Birthdate cannot be in the future.')

    mob = mobile(d.get('mobile'))

    # MySQL's default case-insensitive collation handles name matching.
    patient = one(
        '''
        SELECT *
        FROM patients
        WHERE full_name=? AND birthdate=?
        ''',
        (name, bd)
    )

    if patient:
        return patient

    next_id = one(
        'SELECT COALESCE(MAX(id), 0)+1 AS n FROM patients'
    )['n']

    cur = ex(
        '''
        INSERT INTO patients
            (patient_no, full_name, birthdate, sex, barangay,
             mobile, guardian, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        (
            f'HL-{next_id:05d}',
            name,
            bd,
            d.get('sex') or None,
            d.get('barangay') or None,
            mob,
            d.get('guardian') or None,
            now()
        )
    )

    return one(
        'SELECT * FROM patients WHERE id=?',
        (cur.lastrowid,)
    )


def service(sid):
    return (
        one(
            'SELECT * FROM services WHERE id=? AND active=1',
            (sid,)
        )
        or err('Choose a service.')
    )


def all_slots(s):
    start = dt.datetime.strptime(s['open_time'], '%H:%M')
    end = dt.datetime.strptime(s['close_time'], '%H:%M')

    out = []

    while start + dt.timedelta(
        minutes=s['slot_minutes']
    ) <= end:
        out.append(start.strftime('%H:%M'))
        start += dt.timedelta(minutes=s['slot_minutes'])

    return out


def avail(sid, day):
    return (
        one(
            'SELECT status, note FROM availability '
            'WHERE service_id=? AND day=?',
            (sid, day)
        )
        or {'status': 'open', 'note': None}
    )


def slot_list(s, day):
    if avail(s['id'], day)['status'] == 'closed':
        return []

    taken = {
        r['slot']: r['n']
        for r in q(
            """
            SELECT slot, COUNT(*) AS n
            FROM appointments
            WHERE service_id=?
              AND day=?
              AND status IN ('booked', 'checked_in', 'completed')
            GROUP BY slot
            """,
            (s['id'], day)
        )
    }

    current_time = dt.datetime.now().strftime('%H:%M')

    return [
        {
            'time': slot,
            'left': max(
                0,
                s['capacity_per_slot'] - taken.get(slot, 0)
            )
        }
        for slot in all_slots(s)
        if not (day == today() and slot <= current_time)
    ]


def make_ticket(s, pid, appt=None):
    day = today()

    if avail(s['id'], day)['status'] == 'closed':
        err(f"{s['name']} is closed today.")

    if dt.datetime.now().strftime('%H:%M') >= s['close_time']:
        err(
            f"{s['name']} is no longer accepting queue numbers today."
        )

    active_ticket = one(
        """
        SELECT 1
        FROM tickets
        WHERE patient_id=?
          AND service_id=?
          AND day=?
          AND status IN ('waiting', 'called')
        """,
        (pid, s['id'], day)
    )

    if active_ticket:
        err(
            'You already have an active queue number '
            'for this service today.'
        )

    seq = one(
        '''
        SELECT COALESCE(MAX(seq), 0)+1 AS n
        FROM tickets
        WHERE service_id=? AND day=?
        ''',
        (s['id'], day)
    )['n']

    code = f"{s['code']}-{seq:03d}"

    cur = ex(
        """
        INSERT INTO tickets
            (code, service_id, day, seq, patient_id,
             appointment_id, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'waiting', ?)
        """,
        (
            code,
            s['id'],
            day,
            seq,
            pid,
            appt,
            now()
        )
    )

    patient = one(
        'SELECT * FROM patients WHERE id=?',
        (pid,)
    )

    send_sms(
        pid,
        patient['mobile'],
        'queue_number',
        (
            f"Healthlink: your queue number is {code} "
            f"for {s['name']} at {(getattr(g, 'public_center', {}) or {}).get('name', CENTER)}."
        ),
        meta={'code': code}
    )

    return one(
        'SELECT * FROM tickets WHERE id=?',
        (cur.lastrowid,)
    )


# ---------------------------------------------------------------------
# Public endpoints
# ---------------------------------------------------------------------

@app.get('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')


@app.get('/api/public/centers')
def p_centers():
    # Public directory only exposes fields needed to select a booking location.
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT code, name, barangay, (code=%s OR name=%s) AS is_default FROM centers WHERE status='active' ORDER BY name", (CENTER, CENTER))
        return jsonify(cur.fetchall())
    finally:
        cur.close()


@app.get('/api/public/advisory')
def p_adv():
    day = today()

    services = q(
        """
        SELECT *
        FROM services
        WHERE active=1
        """
    )

    availability_rows = q(
        """
        SELECT service_id, status, note
        FROM availability
        WHERE day=?
        """,
        (day,)
    )

    availability_map = {
        row['service_id']: row
        for row in availability_rows
    }

    appointment_rows = q(
        """
        SELECT service_id, slot, COUNT(*) AS n
        FROM appointments
        WHERE day=?
          AND status IN ('booked', 'checked_in', 'completed')
        GROUP BY service_id, slot
        """,
        (day,)
    )

    taken_map = {}

    for row in appointment_rows:
        taken_map.setdefault(row['service_id'], {})[row['slot']] = row['n']

    out = []

    current_time = dt.datetime.now().strftime('%H:%M')

    for s in services:
        availability = availability_map.get(
            s['id'],
            {'status': 'open', 'note': None}
        )

        slots_left = 0

        if availability['status'] != 'closed':
            for slot in all_slots(s):
                if day == today() and slot <= current_time:
                    continue

                taken = taken_map.get(s['id'], {}).get(slot, 0)

                slots_left += max(
                    0,
                    s['capacity_per_slot'] - taken
                )

        out.append({
            'id': s['id'],
            'name': s['name'],
            'hours': f"{s['open_time']}–{s['close_time']}",
            'status': availability['status'],
            'note': availability['note'],
            'slots_left': slots_left
        })

    notices = q(
        """
        SELECT id, title, body, kind
        FROM advisories
        WHERE status='published' AND valid_on=?
        ORDER BY kind='urgent' DESC, id DESC
        """,
        (day,)
    )

    return jsonify(
        center=(getattr(g, 'public_center', {}) or {}).get('name', CENTER),
        day=day,
        services=out,
        notices=notices
    )


@app.get('/api/public/services')
def p_srv():
    return jsonify(
        q(
            'SELECT id, name, open_time, close_time '
            'FROM services WHERE active=1'
        )
    )


@app.get('/api/public/slots')
def p_slots():
    s = service(request.args.get('service_id', type=int))
    day = request.args.get('day', '')

    try:
        selected_day = dt.date.fromisoformat(day)
    except ValueError:
        err('Choose a date.')

    if not (
        dt.date.today()
        <= selected_day
        <= dt.date.today() + dt.timedelta(days=MAX_ADVANCE_DAYS)
    ):
        err(
            f'Bookings are open for the next '
            f'{MAX_ADVANCE_DAYS} days only.'
        )

    return jsonify(slot_list(s, day))


@app.post('/api/public/book')
def p_book():
    d = body()
    s = service(d.get('service_id'))
    day = d.get('day') or ''

    with tx():
        if not (
            dt.date.today().isoformat()
            <= day
            <= (
                dt.date.today()
                + dt.timedelta(days=MAX_ADVANCE_DAYS)
            ).isoformat()
        ):
            err('Choose a valid date.')

        available_slots = [
            x for x in slot_list(s, day)
            if x['time'] == d.get('slot')
        ]

        if not available_slots or available_slots[0]['left'] < 1:
            err(
                'That time is no longer available. '
                'Please choose another.',
                409
            )

        p = get_patient(d)

        existing = one(
            """
            SELECT 1
            FROM appointments
            WHERE patient_id=?
              AND service_id=?
              AND day=?
              AND status IN ('booked', 'checked_in')
            """,
            (p['id'], s['id'], day)
        )

        if existing:
            err(
                'This patient already has a booking '
                'for this service on that day.',
                409
            )

        ref = 'AP-' + secrets.token_hex(3).upper()

        ex(
            """
            INSERT INTO appointments
                (ref, patient_id, service_id, day, slot, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'booked', ?)
            """,
            (
                ref,
                p['id'],
                s['id'],
                day,
                d['slot'],
                now()
            )
        )

        audit('public_booking', 'appointment', None, ref)

        send_sms(
            p['id'],
            p['mobile'],
            'booking_confirmation',
            (
                f"Healthlink: booking {ref} confirmed "
                f"for {s['name']} on {day} at {d['slot']}, {(getattr(g, 'public_center', {}) or {}).get('name', CENTER)}."
            ),
            meta={
                'ref': ref,
                'service': s['code'],
                'day': day,
                'slot': d['slot']
            }
        )

    return jsonify(
        ref=ref,
        service=s['name'],
        day=day,
        slot=d['slot']
    )


@app.post('/api/public/ticket')
def p_ticket():
    d = body()
    s = service(d.get('service_id'))

    with tx():
        t = make_ticket(s, get_patient(d)['id'])

    return jsonify(
        code=t['code'],
        service=s['name']
    )


@app.get('/api/public/ticket/<code>')
def p_track(code):
    t = one(
        """
        SELECT t.*, s.name AS sname
        FROM tickets t
        JOIN services s ON s.id=t.service_id
        WHERE t.code=? AND t.day=?
        """,
        (code.upper(), today())
    ) or err('No queue number found for today.', 404)

    ahead = 0

    if t['status'] == 'waiting':
        ahead = one(
            """
            SELECT COUNT(*) AS n
            FROM tickets
            WHERE service_id=?
              AND day=?
              AND status='waiting'
              AND seq<?
            """,
            (t['service_id'], t['day'], t['seq'])
        )['n']

    current = q(
        """
        SELECT code, counter
        FROM tickets
        WHERE service_id=?
          AND day=?
          AND status='called'
        """,
        (t['service_id'], t['day'])
    )

    return jsonify(
        code=t['code'],
        service=t['sname'],
        status=t['status'],
        counter=t['counter'],
        ahead=ahead,
        now_serving=current
    )


@app.get('/api/public/display')
def p_display():
    out = []

    for s in q('SELECT id, name FROM services WHERE active=1'):
        out.append({
            'name': s['name'],
            'serving': q(
                """
                SELECT code, counter
                FROM tickets
                WHERE service_id=?
                  AND day=?
                  AND status='called'
                ORDER BY called_at
                """,
                (s['id'], today())
            ),
            'next': [
                r['code']
                for r in q(
                    """
                    SELECT code
                    FROM tickets
                    WHERE service_id=?
                      AND day=?
                      AND status='waiting'
                    ORDER BY seq
                    LIMIT 4
                    """,
                    (s['id'], today())
                )
            ]
        })

    return jsonify(
        center=(getattr(g, 'public_center', {}) or {}).get('name', CENTER),
        services=out,
        notices=q(
            """
            SELECT title
            FROM advisories
            WHERE status='published'
              AND valid_on=?
              AND kind='urgent'
            """,
            (today(),)
        )
    )


# ---------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------

fails = {}


@app.post('/api/login')
def login():
    d = body()
    ip = request.remote_addr
    timestamp = dt.datetime.now().timestamp()

    fails[ip] = [
        x for x in fails.get(ip, [])
        if timestamp - x < 300
    ]

    if len(fails[ip]) >= 5:
        err(
            'Too many attempts. Try again in a few minutes.',
            429
        )

    u = one(
        'SELECT u.*, c.name AS center_name FROM users u LEFT JOIN centers c ON c.id=u.center_id WHERE u.username=? AND u.active=1',
        (d.get('username', ''),)
    )

    if (
        not u
        or not check_password_hash(
            u['password_hash'],
            d.get('password', '')
        )
    ):
        fails[ip].append(timestamp)
        err('Incorrect username or password.', 401)

    if u['role'] != 'super_admin' and u.get('center_id') != getattr(g, 'tenant_id', None):
        fails[ip].append(timestamp)
        err('This account does not belong to the selected health center.', 403)

    session.clear()
    session.update(uid=u['id'], role=u['role'], name=u['full_name'],
                   center_id=u.get('center_id'))
    g.is_super_admin = u['role'] == 'super_admin'
    g.tenant_id = u.get('center_id')

    audit('login', 'user', u['id'])

    return jsonify(
        name=u['full_name'],
        role=u['role'],
        center=u.get('center_name') or (getattr(g, 'public_center', {}) or {}).get('name', 'All centers'),
        perms=sorted(ROLE_PERMS.get(u['role'], set()))
    )


@app.post('/api/logout')
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get('/api/me')
def me():
    if session.get('uid'):
        role = session['role']

        return jsonify(
            name=session.get('name'),
            role=role,
            perms=sorted(ROLE_PERMS.get(role, set())),
            center=('All centers' if role == 'super_admin' else (one('SELECT name FROM centers WHERE id=?', (session.get('center_id'),)) or {}).get('name', 'Health center'))
        )

    return jsonify(
        name=None,
        center=(getattr(g, 'public_center', {}) or {}).get('name', CENTER)
    )


# ---------------------------------------------------------------------
# Staff: queue
# ---------------------------------------------------------------------

@app.get('/api/queue')
@login_required()
def queue():
    sid = request.args.get('service_id', type=int)

    return jsonify(
        q(
            """
            SELECT t.id, t.code, t.status, t.counter,
                   t.created_at, t.called_at, p.full_name,
                   (t.appointment_id IS NOT NULL) AS appt
            FROM tickets t
            JOIN patients p ON p.id=t.patient_id
            WHERE t.service_id=? AND t.day=?
            ORDER BY t.seq
            """,
            (sid, today())
        )
    )


@app.post('/api/queue/call')
@login_required()
def q_call():
    d = body()
    sid = d.get('service_id')
    counter = (d.get('counter') or '1')[:10]

    with tx():
        current = one(
            """
            SELECT 1
            FROM tickets
            WHERE service_id=?
              AND day=?
              AND status='called'
              AND counter=?
            """,
            (sid, today(), counter)
        )

        if current:
            err(
                'Complete or skip the current patient '
                'at this counter first.',
                409
            )

        t = one(
            """
            SELECT t.*, p.mobile
            FROM tickets t
            JOIN patients p ON p.id=t.patient_id
            WHERE t.service_id=?
              AND t.day=?
              AND t.status='waiting'
            ORDER BY t.seq
            LIMIT 1
            """,
            (sid, today())
        ) or err('No one is waiting.', 404)

        ex(
            """
            UPDATE tickets
            SET status='called', counter=?, called_at=?
            WHERE id=?
            """,
            (counter, now(), t['id'])
        )

        send_sms(
            t['patient_id'],
            t['mobile'],
            'queue_call',
            (
                f"Healthlink: {t['code']}, "
                f"please proceed to Counter {counter}."
            ),
            meta={
                'code': t['code'],
                'counter': counter
            }
        )

        audit('call', 'ticket', t['id'])

    return jsonify(code=t['code'])


@app.post('/api/queue/<int:tid>/<act>')
@login_required()
def q_act(tid, act):
    with tx():
        t = one(
            """
            SELECT t.*, p.mobile
            FROM tickets t
            JOIN patients p ON p.id=t.patient_id
            WHERE t.id=?
            """,
            (tid,)
        ) or err('Not found.', 404)

        if act == 'recall' and t['status'] == 'called':
            send_sms(
                t['patient_id'],
                t['mobile'],
                'queue_recall',
                (
                    f"Healthlink: reminder, {t['code']} "
                    f"is being called at Counter {t['counter']}."
                )
            )

        elif act == 'skip' and t['status'] == 'called':
            ex(
                """
                UPDATE tickets
                SET status='skipped', finished_at=?
                WHERE id=?
                """,
                (now(), tid)
            )

        elif act == 'requeue' and t['status'] == 'skipped':
            ex(
                """
                UPDATE tickets
                SET status='waiting',
                    counter=NULL,
                    finished_at=NULL
                WHERE id=?
                """,
                (tid,)
            )

        elif act == 'done' and t['status'] == 'called':
            ex(
                """
                UPDATE tickets
                SET status='done', finished_at=?
                WHERE id=?
                """,
                (now(), tid)
            )

            ex(
                """
                INSERT INTO visits
                    (patient_id, service_id, day, ticket_id, handled_by)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    t['patient_id'],
                    t['service_id'],
                    t['day'],
                    tid,
                    session['uid']
                )
            )

            if t['appointment_id']:
                ex(
                    """
                    UPDATE appointments
                    SET status='completed'
                    WHERE id=?
                    """,
                    (t['appointment_id'],)
                )

        else:
            err(
                'That action is not allowed for this queue number.',
                409
            )

        audit(act, 'ticket', tid)

    return jsonify(ok=True)


# ---------------------------------------------------------------------
# Staff: appointments
# ---------------------------------------------------------------------

@app.get('/api/appointments')
@login_required()
def appts():
    return jsonify(
        q(
            """
            SELECT a.id, a.ref, a.slot, a.status,
                   s.name AS service, p.full_name, p.mobile
            FROM appointments a
            JOIN services s ON s.id=a.service_id
            JOIN patients p ON p.id=a.patient_id
            WHERE a.day=?
            ORDER BY a.slot
            """,
            (request.args.get('day') or today(),)
        )
    )


@app.post('/api/appointments/<int:aid>/<act>')
@login_required()
def appt_act(aid, act):
    with tx():
        a = one(
            'SELECT * FROM appointments WHERE id=?',
            (aid,)
        ) or err('Not found.', 404)

        if act == 'checkin' and a['status'] == 'booked':
            if a['day'] != today():
                err(
                    'Check-in is only possible on the appointment day.',
                    409
                )

            make_ticket(
                service(a['service_id']),
                a['patient_id'],
                aid
            )

            ex(
                """
                UPDATE appointments
                SET status='checked_in'
                WHERE id=?
                """,
                (aid,)
            )

        elif act in ('cancel', 'noshow') and a['status'] == 'booked':
            ex(
                'UPDATE appointments SET status=? WHERE id=?',
                (
                    'cancelled' if act == 'cancel' else 'no_show',
                    aid
                )
            )

        else:
            err(
                'That action is not allowed for this booking.',
                409
            )

        audit('appt_' + act, 'appointment', aid)

    return jsonify(ok=True)


# ---------------------------------------------------------------------
# Staff: patients and records
# ---------------------------------------------------------------------

@app.get('/api/patients')
@login_required()
def patients():
    search = '%' + (request.args.get('q') or '') + '%'

    return jsonify(
        q(
            """
            SELECT id, patient_no, full_name, birthdate, mobile
            FROM patients
            WHERE full_name LIKE ? OR patient_no LIKE ?
            ORDER BY full_name
            LIMIT 50
            """,
            (search, search)
        )
    )


@app.post('/api/patients')
@login_required()
def patient_new():
    with tx():
        p = get_patient(body())
        audit('patient_create', 'patient', p['id'])

    return jsonify(p)


@app.get('/api/patients/<int:pid>')
@login_required()
def patient(pid):
    p = one(
        'SELECT * FROM patients WHERE id=?',
        (pid,)
    ) or err('Not found.', 404)

    audit('patient_view', 'patient', pid)

    return jsonify(
        patient=p,
        visits=q(
            """
            SELECT v.id, v.day, s.name AS service,
                   v.remarks, u.full_name AS handled_by
            FROM visits v
            JOIN services s ON s.id=v.service_id
            LEFT JOIN users u ON u.id=v.handled_by
            WHERE v.patient_id=?
            ORDER BY v.day DESC, v.id DESC
            """,
            (pid,)
        ),
        sms=q(
            """
            SELECT event, message, status, created_at
            FROM sms_outbox
            WHERE patient_id=?
            ORDER BY id DESC
            LIMIT 10
            """,
            (pid,)
        )
    )


@app.put('/api/patients/<int:pid>')
@login_required()
def patient_edit(pid):
    d = body()

    with tx():
        one(
            'SELECT 1 FROM patients WHERE id=?',
            (pid,)
        ) or err('Not found.', 404)

        ex(
            """
            UPDATE patients
            SET sex=?, barangay=?, mobile=?, guardian=?
            WHERE id=?
            """,
            (
                d.get('sex') or None,
                d.get('barangay') or None,
                mobile(d.get('mobile')),
                d.get('guardian') or None,
                pid
            )
        )

        audit('patient_edit', 'patient', pid)

    return jsonify(ok=True)


@app.put('/api/visits/<int:vid>')
@login_required()
def visit_edit(vid):
    with tx():
        ex(
            'UPDATE visits SET remarks=? WHERE id=?',
            (
                (body().get('remarks') or '')[:500],
                vid
            )
        )

        audit('visit_remark', 'visit', vid)

    return jsonify(ok=True)


# ---------------------------------------------------------------------
# Staff: advisories and availability
# ---------------------------------------------------------------------

@app.get('/api/advisories')
@login_required('advisory')
def adv_list():
    return jsonify(
        advisories=q(
            'SELECT * FROM advisories ORDER BY id DESC LIMIT 30'
        ),
        services=[
            {
                **s,
                **avail(s['id'], today())
            }
            for s in q(
                'SELECT id, name FROM services WHERE active=1'
            )
        ]
    )


@app.post('/api/advisories')
@login_required('advisory')
def adv_new():
    d = body()

    title = (d.get('title') or '').strip()
    message = (d.get('body') or '').strip()
    day = d.get('valid_on') or today()

    if not title or not message:
        err('Title and message are required.')

    try:
        dt.date.fromisoformat(day)
    except ValueError:
        err('Choose a valid date.')

    with tx():
        cur = ex(
            """
            INSERT INTO advisories
                (title, body, kind, status, valid_on,
                 created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title[:120],
                message[:1000],
                'urgent' if d.get('kind') == 'urgent' else 'notice',
                'draft',
                day,
                session['uid'],
                now()
            )
        )

        audit(
            'advisory_create',
            'advisory',
            cur.lastrowid
        )

    return jsonify(id=cur.lastrowid)


@app.post('/api/advisories/<int:aid>/<act>')
@login_required('advisory')
def adv_act(aid, act):
    if act not in ('publish', 'withdraw'):
        err('Unknown action.')

    with tx():
        ex(
            'UPDATE advisories SET status=? WHERE id=?',
            (
                'published' if act == 'publish' else 'withdrawn',
                aid
            )
        )

        audit('advisory_' + act, 'advisory', aid)

    return jsonify(ok=True)


@app.put('/api/availability')
@login_required('advisory')
def avail_set():
    d = body()
    s = service(d.get('service_id'))

    if d.get('status') not in ('open', 'limited', 'closed'):
        err('Choose open, limited, or closed.')

    with tx():
        ex(
            """
            INSERT INTO availability
                (service_id, day, status, note)
            VALUES (?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE
                status=VALUES(status),
                note=VALUES(note)
            """,
            (
                s['id'],
                today(),
                d['status'],
                (d.get('note') or '')[:200]
            )
        )

        audit('availability', 'service', s['id'])

    return jsonify(ok=True)


# ---------------------------------------------------------------------
# Staff: SMS, reports, users
# ---------------------------------------------------------------------

@app.get('/api/sms')
@login_required('sms')
def sms():
    return jsonify(
        q(
            """
            SELECT event, mobile, message, status, created_at
            FROM sms_outbox
            ORDER BY id DESC
            LIMIT 100
            """
        )
    )


@app.get('/api/reports')
@login_required('reports')
def reports():
    a = request.args.get('from') or today()
    b = request.args.get('to') or today()

    return jsonify(
        frm=a,
        to=b,

        patients=one(
            """
            SELECT COUNT(*) AS n
            FROM patients
            WHERE LEFT(created_at, 10) BETWEEN ? AND ?
            """,
            (a, b)
        )['n'],

        appointments=q(
            """
            SELECT status, COUNT(*) AS n
            FROM appointments
            WHERE day BETWEEN ? AND ?
            GROUP BY status
            """,
            (a, b)
        ),

        visits=q(
            """
            SELECT s.name, COUNT(*) AS n
            FROM visits v
            JOIN services s ON s.id=v.service_id
            WHERE v.day BETWEEN ? AND ?
            GROUP BY s.name
            """,
            (a, b)
        ),

        queue=q(
            """
            SELECT status, COUNT(*) AS n
            FROM tickets
            WHERE day BETWEEN ? AND ?
            GROUP BY status
            """,
            (a, b)
        ),

        avg_wait_min=one(
            """
            SELECT ROUND(
                AVG(
                    TIMESTAMPDIFF(
                        SECOND,
                        created_at,
                        called_at
                    ) / 60
                ),
                1
            ) AS m
            FROM tickets
            WHERE called_at IS NOT NULL
              AND day BETWEEN ? AND ?
            """,
            (a, b)
        )['m'],

        sms=q(
            """
            SELECT status, COUNT(*) AS n
            FROM sms_outbox
            WHERE LEFT(created_at, 10) BETWEEN ? AND ?
            GROUP BY status
            """,
            (a, b)
        )
    )


@app.get('/api/users')
@login_required('users')
def users():
    if session.get('role') == 'super_admin':
        rows = q("SELECT id, username, full_name, role, active, center_id FROM users ORDER BY id")
    else:
        rows = q("SELECT id, username, full_name, role, active, center_id FROM users WHERE center_id=? ORDER BY id", (session.get('center_id'),))
    return jsonify(rows)


@app.post('/api/users')
@login_required('users')
def user_new():
    d = body()

    username = (d.get('username') or '').strip().lower()
    password = d.get('password') or ''
    full_name = (d.get('full_name') or '').strip()

    if not re.fullmatch(r'[a-z0-9._-]{3,30}', username):
        err(
            'Username: 3–30 letters, numbers, dot, dash, underscore.'
        )

    if len(password) < 10:
        err('Password must be at least 10 characters.')

    if not full_name:
        err('Enter the full name.')

    requested_role = d.get('role') if d.get('role') in ('center_admin', 'staff') else 'staff'
    if session.get('role') == 'super_admin':
        requested_role = d.get('role') if d.get('role') in ('center_admin', 'staff') else 'staff'
        target_center = d.get('center_id')
        if not target_center:
            err('Select a health center for this account.')
        if not one('SELECT id FROM centers WHERE id=? AND status=\'active\'', (target_center,)):
            err('Choose an active health center.')
    else:
        target_center = session.get('center_id')
        if requested_role != 'staff':
            err('Center Admins may create Staff accounts only.', 403)

    try:
        with tx():
            ex(
                """
                INSERT INTO users
                    (username, password_hash, full_name, role, center_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (username, generate_password_hash(password), full_name, requested_role, target_center)
            )

            audit('user_create', 'user')

    except mysql.connector.IntegrityError:
        err('That username is taken.', 409)

    return jsonify(ok=True)


@app.post('/api/users/<int:uid>/toggle')
@login_required('users')
def user_toggle(uid):
    if uid == session['uid']:
        err('You cannot deactivate your own account.', 409)

    with tx():
        ex(
            """
            UPDATE users
            SET active=IF(active=1, 0, 1)
            WHERE id=? AND (?=1 OR center_id=?)
            """,
            (uid, int(session.get('role') == 'super_admin'), session.get('center_id'))
        )

        audit('user_toggle', 'user', uid)

    return jsonify(ok=True)


# ---------------------------------------------------------------------
# Central administration: centers and modular installation
# ---------------------------------------------------------------------

def central_admin():
    if not session.get('uid'):
        err('Please sign in.', 401)

    if session.get('role') != 'super_admin':
        err('Super Admin access is required.', 403)


@app.get('/api/admin/overview')
def admin_overview():
    central_admin()

    return jsonify(
        centers=one(
            'SELECT COUNT(*) AS n FROM centers'
        )['n'],

        active=one(
            "SELECT COUNT(*) AS n FROM centers WHERE status='active'"
        )['n'],

        modules=one(
            'SELECT COUNT(*) AS n FROM module_catalog WHERE active=1'
        )['n'],

        installations=one(
            """
            SELECT COUNT(*) AS n
            FROM center_modules
            WHERE status='installed'
            """
        )['n']
    )


@app.get('/api/admin/modules')
def admin_modules():
    central_admin()

    return jsonify(
        q(
            """
            SELECT *
            FROM module_catalog
            WHERE active=1
            ORDER BY category, name
            """
        )
    )


@app.get('/api/admin/centers')
def admin_centers():
    central_admin()

    rows = q(
        """
        SELECT c.*,
            (
                SELECT COUNT(*)
                FROM center_modules cm
                WHERE cm.center_id=c.id
                  AND cm.status='installed'
            ) AS module_count
        FROM centers c
        ORDER BY c.name
        """
    )

    return jsonify(rows)


@app.post('/api/admin/centers')
def admin_center_create():
    central_admin()
    d = body()

    name = (d.get('name') or '').strip()
    barangay = (d.get('barangay') or '').strip()
    address = (d.get('address') or '').strip()

    if len(name) < 3 or not barangay:
        err('Center name and barangay are required.')

    code = re.sub(
        r'[^A-Z0-9]+',
        '-',
        (d.get('code') or name).upper()
    ).strip('-')[:24]

    if not code:
        err('Enter a valid center code.')

    selected = d.get('modules') or []

    if not isinstance(selected, list):
        err('Invalid module selection.')

    available = {
        x['id']: x
        for x in q(
            'SELECT * FROM module_catalog WHERE active=1'
        )
    }

    unknown = [
        x for x in selected
        if x not in available
    ]

    if unknown:
        err('One or more selected modules are unavailable.')

    install = set(selected)

    for mid in list(install):
        dependencies = deps_of(mid)

        missing = [
            x for x in dependencies
            if x not in install
        ]

        if missing:
            required_names = [
                available[x]['name']
                for x in missing
                if x in available
            ]

            err(
                f"{available[mid]['name']} requires: "
                f"{', '.join(required_names)}. "
                f"Select the required modules first."
            )

    try:
        with tx():
            cur = ex(
                """
                INSERT INTO centers
                    (code, name, barangay, address, contact,
                     operating_hours, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    name,
                    barangay,
                    address,
                    (d.get('contact') or '').strip(),
                    (d.get('operating_hours') or '08:00–17:00').strip(),
                    'active',
                    now()
                )
            )

            cid = cur.lastrowid

            # Each center receives its own service rows. This keeps service
            # configuration tenant-owned rather than sharing global records.
            source = one(
                'SELECT tenant_id AS id FROM services GROUP BY tenant_id ORDER BY tenant_id LIMIT 1'
            )
            if source:
                # The BEFORE INSERT tenant trigger derives ownership from the
                # connection's @healthlink_tenant_id. A Super Admin may be
                # viewing a different center while creating this one, so set
                # the request tenant context to the new center for this copy.
                # Restore it immediately so subsequent platform operations
                # and the audit event retain the original selected-center scope.
                previous_tenant_id = g.tenant_id
                try:
                    g.tenant_id = cid
                    ex(
                        '''
                        INSERT INTO services
                            (tenant_id, code, name, open_time, close_time,
                             slot_minutes, capacity_per_slot, active)
                        SELECT ?, code, name, open_time, close_time,
                               slot_minutes, capacity_per_slot, active
                        FROM services WHERE tenant_id=?
                        ''',
                        (cid, source['id'])
                    )
                finally:
                    g.tenant_id = previous_tenant_id

            for mid in selected:
                ex(
                    """
                    INSERT INTO center_modules
                        (center_id, module_id, status, config, installed_at)
                    VALUES (?, ?, 'installed', '{}', ?)
                    """,
                    (cid, mid, now())
                )

            audit('center_create', 'center', cid)

    except mysql.connector.IntegrityError:
        err('That center code is already registered.', 409)

    return jsonify(
        id=cid,
        code=code,
        installed=len(selected)
    ), 201


@app.get('/api/admin/centers/<int:cid>')
def admin_center_detail(cid):
    central_admin()

    center = one(
        'SELECT * FROM centers WHERE id=?',
        (cid,)
    ) or err('Center not found.', 404)

    modules = q(
        """
        SELECT m.*,
               cm.status AS installation_status,
               cm.config,
               cm.installed_at
        FROM module_catalog m
        LEFT JOIN center_modules cm
          ON cm.module_id=m.id
         AND cm.center_id=?
        WHERE m.active=1
        ORDER BY m.category, m.name
        """,
        (cid,)
    )

    return jsonify(
        center=center,
        modules=modules
    )


@app.post('/api/admin/centers/<int:cid>/modules/<mid>/install')
def admin_module_install(cid, mid):
    central_admin()

    one(
        'SELECT id FROM centers WHERE id=?',
        (cid,)
    ) or err('Center not found.', 404)

    module = one(
        'SELECT * FROM module_catalog WHERE id=? AND active=1',
        (mid,)
    ) or err('Module not found.', 404)

    dependencies = deps_of(mid)

    for dep in dependencies:
        installed = one(
            """
            SELECT 1
            FROM center_modules
            WHERE center_id=?
              AND module_id=?
              AND status='installed'
            """,
            (cid, dep)
        )

        if not installed:
            dependency_module = one(
                'SELECT name FROM module_catalog WHERE id=?',
                (dep,)
            )

            dependency_name = (
                dependency_module['name']
                if dependency_module
                else dep
            )

            err(
                f"Install {dependency_name} before installing "
                f"{module['name']}.",
                409
            )

    with tx():
        ex(
            """
            INSERT INTO center_modules
                (center_id, module_id, status, config, installed_at)
            VALUES (?, ?, 'installed', '{}', ?)
            ON DUPLICATE KEY UPDATE
                status='installed',
                installed_at=VALUES(installed_at)
            """,
            (cid, mid, now())
        )

        audit('module_install', 'center_module', cid, mid)

    return jsonify(
        ok=True,
        status='installed'
    )


@app.post('/api/admin/centers/<int:cid>/modules/<mid>/toggle')
def admin_module_toggle(cid, mid):
    central_admin()

    row = one(
        """
        SELECT status
        FROM center_modules
        WHERE center_id=? AND module_id=?
        """,
        (cid, mid)
    ) or err('Module is not installed.', 404)

    new_status = (
        'disabled'
        if row['status'] == 'installed'
        else 'installed'
    )

    if new_status == 'disabled':
        dependents = q(
            """
            SELECT m.name
            FROM center_modules cm
            JOIN module_dependencies d
              ON d.module_id=cm.module_id
            JOIN module_catalog m
              ON m.id=cm.module_id
            WHERE cm.center_id=?
              AND cm.status='installed'
              AND d.depends_on=?
            """,
            (cid, mid)
        )

        if dependents:
            err(
                'Disable dependent modules first: '
                + ', '.join(x['name'] for x in dependents),
                409
            )

    with tx():
        ex(
            """
            UPDATE center_modules
            SET status=?
            WHERE center_id=? AND module_id=?
            """,
            (new_status, cid, mid)
        )

        audit(
            'module_' + new_status,
            'center_module',
            cid,
            mid
        )

    return jsonify(
        ok=True,
        status=new_status
    )


@app.put('/api/admin/centers/<int:cid>/modules/<mid>/config')
def admin_module_config(cid, mid):
    central_admin()

    one(
        """
        SELECT 1
        FROM center_modules
        WHERE center_id=? AND module_id=?
        """,
        (cid, mid)
    ) or err('Install the module before configuring it.', 404)

    cfg = body().get('config')

    if not isinstance(cfg, dict):
        err('Configuration must be an object.')

    with tx():
        ex(
            """
            UPDATE center_modules
            SET config=?
            WHERE center_id=? AND module_id=?
            """,
            (
                json.dumps(cfg),
                cid,
                mid
            )
        )

        audit(
            'module_config',
            'center_module',
            cid,
            mid
        )

    return jsonify(ok=True)


@app.post('/api/admin/centers/<int:cid>/toggle')
def admin_center_toggle(cid):
    central_admin()

    center = one(
        'SELECT status FROM centers WHERE id=?',
        (cid,)
    ) or err('Center not found.', 404)

    status = (
        'inactive'
        if center['status'] == 'active'
        else 'active'
    )

    with tx():
        ex(
            'UPDATE centers SET status=? WHERE id=?',
            (status, cid)
        )

        audit('center_' + status, 'center', cid)

    return jsonify(
        ok=True,
        status=status
    )


# ---------------------------------------------------------------------
# Audit, BI and event endpoints
# ---------------------------------------------------------------------

@app.get('/api/audit')
@login_required('audit')
def audit_list():
    limit = min(
        int(request.args.get('limit', 100)),
        500
    )

    return jsonify(
        q(
            """
            SELECT a.id, a.at, u.username, a.action,
                   a.entity, a.entity_id, a.detail, a.ip
            FROM audit_log a
            LEFT JOIN users u ON u.id=a.user_id
            ORDER BY a.id DESC
            LIMIT ?
            """,
            (limit,)
        )
    )


@app.get('/api/audit/verify')
@login_required('audit')
def audit_verify():
    return jsonify(verify_audit())


@app.get('/api/bi')
@login_required('bi')
def bi():
    import etl
    try:
        if not etl.last_run():
            etl.run()
        return jsonify(dict(etl.bi_summary(), last_run=etl.last_run()))
    except mysql.connector.errors.ProgrammingError as e:
        if e.errno == 1146:   # ER_NO_SUCH_TABLE: migration 004 not applied
            err('Warehouse tables are missing. Apply '
                'db/migrations/mysql/004_warehouse.sql first.', 503)
        raise


@app.post('/api/bi/refresh')
@login_required('bi')
def bi_refresh():
    import etl
    with tx():
        audit('etl_run', 'warehouse')
    return jsonify(etl.run())


@app.get('/api/events')
@login_required('sms')
def events():
    return jsonify(
        available=nosql_store.available(),
        total=nosql_store.count(tenant_id=session.get('center_id') if session.get('role') != 'super_admin' else None),
        events=nosql_store.find(
            request.args.get('event') or None,
            tenant_id=session.get('center_id') if session.get('role') != 'super_admin' else None
        )
    )


# ---------------------------------------------------------------------
# Application startup
# ---------------------------------------------------------------------

# The MySQL schema is built outside the app: apply db/migrations/mysql/001-004 (see docs/INSTALL_APPENDIX_A.md).

if __name__ == '__main__':
    app.run(
        host=os.environ.get('HOST', '127.0.0.1'),
        port=int(os.environ.get('PORT', 5000)),
        ssl_context=(TLS_CERT, TLS_KEY) if TLS_CERT else None
    )
