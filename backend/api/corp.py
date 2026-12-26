"""v4.0 多企业办公空间管理与节点端 sub-agent 同步 API"""
import csv, io
from flask import Blueprint, request, jsonify, Response
import models, tenants_store
from auth import admin_required, super_admin_required, push_token_required, is_super_admin, current_role, current_tenant_id

bp = Blueprint("corp", __name__)

@bp.get("/api/admin/corp/policy")
@admin_required
def get_policy():
    return jsonify(models.get_corp_policy(current_tenant_id(request)))

@bp.put("/api/admin/corp/policy")
@admin_required
def update_policy():
    data = request.get_json(force=True) or {}
    tid = current_tenant_id(request)
    try: updated = models.set_corp_policy(data, tenant_id=tid, is_super=is_super_admin())
    except ValueError as exc: return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "policy": updated})

def _parse_roster_text(text):
    entries = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"): continue
        parts = [p.strip() for p in line.split("\t" if "\t" in line else ",")]
        if parts[0].lower() in ("姓名", "name", "label", "员工姓名"): continue
        item = {"label": parts[0]}
        if len(parts) >= 2 and parts[1]: item["dept"] = parts[1]
        if len(parts) >= 3 and parts[2]:
            try: item["daily_quota_gb"] = float(parts[2])
            except ValueError: pass
        if len(parts) >= 4 and parts[3]: item["xhs_default_region"] = parts[3].lower()
        entries.append(item)
    return entries

@bp.post("/api/admin/corp/tokens/batch")
@admin_required
def batch_create_tokens():
    data = request.get_json(force=True) or {}
    tid = current_tenant_id(request)
    entries = data.get("entries") or (_parse_roster_text(data["text"]) if isinstance(data.get("text"), str) else None)
    if not isinstance(entries, list) or not entries: return jsonify({"error": "请提供至少一条员工名单"}), 400
    if len(entries) > 500: return jsonify({"error": "单次批量创建上限为 500 人"}), 400
    created = models.batch_create_corp_tokens(entries, tenant_id=tid)
    return jsonify({"ok": True, "created_count": len(created), "tokens": created}), 201

@bp.get("/api/admin/corp/tokens/export.csv")
@admin_required
def export_corp_tokens_csv():
    tid = current_tenant_id(request)
    tn = tenants_store.get_tenant(tid) or {}
    policy = models.get_corp_policy(tid)
    base = (tn.get("sub_base_url") or policy.get("corp_sub_base_url") or request.url_root).rstrip("/")
    toks = models.list_tokens(pool="corp", tenant_id=tid)
    buf = io.StringIO(); buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(["员工姓名/备注", "部门", "状态", "一键交付引导页 (发这一条即可)", "Clash Verge 订阅", "小火箭节点链接", "小火箭规则链接",
                "今日已用(MB)", "单日高速配额(GB)", "当前是否限速", "24h活跃IP数", "激活与在线状态"])
    for t in toks:
        st = "已禁用" if not t["enabled"] else ("已过期" if t["expired"] else "正常")
        sr = f"{base}/sub/{t['token']}"
        w.writerow([t["label"], t.get("dept", ""), st, f"{sr}/guide", f"{sr}/clash.yaml", f"{sr}/nodes.txt", f"{sr}/shadowrocket.conf",
                    round((t.get("today_total_bytes") or 0) / (1024 * 1024), 1),
                    "不限" if t["effective_quota_gb"] == 0 else str(t["effective_quota_gb"]),
                    f"限速({t['effective_throttle_rate']})" if t.get("throttled") else "全速",
                    t.get("ip_count_24h", 0), "当前在线" if t.get("is_online") else ("已激活" if t.get("activated") else "未激活")])
    day = models.current_policy_day(policy.get("utc_offset", "+08:00"))
    resp = Response(buf.getvalue(), content_type="text/csv; charset=utf-8")
    resp.headers["Content-Disposition"] = f'attachment; filename="corp-{tid}-subscriptions-{day}.csv"'
    return resp

@bp.get("/api/admin/corp/traffic")
@admin_required
def corp_traffic():
    tid = current_tenant_id(request)
    res = models.list_corp_traffic_ranking(day=request.args.get("day") or None, limit=250, tenant_id=tid)
    res["tenant"] = tenants_store.get_tenant(tid)
    res["servers"] = models.list_server_billing(pool="corp", role=current_role(), tenant_id=tid)
    return jsonify(res)

@bp.get("/api/admin/servers/billing")
@admin_required
def get_servers_billing():
    if not is_super_admin():
        tid = current_tenant_id()
        return jsonify({"servers": models.list_server_billing(pool="corp", role="tenant", tenant_id=tid), "candidates": []})
    pool = request.args.get("pool")
    p_arg = pool if pool in ("personal", "corp") else None
    return jsonify({"servers": models.list_server_billing(pool=p_arg, role="super"), "candidates": models.list_server_candidates()})

@bp.put("/api/admin/servers/billing/<host>")
@super_admin_required
def save_server_billing(host):
    data = request.get_json(force=True) or {}
    try: item = models.upsert_server_billing(host, data)
    except (ValueError, TypeError) as exc: return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "server": item})

@bp.delete("/api/admin/servers/billing/<host>")
@super_admin_required
def remove_server_billing(host):
    models.delete_server_billing(host, clear_traffic=(request.args.get("clear_traffic") == "1"))
    return jsonify({"ok": True})

@bp.post("/api/admin/corp/rotate-uuids")
@admin_required
def admin_rotate_corp_uuids():
    data = request.get_json(force=True, silent=True) or {}
    tid = current_tenant_id(request)
    tk_id = data.get("token_id")
    if tk_id is not None and not is_super_admin():
        tk = models.get_token_by_id(int(tk_id))
        if not tk or tk.get("pool") != "corp" or int(tk.get("tenant_id") or 1) != tid:
            return jsonify({"error": "无权操作该员工密钥"}), 403
    res = models.rotate_corp_uuids(grace_hours=data.get("grace_hours"), token_id=tk_id, tenant_id=tid)
    return jsonify({"ok": True, **res})

@bp.get("/api/agent/config")
@push_token_required
def agent_get_config():
    return jsonify(tenants_store.build_multi_tenant_agent_config(source_id=request.args.get("source_id", "")))

@bp.post("/api/agent/report")
@push_token_required
def agent_report_traffic():
    data = request.get_json(force=True) or {}
    source_id = str(data.get("source_id") or "").strip()
    res = models.record_agent_traffic(
        source_id=source_id, stats=data.get("stats") or [], host=data.get("host", ""),
        version=data.get("version", ""), synced_users=data.get("synced_users", 0),
        throttled_users=data.get("throttled_users", 0), nic=data.get("nic"),
        pool=data.get("pool", "corp"), online=data.get("online"), reload_mode=data.get("reload_mode", ""),
    )
    cfg = tenants_store.build_multi_tenant_agent_config(source_id=source_id)
    throttled_map = {u["token_id"]: u["throttle_rate"] for u in cfg["users"] if u["throttled"] and ".prev@" not in u["email"]}
    return jsonify({"ok": True, "day": res["day"], "accepted": res["accepted"], "throttled": throttled_map})

@bp.get("/api/admin/downloads")
@admin_required
def admin_get_downloads():
    pool = request.args.get("pool", "corp")
    if not is_super_admin() and models.normalize_pool(pool) != "corp":
        return jsonify({"error": "无权访问个人空间下载配置"}), 403
    return jsonify(models.get_client_downloads_config(pool, tenant_id=current_tenant_id(request)))

@bp.put("/api/admin/downloads")
@admin_required
def admin_put_downloads():
    data = request.get_json(force=True, silent=True) or {}
    pool = data.get("pool") or request.args.get("pool", "corp")
    if not is_super_admin() and models.normalize_pool(pool) != "corp":
        return jsonify({"error": "无权修改个人空间下载配置"}), 403
    return jsonify(models.set_client_downloads_config(pool, data, tenant_id=current_tenant_id(request)))
