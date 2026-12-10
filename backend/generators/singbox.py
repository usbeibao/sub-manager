"""
sing-box 客户端 JSON 配置生成器 (SFI / SFA / SFM / Hiddify / NekoBox)
全协议支持: REALITY / Hysteria2 / TUIC / VLESS / VMess / Trojan / Shadowsocks
采用 sing-box 1.11+ 现代路由与二进制 .srs 规则集结构，国内直连 + 广告拦截 + 自动测速分组。
"""
import json
from .common import node_display_name, region_label, sort_regions

SRS_BASE = "https://testingcf.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@sing"
CHECK_URL = "http://www.gstatic.com/generate_204"


def node_to_outbound(n, counter=None):
    p = n.get("params") or {}
    t = n.get("type")
    tag = node_display_name(n, counter)
    server = n["server"]
    port = int(n["port"])

    if t == "reality":
        ob = {
            "type": "vless",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": p["uuid"],
            "packet_encoding": "xudp",
            "tls": {
                "enabled": True,
                "server_name": p.get("sni", ""),
                "utls": {"enabled": True, "fingerprint": p.get("fp", "chrome")},
                "reality": {
                    "enabled": True,
                    "public_key": p.get("pbk", ""),
                    "short_id": p.get("sid", ""),
                },
            },
        }
        if p.get("flow"):
            ob["flow"] = p["flow"]
        if p.get("network") == "grpc":
            ob["transport"] = {"type": "grpc", "service_name": p.get("serviceName", "grpc")}
        return ob

    if t == "vless":
        ob = {"type": "vless", "tag": tag, "server": server, "server_port": port, "uuid": p["uuid"], "packet_encoding": "xudp"}
        if p.get("flow"):
            ob["flow"] = p["flow"]
        if p.get("tls"):
            ob["tls"] = {"enabled": True, "server_name": p.get("sni", "")}
        if p.get("network") == "ws":
            ob["transport"] = {
                "type": "ws",
                "path": p.get("path", "/"),
                "headers": {"Host": p.get("host", "")} if p.get("host") else {},
            }
        return ob

    if t == "vmess":
        ob = {
            "type": "vmess",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": p["uuid"],
            "security": p.get("security", "auto"),
            "alter_id": int(p.get("alterId", 0)),
            "packet_encoding": "packetaddr",
        }
        if p.get("tls"):
            ob["tls"] = {"enabled": True, "server_name": p.get("sni", "")}
        if p.get("network") == "ws":
            ob["transport"] = {
                "type": "ws",
                "path": p.get("path", "/"),
                "headers": {"Host": p.get("host", "")} if p.get("host") else {},
            }
        return ob

    if t in ("hysteria2", "hy2"):
        ob = {
            "type": "hysteria2",
            "tag": tag,
            "server": server,
            "server_port": port,
            "password": p.get("password", ""),
            "tls": {
                "enabled": True,
                "server_name": p.get("sni", ""),
                "alpn": ["h3"],
                "insecure": bool(p.get("insecure", False)),
            },
        }
        mport = str(p.get("mport") or "").strip()
        if mport and ("-" in mport or ":" in mport):
            ob.pop("server_port", None)
            ob["server_ports"] = [mport.replace("-", ":")]
            ob["hop_interval"] = f"{int(p.get('hop_interval') or 60)}s"
        if p.get("obfs"):
            ob["obfs"] = {"type": p["obfs"], "password": p.get("obfs_pass", "")}
        return ob

    if t == "tuic":
        return {
            "type": "tuic",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": p.get("uuid", ""),
            "password": p.get("password", ""),
            "congestion_control": p.get("congestion", "bbr"),
            "udp_relay_mode": "native",
            "tls": {
                "enabled": True,
                "server_name": p.get("sni", ""),
                "alpn": [p.get("alpn", "h3")],
                "insecure": bool(p.get("insecure", False)),
            },
        }

    if t in ("shadowsocks", "ss"):
        return {
            "type": "shadowsocks",
            "tag": tag,
            "server": server,
            "server_port": port,
            "method": p["method"],
            "password": p["password"],
        }

    if t == "trojan":
        ob = {
            "type": "trojan",
            "tag": tag,
            "server": server,
            "server_port": port,
            "password": p["password"],
            "tls": {"enabled": True, "server_name": p.get("sni", "")},
        }
        if p.get("network") == "ws":
            ob["transport"] = {
                "type": "ws",
                "path": p.get("path", "/"),
                "headers": {"Host": p.get("host", "")} if p.get("host") else {},
            }
        return ob

    return None


def _v37_orig_sb_generate(nodes, pool="personal", xhs_default_region="", xhs_allowed_regions=None):
    counter = {}
    proxy_obs = []
    region_tags = {}
    for n in nodes:
        ob = node_to_outbound(n, counter)
        if ob:
            proxy_obs.append(ob)
            region_tags.setdefault(n.get("region", "other"), []).append(ob["tag"])

    all_tags = [o["tag"] for o in proxy_obs]
    region_group_obs = []
    region_group_map = {}
    corp_order = ["us", "hk", "au", "uk", "nz", "it", "sg", "de", "jp", "kr", "tw", "other"]
    ordered_regs = sorted(region_tags.keys(), key=lambda r: corp_order.index(r) if r in corp_order else 99) if pool == "corp" else sort_regions(region_tags.keys())
    for r in ordered_regs:
        gname = f"{region_label(r)}节点"
        region_group_map[r] = gname
        region_group_obs.append({
            "type": "urltest",
            "tag": gname,
            "outbounds": region_tags[r],
            "url": CHECK_URL,
            "interval": "5m",
            "tolerance": 50,
        })
    region_group_names = list(region_group_map.values())

    if pool == "corp":
        main_choices = (region_group_names + all_tags) if all_tags else ["direct"]
        allowed_xhs = xhs_allowed_regions or ["us", "uk", "nz", "it"]
        xhs_choices = [region_group_map[r] for r in allowed_xhs if r in region_group_map and r != "hk"]
        pref_g = region_group_map.get((xhs_default_region or "").lower())
        if pref_g and pref_g in xhs_choices:
            xhs_choices = [pref_g] + [x for x in xhs_choices if x != pref_g]
        outbounds = [
            {"type": "selector", "tag": "🚀 节点选择", "outbounds": main_choices},
            {"type": "selector", "tag": "📕 小红书运营", "outbounds": xhs_choices or ["block"]},
        ]
    else:
        outbounds = [
            {
                "type": "selector",
                "tag": "🚀 节点选择",
                "outbounds": (["♻️ 自动选择"] + region_group_names + all_tags + ["direct"]) if all_tags else ["direct"],
            },
        ]
        if all_tags:
            outbounds.append({
                "type": "urltest",
                "tag": "♻️ 自动选择",
                "outbounds": all_tags,
                "url": CHECK_URL,
                "interval": "5m",
                "tolerance": 50,
            })
    outbounds.extend(region_group_obs)
    outbounds.extend(proxy_obs)
    outbounds.append({"type": "direct", "tag": "direct"})
    if pool == "corp":
        outbounds.append({"type": "block", "tag": "block"})

    config = {
        "log": {"level": "info", "timestamp": True},
        "dns": {
            "servers": [
                {"tag": "dns_proxy", "type": "https", "server": "1.1.1.1", "detour": "🚀 节点选择"},
                {"tag": "dns_direct", "type": "udp", "server": "223.5.5.5"},
            ],
            "rules": [
                {"rule_set": ["geosite-cn"], "server": "dns_direct"},
            ],
            "final": "dns_proxy",
            "strategy": "ipv4_only",
        },
        "inbounds": [
            {
                "type": "tun",
                "tag": "tun-in",
                "address": ["172.19.0.1/30"],
                "auto_route": True,
                "strict_route": True,
            },
            {
                "type": "mixed",
                "tag": "mixed-in",
                "listen": "127.0.0.1",
                "listen_port": 7890,
            },
        ],
        "outbounds": outbounds,
        "route": {
            "auto_detect_interface": True,
            "default_domain_resolver": "dns_direct",
            "rule_set": [
                {
                    "tag": "geosite-ads",
                    "type": "remote",
                    "format": "binary",
                    "url": f"{SRS_BASE}/geo/geosite/category-ads-all.srs",
                    "download_detour": "🚀 节点选择",
                },
                {
                    "tag": "geosite-cn",
                    "type": "remote",
                    "format": "binary",
                    "url": f"{SRS_BASE}/geo/geosite/cn.srs",
                    "download_detour": "🚀 节点选择",
                },
                {
                    "tag": "geoip-cn",
                    "type": "remote",
                    "format": "binary",
                    "url": f"{SRS_BASE}/geo/geoip/cn.srs",
                    "download_detour": "🚀 节点选择",
                },
            ],
            "rules": [
                {"action": "sniff"},
                {"protocol": "dns", "action": "hijack-dns"},
                {"ip_is_private": True, "outbound": "direct"},
                {"rule_set": ["geosite-ads"], "action": "reject"},
                *([{"domain_suffix": ["xiaohongshu.com", "xhscdn.com", "xhslink.com"], "outbound": "📕 小红书运营"}] if pool == "corp" else []),
                {"rule_set": ["geosite-cn", "geoip-cn"], "outbound": "direct"},
            ],
            "final": "🚀 节点选择",
        },
    }
    return json.dumps(config, ensure_ascii=False, indent=2)


def generate(*args, **kwargs):
    import json as _json
    raw = _v37_orig_sb_generate(*args, **kwargs)
    try:
        doc = _json.loads(raw)
        obs = doc.get("outbounds") or []
        is_corp = (kwargs.get("pool") == "corp") or (len(args) >= 2 and args[1] == "corp") or any(o.get("tag") == "📕 小红书运营" for o in obs)
        all_proxy_tags = [o["tag"] for o in obs if o.get("tag") and o.get("type") not in ("selector", "urltest", "direct", "block", "dns")]
        import re as _re
        us_tags = [t for t in all_proxy_tags if _re.search(r"(?i)(美国|🇺🇸|\bUS\b|America)", t)]
        auto_targets = us_tags if (is_corp and us_tags) else all_proxy_tags

        main_ob = next((o for o in obs if o.get("tag") == "🚀 节点选择"), None)
        if main_ob is not None and auto_targets:
            auto_ob = next((o for o in obs if o.get("tag") == "🚀 自动选择"), None)
            if auto_ob is None:
                auto_ob = {
                    "type": "urltest",
                    "tag": "🚀 自动选择",
                    "outbounds": auto_targets,
                    "url": "https://cp.cloudflare.com/generate_204",
                    "interval": "5m",
                    "tolerance": 50,
                }
                obs.append(auto_ob)
            else:
                auto_ob["outbounds"] = auto_targets

            man_ob = next((o for o in obs if "手动选" in str(o.get("tag") or "")), None)
            man_tag = man_ob["tag"] if man_ob else ""

            head = ["🚀 自动选择"] + ([man_tag] if man_tag else [])
            rest = [x for x in (main_ob.get("outbounds") or []) if x not in head]
            main_ob["outbounds"] = head + rest
            if "default" in main_ob:
                main_ob["default"] = "🚀 自动选择"

            obs.remove(auto_ob)
            if man_ob is not None:
                obs.remove(man_ob)
            i_main = obs.index(main_ob)
            obs.insert(i_main + 1, auto_ob)
            if man_ob is not None:
                obs.insert(i_main + 2, man_ob)
            return _json.dumps(doc, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return raw
