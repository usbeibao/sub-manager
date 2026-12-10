from rich_templates import strip_mitm_sections, reorder_clash_manual_group
"""
Clash / Mihomo YAML 生成器 (Clash Verge)
支持 Mihomo 动态分组与 Classic 展开双模式；自动裁剪当前无匹配节点的空地区组；
针对企业空间「📕 小红书运营」支持按员工首选合规区置顶，且无合规节点时锁死 REJECT 防属地穿帮。
"""
import re as _re
import yaml
from .common import region_label, node_display_name, sort_regions

REGION_EMOJI_MAP = {
    "us": "🇺🇸 美国",
    "hk": "🇭🇰 香港",
    "au": "🇦🇺 澳洲",
    "uk": "🇬🇧 英国",
    "nz": "🇳🇿 新西兰",
    "it": "🇮🇹 意大利",
    "de": "🇩🇪 德国",
    "jp": "🇯🇵 日本",
    "sg": "🇸🇬 新加坡",
    "kr": "🇰🇷 韩国",
    "tw": "🇹🇼 台湾",
}


def _name(node, counter=None):
    return node_display_name(node, counter)


def node_to_clash(n, counter=None):
    p = n["params"]
    t = n["type"]
    name = _name(n, counter)
    base = {"name": name, "server": n["server"], "port": int(n["port"])}

    if t == "reality":
        net = "xhttp" if p.get("network") in ("xhttp", "splithttp") else p.get("network", "tcp")
        ropts = {"public-key": p.get("pbk", ""), "short-id": p.get("sid", "")}
        if p.get("pqv"):
            ropts["support-x25519mlkem768"] = True
        d = {**base, "type": "vless", "uuid": p["uuid"], "network": net,
             "tls": True, "udp": True, "packet-encoding": "xudp", "servername": p.get("sni", ""),
             "reality-opts": ropts,
             "client-fingerprint": p.get("fp", "chrome")}
        if net == "tcp" and p.get("flow"):
            d["flow"] = p["flow"]
        if net == "grpc":
            d["grpc-opts"] = {"grpc-service-name": p.get("serviceName", "grpc")}
        elif net == "xhttp":
            alpn = p.get("alpn")
            d["alpn"] = alpn if isinstance(alpn, list) else ([str(alpn)] if alpn else ["h2"])
            xopts = {"path": p.get("path", "/")}
            if p.get("host"):
                xopts["host"] = p["host"]
            if p.get("mode"):
                xopts["mode"] = p["mode"]
            d["xhttp-opts"] = xopts
        return d
    if t == "vless":
        net = "xhttp" if p.get("network") in ("xhttp", "splithttp") else p.get("network", "tcp")
        d = {**base, "type": "vless", "uuid": p["uuid"], "network": net, "udp": True, "packet-encoding": "xudp"}
        if p.get("tls"):
            d["tls"] = True
            d["servername"] = p.get("sni", "")
            d["client-fingerprint"] = p.get("fp", "chrome")
        if net == "ws":
            d["ws-opts"] = {"path": p.get("path", "/"), "headers": {"Host": p.get("host", "")}}
        elif net == "grpc":
            d["grpc-opts"] = {"grpc-service-name": p.get("serviceName", "grpc")}
        elif net == "xhttp":
            if p.get("tls"):
                alpn = p.get("alpn")
                d["alpn"] = alpn if isinstance(alpn, list) else ([str(alpn)] if alpn else ["h2"])
            xopts = {"path": p.get("path", "/")}
            if p.get("host"):
                xopts["host"] = p["host"]
            if p.get("mode"):
                xopts["mode"] = p["mode"]
            d["xhttp-opts"] = xopts
        if net == "tcp" and p.get("flow"):
            d["flow"] = p["flow"]
        return d
    if t == "vmess":
        d = {**base, "type": "vmess", "uuid": p["uuid"], "alterId": int(p.get("alterId", 0)),
             "cipher": p.get("security", "auto"), "network": p.get("network", "tcp"), "udp": True}
        if p.get("tls"):
            d["tls"] = True; d["servername"] = p.get("sni", "")
        if p.get("network") == "ws":
            d["ws-opts"] = {"path": p.get("path", "/"), "headers": {"Host": p.get("host", "")}}
        return d
    if t in ("shadowsocks", "ss"):
        return {**base, "type": "ss", "cipher": p["method"], "password": p["password"], "udp": True}
    if t == "trojan":
        d = {**base, "type": "trojan", "password": p["password"], "udp": True, "sni": p.get("sni", "")}
        if p.get("network") == "ws":
            d["network"] = "ws"
            d["ws-opts"] = {"path": p.get("path", "/"), "headers": {"Host": p.get("host", "")}}
        return d
    if t in ("hysteria2", "hy2"):
        d = {**base, "type": "hysteria2", "password": p.get("password", ""),
             "sni": p.get("sni", ""), "skip-cert-verify": bool(p.get("insecure", False))}
        mport = str(p.get("mport") or "").strip()
        if mport and ("-" in mport or ":" in mport):
            d["ports"] = mport.replace(":", "-")
            d["hop-interval"] = int(p.get("hop_interval") or 60)
        if p.get("obfs"):
            d["obfs"] = p["obfs"]; d["obfs-password"] = p.get("obfs_pass", "")
        return d
    if t == "tuic":
        return {**base, "type": "tuic", "uuid": p.get("uuid", ""), "password": p.get("password", ""),
                "sni": p.get("sni", ""), "alpn": [p.get("alpn", "h3")],
                "congestion-controller": p.get("congestion", "bbr"),
                "skip-cert-verify": bool(p.get("insecure", False)), "udp-relay-mode": "native"}
    return None


SPECIAL_TARGETS = {
    "兜底": "🔄 兜底后备",
    "节点选择": "🚀 节点选择",
    "流媒体": "流媒体",
    "港台流媒体": "港台流媒体",
    "直连": "DIRECT",
    "拒绝": "REJECT",
}

CHECK_URL = "http://www.gstatic.com/generate_204"


def generate_from_template(nodes, template, classic=False, xhs_default_region="", xhs_allowed_regions=None):
    proxies = []
    _counter = {}
    for n in nodes:
        c = node_to_clash(n, _counter)
        if c:
            proxies.append(c)

    out = []
    for line in template.split("\n"):
        stripped = line.strip()
        indent = line[:len(line) - len(line.lstrip())]
        if "{{PROXIES}}" in stripped:
            if proxies:
                block = yaml.dump(proxies, allow_unicode=True, sort_keys=False,
                                  default_flow_style=False)
                for bl in block.rstrip("\n").split("\n"):
                    out.append(indent + bl)
            else:
                out.append(indent + "- {name: DIRECT, type: direct}")
            continue
        out.append(line)
    result = "\n".join(out)

    try:
        cfg = yaml.safe_load(result)
    except yaml.YAMLError:
        return result
    if not isinstance(cfg, dict) or "proxy-groups" not in cfg or not isinstance(cfg["proxy-groups"], list):
        return result

    valid_names = [p["name"] for p in cfg.get("proxies", []) if isinstance(p, dict) and p.get("name")]

    # 若指定了企业小红书白名单地区或员工默认首选地区，动态调整「📕 小红书运营」候选列表
    allowed_group_names = None
    if xhs_allowed_regions:
        allowed_group_names = [REGION_EMOJI_MAP[r] for r in xhs_allowed_regions if r in REGION_EMOJI_MAP]
    preferred_xhs_group = REGION_EMOJI_MAP.get((xhs_default_region or "").lower())

    removed = set()
    kept_groups = []
    for g in cfg["proxy-groups"]:
        if not isinstance(g, dict):
            continue
        if g.get("name") == "📕 小红书运营":
            cand = list(allowed_group_names) if allowed_group_names else list(g.get("proxies", []))
            # 严禁混入 DIRECT 或香港组
            cand = [x for x in cand if x not in ("DIRECT", "🇭🇰 香港", "香港节点")]
            if preferred_xhs_group and preferred_xhs_group in cand:
                cand = [preferred_xhs_group] + [x for x in cand if x != preferred_xhs_group]
            g["proxies"] = cand

        if g.get("include-all"):
            pat = g.get("filter")
            if pat:
                try:
                    matched = [nm for nm in valid_names if _re.search(pat, nm)]
                except _re.error:
                    matched = []
            else:
                matched = list(valid_names)

            if not matched and not g.get("proxies"):
                removed.add(g["name"])
                continue
            if classic:
                g.pop("filter", None)
                g.pop("include-all", None)
                g["proxies"] = list(g.get("proxies", [])) + matched
        kept_groups.append(g)

    # 迭代清理被删空地区组的引用
    changed = True
    while changed:
        changed = False
        survivors = []
        for g in kept_groups:
            gname = g.get("name")
            if gname in removed:
                continue
            if g.get("include-all"):
                survivors.append(g)
                continue
            new_proxies = [p for p in g.get("proxies", []) if p not in removed]
            if new_proxies != g.get("proxies", []):
                g["proxies"] = new_proxies
            if not new_proxies:
                if gname == "📕 小红书运营":
                    # 防穿帮死锁：若当前无任何小红书合规地区节点，宁可 REJECT 阻断也绝不回退直连/香港
                    g["proxies"] = ["REJECT"]
                    survivors.append(g)
                    continue
                removed.add(gname)
                changed = True
                continue
            survivors.append(g)
        kept_groups = survivors

    cfg["proxy-groups"] = kept_groups
    surviving_names = {g.get("name") for g in kept_groups if isinstance(g, dict)}
    fallback_target = "🚀 节点选择" if "🚀 节点选择" in surviving_names else "DIRECT"

    if "rules" in cfg and removed:
        new_rules = []
        for r in cfg["rules"]:
            parts = [x.strip() for x in str(r).split(",")]
            if len(parts) >= 2:
                tgt_idx = -2 if parts[-1] == "no-resolve" else -1
                if parts[tgt_idx] in removed:
                    parts[tgt_idx] = "REJECT" if "xiaohongshu" in str(r).lower() else fallback_target
                    r = ",".join(parts)
            new_rules.append(r)
        cfg["rules"] = new_rules

    return yaml.dump(cfg, allow_unicode=True, sort_keys=False, default_flow_style=False)


def generate(nodes, extra_subconverter_yaml=None, clash_rules=None, template=None, classic=False,
             xhs_default_region="", xhs_allowed_regions=None):
    if template and "{{" in template:
        return generate_from_template(
            nodes, template, classic=classic,
            xhs_default_region=xhs_default_region,
            xhs_allowed_regions=xhs_allowed_regions,
        )

    proxies = []
    node_region = {}
    _counter = {}
    for n in nodes:
        c = node_to_clash(n, _counter)
        if c:
            proxies.append(c)
            node_region[c["name"]] = n.get("region", "other")

    if extra_subconverter_yaml:
        try:
            extra = yaml.safe_load(extra_subconverter_yaml)
            if isinstance(extra, dict) and extra.get("proxies"):
                for ep in extra["proxies"]:
                    proxies.append(ep)
                    node_region[ep["name"]] = "other"
        except yaml.YAMLError:
            pass

    names = [p["name"] for p in proxies]
    region_members = {}
    for name, r in node_region.items():
        region_members.setdefault(r, []).append(name)

    groups = []
    region_group_names = []
    region_group_map = {}
    for r in sort_regions(region_members.keys()):
        gname = f"{region_label(r)}节点"
        region_group_map[r] = gname
        region_group_names.append(gname)

    groups.append({"name": "🚀 节点选择", "type": "select",
                   "proxies": ["♻️ 自动选择", "🔄 兜底后备"] + region_group_names})
    groups.append({"name": "♻️ 自动选择", "type": "url-test",
                   "proxies": names or ["DIRECT"], "url": CHECK_URL, "interval": 300})
    groups.append({"name": "🔄 兜底后备", "type": "fallback",
                   "proxies": region_group_names or names or ["DIRECT"],
                   "url": CHECK_URL, "interval": 60})
    for r, members in region_members.items():
        groups.append({"name": region_group_map[r], "type": "url-test",
                       "proxies": members, "url": CHECK_URL, "interval": 300})

    stream_choices = ["🔄 兜底后备", "🚀 节点选择"] + region_group_names
    groups.append({"name": "流媒体", "type": "select", "proxies": stream_choices})

    ht_groups = [region_group_map[r] for r in ("hk", "tw") if r in region_group_map]
    groups.append({"name": "港台流媒体", "type": "select", "proxies": ht_groups + ["🔄 兜底后备", "🚀 节点选择"]})
    groups.append({"name": "🐟 漏网之鱼", "type": "select",
                   "proxies": ["🚀 节点选择", "🔄 兜底后备", "DIRECT"]})

    def resolve_target(t):
        if t in region_group_map:
            return region_group_map[t]
        if t in SPECIAL_TARGETS:
            return SPECIAL_TARGETS[t]
        existing = {g["name"] for g in groups}
        if t in existing or t in ("DIRECT", "REJECT"):
            return t
        return "🔄 兜底后备"

    rules_def = clash_rules if clash_rules is not None else []
    rules = []
    for item in rules_def:
        rule_kw = item.get("rule", "")
        target = resolve_target(item.get("target", "兜底"))
        if rule_kw:
            rules.append(f"GEOSITE,{rule_kw},{target}")
    rules += [
        "GEOSITE,geolocation-!cn,🚀 节点选择",
        "GEOSITE,cn,DIRECT",
        "GEOIP,CN,DIRECT,no-resolve",
        "MATCH,🐟 漏网之鱼",
    ]

    config = {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "info",
        "proxies": proxies,
        "proxy-groups": groups,
        "rules": rules,
    }
    return yaml.dump(config, allow_unicode=True, sort_keys=False, default_flow_style=False)


def generate_nodes(nodes):
    return generate(nodes, template=None, classic=True)
