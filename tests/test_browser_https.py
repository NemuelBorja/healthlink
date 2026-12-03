#!/usr/bin/env python3
"""
Combined Browser-to-server HTTPS checker and Pytest module for Healthlink.

Standalone:
  python tests/test_browser_https.py --url https://127.0.0.1:5000 \
      --cafile certs/healthlink.crt.pem

Pytest:
  $env:HEALTHLINK_HTTPS_URL = "https://127.0.0.1:5000"
  $env:HEALTHLINK_HTTPS_CAFILE = "certs/healthlink.crt.pem"
  python -m pytest tests -v

Optional Pytest cookie test:
  $env:HEALTHLINK_HTTPS_SESSION_URL = "https://127.0.0.1:5000/<session-endpoint>"

This checks the browser-facing HTTPS endpoint only, not MySQL TLS.
"""

import argparse
import datetime as dt
import http.client
import json
import os
import ssl
import sys
import urllib.parse
from pathlib import Path

import pytest


DEFAULT_OUTPUT_DIR = "evidence/security"
TIMEOUT = 10.0


def request_https(url, cafile=None, timeout=TIMEOUT):
    """Make a verified HTTPS GET and capture TLS details before HTTP I/O."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("URL must be a valid https:// URL.")

    context = ssl.create_default_context()
    if cafile:
        context.load_verify_locations(cafile=cafile)

    port = parsed.port or 443
    path = urllib.parse.urlunparse(
        ("", "", parsed.path or "/", parsed.params, parsed.query, "")
    )

    conn = http.client.HTTPSConnection(
        parsed.hostname, port, context=context, timeout=timeout
    )

    try:
        # Explicitly complete the TLS handshake and inspect the live socket.
        conn.connect()
        sock = conn.sock
        if sock is None:
            raise ConnectionError("TLS socket was not established.")

        tls_version = sock.version() or "unknown"
        cipher_info = sock.cipher()
        peer_cert = sock.getpeercert()

        # create_default_context verifies the certificate during handshake.
        certificate_valid = bool(peer_cert)

        conn.request(
            "GET",
            path,
            headers={"User-Agent": "Healthlink-HTTPS-Check/1.0"},
        )
        response = conn.getresponse()

        # Copy headers before closing the connection.
        headers = response.headers
        status = response.status
        reason = response.reason
        response.read(1024)

        return {
            "status": status,
            "reason": reason,
            "headers": headers,
            "tls_version": tls_version,
            "cipher": cipher_info[0] if cipher_info else "unknown",
            "certificate": peer_cert,
            "certificate_valid": certificate_valid,
        }
    finally:
        conn.close()


def check_http_redirect(http_url, timeout=TIMEOUT):
    parsed = urllib.parse.urlparse(http_url)
    if parsed.scheme.lower() != "http" or not parsed.hostname:
        raise ValueError("--http-url must be a valid http:// URL.")

    conn = http.client.HTTPConnection(
        parsed.hostname, parsed.port or 80, timeout=timeout
    )
    path = urllib.parse.urlunparse(
        ("", "", parsed.path or "/", parsed.params, parsed.query, "")
    )
    try:
        conn.request(
            "GET",
            path,
            headers={"User-Agent": "Healthlink-HTTPS-Check/1.0"},
        )
        response = conn.getresponse()
        status = response.status
        location = response.getheader("Location")
        response.read(512)
        return status, location
    finally:
        conn.close()


def hsts_is_valid(headers):
    hsts = headers.get("Strict-Transport-Security")
    if not hsts:
        return False
    for part in hsts.split(";"):
        key, separator, value = part.strip().partition("=")
        if key.lower() == "max-age" and separator:
            try:
                return int(value) > 0
            except ValueError:
                return False
    return False


def cookie_results(headers):
    """Return (status, detail) for Secure attributes on issued cookies."""
    cookies = headers.get_all("Set-Cookie") or []
    if not cookies:
        return (
            "NOT TESTED",
            "No Set-Cookie header received; test a response that issues a session cookie.",
        )

    insecure = []
    for cookie in cookies:
        attributes = [
            part.strip().lower() for part in cookie.split(";")[1:]
        ]
        if "secure" not in attributes:
            insecure.append(cookie.split(";", 1)[0])

    if insecure:
        return "FAIL", "Cookies missing Secure: " + ", ".join(insecure)
    return "PASS", f"Checked {len(cookies)} Set-Cookie header(s); all include Secure."


def build_checks(result, cafile=None):
    checks = [
        {
            "id": "BHTTPS-01",
            "check": "HTTPS endpoint is reachable",
            "status": "PASS" if result["status"] < 500 else "FAIL",
            "detail": f"HTTP {result['status']} {result['reason']}",
        },
        {
            "id": "BHTTPS-02",
            "check": "TLS protocol is TLS 1.2 or newer",
            "status": "PASS"
            if result["tls_version"] in ("TLSv1.2", "TLSv1.3")
            else "FAIL",
            "detail": (
                f"Negotiated {result['tls_version']}; cipher {result['cipher']}"
            ),
        },
        {
            "id": "BHTTPS-03",
            "check": "Server certificate is trusted and valid",
            "status": "PASS" if result["certificate_valid"] else "FAIL",
            "detail": "Certificate validation succeeded using the system trust store"
            + (f" plus {cafile}" if cafile else ""),
        },
        {
            "id": "BHTTPS-04",
            "check": "Strict-Transport-Security header is present",
            "status": "PASS" if hsts_is_valid(result["headers"]) else "FAIL",
            "detail": result["headers"].get(
                "Strict-Transport-Security", "Header missing or invalid"
            ),
        },
    ]

    cookie_status, cookie_detail = cookie_results(result["headers"])
    checks.append(
        {
            "id": "BHTTPS-05",
            "check": "Session cookies use the Secure attribute",
            "status": cookie_status,
            "detail": cookie_detail,
        }
    )
    return checks


def write_evidence(checks, target_url, http_url=None, output_dir=DEFAULT_OUTPUT_DIR):
    timestamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    output = {
        "run_at": timestamp,
        "target_url": target_url,
        "http_test_url": http_url,
        "checks": checks,
    }

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "E-SEC-04_browser_https_check.json"
    md_path = out_dir / "E-SEC-04_browser_https_check.md"

    json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")

    lines = [
        "# Browser-to-server HTTPS verification (E-SEC-04)",
        "",
        f"- Run: {timestamp}",
        f"- Target: `{target_url}`",
        "- Scope: browser-facing HTTP/TLS endpoint only; MySQL TLS is not tested here.",
        "",
        "| ID | Check | Status | Detail |",
        "|---|---|---|---|",
    ]
    for item in checks:
        detail = str(item["detail"]).replace("|", r"\|").replace("\n", " ")
        lines.append(
            f"| {item['id']} | {item['check']} | {item['status']} | {detail} |"
        )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path, lines


def run_standalone():
    parser = argparse.ArgumentParser(
        description="Check Healthlink browser-facing HTTPS configuration."
    )
    parser.add_argument("--url", required=True, help="HTTPS application URL.")
    parser.add_argument("--cafile", help="Optional PEM CA/certificate file.")
    parser.add_argument("--http-url", help="Optional HTTP URL for redirect testing.")
    parser.add_argument("--timeout", type=float, default=TIMEOUT)
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    checks = []
    try:
        result = request_https(args.url, args.cafile, args.timeout)
        checks.extend(build_checks(result, args.cafile))
    except Exception as exc:
        checks.append(
            {
                "id": "BHTTPS-01",
                "check": "HTTPS endpoint is reachable",
                "status": "FAIL",
                "detail": f"{type(exc).__name__}: {exc}",
            }
        )
        for check_id, name in [
            ("BHTTPS-02", "TLS protocol is TLS 1.2 or newer"),
            ("BHTTPS-03", "Server certificate is trusted and valid"),
            ("BHTTPS-04", "Strict-Transport-Security header is present"),
            ("BHTTPS-05", "Session cookies use the Secure attribute"),
        ]:
            checks.append(
                {
                    "id": check_id,
                    "check": name,
                    "status": "NOT TESTED",
                    "detail": "HTTPS request did not complete.",
                }
            )

    if args.http_url:
        try:
            status, location = check_http_redirect(args.http_url, args.timeout)
            is_https = bool(
                location and urllib.parse.urlparse(location).scheme.lower() == "https"
            )
            checks.append(
                {
                    "id": "BHTTPS-06",
                    "check": "Plain HTTP redirects to HTTPS",
                    "status": "PASS" if 300 <= status < 400 and is_https else "FAIL",
                    "detail": f"HTTP {status}; Location: {location or 'missing'}",
                }
            )
        except Exception as exc:
            checks.append(
                {
                    "id": "BHTTPS-06",
                    "check": "Plain HTTP redirects to HTTPS",
                    "status": "FAIL",
                    "detail": f"{type(exc).__name__}: {exc}",
                }
            )

    json_path, md_path, lines = write_evidence(
        checks, args.url, args.http_url, args.output_dir
    )
    print("\n".join(lines))
    print(f"\nSaved JSON: {json_path}")
    print(f"Saved Markdown: {md_path}")

    if any(item["status"] == "FAIL" for item in checks):
        return 1
    return 0


# ----------------------------- Pytest integration -----------------------------

@pytest.fixture(scope="module")
def https_result():
    url = os.getenv("HEALTHLINK_HTTPS_URL")
    cafile = os.getenv("HEALTHLINK_HTTPS_CAFILE")

    if not url:
        pytest.skip("Set HEALTHLINK_HTTPS_URL to enable browser HTTPS tests.")

    try:
        result = request_https(url, cafile)
    except Exception as exc:
        pytest.fail(f"HTTPS request failed: {type(exc).__name__}: {exc}")

    checks = build_checks(result, cafile)
    write_evidence(checks, url)
    return result


def test_https_endpoint_reachable(https_result):
    assert https_result["status"] < 500, (
        f"HTTPS returned HTTP {https_result['status']}"
    )


def test_tls_version_is_12_or_newer(https_result):
    assert https_result["tls_version"] in ("TLSv1.2", "TLSv1.3"), (
        f"Unsupported or unknown TLS version: {https_result['tls_version']}"
    )


def test_server_certificate_is_valid(https_result):
    assert https_result["certificate_valid"], "Certificate validation failed."


def test_hsts_header_is_enabled(https_result):
    assert hsts_is_valid(https_result["headers"]), (
        "Missing or invalid Strict-Transport-Security max-age."
    )


def test_session_cookie_secure_attribute():
    session_url = os.getenv("HEALTHLINK_HTTPS_SESSION_URL")
    if not session_url:
        pytest.skip(
            "Set HEALTHLINK_HTTPS_SESSION_URL to an endpoint that issues a session cookie."
        )

    cafile = os.getenv("HEALTHLINK_HTTPS_CAFILE")
    try:
        result = request_https(session_url, cafile)
    except Exception as exc:
        pytest.fail(f"Session endpoint request failed: {type(exc).__name__}: {exc}")

    status, detail = cookie_results(result["headers"])
    if status == "NOT TESTED":
        pytest.skip(detail)
    assert status == "PASS", detail


if __name__ == "__main__":
    sys.exit(run_standalone())
