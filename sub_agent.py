#!/usr/bin/env python3
"""
星枢 · Sub-Manager 企业节点轻量守护 Agent (sub_agent.py v3.0)
零第三方依赖 (纯 Python 3.11+ 标准库)，支持存量 Xray / xray-new 无损接管：
  1. 自动提取对外节点推送至面板企业空间 (pool=corp, multi_user=true)；
  2. 每 60s 同步在职员工专属 UUID/密码，离职禁用自动剔除；
  3. 通过本地 127.0.0.1 StatsService 采集每人精确上下行流量增量并回传面板 (网络抖动自动缓存重试)；
  4. 内置本地鉴权异步令牌桶分流器 (127.0.0.1:10086)，仅对单日超额员工实施单人精准限速 (不碰物理网卡 tc/nft，不连坐同办公室 NAT 其他同事)；
  5. 完整保留变更前原始配置快照，支持 `sub_agent.py rollback` 一键无损卸载还原。
"""
import argparse
import asyncio
import copy
import decimal
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

VERSION = "3.3"
DEFAULT_ENV_FILE = Path("/etc/sub-agent/agent.env")
DEFAULT_STATE_DIR = Path("/var/lib/sub-agent")
SERVICE_NAME = "sub-agent.service"
UNIT_PATH = Path("/etc/systemd/system") / SERVICE_NAME

ENV_TEMPLATE = """# 星枢 · Sub-Manager 节点 Agent 配置文件 (权限 0600)
SUB_API="https://sub-manager.example.com"
PUSH_TOKEN="请填入面板顶部「部署密钥」中的 PUSH_TOKEN"

# 节点身份与面板归属
NODE_NAME="tff-sjc-1"
NODE_REGION="us"
NODE_DOMAIN=""
SOURCE_ID="tff-sjc-1:xray-new"
NODE_POOL="corp"

# 机房月流量物理网卡采集 (空字符串=自动探测默认路由网卡；单机多实例时仅主实例设 REPORT_NIC="1")
NIC_INTERFACE=""
REPORT_NIC="1"

# 受管 Xray 实例信息 (灰度期可先指给 xray-new，不动老 xray)
XRAY_SERVICE="xray-new"
XRAY_BIN="/usr/local/bin/xray-new"
XRAY_CONFIG="/usr/local/etc/xray-new/config.json"

# 1=保留配置里原有的静态非 @corp.sub 客户端 (元旦前平滑过渡不断流)；0=仅允许面板在职员工专属 UUID 连接
KEEP_STATIC_CLIENTS="1"

# 本地管理与限速回环端口 (仅绑 127.0.0.1)
API_PORT="10085"
SHAPER_PORT="10086"
SYNC_INTERVAL="60"
"""


def parse_rate_bps(value, default_mbps=2):
    """将带宽字符串 (如 '2mbps', '512kbps', '250KB/s', 2) 转换为整数 bytes/second。"""
    if value is None or value == "":
        return int(default_mbps * 125000)
    multiplier = decimal.Decimal(125000)
    amount = value
    if isinstance(value, str):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\.\d+)\s*([A-Za-z/]*)\s*", value)
        if not m:
            return int(default_mbps * 125000)
        amount, unit = m.groups()
        if unit:
            byte_units = {"B/s": 1, "kB/s": 1000, "KB/s": 1000, "MB/s": 1000000}
            bit_units = {"bps": "0.125", "kb": 125, "kbps": 125, "kb/s": 125,
                         "mb": 125000, "mbps": 125000, "mb/s": 125000}
            mult = byte_units.get(unit, bit_units.get(unit.lower()))
            if mult is not None:
                multiplier = decimal.Decimal(str(mult))
    n = decimal.Decimal(str(amount)) * multiplier
    res = int(n.to_integral_value())
    return max(4096, res) if res > 0 else 0


def load_env_config(path: Path) -> dict:
    cfg = {
        "SUB_API": os.environ.get("SUB_API", ""),
        "PUSH_TOKEN": os.environ.get("PUSH_TOKEN", ""),
        "NODE_NAME": os.environ.get("NODE_NAME", socket.gethostname()),
        "NODE_REGION": os.environ.get("NODE_REGION", "us"),
        "NODE_DOMAIN": os.environ.get("NODE_DOMAIN", ""),
        "SOURCE_ID": os.environ.get("SOURCE_ID", ""),
        "NODE_POOL": os.environ.get("NODE_POOL", "corp"),
        "NIC_INTERFACE": os.environ.get("NIC_INTERFACE", ""),
        "REPORT_NIC": os.environ.get("REPORT_NIC", "1"),
        "XRAY_SERVICE": os.environ.get("XRAY_SERVICE", "xray-new"),
        "XRAY_BIN": os.environ.get("XRAY_BIN", "/usr/local/bin/xray-new"),
        "XRAY_CONFIG": os.environ.get("XRAY_CONFIG", "/usr/local/etc/xray-new/config.json"),
        "KEEP_STATIC_CLIENTS": os.environ.get("KEEP_STATIC_CLIENTS", "1"),
        "API_PORT": os.environ.get("API_PORT", "10085"),
        "SHAPER_PORT": os.environ.get("SHAPER_PORT", "10086"),
        "SYNC_INTERVAL": os.environ.get("SYNC_INTERVAL", "60"),
        "STATE_DIR": os.environ.get("STATE_DIR", str(DEFAULT_STATE_DIR)),
    }
    if path and path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k:
                cfg[k] = v
    if not cfg["SOURCE_ID"]:
        cfg["SOURCE_ID"] = f"{cfg['NODE_NAME']}:{cfg['XRAY_SERVICE']}"
    cfg["SUB_API"] = cfg["SUB_API"].rstrip("/")
    return cfg


def strip_json_comments(raw: str) -> str:
    return re.sub(r"(?m)^\s*//.*$", "", raw)


def canonical_hash(doc: dict) -> str:
    raw = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def atomic_write_preserve(dst: Path, content_bytes: bytes):
    dst_real = dst.resolve() if dst.exists() else dst
    dst_real.parent.mkdir(parents=True, exist_ok=True)
    st = dst_real.stat() if dst_real.exists() else None
    fd, tmp_name = tempfile.mkstemp(dir=dst_real.parent, prefix="." + dst_real.name + ".")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(content_bytes)
            fp.flush()
            if st is not None:
                os.fchown(fp.fileno(), st.st_uid, st.st_gid)
                shutil.copystat(dst_real, tmp_path)
            else:
                os.fchmod(fp.fileno(), 0o600)
            os.fsync(fp.fileno())
        os.replace(tmp_path, dst_real)
    finally:
        tmp_path.unlink(missing_ok=True)


def is_public_inbound(ib: dict) -> bool:
    listen = str(ib.get("listen") or "0.0.0.0").strip()
    if listen.startswith(("/", "@")) or listen.lower() == "localhost":
        return False
    try:
        return not ipaddress.ip_address(listen.strip("[]")).is_loopback
    except ValueError:
        return True


def _is_sm_managed_rule(rule: dict) -> bool:
    if not isinstance(rule, dict):
        return False
    if str(rule.get("ruleTag") or "").startswith("sm-"):
        return True
    if str(rule.get("outboundTag") or "").startswith("sm-"):
        return True
    ib_tags = rule.get("inboundTag")
    if ib_tags == ["sm-api-in"] or ib_tags == "sm-api-in":
        return True
    return False


def strip_agent_artifacts(doc: dict) -> dict:
    """无损剥离 sub_agent 注入的全部 API、统计、限速出站、路由规则及 @corp.sub 用户。"""
    clean = copy.deepcopy(doc)
    if clean.get("api", {}).get("tag") == "sm-api":
        clean.pop("api", None)
    if clean.get("_sm_added_stats"):
        clean.pop("stats", None)
        clean.pop("_sm_added_stats", None)
    if clean.get("_sm_added_policy"):
        clean.pop("policy", None)
        clean.pop("_sm_added_policy", None)

    inbounds = []
    for ib in clean.get("inbounds", []):
        if ib.get("tag") == "sm-api-in":
            continue
        clients = ib.get("settings", {}).get("clients")
        if isinstance(clients, list):
            ib["settings"]["clients"] = [
                c for c in clients if not str(c.get("email") or "").endswith("@corp.sub")
            ]
        inbounds.append(ib)
    clean["inbounds"] = inbounds

    clean["outbounds"] = [
        ob for ob in clean.get("outbounds", [])
        if not str(ob.get("tag") or "").startswith("sm-")
    ]
    if isinstance(clean.get("routing"), dict) and isinstance(clean["routing"].get("rules"), list):
        clean["routing"]["rules"] = [
            r for r in clean["routing"]["rules"] if not _is_sm_managed_rule(r)
        ]
    return clean


def transform_xray_config(
    base_doc: dict,
    users: list,
    l7_block: dict,
    *,
    l7_rules: dict | None = None,
    api_port: int = 10085,
    shaper_port: int = 10086,
    shaper_secret: str = "sm-local-secret",
    keep_static_clients: bool = True,
) -> dict:
    """
    在保留原配置路由与非受管入站的前提下，幂等生成候选 Xray 配置：
      - rules[0] 强制放置 sm-api-in -> sm-api (避免被 127.0.0.1/32 -> blackhole SSRF 规则误杀)；
      - 限速员工规则置于全部 blackhole 安全规则之后、所有 direct/proxy 放行规则之前 (防止 googlevideo.com 等域名规则旁路限速)。
    """
    doc = strip_agent_artifacts(base_doc)

    if "stats" not in doc:
        doc["stats"] = {}
        doc["_sm_added_stats"] = True
    if "policy" not in doc:
        doc["policy"] = {}
        doc["_sm_added_policy"] = True

    levels = doc["policy"].setdefault("levels", {})
    for lv in ("0", "1"):
        lv_obj = levels.setdefault(lv, {})
        lv_obj["statsUserUplink"] = True
        lv_obj["statsUserDownlink"] = True

    doc["api"] = {
        "tag": "sm-api",
        "services": ["HandlerService", "StatsService"],
    }

    # 1. 注入受管员工客户端 + 本地 gRPC API 入站 (支持公网直连与 dokodemo-door 本机回环前置)
    inbounds = doc.setdefault("inbounds", [])
    forwarded_loopback_ports = {
        int(ib["settings"]["port"])
        for ib in inbounds
        if is_public_inbound(ib)
        and str(ib.get("protocol") or "").lower() == "dokodemo-door"
        and str(ib.get("settings", {}).get("port") or "").isdigit()
    }
    for ib in inbounds:
        ib_port = int(ib.get("port")) if str(ib.get("port") or "").isdigit() else 0
        if not is_public_inbound(ib) and ib_port not in forwarded_loopback_ports:
            continue
        proto = str(ib.get("protocol") or "").lower()
        if proto not in ("vless", "vmess", "trojan"):
            continue
        settings = ib.setdefault("settings", {})
        orig_clients = settings.get("clients") or []
        static_clients = [c for c in orig_clients if not str(c.get("email") or "").endswith("@corp.sub")]
        seed = static_clients[0] if static_clients else {}
        net = str(ib.get("streamSettings", {}).get("network") or "tcp").lower()
        if net in ("tcp", "raw"):
            seed_flow = seed.get("flow", "xtls-rprx-vision" if ib.get("streamSettings", {}).get("security") == "reality" else "")
        else:
            # XHTTP / WS / gRPC 严禁携带 xtls-rprx-vision flow
            seed_flow = "" 

        kept = list(static_clients) if keep_static_clients else []
        seen_ids = {c.get("id") or c.get("password") for c in kept if (c.get("id") or c.get("password"))}

        for u in users:
            email = u["email"]
            if proto == "vless":
                if u["uuid"] in seen_ids:
                    continue
                entry = {"id": u["uuid"], "email": email, "level": 0}
                if seed_flow:
                    entry["flow"] = seed_flow
                kept.append(entry)
                seen_ids.add(u["uuid"])
            elif proto == "vmess":
                if u["uuid"] in seen_ids:
                    continue
                kept.append({"id": u["uuid"], "alterId": 0, "email": email, "level": 0})
                seen_ids.add(u["uuid"])
            elif proto == "trojan":
                if u["password"] in seen_ids:
                    continue
                kept.append({"password": u["password"], "email": email, "level": 0})
                seen_ids.add(u["password"])
        settings["clients"] = kept

    inbounds.append({
        "listen": "127.0.0.1",
        "port": int(api_port),
        "protocol": "dokodemo-door",
        "tag": "sm-api-in",
        "settings": {"address": "127.0.0.1"},
    })

    # 2. 注入黑洞兜底与超额员工专属本地 SOCKS5 限速出站
    outbounds = doc.setdefault("outbounds", [])
    bh_tag = next((o.get("tag") for o in outbounds if str(o.get("protocol", "")).lower() in ("blackhole", "block") and o.get("tag")), None)
    if not bh_tag:
        bh_tag = "sm-blackhole"
        outbounds.append({"tag": bh_tag, "protocol": "blackhole", "settings": {}})

    throttled_users = [u for u in users if u.get("throttled")]
    for u in throttled_users:
        tid = u["token_id"]
        outbounds.append({
            "tag": f"sm-thr-{tid}",
            "protocol": "socks",
            "settings": {
                "servers": [{
                    "address": "127.0.0.1",
                    "port": int(shaper_port),
                    "users": [{"user": f"u{tid}", "pass": shaper_secret}],
                }]
            },
        })

    # 3. 编排 5 层零绕过路由规则顺序:
    #    [0] 本地统计 API -> [1] 硬安全黑洞 (SSRF/BT/SMTP/目标IP黑名单)
    #    -> [2] 域名白名单 (超额员工走各自限速桶, 正常员工走直连, 防白名单绕过限速!)
    #    -> [3] 域名黑名单与防全局回国流量 -> [4] 超额员工兜底限速桶 -> [5] 原有常规出站规则
    routing = doc.setdefault("routing", {})
    orig_rules = list(routing.get("rules") or [])
    api_rule = {"type": "field", "ruleTag": "sm-rule-api", "inboundTag": ["sm-api-in"], "outboundTag": "sm-api"}

    default_direct_tag = next(
        (o.get("tag") for o in outbounds if str(o.get("protocol", "")).lower() in ("freedom", "direct") and o.get("tag")),
        "direct",
    )

    insert_pos = 0
    has_bt_block = False
    for idx, r in enumerate(orig_rules):
        if "bittorrent" in (r.get("protocol") or []):
            has_bt_block = True
        if r.get("outboundTag") == bh_tag:
            insert_pos = idx + 1
        else:
            break

    eff = l7_rules if isinstance(l7_rules, dict) else (l7_block or {})
    allow_domains = list(eff.get("allow_domains") or [])
    block_domains = list(eff.get("block_domains") or [])
    hard_block_ips = list(eff.get("hard_block_ips") or [])
    cn_return_ips = list(eff.get("cn_return_ips") or [])

    injected = []
    if eff.get("block_bt", True) and not has_bt_block:
        injected.append({"type": "field", "ruleTag": "sm-rule-bt", "protocol": ["bittorrent"], "outboundTag": bh_tag})
    if eff.get("block_smtp", True):
        injected.append({"type": "field", "ruleTag": "sm-rule-smtp", "port": "25,465,587", "outboundTag": bh_tag})
    if hard_block_ips:
        injected.append({"type": "field", "ruleTag": "sm-rule-block-ip", "ip": hard_block_ips, "outboundTag": bh_tag})

    if throttled_users:
        thr_emails = [u["email"] for u in throttled_users]
        # 阻断超额用户的 UDP 443 (QUIC)，确保其访问白名单或普通站点均走 TCP 接受令牌桶精准限速
        injected.append({
            "type": "field",
            "ruleTag": "sm-rule-thr-quic",
            "user": thr_emails,
            "network": "udp",
            "port": "443",
            "outboundTag": bh_tag,
        })

    if allow_domains:
        for u in throttled_users:
            injected.append({
                "type": "field",
                "ruleTag": f"sm-rule-allow-thr-{u['token_id']}",
                "user": [u["email"]],
                "domain": allow_domains,
                "outboundTag": f"sm-thr-{u['token_id']}",
            })
        injected.append({
            "type": "field",
            "ruleTag": "sm-rule-allow-direct",
            "domain": allow_domains,
            "outboundTag": default_direct_tag,
        })

    if block_domains:
        injected.append({"type": "field", "ruleTag": "sm-rule-block-dom", "domain": block_domains, "outboundTag": bh_tag})
    if cn_return_ips:
        injected.append({"type": "field", "ruleTag": "sm-rule-block-cnip", "ip": cn_return_ips, "outboundTag": bh_tag})

    for u in throttled_users:
        injected.append({
            "type": "field",
            "ruleTag": f"sm-rule-thr-{u['token_id']}",
            "user": [u["email"]],
            "outboundTag": f"sm-thr-{u['token_id']}",
        })

    routing["rules"] = [api_rule] + orig_rules[:insert_pos] + injected + orig_rules[insert_pos:]
    return doc


def extract_corp_nodes(doc: dict, server_addr: str, node_name: str, region: str, pool: str = "corp") -> list:
    """从 Xray 配置提取对外直连节点 (支持 Reality TCP / Reality XHTTP / TLS XHTTP 及 dokodemo 前置)。"""
    nodes = []
    r_idx, r_xh_idx, tls_xh_idx = 0, 0, 0
    FallbackUUID = "00000000-0000-4000-8000-000000000000"
    pool_clean = "corp" if pool != "personal" else "personal"

    all_ibs = doc.get("inbounds", [])
    loopback_by_port = {
        int(x["port"]): x
        for x in all_ibs
        if not is_public_inbound(x) and str(x.get("port") or "").isdigit()
    }

    for pub_ib in all_ibs:
        if not is_public_inbound(pub_ib) or pub_ib.get("tag") == "sm-api-in":
            continue
        pub_port = pub_ib.get("port")
        if not str(pub_port).isdigit():
            continue
        pub_port = int(pub_port)

        ib = pub_ib
        if str(pub_ib.get("protocol") or "").lower() == "dokodemo-door":
            tport = pub_ib.get("settings", {}).get("port")
            if str(tport).isdigit() and int(tport) in loopback_by_port:
                ib = loopback_by_port[int(tport)]
            else:
                continue

        proto = str(ib.get("protocol") or "").lower()
        stream = ib.get("streamSettings") or {}
        sec = str(stream.get("security") or "").lower()
        net_raw = str(stream.get("network") or "tcp").lower()
        net = "xhttp" if net_raw in ("xhttp", "splithttp") else net_raw
        clients = ib.get("settings", {}).get("clients") or []
        first_c = clients[0] if clients else {}
        tag_id = pub_ib.get("tag") or ib.get("tag") or pub_port

        if proto == "vless" and sec == "reality":
            rs = stream.get("realitySettings") or {}
            snames = rs.get("serverNames") or [""]
            sids = rs.get("shortIds") or [""]
            sni = snames[0] if snames else ""
            if net == "xhttp":
                r_xh_idx += 1
                xh = stream.get("xhttpSettings") or {}
                suffix = str(r_xh_idx) if r_xh_idx > 1 else ""
                params = {
                    "uuid": first_c.get("id") or FallbackUUID,
                    "pbk": rs.get("publicKey") or "",
                    "sid": sids[0] if sids else "",
                    "sni": sni,
                    "fp": "chrome",
                    "network": "xhttp",
                    "path": xh.get("path") or "/",
                    "host": xh.get("host") or sni,
                    "mode": xh.get("mode") or "auto",
                }
                if rs.get("mldsa65Verify"):
                    params["pqv"] = rs["mldsa65Verify"]
                nodes.append({
                    "source_key": f"reality-xhttp:{tag_id}",
                    "name": f"{node_name}-Reality-XHTTP{suffix}",
                    "type": "reality",
                    "server": server_addr,
                    "port": pub_port,
                    "region": region,
                    "pool": pool_clean,
                    "multi_user": True,
                    "params": params,
                })
            else:
                r_idx += 1
                suffix = str(r_idx) if r_idx > 1 else ""
                nodes.append({
                    "source_key": f"reality:{tag_id}",
                    "name": f"{node_name}-Reality{suffix}",
                    "type": "reality",
                    "server": server_addr,
                    "port": pub_port,
                    "region": region,
                    "pool": pool_clean,
                    "multi_user": True,
                    "params": {
                        "uuid": first_c.get("id") or FallbackUUID,
                        "flow": first_c.get("flow") or "xtls-rprx-vision",
                        "pbk": rs.get("publicKey") or "",
                        "sid": sids[0] if sids else "",
                        "sni": sni,
                        "fp": "chrome",
                        "network": net,
                    },
                })
        elif proto == "vless" and sec == "tls" and net == "xhttp":
            tls_xh_idx += 1
            tls_s = stream.get("tlsSettings") or {}
            xh = stream.get("xhttpSettings") or {}
            sni = tls_s.get("serverName") or xh.get("host") or server_addr
            suffix = str(tls_xh_idx) if tls_xh_idx > 1 else ""
            nodes.append({
                "source_key": f"vless-xhttp:{tag_id}",
                "name": f"{node_name}-XHTTP-TLS{suffix}",
                "type": "vless",
                "server": sni if "." in sni and not sni.replace(".", "").isdigit() else server_addr,
                "port": pub_port,
                "region": region,
                "pool": pool_clean,
                "multi_user": True,
                "params": {
                    "uuid": first_c.get("id") or FallbackUUID,
                    "tls": True,
                    "sni": sni,
                    "fp": "chrome",
                    "alpn": "h2",
                    "network": "xhttp",
                    "path": xh.get("path") or "/",
                    "host": xh.get("host") or sni,
                    "mode": xh.get("mode") or "auto",
                },
            })
    return nodes


def pick_free_tcp_port(used_ports: set[int]) -> int:
    for _ in range(60):
        cand = 20000 + secrets.randbelow(25000)
        if cand in used_ports:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", cand))
                return cand
            except OSError:
                continue
    raise RuntimeError("未找到空闲 TCP 端口，请使用 --port 显式指定")


def build_xhttp_reality_inbound(doc: dict, port: int = 0, path: str = "", tag: str = "VLESSReality-XHTTP") -> tuple[dict, dict]:
    """克隆当前 Xray 配置中的 Reality 密钥对，幂等生成/更新一个 VLESS + Reality + XHTTP 入站。"""
    new_doc = copy.deepcopy(doc)
    inbounds = new_doc.setdefault("inbounds", [])
    seed_ib = next(
        (ib for ib in inbounds
         if str(ib.get("protocol") or "").lower() == "vless"
         and str(ib.get("streamSettings", {}).get("security") or "").lower() == "reality"),
        None,
    )
    if not seed_ib:
        raise RuntimeError("当前 Xray 配置中未找到现有的 VLESS+Reality 入站可供复用密钥对")

    existing = next((ib for ib in inbounds if ib.get("tag") == tag), None)
    used_ports = {int(ib["port"]) for ib in inbounds if str(ib.get("port") or "").isdigit()}
    final_port = int(port) if port else (int(existing["port"]) if existing else pick_free_tcp_port(used_ports))
    if not (1 <= final_port <= 65535):
        raise ValueError(f"端口超出合法范围: {final_port}")

    rs = copy.deepcopy(seed_ib["streamSettings"]["realitySettings"])
    sni = (rs.get("serverNames") or [""])[0]
    existing_path = (existing or {}).get("streamSettings", {}).get("xhttpSettings", {}).get("path", "")
    final_path = path.strip() if path else (existing_path or f"/{secrets.token_hex(4)}-xhttp")
    if not final_path.startswith("/"):
        final_path = "/" + final_path

    static_clients = [
        c for c in (seed_ib.get("settings", {}).get("clients") or [])
        if not str(c.get("email") or "").endswith("@corp.sub")
    ]
    seed_uuid = static_clients[0]["id"] if static_clients else "00000000-0000-4000-8000-000000000000"

    # 注意: XHTTP 传输严禁配置 fallbacks 与 xtls-rprx-vision flow
    xhttp_ib = {
        "port": final_port,
        "protocol": "vless",
        "tag": tag,
        "settings": {
            "clients": [{"id": seed_uuid}],
            "decryption": "none",
        },
        "streamSettings": {
            "network": "xhttp",
            "security": "reality",
            "realitySettings": rs,
            "xhttpSettings": {
                "path": final_path,
                "host": sni,
                "mode": "auto",
            },
        },
        "sniffing": {
            "enabled": True,
            "destOverride": ["http", "tls", "quic"],
        },
    }
    if existing:
        idx = inbounds.index(existing)
        inbounds[idx] = xhttp_ib
    else:
        insert_at = next((i for i, ib in enumerate(inbounds) if ib.get("tag") == "sm-api-in"), len(inbounds))
        inbounds.insert(insert_at, xhttp_ib)

    return new_doc, {"tag": tag, "port": final_port, "path": final_path, "sni": sni}


# =====================================================================
# 内置异步令牌桶限速器 + 本地鉴权 SOCKS5 转发服务 (127.0.0.1:10086)
# =====================================================================
class AsyncTokenBucket:
    def __init__(self, rate_bps: int):
        self.update_rate(rate_bps)
        self._lock = asyncio.Lock()

    def update_rate(self, rate_bps: int):
        self.rate = max(4096, int(rate_bps))
        self.burst = max(16384, int(self.rate * 0.25))
        self.tokens = float(self.burst)
        self.updated = time.monotonic()

    async def consume(self, nbytes: int):
        if nbytes <= 0:
            return
        async with self._lock:
            remaining = nbytes
            while remaining > 0:
                step = min(remaining, self.burst)
                now = time.monotonic()
                self.tokens = min(float(self.burst), self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens < step:
                    wait_s = (step - self.tokens) / self.rate
                    await asyncio.sleep(wait_s)
                    now2 = time.monotonic()
                    self.tokens = min(float(self.burst), self.tokens + (now2 - self.updated) * self.rate)
                    self.updated = now2
                self.tokens -= step
                remaining -= step


class LocalShaperServer:
    """按员工账号 (u<token_id>) 独立计速的本地回环 SOCKS5 限速网关。"""
    def __init__(self, host: str, port: int, secret: str, default_rate_bps: int = 250000, allow_private: bool = False):
        self.host = host
        self.port = int(port)
        self.secret = secret
        self.default_rate_bps = default_rate_bps
        self.allow_private = allow_private
        self.user_rates = {}   # {"u12": 250000}
        self.buckets_up = {}   # {"u12": AsyncTokenBucket}
        self.buckets_down = {}
        self._server = None

    def set_rates(self, rate_map: dict):
        """热更新限速档位 (无需断开现有连接，下一包立即按新速率流控)。"""
        self.user_rates = dict(rate_map)
        for uid, bps in rate_map.items():
            if uid in self.buckets_up:
                self.buckets_up[uid].update_rate(bps)
            if uid in self.buckets_down:
                self.buckets_down[uid].update_rate(bps)

    def _get_buckets(self, user_key: str):
        bps = self.user_rates.get(user_key, self.default_rate_bps)
        if user_key not in self.buckets_up:
            self.buckets_up[user_key] = AsyncTokenBucket(bps)
            self.buckets_down[user_key] = AsyncTokenBucket(bps)
        return self.buckets_up[user_key], self.buckets_down[user_key]

    async def start(self):
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        return self._server.sockets[0].getsockname()[1]

    async def stop(self):
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _pipe(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, bucket: AsyncTokenBucket):
        try:
            while True:
                chunk = await reader.read(16384)
                if not chunk:
                    break
                await bucket.consume(len(chunk))
                writer.write(chunk)
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError, OSError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        remote_writer = None
        try:
            hdr = await asyncio.wait_for(reader.readexactly(2), timeout=10)
            if hdr[0] != 5:
                return
            methods = await asyncio.wait_for(reader.readexactly(hdr[1]), timeout=10)
            if 2 not in methods:
                writer.write(b"\x05\xff")
                await writer.drain()
                return
            writer.write(b"\x05\x02")
            await writer.drain()

            # RFC 1929 Username/Password 鉴权
            ahdr = await asyncio.wait_for(reader.readexactly(2), timeout=10)
            if ahdr[0] != 1:
                return
            uname = (await asyncio.wait_for(reader.readexactly(ahdr[1]), timeout=10)).decode("utf-8", "replace")
            plen = (await asyncio.wait_for(reader.readexactly(1), timeout=10))[0]
            passwd = (await asyncio.wait_for(reader.readexactly(plen), timeout=10)).decode("utf-8", "replace")
            if not hmac.compare_digest(passwd, self.secret):
                writer.write(b"\x01\x01")
                await writer.drain()
                return
            writer.write(b"\x01\x00")
            await writer.drain()

            # SOCKS5 请求头
            req = await asyncio.wait_for(reader.readexactly(4), timeout=10)
            if req[0] != 5 or req[1] != 1:  # 仅处理 CONNECT (0x01)
                writer.write(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                return
            atyp = req[3]
            if atyp == 1:
                dst_host = socket.inet_ntop(socket.AF_INET, await reader.readexactly(4))
            elif atyp == 3:
                dlen = (await reader.readexactly(1))[0]
                dst_host = (await reader.readexactly(dlen)).decode("utf-8", "replace")
            elif atyp == 4:
                dst_host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
            else:
                return
            dst_port = int.from_bytes(await reader.readexactly(2), "big")

            # 解析目标地址并做内网 SSRF 防护 (对齐 tff-sjc-1 UseIPv4 优先策略)
            loop = asyncio.get_running_loop()
            infos = await asyncio.wait_for(
                loop.getaddrinfo(dst_host, dst_port, type=socket.SOCK_STREAM), timeout=10
            )
            # 优先选 IPv4，无 IPv4 再用 IPv6
            infos.sort(key=lambda x: 0 if x[0] == socket.AF_INET else 1)
            target_ip = infos[0][4][0]
            ip_obj = ipaddress.ip_address(target_ip.split("%")[0])
            if not self.allow_private and (ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_link_local):
                writer.write(b"\x05\x02\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                return

            remote_reader, remote_writer = await asyncio.wait_for(
                asyncio.open_connection(target_ip, dst_port), timeout=12
            )
            writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            await writer.drain()

            b_up, b_down = self._get_buckets(uname)
            await asyncio.gather(
                self._pipe(reader, remote_writer, b_up),
                self._pipe(remote_reader, writer, b_down),
            )
        except Exception:
            pass
        finally:
            for w in (remote_writer, writer):
                if w is not None:
                    try:
                        w.close()
                    except Exception:
                        pass


# =====================================================================
# HTTP 与 Xray 本地运维控制器
# =====================================================================
def http_json(method: str, url: str, token: str, payload=None, timeout: int = 12) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": f"sub-agent/{VERSION}",
        "Accept": "application/json",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def detect_public_ipv4() -> str:
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip", "https://ipinfo.io/ip"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
            with urllib.request.urlopen(req, timeout=5) as r:
                ip = r.read().decode("utf-8").strip()
                ipaddress.IPv4Address(ip)
                return ip
        except Exception:
            continue
    raise RuntimeError("无法自动探测本机公网 IPv4，请在 agent.env 设置 NODE_DOMAIN")


def query_xray_user_stats(xray_bin: str, api_port: int, reset: bool = True) -> dict:
    """调用 xray api statsquery 读取并原子清零各员工上下行字节增量。返回 {token_id: {'up': int, 'down': int}}"""
    cmd = [xray_bin, "api", "statsquery", "-s", f"127.0.0.1:{api_port}"]
    if reset:
        cmd.append("-reset")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        return {}
    raw = (proc.stdout or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    agg = {}
    for row in data.get("stat") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        # 格式: user>>>u12@corp.sub>>>traffic>>>uplink
        m = re.fullmatch(r"user>>>u(\d+)@corp\.sub>>>traffic>>>(uplink|downlink)", name)
        if not m:
            continue
        tid = int(m.group(1))
        direction = "up" if m.group(2) == "uplink" else "down"
        val = int(row.get("value", 0) or 0)
        if val > 0:
            agg.setdefault(tid, {"up": 0, "down": 0})[direction] += val
    return agg


def validate_xray_candidate(xray_bin: str, candidate_doc: dict):
    with tempfile.TemporaryDirectory(prefix="sub-agent-check-") as td:
        cfg_file = Path(td) / "config.json"
        cfg_file.write_text(json.dumps(candidate_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        proc = subprocess.run([xray_bin, "run", "-test", "-config", str(cfg_file)],
                              capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[-1500:]
            raise RuntimeError(f"Xray 候选配置校验未通过: {err}")


def restart_xray_checked(service: str):
    subprocess.run(["systemctl", "restart", service], check=True, timeout=20)
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        out = subprocess.run(["systemctl", "show", service, "-p", "ActiveState", "-p", "MainPID"],
                             capture_output=True, text=True).stdout
        m = re.search(r"^MainPID=(\d+)$", out, re.M)
        if m and int(m.group(1)) > 1 and "ActiveState=active" in out:
            return
        time.sleep(0.25)
    raise RuntimeError(f"{service} 重启后未进入 active 状态，正在自动回滚")



def detect_default_nic(proc_route: Path = Path("/proc/net/route"), proc_dev: Path = Path("/proc/net/dev")) -> str:
    """零子进程读取 /proc/net/route 自动识别默认公网出口网卡 (如 ens18 / eth0)。"""
    if proc_route.is_file():
        for line in proc_route.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 4 and cols[1] == "00000000" and (int(cols[3], 16) & 1) and cols[0] != "lo":
                return cols[0]
    if proc_dev.is_file():
        skip_re = re.compile(r"^(lo|docker|br-|veth|tun|tap|wg|sit|ip6tnl)")
        for line in proc_dev.read_text(encoding="utf-8", errors="replace").splitlines()[2:]:
            if ":" in line:
                name = line.split(":", 1)[0].strip()
                if name and not skip_re.match(name):
                    return name
    return ""


def read_proc_net_dev(iface: str, proc_dev: Path = Path("/proc/net/dev")) -> tuple[int, int] | None:
    if not iface or not proc_dev.is_file():
        return None
    for line in proc_dev.read_text(encoding="utf-8", errors="replace").splitlines()[2:]:
        if ":" not in line:
            continue
        lhs, rhs = line.split(":", 1)
        if lhs.strip() == iface:
            fields = rhs.split()
            if len(fields) >= 9:
                return int(fields[0]), int(fields[8])
    return None


class NicDeltaTracker:
    """维护物理网卡 rx/tx 水位线：首次运行仅建基线返回 0 增量；系统重启计数器归零时自动无缝续接。"""
    def __init__(self, state_file: Path, preferred_iface: str = "",
                 proc_route: Path = Path("/proc/net/route"), proc_dev: Path = Path("/proc/net/dev")):
        self.state_file = state_file
        self.preferred_iface = preferred_iface.strip()
        self.proc_route = proc_route
        self.proc_dev = proc_dev

    def sample_delta(self) -> dict | None:
        iface = self.preferred_iface or detect_default_nic(self.proc_route, self.proc_dev)
        if not iface:
            return None
        pair = read_proc_net_dev(iface, self.proc_dev)
        if pair is None:
            return None
        cur_rx, cur_tx = pair
        prev = None
        if self.state_file.is_file():
            try:
                prev = json.loads(self.state_file.read_text(encoding="utf-8"))
            except Exception:
                prev = None

        atomic_write_preserve(
            self.state_file,
            (json.dumps({"iface": iface, "rx": cur_rx, "tx": cur_tx}) + "\n").encode("utf-8"),
        )
        if not isinstance(prev, dict) or prev.get("iface") != iface:
            return {"iface": iface, "rx": 0, "tx": 0}
        last_rx = int(prev.get("rx", cur_rx))
        last_tx = int(prev.get("tx", cur_tx))
        d_rx = (cur_rx - last_rx) if cur_rx >= last_rx else cur_rx
        d_tx = (cur_tx - last_tx) if cur_tx >= last_tx else cur_tx
        return {"iface": iface, "rx": max(0, d_rx), "tx": max(0, d_tx)}


class AgentController:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state_dir = Path(cfg["STATE_DIR"])
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.secret_file = self.state_dir / "shaper.secret"
        self.orig_backup = self.state_dir / "original-config.json"
        self.pending_stats = {}  # {token_id: {"up": int, "down": int}} 网络闪断暂存队列
        self.nic_tracker = NicDeltaTracker(self.state_dir / "nic_state.json", cfg.get("NIC_INTERFACE", ""))
        self.pending_nic = {"iface": "", "rx": 0, "tx": 0}

    def get_shaper_secret(self) -> str:
        if self.secret_file.is_file():
            s = self.secret_file.read_text(encoding="utf-8").strip()
            if s:
                return s
        s = secrets.token_urlsafe(24)
        atomic_write_preserve(self.secret_file, (s + "\n").encode("utf-8"))
        return s

    def load_live_doc(self) -> tuple[Path, bytes, dict]:
        p = Path(self.cfg["XRAY_CONFIG"])
        if not p.is_file():
            raise FileNotFoundError(f"找不到 Xray 配置文件: {p}")
        raw_bytes = p.read_bytes()
        doc = json.loads(strip_json_comments(raw_bytes.decode("utf-8")))
        return p, raw_bytes, doc

    def ensure_original_backup(self, raw_bytes: bytes, doc: dict):
        has_sm = doc.get("api", {}).get("tag") == "sm-api"
        if not self.orig_backup.exists():
            if has_sm:
                cleaned = (json.dumps(strip_agent_artifacts(doc), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
                atomic_write_preserve(self.orig_backup, cleaned)
            else:
                atomic_write_preserve(self.orig_backup, raw_bytes)

    def push_nodes(self) -> dict:
        _, _, doc = self.load_live_doc()
        server_addr = self.cfg["NODE_DOMAIN"].strip() or detect_public_ipv4()
        pool_val = "corp" if self.cfg.get("NODE_POOL") != "personal" else "personal"
        nodes = extract_corp_nodes(doc, server_addr, self.cfg["NODE_NAME"], self.cfg["NODE_REGION"], pool=pool_val)
        if not nodes:
            raise RuntimeError(f"未在 {self.cfg['XRAY_CONFIG']} 中发现对外公网 REALITY 入站")
        payload = {
            "sync_version": 1,
            "source_id": self.cfg["SOURCE_ID"],
            "mode": "snapshot",
            "pool": pool_val,
            "multi_user": True,
            "nodes": nodes,
        }
        res = http_json("POST", f"{self.cfg['SUB_API']}/api/nodes/push", self.cfg["PUSH_TOKEN"], payload)
        print(f"✓ 已推送 {len(nodes)} 个企业节点至面板 [🏢 企业] 空间 (source_id={self.cfg['SOURCE_ID']})")
        return res

    def _collect_and_merge_stats(self, live_doc: dict):
        if live_doc.get("api", {}).get("tag") == "sm-api":
            delta = query_xray_user_stats(self.cfg["XRAY_BIN"], int(self.cfg["API_PORT"]), reset=True)
            for tid, pair in delta.items():
                cur = self.pending_stats.setdefault(tid, {"up": 0, "down": 0})
                cur["up"] += pair["up"]
                cur["down"] += pair["down"]

    def sync_once(self, shaper: LocalShaperServer | None = None, dry_run: bool = False) -> dict:
        remote = http_json("GET", f"{self.cfg['SUB_API']}/api/agent/config", self.cfg["PUSH_TOKEN"])
        users = remote.get("users") or []
        l7_block = remote.get("l7_block") or {}
        l7_rules_cfg = remote.get("l7_rules")

        cfg_path, raw_bytes, live_doc = self.load_live_doc()
        if not dry_run:
            self.ensure_original_backup(raw_bytes, live_doc)
            self._collect_and_merge_stats(live_doc)
            if str(self.cfg.get("REPORT_NIC", "1")) == "1":
                nd = self.nic_tracker.sample_delta()
                if nd:
                    self.pending_nic["iface"] = nd["iface"]
                    self.pending_nic["rx"] += nd["rx"]
                    self.pending_nic["tx"] += nd["tx"]

            # 先上报流量增量與网卡增量，拿到最新实时超额名单
            stats_list = [{"token_id": tid, "up": v["up"], "down": v["down"]}
                          for tid, v in self.pending_stats.items() if (v["up"] or v["down"])]
            throttled_now = {u["token_id"]: u.get("throttle_rate", "2mbps") for u in users if u.get("throttled")}
            try:
                rep = http_json("POST", f"{self.cfg['SUB_API']}/api/agent/report", self.cfg["PUSH_TOKEN"], {
                    "source_id": self.cfg["SOURCE_ID"],
                    "host": self.cfg.get("NODE_NAME") or socket.gethostname(),
                    "pool": self.cfg.get("NODE_POOL", "corp"),
                    "version": VERSION,
                    "synced_users": len(users),
                    "throttled_users": len(throttled_now),
                    "stats": stats_list,
                    "nic": dict(self.pending_nic) if self.pending_nic["iface"] else None,
                })
                self.pending_stats.clear()
                self.pending_nic["rx"] = 0
                self.pending_nic["tx"] = 0
                server_thr = {int(k): v for k, v in (rep.get("throttled") or {}).items()}
                for u in users:
                    if u["token_id"] in server_thr:
                        u["throttled"] = True
                        u["throttle_rate"] = server_thr[u["token_id"]]
                    else:
                        u["throttled"] = False
            except Exception as e:
                print(f"[warn] 流量上报暂缓，已缓存待下次重试: {e}", file=sys.stderr)

        # 更新内存令牌桶速率表 (实时调速零重启)
        rate_map = {f"u{u['token_id']}": parse_rate_bps(u.get("throttle_rate", "2mbps"))
                    for u in users if u.get("throttled")}
        if shaper is not None:
            shaper.set_rates(rate_map)

        candidate = transform_xray_config(
            live_doc,
            users,
            l7_block,
            l7_rules=l7_rules_cfg,
            api_port=int(self.cfg["API_PORT"]),
            shaper_port=int(self.cfg["SHAPER_PORT"]),
            shaper_secret=self.get_shaper_secret(),
            keep_static_clients=(str(self.cfg["KEEP_STATIC_CLIENTS"]) == "1"),
        )
        try:
            validate_xray_candidate(self.cfg["XRAY_BIN"], candidate)
        except RuntimeError as exc:
            # 若老节点 geosite.dat 过旧缺少某个 geosite:/geoip: 标签，自动剥离 geo 项降级重试，绝不阻塞员工同步与限速
            if isinstance(l7_rules_cfg, dict) and ("geosite:" in str(l7_rules_cfg) or "geoip:" in str(l7_rules_cfg)):
                print(f"[warn] Xray Geo 规则校验异常，自动剥离未知 geosite/geoip 标签后降级应用 (可执行 sub_agent.py update-geo 更新规则库): {exc}", file=sys.stderr)
                fallback_l7 = copy.deepcopy(l7_rules_cfg)
                for k in ("allow_domains", "block_domains", "hard_block_ips", "cn_return_ips"):
                    fallback_l7[k] = [x for x in (fallback_l7.get(k) or []) if not str(x).startswith(("geosite:", "geoip:"))]
                candidate = transform_xray_config(
                    live_doc, users, l7_block, l7_rules=fallback_l7,
                    api_port=int(self.cfg["API_PORT"]), shaper_port=int(self.cfg["SHAPER_PORT"]),
                    shaper_secret=self.get_shaper_secret(), keep_static_clients=(str(self.cfg["KEEP_STATIC_CLIENTS"]) == "1"),
                )
                validate_xray_candidate(self.cfg["XRAY_BIN"], candidate)
            else:
                raise
        changed = canonical_hash(live_doc) != canonical_hash(candidate)

        summary = {
            "users": len(users),
            "throttled": len(rate_map),
            "changed": changed,
            "service": self.cfg["XRAY_SERVICE"],
        }
        if dry_run or not changed:
            return summary

        # 变更前冲刷一次残余流量计数器，再原子替换并带故障自动回滚重启
        self._collect_and_merge_stats(live_doc)
        new_bytes = (json.dumps(candidate, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        atomic_write_preserve(cfg_path, new_bytes)
        try:
            restart_xray_checked(self.cfg["XRAY_SERVICE"])
        except Exception:
            atomic_write_preserve(cfg_path, raw_bytes)
            subprocess.run(["systemctl", "restart", self.cfg["XRAY_SERVICE"]], capture_output=True)
            raise
        return summary

    def add_xhttp_inbound(self, port: int = 0, path: str = "", tag: str = "VLESSReality-XHTTP") -> dict:
        cfg_path, raw_bytes, live_doc = self.load_live_doc()
        self.ensure_original_backup(raw_bytes, live_doc)
        cand_doc, meta = build_xhttp_reality_inbound(live_doc, port=port, path=path, tag=tag)
        validate_xray_candidate(self.cfg["XRAY_BIN"], cand_doc)
        atomic_write_preserve(cfg_path, (json.dumps(cand_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        st = subprocess.run(["systemctl", "is-active", self.cfg["XRAY_SERVICE"]], capture_output=True, text=True).stdout.strip()
        if st == "active":
            restart_xray_checked(self.cfg["XRAY_SERVICE"])
        print(f"✓ 已在 {self.cfg['XRAY_SERVICE']} 启用 VLESS+Reality+XHTTP 入站: 端口={meta['port']}, path={meta['path']}, sni={meta['sni']}")
        print(f"  ⚠ 请确认云厂商安全组与本机防火墙已放行 TCP {meta['port']} 端口")
        if self.cfg["SUB_API"] and "example.com" not in self.cfg["SUB_API"]:
            self.push_nodes()
            self.sync_once(dry_run=False)
        return meta

    def rollback(self):
        if UNIT_PATH.exists():
            subprocess.run(["systemctl", "disable", "--now", SERVICE_NAME], capture_output=True)
            UNIT_PATH.unlink(missing_ok=True)
            subprocess.run(["systemctl", "daemon-reload"], capture_output=True)

        cfg_path, _, live_doc = self.load_live_doc()
        if self.orig_backup.is_file():
            restored_bytes = self.orig_backup.read_bytes()
            restored_doc = json.loads(strip_json_comments(restored_bytes.decode("utf-8")))
        else:
            restored_doc = strip_agent_artifacts(live_doc)
            restored_bytes = (json.dumps(restored_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

        validate_xray_candidate(self.cfg["XRAY_BIN"], restored_doc)
        atomic_write_preserve(cfg_path, restored_bytes)
        restart_xray_checked(self.cfg["XRAY_SERVICE"])
        self.orig_backup.unlink(missing_ok=True)
        print(f"✓ 已卸载 sub-agent 并无损还原 {cfg_path} 及 {self.cfg['XRAY_SERVICE']} 服务")


async def run_daemon(ctrl: AgentController):
    shaper = LocalShaperServer(
        "127.0.0.1",
        int(ctrl.cfg["SHAPER_PORT"]),
        ctrl.get_shaper_secret(),
    )
    await shaper.start()
    print(f"[sub-agent] 本地令牌桶限速网关已监听 127.0.0.1:{ctrl.cfg['SHAPER_PORT']}", flush=True)

    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_ev.set)
        except NotImplementedError:
            pass

    interval = max(15, int(ctrl.cfg.get("SYNC_INTERVAL") or 60))
    try:
        while not stop_ev.is_set():
            try:
                res = await asyncio.to_thread(ctrl.sync_once, shaper, False)
                if res["changed"]:
                    print(f"[sub-agent] 已热同步 Xray 配置: 在职员工={res['users']}, 限速中={res['throttled']}", flush=True)
            except Exception as e:
                print(f"[sub-agent] 同步周期异常: {e}", file=sys.stderr, flush=True)
            try:
                await asyncio.wait_for(stop_ev.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
    finally:
        await shaper.stop()



def update_xray_geo_assets(xray_bin: str, service: str = ""):
    """原子下载更新 Loyalsoldier 增强版 geosite.dat 与 geoip.dat 到 Xray 资源目录。"""
    bin_dir = Path(xray_bin).resolve().parent
    candidates = [Path("/usr/local/share/xray"), bin_dir]
    target_dir = next((d for d in candidates if (d / "geosite.dat").is_file()), candidates[0])
    target_dir.mkdir(parents=True, exist_ok=True)
    base_url = "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download"

    with tempfile.TemporaryDirectory(prefix="sub-agent-geo-") as td:
        td_p = Path(td)
        for fname in ("geosite.dat", "geoip.dat"):
            url = f"{base_url}/{fname}"
            print(f"正在下载 {url} ...")
            req = urllib.request.Request(url, headers={"User-Agent": f"sub-agent/{VERSION}"})
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read()
            if len(raw) < 100_000:
                raise RuntimeError(f"{fname} 下载体积异常 ({len(raw)} bytes)，已中止替换")
            (td_p / fname).write_bytes(raw)
        for fname in ("geosite.dat", "geoip.dat"):
            atomic_write_preserve(target_dir / fname, (td_p / fname).read_bytes())
    print(f"✓ GeoSite / GeoIP 规则库已原子更新至: {target_dir}")
    if service:
        st = subprocess.run(["systemctl", "is-active", service], capture_output=True, text=True).stdout.strip()
        if st == "active":
            restart_xray_checked(service)
            print(f"✓ 已平滑重启 {service} 加载最新规则库")


def install_systemd(env_path: Path):
    script_target = Path("/usr/local/bin/sub_agent.py")
    src = Path(__file__).resolve()
    if src != script_target:
        shutil.copyfile(src, script_target)
        os.chmod(script_target, 0o755)

    unit = f"""[Unit]
Description=Sub-Manager Enterprise Per-User Sync & QoS Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart={sys.executable} {script_target} --env {env_path} daemon
Restart=always
RestartSec=3
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
"""
    UNIT_PATH.write_text(unit, encoding="utf-8")
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", SERVICE_NAME], check=True)
    print(f"✓ 已安装并启动开机自启守护服务: {SERVICE_NAME}")


def run_selftest():
    """在本地回环执行令牌桶多连接限速与配置转换隔离自检。"""
    async def _test():
        shaper = LocalShaperServer("127.0.0.1", 0, "selftest-sec", allow_private=True)
        shaper_port = await shaper.start()
        shaper.set_rates({"u1": parse_rate_bps("1mbps")})  # 125,000 B/s

        async def _echo_srv(r, w):
            try:
                while True:
                    w.write(b"X" * 32768)
                    await w.drain()
            except Exception:
                pass
            finally:
                w.close()

        srv = await asyncio.start_server(_echo_srv, "127.0.0.1", 0)
        srv_port = srv.sockets[0].getsockname()[1]

        async def _pull_worker():
            r, w = await asyncio.open_connection("127.0.0.1", shaper_port)
            w.write(b"\x05\x01\x02")
            await r.readexactly(2)
            w.write(b"\x01\x02u1\x0cselftest-sec")
            await r.readexactly(2)
            w.write(b"\x05\x01\x00\x01\x7f\x00\x00\x01" + srv_port.to_bytes(2, "big"))
            await r.readexactly(10)
            t0 = time.monotonic()
            got = 0
            while time.monotonic() - t0 < 2.2:
                chunk = await r.read(16384)
                if not chunk:
                    break
                if time.monotonic() - t0 >= 0.4:
                    got += len(chunk)
            w.close()
            return got

        try:
            # 同一用户并发开 3 条连接，验证合计总吞吐严格受限于 1 Mbps (~125 KB/s * 1.8s = ~225 KB)
            totals = await asyncio.gather(_pull_worker(), _pull_worker(), _pull_worker())
            mbps = (sum(totals) * 8) / 1.8 / 1_000_000
            print(f"✓ 令牌桶并发自检通过: 同员工 3 并发连接合计速率 = {mbps:.2f} Mbps (目标上限 1.00 Mbps)")
            if not (0.55 <= mbps <= 1.45):
                raise RuntimeError(f"令牌桶速率超出预期区间: {mbps:.2f} Mbps")
        finally:
            srv.close()
            await shaper.stop()

    asyncio.run(_test())


def main():
    p = argparse.ArgumentParser(description="星枢 · Sub-Manager 企业节点 Agent")
    p.add_argument("--env", type=Path, default=DEFAULT_ENV_FILE, help="配置文件路径")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("init", "check", "push-nodes", "sync", "daemon", "install", "status", "rollback", "selftest", "update-geo"):
        sub.add_parser(name)
    px = sub.add_parser("add-xhttp")
    px.add_argument("--port", type=int, default=0, help="指定监听端口 (默认自动挑选空闲端口)")
    px.add_argument("--path", type=str, default="", help="自定义 XHTTP 路径 (默认随机生成)")
    px.add_argument("--tag", type=str, default="VLESSReality-XHTTP", help="入站 Tag")
    args = p.parse_args()

    if args.cmd == "selftest":
        run_selftest()
        return

    if args.cmd == "init":
        args.env.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if args.env.exists():
            print(f"配置文件已存在: {args.env}")
            return
        atomic_write_preserve(args.env, ENV_TEMPLATE.encode("utf-8"))
        print(f"✓ 已生成默认配置模板: {args.env} (请填入 SUB_API 与 PUSH_TOKEN)")
        return

    cfg = load_env_config(args.env)
    ctrl = AgentController(cfg)

    if args.cmd == "status":
        svc_st = subprocess.run(["systemctl", "is-active", SERVICE_NAME], capture_output=True, text=True).stdout.strip()
        xray_st = subprocess.run(["systemctl", "is-active", cfg["XRAY_SERVICE"]], capture_output=True, text=True).stdout.strip()
        _, _, doc = ctrl.load_live_doc()
        corp_cnt = 0
        for ib in doc.get("inbounds", []):
            for c in ib.get("settings", {}).get("clients") or []:
                if str(c.get("email") or "").endswith("@corp.sub"):
                    corp_cnt = max(corp_cnt, 1)
        first_pub = next((ib for ib in doc.get("inbounds", []) if is_public_inbound(ib)), {})
        managed_users = [c for c in (first_pub.get("settings", {}).get("clients") or []) if str(c.get("email") or "").endswith("@corp.sub")]
        thr_outs = [o["tag"] for o in doc.get("outbounds", []) if str(o.get("tag") or "").startswith("sm-thr-")]
        print(f"sub-agent 服务状态 : {svc_st or '未安装'} (版本 v{VERSION})")
        print(f"受管 Xray 实例     : {cfg['XRAY_SERVICE']} ({xray_st}) | 配置 {cfg['XRAY_CONFIG']}")
        print(f"面板来源标识       : {cfg['SOURCE_ID']} -> {cfg['SUB_API']}")
        print(f"当前已同步员工数   : {len(managed_users)} 人 (保留旧静态客户端={cfg['KEEP_STATIC_CLIENTS']})")
        print(f"当前软限速员工数   : {len(thr_outs)} 人 {thr_outs if thr_outs else ''}")
        return

    with Path("/run/sub-agent.lock").open("a") as lk:
        if args.cmd != "daemon":
            fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        if args.cmd == "check":
            res = ctrl.sync_once(dry_run=True)
            print(f"✓ 预检全部通过！受管服务={res['service']}, 面板在职员工={res['users']} 人, 当前超额限速={res['throttled']} 人, 需更新配置={'是' if res['changed'] else '否'}")
        elif args.cmd == "push-nodes":
            ctrl.push_nodes()
        elif args.cmd == "sync":
            res = ctrl.sync_once(dry_run=False)
            print(f"✓ 同步完成: 在职员工={res['users']} 人, 限速={res['throttled']} 人, 重载Xray={'是' if res['changed'] else '否(配置未变)'}")
        elif args.cmd == "install":
            run_selftest()
            res = ctrl.sync_once(dry_run=True)
            print(f"✓ Xray 候选配置预检通过 (员工={res['users']} 人)")
            ctrl.push_nodes()
            ctrl.sync_once(dry_run=False)
            install_systemd(args.env)
        elif args.cmd == "rollback":
            ctrl.rollback()
        elif args.cmd == "update-geo":
            update_xray_geo_assets(cfg["XRAY_BIN"], cfg["XRAY_SERVICE"])
        elif args.cmd == "add-xhttp":
            ctrl.add_xhttp_inbound(port=args.port, path=args.path, tag=args.tag)
        elif args.cmd == "daemon":
            asyncio.run(run_daemon(ctrl))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"[sub-agent 错误] {exc}")
