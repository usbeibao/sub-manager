"""
模板管理 API (管理员)
  GET  /api/admin/templates/<target>                  取当前模板内容 + 历史版本列表
  PUT  /api/admin/templates/<target>                  静态沙盒校验通过后保存模板 (自动备份旧版)
  POST /api/admin/templates/<target>/reset            恢复默认模板 (自动备份旧版)
  GET  /api/admin/templates/<target>/history/<hid>    查看指定历史版本内容
  POST /api/admin/templates/<target>/rollback/<hid>   一键回滚到指定历史版本
"""
from flask import Blueprint, request, jsonify

import models
from auth import admin_required
from template_safety import sanitize_template

bp = Blueprint("templates", __name__)

PLACEHOLDER = "{{NODES}}"
DEFAULTS = {}  # 由 app.py 启动时填入


def _sandbox_validate_template(target, content):
    """在落库前用真实/样本节点试渲染并校验结构，拦截缩进错误或悬空策略组引用。"""
    sample_nodes = models.list_nodes(only_enabled=True)
    if not sample_nodes:
        sample_nodes = [{
            "id": 1, "name": "sandbox-jp", "type": "reality", "server": "198.51.100.1",
            "port": 443, "region": "jp", "isp": "DMIT", "enabled": True,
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
    content = models.get_template(target)
    req_ph = "{{PROXIES}}" if target == "clash" else PLACEHOLDER
    return jsonify({
        "target": target,
        "content": content or "",
        "has_placeholder": req_ph in (content or ""),
        "history": models.list_template_history(target),
    })


@bp.put("/api/admin/templates/<target>")
@admin_required
def save_template(target):
    data = request.get_json(force=True) or {}
    content = data.get("content", "")
    note = data.get("note", "")
    if target not in DEFAULTS:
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

    err = _sandbox_validate_template(target, content)
    if err:
        return jsonify({"error": err}), 400

    models.set_template(target, content, record_history=True, note=note or "手动编辑前备份")
    return jsonify({"ok": True, "history": models.list_template_history(target)})


@bp.post("/api/admin/templates/<target>/reset")
@admin_required
def reset_template(target):
    if target not in DEFAULTS:
        return jsonify({"error": "无默认模板"}), 404
    models.set_template(target, DEFAULTS[target], record_history=True, note="恢复默认前备份")
    return jsonify({"ok": True, "history": models.list_template_history(target)})


@bp.get("/api/admin/templates/<target>/history/<int:hist_id>")
@admin_required
def get_template_history_detail(target, hist_id):
    item = models.get_template_history_item(target, hist_id)
    if not item:
        return jsonify({"error": "历史版本不存在"}), 404
    return jsonify(item)


@bp.post("/api/admin/templates/<target>/rollback/<int:hist_id>")
@admin_required
def rollback_template(target, hist_id):
    item = models.get_template_history_item(target, hist_id)
    if not item:
        return jsonify({"error": "历史版本不存在"}), 404
    err = _sandbox_validate_template(target, item["content"])
    if err:
        return jsonify({"error": err}), 400
    models.set_template(target, item["content"], record_history=True, note=f"回滚至 #{hist_id} 前备份")
    return jsonify({"ok": True, "content": item["content"], "history": models.list_template_history(target)})


# ---- 保留兼容接口 ----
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
