# sub-manager

轻量、克制的自建节点集中管理与多客户端订阅分发面板[cite: 1, 3]。专为个人与小圈子朋友分享设计，控制面与数据面彻底解耦——中心面板仅负责配置生成与订阅分发，实际代理流量由客户端直连各节点机[cite: 1, 3]。

## 核心特性

- **多客户端专款专用**：独立生成 Clash (Mihomo)、Loon、Quantumult X、Shadowrocket、v2rayN 配置，按客户端协议能力自动过滤不兼容节点[cite: 1, 3]。
- **纯净分流模板**：内置四端独立分流模板（自动地区分组、域名级广告拦截、国内外精准分流），并在读写两端强制剥离任何 CA 私钥字段[cite: 1, 3]。
- **独立令牌与细粒度筛选**：按朋友独立签发 Token（可随时禁用吊销），支持限定地区、指定具体节点 (`node_filter`)、名称正则过滤、到期时间与访问 IP 统计[cite: 1, 3]。
- **幂等原子节点同步**：基于 `source_id` + `source_key` 事务同步，节点重推或更换端口保留原有 ID、自定义备注和启停状态，联动维护 Cloudflare 灰云 A 记录[cite: 1, 3]。
- **轻量高可靠底座**：Flask + Gunicorn + SQLite (WAL) + 本地化 Vue 3 单页；自带 SQLite Backup API 在线快照、异地挂载备份与离线自校验恢复[cite: 1, 3]。

## 客户端支持矩阵

订阅地址格式：`[https://sub.example.com/sub/](https://sub.example.com/sub/)<token>?target=<target>`（省略 `target` 时按客户端 `User-Agent` 自动识别）[cite: 3]。

| 客户端 | `target` 参数 | 支持协议 | 导入方式 |
| :--- | :--- | :--- | :--- |
| **Clash Verge / Mihomo** | `clash` | REALITY / Hy2 / TUIC / VMess / SS / Trojan | 订阅栏直接导入完整配置 |
| **sing-box / Hiddify** | `singbox` | REALITY / Hy2 / TUIC / VMess / SS / Trojan | 原生 JSON 配置（SFI/SFA/SFM 一键导入） |
| **Clash 旧核 / Stash** | `clash-classic` / `stash` | 同上 | 自动展开动态分组为显式列表 |
| **Loon** | `loon` | REALITY / Hy2 / VMess / SS / Trojan *(过滤 TUIC)* | 配置 → 从 URL 下载完整配置 |
| **Quantumult X** | `quanx` | REALITY / VMess / SS / Trojan *(过滤 Hy2/TUIC)* | 配置文件 → 下载完整配置 |
| **Shadowrocket** | `shadowrocket` + `shadowrocket-conf` | 全协议 | ① 首页加节点订阅 ② 配置页下分流规则 |
| **v2rayN / 通用** | `v2ray` | REALITY / VMess / SS / Trojan *(过滤 Hy2/TUIC)* | 标准 Base64 URI 节点列表 |

**过滤优先级（`AND` 层层收窄）**：`节点启用且来源有效` → `指定节点 (node_filter)` → `限定地区 (region_filter)` → `Include 正则` → `Exclude 正则` → `客户端协议过滤`[cite: 1, 3]。Token 到期返回过期提示占位节点（HTTP 200），禁用或不存在统一返回 HTTP 404[cite: 1, 3]。

## 项目结构

```text
sub-manager/
├── backend/
│   ├── app.py                 # Flask 入口与全局路由
│   ├── auth.py                # Session / PUSH / REPORT 三层鉴权与登录限速
│   ├── models.py              # SQLite WAL 模型与自动迁移
│   ├── node_sync.py           # 节点原子同步与历史节点认领
│   ├── db_tools.py            # SQLite 一致性快照与只读结构校验
│   ├── template_safety.py     # 模板敏感字段（CA 私钥/密码）拦截
│   ├── cloudflare.py          # Cloudflare A 记录维护（强制灰云直连）
│   ├── api/                   # REST 接口 (nodes / tokens / sub / templates / backup / report)
│   ├── generators/            # 各客户端配置生成器与分享链接解析器
│   └── templates_default/     # 纯净版默认模板 (clash / loon / quanx / shadowrocket)
├── frontend/                  # Vue 3 单页管理后台（无外部 CDN 依赖）
├── menu.sh                    # 节点机交互式总控菜单
├── init.sh                    # 节点机系统初始化（SSH 加固 / Fail2ban / SmartDNS）
├── reality.sh                 # sing-box 四协议部署、DNS-01 证书与追加模式
├── push_to_sub.sh             # sing-box 节点原子推送脚本
├── xray_to_sub.sh             # 存量 Xray（REALITY + Nginx 前置）提取推送脚本
├── common_lib.sh              # 节点机公共函数库
├── relay-tool/                # 独立工具：Xray 声明式出站中转配置生成器
├── backup_db.sh               # 定时一致性快照（本地 + 异地挂载校验）
├── restore.sh                 # 离线安全校验与自动回退恢复脚本
└── tests/test_reliability.py  # 离线全链路回归测试套件
```

## 部署中心面板

复制环境变量模板并填写核心配置[cite: 3]：

```bash
cp .env.example .env
vim .env
```

`.env` 核心参数说明[cite: 3]：

```ini
ADMIN_PASSWORD=设置初始强密码
PUSH_TOKEN=生成随机长串供节点机推送鉴权
REPORT_TOKEN=生成随机长串供外部状态巡检鉴权
COOKIE_SECURE=1        # HTTPS 环境设为 1
TRUST_PROXY=2          # Cloudflare + 本机 Nginx 双层反代设为 2
CF_API_TOKEN=cfut_xxx  # 可选：启用节点域名自动解析时填入 CF User Token
```

构建并启动容器（默认仅监听宿主机 `127.0.0.1:8090`，由 Nginx 或 Cloudflare Tunnel 反代对外提供 HTTPS）[cite: 1, 3]：

```bash
docker compose up -d --build
curl -s [http://127.0.0.1:8090/api/health](http://127.0.0.1:8090/api/health)
```

## 接入节点服务器

将 `menu.sh`、`init.sh`、`reality.sh`、`push_to_sub.sh`、`xray_to_sub.sh`、`common_lib.sh` 上传至节点机同目录，可直接运行 `sudo bash menu.sh` 进入交互菜单[cite: 1, 3]，或按场景命令行执行[cite: 3]：

**1. 全新服务器部署 `sing-box` 四协议节点**（自动申请 Let's Encrypt 证书并推送面板）[cite: 1, 3]：

```bash
SUB_API="[https://sub.example.com](https://sub.example.com)" \
PUSH_TOKEN="面板部署Token" \
CF_API_TOKEN="CF_User_Token" \
NODE_REGION="jp" \
NODE_NAME="tokyo-node-1" \
NODE_DOMAIN="jp1.example.com" \
bash reality.sh
```

**2. 存量 `sing-box` 机器追加单条 REALITY 入站**（独立来源 `merge` 模式，不影响原有四协议）[cite: 1, 3]：

```bash
REALITY_ADD=1 bash reality.sh
```

**3. 存量 `Xray` 机器无损提取推送**（自动识别直连 REALITY 与 Nginx Stream 前置节点）[cite: 1, 3]：

```bash
SUB_API="[https://sub.example.com](https://sub.example.com)" \
PUSH_TOKEN="面板部署Token" \
NODE_REGION="hk" \
NODE_NAME="hk-xray-1" \
bash xray_to_sub.sh
```

## 备份、恢复与测试

**每日定时快照 (`crontab`)** — 采用 SQLite 在线备份 API，本地与异地挂载目录各保留 14 份（退出码 `0` 全成功，`2` 仅本地成功）[cite: 1, 3]：

```cron
0 3 * * * /bin/bash /opt/sub-manager/backup_db.sh >> /var/log/sub-manager-backup.log 2>&1
```

**离线安全恢复** — 自动校验候选库结构、停止容器、备份当前库并验证健康检查，异常自动回滚[cite: 1, 3]：

```bash
RESTORE_DB=/opt/sub-manager/backups/sub-manager-YYYYMMDD-HHMMSS.db.gz bash restore.sh
```

**运行离线回归测试** — 全程在临时目录隔离执行，不触碰生产数据与容器[cite: 3]：

```bash
python3 tests/test_reliability.py
```
