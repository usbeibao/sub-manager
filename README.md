# sub-manager

轻量、克制的自建节点集中管理与多客户端订阅分发面板。专为个人与小圈子朋友分享设计，控制面与数据面彻底解耦——中心面板仅负责配置生成与订阅分发，实际代理流量由客户端直连各节点机。

## 核心特性

- **多协议与多客户端自适应**：原生支持 `VLESS-REALITY`、`Hysteria2`、`TUIC v5`、`VMess`、`VLESS`、`Trojan`、`Shadowsocks`，按客户端能力矩阵自动过滤不兼容协议。
- **纯净分流模板（导入即用）**：内置 Clash (Mihomo)、Loon、Quantumult X、Shadowrocket 专属分流模板，支持策略组自动归类、广告拦截与国内外精准分流；内置安全清洗逻辑，严禁下发任何 CA 私钥字段。
- **精细化 Token 权限控制**：支持按朋友独立签发订阅令牌（随时一键禁用/吊销），支持限定**地区**、**指定节点 (`node_filter`)**、**名称 Include/Exclude 正则**、到期时间与访问 IP 计数观测。
- **幂等原子节点同步**：基于 `source_id` + `source_key` 事务级同步，重推或换端口不丢失面板已有的节点 ID、自定义备注和人工启停状态；支持 Cloudflare DNS（灰云直连）自动创建与更新。
- **高可靠轻量底座**：Flask + Gunicorn + SQLite (WAL) + Vue 3 单页应用（零外部前端 CDN 依赖）；配套 SQLite Backup API 一致性快照、Google Drive 异地备份与离线自校验恢复脚本 (`restore.sh`)。

---

## 客户端与协议支持矩阵

订阅地址格式：`[https://sub.example.com/sub/](https://sub.example.com/sub/)<token>?target=<target>`（不带 `target` 参数时按客户端 `User-Agent` 自动识别）。

| 客户端 | `target` 参数 | REALITY | Hysteria2 | TUIC | VMess / SS / Trojan | 导入方式说明 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Clash Verge / Mihomo** | `clash` | ✓ | ✓ | ✓ | ✓ | 订阅栏直接导入完整配置（含动态正则地区组与规则集） |
| **Clash 旧内核 / Stash** | `clash-classic` / `stash` | ✓ | ✓ | ✓ | ✓ | 自动将动态分组展开为显式节点列表 |
| **Loon** | `loon` | ✓ | ✓ | ✗ | ✓ | 从「配置 → 从 URL 下载配置」导入完整配置 |
| **Quantumult X (圈X)** | `quanx` | ✓ | ✗ | ✗ | ✓ | 从「配置文件 → 下载」导入完整配置 |
| **Shadowrocket (小火箭)** | `shadowrocket` + `shadowrocket-conf` | ✓ | ✓ | ✓ | ✓ | 分两步：① 首页添加节点订阅；② 配置页下载分流规则 |
| **v2rayN / 通用客户端** | `v2ray` | ✓ | ✗ | ✗ | ✓ | 标准 Base64 URI 节点列表 |
| **Clash 纯节点** | `clash-nodes` | ✓ | ✓ | ✓ | ✓ | 最小化节点与地区分组配置 |

### 订阅过滤叠加顺序

所有限制条件按 `AND` 层层收窄：

1. 人工启用且来源有效 (`enabled=1` 且 `source_active=1`)
2. 指定节点 (`node_filter`)
3. 限定地区 (`region_filter`)
4. `Include` 名称正则（URL 参数可临时覆盖默认设置）
5. `Exclude` 名称正则（冲突时 Exclude 优先剔除）
6. 客户端协议支持过滤（无可用节点时返回占位提示节点）

> **Token 状态区分**：Token 过期返回 `HTTP 200` 及“订阅已过期”占位节点提示；Token 禁用或不存在统一返回 `HTTP 404`。

---

## 目录结构

~~text
sub-manager/
├── backend/
│   ├── app.py                 # Flask 入口与全局路由
│   ├── auth.py                # Session / PUSH_TOKEN / REPORT_TOKEN 鉴权与登录限速
│   ├── models.py              # SQLite WAL 模型与自动迁移
│   ├── node_sync.py           # 节点原子同步与历史节点唯一认领逻辑
│   ├── db_tools.py            # SQLite 一致性快照与只读安全校验
│   ├── template_safety.py     # 模板敏感字段（CA 私钥/密码）拦截与清洗
│   ├── cloudflare.py          # Cloudflare A 记录自动维护（强制灰云 DNS Only）
│   ├── api/                   # REST API (nodes / tokens / sub / templates / backup / report)
│   ├── generators/            # 各客户端配置生成器与 URI 解析器
│   └── templates_default/     # 纯净版默认分流模板 (clash / loon / quanx / shadowrocket)
├── frontend/                  # Vue 3 单文件管理后台（本地化静态依赖）
├── menu.sh                    # 节点机交互式总控菜单
├── init.sh                    # 节点机系统初始化（SSH 密钥加固 / Fail2ban / SmartDNS）
├── reality.sh                 # sing-box 四协议一键部署、ACME DNS-01 证书申请与追加模式
├── push_to_sub.sh             # sing-box 节点原子推送脚本
├── xray_to_sub.sh             # 存量 Xray（直连 REALITY + Nginx 前置）配置提取推送脚本
├── common_lib.sh              # 节点机公共函数库（IP/地区探测、推送校验）
├── relay-tool/                # 独立工具：Xray 声明式服务端分流转发配置生成器
├── backup_db.sh               # 宿主机定时一致性备份（本地 + rclone 异地挂载校验）
├── restore.sh                 # 宿主机离线校验与自动回退恢复脚本
└── tests/test_reliability.py  # 离线全链路回归测试套件
~~

---

## 快速部署（中心面板）

### 1. 配置环境变量并启动

~~bash
git clone git@github.com:usbeibao/sub-manager.git /opt/sub-manager
cd /opt/sub-manager

cp .env.example .env
vim .env
# 关键配置项说明：
# ADMIN_PASSWORD=初始管理员强密码
# PUSH_TOKEN=节点机推送鉴权随机串
# REPORT_TOKEN=外部状态巡检鉴权随机串
# COOKIE_SECURE=1        (接入 HTTPS 后开启)
# TRUST_PROXY=2          (前置 Cloudflare + 本机 Nginx 双层反代时设为 2)
# CF_API_TOKEN=cfut_xxx  (可选：节点域名自动解析所需的 CF User API Token)

docker compose up -d --build
~~

容器默认仅绑定宿主机本地 `127.0.0.1:8090`，请通过 Nginx 反向代理或 Cloudflare Tunnel 对外提供 HTTPS 访问。

### 2. 健康检查与状态报告接口

- `GET /api/health`：公开探活端点，校验 SQLite 可读性与关键环境变量（`PUSH_TOKEN` / `REPORT_TOKEN`）是否就绪，不暴露凭据明文。
- `GET /api/report`：携带 `Authorization: Bearer <REPORT_TOKEN>` 访问，返回节点启用统计、即将到期/已过期 Token 与 IP 超限摘要。

---

## 节点机接入指南

将 `menu.sh`、`init.sh`、`reality.sh`、`push_to_sub.sh`、`xray_to_sub.sh`、`common_lib.sh` 上传至节点服务器同目录，运行 `sudo bash menu.sh` 即可打开总控菜单（配置自动持久化至权限 `600` 的 `.node-env`）：

1. **全新机器一键部署 (`sing-box` 四协议)**：

~~bash
SUB_API="[https://sub.example.com](https://sub.example.com)" \
PUSH_TOKEN="你的部署Token" \
CF_API_TOKEN="你的CF_User_Token" \
NODE_REGION="jp" \
NODE_NAME="tokyo-node-1" \
NODE_DOMAIN="jp1.example.com" \
bash reality.sh
~~

2. **存量 sing-box 追加单条 REALITY**：执行 `REALITY_ADD=1 bash reality.sh`（使用独立来源 `merge` 模式推送，不清空主配置）。
3. **存量 Xray 节点提取接入**：执行 `bash xray_to_sub.sh`，自动提取非本地监听的 REALITY 入站与 Nginx Stream 前置的 VMess/VLESS 节点。

> **DNS 保护**：面板删除节点时默认**保留** Cloudflare DNS 记录，避免多端口共用同一域名时误删解析。

---

## 备份、恢复与回归测试

- **定时备份 (`crontab`)**：

~~cron
0 3 * * * /bin/bash /opt/sub-manager/backup_db.sh >> /var/log/sub-manager-backup.log 2>&1
~~

- **离线安全恢复**：面板上传仅做校验暂存，实际恢复在宿主机执行：

~~bash
cd /opt/sub-manager
RESTORE_DB=/opt/sub-manager/backups/sub-manager-YYYYMMDD-HHMMSS.db.gz bash restore.sh
~~

- **运行离线回归测试**（隔离临时目录运行，不触碰生产库与容器）：

~~bash
python3 tests/test_reliability.py
~~
