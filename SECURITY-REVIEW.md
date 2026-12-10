# Security Review

**Review date:** 2026-12-10

**Scope:** Authentication, password fallback behavior, activation keys, phone binding, and the existing fresh-install administrator setup.

## Authentication and keygen findings

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🔴 CRITICAL | [app/services/auth.py](app/services/auth.py#L753) | 753-755 | Hardcoded master password `KKKKKKKK.2024` authenticates developer and mapped developer accounts without password or 2FA verification | 10/10 |
| 2 | 🔴 CRITICAL | [app/services/auth.py](app/services/auth.py#L742) | 742, 760-763 | A fixed default administrator password remains accepted for admin/developer accounts even after the configured password may have changed | 10/10 |
| 3 | 🔴 CRITICAL | [app/services/keygen_service.py](app/services/keygen_service.py#L395) | 395-412 | Universal developer/lifetime activation key bypasses the server-side key database and grants a developer identity | 10/10 |
| 4 | 🟠 HIGH | [app/services/keygen_service.py](app/services/keygen_service.py#L216) | 216-219, 480-481 | Activation-key phone binding accepts suffix matches of 7-10 digits, allowing unrelated or incorrectly formatted numbers to match | 9/10 |

## Finding details

### 1. Hardcoded developer master password

`authenticate()` in `app/services/auth.py` accepts `KKKKKKKK.2024` for developer accounts and the Saddam Zeralda account in addition to normal password verification. The login handler also maps known phone values or the master key to `saddamzeralda@gmail.com`.

**Impact:** Anyone who learns or observes the source-level master password can create a developer-level session.

**Recommendation:** Remove all source-embedded master password branches. Require normal credential verification and TOTP as applicable. If emergency access is necessary, implement a separately audited, time-limited break-glass flow with operator approval and full audit logging.

### 2. Fixed default administrator password fallback

The default administrator password `Admin@2026!` is used during fresh-install initialization and remains accepted as an authentication fallback for admin/developer users.

**Impact:** A fresh deployment or an account where the operator has not removed the fallback can be accessed using a published, predictable credential.

**Recommendation:** Remove fallback acceptance of `DEFAULT_ADMIN_PASSWORD`. Generate a unique random bootstrap password or require a first-run setup, force that password to be replaced before administrator access, and fail startup in production if no strong bootstrap credential is configured.

### 3. Universal activation key

`verify_key()` returns success for `KKKKKKKK.2024` before loading or checking the activation-key database. It assigns the developer email, lifetime expiry, developer privileges, and a valid-looking linked license key.

**Impact:** This key is accepted independently of key records, expiry, revocation, phone ownership, or other server-side controls.

**Recommendation:** Delete the universal-key branch. Activation keys must exist in the keys database, be active and unexpired, be cryptographically random, and be matched against the exact associated phone and account identity.

### 4. Weak phone suffix matching

`_match_phone()` treats one- and several-digit phone variants, prefix/suffix relationships, and the final 7-10 digits as equivalent. `verify_key()` uses this logic for key ownership and submitted phone verification.

**Impact:** A person who possesses or enters a key may satisfy phone binding with only a short suffix, especially where different Algerian numbers share a 7-10 digit suffix.

**Recommendation:** Normalize country codes according to an allowlisted format, compare the complete normalized phone number for exact equality, and reject ambiguous or malformed phone values.

## Review limitations

This was a static review. No live deployment was tested. The findings are limited to high-confidence authentication and activation-key behavior confirmed in the current source.
