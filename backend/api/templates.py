"""模板管理 API — 支持 personal / corp 双空间独立模板与 10 版本回滚"""
from flask import Blueprint, request, jsonify

import models
from auth import super_admin_required as admin_required
from template_safety import sanitize_template

bp = Blueprint("templates", __name__)

PLACEHOLDER = "{{NODES}}"
DEFAULTS = {}
CORP_DEFAULTS = {}


def _req_pool():
    p = request.args.get("pool") or (request.get_json(silent=True) or {}).get("pool")
    return "corp" if p == "corp" else "personal"


def _defaults_for(pool):
    return CORP_DEFAULTS if pool == "corp" else DEFAULTS


def _sandbox_validate_template(target, content, pool="personal"):
    sample_nodes = models.list_nodes(only_enabled=True, pool=pool)
    if not sample_nodes:
        sample_nodes = [{
            "id": 1, "name": "sandbox-us", "type": "reality", "server": "198.51.100.1",
            "port": 443, "region": "us" if pool == "corp" else "jp", "isp": "DMIT", "enabled": True, "pool": pool,
            "params": {"uuid": "00000000-0000-0000-0000-000000000000", "pbk": "a" * 43, "sni": "example.com", "sid": "01ab"},
        }]

    if target == "clash":
        from generators import clash, node_validator
        for is_classic, label in ((False, "Mihomo模式"), (True, "Classic老核模式")):
            try:
                rendered = clash.generate(sample_nodes, template=content, classic=is_classic)
            except Exception as e:
                return f"Clash 模板渲染失败 ({label}): {str(e)[:120]}"
            probs = node_validator.check_clash_config(rendered)
            if probs:
                return f"Clash 模板校验未通过 ({label}): {probs[0]}"
        return None

    if target == "loon":
        from generators import loon
        rendered = loon.generate(sample_nodes, content)
        for sec in ("[General]", "[Proxy]", "[Rule]"):
            if sec not in rendered:
                return f"Loon 模板缺少必要段落 {sec}"
        return None

    if target == "quanx":
        from generators import quanx
        rendered = quanx.generate(sample_nodes, content)
        for sec in ("[general]", "[server_local]", "[policy]"):
            if sec not in rendered:
                return f"圈X 模板缺少必要段落 {sec}"
        return None

    if target == "shadowrocket":
        from generators import shadowrocket
        rendered = shadowrocket.generate_conf(sample_nodes, content)
        for sec in ("[General]", "[Rule]"):
            if sec not in rendered:
                return f"小火箭模板缺少必要段落 {sec}"
        return None

    return None


@bp.get("/api/admin/templates/<target>")
@admin_required
def get_template(target):
    pool = _req_pool()
    content = models.get_template(target, pool=pool)
    req_ph = "{{PROXIES}}" if target == "clash" else PLACEHOLDER
    return jsonify({
        "target": target,
        "pool": pool,
        "content": content or "",
        "has_placeholder": req_ph in (content or ""),
        "history": models.list_template_history(target, pool=pool),
    })


@bp.put("/api/admin/templates/<target>")
@admin_required
def save_template(target):
    pool = _req_pool()
    defs = _defaults_for(pool)
    data = request.get_json(force=True) or {}
    content = data.get("content", "")
    note = data.get("note", "")
    if target not in defs:
        return jsonify({"error": "不支持的模板类型"}), 400
    if not isinstance(content, str) or not content.strip():
        return jsonify({"error": "模板内容不能为空"}), 400
    if sanitize_template(target, content) != content:
        return jsonify({"error": "共享订阅模板不能包含 CA 证书包或密码，请清空对应字段后保存"}), 400
    if target == "clash":
        if "{{PROXIES}}" not in content:
            return jsonify({"error": "Clash 模板必须包含占位符 {{PROXIES}}"}), 400
    else:
        if PLACEHOLDER not in content:
            return jsonify({"error": f"模板必须包含占位符 {PLACEHOLDER}"}), 400

    err = _sandbox_validate_template(target, content, pool=pool)
    if err:
        return jsonify({"error": err}), 400

    models.set_template(target, content, record_history=True, note=note or "手动编辑前备份", pool=pool)
    return jsonify({"ok": True, "pool": pool, "history": models.list_template_history(target, pool=pool)})


@bp.post("/api/admin/templates/<target>/reset")
@admin_required
def reset_template(target):
    pool = _req_pool()
    defs = _defaults_for(pool)
    if target not in defs:
        return jsonify({"error": "无默认模板"}), 404
    models.set_template(target, defs[target], record_history=True, note="恢复默认前备份", pool=pool)
    return jsonify({"ok": True, "pool": pool, "history": models.list_template_history(target, pool=pool)})


@bp.get("/api/admin/templates/<target>/history/<int:hist_id>")
@admin_required
def get_template_history_detail(target, hist_id):
    pool = _req_pool()
    item = models.get_template_history_item(target, hist_id, pool=pool)
    if not item:
        return jsonify({"error": "历史版本不存在"}), 404
    return jsonify(item)


@bp.post("/api/admin/templates/<target>/rollback/<int:hist_id>")
@admin_required
def rollback_template(target, hist_id):
    pool = _req_pool()
    item = models.get_template_history_item(target, hist_id, pool=pool)
    if not item:
        return jsonify({"error": "历史版本不存在"}), 404
    err = _sandbox_validate_template(target, item["content"], pool=pool)
    if err:
        return jsonify({"error": err}), 400
    models.set_template(target, item["content"], record_history=True, note=f"回滚至 #{hist_id} 前备份", pool=pool)
    return jsonify({"ok": True, "pool": pool, "content": item["content"], "history": models.list_template_history(target, pool=pool)})


@bp.get("/api/admin/clash-rules")
@admin_required
def get_clash_rules():
    return jsonify({"rules": models.get_clash_rules(), "default": models.DEFAULT_CLASH_RULES})


@bp.put("/api/admin/clash-rules")
@admin_required
def save_clash_rules():
    data = request.get_json(force=True) or {}
    rules = data.get("rules", [])
    clean = [
        {"rule": str(r["rule"]).strip(), "target": str(r["target"]).strip()}
        for r in rules if isinstance(r, dict) and r.get("rule") and r.get("target")
    ]
    models.set_clash_rules(clean)
    return jsonify({"ok": True, "count": len(clean)})


@bp.post("/api/admin/clash-rules/reset")
@admin_required
def reset_clash_rules():
    models.set_clash_rules(models.DEFAULT_CLASH_RULES)
    return jsonify({"ok": True})
