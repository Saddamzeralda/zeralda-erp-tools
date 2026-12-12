# Security Fixes for Zeralda ERP

## P0 - Critical Fixes

### 1. Path Traversal in Static File Serving (`app/app.py`)

**Current (lines 456-475):**
```python
if ".." in filename or filename.startswith("/") or filename.startswith("\\"):
    return JSONResponse(status_code=404, content={"ok": False, "error": "Not found"})
```

**Fixed:**
```python
# Replace lines 456-489 with:
from pathlib import Path

# Strict path traversal prevention
if ".." in filename or filename.startswith("/") or filename.startswith("\\"):
    return JSONResponse(status_code=404, content={"ok": False, "error": "Not found"})

# Reject Windows UNC paths and device names
upper = filename.upper()
for dev in ("CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3",
             "COM4", "LPT1", "LPT2", "LPT3"):
    if upper == dev or upper.startswith(dev + ".") or upper.startswith(dev + "\\"):
        return JSONResponse(status_code=404, content={"ok": False, "error": "Not found"})

safe = os.path.normpath(filename).lstrip("/\\")
candidate = base_dir / safe

try:
    candidate = candidate.resolve()
    base_resolved = base_dir.resolve()
    # Use commonpath for reliable cross-platform check
    if os.path.commonpath([str(candidate), str(base_resolved)]) != str(base_resolved):
        return JSONResponse(status_code=404, content={"ok": False, "error": "Not found"})
    if candidate.is_file():
        return FileResponse(str(candidate))
except (ValueError, OSError):
    pass
```

---

### 2. CSRF Protection - Double Submit Pattern (`app/app.py`)

**Add new CSRF token endpoint and validation:**

```python
# Add after line 318 (after csrf_protection middleware)

# ── CSRF Token Management ───────────────────────────────────────────────────
_CSRF_TOKENS: Dict[str, float] = {}  # token -> expiry timestamp
_CSRF_LOCK = threading.Lock()
_CSRF_TTL = 3600  # 1 hour

def generate_csrf_token() -> str:
    """Generate a new CSRF token."""
    token = secrets.token_urlsafe(32)
    expiry = time.time() + _CSRF_TTL
    with _CSRF_LOCK:
        _CSRF_TOKENS[token] = expiry
    return token

def validate_csrf_token(token: str) -> bool:
    """Validate and consume a CSRF token (one-time use)."""
    if not token:
        return False
    with _CSRF_LOCK:
        expiry = _CSRF_TOKENS.pop(token, None)
    if expiry is None:
        return False
    return time.time() < expiry

def cleanup_csrf_tokens():
    """Remove expired tokens."""
    now = time.time()
    with _CSRF_LOCK:
        expired = [t for t, exp in _CSRF_TOKENS.items() if exp < now]
        for t in expired:
            del _CSRF_TOKENS[t]

# Periodic cleanup
threading.Timer(300, cleanup_csrf_tokens).start()

@router.get("/api/csrf-token")
async def get_csrf_token(request: Request):
    """Get a new CSRF token for the session."""
    user = validate_session(request)
    if not user:
        raise HTTPException(401, detail={"ok": False, "error": "Unauthorized"})
    token = generate_csrf_token()
    return {"ok": True, "csrf_token": token}

# Update csrf_protection middleware to check for token in header/body
# Add after line 306 (after custom header check):
"""
# Check 2: CSRF token (for AJAX/fetch requests)
csrf_token = request.headers.get("X-CSRF-Token") or ""
if not csrf_token:
    # Check body for POST/PUT/PATCH
    if method in ("POST", "PUT", "PATCH"):
        try:
            body = await request.json()
            csrf_token = body.get("_csrf_token", "") if isinstance(body, dict) else ""
        except Exception:
            pass

if not validate_csrf_token(csrf_token):
    log_structured("WARN", "CSRF: invalid or missing token",
                   action="csrf_blocked", path=path, method=method)
    return JSONResponse(
        status_code=403,
        content={"ok": False, "error": "Invalid CSRF token", "code": "CSRF_INVALID_TOKEN"}
    )
"""
```

---

### 3. LibreOffice RCE Mitigation (`app/services/ocr_service.py`)

**Option A: Disable .doc support entirely (safest)**
```python
# In _extract_from_doc_bytes (line 250-261), replace with:
def _extract_from_doc_bytes(payload: bytes) -> str:
    raise RuntimeError(
        "Legacy .doc format is not supported for security reasons. "
        "Please convert to .docx or PDF before uploading."
    )
```

**Option B: Sandbox with Docker (if .doc support required)**
```python
# Add new function:
def _extract_from_doc_sandboxed(payload: bytes) -> str:
    """Extract text from .doc using isolated container."""
    import docker
    client = docker.from_env()
    
    with tempfile.TemporaryDirectory() as tmp_dir:
        src_path = os.path.join(tmp_dir, "input.doc")
        out_path = os.path.join(tmp_dir, "output.txt")
        
        with open(src_path, "wb") as f:
            f.write(payload)
        
        # Run in isolated container with no network, read-only filesystem
        container = client.containers.run(
            "libreoffice/headless:latest",
            command=f"soffice --headless --convert-to txt:Text --outdir {tmp_dir} {src_path}",
            volumes={tmp_dir: {'bind': '/data', 'mode': 'rw'}},
            network_mode="none",
            read_only=True,
            tmpfs={'/tmp': 'size=100m'},
            mem_limit="256m",
            cpu_period=100000,
            cpu_quota=50000,
            remove=True,
            detach=False,
            timeout=90
        )
        
        if os.path.exists(out_path):
            with open(out_path, "rb") as f:
                return _extract_from_txt_bytes(f.read())
        raise RuntimeError("DOC conversion failed in sandbox")
```

---

## P1 - High Priority Fixes

### 4. CORS - Remove Auto-Allow Private IPs (`app/services/security.py`)

**Current (line 319-322):**
```python
try:
    ip = ipaddress.ip_address(host)
    if ip.is_private or ip.is_loopback:
        return True
except ValueError:
    pass
```

**Fixed:**
```python
# Replace with explicit LAN whitelist from env
lan_whitelist = os.getenv("ALLOWED_LAN_IPS", "").strip()
if lan_whitelist:
    allowed_lan = {ip.strip() for ip in lan_whitelist.split(",") if ip.strip()}
    if host in allowed_lan:
        return True
# Remove automatic private IP allowance
```

---

### 5. Session Cookies - Add Security Attributes (`app/app.py`)

**In `security_headers` middleware (after line 207), add:**
```python
# Secure cookie attributes for session cookies
if "set-cookie" in response.headers:
    cookie = response.headers["set-cookie"]
    if "zeralda-auth-token" in cookie or "session_token" in cookie or "zeralda_session" in cookie:
        # Add security attributes if not present
        if "Secure" not in cookie:
            cookie += "; Secure"
        if "HttpOnly" not in cookie:
            cookie += "; HttpOnly"
        if "SameSite" not in cookie:
            cookie += "; SameSite=Lax"
        response.headers["set-cookie"] = cookie
```

---

### 6. Admin API Key Exposure (`app/handlers/ai.py`)

**Current (lines 198-202):**
```python
if REQUIRE_AUTH and (get_user or {}).get("role") not in ("admin", "developer"):
    for pname, pcfg in PROVIDER_CONFIGS.items():
        kf = pcfg.get("api_key_field")
        if kf and isinstance(defaults.get(kf), str) and defaults[kf]:
            defaults[kf] = "••••••••"
```

**Fixed - Never return encrypted keys:**
```python
# Always mask API keys regardless of role
for pname, pcfg in PROVIDER_CONFIGS.items():
    kf = pcfg.get("api_key_field")
    if kf and isinstance(defaults.get(kf), str) and defaults[kf]:
        # Return only key ID/hash for identification, never the encrypted value
        key_value = defaults[kf]
        if key_value.startswith("DPAPI:"):
            # Return last 8 chars of hash for identification
            defaults[kf] = f"DPAPI:****{hashlib.sha256(key_value.encode()).hexdigest()[:8]}"
        else:
            defaults[kf] = "••••••••"

# Add new endpoint for admin to test key validity without exposing it
@router.post("/api/ai/test-key")
async def test_ai_key(request: Request):
    user = require_auth(request, required_role="admin")
    data = await read_json_body(request)
    provider = data.get("provider")
    # Test key without returning it
    # ... validation logic
    return {"ok": True, "valid": True}
```

---

## P2 - Medium Priority Fixes

### 7. Rate Limiting for Store Bulk Operations (`app/handlers/store.py`)

**Add to `bulk_write_store` (before line 550):**
```python
# Rate limit bulk writes per user
_BULK_RATE_LIMIT = 10  # max 10 bulk writes per minute
_bulk_rate_state: Dict[str, List[float]] = {}
_bulk_rate_lock = threading.Lock()

def check_bulk_rate_limit(user_key: str) -> bool:
    now = time.time()
    with _bulk_rate_lock:
        bucket = _bulk_rate_state.get(user_key, [])
        recent = [ts for ts in bucket if now - ts < 60]
        if len(recent) >= _BULK_RATE_LIMIT:
            return True
        recent.append(now)
        _bulk_rate_state[user_key] = recent
    return False

# In bulk_write_store:
user_key = user.get("email", "unknown")
if check_bulk_rate_limit(user_key):
    raise HTTPException(429, detail={"ok": False, "error": "Bulk write rate limit exceeded", "code": "RATE_LIMITED"})
```

---

### 8. Remove LICENSE_DEV_BYPASS (`app/app.py`)

**Current (line 350):**
```python
if os.getenv("LICENSE_DEV_BYPASS", "false").lower() == "true":
    return await call_next(request)
```

**Fixed:**
```python
# Remove LICENSE_DEV_BYPASS entirely
# Use feature flag for development testing instead:
if os.getenv("FEATURE_LICENSE_TESTING", "false").lower() == "true" and ENVIRONMENT == "development":
    # Only allow in development with explicit feature flag
    pass  # Still enforce license but with test licenses
```

---

### 9. JWT Secret Rotation API (`app/services/auth.py`)

**Add new endpoints:**
```python
class RotateSecretsRequest(BaseModel):
    rotate_secret_key: bool = False
    rotate_jwt_secret: bool = False

@router.post("/api/auth/rotate-secrets")
async def rotate_secrets(request: Request):
    user = require_auth(request, required_role="developer")  # Only super-admin
    data = await read_json_body(request)
    
    from app.services.security import enforce_production_security
    import secrets
    from pathlib import Path
    
    base_dir = Path(__file__).resolve().parent.parent.parent
    data_dir = base_dir / "data"
    
    results = {}
    
    if data.get("rotate_secret_key"):
        new_secret = secrets.token_hex(32)
        (data_dir / ".secret_key").write_text(new_secret)
        os.environ["SECRET_KEY"] = new_secret
        results["secret_key"] = "rotated"
    
    if data.get("rotate_jwt_secret"):
        new_jwt = secrets.token_hex(32)
        (data_dir / ".jwt_secret").write_text(new_jwt)
        os.environ["JWT_SECRET"] = new_jwt
        # Invalidate all existing sessions
        from app.services import auth as _auth
        _auth.revoke_all_sessions()  # Add this function
        results["jwt_secret"] = "rotated (all sessions revoked)"
    
    log_structured("WARNING", "Secrets rotated", action="secret_rotation",
                   initiator=user.get("email"), rotated=list(results.keys()))
    
    return {"ok": True, "results": results}
```

---

### 10. Audit Integrity Alerting (`app/services/audit.py`)

**Add webhook alert on verification failure:**
```python
def verify_audit_chain() -> Dict[str, Any]:
    # ... existing verification logic ...
    
    if not ok:
        # Send alert webhook
        webhook_url = os.getenv("AUDIT_ALERT_WEBHOOK")
        if webhook_url:
            try:
                requests.post(webhook_url, json={
                    "alert": "audit_chain_failed",
                    "mismatches": mismatches,
                    "timestamp": datetime.datetime.now().isoformat()
                }, timeout=5)
            except Exception:
                pass
        
        # Also log to structured logging
        log_structured("ERROR", "AUDIT CHAIN INTEGRITY FAILURE",
                       action="audit_integrity_failed",
                       mismatches=len(mismatches))
    
    return {"ok": ok, "checked": checked, "mismatches": mismatches}
```

---

## Implementation Checklist

| Priority | Fix | Files to Modify | Status |
|----------|-----|-----------------|--------|
| P0 | Path traversal fix | `app/app.py` | ☐ |
| P0 | CSRF double-submit | `app/app.py`, `app/handlers/store.py` | ☐ |
| P0 | LibreOffice sandbox/disable | `app/services/ocr_service.py` | ☐ |
| P1 | CORS private IP removal | `app/services/security.py` | ☐ |
| P1 | Secure session cookies | `app/app.py` | ☐ |
| P1 | Admin key masking | `app/handlers/ai.py` | ☐ |
| P2 | Bulk write rate limit | `app/handlers/store.py` | ☐ |
| P2 | Remove LICENSE_DEV_BYPASS | `app/app.py` | ☐ |
| P2 | Secret rotation API | `app/services/auth.py`, `app/handlers/auth.py` | ☐ |
| P2 | Audit alerting | `app/services/audit.py` | ☐ |

---

## Testing Commands

```powershell
# Test path traversal
curl -k "https://localhost:8080/..%2f..%2fwindows%2fsystem32%2fdrivers%2fetc%2fhosts"

# Test CSRF
curl -k -X POST "https://localhost:8080/api/store" \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"key":"test","value":"x"}'

# Test rate limiting
for i in {1..15}; do curl -k -X POST "https://localhost:8080/api/store/bulk" ...; done

# Test audit alert
# Corrupt audit log file, then call /api/audit/verify
```