"""
Loon 生成器 v3.6 — 支持模板占位符、动态裁剪空地区策略组、修复远程规则 tag 命名并强制剥离 MitM。
"""
import re
from .common import region_label, sort_regions, node_display_name
from rich_templates import (
    REGION_GROUP_MAP, CODE_TO_GROUP_NAME, PLAIN_CODE_TO_GROUP_NAME, AUTO_NODE_GROUPS, ALL_NODE_GROUPS,
    strip_mitm_sections, build_loon_template,
)

PLACEHOLDER = "{{NODES}}"


def _node_line(name, n):
    p = n["params"]
    t = n["type"]
    s, port = n["server"], n["port"]

    if t == "reality":
        parts = [f'{name} = VLESS', s, str(port), f'"{p["uuid"]}"',
                 "transport=" + p.get("network", "tcp")]
        if p.get("flow"):
            parts.append(f'flow={p["flow"]}')
        parts.append(f'public-key="{p.get("pbk", "")}"')
        if p.get("sid"):
            parts.append(f'short-id={p["sid"]}')
        if p.get("network") == "grpc":
            parts.append(f'grpc-service-name={p.get("serviceName", "grpc")}')
        parts += ["udp=true", "block-quic=true", "over-tls=true", f'sni={p.get("sni", "")}']
        return ",".join(parts)

    if t == "vless":
        parts = [f'{name} = VLESS', s, str(port), f'"{p["uuid"]}"',
                 "transport=" + p.get("network", "tcp")]
        if p.get("network") == "ws":
            parts += [f'path={p.get("path", "/")}', f'host={p.get("host", "")}']
        if p.get("tls"):
            parts += ["over-tls=true", f'sni={p.get("sni", "")}']
        parts.append("udp=true")
        return ",".join(parts)

    if t == "vmess":
        parts = [f'{name} = vmess', s, str(port), "auto", f'"{p["uuid"]}"',
                 "transport=" + p.get("network", "tcp")]
        if p.get("network") == "ws":
            parts += [f'path={p.get("path", "/")}', f'host={p.get("host", "")}']
        if p.get("tls"):
            parts += ["over-tls=true", f'sni={p.get("sni", "")}']
        parts.append("udp=true")
        return ",".join(parts)

    if t in ("shadowsocks", "ss"):
        return f'{name} = shadowsocks,{s},{port},{p["method"]},"{p["password"]}",udp=true'

    if t == "trojan":
        parts = [f'{name} = trojan', s, str(port), f'"{p["password"]}"', f'sni={p.get("sni", "")}']
        if p.get("network") == "ws":
            parts += ["transport=ws", f'path={p.get("path", "/")}', f'host={p.get("host", "")}']
        parts.append("udp=true")
        return ",".join(parts)

    if t in ("hysteria2", "hy2"):
        parts = [f'{name} = Hysteria2', s, str(port), f'"{p.get("password", "")}"', f'sni={p.get("sni", "")}']
        if p.get("insecure"):
            parts.append("skip-cert-verify=true")
        parts.append("udp=true")
        return ",".join(parts)
    return None


def _build_nodes_with_names(nodes):
    counter = {}
    lines, all_names, groups = [], [], {}
    for n in nodes:
        name = node_display_name(n, counter)
        line = _node_line(name, n)
        if line:
            lines.append(line)
            all_names.append(name)
            groups.setdefault(n.get("region", "other"), []).append(name)
    return "\n".join(lines), all_names, groups


def build_nodes(nodes):
    return _build_nodes_with_names(nodes)[0]


def _compile_loon_sections(raw_text, all_names, groups_by_region, pool="personal", xhs_default_region="", xhs_allowed_regions=None):
    cleaned = strip_mitm_sections(raw_text)
    lines = cleaned.splitlines()

    # Pass 1: 找出 [Proxy Group] 中无节点的地区组并记录
    defined_reg_names = {}
    dropped_groups = set()
    sec = ""
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s.lower()
            continue
        if sec == "[proxy group]" and "=" in s and not s.startswith("#"):
            gname = s.split("=", 1)[0].strip()
            if gname in REGION_GROUP_MAP:
                rcode = REGION_GROUP_MAP[gname]
                defined_reg_names[rcode] = gname
                if not groups_by_region.get(rcode):
                    dropped_groups.add(gname)

    allowed_xhs = [r for r in (xhs_allowed_regions or ["us", "uk", "nz", "it"]) if r not in ("cn", "hk", "tw", "mo")]
    if xhs_default_region in allowed_xhs:
        allowed_xhs = [xhs_default_region] + [r for r in allowed_xhs if r != xhs_default_region]
    allowed_xhs_gnames = [defined_reg_names.get(r, PLAIN_CODE_TO_GROUP_NAME.get(r, r)) for r in allowed_xhs if groups_by_region.get(r)]

    # Pass 2: 重写 [Proxy Group] 与补齐 [Remote Rule] 的 tag/policy
    out = []
    sec = ""
    defined_groups = set()
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s.lower()
            out.append(ln)
            continue

        if sec == "[proxy group]" and "=" in s and not s.startswith("#"):
            gname, rhs = [x.strip() for x in ln.split("=", 1)]
            if gname in dropped_groups:
                continue
            tokens = [t.strip() for t in rhs.split(",") if t.strip()]
            if not tokens:
                continue
            gtype = tokens[0]
            items, opts = [], []
            for t in tokens[1:]:
                if "=" in t:
                    k = t.split("=", 1)[0].strip().lower()
                    if k in ("policy-regex-filter",):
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
                    items = list(all_names) if all_names else ["DIRECT"]
            elif gname in ALL_NODE_GROUPS:
                items = list(all_names) if all_names else ["DIRECT"]
            elif "小红书" in gname:
                if allowed_xhs_gnames:
                    items = list(allowed_xhs_gnames)
                else:
                    kept = [x for x in items if x not in dropped_groups and x not in ("DIRECT", "🇭🇰 香港", "香港", "🇹🇼 台湾", "台湾")]
                    items = kept if kept else ["REJECT"]
            else:
                items = [x for x in items if x not in dropped_groups]
                if not items:
                    items = (list(all_names) or ["DIRECT"]) if gname in ("🚀 节点选择", "节点选择") else ["DIRECT"]

            defined_groups.add(gname)
            rebuilt = f"{gname} = {gtype}, {', '.join(items)}"
            if opts:
                rebuilt += f", {', '.join(opts)}"
            out.append(rebuilt)
            continue

        if sec == "[remote rule]" and s and not s.startswith("#") and s.startswith("http"):
            parts = [p.strip() for p in ln.split(",") if p.strip()]
            url = parts[0]
            has_pol = any(p.lower().startswith("policy=") for p in parts[1:])
            has_tag = any(p.lower().startswith("tag=") for p in parts[1:])
            if not has_pol and len(parts) >= 2 and "=" not in parts[1]:
                pol = parts[1]
                m_tag = re.search(r"/([A-Za-z0-9_+-]+)\.(?:list|lsr)$", url)
                tag_val = m_tag.group(1) if m_tag else "规则集"
                out.append(f"{url}, policy={pol}, tag={tag_val}, enabled=true")
                continue
            if not has_tag:
                m_tag = re.search(r"/([A-Za-z0-9_+-]+)\.(?:list|lsr)$", url)
                tag_val = m_tag.group(1) if m_tag else "规则集"
                out.append(ln.rstrip() + f", tag={tag_val}")
                continue

        out.append(ln)
    return "\n".join(out).rstrip() + "\n"


def generate(nodes, template=None, pool="personal", xhs_default_region="", xhs_allowed_regions=None):
    node_text, all_names, groups_by_region = _build_nodes_with_names(nodes)
    tpl = template if (template and PLACEHOLDER in template) else build_loon_template(pool == "corp")
    rendered = tpl.replace(PLACEHOLDER, node_text)
    return _compile_loon_sections(
        rendered, all_names, groups_by_region, pool=pool,
        xhs_default_region=xhs_default_region, xhs_allowed_regions=xhs_allowed_regions,
    )
