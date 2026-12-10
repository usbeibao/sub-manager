"""Token (订阅令牌) 管理 API — 支持 personal / corp 双空间"""
from flask import Blueprint, request, jsonify

import models
from auth import admin_required

bp = Blueprint("tokens", __name__)


@bp.get("/api/admin/tokens")
@admin_required
def list_tokens():
    pool = request.args.get("pool")
    return jsonify(models.list_tokens(pool=pool if pool in ("personal", "corp") else None))


@bp.post("/api/admin/tokens")
@admin_required
def create_token():
    data = request.get_json(force=True) or {}
    token_str = models.create_token(
        label=data.get("label", ""),
        node_filter=data.get("node_filter"),
        region_filter=data.get("region_filter"),
        expire_at=data.get("expire_at"),
        include_regex=data.get("include_regex", ""),
        exclude_regex=data.get("exclude_regex", ""),
        traffic_limit_gb=data.get("traffic_limit_gb", 0),
        ip_limit=data.get("ip_limit", 0),
        pool=data.get("pool", "personal"),
        dept=data.get("dept", ""),
        daily_quota_gb=data.get("daily_quota_gb", -1),
        throttle_rate=data.get("throttle_rate", ""),
        xhs_default_region=data.get("xhs_default_region", ""),
    )
    return jsonify({"token": token_str}), 201


@bp.put("/api/admin/tokens/<int:token_id>")
@admin_required
def update_token(token_id):
    data = request.get_json(force=True) or {}
    models.update_token(
        token_id,
        label=data.get("label"),
        node_filter=data.get("node_filter"),
        region_filter=data.get("region_filter"),
        expire_at=data.get("expire_at", models.UNSET),
        include_regex=data.get("include_regex"),
        exclude_regex=data.get("exclude_regex"),
        traffic_limit_gb=data.get("traffic_limit_gb"),
        ip_limit=data.get("ip_limit"),
        dept=data.get("dept"),
        daily_quota_gb=data.get("daily_quota_gb"),
        throttle_rate=data.get("throttle_rate"),
        xhs_default_region=data.get("xhs_default_region"),
    )
    return jsonify({"ok": True})


@bp.get("/api/admin/tokens/<int:token_id>/ips")
@admin_required
def token_ips(token_id):
    return jsonify({"ips": models.token_ips(token_id), "proxy_ips": models.token_proxy_ips(token_id)})


@bp.post("/api/admin/tokens/<int:token_id>/toggle")
@admin_required
def toggle_token(token_id):
    data = request.get_json(force=True) or {}
    models.set_token_enabled(token_id, bool(data.get("enabled", True)))
    return jsonify({"ok": True})


@bp.delete("/api/admin/tokens/<int:token_id>")
@admin_required
def delete_token(token_id):
    models.delete_token(token_id)
    return jsonify({"ok": True})


@bp.post("/api/admin/tokens/<int:token_id>/rotate")
@admin_required
def rotate_token_api(token_id):
    data = request.get_json(silent=True) or {}
    new_tok = models.rotate_token(token_id, rotate_uuid=bool(data.get("rotate_uuid", False)))
    if not new_tok:
        return jsonify({"error": "token 不存在"}), 404
    return jsonify({"ok": True, "token": new_tok})
