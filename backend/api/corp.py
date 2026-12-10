"""
企业办公空间管理与节点端 sub-agent 同步 API:
  GET/PUT /api/admin/corp/policy           企业策略配置 (默认配额/限速/Seafile下载中心/小红书合规区)
  POST    /api/admin/corp/tokens/batch     花名册 CSV / 多行文本一键批量创建员工令牌
  GET     /api/admin/corp/tokens/export.csv 导出员工交付链接与流量状态 CSV (UTF-8-BOM Excel 直开)
  GET     /api/admin/corp/traffic          员工今日/近30天流量排行榜与节点 Agent 在线心跳
  GET     /api/agent/config                节点 sub-agent 拉取有效员工 UUID 名单与限速指令 (push_token 鉴权)
  POST    /api/agent/report                节点 sub-agent 回传员工增量字节并刷新限速状态 (push_token 鉴权)
"""
import csv
import io
from flask import Blueprint, request, jsonify, Response

import models
import l7_rules
from auth import admin_required, push_token_required
from generators.common import derive_user_password

bp = Blueprint("corp", __name__)


@bp.get("/api/admin/corp/policy")
@admin_required
def get_policy():
    return jsonify(models.get_corp_policy())


@bp.put("/api/admin/corp/policy")
@admin_required
def update_policy():
    data = request.get_json(force=True) or {}
    try:
        updated = models.set_corp_policy(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "policy": updated})


def _parse_roster_text(text):
    """解析粘贴的花名册: 每行支持 '姓名' 或 '姓名,部门,单日配额GB,小红书默认地区' (逗号/Tab分隔)。"""
    entries = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        sep = "\t" if "\t" in line else ","
        parts = [p.strip() for p in line.split(sep)]
        if parts[0].lower() in ("姓名", "name", "label", "员工姓名"):
            continue
        item = {"label": parts[0]}
        if len(parts) >= 2 and parts[1]:
            item["dept"] = parts[1]
        if len(parts) >= 3 and parts[2]:
            try:
                item["daily_quota_gb"] = float(parts[2])
            except ValueError:
                pass
        if len(parts) >= 4 and parts[3]:
            item["xhs_default_region"] = parts[3].lower()
        entries.append(item)
    return entries


@bp.post("/api/admin/corp/tokens/batch")
@admin_required
def batch_create_tokens():
    data = request.get_json(force=True) or {}
    entries = data.get("entries")
    if isinstance(data.get("text"), str) and not entries:
        entries = _parse_roster_text(data["text"])
    if not isinstance(entries, list) or not entries:
        return jsonify({"error": "请提供至少一条员工名单"}), 400
    if len(entries) > 500:
        return jsonify({"error": "单次批量创建上限为 500 人"}), 400
    created = models.batch_create_corp_tokens(entries)
    return jsonify({"ok": True, "created_count": len(created), "tokens": created}), 201


@bp.get("/api/admin/corp/tokens/export.csv")
@admin_required
def export_corp_tokens_csv():
    policy = models.get_corp_policy()
    base = (policy.get("corp_sub_base_url") or request.url_root).rstrip("/")
    toks = models.list_tokens(pool="corp")

    buf = io.StringIO()
    buf.write("\ufeff")  # UTF-8 BOM，确保国内 Windows Excel 双击无乱码
    writer = csv.writer(buf)
    writer.writerow([
        "员工姓名/备注", "部门", "状态", "一键交付引导页 (发这一条即可)",
        "Clash Verge 订阅", "小火箭节点链接", "小火箭规则链接",
        "今日已用(MB)", "单日高速配额(GB)", "当前是否限速", "24h活跃IP数", "激活与在线状态",
    ])
    for t in toks:
        st = "已禁用" if not t["enabled"] else ("已过期" if t["expired"] else "正常")
        sub_root = f"{base}/sub/{t['token']}"
        used_mb = round((t.get("today_total_bytes") or 0) / (1024 * 1024), 1)
        quota_str = "不限" if t["effective_quota_gb"] == 0 else str(t["effective_quota_gb"])
        writer.writerow([
            t["label"], t.get("dept", ""), st,
            f"{sub_root}/guide",
            f"{sub_root}/clash.yaml",
            f"{sub_root}/nodes.txt",
            f"{sub_root}/shadowrocket.conf",
            used_mb, quota_str,
            f"限速({t['effective_throttle_rate']})" if t.get("throttled") else "全速",
            t.get("ip_count_24h", 0),
            "当前在线" if t.get("is_online") else ("已激活" if t.get("activated") else "未激活"),
        ])
    day = models.current_policy_day(policy.get("utc_offset", "+08:00"))
    resp = Response(buf.getvalue(), content_type="text/csv; charset=utf-8")
    resp.headers["Content-Disposition"] = f'attachment; filename="corp-subscriptions-{day}.csv"'
    return resp


@bp.get("/api/admin/corp/traffic")
@admin_required
def corp_traffic():
    day = request.args.get("day") or None
    res = models.list_corp_traffic_ranking(day=day, limit=250)
    res["servers"] = models.list_server_billing(pool="corp")
    return jsonify(res)


@bp.get("/api/admin/servers/billing")
@admin_required
def get_servers_billing():
    pool = request.args.get("pool")
    p_arg = pool if pool in ("personal", "corp") else None
    return jsonify({"servers": models.list_server_billing(pool=p_arg), "candidates": models.list_server_candidates()})


@bp.put("/api/admin/servers/billing/<host>")
@admin_required
def save_server_billing(host):
    data = request.get_json(force=True) or {}
    try:
        item = models.upsert_server_billing(host, data)
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "server": item})


@bp.delete("/api/admin/servers/billing/<host>")
@admin_required
def remove_server_billing(host):
    clear_tf = request.args.get("clear_traffic") == "1"
    models.delete_server_billing(host, clear_traffic=clear_tf)
    return jsonify({"ok": True})


def _build_agent_user_roster():
    policy = models.get_corp_policy()
    toks = models.list_tokens(pool="corp")
    users = []
    for t in toks:
        if models.token_status(t) != "ok":
            continue
        if policy.get("ip_over_action") == "pause" and t.get("ip_over"):
            continue
        c_uuid = t.get("client_uuid") or ""
        if not c_uuid:
            continue
        users.append({
            "token_id": t["id"],
            "email": f"u{t['id']}@corp.sub",
            "label": t["label"],
            "uuid": c_uuid,
            "password": derive_user_password(c_uuid),
            "throttled": bool(t.get("throttled")),
            "throttle_rate": t.get("effective_throttle_rate") or policy.get("default_throttle_rate", "2mbps"),
        })
    return policy, users


def _v36_inner_agent_config():
    policy, users = _build_agent_user_roster()
    return jsonify({
        "ok": True,
        "day": models.current_policy_day(policy.get("utc_offset", "+08:00")),
        "utc_offset": policy.get("utc_offset", "+08:00"),
        "l7_block": {
            "block_bt": bool(policy.get("block_bt", True)),
            "block_smtp": bool(policy.get("block_smtp", True)),
            "block_games": bool(policy.get("block_games", True)),
        },
        "l7_rules": l7_rules.compile_l7_policy(policy),
        "users": users,
    })


@bp.post("/api/agent/report")
@push_token_required
def agent_report_traffic():
    data = request.get_json(force=True) or {}
    source_id = str(data.get("source_id") or "").strip()
    stats = data.get("stats") or []
    res = models.record_agent_traffic(
        source_id=source_id,
        stats=stats,
        host=data.get("host", ""),
        version=data.get("version", ""),
        synced_users=data.get("synced_users", 0),
        throttled_users=data.get("throttled_users", 0),
        nic=data.get("nic"),
        pool=data.get("pool", "corp"),
        online=data.get("online"),
        reload_mode=data.get("reload_mode", ""),
    )
    policy, users = _build_agent_user_roster()
    throttled_map = {u["token_id"]: u["throttle_rate"] for u in users if u["throttled"]}
    return jsonify({
        "ok": True,
        "day": res["day"],
        "accepted": res["accepted"],
        "throttled": throttled_map,
    })

@bp.post("/api/admin/corp/rotate-uuids")
@admin_required
def admin_rotate_corp_uuids():
    data = request.get_json(force=True, silent=True) or {}
    res = models.rotate_corp_uuids(grace_hours=data.get("grace_hours"), token_id=data.get("token_id"))
    return jsonify({"ok": True, **res})


@bp.get("/api/agent/config")
@push_token_required
def agent_get_config():
    from datetime import datetime, timezone
    from generators.common import derive_user_password
    models.maybe_auto_rotate_corp_uuids()
    raw_ret = _v36_inner_agent_config()
    if isinstance(raw_ret, tuple):
        resp_obj, code = raw_ret[0], raw_ret[1]
        if code != 200:
            return raw_ret
    else:
        resp_obj = raw_ret
    data = resp_obj.get_json()
    policy = models.get_corp_policy()
    pause_ip = (policy.get("ip_over_action") == "pause")
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    tok_map = {t["id"]: t for t in models.list_tokens(pool="corp")}

    final_users = []
    for u in (data.get("users") or []):
        tid = u.get("token_id")
        t = tok_map.get(tid)
        if pause_ip and t and t.get("ip_over"):
            continue
        final_users.append(u)
        if t:
            prev_u = (t.get("prev_client_uuid") or "").strip()
            prev_exp = (t.get("prev_uuid_invalid_after") or "").strip()
            if prev_u and prev_u != t.get("client_uuid") and prev_exp > now_utc:
                u_prev = dict(u)
                u_prev["email"] = f"u{tid}.prev@corp.sub"
                u_prev["uuid"] = prev_u
                u_prev["password"] = derive_user_password(prev_u)
                final_users.append(u_prev)
    data["users"] = final_users
    return jsonify(data)


@bp.get("/api/admin/downloads")
@admin_required
def admin_get_downloads():
    pool = request.args.get("pool", "corp")
    return jsonify(models.get_client_downloads_config(pool))


@bp.put("/api/admin/downloads")
@admin_required
def admin_put_downloads():
    data = request.get_json(force=True, silent=True) or {}
    pool = data.get("pool") or request.args.get("pool", "corp")
    return jsonify(models.set_client_downloads_config(pool, data))
