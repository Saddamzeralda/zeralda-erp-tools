# Security Review

**Review date:** 2026-12-10

**Scope:** Current repository source, with focused verification of authentication, backup routes, client-IP handling, and reported XSS locations.

## Confirmed finding

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | [app/services/auth.py](app/services/auth.py#L298) | 298-327 | Known default administrator password on a fresh install if `DEFAULT_ADMIN_PASSWORD` is not configured | 8/10 |

### 1. Known default administrator password on fresh installs

When the user database is empty, `initialize_default_users()` creates an administrator using `admin@zeralda.dz` / `Admin@2026!` unless `DEFAULT_ADMIN_EMAIL` and `DEFAULT_ADMIN_PASSWORD` are overridden. The checked-in deployment templates do not define `DEFAULT_ADMIN_PASSWORD`.

The initial account is marked `must_change_password`. The server-side `require_auth()` guard blocks normal API access until the password is changed; this is a useful mitigation, but it does not remove the risk of a public, fresh deployment accepting a published default credential. An attacker who authenticates first can use the permitted password-change flow and take over the administrator account.

**Impact:** Administrator account takeover on an internet-accessible fresh deployment where the default password remains active.

**Recommendation:** Do not use a fixed fallback password in production. Fail startup if a strong `DEFAULT_ADMIN_PASSWORD` is absent, or generate a cryptographically random one-time password and communicate it only to the operator. Keep the existing forced-change gate.

**Relevant code:**
- `app/services/auth.py`: default account initialization, `must_change_password` flag, and login response.
- `app/services/security.py`: server-side API guard while a password change is pending.
- `pages/login.html`: client-side forced-change flow.

## Claims not confirmed in the current source

The previous automated report included critical backup-restore/RCE claims, unauthenticated backup downloads, a static password salt, spoofable client-IP handling, and specific stored-XSS locations. Those claims were not confirmed against the current checkout and are intentionally excluded from the findings above:

- The inspected full-backup and restore handlers require an administrator.
- Password hashes use a per-password random salt (`secrets.token_bytes(32)`), with constant-time comparison.
- `get_client_ip()` ignores forwarded headers by default and uses a configured proxy-hop count where applicable.
- The referenced XSS sinks and backup routes did not match the current source at the cited locations.

These are not a guarantee that no other vulnerabilities exist; they indicate only that the cited claims should not be treated as verified findings for this checkout.

## Review limitations

This was a static review. No live deployment was tested, and the default-password finding is conditional on a fresh installation with no operator-provided password override.
