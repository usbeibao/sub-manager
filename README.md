# 星枢 · Sub-Manager (v3.4)

轻量级多租户代理节点集中编排、多客户端纯净订阅分发与节点端动态流控系统。采用 **控制面（Flask + SQLite WAL + Vue 3）** 与 **数据面（零依赖 `sub_agent.py` + Xray / sing-box）** 解耦架构，在单套服务内实现 **个人自用 (`personal`)** 与 **企业办公 (`corp`)** 双空间物理硬隔离。

## 目录

- [一、架构与核心特性](#一架构与核心特性)
- [二、仓库目录结构](#二仓库目录结构)
- [三、中心面板部署](#三中心面板部署)
- [四、订阅路由速查](#四订阅路由速查)
- [五、企业空间后台操作指南](#五企业空间后台操作指南)
- [六、节点服务器接入指南](#六节点服务器接入指南)
- [七、监控接口、备份与恢复](#七监控接口备份与恢复)

---

## 一、架构与核心特性

```text
+-----------------------------------------------------------------------+
|                    Sub-Manager 控制面 (Flask + SQLite)                 |
|   [个人空间 personal] <--- 物理硬隔离 ---> [企业空间 corp + 策略中心]   |
+------------------+-----------------------------------+----------------+
                   | /sub/<TOKEN>/*                    | /api/agent/*
                   v                                   v
     +---------------------------+       +------------------------------+
     | 四端自适应引导页 & 订阅分发 |       | 节点端守护 sub_agent.py v3.4  |
     | - Clash Verge / Mihomo    |       | - Xray gRPC 内存零闪断热更新   |
     | - Shadowrocket (iOS/Mac)  |       | - statsUserOnline 真实源 IP  |
     | - sing-box / Stash / Loon |       | - 本地令牌桶单人 2Mbps 软限速 |
     | - 圈X / v2rayN / Seafile  |       | - /proc/net/dev 机房月流量    |
     +---------------------------+       +------------------------------+
```

- **双空间物理隔离**：顶栏一键切换 `个人 / 企业` 视图，底层查询强制校验 `pool` 边界，个人节点绝不下发给企业令牌；支持配置企业专属订阅子域名隐藏管理后台。
- **全客户端与新协议自适应**：支持 `VLESS + Reality + XHTTP`、`VLESS + XHTTP + TLS (CDN 保底)`、VLESS `xudp` 多路复用与 Hysteria2 UDP 端口跳跃（`mport`）；自动向不支持 XHTTP 的客户端隐藏对应节点，避免客户端导入报错。
- **小红书多国防穿帮分流**：企业模板默认主走美国、次选港澳；置顶独立 `小红书运营` 策略组（默认锁美区，支持英/新/意等合规白名单动态点亮与空组自动裁剪，物理剔除 `DIRECT` 与香港，无合规节点时锁死 `REJECT`）。
- **一人一码与零闪断热更新**：每位员工自动分配独立 `client_uuid`；`sub_agent.py` 通过 Xray gRPC（`HandlerService` + `RoutingService`）在内存中热增删用户、切换限速出站与路由规则，员工入离职或配额变更全程零重启、不闪断在线同事。
- **双层流量账单与单人软限速**：
  - **员工日配额**：超出单日高速配额（默认 `5 GB`）后自动切入节点本地异步令牌桶限速（默认 `2 Mbps`，不连坐同办公室共享公网 IP 同事，按 `UTC+08:00` 每日 `00:00` 自动恢复），内置近 30 天流量排行榜。
  - **机房月流量**：每 60 秒读取 `/proc/net/dev` 公网网卡增量，支持自定义每月 1~31 号账单日、三种计费方向与中途额度校准。
- **真实源 IP 追踪与 L7 黑白名单**：采样 Xray 内存连接表追踪实时在线状态与真实客户端源 IP（私发本地配置文件亦可识别，支持办公室公网 NAT 白名单豁免）；中心化下发 BT/测速/游戏/系统更新/SMTP/目标 IP 封禁，以及**防误开全局模式大陆回国流量拦截（自动置顶豁免小红书全系域名）**。

---

## 二、仓库目录结构

```text
/opt/sub-manager
├── backend/               # Flask 控制面后端、多端订阅生成器与默认分流模板
├── frontend/              # Vue 3 单页管理控制台源码 (Cinema Glass UI)
├── tests/                 # 36 项全链路离线回归测试套件 (test_reliability.py)
├── sub_agent.py           # 节点端零依赖守护进程 (一人一码/热更新/限速/网卡计流)
├── menu.sh                # 新服务器 sing-box 四协议交互式部署菜单
├── reality.sh             # sing-box 核心安装、证书签发与 --hy2-hop 端口跳跃脚本
├── push_to_sub.sh         # sing-box 节点原子同步至面板脚本
├── xray_to_sub.sh         # 存量静态 Xray 节点单次提取同步脚本
├── backup_db.sh           # SQLite 在线一致性热备份脚本
└── restore.sh             # 备份文件预检与带回滚保护的停服恢复脚本
```

---

## 三、中心面板部署

### 1. 环境变量 (`.env`)

```ini
# 首次启动初始化管理员密码（面板内修改密码后以数据库为准）
ADMIN_PASSWORD=your-strong-admin-password

# 节点推送脚本与 sub_agent.py 通信鉴权密钥
PUSH_TOKEN=your-random-push-token

# 外部监控日报接口 (/api/report) 只读密钥
REPORT_TOKEN=your-random-report-token

# 启用 HTTPS 反代后设为 1；Cloudflare + Nginx 双层反代设为 2 以获取真实客户端 IP
COOKIE_SECURE=1
TRUST_PROXY=2

# 可选：节点使用域名接入时自动维护 Cloudflare DNS A 记录（灰云 DNS Only）
CF_API_TOKEN=
CF_ZONE_ID=
```

### 2. 构建、单测与启动

```bash
cd /opt/sub-manager

# 1. 构建镜像并运行 36 项离线回归测试（临时容器隔离运行，不触碰现网 data/ 数据库）
docker compose build
docker run --rm -v /opt/sub-manager:/src:ro sub-manager-sub-manager:latest \
  python /src/tests/test_reliability.py

# 2. 启动或热更新上线并检查健康状态
docker compose up -d
curl -s http://127.0.0.1:8090/api/health
```

### 3. 企业专属订阅域名 Nginx 隔离反代（推荐）

为避免向全员暴露管理后台，建议单独解析一个企业订阅子域名（填入面板 `企业策略 -> 企业专属订阅域名`），在 Nginx 仅放行 `/sub/` 与 `/vendor/`：

```nginx
server {
    listen 443 ssl http2;
    server_name sub-corp.example.com;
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

---

## 四、订阅路由速查

所有客户端出口均基于统一前缀 `https://<域名>/sub/<TOKEN>`，支持在 URL 末尾追加 `?include=美国|香港&exclude=备用` 临时过滤节点：

| 客户端 / 场景 | 路径后缀 | 输出说明 |
| :--- | :--- | :--- |
| **一键交付引导页** | `/guide` | **直接发给同事的唯一链接**（浏览器直接访问根路径亦自动展示引导页） |
| **Clash Verge / Mihomo** | `/clash.yaml` | 完整策略组配置，含 XHTTP、Hy2 端口跳跃与 VLESS `xudp` |
| **Shadowrocket 节点** | `/nodes.txt` | 小火箭第一步节点订阅（iPhone / iPad / Apple Silicon Mac 通用） |
| **Shadowrocket 规则** | `/shadowrocket.conf` | 小火箭第二步办公与小红书分流规则配置 |
| **sing-box / Hiddify** | `/singbox.json` | sing-box 1.11+ `.srs` 规则集配置（自动过滤 XHTTP 节点） |
| **Stash / 老核 Clash** | `/stash.yaml` | 自动展开动态分组并清理空策略组的兼容配置 |
| **Loon / Quantumult X** | `/loon.lcf` · `/quanx.conf` | iOS 完整远程分流配置 |
| **v2rayN / v2rayNG** | `?target=v2ray` | 标准 Base64 纯节点列表（不含服务端分流策略组） |

---

## 五、企业空间后台操作指南

### 1. 全局策略、黑白名单与 Seafile 分发

切至面板顶栏 **企业** 空间，点击 **企业策略**：

- **配额与风控**：配置默认单日高速配额（如 `5 GB`，填 `0` 不限）、超额软限速（如 `2mbps`）、每日重置时区（默认 `+08:00`）、24h 外部活跃 IP 上限，以及**公司办公室公网 IP 白名单**（如 `111.9.33.25/32, 183.220.89.162/32`，免计入员工多设备外泄告警）。
- **路由黑白名单**：支持一键封禁 BT/迅雷、测速刷流站、游戏平台、系统自动更新、SMTP 端口、成人站点，以及开启**防误开全局模式大陆回国流量**；支持按行填入自定义屏蔽域名/`geosite:`、目标 IP/CIDR 黑名单与置顶白名单。
- **Seafile 客户端下载**：按 `Windows / macOS / iOS / Android` 填入内网或 Seafile 网盘安装包直链与提取码，员工打开交付页时自动置顶展示免翻墙下载卡片。

### 2. 花名册批量发卡与 CSV 导出

点击员工面板右上角 **批量导入名单**，支持直接从 Excel 复制粘贴（逗号或 Tab 分隔），每行一位员工：

```text
# 格式：姓名, 部门(可省), 单日配额GB(可省,-1跟随全局/0不限), 小红书默认区(可省,us/uk/nz/it)
张三, 小红书美区组, 15, us
李四, 小红书英区组, 15, uk
王五, 市场部
赵六, 研发部
```

创建完成后点击 **导出 CSV**，即可下载带 UTF-8-BOM 的交付总表（Windows Excel 双击直开不乱码）。员工列表支持按 **全部 / 在线 / 未激活 / 限速或超限** 一键筛选跟进推广进度。

### 3. 服务器机房月流量账单

在顶栏点击 **机房流量**，可将节点服务器纳入月度流量监控：

- 支持设置每月账单重置日（`1~31` 号，小月自动对齐月末）与月流量包上限（GB）；
- 支持切换 **双向合计（网卡入 + 出）**、**仅计出站**、**单向取大** 三种机房计费口径；
- 中途接入的机器可填写 **校准本周期当前已用 (GB)** 与 VPS 服务商后台对齐，跨入下一账单日后校准偏移自动归零。

---

## 六、节点服务器接入指南

### 1. 存量 Xray 节点动态接管 (`sub_agent.py` v3.4)

`sub_agent.py` 为纯 Python 3.11+ 标准库单文件脚本（零第三方依赖），支持无损接管现有 `xray` 或 `xray-new` 实例。

**首次部署流程：**

```bash
# 1. 从中心机上传脚本至目标节点服务器
scp /opt/sub-manager/sub_agent.py root@节点IP:/usr/local/bin/sub_agent.py
chmod 755 /usr/local/bin/sub_agent.py

# 2. 在节点服务器生成配置文件并填入 SUB_API 与 PUSH_TOKEN
python3 /usr/local/bin/sub_agent.py init
nano /etc/sub-agent/agent.env

# 3. 更新 Loyalsoldier 增强版 geosite.dat / geoip.dat 规则库
python3 /usr/local/bin/sub_agent.py update-geo

# 4. 只读预检通过后，自动推送节点入库并注册 systemd 守护服务
python3 /usr/local/bin/sub_agent.py check
python3 /usr/local/bin/sub_agent.py install
```

**`/etc/sub-agent/agent.env` 配置参考：**

```ini
SUB_API="https://sub-panel.example.com"
PUSH_TOKEN="填入面板顶栏「部署密钥」中的 PUSH_TOKEN"

NODE_NAME="tff-sjc-1"
NODE_REGION="us"
NODE_DOMAIN=""
SOURCE_ID="tff-sjc-1:xray-new"
NODE_POOL="corp"

# 留空自动探测默认公网出口网卡 (如 ens18)；单机跑多实例时仅主实例设 REPORT_NIC="1"
NIC_INTERFACE=""
REPORT_NIC="1"

XRAY_SERVICE="xray-new"
XRAY_BIN="/usr/local/bin/xray-new"
XRAY_CONFIG="/usr/local/etc/xray-new/config.json"

# 1=保留原配置中的静态共享 UUID (灰度期老连接不断流)；全员切换新订阅后改 0 彻底废除旧密钥
KEEP_STATIC_CLIENTS="1"

API_PORT="10085"
SHAPER_PORT="10086"
SYNC_INTERVAL="60"
```

**`sub_agent.py` 运维子命令速查：**

| 命令 | 功能说明 |
| :--- | :--- |
| `sub_agent.py status` | 查看守护进程状态、gRPC 零断流热更新支持情况、已同步员工数与当前限速名单 |
| `sub_agent.py check` | 只读拉取面板配置并调用 `xray run -test` 校验候选配置，不修改现网文件 |
| `sub_agent.py sync` | 立即执行一次流量/在线 IP 上报与员工/路由规则热同步 |
| `sub_agent.py push-nodes` | 重新扫描本机公网入站并原子同步至面板节点池 |
| `sub_agent.py add-xhttp --port 28615` | 复用本机现有 Reality 密钥对一键开启 `Reality + XHTTP` 入站并推送面板 |
| `sub_agent.py update-geo` | 原子下载更新 `geosite.dat` 与 `geoip.dat` 并平滑重载服务 |
| `sub_agent.py selftest` | 在本地回环执行 3 并发异步令牌桶流控精度自检 |
| `sub_agent.py rollback` | 停用卸载 `sub-agent` 并 100% 还原接管前备份的原始 Xray 配置 |

### 2. 新服务器 `sing-box` 四协议一键部署 (`menu.sh` / `reality.sh`)

```bash
# 交互式部署 REALITY + Hysteria2 + TUIC + Shadowsocks
bash menu.sh

# 为 Hysteria2 开启或关闭 UDP 端口跳跃 (独立 nftables 表持久化重定向)
bash reality.sh --hy2-hop 30000-31000
bash reality.sh --hy2-hop off

# 手动推送节点至指定空间 (默认 personal，设 NODE_POOL=corp 推入企业池)
NODE_POOL=corp SUB_API="https://..." PUSH_TOKEN="..." bash push_to_sub.sh
```

### 3. 仅单次提取现有静态 Xray 节点 (`xray_to_sub.sh`)

适用于暂不部署 `sub_agent.py`、仅需将静态共享 UUID 节点提取入库的机器：

```bash
NODE_POOL=corp NODE_REGION=hk NODE_NAME="tff-hk-1" \
  SUB_API="https://..." PUSH_TOKEN="..." \
  XRAY_CONFIG="/usr/local/etc/xray/config.json" bash xray_to_sub.sh
```

---

## 七、监控接口、备份与恢复

- **健康探活与日报接口**：
  - `GET /api/health`（免鉴权）：正常返回 `200` 及 `{"status":"ok","db":"ok","config_ok":true}`，异常返回 `503`。
  - `GET /api/report`（携带 `Authorization: Bearer <REPORT_TOKEN>`）：输出令牌到期、24h 外部 IP 超限与机房月流量超阈值预警摘要，供 Telegram 早报脚本定时拉取。
- **在线热备份与灾难恢复**：
  - **热备份**：宿主机定时执行 `/bin/bash /opt/sub-manager/backup_db.sh`（或在面板点击 `数据备份 -> 下载快照`），底层调用 SQLite Online Backup API，不锁库、无 `-wal` 脏页。
  - **安全恢复**：面板上传备份 `.db` 仅做完整性校验与暂存；确认无误后在宿主机执行 `RESTORE_DB=/opt/sub-manager/data/restore-pending-xxx.db bash /opt/sub-manager/restore.sh` 完成带自动回滚保护的停服恢复。
