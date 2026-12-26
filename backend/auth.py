"""v4.0 多角色鉴权: super (超级管理员) / tenant (委派企业管理员) / push_token / report_token"""
import os, time, functools
from flask import session, request, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import models, tenants_store

PUSH_TOKEN_ENV = "PUSH_TOKEN"
_cached_push_token = None
_cached_report_token = None
LOGIN_MAX_FAILS = int(os.environ.get("LOGIN_MAX_FAILS", "5"))
LOGIN_LOCK_SECONDS = int(os.environ.get("LOGIN_LOCK_SECONDS", "60"))
_login_failures = {}


def _client_ip():
    return (request.access_route[0] if request.access_route else request.remote_addr) or "unknown"

def check_login_rate_limit():
    info = _login_failures.get(_client_ip())
    if not info: return None
    cnt, ts = info
    if time.time() - ts > LOGIN_LOCK_SECONDS:
        _login_failures.pop(_client_ip(), None); return None
    return max(1, int(LOGIN_LOCK_SECONDS - (time.time() - ts))) if cnt >= LOGIN_MAX_FAILS else None

def record_login_failure():
    ip, now = _client_ip(), time.time()
    cnt, ts = _login_failures.get(ip, (0, now))
    if now - ts > LOGIN_LOCK_SECONDS: cnt, ts = 0, now
    _login_failures[ip] = (cnt + 1, ts)

def clear_login_failure():
    _login_failures.pop(_client_ip(), None)

def init_admin():
    if models.get_setting("admin_pw_hash"): return
    pw = os.environ.get("ADMIN_PASSWORD")
    if not pw:
        import secrets
        pw = secrets.token_urlsafe(12)
        print(f"[init] 未设置 ADMIN_PASSWORD, 生成临时管理员密码: {pw}", flush=True)
    models.set_setting("admin_pw_hash", generate_password_hash(pw))

def get_push_token():
    global _cached_push_token
    if _cached_push_token: return _cached_push_token
    tok = os.environ.get(PUSH_TOKEN_ENV) or models.get_setting("push_token")
    if not tok:
        import secrets
        tok = secrets.token_urlsafe(24)
        models.set_setting("push_token", tok)
    _cached_push_token = tok
    return tok

def verify_admin_password(password):
    h = models.get_setting("admin_pw_hash")
    return bool(h) and check_password_hash(h, password or "")

def change_admin_password(new_password):
    models.set_setting("admin_pw_hash", generate_password_hash(new_password))

def login_admin(role="super", tenant_id=0, username="admin"):
    session.permanent = True
    session["is_admin"] = True
    session["admin_role"] = role
    session["tenant_id"] = int(tenant_id or 0)
    session["admin_user"] = str(username or "admin")

def logout_admin():
    for k in ("is_admin", "admin_role", "tenant_id", "admin_user"):
        session.pop(k, None)

def current_role() -> str:
    if not session.get("is_admin"): return ""
    return session.get("admin_role") or "super"

def is_super_admin() -> bool:
    return current_role() == "super"

def current_username() -> str:
    return session.get("admin_user") or ("admin" if is_super_admin() else "")

def current_tenant_id(req=None) -> int:
    if current_role() == "tenant":
        return int(session.get("tenant_id") or 1)
    r = req or request
    raw = r.args.get("tenant_id")
    if not raw and r.is_json:
        body = r.get_json(silent=True) or {}
        if isinstance(body, dict): raw = body.get("tenant_id")
    try: return max(1, int(raw)) if raw else 1
    except (TypeError, ValueError): return 1

def _session_valid() -> bool:
    if not session.get("is_admin"): return False
    if current_role() == "tenant":
        if not tenants_store.is_tenant_session_valid(session.get("admin_user", ""), session.get("tenant_id", 0)):
            logout_admin(); return False
    return True

def admin_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not _session_valid():
            return jsonify({"error": "unauthorized"}), 401
        return fn(*args, **kwargs)
    return wrapper

def super_admin_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not _session_valid():
            return jsonify({"error": "unauthorized"}), 401
        if not is_super_admin():
            return jsonify({"error": "仅超级管理员可执行此操作"}), 403
        return fn(*args, **kwargs)
    return wrapper

def push_token_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        auth_h = request.headers.get("Authorization", "")
        tok = auth_h[7:].strip() if auth_h.startswith("Bearer ") else request.args.get("push_token", "")
        if not tok or tok != get_push_token():
            return jsonify({"error": "invalid push token"}), 401
        return fn(*args, **kwargs)
    return wrapper

def get_report_token():
    global _cached_report_token
    if _cached_report_token: return _cached_report_token
    tok = os.environ.get("REPORT_TOKEN") or models.get_setting("report_token")
    if not tok:
        import secrets
        tok = secrets.token_urlsafe(24)
        models.set_setting("report_token", tok)
    _cached_report_token = tok
    return tok

def report_token_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if _session_valid() and is_super_admin(): return fn(*args, **kwargs)
        auth_h = request.headers.get("Authorization", "")
        tok = auth_h[7:].strip() if auth_h.startswith("Bearer ") else request.args.get("report_token", "")
        if not tok or tok != get_report_token():
            return jsonify({"error": "invalid report token"}), 401
        return fn(*args, **kwargs)
    return wrapper
