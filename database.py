
import os
from pathlib import Path

import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

# Load .env from the project root
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Validate required configuration
required = ["DB_USER", "DB_PASSWORD", "DB_NAME"]
missing = [
    key for key in required
    if not os.getenv(key)
]

if missing:
    raise RuntimeError(
        f"Missing database configuration: {', '.join(missing)}"
    )

# Optional TLS: set DB_SSL_CA to a CA certificate file to make the connector verify the server certificate.
# Without it the connector still negotiates TLS when the server offers it (MySQL 8.4 does by default), without verification.
def _ca_path():
    """DB_SSL_CA as a readable absolute path (relative paths are resolved from the project folder). Fails with a clear message, not an OpenSSL error."""
    p = (os.getenv("DB_SSL_CA") or '').strip().strip('"\'')
    if not p: return None
    p = os.path.normpath(os.path.expandvars(p))
    if not os.path.isabs(p): p = os.path.join(os.path.dirname(os.path.abspath(__file__)), p)
    try: open(p, 'rb').close()
    except OSError as e:
        raise RuntimeError(f"DB_SSL_CA points to {p}, which cannot be read ({e.strerror}). The MySQL data folder is usually admin-only on Windows: "
                           "copy ca.pem (the public CA certificate, never ca-key.pem) to certs/mysql-ca.pem and set DB_SSL_CA=certs/mysql-ca.pem.") from None
    return p
_ca = _ca_path()
_tls = {'ssl_ca': _ca, 'ssl_verify_cert': True} if _ca else {}

# Create MySQL connection pool
db_pool = pooling.MySQLConnectionPool(
    pool_name="healthlink_pool",
    pool_size=10,
    pool_reset_session=True,
    host=os.getenv("DB_HOST", "localhost"),
    port=int(os.getenv("DB_PORT", "3306")),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    database=os.getenv("DB_NAME"),
    charset="utf8mb4",
    connection_timeout=10,
    # Autocommit ON: a plain SELECT must not open an implicit transaction.
    # Otherwise conn.in_transaction is already True when tx()/audit() run, so
    # tx() raises and audit() never commits. Explicit transactions still work
    # via conn.start_transaction(). Must be a pool option: setting it on the
    # pooled wrapper object does not reach the real connection.
    autocommit=True,
    **_tls
)


def get_db():
    """Obtain a connection from the MySQL connection pool."""
    return db_pool.get_connection()
