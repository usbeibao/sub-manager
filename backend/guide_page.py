"""Cinema Glass v3.0 onboarding guide page (Personal & Corporate Seafile edition)."""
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
        "clash", "mihomo", "meta", "loon", "quantumult", "shadowrocket",
        "v2ray", "stash", "surge", "sing-box", "singbox", "sfi/", "sfa/", "sfm/",
        "hiddify", "nekobox", "surfboard", "subconverter", "sub-store", "curl/", "wget/", "python-",
    )
    if any(k in ua for k in client_kws):
        return False
    return "mozilla/" in ua


def render_guide_html(base_url, tok, status, counts, corp_policy=None):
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
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;background:#090d16;background-image:radial-gradient(70% 50% at 50% -10%,rgba(239,68,68,.18),transparent 70%);color:#eef2ff;display:flex;min-height:100vh;align-items:center;justify-content:center;padding:20px}}
.card{{max-width:420px;width:100%;background:rgba(20,27,45,.82);backdrop-filter:blur(18px);border:1px solid rgba(148,163,184,.18);border-radius:18px;padding:30px 24px;text-align:center;box-shadow:0 18px 40px rgba(0,0,0,.45)}}
.badge{{display:inline-block;background:rgba(239,68,68,.14);color:#ef4444;padding:4px 14px;border-radius:999px;font-size:12.5px;font-weight:600;margin-bottom:14px}}
h1{{font-size:19px;margin:0 0 8px}} p{{color:#8b9bb4;font-size:14px;line-height:1.6;margin:0}}
</style></head><body><div class="card">
<div class="badge">订阅已到期</div>
<h1>{safe_label}</h1>
<p>该订阅已于 {exp_text} 到期。<br>{contact_tip}</p>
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
        "downloads": (policy.get("downloads") or {}) if is_corp else {},
        "urls": {
            "clash": f"{sub_root}/clash.yaml" if is_corp else f"{sub_root}?target=clash",
            "clashClassic": f"{sub_root}?target=clash-classic",
            "singbox": f"{sub_root}/singbox.json",
            "stash": f"{sub_root}/stash.yaml",
            "loon": f"{sub_root}/loon.lcf",
            "quanx": f"{sub_root}/quanx.conf",
            "srNodes": f"{sub_root}/nodes.txt" if is_corp else f"{sub_root}?target=shadowrocket",
            "srConf": f"{sub_root}/shadowrocket.conf",
            "v2ray": f"{sub_root}?target=v2ray",
        },
    }
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    page_suffix = "企业办公网络接入指南" if is_corp else "一键接入指南"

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
<link id="gd-favicon" rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='16' fill='%23141b2d'/%3E%3Cpath d='M18 32L42 18v28L18 32z' fill='none' stroke='%2310b981' stroke-width='4' stroke-linejoin='round'/%3E%3Ccircle cx='18' cy='32' r='4.5' fill='%2310b981'/%3E%3Ccircle cx='42' cy='18' r='4' fill='%230ea5e9'/%3E%3Ccircle cx='42' cy='46' r='4' fill='%230ea5e9'/%3E%3C/svg%3E">
<script src="/vendor/qrcode.js?v=1.0" defer></script>
<style>
:root{{
  --bg:#090d16;--card:rgba(20,27,45,.78);--solid:#141b2d;--border:rgba(148,163,184,.16);
  --fg:#eef2ff;--muted:#8b9bb4;--accent:#10b981;--blue:#0ea5e9;--warn:#f59e0b;
  --grad:linear-gradient(135deg,#10b981 0%,#059669 55%,#0ea5e9 100%);
  --aurora:radial-gradient(75% 50% at 50% -8%,rgba(16,185,129,.20),rgba(14,165,233,.07) 55%,transparent 100%);
}}
:root[data-theme="light"]{{
  --bg:#f4f7fb;--card:rgba(255,255,255,.88);--solid:#ffffff;--border:rgba(15,23,42,.11);
  --fg:#0f172a;--muted:#64748b;--accent:#059669;--blue:#0284c7;--warn:#d97706;
}}
@media(prefers-color-scheme:light){{
  :root:not([data-theme="dark"]):not([data-theme="light"]){{
    --bg:#f4f7fb;--card:rgba(255,255,255,.88);--solid:#ffffff;--border:rgba(15,23,42,.11);
    --fg:#0f172a;--muted:#64748b;--accent:#059669;--blue:#0284c7;--warn:#d97706;
  }}
}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{
  background-color:var(--bg);background-image:var(--aurora);background-repeat:no-repeat;
  color:var(--fg);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
  font-size:14px;line-height:1.55;padding:16px 14px calc(36px + env(safe-area-inset-bottom));min-height:100vh;
}}
.wrap{{max-width:660px;margin:0 auto}}
.wx-tip{{background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.45);color:var(--fg);padding:11px 14px;border-radius:12px;margin-bottom:12px;font-size:13px;display:none}}
.notice-bar{{background:rgba(14,165,233,.12);border:1px solid rgba(14,165,233,.35);color:var(--fg);padding:11px 14px;border-radius:12px;margin-bottom:14px;font-size:12.5px;display:none}}
.hero{{background:var(--card);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);border:1px solid var(--border);border-radius:16px;padding:18px;margin-bottom:14px;box-shadow:0 12px 32px rgba(0,0,0,.18)}}
.hero-top{{display:flex;justify-content:space-between;align-items:center;gap:10px}}
.brand{{display:flex;align-items:center;gap:10px}}
.title{{font-size:17px;font-weight:700;display:flex;align-items:center;gap:8px;flex-wrap:wrap}}
.pill{{font-size:11.5px;padding:3px 10px;border-radius:999px;background:rgba(16,185,129,.15);color:var(--accent);font-weight:600}}
.pill.corp{{background:rgba(14,165,233,.16);color:var(--blue)}}
.pill.warn{{background:rgba(245,158,11,.18);color:var(--warn)}}
.theme-btn{{height:32px;padding:0 10px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--fg);font-size:12px;font-weight:600;cursor:pointer;flex-shrink:0}}
.meta{{margin-top:12px;padding-top:10px;border-top:1px solid var(--border);color:var(--muted);font-size:12.5px;display:flex;gap:14px;flex-wrap:wrap}}
.quota-bar{{margin-top:10px;background:rgba(148,163,184,.15);height:7px;border-radius:999px;overflow:hidden;display:none}}
.quota-fill{{height:100%;background:var(--grad);border-radius:999px;transition:width .3s}}
.tabs{{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;padding:5px;background:var(--card);border:1px solid var(--border);border-radius:13px;margin-bottom:14px}}
.tab{{padding:9px 4px;text-align:center;border-radius:9px;cursor:pointer;font-weight:600;font-size:12.5px;color:var(--muted);transition:.15s;white-space:nowrap}}
.tab.active{{background:var(--grad);color:#fff;box-shadow:0 4px 12px rgba(16,185,129,.25)}}
.card{{background:var(--card);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);border:1px solid var(--border);border-radius:15px;padding:16px;margin-bottom:12px}}
.card.dl-card{{border-color:rgba(16,185,129,.38);background:linear-gradient(180deg,rgba(16,185,129,.08),transparent 90%),var(--card)}}
.card-hd{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;flex-wrap:wrap}}
.card-title{{font-size:15px;font-weight:700}}
.tag{{font-size:11px;padding:2px 9px;border-radius:999px;background:rgba(14,165,233,.14);color:var(--blue);font-weight:600;white-space:nowrap}}
.tag.ok{{background:rgba(16,185,129,.15);color:var(--accent)}}
.tag.warn{{background:rgba(245,158,11,.16);color:var(--warn)}}
.desc{{color:var(--muted);font-size:12.5px;margin-bottom:12px}}
.desc b{{color:var(--fg)}}
.dl-item{{padding:10px 12px;border:1px solid var(--border);border-radius:11px;background:var(--solid);margin-bottom:8px}}
.dl-item:last-child{{margin-bottom:0}}
.btns{{display:flex;gap:8px;flex-wrap:wrap}}
.btn{{display:inline-flex;align-items:center;justify-content:center;height:38px;padding:0 14px;border-radius:10px;border:1px solid var(--border);background:var(--solid);color:var(--fg);font-size:13px;font-weight:600;cursor:pointer;text-decoration:none;transition:.15s}}
.btn.sm{{height:32px;padding:0 11px;font-size:12px}}
.btn.pri{{background:var(--grad);border-color:transparent;color:#fff}}
.btn.blue{{background:linear-gradient(135deg,#0ea5e9,#2563eb);border-color:transparent;color:#fff}}
.step-box{{border-top:1px dashed var(--border);padding-top:11px;margin-top:11px}}
.warn-box{{margin-top:10px;padding:9px 11px;border-radius:9px;background:rgba(245,158,11,.12);border:1px solid rgba(245,158,11,.35);font-size:12px;color:var(--fg)}}
.note{{font-size:12px;color:var(--muted);margin-top:16px;text-align:center}}
.toast{{position:fixed;bottom:calc(24px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);background:var(--grad);color:#fff;font-weight:600;padding:9px 20px;border-radius:999px;font-size:13px;display:none;z-index:99;box-shadow:0 8px 24px rgba(0,0,0,.35);white-space:nowrap}}
.modal-bg{{position:fixed;inset:0;background:rgba(3,7,18,.68);backdrop-filter:blur(6px);display:none;align-items:center;justify-content:center;z-index:90;padding:16px}}
.modal{{background:var(--solid);border:1px solid var(--border);border-radius:18px;padding:22px;text-align:center;max-width:320px;width:100%}}
@media(max-width:640px){{
  .tabs{{grid-template-columns:repeat(2,1fr)}}
  .modal-bg{{align-items:flex-end;padding:0}}
  .modal{{max-width:100%;border-radius:20px 20px 0 0;padding-bottom:calc(24px + env(safe-area-inset-bottom))}}
}}
</style>
</head>
<body>
<div class="wrap">
  <div id="wxTip" class="wx-tip">↗ 检测到微信/企业微信/钉钉内置浏览器：请点右上角 <b>···</b> 选择<b>在默认浏览器中打开</b>，即可直接下载客户端并一键唤起导入。</div>
  <div class="hero">
    <div class="hero-top">
      <div class="brand">
        <svg width="34" height="34" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect width="64" height="64" rx="16" fill="#141b2d" stroke="rgba(255,255,255,.14)" stroke-width="1.5"/><path d="M18 32L42 18v28L18 32z" fill="none" stroke="#10b981" stroke-width="3.8" stroke-linejoin="round"/><circle cx="18" cy="32" r="4.5" fill="#10b981"/><circle cx="42" cy="18" r="4" fill="#0ea5e9"/><circle cx="42" cy="46" r="4" fill="#0ea5e9"/><path d="M49 11l1.5 3.6L54 16.1l-3.5 1.5L49 21.2l-1.5-3.6-3.5-1.5 3.5-1.5z" fill="#fff"/></svg>
        <div>
          <div class="title"><span id="subTitle"></span><span id="deptPill" class="pill corp" style="display:none"></span></div>
          <span class="pill" id="statusPill">订阅有效 · 导入即用</span>
        </div>
      </div>
      <button class="theme-btn" id="themeBtn" onclick="cycleGuideTheme()">⚙️ 自动</button>
    </div>
    <div class="meta" id="metaInfo"></div>
    <div class="quota-bar" id="quotaBar"><div class="quota-fill" id="quotaFill" style="width:0%"></div></div>
  </div>

  <div id="corpNotice" class="notice-bar"></div>

  <div class="tabs">
    <div class="tab" data-os="windows" onclick="setTab('windows')">🪟 Windows</div>
    <div class="tab" data-os="macos" onclick="setTab('macos')">🍏 Mac 电脑</div>
    <div class="tab" data-os="ios" onclick="setTab('ios')">🍎 iPhone/iPad</div>
    <div class="tab" data-os="android" onclick="setTab('android')">🤖 安卓手机</div>
  </div>

  <!-- Windows 面板 -->
  <div id="panel-windows" class="os-panel" style="display:none">
    <div id="dl-windows"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Clash Verge Rev / Mihomo Party</span><span class="tag ok">推荐 · 自带办公与小红书分流</span></div>
      <div class="desc">默认主走<b>美国节点</b>（可在软件「代理」页随时手动切香港/澳洲），且已内置<b>📕 小红书运营锁美区</b>防穿帮规则：</div>
      <div class="btns">
        <a class="btn pri" id="clashWinBtn" href="#">⚡ 一键导入 Clash Verge</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 订阅链接</button>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">v2rayN (Windows 旧版兼容)</span><span class="tag warn">纯节点 · 无服务端分流</span></div>
      <div class="desc">复制链接 → 打开 v2rayN 顶部<b>「订阅分组」→「订阅分组设置」</b>→ 粘贴地址后点「更新全部订阅(不通过代理)」：</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('v2ray')">复制 v2rayN 订阅链接</button>
      </div>
      <div class="warn-box" id="v2rayWinWarn" style="display:none">
        ⚠️ <b>小红书运营必看</b>：v2rayN 通用订阅不含分流策略组！若需在电脑端访问小红书，强烈建议改用上方 <b>Clash Verge</b>；继续用 v2rayN 请务必在「路由设置 → 强制代理域名」手动填入 <code>geosite:xiaohongshu</code> 并选用美国节点，否则会直连暴露国内 IP。
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Hiddify (Windows)</span><span class="tag">全协议 JSON 配置</span></div>
      <div class="desc">适合使用 sing-box 图形端或 Hiddify 的用户：</div>
      <div class="btns">
        <a class="btn pri" id="sbWinBtn" href="#">⚡ 一键导入 sing-box</a>
        <button class="btn" onclick="copyUrl('singbox')">复制 JSON 链接</button>
      </div>
    </div>
  </div>

  <!-- macOS 面板 -->
  <div id="panel-macos" class="os-panel" style="display:none">
    <div id="dl-macos"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Shadowrocket (Mac 版小火箭)</span><span class="tag ok">Apple 芯片 Mac 首选 · 两步配齐</span></div>
      <div class="desc">已在 Mac 上安装小火箭的同事，依次点击下方 <b>① 导节点</b> 与 <b>② 导分流规则</b>（导入后在「配置」页点选<b>使用配置</b>，即自动生效默认美国与小红书防穿帮规则）：</div>
      <div class="btns">
        <a class="btn pri" id="srMacStep1" href="#">① 一键导入节点</a>
        <button class="btn" onclick="copyUrl('srNodes')">复制节点链接</button>
      </div>
      <div class="step-box">
        <div class="btns">
          <a class="btn blue" id="srMacStep2" href="#">② 一键导入办公分流规则</a>
          <button class="btn" onclick="copyUrl('srConf')">复制规则链接</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Clash Verge Rev (macOS 桌面端)</span><span class="tag">Intel & Apple 芯片通用</span></div>
      <div class="desc">桌面原生体验，一步导入自动包含主美国、次港澳及小红书专组：</div>
      <div class="btns">
        <a class="btn pri" id="clashMacBtn" href="#">⚡ 一键导入 Clash Verge</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 订阅链接</button>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Stash (macOS)</span><span class="tag">备选客户端</span></div>
      <div class="btns">
        <a class="btn" id="sbMacBtn" href="#">导入 sing-box</a>
        <a class="btn" id="stashMacBtn" href="#">导入 Stash</a>
      </div>
    </div>
  </div>

  <!-- iOS 面板 -->
  <div id="panel-ios" class="os-panel" style="display:none">
    <div id="dl-ios"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Shadowrocket (小火箭)</span><span class="tag ok">推荐 · 按顺序点两步</span></div>
      <div class="desc">小火箭需分别导入<b>节点</b>与<b>分流规则</b>，依次点按下方两个按钮即可自动配齐：</div>
      <div class="btns">
        <a class="btn pri" id="srStep1" href="#">① 一键导入节点</a>
        <button class="btn" onclick="copyUrl('srNodes')">复制节点链接</button>
        <button class="btn" onclick="openQr('srNodes','小火箭节点订阅')">二维码</button>
      </div>
      <div class="step-box">
        <div class="desc" style="margin-bottom:8px">节点添加后，点第 ② 步下载分流配置，并在小火箭底部「配置」页点击该项选<b>使用配置</b>：</div>
        <div class="btns">
          <a class="btn blue" id="srStep2" href="#">② 一键导入分流规则</a>
          <button class="btn" onclick="copyUrl('srConf')">复制规则链接</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Stash / sing-box (iOS)</span><span class="tag">含完整分流规则</span></div>
      <div class="desc">点击对应客户端即可一键下载完整分流配置：</div>
      <div class="btns">
        <a class="btn pri" id="stashBtn" href="#">⚡ 一键导入 Stash</a>
        <a class="btn blue" id="sbIosBtn" href="#">⚡ 一键导入 sing-box</a>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">Loon / Quantumult X (圈X)</span><span class="tag">完整配置导入</span></div>
      <div class="desc">Loon 请在底部<b>「配置 → 从 URL 下载配置」</b>粘贴；圈X 请在右下角<b>「配置文件 → 下载」</b>粘贴：</div>
      <div class="btns">
        <button class="btn" onclick="copyUrl('loon')">复制 Loon 配置链接</button>
        <button class="btn" onclick="copyUrl('quanx')">复制 圈X 配置链接</button>
      </div>
    </div>
  </div>

  <!-- Android 面板 -->
  <div id="panel-android" class="os-panel" style="display:none">
    <div id="dl-android"></div>
    <div class="card">
      <div class="card-hd"><span class="card-title">FlClash / Clash Meta for Android</span><span class="tag ok">推荐 · 自带办公与小红书分流</span></div>
      <div class="desc">自带国内外精准分流与小红书美区锁定，点击一键唤起导入（或复制链接到「配置」中添加）：</div>
      <div class="btns">
        <a class="btn pri" id="clashAndBtn" href="#">⚡ 一键导入 Clash</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 链接</button>
        <button class="btn" onclick="openQr('clash','Clash 订阅')">二维码</button>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Hiddify / NekoBox</span><span class="tag">新一代全协议内核</span></div>
      <div class="desc">支持全协议与自动分流，点击一键导入远程配置：</div>
      <div class="btns">
        <a class="btn pri" id="sbAndBtn" href="#">⚡ 一键导入 sing-box</a>
        <button class="btn" onclick="copyUrl('singbox')">复制 JSON 链接</button>
      </div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="card-title">v2rayNG (安卓旧版兼容)</span><span class="tag warn">纯节点订阅</span></div>
      <div class="desc">复制链接 → 打开 v2rayNG 左上角菜单 → <b>「订阅分组设置」</b>→ 右上角加号粘贴并更新订阅：</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('v2ray')">复制通用订阅链接</button>
        <button class="btn" onclick="openQr('v2ray','v2rayNG 订阅')">二维码</button>
      </div>
      <div class="warn-box" id="v2rayAndWarn" style="display:none">
        ⚠️ <b>小红书运营提示</b>：v2rayNG 不带自动分流策略组，手机端运营小红书建议安装上方 <b>FlClash / Clash Meta</b>，避免走大陆直连暴露真实属地。
      </div>
    </div>
  </div>

  <div class="note">提示：此订阅链接包含您的个人专属接入凭证，请勿转发给他人；日常在客户端点击「更新订阅」即可同步最新节点。</div>
</div>

<div id="qrBg" class="modal-bg" onclick="if(event.target===this)this.style.display='none'">
  <div class="modal">
    <div style="font-weight:700;margin-bottom:12px" id="qrTitle">扫码导入</div>
    <div id="qrBox" style="display:inline-block;background:#fff;padding:14px;border-radius:12px"></div>
    <div style="margin-top:14px"><button class="btn" onclick="document.getElementById('qrBg').style.display='none'">关闭</button></div>
  </div>
</div>
<div id="toast" class="toast">已复制到剪贴板</div>

<script>
const DATA = """ + data_json + r""";
function esc(s){
  return String(s||'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmtBytes(b){
  if(!b || b<=0) return '0 MB';
  const gb = b / (1024*1024*1024);
  if(gb >= 1) return gb.toFixed(2) + ' GB';
  return (b / (1024*1024)).toFixed(1) + ' MB';
}
function renderGuideThemeBtn(){
  const cur = localStorage.getItem('sm_guide_theme') || 'system';
  const btn = document.getElementById('themeBtn');
  if(!btn) return;
  btn.textContent = cur==='system' ? '⚙️ 自动' : (cur==='light' ? '☀️ 浅色' : '🌙 深色');
}
function cycleGuideTheme(){
  const order = ['system','light','dark'];
  const cur = localStorage.getItem('sm_guide_theme') || 'system';
  const next = order[(order.indexOf(cur)+1)%3];
  localStorage.setItem('sm_guide_theme', next);
  if(next==='system') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', next);
  renderGuideThemeBtn();
}
function b64Url(s){
  return btoa(unescape(encodeURIComponent(s))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
}
function showToast(msg){
  const t=document.getElementById('toast');
  t.textContent=msg||'已复制到剪贴板';
  t.style.display='block';
  setTimeout(()=>t.style.display='none',1800);
}
function copyRaw(txt, msg){
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(()=>showToast(msg||'已复制'));
  }else{
    const i=document.createElement('textarea');i.value=txt;document.body.appendChild(i);i.select();
    document.execCommand('copy');i.remove();showToast(msg||'已复制');
  }
}
function copyUrl(k){ copyRaw(DATA.urls[k], '订阅链接已复制，请去客户端粘贴'); }
function openQr(k,title){
  if(typeof qrcode==='undefined'){ copyUrl(k); return; }
  const qr=qrcode(0,'M'); qr.addData(DATA.urls[k]); qr.make();
  document.getElementById('qrTitle').textContent=title;
  document.getElementById('qrBox').innerHTML=qr.createSvgTag({cellSize:4,margin:2});
  document.getElementById('qrBg').style.display='flex';
}
function setTab(os){
  document.querySelectorAll('.tab').forEach(el=>el.classList.toggle('active',el.dataset.os===os));
  document.querySelectorAll('.os-panel').forEach(el=>el.style.display='none');
  const p = document.getElementById('panel-'+os);
  if(p) p.style.display='block';
}
function renderDownloads(){
  if(!DATA.isCorp || !DATA.downloads) return;
  ['windows','macos','ios','android'].forEach(os=>{
    const list = (DATA.downloads[os] || []).filter(x => x && (x.url || x.note));
    const box = document.getElementById('dl-'+os);
    if(!box || !list.length) return;
    const itemsHtml = list.map((it, idx)=>{
      const badge = it.recommended ? '<span class="tag ok">推荐安装</span>' : '';
      const ver = it.version ? `<span style="color:var(--muted);font-weight:400;font-size:12px"> (${esc(it.version)})</span>` : '';
      const dlBtn = it.url ? `<a class="btn sm pri" href="${esc(it.url)}" target="_blank" rel="noopener">↓ 下载客户端 (Seafile)</a>` : '';
      const codeBtn = it.code ? `<button class="btn sm" data-code="${esc(it.code)}" onclick="copyRaw(this.dataset.code,'提取码已复制: '+this.dataset.code)">复制提取码: ${esc(it.code)}</button>` : '';
      const note = it.note ? `<div style="color:var(--muted);font-size:12px;margin-top:6px">${esc(it.note)}</div>` : '';
      return `<div class="dl-item">
        <div class="card-hd" style="margin-bottom:6px"><span style="font-weight:700;font-size:13.5px">${esc(it.name)}${ver}</span>${badge}</div>
        <div class="btns">${dlBtn}${codeBtn}</div>${note}
      </div>`;
    }).join('');
    box.innerHTML = `<div class="card dl-card">
      <div class="card-hd"><span class="card-title">📦 第一步：安装客户端软件</span><span class="tag ok">国内免翻墙直下</span></div>
      <div class="desc">如本机尚未安装代理软件，请先从公司网盘下载安装，再进行下方第二步「一键导入」：</div>
      ${itemsHtml}
    </div>`;
  });
}
(function init(){
  renderGuideThemeBtn();
  document.getElementById('subTitle').textContent = DATA.label;
  if(DATA.isCorp && DATA.dept){
    const dp = document.getElementById('deptPill');
    dp.textContent = DATA.dept;
    dp.style.display = 'inline-block';
  }
  if(DATA.isCorp){
    document.getElementById('v2rayWinWarn').style.display = 'block';
    document.getElementById('v2rayAndWarn').style.display = 'block';
    if(DATA.notice){
      const nb = document.getElementById('corpNotice');
      nb.textContent = '💡 办公提示：' + DATA.notice;
      nb.style.display = 'block';
    }
    if(DATA.throttled){
      const sp = document.getElementById('statusPill');
      sp.className = 'pill warn';
      sp.textContent = '今日高速流量已满 · 当前软限速 (' + (DATA.throttleRate||'2mbps') + ', 00:00 恢复)';
    }
  }
  const meta = [];
  meta.push('📡 可用节点: ' + (DATA.counts.clash || 0) + ' 个');
  if(DATA.isCorp){
    if(DATA.quotaGb > 0){
      meta.push('📊 今日流量: ' + fmtBytes(DATA.usedBytes) + ' / ' + DATA.quotaGb + ' GB 高速配额');
      const pct = Math.min(100, Math.round((DATA.usedBytes / (DATA.quotaGb*1024*1024*1024))*100));
      document.getElementById('quotaBar').style.display = 'block';
      document.getElementById('quotaFill').style.width = pct + '%';
    }else{
      meta.push('📊 今日已用: ' + fmtBytes(DATA.usedBytes) + ' (不限额)');
    }
  }
  if(DATA.expireAt){
    meta.push('⏳ 到期: ' + DATA.expireAt.replace('T',' ') + (DATA.daysLeft!=null ? ' (剩 '+DATA.daysLeft+' 天)' : ''));
  }else{
    meta.push('♾ 有效期: 长期有效');
  }
  document.getElementById('metaInfo').innerHTML = meta.map(x=>'<span>'+esc(x)+'</span>').join('');
  renderDownloads();

  const encName = encodeURIComponent(DATA.label);
  const clashScheme = 'clash://install-config?url=' + encodeURIComponent(DATA.urls.clash) + '&name=' + encName;
  ['clashAndBtn','clashWinBtn','clashMacBtn'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=clashScheme; });
  const stashScheme = 'stash://install-config?url=' + encodeURIComponent(DATA.urls.stash) + '&name=' + encName;
  ['stashBtn','stashMacBtn'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=stashScheme; });
  const sr1 = 'shadowrocket://add/sub://' + b64Url(DATA.urls.srNodes) + '?remark=' + encName;
  const sr2 = 'shadowrocket://config/add/' + DATA.urls.srConf;
  ['srStep1','srMacStep1'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=sr1; });
  ['srStep2','srMacStep2'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=sr2; });
  const sbScheme = 'sing-box://import-remote-profile?url=' + encodeURIComponent(DATA.urls.singbox) + '#' + encName;
  ['sbIosBtn','sbAndBtn','sbWinBtn','sbMacBtn'].forEach(id=>{ const el=document.getElementById(id); if(el) el.href=sbScheme; });

  const ua = navigator.userAgent || '';
  if(/MicroMessenger|wxwork|DingTalk|QQ\//i.test(ua)){
    document.getElementById('wxTip').style.display = 'block';
  }
  if(/iPhone|iPad|iPod/i.test(ua)) setTab('ios');
  else if(/Android/i.test(ua)) setTab('android');
  else if(/Macintosh|Mac OS X/i.test(ua)) setTab('macos');
  else setTab('windows');
})();
</script>
</body>
</html>"""
