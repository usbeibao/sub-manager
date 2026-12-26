"""企业租户与委派子管理员管理 API (仅超级管理员)"""
from flask import Blueprint, request, jsonify
from auth import super_admin_required
import tenants_store

bp = Blueprint("tenants", __name__)

@bp.get("/api/admin/tenants")
@super_admin_required
def api_list_tenants():
    return jsonify({"tenants": tenants_store.list_tenants(), "corp_hosts": tenants_store.list_corp_hosts(),
                    "admins": tenants_store.list_tenant_admins()})

@bp.post("/api/admin/tenants")
@super_admin_required
def api_create_tenant():
    try: return jsonify({"ok": True, "tenant": tenants_store.create_tenant(request.get_json(force=True) or {})}), 201
    except ValueError as e: return jsonify({"error": str(e)}), 400

@bp.put("/api/admin/tenants/<int:tid>")
@super_admin_required
def api_update_tenant(tid):
    try: return jsonify({"ok": True, "tenant": tenants_store.update_tenant(tid, request.get_json(force=True) or {})})
    except ValueError as e: return jsonify({"error": str(e)}), 400

@bp.delete("/api/admin/tenants/<int:tid>")
@super_admin_required
def api_delete_tenant(tid):
    try: tenants_store.delete_tenant(tid); return jsonify({"ok": True})
    except ValueError as e: return jsonify({"error": str(e)}), 400

@bp.get("/api/admin/tenant-admins")
@super_admin_required
def api_list_admins():
    return jsonify({"admins": tenants_store.list_tenant_admins(request.args.get("tenant_id"))})

@bp.post("/api/admin/tenant-admins")
@super_admin_required
def api_create_admin():
    try: return jsonify({"ok": True, "admin": tenants_store.create_tenant_admin(request.get_json(force=True) or {})}), 201
    except ValueError as e: return jsonify({"error": str(e)}), 400

@bp.put("/api/admin/tenant-admins/<int:aid>")
@super_admin_required
def api_update_admin(aid):
    try: return jsonify({"ok": True, "admin": tenants_store.update_tenant_admin(aid, request.get_json(force=True) or {})})
    except ValueError as e: return jsonify({"error": str(e)}), 400

@bp.delete("/api/admin/tenant-admins/<int:aid>")
@super_admin_required
def api_delete_admin(aid):
    tenants_store.delete_tenant_admin(aid)
    return jsonify({"ok": True})
