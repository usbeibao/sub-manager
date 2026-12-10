"""
企业级 L7 域名 / GeoSite / 目标 IP 黑白名单编译器与输入校验器。
吸收 mack-a/v2ray-agent 黑白名单与防回国流量思路，修正其 regexp 性能缺陷并内置小红书防误杀豁免。
"""
import ipaddress
import re

# 显式域名预设 (不强依赖新版 geosite.dat，老版 Xray 1.8 亦可 100% 稳定加载)
PRESET_GAMES_DOMAINS = [
    "domain:steamcommunity.com", "domain:steampowered.com", "domain:steamserver.net",
    "domain:steamcontent.com", "domain:valve.net", "domain:battle.net", "domain:blizzard.com",
    "domain:epicgames.com", "domain:unrealengine.com", "domain:origin.com", "domain:ea.com",
    "domain:riotgames.com", "domain:leagueoflegends.com", "domain:playstation.com",
    "domain:playstation.net", "domain:xboxlive.com", "domain:nintendo.net",
]

PRESET_SPEEDTEST_DOMAINS = [
    "domain:speedtest.net", "domain:speedtest.cn", "domain:ooklaserver.net",
    "domain:fast.com", "domain:speed.cloudflare.com", "domain:librespeed.org",
    "domain:testmy.net", "domain:nperf.com",
]

PRESET_OS_UPDATE_DOMAINS = [
    "domain:appldnld.apple.com", "domain:mesu.apple.com", "domain:swcdn.apple.com",
    "domain:updates-http.cdn-apple.com", "domain:windowsupdate.microsoft.com",
    "domain:update.microsoft.com", "domain:download.windowsupdate.com",
    "domain:dl.delivery.mp.microsoft.com",
]

# 开启「防全局模式大陆回国流量」时自动置顶豁免的业务与探测域名 (确保小红书美区运营绝不被 geosite:cn 误杀)
CN_RETURN_AUTO_EXEMPT = [
    "domain:xiaohongshu.com", "domain:xhscdn.com", "domain:xhslink.com",
    "domain:gstatic.com", "domain:googleapis.com", "domain:googleapis.cn",
]

_DOMAIN_TOKEN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
_GEOSITE_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9_@-]{0,62}$")


def parse_raw_list(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        chunks = [str(x) for x in raw]
    else:
        chunks = re.split(r"[\r\n,;]+", str(raw))
    out, seen = [], set()
    for item in chunks:
        s = item.split("#", 1)[0].strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def normalize_domain_entry(entry: str) -> str:
    s = entry.strip()
    low = s.lower()
    for prefix in ("geosite:", "domain:", "full:", "keyword:"):
        if low.startswith(prefix):
            body = low[len(prefix):].strip()
            if not body or " " in body:
                raise ValueError(f"无效的域名规则: {entry}")
            return prefix + body
    if low.startswith("regexp:"):
        pattern = s[7:].strip()
        if not pattern:
            raise ValueError(f"正则表达式不能为空: {entry}")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"无效的域名正则 {entry}: {exc}") from exc
        return "regexp:" + pattern

    # 剥离常见通配前缀 *.example.com 或 .example.com -> Xray 原生高效前缀树 domain:example.com
    candidate = low
    if candidate.startswith("*."):
        candidate = candidate[2:]
    elif candidate.startswith("."):
        candidate = candidate[1:]

    if _DOMAIN_TOKEN_RE.fullmatch(candidate):
        return f"domain:{candidate}"
    # 兼容 mack-a 简写习惯: 纯字母数字分类名 (如 speedtest / category-porn) 自动识别为 geosite:标签
    if _GEOSITE_TAG_RE.fullmatch(candidate) and "." not in candidate:
        return f"geosite:{candidate}"
    raise ValueError(f"无效的域名或 GeoSite 格式: {entry} (示例: example.com 或 geosite:category-porn)")


def normalize_ip_entry(entry: str) -> str:
    s = entry.strip()
    low = s.lower()
    if low.startswith("geoip:"):
        tag = low[6:].strip()
        if not _GEOSITE_TAG_RE.fullmatch(tag):
            raise ValueError(f"无效的 GeoIP 标签: {entry}")
        return f"geoip:{tag}"
    try:
        net = ipaddress.ip_network(s, strict=False)
        return str(net)
    except ValueError as exc:
        raise ValueError(f"无效的 IP 或 CIDR 网段: {entry}") from exc


def validate_and_clean_lists(block_domains_raw, block_ips_raw, allow_domains_raw) -> tuple[list[str], list[str], list[str]]:
    b_dom = [normalize_domain_entry(x) for x in parse_raw_list(block_domains_raw)[:300]]
    b_ip = [normalize_ip_entry(x) for x in parse_raw_list(block_ips_raw)[:300]]
    a_dom = [normalize_domain_entry(x) for x in parse_raw_list(allow_domains_raw)[:200]]
    return b_dom, b_ip, a_dom


def _dedup(seq: list[str]) -> list[str]:
    out, seen = [], set()
    for x in seq:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def compile_l7_policy(policy: dict) -> dict:
    """将企业策略编译为 sub_agent 可直接注入 Xray / sing-box 的标准化规则集。"""
    allow_domains = list(policy.get("custom_allow_domains") or [])
    block_domains = []
    hard_block_ips = list(policy.get("custom_block_ips") or [])
    cn_return_ips = []

    if policy.get("block_games", True):
        block_domains.extend(PRESET_GAMES_DOMAINS)
    if policy.get("block_speedtest", True):
        block_domains.extend(PRESET_SPEEDTEST_DOMAINS)
    if policy.get("block_os_updates", False):
        block_domains.extend(PRESET_OS_UPDATE_DOMAINS)
    if policy.get("block_porn", False):
        block_domains.append("geosite:category-porn")

    block_domains.extend(policy.get("custom_block_domains") or [])

    if policy.get("block_cn_return", False):
        allow_domains = CN_RETURN_AUTO_EXEMPT + allow_domains
        block_domains.append("geosite:cn")
        cn_return_ips.append("geoip:cn")

    # 若某个具体域名已被显式放入白名单，从黑名单同项中移除避免同级冲突
    allow_clean = _dedup(allow_domains)
    allow_set = set(allow_clean)
    block_clean = [d for d in _dedup(block_domains) if d not in allow_set]

    return {
        "block_bt": bool(policy.get("block_bt", True)),
        "block_smtp": bool(policy.get("block_smtp", True)),
        "block_games": bool(policy.get("block_games", True)),
        "block_speedtest": bool(policy.get("block_speedtest", True)),
        "block_os_updates": bool(policy.get("block_os_updates", False)),
        "block_porn": bool(policy.get("block_porn", False)),
        "block_cn_return": bool(policy.get("block_cn_return", False)),
        "allow_domains": allow_clean,
        "block_domains": block_clean,
        "hard_block_ips": _dedup(hard_block_ips),
        "cn_return_ips": _dedup(cn_return_ips),
    }
