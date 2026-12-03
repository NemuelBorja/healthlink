"""Create a self-signed TLS certificate for LOCAL HTTPS testing of the app (browser <-> app link).
Usage: python tools/make_dev_cert.py            -> certs/healthlink.crt.pem and certs/healthlink.key.pem (valid 365 days, localhost / 127.0.0.1 / ::1)
Then add to .env:  HEALTHLINK_TLS_CERT=certs/healthlink.crt.pem   HEALTHLINK_TLS_KEY=certs/healthlink.key.pem   and start the app: https://127.0.0.1:5000
A self-signed certificate makes browsers warn; that is expected for a local demo. For a real deployment use a certificate from a CA (or a TLS reverse proxy
plus HEALTHLINK_BEHIND_TLS_PROXY=1). The private key is written to certs/ (git-ignored): never commit or submit it. Needs: pip install cryptography"""
import os, sys, ipaddress, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
except ImportError: sys.exit('Install the dependency first: pip install cryptography')
out = os.path.join(ROOT, 'certs'); os.makedirs(out, exist_ok=True)
crt, key = os.path.join(out, 'healthlink.crt.pem'), os.path.join(out, 'healthlink.key.pem')
if os.path.exists(crt) or os.path.exists(key): sys.exit(f'{out} already holds a certificate or key; delete them first to regenerate')
k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost'), x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Healthlink local test')])
now = dt.datetime.now(dt.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1)).not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1')), x509.IPAddress(ipaddress.ip_address('::1'))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(k, hashes.SHA256()))
open(crt, 'wb').write(cert.public_bytes(serialization.Encoding.PEM))
open(key, 'wb').write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
try: os.chmod(key, 0o600)
except OSError: pass
print(f'Created {crt}\nCreated {key}\nSHA-256 fingerprint: {cert.fingerprint(hashes.SHA256()).hex()}')
