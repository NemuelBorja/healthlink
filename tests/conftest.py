"""MySQL test harness.

Builds a throw-away schema (default hl_dr_test) as a copy of the real
schema's structure + reference rows (services, centers, modules).

The real schema is only read (mysqldump).

Needs:
- mysql/mysqldump on PATH (or MYSQL_BIN_DIR)
- CREATE/ALL rights on the test schema

Override the name with HEALTHLINK_TEST_DB.
Keep it afterwards with HEALTHLINK_KEEP_TEST_DB=1.
"""

import os
import sys
import tempfile
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ha
from werkzeug.security import generate_password_hash


SRC_DB = os.environ.get("DB_NAME")
TEST_DB = os.environ.get("HEALTHLINK_TEST_DB", "hl_dr_test")

if not SRC_DB:
    pytest.exit("DB_NAME is missing from .env", 2)

if TEST_DB == SRC_DB:
    pytest.exit("HEALTHLINK_TEST_DB must differ from DB_NAME", 2)


REF_TABLES = (
    "centers",
    "module_catalog",
    "module_dependencies",
    "center_modules",
    "services",
)

PW = {
    "admin": "Admin-Test-Passw0rd",
    "manager1": "manager-pass-123",
    "staff1": "staff-pass-1234",
}


def get_test_center_id(connection):
    """Return a valid center ID copied into the test schema."""
    cursor = connection.cursor()
    try:
        cursor.execute("SELECT id FROM centers ORDER BY id LIMIT 1")
        row = cursor.fetchone()

        if not row:
            raise RuntimeError(
                "No center exists in the test schema. "
                "The test harness requires at least one center."
            )

        return row[0]
    finally:
        cursor.close()



try:
    # Clone the real schema and reference data.
    ha.clone_schema(SRC_DB, TEST_DB, REF_TABLES)

    _c = ha.connect(TEST_DB)
    _k = _c.cursor()

    # Create the test super administrator.
    _k.execute(
        """
        INSERT INTO users
            (username, password_hash, full_name, role, center_id, active)
        VALUES
            ('admin', %s, 'Test Admin', 'super_admin', NULL, 1)
        """,
        (generate_password_hash(PW["admin"]),),
    )

    _c.commit()
    _k.close()
    _c.close()

except Exception as e:
    pytest.exit(
        f"Could not build test schema {TEST_DB} from {SRC_DB}: {e}",
        2,
    )


# Configure the application to use the throw-away schema.
D = tempfile.mkdtemp(prefix="hl_test_")

os.environ.update(
    DB_NAME=TEST_DB,
    HEALTHLINK_NOSQL=os.path.join(D, "ev.json"),
    HEALTHLINK_ADMIN_PASSWORD=PW["admin"],
)

def get_test_tenant_id():
    c = ha.connect(TEST_DB)
    k = c.cursor()
    try:
        k.execute("""
            SELECT tenant_id
            FROM services
            WHERE tenant_id IS NOT NULL
            ORDER BY id
            LIMIT 1
        """)
        row = k.fetchone()

        if not row:
            raise RuntimeError(
                "Could not determine the tenant ID from test services."
            )

        return int(row[0])
    finally:
        k.close()
        c.close()


TEST_TENANT_ID = get_test_tenant_id()


# Import only after setting the test database environment.
import app as A


H = {"X-Requested-With": "healthlink"}


def client(user=None):
    c = A.app.test_client()

    if user:
        response = c.post(
            "/api/login",
            json={
                "username": user,
                "password": PW[user],
            },
            headers=H,
        )
        assert response.status_code == 200, (
            f"Login failed for {user}: "
            f"{response.status_code} {response.get_data(as_text=True)}"
        )

    return c


def P(c, url, j=None):
    return c.post(url, json=j or {}, headers=H)


def sql(q, a=()):
    c = ha.connect(TEST_DB)
    k = c.cursor()

    try:
        k.execute(q.replace("?", "%s"), a)
        return k.fetchall()
    finally:
        k.close()
        c.close()


class Raw:
    """Autocommit connection for direct database-level tests."""

    def __init__(self, tenant_id=TEST_TENANT_ID):
        self.c = ha.connect(TEST_DB)
        self.c.autocommit = True
        self.cur = self.c.cursor()

        self.cur.execute("SET SESSION lock_wait_timeout=15")
        self.cur.execute(
            "SET @healthlink_tenant_id = %s",
            (int(tenant_id),)
        )
        self.cur.execute("SET @healthlink_super = 0")

    def execute(self, q, a=()):
        self.cur.execute(q.replace("?", "%s"), a)
        return self.cur

    def close(self):
        self.cur.close()
        self.c.close()


def raw(tenant_id=TEST_TENANT_ID):
    return Raw(tenant_id)


def mkpat(c, n):
    c.execute(
        """
        INSERT INTO patients
            (patient_no, full_name, birthdate, mobile, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            f"T{n}",
            f"Raw Patient {n}",
            "1990-01-01",
            "09170000000",
            "2026-01-01",
        ),
    )
    return c.cur.lastrowid


@pytest.fixture(scope="session")
def test_center_id():
    c = ha.connect(TEST_DB)
    try:
        return get_test_center_id(c)
    finally:
        c.close()


@pytest.fixture(scope="session", autouse=True)
def accounts(test_center_id):
    # Log in as the test super administrator.
    a = client("admin")

    # Create test center administrator and staff through the API.
    for username, role in (
        ("manager1", "center_admin"),
        ("staff1", "staff"),
    ):
        response = P(
            a,
            "/api/users",
            {
                "username": username,
                "password": PW[username],
                "full_name": username.title(),
                "role": role,
                "center_id": test_center_id,
            },
        )

        assert response.status_code in (200, 201), (
            f"Could not create {username}: "
            f"{response.status_code} "
            f"{response.get_data(as_text=True)}"
        )

    yield

    if not os.environ.get("HEALTHLINK_KEEP_TEST_DB"):
        try:
            ha.drop_schema(TEST_DB)
        except Exception as e:
            print(
                "WARNING: could not drop test schema",
                TEST_DB,
                e,
            )