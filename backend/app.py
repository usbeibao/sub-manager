"""
Flask 主入口
"""
import gzip
import os
import secrets
from datetime import timedelta
from flask import Flask, request, jsonify, session, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix
from flask_cors import CORS

import models
import auth
from api.nodes import bp as nodes_bp
from api.tokens import bp as tokens_bp
from api.sub import bp as sub_bp
from api.templates import bp as templates_bp
from api.backup import bp as backup_bp
from api.report import bp as report_bp
from api.corp import bp as corp_bp
from api.tenants import bp as tenants_bp
import tenants_store
import api.templates as templates_mod


def _load_templates_from(subdir):
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), subdir)
    mapping = {"loon": "loon.lcf", "quanx": "quantumult.conf", "clash": "clash.yaml", "shadowrocket": "shadowrocket.conf"}
    out = {}
    for target, fname in mapping.items():
        path = os.path.join(base, fname)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                out[target] = f.read()
    return out


def _load_default_templates():
    """从 templates_default/ 读取用户的真实配置作默认模板"""
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates_default")
    mapping = {"loon": "loon.lcf", "quanx": "quantumult.conf", "clash": "clash.yaml",
               "shadowrocket": "shadowrocket.conf"}
    defaults = {}
    for target, fname in mapping.items():
        path = os.path.join(base, fname)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                defaults[target] = f.read()
    return defaults


def create_app():
    # 静态目录: 优先 /app/static (容器内), 否则用脚本同级 static (本地/其它部署)
    static_dir = "/app/static"
    if not os.path.isdir(static_dir):
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    app = Flask(__name__, static_folder=static_dir, static_url_path="")

    # 可信反代后可开启，用于正确识别 X-Forwarded-Proto/For。
    # 不在反代后部署时不要开启，避免伪造来源 IP。
    proxy_hops = int(os.environ.get("TRUST_PROXY", "0") or "0")
    if proxy_hops > 0:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_hops, x_proto=1, x_host=1)

    # session 密钥: 持久化到 settings, 重启不掉登录
    models.init_db()
    secret = models.get_setting("flask_secret")
    if not secret:
        secret = secrets.token_hex(32)
        models.set_setting("flask_secret", secret)
    app.secret_key = secret
    app.permanent_session_lifetime = timedelta(days=7)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # 默认兼容 HTTP/内网部署；生产 HTTPS/CF 后建议 COOKIE_SECURE=1。
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
        MAX_CONTENT_LENGTH=int(os.environ.get("MAX_CONTENT_LENGTH", str(1024 * 1024))),
    )

    # 前端同源时不需要 CORS; 若前端独立部署, 用环境变量放开
    origins = os.environ.get("CORS_ORIGINS", "")
    if origins:
        CORS(app, origins=origins.split(","), supports_credentials=True)

    auth.init_admin()
    auth.get_push_token()  # 确保生成

    # 加载并初始化默认模板 (用户真实配置)
    defaults = _load_default_templates()
    corp_defaults = _load_templates_from("templates_corp")
    templates_mod.DEFAULTS = defaults
    templates_mod.CORP_DEFAULTS = corp_defaults
    models.init_templates(defaults, pool="personal")
    models.init_templates(corp_defaults, pool="corp")
    models.init_clash_rules()

    # ---- 管理员登录 ----
    @app.post("/api/login")
    def login():
        retry_after = auth.check_login_rate_limit()
        if retry_after:
            return jsonify({"error": f"登录失败次数过多，请 {retry_after} 秒后再试"}), 429

        data = request.get_json(force=True) or {}
        uname = str(data.get("username") or "").strip()
        pw = data.get("password", "")
        if uname.lower() in ("", "admin"):
            if auth.verify_admin_password(pw):
                auth.clear_login_failure()
                auth.login_admin(role="super", tenant_id=0, username="admin")
                return jsonify({"ok": True, "role": "super"})
        else:
            adm = tenants_store.verify_tenant_admin(uname, pw)
            if adm:
                auth.clear_login_failure()
                auth.login_admin(role="tenant", tenant_id=adm["tenant_id"], username=adm["username"])
                return jsonify({"ok": True, "role": "tenant", "tenant_id": adm["tenant_id"]})
        auth.record_login_failure()
        return jsonify({"error": "账号或密码错误（或企业已停用）"}), 401

    @app.post("/api/logout")
    def logout():
        auth.logout_admin()
        return jsonify({"ok": True})

    @app.get("/api/bootstrap")
    def bootstrap_state():
        if not auth._session_valid():
            return jsonify({"is_admin": False})
        if auth.is_super_admin():
            tid = auth.current_tenant_id(request)
            return jsonify({
                "is_admin": True, "role": "super", "username": "admin", "tenant_id": tid,
                "tenants": tenants_store.list_tenants(), "corp_hosts": tenants_store.list_corp_hosts(),
                "nodes": models.list_nodes(), "tokens": models.list_tokens(),
                "push_token": auth.get_push_token(), "corp_policy": models.get_corp_policy(tid),
                "server_billing": models.list_server_billing(role="super"),
                "server_candidates": models.list_server_candidates(),
            })
        tid = auth.current_tenant_id()
        return jsonify({
            "is_admin": True, "role": "tenant", "username": auth.current_username(), "tenant_id": tid,
            "tenants": [tenants_store.get_tenant(tid)], "corp_hosts": [],
            "nodes": tenants_store.list_nodes_for_tenant(tid, redact=True),
            "tokens": models.list_tokens(pool="corp", tenant_id=tid),
            "push_token": "", "corp_policy": models.get_corp_policy(tid),
            "server_billing": models.list_server_billing(pool="corp", role="tenant", tenant_id=tid),
            "server_candidates": [],
        })

    @app.after_request
    def optimize_headers_and_gzip(resp):
        if resp.direct_passthrough and app.testing:
            resp.direct_passthrough = False
        # /vendor/* 静态依赖开启 1 年强缓存，消除每次 F5 跨海 304 往返
        if request.path.startswith("/vendor/") and resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        # 对非流式文本响应启用轻量 Gzip 压缩 (压缩率 ~75%)
        if (
            not resp.direct_passthrough
            and resp.status_code == 200
            and "Content-Encoding" not in resp.headers
            and "gzip" in (request.headers.get("Accept-Encoding") or "").lower()
            and (resp.content_type or "").startswith(("text/", "application/json", "application/javascript"))
        ):
            raw = resp.get_data()
            if len(raw) >= 1024:
                resp.set_data(gzip.compress(raw, compresslevel=5))
                resp.headers["Content-Encoding"] = "gzip"
                resp.headers["Content-Length"] = str(len(resp.get_data()))
                vary = resp.headers.get("Vary", "")
                if "Accept-Encoding" not in vary:
                    resp.headers["Vary"] = (vary + ", Accept-Encoding").strip(", ")
        return resp

    @app.get("/api/me")
    def me():
        return jsonify({"is_admin": auth._session_valid(), "role": auth.current_role(), "tenant_id": auth.current_tenant_id(), "username": auth.current_username()})

    @app.post("/api/change-password")
    @auth.admin_required
    def change_pw():
        data = request.get_json(force=True) or {}
        new = data.get("new_password", "")
        if len(new) < 8:
            return jsonify({"error": "密码至少 8 位"}), 400
        auth.change_admin_password(new) if auth.is_super_admin() else tenants_store.change_tenant_admin_password(auth.current_username(), new)
        return jsonify({"ok": True})

    @app.get("/api/push-token")
    @auth.super_admin_required
    def push_token():
        return jsonify({"push_token": auth.get_push_token()})

    # ---- 业务蓝图 ----
    app.register_blueprint(nodes_bp)
    app.register_blueprint(tokens_bp)
    app.register_blueprint(sub_bp)
    app.register_blueprint(templates_bp)
    app.register_blueprint(backup_bp)
    app.register_blueprint(report_bp)
    app.register_blueprint(corp_bp)
    app.register_blueprint(tenants_bp)

    # ---- 前端静态文件 (Vue 打包后放 /app/static) ----
    @app.get("/")
    def index():
        resp = send_from_directory(app.static_folder, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.errorhandler(413)
    def request_entity_too_large(e):
        return jsonify({"error": "请求内容过大，最大 1MB"}), 413

    @app.errorhandler(404)
    def spa_fallback(e):
        # 非 API/sub 路径回退到前端 (Vue history 路由)
        if request.path.startswith("/api") or request.path.startswith("/sub"):
            return jsonify({"error": "not found"}), 404
        try:
            resp = send_from_directory(app.static_folder, "index.html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp
        except Exception:
            return jsonify({"error": "not found"}), 404

    return app


app = create_app()



@app.after_request
def v381_nocache_html(resp):
    if request.path == "/" and "text/html" in (resp.headers.get("Content-Type") or ""):
        resp.headers["Cache-Control"] = "no-cache"
    return resp

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
