"""
只读状态报告 API — 供 daily.py 等外部定时器拉取, 拼进 Telegram 日报
  GET /api/report   (report token 鉴权)
  GET /api/health   (不鉴权, 极轻量, 供外部监控探活)
返回轻量数据(查库即得, 不含慢的TCP健康探测): token状态/节点数, 带一句话 summary。
"""
import os
import time
from flask import Blueprint, jsonify

import models
from auth import report_token_required

bp = Blueprint("report", __name__)

_START_TIME = time.time()

# 关键环境变量清单: 只检查"是否被设置"(布尔), 绝不在公开端点暴露具体值
_CRITICAL_ENV_VARS = ["PUSH_TOKEN", "REPORT_TOKEN"]


@bp.get("/api/health")
def health():
    """健康检查端点 — 不鉴权, 极轻量。供外部监控(daily.py)探测面板死活。
    顺便测 DB 可读 + 关键配置是否漂移(环境变量丢失) + 返回基本信息。面板半死状态也应能响应。"""
    db_ok = True
    try:
        models.list_nodes(only_enabled=False)
        models.list_tokens()
    except Exception:
        db_ok = False

    # 配置漂移自检: 只报"设没设", 不报值(避免公开端点泄露凭据)
    # 之所以要查这个: REPORT_TOKEN/PUSH_TOKEN 如果被 compose/.env 意外覆盖丢失,
    # 容器会静默切到自动生成的token, 导致外部(daily.py等)调用401却查不出原因(实际踩过这个坑)
    missing_env = [v for v in _CRITICAL_ENV_VARS if not os.environ.get(v)]
    config_ok = len(missing_env) == 0

    uptime = int(time.time() - _START_TIME)
    status = "ok" if (db_ok and config_ok) else "degraded"
    resp = {
        "status": status,
        "db": "ok" if db_ok else "error",
        "uptime_seconds": uptime,
        "config_ok": config_ok,
    }
    if not config_ok:
        resp["config_missing"] = missing_env  # 只列变量名, 不含值
    return jsonify(resp), (200 if (db_ok and config_ok) else 503)


@bp.get("/api/report")
@report_token_required
def report():
    toks = models.list_tokens()
    nodes = models.list_nodes(only_enabled=False)

    expired, expiring, ip_over = [], [], []
    for t in toks:
        if t.get("expired"):
            d = t.get("days_left")
            expired.append({"label": t["label"] or "(无备注)",
                            "days_ago": abs(round(d)) if d is not None else None})
        elif t.get("expiring"):
            expiring.append({"label": t["label"] or "(无备注)",
                             "days_left": t.get("days_left")})
        if t.get("ip_over"):
            ip_over.append({"label": t["label"] or "(无备注)",
                            "ip_count": t.get("ip_count"), "ip_limit": t.get("ip_limit")})

    by_region = {}
    for n in nodes:
        r = n.get("region", "other")
        by_region[r] = by_region.get(r, 0) + 1

    # 一句话摘要(daily.py 直接用)
    servers = models.list_server_billing()
    server_warns = [{"host": s["host"], "usage_pct": s["usage_pct"], "days_left": s["days_left"]} for s in servers if s["status"] in ("warn", "danger")]
    warns = []
    if expired:      warns.append(f"{len(expired)}个已过期")
    if expiring:     warns.append(f"{len(expiring)}个即将到期")
    if ip_over:      warns.append(f"{len(ip_over)}个IP超限")
    if server_warns: warns.append(f"{len(server_warns)}台机房流量预警")
    if warns:
        summary = f"{len(toks)}个token, {len(nodes)}个节点; ⚠ " + ", ".join(warns)
    else:
        summary = f"{len(toks)}个token, {len(nodes)}个节点; 一切正常 ✓"

    return jsonify({
        "ok": True,
        "summary": summary,
        "tokens": {
            "total": len(toks),
            "expired": expired,
            "expiring": expiring,
            "ip_over": ip_over,
        },
        "servers": {"total": len(servers), "warnings": server_warns},
        "nodes": {
            "total": len(nodes),
            "enabled": sum(bool(n["enabled"] and n.get("source_active", 1)) for n in nodes),
            "source_inactive": sum(n.get("source_active", 1) == 0 for n in nodes),
            "by_region": by_region,
        },
    })
