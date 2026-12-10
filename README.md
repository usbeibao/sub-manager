# 星枢 · Sub-Manager (v3.4 企业双空间版)

轻量级多租户代理节点集中编排、多客户端纯净订阅分发与节点端动态流控系统。采用 **控制面（Flask + SQLite WAL + Vue 3）** 与 **数据面（零依赖 `sub_agent.py` + `sing-box` / `Xray`）** 解耦架构，在一套面板内实现 **`🏠 个人自用 (personal)`** 与 **`🏢 企业办公 (corp)`** 双空间物理硬隔离。

---

## 一、 核心能力概览

| 模块 | 核心特性 |
| :--- | :--- |
| **双空间硬隔离** | 顶栏一键切换 `个人 / 企业` 空间；底层查询强制校验 `pool` 边界，个人节点物理上不可能下发给企业令牌；支持绑定企业专属订阅域名隐藏管理后台 |
| **全客户端自适应** | 原生生成 **Clash Verge (Mihomo)**、**Shadowrocket (iOS / Apple Silicon Mac)**、**sing-box (1.11+ `.srs`)**、**Stash / 老核 Clash**、**Loon**、**Quantumult X**、**v2rayN / v2rayNG**；浏览器访问自动渲染四端接入引导页 |
| **XHTTP 与端口跳跃** | 支持 `VLESS + Reality + XHTTP` 与 `VLESS + XHTTP + TLS (CDN 保底)`，自动向不支持 XHTTP 的客户端隐藏防导入报错；VLESS 默认开启 `xudp`；支持 Hysteria2 UDP 端口跳跃 (`mport`) |
| **小红书多国防穿帮** | 企业模板默认主走 **美国**，次选港/澳；置顶独立 `📕 小红书运营` 策略组（默认美区，支持英/新/意等合规白名单动态扩展、空地区组自动裁剪，物理剔除 `DIRECT` 与香港，无合规节点时锁死 `REJECT`） |
| **一人一码与零闪断热更** | 企业员工自动分配唯一 `client_uuid` 与派生密码；`sub_agent.py` 通过 Xray gRPC (`HandlerService` + `RoutingService`) **内存级零重启热增删用户、切换限速与路由规则**，离职禁用 60 秒踢下线且不闪断其他在线同事 |
| **双层流量账单与软限速** | ① **员工日配额**：超单日高速配额（默认 `5 GB`）自动切入本机异步令牌桶单人软限速（默认 `2 Mbps`，不连坐同办公室共享公网 IP 同事，固定 `UTC+08:00` 00:00 自动恢复），支持近 30 天流量排行；<br>② **机房月流量**：每 60 秒采样 `/proc/net/dev` 物理网卡收发增量，支持 1~31 号账单日、三种计费方向与中途额度校准 |
| **在线源 IP 与 L7 黑白名单** | 基于 `statsUserOnline` 实时追踪在线人数与**真实连接代理的源 IP**（防私发本地配置文件外泄，支持公司办公室公网 NAT 白名单豁免）；中心化管理 BT/测速/游戏/系统更新/SMTP/成人站点拦截、目标 IP 黑名单及**防误开全局模式大陆回国流量（自动置顶豁免小红书）** |
| **零客服交付与批量运维** | 支持 Excel 花名册一键批量建号、导出 UTF-8-BOM CSV 交付表、未激活/在线状态快捷筛选；交付页内置 **Seafile 网盘客户端免翻墙直链下载卡片**（含提取码一键复制） |

---

## 二、 中心面板部署与配置 (`oracle-osaka-1`)

### 1. 环境变量 (`.env`)
~~ini
# 首次启动初始化管理员密码（面板修改密码后以数据库为准）
ADMIN_PASSWORD=your-strong-admin-password
# 节点机推送与 sub_agent 鉴权密钥
PUSH_TOKEN=your-random-push-token
# 外部监控日报 (/api/report) 只读密钥
REPORT_TOKEN=your-random-report-token
# HTTPS 反代后设为 1；双层反代 (Cloudflare + Nginx) 透传真实 IP 跳数设为 2
COOKIE_SECURE=1
TRUST_PROXY=2
# 可选：节点域名模式自动维护 Cloudflare DNS A 记录（灰云 DNS Only）
CF_API_TOKEN=
CF_ZONE_ID=
~~

### 2. 常用运维命令
~~bash
cd /opt/sub-manager

# 构建并运行全量 36 项离线回归单测（隔离环境，不触碰生产库）
docker compose build
docker run --rm -v /opt/sub-manager:/src:ro sub-manager-sub-manager:latest \
  python /src/tests/test_reliability.py

# 启动 / 热更新容器并探活
docker compose up -d
curl -s http://127.0.0.1:8090/api/health
~~

### 3. 推荐：企业专属订阅域名 Nginx 只读隔离反代
为避免向全公司暴露管理面板入口，建议为企业空间单独解析一个订阅子域名（填入面板 `⚙️ 企业策略 → 企业专属订阅域名`），并在 Nginx 中**仅放行 `/sub/` 与 `/vendor/` 静态依赖**：
~~nginx
server {
    listen 443 ssl http2;
    server_name sub-corp.example.com;
    # ssl_certificate ...

    # 仅允许访问员工订阅与交付引导页静态二维码库，彻底屏蔽管理后台与 /api/*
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
~~

---

## 三、 订阅出口路由速查

假设员工/个人令牌为 `<TOKEN>`：

| 用途 / 客户端 | 订阅 URL 格式 | 说明 |
| :--- | :--- | :--- |
| **一键交付引导页** | `https://域名/sub/<TOKEN>/guide` | **直接发这一条给同事即可**（纯浏览器访问 `/sub/<TOKEN>` 亦会自动跳转引导页，不扣拉取计数） |
| **Clash Verge / Mihomo** | `https://域名/sub/<TOKEN>/clash.yaml` | 含完整分流策略组、XHTTP、Hy2 端口跳跃与 `xudp` |
| **Shadowrocket (两步导入)** | 节点：`https://域名/sub/<TOKEN>/nodes.txt`<br>规则：`https://域名/sub/<TOKEN>/shadowrocket.conf` | iPhone / iPad / Apple Silicon Mac 通用；引导页支持一键唤起导入 |
| **sing-box / Hiddify** | `https://域名/sub/<TOKEN>/singbox.json` | sing-box 1.11+ 现代路由配置（自动隐藏 XHTTP 节点防报错） |
| **Stash / 老核 Clash** | `https://域名/sub/<TOKEN>/stash.yaml` | 自动展开 `include-all` 动态分组并清理空组引用 |
| **Loon / Quantumult X** | `/sub/<TOKEN>/loon.lcf` · `/sub/<TOKEN>/quanx.conf` | 完整远程配置导入 |
| **v2rayN / v2rayNG** | `https://域名/sub/<TOKEN>?target=v2ray` | 标准 Base64 纯节点订阅（不含服务端分流规则） |

> **临时正则过滤参数**：任意订阅 URL 后可追加 `&include=美国|香港&exclude=备用` 临时收窄输出节点。

---

## 四、 企业办公空间 (`🏢 企业`) 运维指南

1. **全局策略配置 (`⚙️ 企业策略`)**：
   * **配额与风控**：设置默认单日高速配额（如 `5 GB`，填 `0` 不限）、超额软限速带宽（如 `2mbps`）、每日重置时区（默认 `+08:00`）、24h 非办公网活跃 IP 上限及公司办公室公网 IP 白名单（如 `111.9.33.25/32, 183.220.89.162/32`）。
   * **🛡 路由黑白名单**：一键勾选封禁 BT/迅雷、测速站、游戏平台、系统自动更新、SMTP 垃圾邮件端口、成人站点及「防误开全局模式大陆回国流量（已自动豁免小红书域名）」；支持自定义屏蔽域名/`geosite:`、目标 IP/CIDR 黑名单（替代传统网卡 `deny_ips`）与最高优先级白名单。
   * **Seafile 客户端下载**：按 `Windows / macOS / iOS / Android` 填入公司网盘安装包直链与提取码，员工打开交付页即在首屏置顶展示。
2. **花名册批量发卡 (`📥 批量导入名单` & `📤 导出 CSV`)**：
   * 支持从 Excel 直接粘贴（逗号或 Tab 分隔），每行格式：
     `姓名, 部门(可省), 单日配额GB(可省,-1跟随全局/0不限), 小红书默认区(可省,如 us/uk/nz/it)`
   * 示例：`张三,小红书美区组,15,us` 或 `李四,研发部`。创建后点击 **导出 CSV**（自带 UTF-8-BOM，Windows Excel 双击不乱码）即可按表分发交付链接。
3. **机房月流量账单 (`🖥 机房流量`)**：
   * 一键纳管节点服务器，设置每月账单重置日（`1~31` 号）、月流量包额度（GB）、机房计费口径（`双向合计` / `仅计出站` / `单向取大`）及预警百分比；中途接入可填「校准本周期当前已用 GB」与机房后台对齐。

---

## 五、 节点机接入手册

### 场景 A：存量 Xray / `xray-new` 节点动态接管 (`sub_agent.py` v3.4)

零第三方依赖（纯 Python 3.11+ 标准库），支持一人一码热同步、个人流量账单、单人令牌桶限速、物理网卡计流与一键无损回滚。

#### 1. 部署步骤
~~bash
# 1. 从中心机拷贝脚本至目标节点机
scp /opt/sub-manager/sub_agent.py root@节点IP:/usr/local/bin/sub_agent.py
chmod 755 /usr/local/bin/sub_agent.py

# 2. 在目标节点机初始化并编辑配置
python3 /usr/local/bin/sub_agent.py init
nano /etc/sub-agent/agent.env

# 3. (推荐) 原子更新 Loyalsoldier 增强版 geosite.dat / geoip.dat
python3 /usr/local/bin/sub_agent.py update-geo

# 4. 只读预检候选配置 -> 自检并安装开机自启守护服务
python3 /usr/local/bin/sub_agent.py check
python3 /usr/local/bin/sub_agent.py install
~~

#### 2. `/etc/sub-agent/agent.env` 关键参数说明
| 参数 | 默认值 / 示例 | 说明 |
| :--- | :--- | :--- |
| `SUB_API` / `PUSH_TOKEN` | `https://...` | 中心面板地址与顶栏「部署密钥」 |
| `NODE_NAME` / `NODE_REGION` | `tff-sjc-1` / `us` | 节点名称前缀（同时作为机房月流量主机标识）与地区代码 (`us/hk/au/uk/nz/it` 等) |
| `NODE_DOMAIN` | 空 | 留空自动探测公网 IPv4；填域名则以该域名注册节点 |
| `SOURCE_ID` / `NODE_POOL` | `tff-sjc-1:xray-new` / `corp` | 节点原子同步来源标识与归属空间 (`corp` 或 `personal`) |
| `XRAY_SERVICE` / `XRAY_BIN` | `xray-new` | 受管 systemd 服务名与 Xray 二进制路径 |
| `XRAY_CONFIG` | `/usr/local/etc/xray-new/config.json` | 受管 Xray JSON 配置文件路径 |
| `KEEP_STATIC_CLIENTS` | `1` | **`1`=保留原配置静态共享 UUID（平滑灰度过渡不断流）**；全员迁入新订阅后改 `0` 即彻底废除旧共享密钥 |
| `NIC_INTERFACE` / `REPORT_NIC` | `""` / `1` | 留空自动识别默认路由公网网卡（如 `ens18`）；单机跑多个 Agent 实例时仅主实例设 `REPORT_NIC="1"` |
| `API_PORT` / `SHAPER_PORT` | `10085` / `10086` | 仅绑 `127.0.0.1` 的 Xray gRPC 统计口与本地异步令牌桶限速网关端口 |

#### 3. `sub_agent.py` 子命令全表
~~bash
python3 /usr/local/bin/sub_agent.py status                  # 查看服务、热更新能力、同步人数与当前软限速名单
python3 /usr/local/bin/sub_agent.py check                   # 只读拉取面板配置并调用 xray run -test 预检
python3 /usr/local/bin/sub_agent.py sync                    # 立即手动触发一次流量上报与用户/规则热同步
python3 /usr/local/bin/sub_agent.py push-nodes              # 重新提取本机对外入站并同步至面板节点池
python3 /usr/local/bin/sub_agent.py add-xhttp --port 28615  # 复用本机现有 Reality 密钥对一键新增 Reality+XHTTP 入站
python3 /usr/local/bin/sub_agent.py update-geo              # 原子更新 geosite.dat / geoip.dat 并平滑重载
python3 /usr/local/bin/sub_agent.py selftest                # 在本地回环运行 3 并发令牌桶限速精度自检
python3 /usr/local/bin/sub_agent.py rollback                # 停用卸载 sub-agent 并 100% 还原接管前的原始 Xray 配置
~~

---

### 场景 B：新购服务器 `sing-box` 四协议一键部署 (`menu.sh` / `reality.sh`)

~~bash
# 交互式菜单部署 (支持 REALITY + Hysteria2 + TUIC + Shadowsocks + 自动推送面板)
bash menu.sh

# 为 Hysteria2 开启 / 关闭 UDP 端口跳跃 (独立 nftables 表持久化重定向，抗运营商晚高峰 UDP QoS)
bash reality.sh --hy2-hop 30000-31000
bash reality.sh --hy2-hop off

# 手动推送节点至指定空间 (默认 personal；传 NODE_POOL=corp 推入企业池)
NODE_POOL=corp SUB_API="https://..." PUSH_TOKEN="..." bash push_to_sub.sh
~~

### 场景 C：不装 Agent，仅单次提取现有 Xray 静态节点入库
~~bash
NODE_POOL=corp NODE_REGION=hk NODE_NAME="tff-hk-1" \
  SUB_API="https://..." PUSH_TOKEN="..." \
  XRAY_CONFIG="/usr/local/etc/xray/config.json" bash xray_to_sub.sh
~~

---

## 六、 监控接口、数据备份与灾难恢复

* **外部探活与 Telegram 早报对接**：
  * `GET /api/health`（免鉴权）：返回 `200` 及 `{"status":"ok","db":"ok","config_ok":true}`，环境变量漂移或 DB 异常返回 `503`。
  * `GET /api/report`（Header `Authorization: Bearer <REPORT_TOKEN>`）：返回令牌到期、24h IP 超限及**机房月流量超阈值预警**的一句话 `summary` 与明细 JSON。
* **数据库一致性快照与安全恢复**：
  * **定时/手动备份**：宿主机执行 `/bin/bash /opt/sub-manager/backup_db.sh`（或面板点击 `数据备份 → 下载快照`），基于 SQLite Online Backup API 热备，不锁库、无 `-wal` 残留。
  * **离线安全恢复**：面板上传 `.db` 仅做完整性与表结构预检暂存（绝不直接覆盖现网库）；确认无误后在宿主机执行 `RESTORE_DB=/opt/sub-manager/data/restore-pending-xxx.db bash /opt/sub-manager/restore.sh`，支持健康检查失败自动回滚。
