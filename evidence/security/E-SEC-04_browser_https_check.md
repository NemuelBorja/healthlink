# Browser-to-server HTTPS verification (E-SEC-04)

- Run: 2026-12-03T21:10:40+08:00
- Target: `https://127.0.0.1:5000`
- Scope: browser-facing HTTP/TLS endpoint only; MySQL TLS is not tested here.

| ID | Check | Status | Detail |
|---|---|---|---|
| BHTTPS-01 | HTTPS endpoint is reachable | PASS | HTTP 200 OK |
| BHTTPS-02 | TLS protocol is TLS 1.2 or newer | PASS | Negotiated TLSv1.3; cipher TLS_AES_256_GCM_SHA384 |
| BHTTPS-03 | Server certificate is trusted and valid | PASS | Certificate validation succeeded using the system trust store plus certs/healthlink.crt.pem |
| BHTTPS-04 | Strict-Transport-Security header is present | PASS | max-age=31536000 |
| BHTTPS-05 | Session cookies use the Secure attribute | NOT TESTED | No Set-Cookie header received; test a response that issues a session cookie. |
