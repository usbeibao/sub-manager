# 星枢 · Sub-Manager

![Version](https://img.shields.io/badge/%E6%98%9F%E6%9E%A2%20%C2%B7%20Sub--Manager-Cinema%20Glass%20v3.4-10b981)
![Stack](https://img.shields.io/badge/Python%203.12-Flask%20%7C%20SQLite%20WAL%20%7C%20Vue%203-0ea5e9)
![Tests](https://img.shields.io/badge/Offline%20Tests-36%20Passed-10b981)

自建节点集中编排与多客户端纯净订阅分发中心。采用**控制面与数据面彻底解耦**架构：中心面板仅负责节点入库、分流模板渲染与令牌鉴权，代理流量由客户端直连各节点服务器。

---

## 一、 核心特性速览

- **全客户端原生适配**：一套节点库自动按协议兼容性渲染 `Clash / Mihomo`、`sing-box / Hiddify`、`Stash`、`Loon`、`Quantumult X`、`Shadowrocket`、`v2rayN / v2rayNG` 配置。
- **零门槛朋友交付页**：纯浏览器访问订阅自动展示响应式引导页（`/sub/<token>/guide`），内置微信/QQ内置浏览器防坑提示、URL Scheme 一键唤起导入及小火箭「节点 + 规则」双步引导，且不消耗拉取计数、不污染客户端 IP 统计。
- **令牌细粒度权限与一键轮换**：支持按具体节点（`node_filter`）、国家地区（`region_filter`）、`Include / Exclude` 正则收窄节点；链接外泄点击「重置」即可秒换随机串并保留原权限备注。
- **模板沙盒校验与时光机回滚**：保存前自动执行静态语法与策略组悬空校验，自动保留最近 10 个历史版本支持一键预览与回滚；严禁共享模板混入私钥凭据。
- **节点机全自动生命周期脚本**：涵盖 Debian 13 初始化、**存量机无损启用 IPv6 双栈 DNS**、`sing-box` 四协议锁版部署（`REALITY` + `Hysteria2` + `TUIC v5` + `SS`）及幂等快照推送。
- **Cinema Glass v3.4 全端体验**：单按钮循环切换 4 套渐变主题（翡翠 / 星海 / 流金 / 霓虹）与亮暗模式、128px 动态 Canvas 棱镜 Favicon、`/api/bootstrap` 单次 Gzip 秒开及移动端 Bottom Sheet 抽屉。

- **个人 / 企业双空间物理硬隔离**：顶栏一键切换 `个人 / 企业` 视图，底层强制校验 `pool` 边界；支持绑定企业专属订阅域名、Excel 花名册批量建号导出 CSV 及 Seafile 客户端免翻墙下载引导页。
- **一人一码、零闪断热更与双层账单**：节点端零依赖 `sub_agent.py` 通过 Xray gRPC 内存热增删用户与路由（全程零重启不闪断在线同事），内置单日超额 `2Mbps` 异步令牌桶软限速（`00:00` 自动恢复）、实时在线真实源 IP 追踪（含办公网 NAT 白名单豁免）及 `/proc/net/dev` 机房月流量账单。
- **小红书多国防穿帮与新协议栈**：企业模板置顶独立 `小红书运营` 锁区策略组（物理剔除直连与香港）；全链路支持 `VLESS + Reality/TLS + XHTTP`（按客户端兼容性自动显隐）、VLESS `xudp`、Hysteria2 UDP 端口跳跃及中心化 L7 域名/IP 黑白名单。

---

## 二、 节点机脚本实操速查（复制即用）

节点端脚本共 6 个核心文件：`menu.sh`、`init.sh`、`reality.sh`、`push_to_sub.sh`、`xray_to_sub.sh`、`common_lib.sh`（首次开荒也可直接用 `bootstrap.sh` 拉取）。

### 1. 已装代理的存量服务器：无损新增 / 修复 IPv6 双栈 DNS（不断流、不重启）

适用于已上线运行 `sing-box` 或 `Xray` 的存量服务器。脚本会自动解锁 `chattr +i`、识别是否运行 `SmartDNS`（自动增量补齐 `[::1]:53` 与 Cloudflare/Google IPv6 上游，异常自动回滚备份；未装 `SmartDNS` 则按网卡双栈状态写入不超过 3 条的合规 `/etc/resolv.conf`），只读检查代理内核 DNS 策略并实测 `AAAA` 解析：

```bash
# 方式 A：命令行一键直达（零交互、不改 SSH、不碰防火墙、不重启进程）
bash init.sh --ipv6-dns

# 方式 B：通过交互管理菜单选择「无损启用/修复 IPv6 双栈 DNS (存量机热更)」
bash menu.sh
```

执行完毕后的手动抽检命令与代理内核双栈提示：

```bash
# 1. 验证本机 AAAA 解析与公网 IPv6 出站连通性
dig +short AAAA www.cloudflare.com
curl -6 -I -sS --max-time 5 https://www.cloudflare.com | head -n 1

# 2. 若需让代理内核对特定流媒体优先或允许走 IPv6 出站：
# - sing-box (/etc/sing-box/config.json): 检查 dns.strategy，勿全局锁死 "ipv4_only"，可用 "prefer_ipv4"
# - Xray (/usr/local/etc/xray/config.json): routing.domainStrategy 保持 "AsIs" 或 "IPIfNonMatch"
```

---

### 2. 新购 VPS 开荒：系统初始化与四协议部署

#### (1) 交互菜单一键编排（推荐）
将节点脚本放到节点机同一目录（如 `/root/sub-scripts`），运行菜单按提示完成初始化、装代理与推送到面板：

```bash
chmod +x *.sh
bash menu.sh
```

#### (2) 命令行分步执行（适合自动化或精细控制）

```bash
# 第一步：Debian 13 系统初始化（安全校验拉取 GitHub 公钥成功才禁密码登录；自动安装 Fail2Ban + nftables + 双栈 SmartDNS）
# 默认 SSH 端口为 38658，可通过 SSH_PORT 覆盖；传 NO_REBOOT=1 可暂缓重启
SSH_PORT=38658 bash init.sh <github_username> <new_sudo_user>

# 第二步：部署 sing-box 四协议节点（REALITY + Hysteria2 + TUIC v5 + SS + ACME 自动证书）
# 默认锁定稳定版 v1.13.13（防上游配置破坏性变更）；如需指定或追新可传 SINGBOX_VERSION
bash reality.sh
# SINGBOX_VERSION=latest bash reality.sh
```

> **安全组放行提醒**：新机改完 SSH 端口或跑完 `reality.sh` 后，务必确认云厂商后台安全组已放行对应 `SSH_PORT`（TCP）、`REALITY_PORT`（TCP）、`HY2_PORT`（UDP）与 `TUIC_PORT`（UDP）。

---

### 3. 存量节点机：更新脚本与推送认领 `source_id`

节点的面板地址与凭据保存在节点机脚本同目录的 `.node-env` 中（升级脚本时**保留原 `.node-env`** 即可）：

```bash
# .node-env 关键变量示例（首次跑脚本交互填入后自动保存，权限 600）
SUB_URL="https://sub.example.com"
PUSH_TOKEN="<在面板顶部「部署密钥」弹窗复制>"
NODE_NAME="dmit-tokyo-3"
NODE_REGION="jp"
```

按节点机运行的代理内核执行对应推送脚本：

```bash
# A. 运行 sing-box 的节点机（快照同步 4 协议节点入库）
bash push_to_sub.sh

# B. 运行 Xray 的存量节点机（自动扫描本机全部 REALITY / VMess / VLESS / Trojan 入站并推送）
bash xray_to_sub.sh
```

> **⚠️ 存量多端口 Xray 机器首次升级避坑**：若同一台机器相同 IP 上有多个同协议不同端口节点（如 3 个不同端口的 `reality`），首次替换新版 6 件套脚本时，**请务必在端口未改动的状态下先执行一次 `bash xray_to_sub.sh`**，让面板按 `(server, port, type)` 唯一无损认领并绑上 `source_id`；绑定完成后，后续再改端口就能自动按 `source_id + source_key` 追踪更新，不会触发 `409 SyncConflict`。

---

## 三、 多客户端订阅路由与参数速查

假设订阅根地址为 `https://sub.example.com/sub/<TOKEN>`：

| 用途 / 客户端 | 推荐干净路由（无问号） | 等价查询参数路由 | 协议与行为说明 |
| :--- | :--- | :--- | :--- |
| **朋友自适应交付页** | `/sub/<TOKEN>/guide` | `/sub/<TOKEN>`（纯浏览器打开） | 自动识别 iOS / Android / PC 展示一键导入按钮，不计入拉取次数 |
| **Clash Verge / Mihomo** | `/sub/<TOKEN>/clash.yaml` | `?target=clash` | 完整分流配置（全协议 + 10 国分组 + 手动选节点组） |
| **sing-box / Hiddify** | `/sub/<TOKEN>/singbox.json` | `?target=singbox` | `sing-box 1.11+` 原生 JSON 配置（`.srs` 规则集） |
| **Stash / Clash 旧核** | `/sub/<TOKEN>/stash.yaml` | `?target=stash` / `clash-classic` | 自动将动态正则组展开为静态节点名列表 |
| **Loon** | `/sub/<TOKEN>/loon.lcf` | `?target=loon` | 完整配置（需在 Loon「配置 → 从 URL 下载配置」导入） |
| **Quantumult X** | `/sub/<TOKEN>/quanx.conf` | `?target=quanx` | 完整配置（自动过滤不支持的 Hy2 / TUIC） |
| **Shadowrocket 规则** | `/sub/<TOKEN>/shadowrocket.conf` | `?target=shadowrocket-conf` | 小火箭分流规则配置（配合节点列表两步导入） |
| **Shadowrocket 节点** | `/sub/<TOKEN>/nodes.txt` | `?target=shadowrocket` | 小火箭全协议节点订阅 |
| **v2rayN / v2rayNG** | — | `?target=v2ray` | 标准 Base64 通用节点订阅（自动过滤 Hy2 / TUIC） |

**URL 临时筛选参数（可叠加在任意订阅链接后）**：
- `&include=日本|香港`：仅保留名称匹配正则的节点
- `&exclude=备用|SS`：剔除名称匹配正则的节点
- `&raw=1`：强制在浏览器中直接查看原始纯文本配置（跳过引导页）

---

## 四、 中心面板部署、日常运维与灾备恢复

### 1. 环境变量配置（`/opt/sub-manager/.env`）

```ini
ADMIN_PASSWORD=<强管理员密码>
SECRET_KEY=<随机64位Hex密钥>
PUSH_TOKEN=<节点机推送专用Token>
REPORT_TOKEN=<只读巡检摘要接口Token>
COOKIE_SECURE=1
TRUST_PROXY=2
GDRIVE_DIR=/opt/siftminsk_gdrive/sub-manager-backups
CF_API_TOKEN=<Cloudflare_DNS_API_Token_可选>
```

### 2. 标准热更新与全套离线回归测试

测试通过只读挂载在临时容器内运行，完全隔离宿主机 `data/sub.db` 生产数据库：

```bash
cd /opt/sub-manager

# 1. 校验全部 Shell 脚本语法
for sh in init.sh menu.sh reality.sh common_lib.sh push_to_sub.sh xray_to_sub.sh backup_db.sh restore.sh bootstrap.sh; do
  bash -n "$sh"
done

# 2. 运行全量 36 项离线回归单元测试
docker run --rm -v /opt/sub-manager:/src:ro sub-manager-sub-manager:latest \
  python /src/tests/test_reliability.py

# 3. 无感热重建上线并核验健康检查
docker compose up -d --build
curl -s http://127.0.0.1:8090/api/health
```

### 3. 数据库一致性快照备份与离线恢复

> **红线**：生产库启用了 SQLite WAL 模式，**严禁直接 `cp data/sub.db`**，必须使用内置的 Online Backup API 脚本。

```bash
# 手动触发一次在线快照备份（本地 backups/ 与云盘挂载目录各保留最新 14 份 .db.gz）
# 退出码: 0 = 本地+异地云盘双成功；2 = 本地成功但云盘未挂载跳过
/bin/bash /opt/sub-manager/backup_db.sh

# 宿主机 Crontab 每日凌晨 03:00 自动备份参考
# 0 3 * * * /bin/bash /opt/sub-manager/backup_db.sh >> /var/log/sub-manager-backup.log 2>&1

# 灾难离线恢复（自动停容器 → 备份当前现场 → 校验完整性并原子替换 → 重启并探活，失败自动回滚）
RESTORE_DB=/opt/sub-manager/backups/sub-manager-YYYYMMDD-HHMMSS.db.gz bash /opt/sub-manager/restore.sh
```

### 4. 外部监控与早报摘要接口

```bash
# 容器存活与数据库可读性探针
curl -s http://127.0.0.1:8090/api/health

# 只读运维摘要（可供外部 TG 早报读取即将到期令牌、IP 超限与节点统计）
curl -s -H "X-Report-Token: <REPORT_TOKEN>" http://127.0.0.1:8090/api/report
```
---

## 五、 企业 Xray 节点动态接管速查（`sub_agent.py` v3.4）

`sub_agent.py` 为纯 Python 3.11+ 标准库单文件守护进程（零第三方依赖），支持存量 `xray` / `xray-new` 实例无损接管、gRPC 内存级零断流热更新、单人令牌桶限速、物理网卡机房计流及一键卸载还原。

### 1. 首次接管与预检流程

```bash
# 1. 从中心机分发脚本至目标节点机
scp /opt/sub-manager/sub_agent.py root@<节点IP>:/usr/local/bin/sub_agent.py
chmod 755 /usr/local/bin/sub_agent.py

# 2. 生成配置模板并填入 SUB_API 与 PUSH_TOKEN（权限自动锁为 600）
python3 /usr/local/bin/sub_agent.py init
nano /etc/sub-agent/agent.env

# 3. 原子更新 Loyalsoldier 增强版 geosite.dat / geoip.dat 规则库
python3 /usr/local/bin/sub_agent.py update-geo

# 4. 只读预检候选配置（不改现网文件） -> 自检并注册 systemd 守护服务
python3 /usr/local/bin/sub_agent.py check
python3 /usr/local/bin/sub_agent.py install
```

### 2. `/etc/sub-agent/agent.env` 核心参数示例

```bash
SUB_API="https://sub-manager.example.com"
PUSH_TOKEN="<在面板顶部「部署密钥」弹窗复制>"

NODE_NAME="tff-sjc-1"                 # 节点前缀（同时作为机房月流量统计的主机标识）
NODE_REGION="us"                      # 地区简码: us / hk / au / uk / nz / it / jp / sg 等
SOURCE_ID="tff-sjc-1:xray-new"        # 节点快照同步唯一来源标识
NODE_POOL="corp"                      # 归属空间: corp (企业池) 或 personal (个人池)

XRAY_SERVICE="xray-new"
XRAY_BIN="/usr/local/bin/xray-new"
XRAY_CONFIG="/usr/local/etc/xray-new/config.json"

# 1=保留原配置静态共享 UUID（灰度期存量连接零中断）；全员切换新订阅后改 0 彻底废除旧密钥
KEEP_STATIC_CLIENTS="1"

# 留空自动探测默认路由公网网卡（如 ens18）；单机多实例时仅主实例设 REPORT_NIC="1"
NIC_INTERFACE=""
REPORT_NIC="1"
```

### 3. 日常运维与新协议扩展口令

```bash
# 查看运行状态、gRPC 零断流热更支持情况、已同步员工数与当前软限速名单
python3 /usr/local/bin/sub_agent.py status

# 复用本机现有 Reality 密钥对，一键新增 VLESS + Reality + XHTTP 入站并推送面板
python3 /usr/local/bin/sub_agent.py add-xhttp --port 28615

# 手动立即触发一次流量/在线源 IP 上报与员工配置热同步
python3 /usr/local/bin/sub_agent.py sync

# 一键卸载 sub-agent 并 100% 无损还原接管前的原始 Xray 配置
python3 /usr/local/bin/sub_agent.py rollback

# 附：在 sing-box 节点机上开启 / 关闭 Hysteria2 UDP 端口跳跃（独立 nftables 表持久化）
bash reality.sh --hy2-hop 30000-31000
bash reality.sh --hy2-hop off
```

---

## 六、 企业双空间运维与订阅域名隔离

### 1. 花名册批量建号格式与多端订阅后缀

在面板顶栏切至 **企业** 空间，点击员工列表右上角 **批量导入名单**，支持从 Excel 直接粘贴（逗号或 Tab 分隔）：

```text
# 每行格式：姓名, 部门(可省), 单日配额GB(可省,-1跟随全局/0不限), 小红书默认区(可省,us/uk/nz/it)
张三, 小红书美区组, 15, us
李四, 小红书英区组, 15, uk
王五, 研发部
```

创建后点击 **导出 CSV** 即可下载带 UTF-8-BOM 的交付表（Excel 直开不乱码）。直接将交付页链接发给同事即可自适应四端：

- **一键交付引导页（唯一分发入口）**：`/sub/<token>/guide`
- **Clash Verge / Mihomo**：`/sub/<token>/clash.yaml`
- **Shadowrocket（iOS / Mac 两步导入）**：节点 `/sub/<token>/nodes.txt` + 规则 `/sub/<token>/shadowrocket.conf`
- **sing-box / Stash / Loon / 圈X / v2rayN**：`/singbox.json` · `/stash.yaml` · `/loon.lcf` · `/quanx.conf` · `?target=v2ray`

### 2. 企业专属订阅域名 Nginx 只读隔离反代（推荐）

单独解析一个企业订阅子域名填入面板 `企业策略 -> 企业专属订阅域名`，并在 Nginx 中仅放行 `/sub/` 与 `/vendor/`，彻底向全员隐藏管理后台与个人域名：

```nginx
server {
    listen 443 ssl http2;
    server_name corp-sub.example.com;
    # ssl_certificate / ssl_certificate_key ...

    location ^~ /sub/ {
        proxy_pass http://127.0.0.1:8090;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
    location ^~ /vendor/ {
        proxy_pass http://127.0.0.1:8090;
    }
    location / {
        return 404;
    }
}
```
