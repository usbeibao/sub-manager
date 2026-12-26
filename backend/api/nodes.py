"""
节点管理 API
  GET    /api/admin/nodes        列表
  POST   /api/admin/nodes        新增
  PUT    /api/admin/nodes/<id>   更新
  DELETE /api/admin/nodes/<id>   删除
  POST   /api/nodes/push         部署脚本推送 (push token 鉴权, upsert)
"""
from flask import Blueprint, request, jsonify
import json

import models
from auth import admin_required, super_admin_required, push_token_required, is_super_admin, current_tenant_id
import tenants_store

bp = Blueprint("nodes", __name__)

VALID_TYPES = {"reality", "vless", "vmess", "shadowsocks", "ss", "trojan", "hysteria2", "hy2", "tuic"}


def _validate(data):
    if not isinstance(data, dict):
        return "节点必须是对象"
    for field in ("name", "type", "server", "domain", "ip", "real_ip", "region", "isp"):
        if field in data and not isinstance(data[field], str):
            return f"{field} 必须是字符串"
    data["type"] = {"ss": "shadowsocks", "hy2": "hysteria2"}.get(data.get("type"), data.get("type"))
    for f in ("name", "type", "server", "port"):
        if not data.get(f) and data.get(f) != 0:
            return f"缺少字段: {f}"
    if data["type"] not in VALID_TYPES:
        return f"不支持的类型: {data['type']}"
    try:
        port = int(data["port"])
        if not (1 <= port <= 65535):
            return "端口超出范围"
    except (ValueError, TypeError):
        return "端口必须是数字"

    params = data.get("params", {})
    if params is None:
        data["params"] = {}
        params = data["params"]
    if not isinstance(params, dict):
        return "params 必须是对象"
    try:
        if len(json.dumps(params, ensure_ascii=False)) > 64 * 1024:
            return "params 字段过大，最大 64KB"
    except (TypeError, ValueError):
        return "params 不是合法 JSON"

    # 按协议校验关键参数(缺了客户端会连不上, 导入时就拦住给明确提示)
    t = data["type"]
    required = {
        "reality":     [("uuid", "UUID"), ("pbk", "reality公钥pbk"), ("sni", "SNI")],
        "vless":       [("uuid", "UUID")],
        "vmess":       [("uuid", "UUID")],
        "trojan":      [("password", "密码")],
        "shadowsocks": [("method", "加密方式"), ("password", "密码")],
        "hysteria2":   [("password", "密码")],
        "tuic":        [("uuid", "UUID"), ("password", "密码")],
    }
    missing = [label for key, label in required.get(t, []) if not params.get(key)]
    if missing:
        return f"{t} 缺少关键参数: {', '.join(missing)}"
    return None


@bp.get("/api/admin/nodes")
@admin_required
def list_nodes():
    if not is_super_admin():
        return jsonify(tenants_store.list_nodes_for_tenant(current_tenant_id(), redact=True))
    pool = request.args.get("pool")
    return jsonify(models.list_nodes(pool=pool if pool in ("personal", "corp") else None))


@bp.post("/api/admin/nodes")
@super_admin_required
def create_node():
    data = request.get_json(force=True)
    err = _validate(data)
    if err:
        return jsonify({"error": err}), 400
    node_id = models.create_node(data)
    return jsonify({"id": node_id}), 201


@bp.post("/api/admin/nodes/import")
@super_admin_required
def import_nodes():
    """粘贴导入: 解析链接文本(单条/多行/base64订阅), upsert 入库(同 server+port+type 判重更新)"""
    from generators import uri_parser
    data = request.get_json(force=True) or {}
    text = data.get("text", "")
    nodes, errors = uri_parser.parse_text(text)
    if not nodes and not errors:
        return jsonify({"error": "未识别到任何链接"}), 400

    created, updated, failed = 0, 0, []
    for n in nodes:
        # 节点名兜底: 解析不出名字用 地区-协议
        if not n.get("name"):
            n["name"] = f"{n.get('region','other')}-{n['type']}"
        item = {
            "name": n["name"], "type": n["type"], "server": n["server"],
            "port": int(n["port"]), "region": n.get("region", "other"),
            "params": n.get("params", {}),
            "pool": data.get("pool", "personal"),
        }
        err = _validate(item)
        if err:
            failed.append(f"{n.get('name','?')}: {err}")
            continue
        try:
            _id, was_created = models.upsert_node_by_identity(item)
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            failed.append(f"{n.get('name','?')}: {e}")

    return jsonify({
        "created": created, "updated": updated,
        "parse_failed": errors, "import_failed": failed,
        "total": created + updated,
    })


@bp.put("/api/admin/nodes/<int:node_id>")
@super_admin_required
def update_node(node_id):
    if not models.get_node(node_id):
        return jsonify({"error": "节点不存在"}), 404
    data = request.get_json(force=True)
    err = _validate(data)
    if err:
        return jsonify({"error": err}), 400
    models.update_node(node_id, data)
    return jsonify({"ok": True})


@bp.delete("/api/admin/nodes/<int:node_id>")
@super_admin_required
def delete_node(node_id):
    if not models.get_node(node_id):
        return jsonify({"error": "节点不存在"}), 404
    models.delete_node(node_id)
    return jsonify({"ok": True, "dns_preserved": True})


@bp.post("/api/nodes/cleanup")
@push_token_required
def cleanup_nodes():
    # Old scripts call this before pushing. Never delete live nodes in a separate request.
    return jsonify({"error": "清理接口已停用；请更新节点机推送脚本，使用原子同步", "deleted": 0}), 410


@bp.post("/api/nodes/push")
@push_token_required
def push_node():
    import ipaddress
    import re
    import cloudflare
    from generators import isp_lookup
    from node_sync import sync_nodes, SyncConflict
    data = request.get_json(force=True)
    envelope = isinstance(data, dict) and "nodes" in data
    source_id, mode, push_pool, push_mu = "", "merge", None, None
    if envelope:
        source_id = data.get("source_id", "")
        mode = data.get("mode", "merge")
        push_pool = data.get("pool")
        push_mu = data.get("multi_user")
        if data.get("sync_version") != 1 or not isinstance(source_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", source_id):
            return jsonify({"error": "需要 sync_version=1 和合法 source_id"}), 400
        if mode not in {"merge", "snapshot"}:
            return jsonify({"error": "mode 必须为 merge 或 snapshot"}), 400
        items = data["nodes"]
    else:
        items = data if isinstance(data, list) else [data]
    if not isinstance(items, list) or not items or len(items) > 500:
        return jsonify({"error": "nodes 必须为 1–500 个节点；空快照不会清空来源"}), 400
    items = [dict(item) if isinstance(item, dict) else item for item in items]
    dns, keys, identities = {}, set(), set()
    # Validate the WHOLE batch before any DB or DNS change.
    for item in items:
        err = _validate(item)
        if err:
            return jsonify({"error": err, "ok": False}), 400
        item["port"] = int(item["port"])
        if source_id:
            key = item.get("source_key")
            if not isinstance(key, str) or not key or len(key) > 200 or key in keys:
                return jsonify({"error": "source_key 缺失、过长或重复"}), 400
            keys.add(key)
        domain = (item.get("domain") or "").strip().lower().rstrip(".")
        ip = (item.get("ip") or item.get("real_ip") or "").strip()
        if domain:
            try:
                ipaddress.IPv4Address(ip)
            except ValueError:
                return jsonify({"error": "domain 模式需要合法 IPv4 地址（当前仅管理 A 记录）"}), 400
            if domain in dns and dns[domain] != ip:
                return jsonify({"error": "同批次域名对应多个 IP"}), 400
            dns[domain] = ip
            item.update(server=domain, domain=domain, real_ip=ip)
        ident = (item["server"], item["port"], item["type"])
        if ident in identities:
            return jsonify({"error": "同批次存在重复地址/端口/协议"}), 400
        identities.add(ident)
    if dns and not cloudflare.enabled():
        return jsonify({"error": "服务端未配置 CF_API_TOKEN，无法用域名模式"}), 400
    try:
        for domain, ip in dns.items():
            cloudflare.upsert_a_record(domain, ip)
    except cloudflare.CFError:
        return jsonify({"error": "CF 更新失败，数据库未同步；部分 DNS 可能已更新，修复后可重试", "ok": False}), 502
    cache = models.get_known_isp_map()
    for item in items:
        if not item.get("isp"):
            try:
                item["isp"] = isp_lookup.isp_short_cached(item.get("real_ip") or item["server"], cache)
            except Exception:
                item["isp"] = ""
    try:
        return jsonify(sync_nodes(items, source_id, mode, pool=push_pool, multi_user=push_mu))
    except SyncConflict as exc:
        return jsonify({"error": str(exc), "ok": False}), 409


@bp.post("/api/admin/nodes/bulk-delete")
@super_admin_required
def bulk_delete_nodes():
    data = request.get_json(force=True) or {}
    ids = data.get("ids", [])
    if not ids or not isinstance(ids, list):
        return jsonify({"error": "ids 必须是非空数组"}), 400
    try:
        clean_ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        return jsonify({"error": "ids 必须全部是数字"}), 400
    return jsonify({"deleted": models.delete_nodes(clean_ids), "total": len(ids), "dns_preserved": True})


@bp.post("/api/admin/nodes/bulk-update")
@super_admin_required
def bulk_update_nodes():
    """批量更新节点的 enabled 或 region (其他字段不动)"""
    data = request.get_json(force=True) or {}
    ids = data.get("ids", [])
    if not ids or not isinstance(ids, list):
        return jsonify({"error": "ids 必须是非空数组"}), 400
    try:
        clean_ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        return jsonify({"error": "ids 必须全部是数字"}), 400

    fields = {}
    if "enabled" in data:
        fields["enabled"] = 1 if data["enabled"] else 0
    if "region" in data and data["region"]:
        fields["region"] = str(data["region"])[:20]
    if "pool" in data and data["pool"] in ("personal", "corp"):
        fields["pool"] = data["pool"]
    if "multi_user" in data:
        fields["multi_user"] = 1 if data["multi_user"] else 0
    if not fields:
        return jsonify({"error": "无可更新字段 (enabled/region)"}), 400

    updated = models.bulk_update_nodes(clean_ids, fields)
    return jsonify({"updated": updated, "total": len(clean_ids), "fields": list(fields.keys())})


@bp.post("/api/admin/nodes/healthcheck")
@super_admin_required
def healthcheck_nodes():
    """对节点做 TCP 端口连通探测(发现宕机/端口变更/服务挂掉这类硬故障)。
    注意: 面板在墙外, 探的是墙外可达性; 不代表客户端从墙内能连。墙的因素需客户端实测。
    只返回结果, 不自动禁用节点。"""
    import socket
    from concurrent.futures import ThreadPoolExecutor

    data = request.get_json(silent=True) or {}
    ids = data.get("ids")  # 可选: 只测选中的; 不传则测全部
    nodes = models.list_nodes(only_enabled=False)
    if ids:
        idset = set(int(i) for i in ids)
        nodes = [n for n in nodes if n["id"] in idset]

    def probe(n):
        if n["type"] in {"hysteria2", "hy2", "tuic"}:
            return {"id": n["id"], "name": n["name"], "alive": None, "latency_ms": None, "reason": "UDP 协议不适用 TCP 探测"}
        host = n.get("server") or n.get("real_ip") or ""
        port = int(n.get("port") or 0)
        alive = False
        latency_ms = None
        if host and port:
            import time
            t0 = time.time()
            try:
                with socket.create_connection((host, port), timeout=5):
                    alive = True
                    latency_ms = int((time.time() - t0) * 1000)
            except Exception:
                alive = False
        return {"id": n["id"], "name": n["name"], "alive": alive, "latency_ms": latency_ms}

    with ThreadPoolExecutor(max_workers=16) as ex:
        results = list(ex.map(probe, nodes))
    alive_count = sum(1 for r in results if r["alive"])
    return jsonify({"results": results, "total": len(results), "alive": alive_count, "skipped": sum(r["alive"] is None for r in results)})


@bp.get("/api/admin/validate")
@super_admin_required
def validate_config():
    from generators import node_validator, clash
    pool = request.args.get("pool") if request.args.get("pool") in ("personal", "corp") else "personal"
    nodes = models.list_nodes(only_enabled=True, pool=pool)
    # 1. 节点参数完整性
    node_result = node_validator.check_nodes(nodes)
    # 2. 生成 Clash 配置做结构校验
    config_problems = []
    try:
        yaml_text = clash.generate(nodes, template=models.get_template("clash", pool=pool))
        config_problems = node_validator.check_clash_config(yaml_text)
    except Exception as e:
        config_problems = [f"生成 Clash 配置时出错: {str(e)[:120]}"]
    return jsonify({
        "nodes": node_result,
        "config_problems": config_problems,
        "ok": node_result["bad_count"] == 0 and len(config_problems) == 0,
    })


@bp.get("/api/admin/sync-logs")
@super_admin_required
def get_sync_logs():
    return jsonify({"logs": models.list_sync_logs(50)})
