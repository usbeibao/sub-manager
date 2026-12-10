"""
订阅出口 — 支持 personal / corp 双空间硬隔离、员工专属 UUID 注入与小红书多国策略。
"""
import os
from flask import Blueprint, request, Response, jsonify

import models
from auth import admin_required
from guide_page import is_browser_guide_request, render_guide_html
from generators import base64_uri, clash, loon, quanx, common, shadowrocket, singbox

bp = Blueprint("sub", __name__)

SUBCONVERTER_URL = os.environ.get("SUBCONVERTER_URL", "")
CONTENT_TYPE = "text/plain; charset=utf-8"

VALID_TARGETS = ("clash", "clash-classic", "singbox", "v2ray", "loon", "quanx",
                 "shadowrocket", "shadowrocket-conf", "stash", "clash-nodes")

EXT_TARGET_MAP = {
    "clash.yaml": "clash",
    "clash-classic.yaml": "clash-classic",
    "stash.yaml": "stash",
    "loon.lcf": "loon",
    "quanx.conf": "quanx",
    "shadowrocket.conf": "shadowrocket-conf",
    "nodes.txt": "shadowrocket",
    "singbox.json": "singbox",
}


def detect_target(ua):
    ua = (ua or "").lower()
    if any(k in ua for k in ("sing-box", "singbox", "sfi/", "sfa/", "sfm/", "hiddify", "nekobox")):
        return "singbox"
    if "clash" in ua or "mihomo" in ua or "meta" in ua:
        return "clash"
    if "loon" in ua:
        return "loon"
    if "quantumult" in ua:
        return "quanx"
    if "shadowrocket" in ua:
        return "shadowrocket"
    return "v2ray"


def normalize_target(t):
    t = (t or "").lower()
    return t if t in VALID_TARGETS else "v2ray"


def _render(nodes, target, pool="personal", tok=None, corp_policy=None):
    pool = models.normalize_pool(pool)
    xhs_def = (tok or {}).get("xhs_default_region", "") if pool == "corp" else ""
    xhs_allowed = (corp_policy or {}).get("xhs_allowed_regions") if pool == "corp" else None

    if target == "singbox":
        return singbox.generate(nodes, pool=pool, xhs_default_region=xhs_def, xhs_allowed_regions=xhs_allowed)
    if target == "clash":
        return clash.generate(
            nodes, template=models.get_template("clash", pool=pool),
            xhs_default_region=xhs_def, xhs_allowed_regions=xhs_allowed,
        )
    if target in ("clash-classic", "stash"):
        return clash.generate(
            nodes, template=models.get_template("clash", pool=pool), classic=True,
            xhs_default_region=xhs_def, xhs_allowed_regions=xhs_allowed,
        )
    if target == "clash-nodes":
        return clash.generate_nodes(nodes)
    if target == "loon":
        return loon.generate(nodes, models.get_template("loon", pool=pool))
    if target == "quanx":
        return quanx.generate(nodes, models.get_template("quanx", pool=pool))
    if target == "shadowrocket-conf":
        return shadowrocket.generate_conf(nodes, models.get_template("shadowrocket", pool=pool))
    if target == "shadowrocket":
        return shadowrocket.generate_nodes(nodes)
    return base64_uri.generate(nodes)


def build_subscription_raw(nodes, target, pool="personal", tok=None, corp_policy=None):
    nodes = common.filter_nodes_for_client(nodes, target)
    if not nodes:
        nodes = [dict(common.PLACEHOLDER_NODE)]
    return _render(nodes, target, pool=pool, tok=tok, corp_policy=corp_policy)


def build_subscription(nodes, target, pool="personal", tok=None, corp_policy=None):
    nodes = common.filter_nodes_for_client(nodes, target)
    nodes = common.placeholder_if_empty(nodes)
    return _render(nodes, target, pool=pool, tok=tok, corp_policy=corp_policy)


def resolve_nodes(tok, include_override=None, exclude_override=None):
    """六层收窄 + 双空间硬隔离 + 员工专属 UUID 注入"""
    pool = models.normalize_pool((tok or {}).get("pool"))
    nodes = models.list_nodes(only_enabled=True, pool=pool)
    nodes = common.bind_nodes_for_token(nodes, tok)
    nodes = common.filter_nodes_for_token(nodes, tok)
    include = include_override if include_override is not None else tok.get("include_regex", "")
    exclude = exclude_override if exclude_override is not None else tok.get("exclude_regex", "")
    nodes = common.filter_nodes_by_regex(nodes, include, exclude)
    return nodes


def _serve_guide(tok, status):
    if status not in ("ok", "expired"):
        return Response("subscription not found", status=404)
    policy = models.get_corp_policy() if (tok or {}).get("pool") == "corp" else None
    base_url = (policy.get("corp_sub_base_url") if policy else "") or request.url_root
    nodes = resolve_nodes(tok) if status == "ok" else []
    counts = {t: len(common.filter_nodes_for_client(nodes, t)) for t in ("clash", "singbox", "loon", "quanx", "shadowrocket", "v2ray")}
    try:
        html_body = render_guide_html(base_url, tok, status, counts, corp_policy=policy)
    except TypeError:
        html_body = render_guide_html(base_url, tok, status, counts)
    return Response(html_body, content_type="text/html; charset=utf-8")


@bp.get("/sub/<token>/guide")
def subscribe_guide(token):
    tok = models.get_token(token)
    return _serve_guide(tok, models.token_status(tok))


@bp.get("/sub/<token>/<ext_name>")
def subscribe_with_ext(token, ext_name):
    if ext_name == "info":
        return sub_info(token)
    mapped = EXT_TARGET_MAP.get(ext_name.lower())
    if not mapped:
        return Response("subscription not found", status=404)
    return subscribe(token, forced_target=mapped)


@bp.get("/sub/<token>")
def subscribe(token, forced_target=None):
    tok = models.get_token(token)
    status = models.token_status(tok)
    if forced_target is None and is_browser_guide_request(request):
        return _serve_guide(tok, status)
    pool = models.normalize_pool((tok or {}).get("pool"))
    corp_policy = models.get_corp_policy() if pool == "corp" else None

    if status == "expired":
        target = normalize_target(forced_target or request.args.get("target") or detect_target(request.headers.get("User-Agent")))
        hint = [dict(common.PLACEHOLDER_NODE)]
        hint[0]["name"] = "订阅已过期-请联系管理员续期"
        body = build_subscription_raw(hint, target, pool=pool, tok=tok, corp_policy=corp_policy)
        return Response(body, content_type=CONTENT_TYPE)
    if status != "ok":
        return Response("subscription not found", status=404)

    # 若企业策略开启了 IP 超限自动暂停，返回明确占位提示节点
    if pool == "corp" and corp_policy.get("ip_over_action") == "pause" and tok.get("ip_over"):
        target = normalize_target(forced_target or request.args.get("target") or detect_target(request.headers.get("User-Agent")))
        hint = [dict(common.PLACEHOLDER_NODE)]
        hint[0]["name"] = "设备IP数超限已暂停-请联系IT核实"
        body = build_subscription_raw(hint, target, pool=pool, tok=tok, corp_policy=corp_policy)
        return Response(body, content_type=CONTENT_TYPE)

    client_ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                 or request.remote_addr or "")
    models.touch_token(token, ip=client_ip, ua=request.headers.get("User-Agent", ""))
    target = normalize_target(forced_target or request.args.get("target") or detect_target(request.headers.get("User-Agent")))
    inc = request.args.get("include") if "include" in request.args else None
    exc = request.args.get("exclude") if "exclude" in request.args else None
    nodes = resolve_nodes(tok, inc, exc)
    body = build_subscription(nodes, target, pool=pool, tok=tok, corp_policy=corp_policy)
    resp = Response(body, content_type=CONTENT_TYPE)

    if pool == "corp":
        eff_gb = float(tok.get("effective_quota_gb") or 0)
        total_bytes = int(eff_gb * (1024 ** 3)) if eff_gb > 0 else 0
        up_bytes = int(tok.get("today_up_bytes") or 0)
        down_bytes = int(tok.get("today_down_bytes") or 0)
    else:
        limit_gb = float(tok.get("traffic_limit_gb") or 0)
        total_bytes = int(limit_gb * (1024 ** 3)) if limit_gb > 0 else 0
        up_bytes, down_bytes = 0, 0

    expire_ts = 0
    if tok.get("expire_at"):
        try:
            from datetime import datetime
            ea = tok["expire_at"].replace("Z", "").replace("T", " ").strip()
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    expire_ts = int(datetime.strptime(ea, fmt).timestamp()); break
                except ValueError:
                    continue
        except Exception:
            expire_ts = 0

    resp.headers["Subscription-Userinfo"] = (
        f"upload={up_bytes}; download={down_bytes}; total={total_bytes}; expire={expire_ts}"
    )
    resp.headers["Profile-Update-Interval"] = "12"
    from urllib.parse import quote as _q
    label = tok.get("label") or "sub"
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=\"sub.{target}\"; filename*=UTF-8''{_q(label)}.{target}"
    )
    return resp


@bp.get("/sub/<token>/info")
def sub_info(token):
    tok = models.get_token(token)
    if not models.token_valid(tok):
        return jsonify({"error": "invalid token"}), 404
    nodes = resolve_nodes(tok)
    info = {t: len(common.filter_nodes_for_client(nodes, t)) for t in ("clash", "singbox", "v2ray", "loon", "quanx")}
    return jsonify({"label": tok.get("label"), "pool": tok.get("pool"), "counts": info})


@bp.post("/api/admin/preview")
@admin_required
def admin_preview():
    data = request.get_json(force=True) or {}
    target = normalize_target(data.get("target"))
    include = data.get("include", "")
    exclude = data.get("exclude", "")
    pool = models.normalize_pool(data.get("pool"))

    if data.get("token"):
        tok = models.get_token(data["token"])
        if not tok:
            return jsonify({"error": "token 不存在"}), 404
        pool = tok["pool"]
        nodes = resolve_nodes(tok, include or None, exclude or None)
    else:
        tok = {
            "pool": pool,
            "node_filter": data.get("node_filter", []),
            "region_filter": data.get("region_filter", []),
            "include_regex": "", "exclude_regex": "",
        }
        nodes = resolve_nodes(tok, include or None, exclude or None)

    corp_policy = models.get_corp_policy() if pool == "corp" else None
    body = build_subscription(nodes, target, pool=pool, tok=tok, corp_policy=corp_policy)
    counts = {t: len(common.filter_nodes_for_client(nodes, t)) for t in ("clash", "singbox", "v2ray", "loon", "quanx")}
    preview = body if len(body) < 25000 else body[:25000] + "\n...(预览截断, 完整内容见订阅URL)"
    return jsonify({"target": target, "pool": pool, "content": preview, "counts": counts, "total": len(nodes)})
