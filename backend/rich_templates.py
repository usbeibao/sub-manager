"""
v3.8 全客户端无 MitM 丰富分流模板、智能自动选择 (url-test) 与策略组编排模块。
"""
import re

ICON_ORZ = "https://testingcf.jsdelivr.net/gh/Orz-3/mini@master/Color"
ICON_QURE = "https://testingcf.jsdelivr.net/gh/Koolson/Qure@master/IconSet/Color"
ICON_COUNTRY = "https://testingcf.jsdelivr.net/gh/erdongchanyo/icon@main/Policy-Country"
ICON_XHS = "https://testingcf.jsdelivr.net/gh/ddgksf2013/Icon@master/qx/xiaohongshu.png"
RULE_CDN = "https://testingcf.jsdelivr.net/gh/blackmatrix7/ios_rule_script@master/rule"

CERT_SECRET_RE = re.compile(
    r"(?im)(ca-p12\s*=|ca-passphrase\s*=|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)

QUANX_REQUIRED_SECTIONS = (
    "[general]", "[dns]", "[policy]", "[server_remote]",
    "[filter_remote]", "[rewrite_remote]", "[server_local]",
    "[filter_local]", "[rewrite_local]", "[task_local]",
    "[http_backend]", "[mitm]",
)

REGION_GROUP_MAP = {
    "美国": "us", "🇺🇸 美国": "us", "美国节点": "us", "美国时延优选": "us",
    "香港": "hk", "🇭🇰 香港": "hk", "香港节点": "hk", "香港时延优选": "hk",
    "日本": "jp", "🇯🇵 日本": "jp", "日本节点": "jp", "日本时延优选": "jp",
    "新加坡": "sg", "🇸🇬 新加坡": "sg", "新加坡节点": "sg", "新国节点": "sg", "新国时延优选": "sg",
    "台湾": "tw", "🇹🇼 台湾": "tw", "台湾节点": "tw", "台湾时延优选": "tw",
    "韩国": "kr", "🇰🇷 韩国": "kr", "韩国节点": "kr", "韩国时延优选": "kr",
    "澳洲": "au", "澳大利亚": "au", "🇦🇺 澳洲": "au", "澳洲节点": "au", "澳洲时延优选": "au",
    "新西兰": "nz", "🇳🇿 新西兰": "nz", "新西兰节点": "nz",
    "英国": "uk", "🇬🇧 英国": "uk", "英国节点": "uk",
    "德国": "de", "🇩🇪 德国": "de", "德国节点": "de",
    "意大利": "it", "🇮🇹 意大利": "it", "意大利节点": "it",
    "其他": "other", "🌐 其他": "other", "其他节点": "other",
}

CODE_TO_GROUP_NAME = {
    "us": "🇺🇸 美国", "hk": "🇭🇰 香港", "jp": "🇯🇵 日本", "sg": "🇸🇬 新加坡",
    "tw": "🇹🇼 台湾", "kr": "🇰🇷 韩国", "au": "🇦🇺 澳洲", "nz": "🇳🇿 新西兰",
    "uk": "🇬🇧 英国", "de": "🇩🇪 德国", "it": "🇮🇹 意大利", "other": "🌐 其他",
}

PLAIN_CODE_TO_GROUP_NAME = {
    "us": "美国", "hk": "香港", "jp": "日本", "sg": "新加坡",
    "tw": "台湾", "kr": "韩国", "au": "澳洲", "nz": "新西兰",
    "uk": "英国", "de": "德国", "it": "意大利", "other": "其他",
}

AUTO_NODE_GROUPS = {"自动选择", "🚀 自动选择"}

ALL_NODE_GROUPS = {
    "手动选择", "手动选节点",
    "🌐 手动选节点", "🌐 手动选择",
    "全球手动", "全球节点",
}

US_FILTER_REGEX = r"(?i)(🇺🇸|美国|\bUS\b|America|United\s?States)"


def strip_mitm_sections(text: str) -> str:
    """强制剥离 INI ([Mitm]) 或 YAML (mitm:) 段及开关残留行；无 MitM 时原样保留。"""
    if not text:
        return text
    out = []
    in_ini_mitm = False
    in_yaml_mitm = False
    removed = False
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"(?i)^\[mitm\](\s*[#;].*)?$", s):
            in_ini_mitm = True
            removed = True
            continue
        if in_ini_mitm:
            if s.startswith("[") and "]" in s:
                in_ini_mitm = False
            else:
                removed = True
                continue
        if re.match(r"(?i)^mitm\s*:\s*(#.*)?$", line):
            in_yaml_mitm = True
            removed = True
            continue
        if in_yaml_mitm:
            if re.match(r"^[A-Za-z0-9_-]+\s*:", line):
                in_yaml_mitm = False
            else:
                removed = True
                continue
        if re.match(r"(?i)^\s*(ca-p12|ca-passphrase|mitm-on-wifi-access|enable-mitm)\s*=", line):
            removed = True
            continue
        out.append(line)
    if not removed:
        return text
    res = "\n".join(out).rstrip()
    return (res + "\n") if text.endswith("\n") else res


def ensure_clash_top_groups(yaml_text: str, is_corp: bool = False, has_us: bool = True) -> str:
    """
    确保 Clash / Stash 模板顶部策略组严格按：
      1. 🚀 节点选择 (首项默认指向 🚀 自动选择，次项 🌐 手动选节点)
      2. 🚀 自动选择 (url-test: 企业池有美区节点时智能锁美区优选，无美区或个人池测全节点)
      3. 🌐 手动选节点 (select)
    排列并保持原 YAML 缩进风格。
    """
    if not yaml_text or "proxy-groups:" not in yaml_text:
        return yaml_text
    lines = yaml_text.splitlines()
    pg_idx = next((i for i, ln in enumerate(lines) if re.match(r"^proxy-groups\s*:", ln)), -1)
    if pg_idx < 0:
        return yaml_text
    end_idx = len(lines)
    for i in range(pg_idx + 1, len(lines)):
        if re.match(r"^[A-Za-z0-9_-]+\s*:", lines[i]):
            end_idx = i
            break

    body = lines[pg_idx + 1:end_idx]
    starts = [i for i, ln in enumerate(body) if re.match(r"^\s*-\s+name\s*:", ln)]
    if len(starts) < 2:
        return yaml_text

    preamble = body[:starts[0]]
    blocks = []
    for idx, st in enumerate(starts):
        ed = starts[idx + 1] if idx + 1 < len(starts) else len(body)
        blocks.append(list(body[st:ed]))

    is_corp_tpl = bool(is_corp or any("小红书" in blk[0] for blk in blocks))

    def _gname(blk):
        m = re.match(r"^\s*-\s+name\s*:\s*['\"]?(.+?)['\"]?\s*$", blk[0])
        return m.group(1).strip() if m else ""

    main_pos = next((i for i, b in enumerate(blocks) if "节点选择" in _gname(b)), 0)
    if main_pos > 0:
        blocks.insert(0, blocks.pop(main_pos))

    m_dash = re.match(r"^(\s*)-\s+name\s*:", blocks[0][0])
    dash_ind = m_dash.group(1) if m_dash else ""
    m_key = next((re.match(r"^(\s+)[A-Za-z0-9_-]+\s*:", ln) for ln in blocks[0][1:] if re.match(r"^\s+[A-Za-z0-9_-]+\s*:", ln)), None)
    key_ind = m_key.group(1) if m_key else (dash_ind + "  ")

    auto_pos = next((i for i, b in enumerate(blocks) if "自动选" in _gname(b)), -1)
    filter_escaped = US_FILTER_REGEX.replace("\\", "\\\\")
    if auto_pos < 0:
        auto_name = "🚀 自动选择"
        auto_blk = [
            f"{dash_ind}- name: {auto_name}",
            f"{key_ind}type: url-test",
            f"{key_ind}url: http://www.gstatic.com/generate_204",
            f"{key_ind}interval: 300",
            f"{key_ind}tolerance: 50",
            f"{key_ind}include-all: true",
        ]
        if is_corp_tpl and has_us:
            auto_blk.append(f'{key_ind}filter: "{filter_escaped}"')
        auto_blk.append("")
        blocks.insert(1, auto_blk)
    else:
        auto_blk = blocks.pop(auto_pos)
        auto_name = _gname(auto_blk) or "🚀 自动选择"
        auto_blk = [ln for ln in auto_blk if not re.match(r"^\s*filter\s*:", ln)]
        if is_corp_tpl and has_us:
            ins_at = len(auto_blk)
            while ins_at > 1 and auto_blk[ins_at - 1].strip() == "":
                ins_at -= 1
            auto_blk.insert(ins_at, f'{key_ind}filter: "{filter_escaped}"')
        if auto_blk and auto_blk[-1].strip() != "":
            auto_blk.append("")
        blocks.insert(1, auto_blk)

    man_pos = next((i for i, b in enumerate(blocks) if "手动选" in _gname(b)), -1)
    manual_name = ""
    if man_pos >= 0:
        man_blk = blocks.pop(man_pos)
        manual_name = _gname(man_blk)
        if man_blk and man_blk[-1].strip() != "":
            man_blk.append("")
        blocks.insert(2, man_blk)

    # 更新第 1 组 (🚀 节点选择) 候选列表：首项 🚀 自动选择，次项 🌐 手动选节点
    first_blk = blocks[0]
    p_key_idx = next((i for i, ln in enumerate(first_blk) if re.match(r"^\s*proxies\s*:", ln)), -1)
    if p_key_idx >= 0:
        first_item_m = next(
            (re.match(r"^(\s*-\s+)", first_blk[i]) for i in range(p_key_idx + 1, len(first_blk)) if re.match(r"^\s*-\s+", first_blk[i])),
            None,
        )
        item_pfx = first_item_m.group(1) if first_item_m else f"{dash_ind}- "
        cleaned_first = first_blk[:p_key_idx + 1]
        tail_lines = []
        for ln in first_blk[p_key_idx + 1:]:
            m_it = re.match(r"^\s*-\s+['\"]?(.+?)['\"]?\s*$", ln)
            if m_it and m_it.group(1).strip() in {auto_name, manual_name}:
                continue
            tail_lines.append(ln)
        inject = [f"{item_pfx}{auto_name}"]
        if manual_name:
            inject.append(f"{item_pfx}{manual_name}")
        blocks[0] = cleaned_first + inject + tail_lines

    rebuilt = lines[:pg_idx + 1] + preamble + [ln for blk in blocks for ln in blk] + lines[end_idx:]
    res = "\n".join(rebuilt).rstrip()
    return (res + "\n") if yaml_text.endswith("\n") else res


def reorder_clash_manual_group(yaml_text: str) -> str:
    return ensure_clash_top_groups(yaml_text)


def build_loon_template(is_corp: bool) -> str:
    """Loon 专属模板：纯文字组名 + 28 个独立高清图标，#1 节点选择(默认自动选择) #2 自动选择 #3 手动选择。"""
    if is_corp:
        main_order = "自动选择, 手动选择, 美国, 香港, 澳洲, 新加坡, 日本, 英国, 新西兰, 意大利, 德国, 韩国, 台湾, 其他"
        ai_order = "美国, 日本, 新加坡, 英国, 澳洲, 新西兰, 意大利, 德国, 韩国, 台湾, 手动选择"
        fourth_group = f"小红书运营 = select, 美国, 英国, 新西兰, 意大利, img-url={ICON_XHS}\n"
        xhs_local = (
            "DOMAIN-SUFFIX,xiaohongshu.com,小红书运营\n"
            "DOMAIN-SUFFIX,xhscdn.com,小红书运营\n"
            "DOMAIN-SUFFIX,xhslink.com,小红书运营\n"
            "DOMAIN-SUFFIX,rednote.com,小红书运营\n"
            "DOMAIN-KEYWORD,xiaohongshu,小红书运营\n"
        )
        xhs_remote = f"{RULE_CDN}/Loon/XiaoHongShu/XiaoHongShu.list, policy=小红书运营, tag=小红书运营, enabled=true\n"
    else:
        main_order = "自动选择, 手动选择, 香港, 日本, 新加坡, 台湾, 韩国, 美国, 澳洲, 新西兰, 英国, 德国, 意大利, 其他, DIRECT"
        ai_order = "日本, 美国, 新加坡, 英国, 韩国, 台湾, 澳洲, 新西兰, 德国, 意大利, 节点选择"
        fourth_group = ""
        xhs_local = ""
        xhs_remote = ""

    return f"""[General]
ip-mode = v4-only
dns-server = 223.5.5.5, 119.29.29.29
doh-server = https://dns.alidns.com/dns-query, https://doh.pub/dns-query
sni-sniffing = true
disable-stun = true
dns-reject-mode = LoopbackIP
domain-reject-mode = DNS
udp-fallback-mode = REJECT
allow-wifi-access = false
interface-mode = auto
test-timeout = 2
disconnect-on-policy-change = false
switch-node-after-failure-times = 3
internet-test-url = http://connectivitycheck.platform.hicloud.com/generate_204
proxy-test-url = http://www.gstatic.com/generate_204
geoip-url = https://testingcf.jsdelivr.net/gh/Masaiki/GeoIP2-CN@release/Country.mmdb
ipasn-url = https://testingcf.jsdelivr.net/gh/P3TERX/GeoLite.mmdb@download/GeoLite2-ASN.mmdb
skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, localhost, *.local, e.crashlynatics.com
bypass-tun = 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/4, 255.255.255.255/32

[Proxy]
{{{{NODES}}}}

[Proxy Group]
节点选择 = select, {main_order}, img-url={ICON_QURE}/Proxy.png
自动选择 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_QURE}/Auto.png
手动选择 = select, DIRECT, img-url={ICON_QURE}/Static.png
{fourth_group}AI 平台 = select, {ai_order}, img-url={ICON_ORZ}/OpenAI.png
TikTok = select, {ai_order}, img-url={ICON_QURE}/TikTok.png
电报消息 = select, 节点选择, 新加坡, 香港, 日本, 美国, img-url={ICON_QURE}/Telegram.png
油管视频 = select, 节点选择, 美国, 香港, 日本, 新加坡, 澳洲, img-url={ICON_QURE}/YouTube.png
奈飞与流媒体 = select, 节点选择, 美国, 香港, 新加坡, 日本, 台湾, 澳洲, img-url={ICON_QURE}/Netflix.png
海外社媒 = select, 节点选择, 美国, 香港, 日本, 新加坡, 澳洲, img-url={ICON_QURE}/Twitter.png
谷歌服务 = select, 节点选择, 美国, 香港, 日本, 新加坡, 澳洲, img-url={ICON_ORZ}/Google.png
PayPal = select, 美国, 节点选择, img-url={ICON_QURE}/PayPal.png
微软服务 = select, DIRECT, 节点选择, 美国, 香港, img-url={ICON_QURE}/Microsoft.png
苹果服务 = select, DIRECT, 节点选择, 美国, 香港, img-url={ICON_QURE}/Apple.png
应用净化 = select, REJECT, DIRECT, img-url={ICON_QURE}/Advertising.png
漏网之鱼 = select, 节点选择, DIRECT, img-url={ICON_QURE}/Final.png
美国 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/US.png
香港 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/HK.png
日本 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/JP.png
新加坡 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/SG.png
台湾 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/TW.png
韩国 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/KR.png
澳洲 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_QURE}/Australia.png
新西兰 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_COUNTRY}/NZ.png
英国 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_ORZ}/UK.png
德国 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_QURE}/DE.png
意大利 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_COUNTRY}/IT.png
其他 = url-test, DIRECT, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, img-url={ICON_QURE}/Area.png

[Rule]
{xhs_local}IP-CIDR,192.168.0.0/16,DIRECT,no-resolve
IP-CIDR,10.0.0.0/8,DIRECT,no-resolve
IP-CIDR,172.16.0.0/12,DIRECT,no-resolve
IP-CIDR,127.0.0.0/8,DIRECT,no-resolve
GEOIP,CN,DIRECT
FINAL,漏网之鱼

[Remote Rule]
{RULE_CDN}/Loon/Advertising/Advertising_Domain.list, policy=应用净化, tag=广告域名拦截, enabled=true
{xhs_remote}{RULE_CDN}/Loon/OpenAI/OpenAI.list, policy=AI 平台, tag=OpenAI, enabled=true
{RULE_CDN}/Loon/Claude/Claude.list, policy=AI 平台, tag=Claude, enabled=true
{RULE_CDN}/Loon/Gemini/Gemini.list, policy=AI 平台, tag=Gemini, enabled=true
{RULE_CDN}/Loon/Copilot/Copilot.list, policy=AI 平台, tag=Copilot, enabled=true
{RULE_CDN}/Loon/TikTok/TikTok.list, policy=TikTok, tag=TikTok, enabled=true
{RULE_CDN}/Loon/Telegram/Telegram.list, policy=电报消息, tag=Telegram, enabled=true
{RULE_CDN}/Loon/YouTube/YouTube.list, policy=油管视频, tag=YouTube, enabled=true
{RULE_CDN}/Loon/Netflix/Netflix.list, policy=奈飞与流媒体, tag=Netflix, enabled=true
{RULE_CDN}/Loon/Disney/Disney.list, policy=奈飞与流媒体, tag=Disney+, enabled=true
{RULE_CDN}/Loon/Spotify/Spotify.list, policy=奈飞与流媒体, tag=Spotify, enabled=true
{RULE_CDN}/Loon/Twitter/Twitter.list, policy=海外社媒, tag=Twitter_X, enabled=true
{RULE_CDN}/Loon/Facebook/Facebook.list, policy=海外社媒, tag=Facebook, enabled=true
{RULE_CDN}/Loon/Instagram/Instagram.list, policy=海外社媒, tag=Instagram, enabled=true
{RULE_CDN}/Loon/Reddit/Reddit.list, policy=海外社媒, tag=Reddit, enabled=true
{RULE_CDN}/Loon/Whatsapp/Whatsapp.list, policy=海外社媒, tag=WhatsApp, enabled=true
{RULE_CDN}/Loon/GitHub/GitHub.list, policy=谷歌服务, tag=GitHub, enabled=true
{RULE_CDN}/Loon/Google/Google.list, policy=谷歌服务, tag=Google服务, enabled=true
{RULE_CDN}/Loon/PayPal/PayPal.list, policy=PayPal, tag=PayPal, enabled=true
{RULE_CDN}/Loon/OneDrive/OneDrive.list, policy=微软服务, tag=OneDrive, enabled=true
{RULE_CDN}/Loon/Microsoft/Microsoft.list, policy=微软服务, tag=Microsoft微软, enabled=true
{RULE_CDN}/Loon/Apple/Apple.list, policy=苹果服务, tag=Apple苹果, enabled=true
{RULE_CDN}/Loon/BiliBili/BiliBili.list, policy=DIRECT, tag=哔哩哔哩直连, enabled=true
{RULE_CDN}/Loon/Weibo/Weibo.list, policy=DIRECT, tag=微博直连, enabled=true
{RULE_CDN}/Loon/Lan/Lan.list, policy=DIRECT, tag=局域网直连, enabled=true
{RULE_CDN}/Loon/ChinaMax/ChinaMax.list, policy=DIRECT, tag=中国大陆直连, enabled=true
"""


def build_quanx_template(is_corp: bool) -> str:
    """Quantumult X 完整 12 模块配置模板：28 个独立高清图标，#1 节点选择(默认自动选择) #2 自动选择 #3 手动选择。"""
    if is_corp:
        main_order = "自动选择, 手动选择, 美国, 香港, 澳洲, 新加坡, 日本, 英国, 新西兰, 意大利, 德国, 韩国, 台湾, 其他"
        ai_order = "美国, 日本, 新加坡, 英国, 澳洲, 新西兰, 意大利, 德国, 韩国, 台湾, 手动选择"
        fourth_pol = f"static=小红书运营, 美国, 英国, 新西兰, 意大利, img-url={ICON_XHS}\n"
        xhs_rem = f"{RULE_CDN}/QuantumultX/XiaoHongShu/XiaoHongShu.list, tag=小红书运营, force-policy=小红书运营, update-interval=86400, opt-parser=false, enabled=true\n"
        xhs_loc = (
            "host-suffix, xiaohongshu.com, 小红书运营\n"
            "host-suffix, xhscdn.com, 小红书运营\n"
            "host-suffix, xhslink.com, 小红书运营\n"
            "host-suffix, rednote.com, 小红书运营\n"
            "host-keyword, xiaohongshu, 小红书运营\n"
        )
    else:
        main_order = "自动选择, 手动选择, 香港, 日本, 新加坡, 台湾, 韩国, 美国, 澳洲, 新西兰, 英国, 德国, 意大利, 其他, direct"
        ai_order = "日本, 美国, 新加坡, 英国, 韩国, 台湾, 澳洲, 新西兰, 德国, 意大利, 节点选择"
        fourth_pol = ""
        xhs_rem = ""
        xhs_loc = ""

    return f"""[general]
server_check_url=http://www.gstatic.com/generate_204
dns_exclusion_list=*.cmpassport.com, *.jegotrip.com.cn, *.icitymobile.mobi, *.pingan.com.cn, *.cmbchina.com, *.local, localhost
excluded_routes=192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, 224.0.0.0/4, 255.255.255.255/32

[dns]
no-ipv6
server=223.5.5.5
server=119.29.29.29

[policy]
static=节点选择, {main_order}, img-url={ICON_QURE}/Proxy.png
url-latency-benchmark=自动选择, direct, check-interval=300, tolerance=50, img-url={ICON_QURE}/Auto.png
static=手动选择, direct, img-url={ICON_QURE}/Static.png
{fourth_pol}static=AI 平台, {ai_order}, img-url={ICON_ORZ}/OpenAI.png
static=TikTok, {ai_order}, img-url={ICON_QURE}/TikTok.png
static=电报消息, 节点选择, 新加坡, 香港, 日本, 美国, img-url={ICON_QURE}/Telegram.png
static=油管视频, 节点选择, 美国, 香港, 日本, 新加坡, 澳洲, img-url={ICON_QURE}/YouTube.png
static=奈飞与流媒体, 节点选择, 美国, 香港, 新加坡, 日本, 台湾, 澳洲, img-url={ICON_QURE}/Netflix.png
static=海外社媒, 节点选择, 美国, 香港, 日本, 新加坡, 澳洲, img-url={ICON_QURE}/Twitter.png
static=谷歌服务, 节点选择, 美国, 香港, 日本, 新加坡, 澳洲, img-url={ICON_ORZ}/Google.png
static=PayPal, 美国, 节点选择, img-url={ICON_QURE}/PayPal.png
static=微软服务, direct, 节点选择, 美国, 香港, img-url={ICON_QURE}/Microsoft.png
static=苹果服务, direct, 节点选择, 美国, 香港, img-url={ICON_QURE}/Apple.png
static=应用净化, reject, direct, img-url={ICON_QURE}/Advertising.png
static=漏网之鱼, 节点选择, direct, img-url={ICON_QURE}/Final.png
url-latency-benchmark=美国, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/US.png
url-latency-benchmark=香港, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/HK.png
url-latency-benchmark=日本, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/JP.png
url-latency-benchmark=新加坡, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/SG.png
url-latency-benchmark=台湾, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/TW.png
url-latency-benchmark=韩国, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/KR.png
url-latency-benchmark=澳洲, direct, check-interval=300, tolerance=50, img-url={ICON_QURE}/Australia.png
url-latency-benchmark=新西兰, direct, check-interval=300, tolerance=50, img-url={ICON_COUNTRY}/NZ.png
url-latency-benchmark=英国, direct, check-interval=300, tolerance=50, img-url={ICON_ORZ}/UK.png
url-latency-benchmark=德国, direct, check-interval=300, tolerance=50, img-url={ICON_QURE}/DE.png
url-latency-benchmark=意大利, direct, check-interval=300, tolerance=50, img-url={ICON_COUNTRY}/IT.png
url-latency-benchmark=其他, direct, check-interval=300, tolerance=50, img-url={ICON_QURE}/Area.png

[server_remote]

[filter_remote]
{RULE_CDN}/QuantumultX/Advertising/Advertising_Domain.list, tag=广告域名拦截, force-policy=应用净化, update-interval=86400, opt-parser=false, enabled=true
{xhs_rem}{RULE_CDN}/QuantumultX/OpenAI/OpenAI.list, tag=OpenAI, force-policy=AI 平台, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Claude/Claude.list, tag=Claude, force-policy=AI 平台, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Gemini/Gemini.list, tag=Gemini, force-policy=AI 平台, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Copilot/Copilot.list, tag=Copilot, force-policy=AI 平台, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/TikTok/TikTok.list, tag=TikTok, force-policy=TikTok, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Telegram/Telegram.list, tag=Telegram, force-policy=电报消息, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/YouTube/YouTube.list, tag=YouTube, force-policy=油管视频, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Netflix/Netflix.list, tag=Netflix, force-policy=奈飞与流媒体, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Disney/Disney.list, tag=Disney+, force-policy=奈飞与流媒体, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Spotify/Spotify.list, tag=Spotify, force-policy=奈飞与流媒体, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Twitter/Twitter.list, tag=Twitter_X, force-policy=海外社媒, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Facebook/Facebook.list, tag=Facebook, force-policy=海外社媒, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Instagram/Instagram.list, tag=Instagram, force-policy=海外社媒, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Reddit/Reddit.list, tag=Reddit, force-policy=海外社媒, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Whatsapp/Whatsapp.list, tag=WhatsApp, force-policy=海外社媒, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/GitHub/GitHub.list, tag=GitHub, force-policy=谷歌服务, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Google/Google.list, tag=Google服务, force-policy=谷歌服务, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/PayPal/PayPal.list, tag=PayPal, force-policy=PayPal, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/OneDrive/OneDrive.list, tag=OneDrive, force-policy=微软服务, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Microsoft/Microsoft.list, tag=Microsoft微软, force-policy=微软服务, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Apple/Apple.list, tag=Apple苹果, force-policy=苹果服务, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/BiliBili/BiliBili.list, tag=哔哩哔哩直连, force-policy=direct, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Weibo/Weibo.list, tag=微博直连, force-policy=direct, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/Lan/Lan.list, tag=局域网直连, force-policy=direct, update-interval=86400, opt-parser=false, enabled=true
{RULE_CDN}/QuantumultX/ChinaMax/ChinaMax.list, tag=中国大陆直连, force-policy=direct, update-interval=86400, opt-parser=false, enabled=true

[rewrite_remote]

[server_local]
{{{{NODES}}}}

[filter_local]
{xhs_loc}ip-cidr, 192.168.0.0/16, direct
ip-cidr, 10.0.0.0/8, direct
ip-cidr, 172.16.0.0/12, direct
geoip, cn, direct
final, 漏网之鱼

[rewrite_local]

[task_local]

[http_backend]
"""


def build_shadowrocket_rules_block(is_corp: bool) -> str:
    xhs_r = (
        f"RULE-SET,{RULE_CDN}/Shadowrocket/XiaoHongShu/XiaoHongShu.list,📕 小红书运营\n"
        "DOMAIN-SUFFIX,xiaohongshu.com,📕 小红书运营\n"
        "DOMAIN-SUFFIX,xhscdn.com,📕 小红书运营\n"
        "DOMAIN-SUFFIX,xhslink.com,📕 小红书运营\n"
        "DOMAIN-SUFFIX,rednote.com,📕 小红书运营\n"
    ) if is_corp else ""
    return f"""RULE-SET,{RULE_CDN}/Shadowrocket/Advertising/Advertising_Domain.list,🍃 应用净化
{xhs_r}RULE-SET,{RULE_CDN}/Shadowrocket/OpenAI/OpenAI.list,💬 Ai平台
RULE-SET,{RULE_CDN}/Shadowrocket/Claude/Claude.list,💬 Ai平台
RULE-SET,{RULE_CDN}/Shadowrocket/Gemini/Gemini.list,💬 Ai平台
RULE-SET,{RULE_CDN}/Shadowrocket/TikTok/TikTok.list,🎵 TikTok
RULE-SET,{RULE_CDN}/Shadowrocket/Telegram/Telegram.list,📲 电报消息
RULE-SET,{RULE_CDN}/Shadowrocket/YouTube/YouTube.list,📹 油管视频
RULE-SET,{RULE_CDN}/Shadowrocket/Netflix/Netflix.list,🎥 奈飞与流媒体
RULE-SET,{RULE_CDN}/Shadowrocket/Disney/Disney.list,🎥 奈飞与流媒体
RULE-SET,{RULE_CDN}/Shadowrocket/Spotify/Spotify.list,🎥 奈飞与流媒体
RULE-SET,{RULE_CDN}/Shadowrocket/Twitter/Twitter.list,📱 海外社媒
RULE-SET,{RULE_CDN}/Shadowrocket/Facebook/Facebook.list,📱 海外社媒
RULE-SET,{RULE_CDN}/Shadowrocket/Instagram/Instagram.list,📱 海外社媒
RULE-SET,{RULE_CDN}/Shadowrocket/Reddit/Reddit.list,📱 海外社媒
RULE-SET,{RULE_CDN}/Shadowrocket/Whatsapp/Whatsapp.list,📱 海外社媒
RULE-SET,{RULE_CDN}/Shadowrocket/GitHub/GitHub.list,🔍 谷歌服务
RULE-SET,{RULE_CDN}/Shadowrocket/Google/Google.list,🔍 谷歌服务
RULE-SET,{RULE_CDN}/Shadowrocket/PayPal/PayPal.list,💰 PayPal
RULE-SET,{RULE_CDN}/Shadowrocket/OneDrive/OneDrive.list,Ⓜ️ 微软服务
RULE-SET,{RULE_CDN}/Shadowrocket/Microsoft/Microsoft.list,Ⓜ️ 微软服务
RULE-SET,{RULE_CDN}/Shadowrocket/Apple/Apple.list,🍎 苹果服务
RULE-SET,{RULE_CDN}/Shadowrocket/BiliBili/BiliBili.list,DIRECT
RULE-SET,{RULE_CDN}/Shadowrocket/Weibo/Weibo.list,DIRECT
RULE-SET,{RULE_CDN}/Shadowrocket/Lan/Lan.list,DIRECT
RULE-SET,{RULE_CDN}/Shadowrocket/ChinaMax/ChinaMax.list,DIRECT
IP-CIDR,192.168.0.0/16,DIRECT,no-resolve
IP-CIDR,10.0.0.0/8,DIRECT,no-resolve
IP-CIDR,172.16.0.0/12,DIRECT,no-resolve
GEOIP,CN,DIRECT
FINAL,🐟 漏网之鱼"""


def build_shadowrocket_template(is_corp: bool) -> str:
    if is_corp:
        main_order = "🚀 自动选择, 🌐 手动选节点, 🇺🇸 美国, 🇭🇰 香港, 🇦🇺 澳洲, 🇸🇬 新加坡, 🇯🇵 日本, 🇬🇧 英国, 🇳🇿 新西兰, 🇮🇹 意大利, 🇩🇪 德国, 🇰🇷 韩国, 🇹🇼 台湾, 🌐 其他"
        ai_order = "🇺🇸 美国, 🇯🇵 日本, 🇸🇬 新加坡, 🇬🇧 英国, 🇦🇺 澳洲, 🇳🇿 新西兰, 🇮🇹 意大利, 🇩🇪 德国, 🇰🇷 韩国, 🇹🇼 台湾, 🌐 手动选节点"
        auto_regex = "(?i)(美国|US|America)"
        fourth_grp = "📕 小红书运营 = select, 🇺🇸 美国, 🇬🇧 英国, 🇳🇿 新西兰, 🇮🇹 意大利\n"
    else:
        main_order = "🚀 自动选择, 🌐 手动选节点, 🇭🇰 香港, 🇯🇵 日本, 🇸🇬 新加坡, 🇹🇼 台湾, 🇰🇷 韩国, 🇺🇸 美国, 🇦🇺 澳洲, 🇳🇿 新西兰, 🇬🇧 英国, 🇩🇪 德国, 🇮🇹 意大利, 🌐 其他, DIRECT"
        ai_order = "🇯🇵 日本, 🇺🇸 美国, 🇸🇬 新加坡, 🇬🇧 英国, 🇰🇷 韩国, 🇹🇼 台湾, 🇦🇺 澳洲, 🇳🇿 新西兰, 🇩🇪 德国, 🇮🇹 意大利, 🚀 节点选择"
        auto_regex = "^(?!.*(无可用节点|过期)).*$"
        fourth_grp = ""

    rules = build_shadowrocket_rules_block(is_corp)
    return f"""[General]
bypass-system = true
skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, localhost, *.local, captive.apple.com
tun-excluded-routes = 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/4, 255.255.255.255/32
dns-server = 223.5.5.5, 119.29.29.29
fallback-dns-server = https://dns.alidns.com/dns-query, https://doh.pub/dns-query
ipv6 = false
prefer-ipv6 = false
dns-direct-system = false
icmp-auto-reply = true
always-reject-url-rewrite = false
private-ip-answer = true
dns-direct-fallback-proxy = true

[Proxy Group]
🚀 节点选择 = select, {main_order}
🚀 自动选择 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter={auto_regex}
🌐 手动选节点 = select, policy-regex-filter=^(?!.*(无可用节点|过期)).*$
{fourth_grp}💬 Ai平台 = select, {ai_order}
🎵 TikTok = select, {ai_order}
📲 电报消息 = select, 🚀 节点选择, 🇸🇬 新加坡, 🇭🇰 香港, 🇯🇵 日本, 🇺🇸 美国
📹 油管视频 = select, 🚀 节点选择, 🇺🇸 美国, 🇭🇰 香港, 🇯🇵 日本, 🇸🇬 新加坡, 🇦🇺 澳洲
🎥 奈飞与流媒体 = select, 🚀 节点选择, 🇺🇸 美国, 🇭🇰 香港, 🇸🇬 新加坡, 🇯🇵 日本, 🇹🇼 台湾, 🇦🇺 澳洲
📱 海外社媒 = select, 🚀 节点选择, 🇺🇸 美国, 🇭🇰 香港, 🇯🇵 日本, 🇸🇬 新加坡, 🇦🇺 澳洲
🔍 谷歌服务 = select, 🚀 节点选择, 🇺🇸 美国, 🇭🇰 香港, 🇯🇵 日本, 🇸🇬 新加坡, 🇦🇺 澳洲
💰 PayPal = select, 🇺🇸 美国, 🚀 节点选择
Ⓜ️ 微软服务 = select, DIRECT, 🚀 节点选择, 🇺🇸 美国, 🇭🇰 香港
🍎 苹果服务 = select, DIRECT, 🚀 节点选择, 🇺🇸 美国, 🇭🇰 香港
🍃 应用净化 = select, REJECT, DIRECT
🐟 漏网之鱼 = select, 🚀 节点选择, DIRECT
🇺🇸 美国 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(美国|US|America)
🇭🇰 香港 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(香港|HK|Hong)
🇯🇵 日本 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(日本|JP|Japan)
🇸🇬 新加坡 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(新加坡|狮城|SG|Singapore)
🇹🇼 台湾 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(台湾|TW|Taiwan)
🇰🇷 韩国 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(韩国|KR|Korea)
🇦🇺 澳洲 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(澳大利亚|澳洲|AU|Australia)
🇳🇿 新西兰 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(新西兰|NZ|Zealand)
🇬🇧 英国 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(英国|UK|Kingdom|Britain)
🇩🇪 德国 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(德国|DE|Germany)
🇮🇹 意大利 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(意大利|IT|Italy)
🌐 其他 = url-test, url=http://www.gstatic.com/generate_204, interval=300, tolerance=50, policy-regex-filter=(?i)(其他|Other)

[Rule]
{rules}
"""
