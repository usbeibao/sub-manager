"""Cinema Glass v3.5 onboarding guide page — per-client protocol QR & direct node URI QR."""
import html
import json


def is_browser_guide_request(req):
    if req.args.get("target") or req.args.get("raw") == "1":
        return False
    if req.args.get("guide") == "1":
        return True
    accept = (req.headers.get("Accept") or "").lower()
    if "text/html" not in accept:
        return False
    ua = (req.headers.get("User-Agent") or "").lower()
    client_kws = (
        "clash", "mihomo", "flclash", "meta", "loon", "quantumult", "shadowrocket",
        "v2ray", "stash", "surge", "sing-box", "singbox", "sfi/", "sfa/", "sfm/",
        "hiddify", "nekobox", "nekoray", "surfboard", "subconverter", "sub-store", "curl/", "wget/", "python-",
    )
    if any(k in ua for k in client_kws):
        return False
    return "mozilla/" in ua


def render_guide_html(base_url, tok, status, counts, corp_policy=None, direct_nodes=None):
    label = tok.get("label") or "专属订阅"
    safe_label = html.escape(label)
    token_str = tok["token"]
    is_corp = (tok.get("pool") == "corp")
    sub_root = f"{base_url.rstrip('/')}/sub/{token_str}"

    if status == "expired":
        exp_text = html.escape(tok.get("expire_at") or "已到期")
        contact_tip = "请联系企业 IT 管理员续期后再更新订阅。" if is_corp else "请联系分享人续期后再更新客户端配置。"
        return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{safe_label} - 订阅已到期</title>
<style>
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;background:#090d16;color:#eef2ff;display:flex;min-height:100vh;align-items:center;justify-content:center;padding:20px}}
.card{{max-width:420px;width:100%;background:#141b2d;border:1px solid rgba(148,163,184,.18);border-radius:18px;padding:30px 24px;text-align:center}}
.badge{{display:inline-block;background:rgba(239,68,68,.14);color:#ef4444;padding:4px 14px;border-radius:999px;font-size:12.5px;font-weight:600;margin-bottom:14px}}
h1{{font-size:19px;margin:0 0 8px}} p{{color:#8b9bb4;font-size:14px;line-height:1.6;margin:0}}
</style></head><body><div class="card">
<div class="badge">订阅已到期</div><h1>{safe_label}</h1><p>该订阅已于 {exp_text} 到期。<br>{contact_tip}</p>
</div></body></html>"""

    policy = corp_policy or {}
    payload = {
        "isCorp": is_corp,
        "label": label,
        "dept": tok.get("dept") or "",
        "subRoot": sub_root,
        "expireAt": tok.get("expire_at") or "",
        "daysLeft": tok.get("daysLeft") if "daysLeft" in tok else tok.get("days_left"),
        "counts": counts,
        "quotaGb": float(tok.get("effective_quota_gb") or 0) if is_corp else 0,
        "usedBytes": int(tok.get("today_total_bytes") or 0) if is_corp else 0,
        "throttled": bool(tok.get("throttled")) if is_corp else False,
        "throttleRate": (tok.get("effective_throttle_rate") or "") if is_corp else "",
        "notice": (policy.get("onboarding_notice") or "") if is_corp else "",
        "downloads": (policy.get("downloads") or {}),
        "iosNote": (policy.get("ios_appstore_note") or ""),
        "iosGuideUrl": (policy.get("ios_guide_url") or ""),
        "brandTitle": (policy.get("brand_title") or (f"{policy.get('tenant_name')} · 办公网络接入指南" if is_corp and policy.get("tenant_name") and policy.get("tenant_name") != "默认企业" else "")),
        "brandSubtitle": (policy.get("brand_subtitle") or ""),
        "directNodes": direct_nodes or {"general": [], "sr": []},
        "urls": {
            "clash": f"{sub_root}/clash.yaml",
            "clashClassic": f"{sub_root}/clash-classic.yaml",
            "singbox": f"{sub_root}/singbox.json",
            "stash": f"{sub_root}/stash.yaml",
            "loon": f"{sub_root}/loon.lcf",
            "loonNodes": f"{sub_root}/loon-nodes.txt",
            "quanx": f"{sub_root}/quanx.conf",
            "quanxNodes": f"{sub_root}/quanx-nodes.txt",
            "srNodes": f"{sub_root}/nodes.txt",
            "srConf": f"{sub_root}/shadowrocket.conf",
            "nekobox": f"{sub_root}?target=nekobox",
            "v2ray": f"{sub_root}?target=v2ray",
        },
    }
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    page_suffix = ((corp_policy or {}).get("brand_title") or (f"{(corp_policy or {}).get('tenant_name')} · 办公网络接入指南" if (corp_policy or {}).get("tenant_name") and (corp_policy or {}).get("tenant_name") != "默认企业" else "企业办公网络接入指南")) if is_corp else "一键接入指南"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{safe_label} · {page_suffix}</title>
<script id="sm-early-theme">
(function(){{
  try {{
    var t = localStorage.getItem('sm_guide_theme') || 'system';
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
  }} catch (e) {{}}
}})();
</script>
<link id="gd-favicon" rel="icon" type="image/svg+xml" href="/sub/favicon.svg?v=3.8.1">
<script src="/vendor/qrcode.js?v=1.0" defer></script>
<style>
:root{{
  --bg:#090d16;--card:rgba(20,27,45,.82);--solid:#141b2d;--border:rgba(148,163,184,.16);
  --fg:#eef2ff;--muted:#8b9bb4;--accent:#10b981;--blue:#0ea5e9;--warn:#f59e0b;
  --grad:linear-gradient(180deg,#0d9f6e 0%,#057a55 100%);
  --aurora:radial-gradient(65% 45% at 50% -8%,rgba(16,185,129,.18),transparent 100%);
}}
:root[data-theme="light"]{{
  --bg:#f4f7fb;--card:#ffffff;--solid:#ffffff;--border:#e2e8f0;--aurora:none;
  --fg:#0f172a;--muted:#64748b;--accent:#059669;--blue:#2563eb;--warn:#d97706;
}}
@media(prefers-color-scheme:light){{
  :root:not([data-theme="dark"]):not([data-theme="light"]){{
    --bg:#f4f7fb;--card:#ffffff;--solid:#ffffff;--border:#e2e8f0;--aurora:none;
    --fg:#0f172a;--muted:#64748b;--accent:#059669;--blue:#2563eb;--warn:#d97706;
  }}
}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background-color:var(--bg);background-image:var(--aurora);background-repeat:no-repeat;color:var(--fg);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;font-size:14px;line-height:1.55;padding:16px 14px calc(36px + env(safe-area-inset-bottom));min-height:100vh}}
.wrap{{max-width:660px;margin:0 auto}}
.wx-tip{{background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.45);color:var(--fg);padding:11px 14px;border-radius:12px;margin-bottom:12px;font-size:13px;display:none}}
.notice-bar{{background:rgba(14,165,233,.11);border:1px solid rgba(14,165,233,.32);color:var(--fg);padding:11px 14px;border-radius:12px;margin-bottom:14px;font-size:12.5px;display:none}}
.hero{{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:18px;margin-bottom:14px;box-shadow:0 6px 24px rgba(0,0,0,.08)}}
.hero-top{{display:flex;justify-content:space-between;align-items:center;gap:10px}}
.brand{{display:flex;align-items:center;gap:10px;min-width:0;flex:1}}
.title{{font-size:17px;font-weight:700;display:flex;align-items:center;gap:8px;flex-wrap:wrap}}
.pill{{font-size:11.5px;padding:3px 10px;border-radius:999px;background:rgba(16,185,129,.14);color:var(--accent);font-weight:600}}
.pill.corp{{background:rgba(37,99,235,.12);color:var(--blue)}}
.pill.warn{{background:rgba(245,158,11,.16);color:var(--warn)}}
.theme-btn{{height:32px;padding:0 10px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--fg);font-size:12px;font-weight:600;cursor:pointer}}
.meta{{margin-top:12px;padding-top:10px;border-top:1px solid var(--border);color:var(--muted);font-size:12.5px;display:flex;gap:14px;flex-wrap:wrap}}
.quota-bar{{margin-top:10px;background:rgba(148,163,184,.16);height:7px;border-radius:999px;overflow:hidden;display:none}}
.quota-fill{{height:100%;background:var(--grad);border-radius:999px}}
.tabs{{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;padding:5px;background:var(--card);border:1px solid var(--border);border-radius:13px;margin-bottom:14px}}
.tab{{padding:9px 4px;text-align:center;border-radius:9px;cursor:pointer;font-weight:600;font-size:12.5px;color:var(--muted);white-space:nowrap}}
.tab.active{{background:var(--grad);color:#fff}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:15px;padding:16px;margin-bottom:12px;box-shadow:0 2px 10px rgba(0,0,0,.04)}}
.card.dl-card{{border-color:rgba(16,185,129,.38)}}
.card-hd{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;flex-wrap:wrap}}
.card-title{{font-size:15px;font-weight:700}}
.tag{{font-size:11px;padding:2px 9px;border-radius:999px;background:rgba(37,99,235,.12);color:var(--blue);font-weight:600;white-space:nowrap}}
.tag.ok{{background:rgba(16,185,129,.14);color:var(--accent)}}
.tag.warn{{background:rgba(245,158,11,.15);color:var(--warn)}}
.desc{{color:var(--muted);font-size:12.5px;margin-bottom:11px}}
.desc b{{color:var(--fg)}}
.dl-item{{padding:10px 12px;border:1px solid var(--border);border-radius:11px;background:var(--bg);margin-bottom:8px}}
.node-row{{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 11px;border:1px solid var(--border);border-radius:10px;margin-bottom:7px;background:var(--bg);flex-wrap:wrap}}
.btns{{display:flex;gap:8px;flex-wrap:wrap}}
.btn{{display:inline-flex;align-items:center;justify-content:center;height:36px;padding:0 13px;border-radius:9px;border:1px solid var(--border);background:var(--solid);color:var(--fg);font-size:12.5px;font-weight:600;cursor:pointer;text-decoration:none}}
.btn.sm{{height:30px;padding:0 10px;font-size:12px}}
.btn.pri{{background:var(--grad);border-color:transparent;color:#fff}}
.btn.blue{{background:linear-gradient(180deg,#3b82f6,#2563eb);border-color:transparent;color:#fff}}
.step-box{{border-top:1px dashed var(--border);padding-top:11px;margin-top:11px}}
.warn-box{{margin-top:10px;padding:9px 11px;border-radius:9px;background:rgba(245,158,11,.11);border:1px solid rgba(245,158,11,.35);font-size:12px;color:var(--fg)}}
.note{{font-size:12px;color:var(--muted);margin-top:16px;text-align:center}}
.toast{{position:fixed;bottom:calc(24px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);background:#0f172a;color:#fff;font-weight:600;padding:9px 20px;border-radius:999px;font-size:13px;display:none;z-index:99;white-space:nowrap}}
.modal-bg{{position:fixed;inset:0;background:rgba(3,7,18,.68);backdrop-filter:blur(5px);display:none;align-items:center;justify-content:center;z-index:90;padding:16px}}
.modal{{background:var(--solid);border:1px solid var(--border);border-radius:18px;padding:22px;text-align:center;max-width:340px;width:100%}}
@media(max-width:640px){{
  .tabs{{grid-template-columns:repeat(2,1fr)}}
  .modal-bg{{align-items:flex-end;padding:0}}
  .modal{{max-width:100%;border-radius:20px 20px 0 0;padding-bottom:calc(24px + env(safe-area-inset-bottom))}}
}}
</style>
</head>
<body>
<div class="wrap">
  <div id="wxTip" class="wx-tip">↗ 检测到微信/企微/钉钉内置浏览器：请点右上角 <b>···</b> 选<b>在默认浏览器中打开</b>，即可下载客户端并直接唤起导入。</div>
  <div class="hero">
    <div class="hero-top">
      <div class="brand">
        <svg width="36" height="36" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" style="flex-shrink:0;border-radius:10px;box-shadow:0 4px 12px rgba(16,185,129,.24)"><defs><linearGradient id="gdbg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#10b981"/><stop offset="55%" stop-color="#0d9488"/><stop offset="100%" stop-color="#0284c7"/></linearGradient></defs><rect width="64" height="64" rx="16" fill="url(#gdbg)"/><rect x="1.25" y="1.25" width="61.5" height="61.5" rx="14.8" fill="none" stroke="rgba(255,255,255,.28)" stroke-width="1.5"/><path d="M16 32L43 16v32L16 32z" fill="rgba(255,255,255,.16)" stroke="#fff" stroke-width="5" stroke-linejoin="round"/><circle cx="16" cy="32" r="6" fill="#fff"/><circle cx="43" cy="16" r="5.2" fill="#fff"/><circle cx="43" cy="48" r="5.2" fill="#fff"/><path d="M51 9.5l1.7 3.8 3.8 1.7-3.8 1.7-1.7 3.8-1.7-3.8-3.8-1.7 3.8-1.7z" fill="#fff"/></svg>
        <div>
          <div id="brandHdr" style="font-size:11.5px;font-weight:600;color:var(--muted);margin-bottom:2px;display:none"></div><div class="title"><span id="subTitle"></span><span id="deptPill" class="pill corp" style="display:none"></span></div>
          <span class="pill" id="statusPill">订阅有效 · 导入即用</span>
        </div>
      </div>
      <button class="theme-btn" id="themeBtn" onclick="cycleGuideTheme()">自动</button>
    </div>
    <div class="meta" id="metaInfo"></div>
    <div class="quota-bar" id="quotaBar"><div class="quota-fill" id="quotaFill" style="width:0%"></div></div>
  </div>

  <div id="corpNotice" class="notice-bar"></div>

  <div class="tabs">
    <div class="tab" data-os="windows" onclick="setTab('windows')">Windows</div>
    <div class="tab" data-os="macos" onclick="setTab('macos')">Mac 电脑</div>
    <div class="tab" data-os="ios" onclick="setTab('ios')">iPhone / iPad</div>
    <div class="tab" data-os="android" onclick="setTab('android')">安卓 Android</div>
  </div>

  <!-- Windows 面板 -->
  <div id="panel-windows" class="os-panel" style="display:none">
    <div id="dl-windows"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Clash Verge Rev / Mihomo Party</span><span class="tag ok">推荐 · 自带办公与小红书分流</span></div>
      <div class="desc">点击一键唤起导入；若浏览器拦截弹窗，点「复制 Clash 订阅链接」打开软件左侧<b>「订阅 → 新建」</b>粘贴即可：</div>
      <div class="btns">
        <a class="btn pri" id="clashWinBtn" href="#">一键导入 Clash Verge</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 订阅链接</button>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">v2rayN (Windows)</span><span class="tag warn">纯节点订阅</span></div>
      <div class="desc">复制链接 → 打开 v2rayN 顶部<b>「订阅分组 → 订阅分组设置 → 添加」</b>粘贴地址，再点「更新全部订阅(不通过代理)」：</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('v2ray')">复制 v2rayN 订阅链接</button>
      </div>
      <div class="warn-box" id="v2rayWinWarn" style="display:none">
        ⚠️ <b>小红书运营必看</b>：v2rayN 不带自动分流策略组！电脑端访问小红书强烈建议改用上方 <b>Clash Verge</b>；若继续用 v2rayN 请务必在「路由设置 → 强制代理域名」填入 <code>geosite:xiaohongshu</code> 并选美国节点。
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Hiddify (Windows)</span><span class="tag">JSON 远程配置</span></div>
      <div class="btns">
        <a class="btn pri" id="sbWinBtn" href="#">一键导入 sing-box</a>
        <button class="btn" onclick="copyUrl('singbox')">复制 JSON 链接</button>
      </div>
    </div>
  </div>

  <!-- macOS 面板 -->
  <div id="panel-macos" class="os-panel" style="display:none">
    <div id="dl-macos"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Shadowrocket (Mac 版小火箭)</span><span class="tag ok">Apple 芯片 Mac · App Store 获取</span></div>
      <div class="desc">Mac 版小火箭需通过 <b>Mac App Store</b>（外区 Apple ID）安装；装好后依次点按 ① 与 ② 即可自动导入：</div>
      <div class="btns">
        <a class="btn pri" id="srMacStep1" href="#">① 一键导入节点</a>
        <button class="btn" onclick="openSchemeQr('sr','小火箭节点订阅','请用 Shadowrocket 内置扫一扫')">小火箭扫码</button>
        <button class="btn" onclick="copyUrl('srNodes')">复制节点链接</button>
      </div>
      <div class="step-box">
        <div class="btns">
          <a class="btn blue" id="srMacStep2" href="#">② 一键导入办公分流规则</a>
          <button class="btn" onclick="copyUrl('srConf')">复制规则(.conf)链接</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Clash Verge Rev (macOS 桌面端)</span><span class="tag">Intel & Apple 芯片通用</span></div>
      <div class="desc">一步导入自动包含主美国、次港澳及小红书专组：</div>
      <div class="btns">
        <a class="btn pri" id="clashMacBtn" href="#">一键导入 Clash Verge</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 订阅链接</button>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Stash / sing-box (macOS)</span><span class="tag">备选客户端</span></div>
      <div class="btns">
        <a class="btn" id="stashMacBtn" href="#">导入 Stash</a>
        <a class="btn" id="sbMacBtn" href="#">导入 sing-box</a>
      </div>
    </div>
  </div>

  <!-- iOS 面板 -->
  <div id="panel-ios" class="os-panel" style="display:none">
    <div id="dl-ios"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Shadowrocket (小火箭)</span><span class="tag ok">推荐 · 按顺序点两步</span></div>
      <div class="desc">本机直接点<b>① 一键导入节点</b>；另一台手机打开小火箭左上角<b>「扫一扫」</b>点「小火箭扫码」（手动粘贴请点首页右上角 + → 类型选 <b>Subscribe</b>）：</div>
      <div class="btns">
        <a class="btn pri" id="srStep1" href="#">① 一键导入节点</a>
        <button class="btn" onclick="openSchemeQr('sr','Shadowrocket 节点订阅','请用小火箭左上角内置「扫一扫」')">小火箭扫码</button>
        <button class="btn" onclick="copyUrl('srNodes')">复制节点链接</button>
      </div>
      <div class="step-box">
        <div class="desc" style="margin-bottom:8px">第 ② 步导入分流规则后，在小火箭底部<b>「配置」</b>页点击刚下载的远程文件选<b>使用配置</b>：</div>
        <div class="btns">
          <a class="btn blue" id="srStep2" href="#">② 一键导入分流规则</a>
          <button class="btn" onclick="copyUrl('srConf')">复制规则(.conf)链接</button>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">Loon</span><span class="tag ok">支持一键唤起与内置扫码</span></div>
      <div class="desc">本机直接点「一键导入 Loon」；跨设备打开 Loon 仪表盘右上角<b>「扫一扫」</b>点「Loon 扫码」（手动粘贴请去底部<b>配置 → 从 URL 下载配置</b>）：</div>
      <div class="btns">
        <a class="btn pri" id="loonBtn" href="#">一键导入 Loon</a>
        <button class="btn" onclick="openSchemeQr('loon','Loon 完整配置导入','请用 Loon 内置「扫一扫」扫描')">Loon 扫码</button>
        <button class="btn" onclick="copyUrl('loon')">复制完整配置链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">Quantumult X (圈X)</span><span class="tag ok">支持一键导节点与完整配置</span></div>
      <div class="desc">方式 A（导入整套分流+节点）：复制完整配置链接 → 圈X 右下角风车 → <b>「配置文件 → 下载」</b>粘贴保存。<br>方式 B（仅追加节点订阅）：点「一键导入圈X节点」或用圈X内置扫一扫点「圈X扫码」：</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('quanx')">复制完整配置链接</button>
        <a class="btn blue" id="qxBtn" href="#">一键导入圈X节点</a>
        <button class="btn" onclick="openSchemeQr('quanx','Quantumult X 节点订阅','请用圈X风车页内置「扫一扫」扫描')">圈X 扫码</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">Stash / sing-box (iOS)</span><span class="tag">含完整分流规则</span></div>
      <div class="btns">
        <a class="btn pri" id="stashBtn" href="#">一键导入 Stash</a>
        <a class="btn blue" id="sbIosBtn" href="#">一键导入 sing-box</a>
        <button class="btn" onclick="openSchemeQr('singbox','sing-box 远程配置','请用 sing-box 内置扫码')">sing-box 扫码</button>
      </div>
    </div>
  </div>

  <!-- Android 面板 -->
  <div id="panel-android" class="os-panel" style="display:none">
    <div id="dl-android"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">FlClash / Clash Meta for Android</span><span class="tag ok">推荐 · 自带办公与小红书分流</span></div>
      <div class="desc">自带国内外精准分流与小红书美区锁定，支持一键导入或 Clash 内置扫码：</div>
      <div class="btns">
        <a class="btn pri" id="clashAndBtn" href="#">一键导入 Clash</a>
        <button class="btn" onclick="openSchemeQr('clash','Clash 订阅导入','请用 Clash / FlClash 内置扫码')">Clash 扫码</button>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">NekoBox for Android</span><span class="tag ok">全协议节点订阅 / 单节点直扫</span></div>
      <div class="desc"><b>订阅导入</b>：复制下方链接 → NekoBox 左上角菜单 → <b>「分组 → 右上角新建分组 → 类型选订阅」</b>粘贴保存。<br><b>扫码秒连</b>：打开 NekoBox 右上角「+ → 扫描二维码」，直接扫页面最下方<b>「单节点直连二维码」</b>即可 100% 识别！</div>
      <div class="btns">
        <a class="btn pri" id="nekoClashBtn" href="#">一键导入 NekoBox</a>
        <button class="btn" onclick="openSchemeQr('nekobox','NekoBox 订阅导入','请用 NekoBox 右上角 + 号扫描二维码')">NekoBox 扫码</button>
        <button class="btn" onclick="copyUrl('nekobox')">复制订阅链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">v2rayNG</span><span class="tag warn">纯节点订阅</span></div>
      <div class="desc">点一键导入，或复制链接 → v2rayNG 左上角菜单 → <b>「订阅分组设置 → +」</b>粘贴后点右上角「更新订阅」（也可直接扫下方单节点二维码）：</div>
      <div class="btns">
        <a class="btn pri" id="v2ngBtn" href="#">一键导入 v2rayNG</a>
        <button class="btn" onclick="openSchemeQr('v2rayng','v2rayNG 订阅导入','请用 v2rayNG 内置扫一扫')">v2rayNG 扫码</button>
        <button class="btn" onclick="copyUrl('v2ray')">复制订阅链接</button>
      </div>
      <div class="warn-box" id="v2rayAndWarn" style="display:none">
        ⚠️ <b>小红书运营提示</b>：v2rayNG / NekoBox 不带自动分流策略组，手机端运营小红书建议安装上方 <b>FlClash</b>，避免走大陆直连暴露真实属地。
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Hiddify (Android)</span><span class="tag">JSON 远程配置</span></div>
      <div class="btns">
        <a class="btn pri" id="sbAndBtn" href="#">一键导入 sing-box</a>
        <button class="btn" onclick="openSchemeQr('singbox','sing-box / Hiddify','请用 sing-box 或 Hiddify 内置扫码')">sing-box 扫码</button>
        <button class="btn" onclick="copyUrl('singbox')">复制 JSON 链接</button>
      </div>
    </div>
  </div>

  <!-- 参考 v2ray-agent: 单节点原生协议二维码保底区 (全软件内置扫一扫 100% 通用) -->
  <div class="card" id="directNodesCard" style="display:none">
    <div class="card-hd">
      <span class="card-title">单节点直连二维码（全客户端「扫一扫」通用）</span>
      <button class="btn sm" onclick="copyAllDirectUris()">一键复制全部节点链接</button>
    </div>
    <div class="desc" id="directNodesDesc">直接将标准单节点协议链接编入二维码——使用 <b>NekoBox、小火箭、Loon、圈X、v2rayNG</b> 内置「扫一扫」均可 100% 原生识别单节点：</div>
    <div id="directNodesList"></div>
  </div>

  <div class="note">提示：此页面包含您的个人专属接入凭证，请勿外传；日常在客户端点击「更新订阅」即可同步最新节点。</div>
</div>

<div id="qrBg" class="modal-bg" onclick="if(event.target===this)this.style.display='none'">
  <div class="modal">
    <div style="font-weight:700;font-size:15px;margin-bottom:4px" id="qrTitle">扫码导入</div>
    <div style="color:var(--muted);font-size:12px;margin-bottom:12px" id="qrSub"></div>
    <div id="qrBox" style="display:inline-block;background:#fff;padding:14px;border-radius:12px"></div>
    <div style="margin-top:14px"><button class="btn" onclick="document.getElementById('qrBg').style.display='none'">关闭</button></div>
  </div>
</div>
<div id="toast" class="toast">已复制到剪贴板</div>

<script>
const DATA = """ + data_json + r""";
let CURRENT_OS = 'windows';
const SCHEMES = {};

function esc(s){
  return String(s||'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmtBytes(b){
  if(!b || b<=0) return '0 MB';
  const gb = b / (1024*1024*1024);
  return gb >= 1 ? (gb.toFixed(2) + ' GB') : ((b / (1024*1024)).toFixed(1) + ' MB');
}
/* 标准 Base64 (严格保留 = 填充与 +/ 字符，修复 Shadowrocket 解码失败问题) */
function b64Std(s){
  return btoa(unescape(encodeURIComponent(s)));
}
function drawGuideFavicon(){
  try{
    const iconUrl = '/sub/favicon.svg?v=3.8.1';
    document.querySelectorAll("link[rel*='icon']").forEach(el => el.remove());
    ['icon', 'shortcut icon'].forEach((rel, idx) => {
      const lk = document.createElement('link');
      if(idx === 0) lk.id = 'gd-favicon';
      lk.rel = rel;
      lk.type = 'image/svg+xml';
      lk.href = iconUrl;
      document.head.appendChild(lk);
    });
  }catch(e){}
}
function renderGuideThemeBtn(){
  const cur = localStorage.getItem('sm_guide_theme') || 'system';
  const btn = document.getElementById('themeBtn');
  if(btn) btn.textContent = cur==='system' ? '自动' : (cur==='light' ? '浅色' : '深色');
}
function cycleGuideTheme(){
  const order = ['system','light','dark'];
  const cur = localStorage.getItem('sm_guide_theme') || 'system';
  const next = order[(order.indexOf(cur)+1)%3];
  localStorage.setItem('sm_guide_theme', next);
  if(next==='system') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', next);
  renderGuideThemeBtn(); drawGuideFavicon();
}
function showToast(msg){
  const t=document.getElementById('toast');
  t.textContent=msg||'已复制到剪贴板';
  t.style.display='block';
  setTimeout(()=>t.style.display='none',1900);
}
function copyRaw(txt, msg){
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(()=>showToast(msg||'已复制'));
  }else{
    const i=document.createElement('textarea');i.value=txt;document.body.appendChild(i);i.select();
    document.execCommand('copy');i.remove();showToast(msg||'已复制');
  }
}
function copyUrl(k){ copyRaw(DATA.urls[k], '链接已复制，请去对应客户端粘贴'); }
function showQrRaw(content, title, subtitle){
  if(typeof qrcode==='undefined'){ copyRaw(content, '二维码库未就绪，已为您复制链接'); return; }
  const qr=qrcode(0,'M'); qr.addData(content); qr.make();
  document.getElementById('qrTitle').textContent = title || '扫码导入';
  document.getElementById('qrSub').textContent = subtitle || '';
  document.getElementById('qrBox').innerHTML = qr.createSvgTag({cellSize:4,margin:2});
  document.getElementById('qrBg').style.display = 'flex';
}
function openSchemeQr(key, title, subtitle){
  showQrRaw(SCHEMES[key] || DATA.subRoot, title, subtitle);
}
function activeDirectList(){
  const d = DATA.directNodes || {};
  if(CURRENT_OS === 'ios' || CURRENT_OS === 'macos'){
    const sr = d.sr || [];
    const gen = d.general || [];
    if(sr.length && gen.length && sr[0].port !== gen[0].port){
      return sr.map(x=>({...x, badge:'小火箭专用'})).concat(gen.map(x=>({...x, badge:'Loon/圈X/Clash'})));
    }
    return sr.length ? sr : gen;
  }
  return (d.general && d.general.length) ? d.general : (d.sr || []);
}
function renderDirectNodes(){
  const list = activeDirectList();
  const card = document.getElementById('directNodesCard');
  const box = document.getElementById('directNodesList');
  if(!card || !box) return;
  if(!list.length){ card.style.display='none'; return; }
  card.style.display='block';
  window.__CUR_DIRECT = list;
  box.innerHTML = list.map((it, idx)=>{
    const b = it.badge ? `<span class="tag" style="margin-left:6px">${esc(it.badge)}</span>` : '';
    return `<div class="node-row">
      <div style="font-weight:600;font-size:13px">${esc(it.name)}${b} <span style="color:var(--muted);font-weight:400;font-size:11.5px">:${esc(it.port)}</span></div>
      <div class="btns">
        <button class="btn sm pri" onclick="showQrRaw(window.__CUR_DIRECT[${idx}].uri, window.__CUR_DIRECT[${idx}].name, '所有代理客户端内置「扫一扫」通用')">单节点二维码</button>
        <button class="btn sm" onclick="copyRaw(window.__CUR_DIRECT[${idx}].uri, '单节点链接已复制')">复制链接</button>
      </div>
    </div>`;
  }).join('');
}
function copyAllDirectUris(){
  const list = activeDirectList();
  if(!list.length) return;
  copyRaw(list.map(x=>x.uri).join('\n'), `已复制 ${list.length} 条节点链接，可直接导入客户端剪贴板`);
}
function setTab(os){
  CURRENT_OS = os;
  document.querySelectorAll('.tab').forEach(el=>el.classList.toggle('active',el.dataset.os===os));
  document.querySelectorAll('.os-panel').forEach(el=>el.style.display='none');
  const p = document.getElementById('panel-'+os);
  if(p) p.style.display='block';
  renderDirectNodes();
}
function renderDownloads(){
  const iosBox = document.getElementById('dl-ios');
  if(iosBox){
    const noteTxt = DATA.iosNote || 'iPhone / iPad 受苹果系统限制仅支持从 App Store 下载客户端（推荐 Shadowrocket 或 Loon）。请使用非国区 Apple ID 登录 App Store 搜索下载，切勿在系统「设置 → iCloud」中登录共享账号。';
    const docBtn = DATA.iosGuideUrl ? `<div class="btns" style="margin-top:8px"><a class="btn sm blue" href="${esc(DATA.iosGuideUrl)}" target="_blank" rel="noopener">查看外区 Apple ID 获取说明 ↗</a></div>` : '';
    iosBox.innerHTML = `<div class="card"><div class="card-hd"><span class="card-title">App Store 安装提示</span><span class="tag">iOS 仅限 App Store 安装</span></div><div class="desc" style="margin-bottom:0">${esc(noteTxt)}</div>${docBtn}</div>`;
  }
  if(!DATA.downloads) return;
  ['windows','macos','android'].forEach(os=>{
    const list = (DATA.downloads[os] || []).filter(x => x && x.url && String(x.url).trim());
    const box = document.getElementById('dl-'+os);
    if(!box || !list.length) return;
    const itemsHtml = list.map(it=>{
      const badge = it.recommended ? '<span class="tag ok">推荐安装</span>' : '';
      const ver = it.version ? `<span style="color:var(--muted);font-weight:400;font-size:12px"> (${esc(it.version)})</span>` : '';
      const dlLabel = /seafile/i.test(it.url) ? '↓ 下载安装包 (Seafile)' : '↓ 网盘下载安装包';
      const dlBtn = `<a class="btn sm pri" href="${esc(it.url)}" target="_blank" rel="noopener">${dlLabel}</a>`;
      const codeBtn = it.code ? `<button class="btn sm" data-code="${esc(it.code)}" onclick="copyRaw(this.dataset.code,'提取码已复制: '+this.dataset.code)">复制提取码: ${esc(it.code)}</button>` : '';
      const note = it.note ? `<div style="color:var(--muted);font-size:12px;margin-top:6px">${esc(it.note)}</div>` : '';
      return `<div class="dl-item"><div class="card-hd" style="margin-bottom:6px"><span style="font-weight:700;font-size:13.5px">${esc(it.name)}${ver}</span>${badge}</div><div class="btns">${dlBtn}${codeBtn}</div>${note}</div>`;
    }).join('');
    const descTxt = os==='macos'
      ? 'Mac 版小火箭请从 Mac App Store 获取；如需安装桌面版 Clash Verge 等客户端，可从下方网盘免翻墙直下对应芯片安装包：'
      : '如本机尚未安装代理客户端，可先从下方网盘免翻墙下载安装，再点第二步一键导入配置：';
    box.innerHTML = `<div class="card dl-card"><div class="card-hd"><span class="card-title">第一步：下载客户端安装包</span><span class="tag ok">网盘免翻墙直下</span></div><div class="desc">${descTxt}</div>${itemsHtml}</div>`;

    // 自动在下方对应的客户端卡片按钮栏追加快捷下载按钮
    const panel = document.getElementById('panel-'+os);
    if(panel){
      panel.querySelectorAll('.card:not(.dl-card)').forEach(card=>{
        const titleEl = card.querySelector('.card-title');
        const btnRow = card.querySelector('.btns');
        if(!titleEl || !btnRow) return;
        const ct = titleEl.textContent.toLowerCase();
        if(ct.includes('shadowrocket')) return;
        const matched = list.find(it=>{
          const nm = (it.name||'').toLowerCase();
          return (ct.includes('clash') && (nm.includes('clash')||nm.includes('verge')||nm.includes('mihomo')))
              || (ct.includes('nekobox') && nm.includes('neko'))
              || (ct.includes('v2rayn') && nm.includes('v2rayn'))
              || (ct.includes('v2rayng') && nm.includes('v2rayng'))
              || (ct.includes('sing-box') && (nm.includes('sing')||nm.includes('hiddify')));
        });
        if(matched){
          const a = document.createElement('a');
          a.className = 'btn'; a.href = matched.url; a.target = '_blank'; a.rel = 'noopener';
          a.textContent = matched.code ? `↓ 下载软件 (码:${matched.code})` : '↓ 下载安装包';
          btnRow.appendChild(a);
        }
      });
    }
  });
}
(function init(){
  renderGuideThemeBtn();
  document.getElementById('subTitle').textContent = DATA.label;
  if(DATA.brandTitle){ const bh=document.getElementById('brandHdr'); if(bh){ bh.textContent=DATA.brandTitle; bh.style.display='block'; } }
  if(DATA.brandSubtitle && !DATA.throttled){ document.getElementById('statusPill').textContent = DATA.brandSubtitle; }
  if(DATA.isCorp && DATA.dept){
    const dp = document.getElementById('deptPill');
    dp.textContent = DATA.dept; dp.style.display = 'inline-block';
  }
  if(DATA.isCorp){
    document.getElementById('v2rayWinWarn').style.display = 'block';
    document.getElementById('v2rayAndWarn').style.display = 'block';
    if(DATA.notice){
      const nb = document.getElementById('corpNotice');
      nb.textContent = '办公提示：' + DATA.notice; nb.style.display = 'block';
    }
    if(DATA.throttled){
      const sp = document.getElementById('statusPill');
      sp.className = 'pill warn';
      sp.textContent = '今日高速流量已满 · 当前软限速 (' + (DATA.throttleRate||'2mbps') + ', 00:00 恢复)';
    }
  }
  const meta = [];
  const maxNodes = Math.max(DATA.counts.clash || 0, DATA.counts.shadowrocket || 0);
  meta.push('可用节点: ' + maxNodes + ' 个');
  if(DATA.isCorp){
    if(DATA.quotaGb > 0){
      meta.push('今日流量: ' + fmtBytes(DATA.usedBytes) + ' / ' + DATA.quotaGb + ' GB 高速配额');
      const pct = Math.min(100, Math.round((DATA.usedBytes / (DATA.quotaGb*1024*1024*1024))*100));
      document.getElementById('quotaBar').style.display = 'block';
      document.getElementById('quotaFill').style.width = pct + '%';
    }else{
      meta.push('今日已用: ' + fmtBytes(DATA.usedBytes) + ' (不限额)');
    }
  }
  meta.push(DATA.expireAt ? ('到期: ' + DATA.expireAt.replace('T',' ') + (DATA.daysLeft!=null ? ' (剩 '+DATA.daysLeft+' 天)' : '')) : '有效期: 长期有效');
  document.getElementById('metaInfo').innerHTML = meta.map(x=>'<span>'+esc(x)+'</span>').join('');
  renderDownloads();

  const encName = encodeURIComponent(DATA.label);
  SCHEMES.clash = 'clash://install-config?url=' + encodeURIComponent(DATA.urls.clash) + '&name=' + encName;
  SCHEMES.stash = 'stash://install-config?url=' + encodeURIComponent(DATA.urls.stash) + '&name=' + encName;
  SCHEMES.singbox = 'sing-box://import-remote-profile?url=' + encodeURIComponent(DATA.urls.singbox) + '#' + encName;
  SCHEMES.sr = 'sub://' + b64Std(DATA.urls.srNodes) + '#' + encName;
  SCHEMES.srAdd = 'shadowrocket://add/sub://' + b64Std(DATA.urls.srNodes) + '?remark=' + encName;
  SCHEMES.srConf = 'shadowrocket://config/add/' + DATA.urls.srConf;
  SCHEMES.loon = 'loon://import?sub=' + encodeURIComponent(DATA.urls.loon);
  const qxPayload = JSON.stringify({server_remote: [DATA.urls.quanxNodes + ', tag=' + DATA.label]});
  SCHEMES.quanx = 'quantumult-x:///add-resource?remote-resource=' + encodeURIComponent(qxPayload);
  SCHEMES.v2rayng = 'v2rayng://install-sub?url=' + encodeURIComponent(DATA.urls.v2ray) + '&name=' + encName;
  SCHEMES.nekoClash = 'clash://install-config?url=' + encodeURIComponent(DATA.urls.nekobox) + '&name=' + encName;
  SCHEMES.nekobox = SCHEMES.nekoClash;

  ['clashAndBtn','clashWinBtn','clashMacBtn'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=SCHEMES.clash; });
  ['stashBtn','stashMacBtn'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=SCHEMES.stash; });
  ['srStep1','srMacStep1'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=SCHEMES.srAdd; });
  ['srStep2','srMacStep2'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=SCHEMES.srConf; });
  ['sbIosBtn','sbAndBtn','sbWinBtn','sbMacBtn'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=SCHEMES.singbox; });
  document.getElementById('loonBtn').href = SCHEMES.loon;
  document.getElementById('qxBtn').href = SCHEMES.quanx;
  document.getElementById('v2ngBtn').href = SCHEMES.v2rayng;
  document.getElementById('nekoClashBtn').href = SCHEMES.nekoClash;

  const ua = navigator.userAgent || '';
  if(/MicroMessenger|wxwork|DingTalk|QQ\//i.test(ua)) document.getElementById('wxTip').style.display = 'block';
  if(/iPhone|iPad|iPod/i.test(ua)) setTab('ios');
  else if(/Android/i.test(ua)) setTab('android');
  else if(/Macintosh|Mac OS X/i.test(ua)) setTab('macos');
  else setTab('windows');
})();
</script>
</body>
</html>"""
