"""High availability / disaster recovery helpers for the MySQL primary: verified logical backup (mysqldump), restore, snapshot replica, consistency check.
Needs: MySQL client tools (mysql, mysqldump) on PATH, or MYSQL_BIN_DIR in .env. Credentials come from .env (DB_HOST, DB_PORT, DB_USER, DB_PASSWORD);
the password is passed to the tools through the MYSQL_PWD environment variable, never on the command line.
Loading strips DEFINER clauses. Restoring/replicating into another schema rewrites `source`-qualified names (used inside view definitions) so views point at the target schema.
"""
import os, re, glob, hashlib, shutil, subprocess, time, datetime as dt
from pathlib import Path
from dotenv import load_dotenv
import mysql.connector

import certifi

load_dotenv(Path(__file__).resolve().parent / '.env')


def _cfg():
    return dict(
        host=os.getenv('DB_HOST', 'localhost'),
        port=int(os.getenv('DB_PORT', '3306')),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD')
    )


def _ca():
    p = (os.getenv('DB_SSL_CA') or '').strip().strip('"\'')
    if not p:
        return None
    p = os.path.normpath(os.path.expandvars(p))
    return p if os.path.isabs(p) else os.path.join(os.path.dirname(os.path.abspath(__file__)), p)


def _tool(name):
    d = os.getenv('MYSQL_BIN_DIR')
    p = shutil.which(name, path=d) if d else None
    p = p or shutil.which(name)
    if not p:
        raise RuntimeError(
            f'{name} not found: add the MySQL bin folder to PATH or set MYSQL_BIN_DIR in .env'
        )
    return p


def _args():
    c = _cfg()
    a = ['-h', c['host'], '-P', str(c['port']), '-u', c['user']]

    host = c['host'].strip().lower()
    is_local = host in ('localhost', '127.0.0.1', '::1')

    if not is_local:
        ca = _ca() or certifi.where()
        a += [
            f'--ssl-ca={ca}',
            '--ssl-mode=VERIFY_IDENTITY',
        ]

    return a


def _env():
    return dict(os.environ, MYSQL_PWD=_cfg()['password'] or '')


def connect(schema=None):
    c = _cfg()
    kw = dict(c, charset='utf8mb4')

    host = c['host'].strip().lower()
    is_local = host in ('localhost', '127.0.0.1', '::1')

    if not is_local:
        kw.update(
            ssl_ca=_ca() or certifi.where(),
            ssl_verify_cert=True,
            ssl_verify_identity=True,
        )

    if schema:
        kw['database'] = schema

    return mysql.connector.connect(**kw)


def _run(cmd, **kw):
    # stdin=DEVNULL: under pytest on Windows the inherited stdin handle is invalid (WinError 6)
    if 'input' not in kw:
        kw.setdefault('stdin', subprocess.DEVNULL)
    r = subprocess.run(cmd, env=_env(), capture_output=True, **kw)
    if r.returncode:
        raise RuntimeError(
            f'{os.path.basename(cmd[0])} failed: '
            + r.stderr.decode('utf-8', 'replace')[-500:]
        )
    return r


def schema_exists(schema):
    c = connect()
    k = c.cursor()
    k.execute(
        'SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name=%s',
        (schema,)
    )
    n = k.fetchone()[0]
    k.close()
    c.close()
    return bool(n)


def drop_schema(schema):
    c = connect()
    k = c.cursor()
    k.execute(f'DROP DATABASE IF EXISTS `{schema}`')
    k.close()
    c.close()


def create_schema(schema):
    c = connect()
    k = c.cursor()
    k.execute(
        f'CREATE DATABASE `{schema}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci'
    )
    k.close()
    c.close()


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _dump(schema, path, extra=(), tables=()):
    _run([
        _tool('mysqldump')
    ] + _args() + [
        '--single-transaction',
        '--routines',
        '--triggers',
        '--events',
        '--no-tablespaces',
        '--set-gtid-purged=OFF',
        '--default-character-set=utf8mb4',
        f'--result-file={path}'
    ] + list(extra) + [schema] + list(tables))


def _load(path, schema, source_schema=None, tenant_id=None):
    with open(path, "rb") as f:
        data = f.read()

    data = re.sub(
        rb'DEFINER\s*=\s*`[^`]*`@`[^`]*`\s*',
        b'',
        data
    )

    if source_schema and source_schema != schema:
        data = data.replace(
            f'`{source_schema}`.'.encode(),
            f'`{schema}`.'.encode()
        )

    if tenant_id is not None:
        preamble = (
            f"SET @healthlink_tenant_id := {int(tenant_id)};\n"
            "SET @healthlink_super := 0;\n"
        ).encode("utf-8")
        data = preamble + data

    _run(
        [_tool('mysql')] + _args() + [
            '--default-character-set=utf8mb4',
            schema
        ],
        input=data
    )


def backup(schema, dest_dir, keep=7):
    os.makedirs(dest_dir, exist_ok=True)
    t0 = time.time()
    p = os.path.join(
        dest_dir,
        f"healthlink_{dt.datetime.now():%Y%m%d_%H%M%S_%f}.sql"
    )
    _dump(schema, p)
    digest = sha256(p)
    open(p + '.sha256', 'w').write(
        digest + '  ' + os.path.basename(p) + '\\n'
    )

    for old in sorted(glob.glob(os.path.join(dest_dir, 'healthlink_*.sql')))[:-keep]:
        for f in (old, old + '.sha256'):
            os.path.exists(f) and os.remove(f)

    return {
        'path': p,
        'schema': schema,
        'sha256': digest,
        'bytes': os.path.getsize(p),
        'seconds': round(time.time() - t0, 3),
        'at': dt.datetime.now().isoformat(timespec='seconds')
    }


def verify(p):
    exp = open(p + '.sha256').read().split()[0] if os.path.exists(p + '.sha256') else None
    with open(p, 'rb') as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400))
        tail = f.read().decode('utf-8', 'replace')

    return {
        'checksum_ok': exp == sha256(p),
        'integrity_check': 'ok' if '-- Dump completed' in tail
        else 'incomplete dump (completion marker missing)'
    }


def restore(backup_path, target, source_schema):
    """Drops target and rebuilds it from a verified backup."""
    v = verify(backup_path)
    if not (v['checksum_ok'] and v['integrity_check'] == 'ok'):
        raise RuntimeError(f'backup failed verification: {v}')

    t0 = time.time()
    drop_schema(target)
    create_schema(target)
    _load(backup_path, target, source_schema)

    return {'seconds': round(time.time() - t0, 3), **v}


def fingerprint(schema):
    c = connect(schema)
    k = c.cursor()
    out = {}

    k.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema=%s AND table_type='BASE TABLE' ORDER BY table_name",
        (schema,)
    )
    tables = [r[0] for r in k.fetchall()]

    for t in tables:
        k.execute(f'SELECT * FROM `{t}` LIMIT 0')
        n_cols = len(k.description)
        k.fetchall()

        k.execute(
            f'SELECT * FROM `{t}` ORDER BY '
            + ','.join(str(i) for i in range(1, n_cols + 1))
        )

        h = hashlib.sha256()
        n = 0
        for r in k.fetchall():
            h.update(repr(r).encode())
            n += 1

        out[t] = {'rows': n, 'sha': h.hexdigest()[:16]}

    k.close()
    c.close()
    return out


def replicate(primary, replica):
    """Asynchronous snapshot replication: logical dump of primary loaded into
    a freshly created replica schema. Lag is measured against the primary's last write.
    """
    import tempfile

    t0 = time.time()
    fd, p = tempfile.mkstemp(suffix='.sql')
    os.close(fd)

    try:
        _dump(primary, p)
        drop_schema(replica)
        create_schema(replica)
        _load(p, replica, primary)
    finally:
        os.path.exists(p) and os.remove(p)

    return {
        'seconds': round(time.time() - t0, 3),
        'finished_at': time.time()
    }


def compare(primary, replica):
    a, b = fingerprint(primary), fingerprint(replica)
    diff = {
        t: (a[t]['rows'], b.get(t, {}).get('rows', 0))
        for t in a if a[t] != b.get(t)
    }

    return {
        'identical': not diff,
        'tables': len(a),
        'rows_total': sum(v['rows'] for v in a.values()),
        'differences': diff
    }


def _clone_tenant_id(schema, tables):
    """Find the single tenant represented by tenant-scoped reference rows.

    The test fixture copies reference data into one test tenant. Refuse to
    silently merge multiple tenants into one test center.
    """
    c = connect(schema)
    k = c.cursor()

    try:
        tenant_ids = set()

        for table in tables:
            # Table names are supplied by the test harness, not user input.
            if not re.fullmatch(r'[A-Za-z0-9_]+', table):
                raise ValueError(f'Invalid table name: {table!r}')

            k.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.columns
                WHERE table_schema=%s
                  AND table_name=%s
                  AND column_name='tenant_id'
                """,
                (schema, table)
            )

            if not k.fetchone()[0]:
                continue

            k.execute(
                f'SELECT DISTINCT tenant_id FROM `{table}` '
                'WHERE tenant_id IS NOT NULL'
            )

            tenant_ids.update(int(row[0]) for row in k.fetchall())

        if len(tenant_ids) > 1:
            raise RuntimeError(
                'The test harness reference tables contain multiple tenants '
                f'({sorted(tenant_ids)}). Clone one tenant at a time or '
                'provide a tenant-specific reference-data export.'
            )

        if tenant_ids:
            return next(iter(tenant_ids))

        # Fallback for an empty tenant-scoped reference table.
        k.execute('SELECT MIN(id) FROM centers')
        row = k.fetchone()

        if not row or row[0] is None:
            raise RuntimeError(
                f'Cannot determine tenant context: no center exists in {schema}'
            )

        return int(row[0])

    finally:
        k.close()
        c.close()


def clone_schema(src, dst, data_tables=()):
    """Build dst as a fresh copy of src's structure (tables, views, triggers)
    plus the rows of data_tables only. Used by the test suite; src is only read.
    """
    import tempfile

    if src == dst:
        raise ValueError('source and destination schema must differ')

    # Determine the tenant before creating/importing the test schema.
    # The source center IDs are preserved when the centers table is copied.
    tenant_id = _clone_tenant_id(src, data_tables) if data_tables else None

    f1 = tempfile.mkstemp(suffix='.sql')
    f2 = tempfile.mkstemp(suffix='.sql')
    [os.close(f[0]) for f in (f1, f2)]

    try:
        _dump(src, f1[1], extra=['--no-data'])
        drop_schema(dst)
        create_schema(dst)
        _load(f1[1], dst, src)

        if data_tables:
            _dump(
                src,
                f2[1],
                extra=[
                    '--no-create-info',
                    '--skip-triggers',
                    '--complete-insert'
                ],
                tables=data_tables
            )
            _load(
                f2[1],
                dst,
                src,
                tenant_id=tenant_id
            )

    finally:
        for f in (f1[1], f2[1]):
            if os.path.exists(f):
                os.remove(f)
