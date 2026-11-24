"""Cinema Glass v2.4 onboarding guide page for non-technical friends."""
import html
import json


def is_browser_guide_request(req):
    """仅当无 target 参数、Accept 含 text/html 且 UA 为纯浏览器(不含代理客户端标识)时展示引导页。"""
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


def render_guide_html(base_url, tok, status, counts):
    label = tok.get("label") or "专属订阅"
    safe_label = html.escape(label)
    token_str = tok["token"]
    sub_root = f"{base_url.rstrip('/')}/sub/{token_str}"

    if status == "expired":
        exp_text = html.escape(tok.get("expire_at") or "已到期")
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
<p>该订阅已于 {exp_text} 到期。<br>请联系分享人续期后再更新客户端配置。</p>
</div></body></html>"""

    payload = {
        "label": label,
        "subRoot": sub_root,
        "expireAt": tok.get("expire_at") or "",
        "daysLeft": tok.get("days_left"),
        "counts": counts,
        "urls": {
            "clash": f"{sub_root}?target=clash",
            "clashClassic": f"{sub_root}?target=clash-classic",
            "singbox": f"{sub_root}/singbox.json",
            "stash": f"{sub_root}/stash.yaml",
            "loon": f"{sub_root}/loon.lcf",
            "quanx": f"{sub_root}/quanx.conf",
            "srNodes": f"{sub_root}?target=shadowrocket",
            "srConf": f"{sub_root}/shadowrocket.conf",
            "v2ray": f"{sub_root}?target=v2ray",
        },
    }
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{safe_label} · 一键接入指南</title>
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
.wrap{{max-width:640px;margin:0 auto}}
.wx-tip{{background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.45);color:var(--fg);padding:11px 14px;border-radius:12px;margin-bottom:14px;font-size:13px;display:none}}
.hero{{background:var(--card);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);border:1px solid var(--border);border-radius:16px;padding:18px;margin-bottom:14px;box-shadow:0 12px 32px rgba(0,0,0,.18)}}
.hero-top{{display:flex;justify-content:space-between;align-items:center;gap:10px}}
.brand{{display:flex;align-items:center;gap:10px}}
.title{{font-size:17px;font-weight:700}}
.pill{{font-size:11.5px;padding:3px 10px;border-radius:999px;background:rgba(16,185,129,.15);color:var(--accent);font-weight:600}}
.theme-btn{{height:32px;padding:0 10px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--fg);font-size:12px;font-weight:600;cursor:pointer}}
.meta{{margin-top:12px;padding-top:10px;border-top:1px solid var(--border);color:var(--muted);font-size:12.5px;display:flex;gap:14px;flex-wrap:wrap}}
.tabs{{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;padding:5px;background:var(--card);border:1px solid var(--border);border-radius:13px;margin-bottom:14px}}
.tab{{padding:9px 6px;text-align:center;border-radius:9px;cursor:pointer;font-weight:600;font-size:13px;color:var(--muted);transition:.15s}}
.tab.active{{background:var(--grad);color:#fff;box-shadow:0 4px 12px rgba(16,185,129,.25)}}
.card{{background:var(--card);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);border:1px solid var(--border);border-radius:15px;padding:16px;margin-bottom:12px}}
.card-hd{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px}}
.card-title{{font-size:15px;font-weight:700}}
.tag{{font-size:11px;padding:2px 9px;border-radius:999px;background:rgba(14,165,233,.14);color:var(--blue);font-weight:600;white-space:nowrap}}
.desc{{color:var(--muted);font-size:12.5px;margin-bottom:12px}}
.desc b{{color:var(--fg)}}
.btns{{display:flex;gap:8px;flex-wrap:wrap}}
.btn{{display:inline-flex;align-items:center;justify-content:center;height:38px;padding:0 14px;border-radius:10px;border:1px solid var(--border);background:var(--solid);color:var(--fg);font-size:13px;font-weight:600;cursor:pointer;text-decoration:none;transition:.15s}}
.btn.pri{{background:var(--grad);border-color:transparent;color:#fff}}
.btn.blue{{background:linear-gradient(135deg,#0ea5e9,#2563eb);border-color:transparent;color:#fff}}
.step-box{{border-top:1px dashed var(--border);padding-top:11px;margin-top:11px}}
.note{{font-size:12px;color:var(--muted);margin-top:16px;text-align:center}}
.toast{{position:fixed;bottom:calc(24px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);background:var(--grad);color:#fff;font-weight:600;padding:9px 20px;border-radius:999px;font-size:13px;display:none;z-index:99;box-shadow:0 8px 24px rgba(0,0,0,.35)}}
.modal-bg{{position:fixed;inset:0;background:rgba(3,7,18,.68);backdrop-filter:blur(6px);display:none;align-items:center;justify-content:center;z-index:90;padding:16px}}
.modal{{background:var(--solid);border:1px solid var(--border);border-radius:18px;padding:22px;text-align:center;max-width:320px;width:100%}}
@media(max-width:640px){{
  .modal-bg{{align-items:flex-end;padding:0}}
  .modal{{max-width:100%;border-radius:20px 20px 0 0;padding-bottom:calc(24px + env(safe-area-inset-bottom))}}
}}
</style>
</head>
<body>
<div class="wrap">
  <div id="wxTip" class="wx-tip">↗ 检测到微信/QQ内置浏览器：如需点击「一键导入」直接唤起软件，请点右上角 <b>···</b> 选择<b>在默认浏览器中打开</b>；或点击「复制链接」去客户端粘贴。</div>
  <div class="hero">
    <div class="hero-top">
      <div class="brand">
        <svg width="32" height="32" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect width="64" height="64" rx="16" fill="#141b2d" stroke="rgba(255,255,255,.14)" stroke-width="1.5"/><path d="M18 32L42 18v28L18 32z" fill="none" stroke="#10b981" stroke-width="3.8" stroke-linejoin="round"/><circle cx="18" cy="32" r="4.5" fill="#10b981"/><circle cx="42" cy="18" r="4" fill="#0ea5e9"/><circle cx="42" cy="46" r="4" fill="#0ea5e9"/><path d="M49 11l1.5 3.6L54 16.1l-3.5 1.5L49 21.2l-1.5-3.6-3.5-1.5 3.5-1.5z" fill="#fff"/></svg>
        <div>
          <div class="title" id="subTitle"></div>
          <span class="pill">订阅有效 · 导入即用</span>
        </div>
      </div>
      <button class="theme-btn" id="themeBtn" onclick="cycleGuideTheme()">⚙️ 自动</button>
    </div>
    <div class="meta" id="metaInfo"></div>
  </div>

  <div class="tabs">
    <div class="tab" data-os="ios" onclick="setTab('ios')">🍎 iPhone / iPad</div>
    <div class="tab" data-os="android" onclick="setTab('android')">🤖 安卓 Android</div>
    <div class="tab" data-os="pc" onclick="setTab('pc')">💻 电脑 Win / Mac</div>
  </div>

  <div id="panel-ios" class="os-panel" style="display:none">
    <div class="card">
      <div class="card-hd"><span class="card-title">Shadowrocket (小火箭)</span><span class="tag">推荐 · 按顺序点两步</span></div>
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
      <div class="card-hd"><span class="card-title">Stash</span><span class="tag">含完整分流规则</span></div>
      <div class="desc">支持全协议，点击即可一键下载完整分流配置：</div>
      <div class="btns">
        <a class="btn pri" id="stashBtn" href="#">⚡ 一键导入 Stash</a>
        <button class="btn" onclick="copyUrl('stash')">复制配置链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">Loon</span><span class="tag">完整配置导入</span></div>
      <div class="desc">复制下方链接 → 打开 Loon 底部<b>「配置」</b>→ 点击<b>「从 URL 下载配置」</b>粘贴保存。<br>⚠️ 请勿贴在“节点订阅”入口，否则自带分流规则不生效。</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('loon')">复制 Loon 完整配置链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">Quantumult X (圈X)</span><span class="tag">完整配置导入</span></div>
      <div class="desc">复制下方链接 → 打开圈X 右下角风车图标 → <b>「配置文件」</b>→ <b>「下载」</b>粘贴链接并保存。</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('quanx')">复制 圈X 完整配置链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box (iOS / macOS)</span><span class="tag">免费开源 · 全协议</span></div>
      <div class="desc">App Store 免费客户端（需外区 Apple ID），原生支持 REALITY / Hy2 / TUIC：</div>
      <div class="btns">
        <a class="btn pri" id="sbIosBtn" href="#">⚡ 一键导入 sing-box</a>
        <button class="btn" onclick="copyUrl('singbox')">复制配置链接</button>
      </div>
    </div>
  </div>

  <div id="panel-android" class="os-panel" style="display:none">
    <div class="card">
      <div class="card-hd"><span class="card-title">Clash Meta / FlClash / Mihomo</span><span class="tag">推荐 · 导入即用</span></div>
      <div class="desc">自带国内外精准分流与自动测速分组，点击一键唤起导入（或复制链接到「配置/订阅」中添加）：</div>
      <div class="btns">
        <a class="btn pri" id="clashAndBtn" href="#">⚡ 一键导入 Clash</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 链接</button>
        <button class="btn" onclick="openQr('clash','Clash 订阅')">二维码</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Hiddify / NekoBox</span><span class="tag">新一代全协议内核</span></div>
      <div class="desc">支持 REALITY / Hysteria2 / TUIC 全协议与自动分流，点击一键导入远程配置：</div>
      <div class="btns">
        <a class="btn pri" id="sbAndBtn" href="#">⚡ 一键导入 sing-box</a>
        <button class="btn" onclick="copyUrl('singbox')">复制 JSON 链接</button>
        <button class="btn" onclick="openQr('singbox','sing-box 订阅')">二维码</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">v2rayNG</span><span class="tag">纯节点订阅</span></div>
      <div class="desc">复制链接 → 打开 v2rayNG 左上角菜单 → <b>「订阅分组设置」</b>→ 右上角加号粘贴并更新订阅：</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('v2ray')">复制通用订阅链接</button>
        <button class="btn" onclick="openQr('v2ray','v2rayNG 订阅')">二维码</button>
      </div>
    </div>
  </div>

  <div id="panel-pc" class="os-panel" style="display:none">
    <div class="card">
      <div class="card-hd"><span class="card-title">Clash Verge Rev / Mihomo Party</span><span class="tag">Win & Mac 首选</span></div>
      <div class="desc">支持全协议与自动分流规则，点击一键导入（若浏览器拦截弹窗，可复制链接粘贴到软件「订阅」栏下载）：</div>
      <div class="btns">
        <a class="btn pri" id="clashPcBtn" href="#">⚡ 一键导入 Clash Verge</a>
        <button class="btn" onclick="copyUrl('clash')">复制 Clash 订阅链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">sing-box / Hiddify (Win & Mac)</span><span class="tag">全协议 JSON 配置</span></div>
      <div class="desc">适合使用 sing-box 图形客户端或 Hiddify 的桌面端用户：</div>
      <div class="btns">
        <a class="btn pri" id="sbPcBtn" href="#">⚡ 一键导入 sing-box</a>
        <button class="btn" onclick="copyUrl('singbox')">复制 JSON 链接</button>
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span class="card-title">v2rayN (Windows)</span><span class="tag">纯节点订阅</span></div>
      <div class="desc">复制链接 → 打开 v2rayN 顶部<b>「订阅分组」→「订阅分组设置」</b>→ 添加地址后点击「更新全部订阅(不通过代理)」：</div>
      <div class="btns">
        <button class="btn pri" onclick="copyUrl('v2ray')">复制 v2rayN 订阅链接</button>
      </div>
    </div>
  </div>

  <div class="note">提示：日常若遇个别节点维护，在客户端内点击「更新订阅」即可同步最新节点列表。</div>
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
function copyUrl(k){
  const u=DATA.urls[k];
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(u).then(()=>showToast('链接已复制，请去客户端粘贴'));
  }else{
    const i=document.createElement('textarea');i.value=u;document.body.appendChild(i);i.select();
    document.execCommand('copy');i.remove();showToast('链接已复制，请去客户端粘贴');
  }
}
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
  document.getElementById('panel-'+os).style.display='block';
}
(function init(){
  renderGuideThemeBtn();
  document.getElementById('subTitle').textContent = DATA.label;
  const meta = [];
  meta.push('📡 可用节点: ' + (DATA.counts.clash || 0) + ' 个');
  if(DATA.expireAt){
    meta.push('⏳ 到期: ' + DATA.expireAt.replace('T',' ') + (DATA.daysLeft!=null ? ' (剩 '+DATA.daysLeft+' 天)' : ''));
  }else{
    meta.push('♾ 有效期: 长期有效');
  }
  document.getElementById('metaInfo').innerHTML = meta.map(x=>'<span>'+x+'</span>').join('');

  const encName = encodeURIComponent(DATA.label);
  const clashScheme = 'clash://install-config?url=' + encodeURIComponent(DATA.urls.clash) + '&name=' + encName;
  document.getElementById('clashAndBtn').href = clashScheme;
  document.getElementById('clashPcBtn').href = clashScheme;
  document.getElementById('stashBtn').href = 'stash://install-config?url=' + encodeURIComponent(DATA.urls.stash) + '&name=' + encName;
  document.getElementById('srStep1').href = 'shadowrocket://add/sub://' + b64Url(DATA.urls.srNodes) + '?remark=' + encName;
  document.getElementById('srStep2').href = 'shadowrocket://config/add/' + DATA.urls.srConf;
  const sbScheme = 'sing-box://import-remote-profile?url=' + encodeURIComponent(DATA.urls.singbox) + '#' + encName;
  document.getElementById('sbIosBtn').href = sbScheme;
  document.getElementById('sbAndBtn').href = sbScheme;
  document.getElementById('sbPcBtn').href = sbScheme;

  const ua = navigator.userAgent || '';
  if(/MicroMessenger|QQ\//i.test(ua)){
    document.getElementById('wxTip').style.display = 'block';
  }
  if(/iPhone|iPad|iPod/i.test(ua)) setTab('ios');
  else if(/Android/i.test(ua)) setTab('android');
  else setTab('pc');
})();
</script>
</body>
</html>"""
