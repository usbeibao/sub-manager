"""
Quantumult X 生成器 (模板占位符模式)
只生成 [server_local] 段节点行, 注入模板 {{NODES}}。
字段严格对齐用户真实配置:
  vless=server:port, method=none, password=uuid, obfs=over-tls, obfs-host=sni,
        reality-base64-pubkey=pbk, reality-hex-shortid=sid,
        vless-flow=xtls-rprx-vision, tag=日本1
命名: 纯中文地区名+序号
"""
from .common import fmt_host
from .common import region_label, sort_regions

PLACEHOLDER = "{{NODES}}"


def _node_line(tag, n):
    p = n["params"]
    t = n["type"]
    addr = f"{fmt_host(n['server'])}:{n['port']}"

    if t == "reality":
        parts = [f"vless={addr}", "method=none", f"password={p['uuid']}"]
        net = p.get("network", "tcp")
        if net == "grpc":
            parts.append("obfs=grpc")
            parts.append(f"obfs-uri={p.get('serviceName','grpc')}")
        else:
            parts.append("obfs=over-tls")
        parts.append(f"obfs-host={p.get('sni','')}")
        parts.append(f"reality-base64-pubkey={p.get('pbk','')}")
        if p.get("sid"):
            parts.append(f"reality-hex-shortid={p['sid']}")
        if p.get("flow"):
            parts.append(f"vless-flow={p['flow']}")
        parts.append("udp-relay=true")
        parts.append(f"tag={tag}")
        return ",".join(parts)

    if t == "vless":
        parts = [f"vless={addr}", "method=none", f"password={p['uuid']}"]
        net = p.get("network", "tcp")
        if net == "ws":
            parts.append("obfs=wss" if p.get("tls") else "obfs=ws")
            parts.append(f"obfs-uri={p.get('path','/')}")
            parts.append(f"obfs-host={p.get('host','')}")
        elif p.get("tls"):
            parts.append("obfs=over-tls")
            parts.append(f"obfs-host={p.get('sni','')}")
        parts.append("udp-relay=true")
        parts.append(f"tag={tag}")
        return ",".join(parts)

    if t == "vmess":
        parts = [f"vmess={addr}", "method=aes-128-gcm", f"password={p['uuid']}"]
        net = p.get("network", "tcp")
        if net == "ws":
            parts.append("obfs=wss" if p.get("tls") else "obfs=ws")
            parts.append(f"obfs-uri={p.get('path','/')}")
            parts.append(f"obfs-host={p.get('host','')}")
        elif p.get("tls"):
            parts.append("obfs=over-tls")
            parts.append(f"obfs-host={p.get('sni','')}")
        parts.append("udp-relay=true")
        parts.append(f"tag={tag}")
        return ",".join(parts)

    if t in ("shadowsocks", "ss"):
        return f"shadowsocks={addr},method={p['method']},password={p['password']},udp-relay=true,tag={tag}"

    if t == "trojan":
        parts = [f"trojan={addr}", f"password={p['password']}", "over-tls=true",
                 f"tls-host={p.get('sni','')}", "tls-verification=true", "udp-relay=true", f"tag={tag}"]
        return ",".join(parts)

    return None


def _build_nodes_with_tags(nodes):
    from .common import node_display_name
    counter = {}
    lines = []
    groups = {}
    for n in nodes:
        tag = node_display_name(n, counter)
        line = _node_line(tag, n)
        if line:
            lines.append(line)
            groups.setdefault(n.get("region", "other"), []).append(tag)
    return "\n".join(lines), groups


def build_nodes(nodes):
    return _build_nodes_with_tags(nodes)[0]


def generate(nodes, template=None):
    node_text, groups_by_region = _build_nodes_with_tags(nodes)
    if template and PLACEHOLDER in template:
        return template.replace(PLACEHOLDER, node_text)
    policy_lines = []
    region_group_names = []
    for r in sort_regions(groups_by_region.keys()):
        tags = groups_by_region[r]
        gname = f"{region_label(r)}节点"
        region_group_names.append(gname)
        policy_lines.append(f"url-latency-benchmark={gname}, {', '.join(tags)}, check-interval=300, tolerance=0")
    choices = ", ".join(region_group_names + ["direct"]) if region_group_names else "direct"
    return f"""[general]
server_check_url=http://cp.cloudflare.com/generate_204

[server_local]
{node_text}

[policy]
static=节点选择, {choices}
{chr(10).join(policy_lines)}

[filter_local]
final, 节点选择
"""


def generate_corp(nodes, xhs_default_region="", xhs_allowed_regions=None):
    """企业空间 Quantumult X 动态配置：自动剔除空地区分组，主走美国并内置小红书防穿帮规则。"""
    node_text, groups_by_region = _build_nodes_with_tags(nodes)
    pref_order = ["us", "hk", "au", "sg", "jp", "uk", "nz", "it", "de", "kr", "tw", "other"]
    present = sorted(groups_by_region.keys(), key=lambda r: pref_order.index(r) if r in pref_order else 99)

    policy_lines = []
    reg_gnames = {}
    for r in present:
        gname = f"{region_label(r)}节点"
        reg_gnames[r] = gname
        policy_lines.append(f"url-latency-benchmark={gname}, {', '.join(groups_by_region[r])}, check-interval=300, tolerance=50")

    main_choices = [reg_gnames[r] for r in present] + ["direct"]
    allowed = [r for r in (xhs_allowed_regions or ["us", "uk", "nz", "it"]) if r not in ("cn", "hk", "tw", "mo")]
    if xhs_default_region in allowed:
        allowed = [xhs_default_region] + [r for r in allowed if r != xhs_default_region]
    xhs_choices = [reg_gnames[r] for r in allowed if r in reg_gnames] or ["reject"]

    return f"""[general]
server_check_url=http://www.gstatic.com/generate_204
dns_exclusion_list=*.cmpassport.com, *.jegotrip.com.cn, *.icitymobile.mobi, id6.me

[dns]
server=223.5.5.5
server=119.29.29.29

[server_local]
{node_text}

[policy]
static=🚀 办公主选, {', '.join(main_choices)}
static=📕 小红书运营, {', '.join(xhs_choices)}
{chr(10).join(policy_lines)}

[filter_local]
host-suffix, xiaohongshu.com, 📕 小红书运营
host-suffix, xhscdn.com, 📕 小红书运营
host-suffix, xhslink.com, 📕 小红书运营
host-suffix, rednote.com, 📕 小红书运营
host-keyword, xiaohongshu, 📕 小红书运营
host-suffix, cn, direct
ip-cidr, 10.0.0.0/8, direct
ip-cidr, 172.16.0.0/12, direct
ip-cidr, 192.168.0.0/16, direct
geoip, cn, direct
final, 🚀 办公主选
"""
