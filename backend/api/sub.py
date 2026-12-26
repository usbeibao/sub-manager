"""
订阅出口 — 支持 personal / corp 双空间硬隔离、双版本 Xray 客户端自适应与全端交付。
"""
import base64
import os
from urllib.parse import quote as url_quote
from flask import Blueprint, request, Response, jsonify

import models
from auth import admin_required, is_super_admin, current_tenant_id
import tenants_store
from guide_page import is_browser_guide_request, render_guide_html
from generators import base64_uri, clash, loon, quanx, common, shadowrocket, singbox

bp = Blueprint("sub", __name__)

BRAND_FAVICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#10b981"/><stop offset="55%" stop-color="#0d9488"/><stop offset="100%" stop-color="#0284c7"/></linearGradient></defs><rect width="64" height="64" rx="16" fill="url(#g)"/><rect x="1.25" y="1.25" width="61.5" height="61.5" rx="14.8" fill="none" stroke="rgba(255,255,255,0.28)" stroke-width="1.5"/><path d="M16 32L43 16v32L16 32z" fill="rgba(255,255,255,0.16)" stroke="#ffffff" stroke-width="5" stroke-linejoin="round"/><circle cx="16" cy="32" r="6" fill="#ffffff"/><circle cx="43" cy="16" r="5.2" fill="#ffffff"/><circle cx="43" cy="48" r="5.2" fill="#ffffff"/><path d="M51 9.5l1.7 3.8 3.8 1.7-3.8 1.7-1.7 3.8-1.7-3.8-3.8-1.7 3.8-1.7z" fill="#ffffff"/></svg>'


@bp.get("/sub/favicon.svg")
@bp.get("/favicon.svg")
@bp.get("/favicon.ico")
def serve_brand_favicon():
    resp = Response(BRAND_FAVICON_SVG, content_type="image/svg+xml; charset=utf-8")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp

SUBCONVERTER_URL = os.environ.get("SUBCONVERTER_URL", "")
CONTENT_TYPE = "text/plain; charset=utf-8"

VALID_TARGETS = (
    "clash", "clash-classic", "singbox", "v2ray", "nekobox",
    "loon", "loon-nodes", "quanx", "quanx-nodes",
    "shadowrocket", "shadowrocket-conf", "stash", "clash-nodes",
)

EXT_TARGET_MAP = {
    "clash.yaml": "clash",
    "clash-classic.yaml": "clash-classic",
    "stash.yaml": "stash",
    "loon.lcf": "loon",
    "loon.conf": "loon",
    "loon-nodes.txt": "loon-nodes",
    "quanx.conf": "quanx",
    "quanx-nodes.txt": "quanx-nodes",
    "shadowrocket.conf": "shadowrocket-conf",
    "nodes.txt": "shadowrocket",
    "v2ray.txt": "v2ray",
    "nekobox.txt": "nekobox",
    "singbox.json": "singbox",
}

TARGET_FILE_EXT = {
    "clash": "yaml", "clash-classic": "yaml", "stash": "yaml", "clash-nodes": "yaml",
    "singbox": "json", "loon": "conf", "quanx": "conf", "shadowrocket-conf": "conf",
}

PROXY_CLIENT_UA_KWS = (
    "shadowrocket", "clash", "mihomo", "flclash", "loon", "quantumult",
    "sing-box", "singbox", "sfi/", "sfa/", "sfm/", "hiddify",
    "nekobox", "nekoray", "v2ray", "stash", "surge", "surfboard",
)




def extract_real_client_ip(req) -> str:
    """兼容 Cloudflare CDN 与直连 Nginx：优先取经校验的非 CF 边缘真实客户端 IP。"""
    cf_ip = (req.headers.get("CF-Connecting-IP") or "").strip()
    x_real = (req.headers.get("X-Real-IP") or "").strip()
    xff_first = (req.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    remote = (req.remote_addr or "").strip()
    if x_real and not models.is_cloudflare_ip(x_real):
        return x_real
    if cf_ip and (not x_real or models.is_cloudflare_ip(x_real) or models.is_cloudflare_ip(remote) or remote in ("127.0.0.1", "::1", "")):
        return cf_ip
    if xff_first and not models.is_cloudflare_ip(xff_first):
        return xff_first
    return x_real or xff_first or remote


def is_proxy_client_ua(ua: str) -> bool:
    low = (ua or "").lower()
    return any(k in low for k in PROXY_CLIENT_UA_KWS)


def detect_target(ua):
    ua = (ua or "").lower()
    if "nekobox" in ua or "nekoray" in ua:
        return "nekobox"
    if any(k in ua for k in ("sing-box", "singbox", "sfi/", "sfa/", "sfm/", "hiddify")):
        return "singbox"
    if "stash" in ua:
        return "stash"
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
    if target == "loon-nodes":
        return loon.build_nodes(nodes)
    if target == "loon":
        return loon.generate(nodes, models.get_template("loon", pool=pool), pool=pool, xhs_default_region=xhs_def, xhs_allowed_regions=xhs_allowed)
    if target == "quanx-nodes":
        return quanx.build_nodes(nodes)
    if target == "quanx":
        return quanx.generate(nodes, models.get_template("quanx", pool=pool), pool=pool, xhs_default_region=xhs_def, xhs_allowed_regions=xhs_allowed)
    if target == "shadowrocket-conf":
        return shadowrocket.generate_conf(nodes, models.get_template("shadowrocket", pool=pool), pool=pool, xhs_default_region=xhs_def, xhs_allowed_regions=xhs_allowed)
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
    pool = models.normalize_pool((tok or {}).get("pool"))
    nodes = tenants_store.list_nodes_for_tenant(int((tok or {}).get("tenant_id") or 1), only_enabled=True) if pool == "corp" else models.list_nodes(only_enabled=True, pool=pool)
    nodes = common.bind_nodes_for_token(nodes, tok)
    nodes = common.filter_nodes_for_token(nodes, tok)
    include = include_override if include_override is not None else tok.get("include_regex", "")
    exclude = exclude_override if exclude_override is not None else tok.get("exclude_regex", "")
    nodes = common.filter_nodes_by_regex(nodes, include, exclude)
    return nodes


def _build_direct_uri_items(nodes, target_key: str) -> list[dict]:
    filtered = common.filter_nodes_for_client(nodes, target_key)
    counter = {}
    items = []
    for n in filtered[:40]:
        if common.is_placeholder(n):
            continue
        disp = common.node_display_name(n, counter)
        try:
            raw_b64 = base64_uri.generate([n]).strip()
            uri = base64.b64decode(raw_b64).decode("utf-8").strip()
        except Exception:
            uri = ""
        if uri:
            items.append({"name": disp, "type": n.get("type", ""), "port": n.get("port"), "uri": uri})
    return items


def _serve_guide(tok, status):
    if status not in ("ok", "expired"):
        return Response("subscription not found", status=404)
    is_corp_tok = ((tok or {}).get("pool") == "corp")
    tid = int((tok or {}).get("tenant_id") or 1) if is_corp_tok else 0
    tn = tenants_store.get_tenant(tid) if is_corp_tok else None
    if is_corp_tok and (not tn or not tn.get("enabled")):
        return Response("subscription not found", status=404)
    policy = dict(models.get_corp_policy(tid)) if is_corp_tok else models.get_client_downloads_config("personal")
    base_url = (policy.get("corp_sub_base_url") if policy else "") or request.url_root
    nodes = resolve_nodes(tok) if status == "ok" else []
    counts = {t: len(common.filter_nodes_for_client(nodes, t)) for t in ("clash", "singbox", "loon", "quanx", "shadowrocket", "v2ray", "nekobox")}
    show_raw = True if (tok or {}).get("pool") != "corp" else bool((policy or {}).get("show_guide_raw_nodes", False))
    direct_nodes = {"general": _build_direct_uri_items(nodes, "nekobox"), "sr": _build_direct_uri_items(nodes, "shadowrocket")} if show_raw else {"general": [], "sr": []}
    html_body = render_guide_html(base_url, tok, status, counts, corp_policy=policy, direct_nodes=direct_nodes)
    resp = Response(html_body, content_type="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/sub/<token>/guide")
def subscribe_guide(token):
    if is_proxy_client_ua(request.headers.get("User-Agent", "")):
        return subscribe(token)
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
    models.maybe_auto_rotate_corp_uuids()
    tok = models.get_token(token)
    status = models.token_status(tok)
    if forced_target is None and is_browser_guide_request(request):
        return _serve_guide(tok, status)
    pool = models.normalize_pool((tok or {}).get("pool"))
    tid = int((tok or {}).get("tenant_id") or 1) if pool == "corp" else 0
    tn = tenants_store.get_tenant(tid) if pool == "corp" else None
    if pool == "corp" and tok and (not tn or not tn.get("enabled")):
        return Response("subscription not found", status=404)
    corp_policy = models.get_corp_policy(tid) if pool == "corp" else None

    if status == "expired":
        target = normalize_target(forced_target or request.args.get("target") or detect_target(request.headers.get("User-Agent")))
        hint = [dict(common.PLACEHOLDER_NODE)]
        hint[0]["name"] = "订阅已过期-请联系管理员续期"
        body = build_subscription_raw(hint, target, pool=pool, tok=tok, corp_policy=corp_policy)
        return Response(body, content_type=CONTENT_TYPE)
    if status != "ok":
        return Response("subscription not found", status=404)

    if pool == "corp" and tok.get("tenant_paused"):
        target = normalize_target(forced_target or request.args.get("target") or detect_target(request.headers.get("User-Agent")))
        hint = [{**dict(common.PLACEHOLDER_NODE), "name": "企业本月流量已达上限-请联系管理员"}]
        return Response(build_subscription_raw(hint, target, pool=pool, tok=tok, corp_policy=corp_policy), content_type=CONTENT_TYPE)
    if pool == "corp" and corp_policy.get("ip_over_action") == "pause" and tok.get("ip_over"):
        target = normalize_target(forced_target or request.args.get("target") or detect_target(request.headers.get("User-Agent")))
        hint = [dict(common.PLACEHOLDER_NODE)]
        hint[0]["name"] = "设备IP数超限已暂停-请联系IT核实"
        body = build_subscription_raw(hint, target, pool=pool, tok=tok, corp_policy=corp_policy)
        return Response(body, content_type=CONTENT_TYPE)

    client_ip = extract_real_client_ip(request)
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
    resp.headers["Profile-Update-Interval"] = "6" if pool == "corp" else "12"
    guide_base = ((corp_policy or {}).get("corp_sub_base_url") if pool == "corp" else "") or request.url_root
    resp.headers["Profile-Web-Page-Url"] = f"{guide_base.rstrip('/')}/sub/{tok['token']}/guide"
    label = (tok.get("label") or "sub").strip()
    b_title = ((corp_policy or {}).get("brand_title") or "").strip() if pool == "corp" else ""
    p_title = f"{b_title} · {label}" if b_title else label
    resp.headers["Profile-Title"] = "base64:" + base64.b64encode(p_title.encode("utf-8")).decode("ascii")
    if target in TARGET_FILE_EXT:
        fext = TARGET_FILE_EXT[target]
        resp.headers["Content-Disposition"] = 'attachment; filename="sub.' + fext + '"; filename*=UTF-8\'\'' + url_quote(label) + '.' + fext
    else:
        resp.headers["Content-Disposition"] = 'attachment; filename="sub"; filename*=UTF-8\'\'' + url_quote(label)
    return resp


@bp.get("/sub/<token>/info")
def sub_info(token):
    tok = models.get_token(token)
    if not models.token_valid(tok):
        return jsonify({"error": "invalid token"}), 404
    nodes = resolve_nodes(tok)
    info = {t: len(common.filter_nodes_for_client(nodes, t)) for t in ("clash", "singbox", "v2ray", "loon", "quanx", "shadowrocket")}
    return jsonify({"label": tok.get("label"), "pool": tok.get("pool"), "counts": info})


@bp.post("/api/admin/preview")
@admin_required
def admin_preview():
    data = request.get_json(force=True) or {}
    target = normalize_target(data.get("target"))
    include, exclude = data.get("include", ""), data.get("exclude", "")
    req_tid = current_tenant_id(request)
    pool = "corp" if not is_super_admin() else models.normalize_pool(data.get("pool"))
    if data.get("token"):
        tok = models.get_token(data["token"])
        if not tok: return jsonify({"error": "token 不存在"}), 404
        if not is_super_admin() and (tok.get("pool") != "corp" or int(tok.get("tenant_id") or 1) != req_tid):
            return jsonify({"error": "无权预览其他空间的令牌"}), 403
        pool = tok["pool"]
        nodes = resolve_nodes(tok, include or None, exclude or None)
    else:
        tok = {"pool": pool, "tenant_id": req_tid if pool == "corp" else 0, "node_filter": data.get("node_filter", []),
               "region_filter": data.get("region_filter", []), "include_regex": "", "exclude_regex": ""}
        nodes = resolve_nodes(tok, include or None, exclude or None)
    tid = int((tok or {}).get("tenant_id") or req_tid or 1) if pool == "corp" else 0
    corp_policy = models.get_corp_policy(tid) if pool == "corp" else None
    body = build_subscription(nodes, target, pool=pool, tok=tok, corp_policy=corp_policy)
    counts = {t: len(common.filter_nodes_for_client(nodes, t)) for t in ("clash", "singbox", "v2ray", "loon", "quanx", "shadowrocket")}
    preview = body if len(body) < 25000 else (body[:25000] + "\n...(预览截断, 完整内容见订阅URL)")
    return jsonify({"target": target, "pool": pool, "content": preview, "counts": counts, "total": len(nodes)})
