"""
Quantumult X 生成器 v3.6 — 动态裁剪空地区策略组、精确绑定节点 tag 并强制剥离 MitM。
"""
from .common import fmt_host, node_display_name
from rich_templates import (
    REGION_GROUP_MAP, CODE_TO_GROUP_NAME, PLAIN_CODE_TO_GROUP_NAME, AUTO_NODE_GROUPS, ALL_NODE_GROUPS,
    QUANX_REQUIRED_SECTIONS, strip_mitm_sections, build_quanx_template,
)

PLACEHOLDER = "{{NODES}}"


def _node_line(tag, n):
    p = n["params"]
    t = n["type"]
    addr = f"{fmt_host(n['server'])}:{n['port']}"

    if t == "reality":
        parts = [f"vless={addr}", "method=none", f"password={p['uuid']}"]
        net = p.get("network", "tcp")
        if net == "grpc":
            parts += ["obfs=grpc", f"obfs-uri={p.get('serviceName','grpc')}"]
        else:
            parts.append("obfs=over-tls")
        parts.append(f"obfs-host={p.get('sni','')}")
        parts.append(f"reality-base64-pubkey={p.get('pbk','')}")
        if p.get("sid"):
            parts.append(f"reality-hex-shortid={p['sid']}")
        if p.get("flow"):
            parts.append(f"vless-flow={p['flow']}")
        parts += ["udp-relay=true", f"tag={tag}"]
        return ",".join(parts)

    if t == "vless":
        parts = [f"vless={addr}", "method=none", f"password={p['uuid']}"]
        net = p.get("network", "tcp")
        if net == "ws":
            parts += ["obfs=wss" if p.get("tls") else "obfs=ws",
                      f"obfs-uri={p.get('path','/')}", f"obfs-host={p.get('host','')}"]
        elif p.get("tls"):
            parts += ["obfs=over-tls", f"obfs-host={p.get('sni','')}"]
        parts += ["udp-relay=true", f"tag={tag}"]
        return ",".join(parts)

    if t == "vmess":
        parts = [f"vmess={addr}", "method=aes-128-gcm", f"password={p['uuid']}"]
        net = p.get("network", "tcp")
        if net == "ws":
            parts += ["obfs=wss" if p.get("tls") else "obfs=ws",
                      f"obfs-uri={p.get('path','/')}", f"obfs-host={p.get('host','')}"]
        elif p.get("tls"):
            parts += ["obfs=over-tls", f"obfs-host={p.get('sni','')}"]
        parts += ["udp-relay=true", f"tag={tag}"]
        return ",".join(parts)

    if t in ("shadowsocks", "ss"):
        return f"shadowsocks={addr},method={p['method']},password={p['password']},udp-relay=true,tag={tag}"

    if t == "trojan":
        return ",".join([f"trojan={addr}", f"password={p['password']}", "over-tls=true",
                         f"tls-host={p.get('sni','')}", "tls-verification=true", "udp-relay=true", f"tag={tag}"])
    return None


def _build_nodes_with_tags(nodes):
    counter = {}
    lines, all_tags, groups = [], [], {}
    for n in nodes:
        tag = node_display_name(n, counter)
        line = _node_line(tag, n)
        if line:
            lines.append(line)
            all_tags.append(tag)
            groups.setdefault(n.get("region", "other"), []).append(tag)
    return "\n".join(lines), all_tags, groups


def build_nodes(nodes):
    return _build_nodes_with_tags(nodes)[0]


def _compile_quanx_sections(raw_text, all_tags, groups_by_region, pool="personal", xhs_default_region="", xhs_allowed_regions=None):
    cleaned = strip_mitm_sections(raw_text)
    lines = cleaned.splitlines()

    defined_reg_names = {}
    dropped_groups = set()
    sec = ""
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s.lower()
            continue
        if sec == "[policy]" and "=" in s and not s.startswith(("#", ";")):
            first_tok = s.split(",", 1)[0]
            if "=" in first_tok:
                gname = first_tok.split("=", 1)[1].strip()
                if gname in REGION_GROUP_MAP:
                    defined_reg_names[REGION_GROUP_MAP[gname]] = gname
                    if not groups_by_region.get(REGION_GROUP_MAP[gname]):
                        dropped_groups.add(gname)

    allowed_xhs = [r for r in (xhs_allowed_regions or ["us", "uk", "nz", "it"]) if r not in ("cn", "hk", "tw", "mo")]
    if xhs_default_region in allowed_xhs:
        allowed_xhs = [xhs_default_region] + [r for r in allowed_xhs if r != xhs_default_region]
    allowed_xhs_gnames = [defined_reg_names.get(r, PLAIN_CODE_TO_GROUP_NAME.get(r, r)) for r in allowed_xhs if groups_by_region.get(r)]

    out = []
    sec = ""
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s.lower()
            out.append(ln)
            continue
        if sec == "[policy]" and "=" in s and not s.startswith(("#", ";")):
            tokens = [t.strip() for t in ln.split(",") if t.strip()]
            if not tokens or "=" not in tokens[0]:
                out.append(ln)
                continue
            ptype, gname = [x.strip() for x in tokens[0].split("=", 1)]
            if gname in dropped_groups:
                continue
            items, opts = [], []
            for t in tokens[1:]:
                if "=" in t:
                    k = t.split("=", 1)[0].strip().lower()
                    if k == "server-tag-regex":
                        continue
                    opts.append(t)
                else:
                    items.append(t)

            if gname in REGION_GROUP_MAP:
                items = list(groups_by_region[REGION_GROUP_MAP[gname]])
            elif gname in AUTO_NODE_GROUPS:
                if pool == "corp" and groups_by_region.get("us"):
                    items = list(groups_by_region["us"])
                else:
                    items = list(all_tags) if all_tags else ["direct"]
            elif gname in ALL_NODE_GROUPS:
                items = list(all_tags) if all_tags else ["direct"]
            elif "小红书" in gname:
                if allowed_xhs_gnames:
                    items = list(allowed_xhs_gnames)
                else:
                    kept = [x for x in items if x not in dropped_groups and x.lower() not in ("direct", "🇭🇰 香港", "香港", "🇹🇼 台湾", "台湾")]
                    items = kept if kept else ["reject"]
            else:
                items = [x for x in items if x not in dropped_groups]
                if not items:
                    items = (list(all_tags) or ["direct"]) if gname in ("🚀 节点选择", "节点选择") else ["direct"]

            rebuilt = f"{ptype}={gname}, {', '.join(items)}"
            if opts:
                rebuilt += f", {', '.join(opts)}"
            out.append(rebuilt)
            continue
        out.append(ln)
    present_secs = {ln.strip().lower() for ln in out if ln.strip().startswith("[") and ln.strip().endswith("]")}
    for req_sec in QUANX_REQUIRED_SECTIONS:
        if req_sec not in present_secs:
            out.extend(["", req_sec])
    return "\n".join(out).rstrip() + "\n"


def generate(nodes, template=None, pool="personal", xhs_default_region="", xhs_allowed_regions=None):
    node_text, all_tags, groups_by_region = _build_nodes_with_tags(nodes)
    tpl = template if (template and PLACEHOLDER in template) else build_quanx_template(pool == "corp")
    rendered = tpl.replace(PLACEHOLDER, node_text)
    return _compile_quanx_sections(
        rendered, all_tags, groups_by_region, pool=pool,
        xhs_default_region=xhs_default_region, xhs_allowed_regions=xhs_allowed_regions,
    )
