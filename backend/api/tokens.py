"""Token 管理 API — 支持 personal 与多企业租户 (tenant_id) 严格隔离"""
from flask import Blueprint, request, jsonify
import models, tenants_store
from auth import admin_required, is_super_admin, current_tenant_id

bp = Blueprint("tokens", __name__)

def _guard_token(token_id: int):
    tok = models.get_token_by_id(token_id)
    if not tok:
        return None, (jsonify({"error": "token 不存在"}), 404)
    if not is_super_admin():
        if tok.get("pool") != "corp" or int(tok.get("tenant_id") or 1) != current_tenant_id():
            return None, (jsonify({"error": "无权操作其他空间的订阅令牌"}), 403)
    return tok, None

@bp.get("/api/admin/tokens")
@admin_required
def list_tokens():
    if not is_super_admin():
        return jsonify(models.list_tokens(pool="corp", tenant_id=current_tenant_id()))
    pool = request.args.get("pool")
    tid = request.args.get("tenant_id")
    return jsonify(models.list_tokens(pool=pool if pool in ("personal", "corp") else None, tenant_id=int(tid) if tid else None))

@bp.post("/api/admin/tokens")
@admin_required
def create_token():
    data = request.get_json(force=True) or {}
    if is_super_admin():
        pool = data.get("pool", "personal")
        tid = int(data.get("tenant_id") or 1) if pool == "corp" else 0
        nf = data.get("node_filter")
    else:
        pool, tid = "corp", current_tenant_id()
        allowed_ids = {n["id"] for n in tenants_store.list_nodes_for_tenant(tid)}
        nf = [i for i in (data.get("node_filter") or []) if i in allowed_ids] if data.get("node_filter") else None
    token_str = models.create_token(
        label=data.get("label", ""), node_filter=nf, region_filter=data.get("region_filter"),
        expire_at=data.get("expire_at"), include_regex=data.get("include_regex", ""),
        exclude_regex=data.get("exclude_regex", ""), traffic_limit_gb=data.get("traffic_limit_gb", 0),
        ip_limit=data.get("ip_limit", 0), pool=pool, dept=data.get("dept", ""),
        daily_quota_gb=data.get("daily_quota_gb", -1), throttle_rate=data.get("throttle_rate", ""),
        xhs_default_region=data.get("xhs_default_region", ""), tenant_id=tid,
    )
    return jsonify({"token": token_str, "tenant_id": tid}), 201

@bp.put("/api/admin/tokens/<int:token_id>")
@admin_required
def update_token(token_id):
    tok, err = _guard_token(token_id)
    if err: return err
    data = request.get_json(force=True) or {}
    nf = data.get("node_filter")
    if nf is not None and not is_super_admin():
        allowed_ids = {n["id"] for n in tenants_store.list_nodes_for_tenant(current_tenant_id())}
        nf = [i for i in nf if i in allowed_ids]
    models.update_token(
        token_id, label=data.get("label"), node_filter=nf, region_filter=data.get("region_filter"),
        expire_at=data.get("expire_at", models.UNSET), include_regex=data.get("include_regex"),
        exclude_regex=data.get("exclude_regex"), traffic_limit_gb=data.get("traffic_limit_gb"),
        ip_limit=data.get("ip_limit"), dept=data.get("dept"), daily_quota_gb=data.get("daily_quota_gb"),
        throttle_rate=data.get("throttle_rate"), xhs_default_region=data.get("xhs_default_region"),
    )
    return jsonify({"ok": True})

@bp.get("/api/admin/tokens/<int:token_id>/ips")
@admin_required
def token_ips(token_id):
    _, err = _guard_token(token_id)
    if err: return err
    return jsonify({"ips": models.token_ips(token_id), "proxy_ips": models.token_proxy_ips(token_id)})

@bp.post("/api/admin/tokens/<int:token_id>/toggle")
@admin_required
def toggle_token(token_id):
    _, err = _guard_token(token_id)
    if err: return err
    data = request.get_json(force=True) or {}
    models.set_token_enabled(token_id, bool(data.get("enabled", True)))
    return jsonify({"ok": True})

@bp.delete("/api/admin/tokens/<int:token_id>")
@admin_required
def delete_token(token_id):
    _, err = _guard_token(token_id)
    if err: return err
    models.delete_token(token_id)
    return jsonify({"ok": True})

@bp.post("/api/admin/tokens/<int:token_id>/rotate")
@admin_required
def rotate_token_api(token_id):
    _, err = _guard_token(token_id)
    if err: return err
    data = request.get_json(silent=True) or {}
    new_tok = models.rotate_token(token_id, rotate_uuid=bool(data.get("rotate_uuid", False)))
    return jsonify({"ok": True, "token": new_tok}) if new_tok else (jsonify({"error": "token 不存在"}), 404)
