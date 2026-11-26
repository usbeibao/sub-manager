#!/bin/bash
#
# init.sh — Debian 13 (trixie) 系统初始化
# 用法:
#   bash init.sh [github_username] [new_user]
#   SSH_PORT=2222 bash init.sh myghuser frank   # 自定义SSH端口
#   bash init.sh --ipv6-dns                     # 存量代理服务器无损新增/修复 IPv6 DNS (不改SSH/不重启)
#
# 安全设计:
#   - GitHub 用户名 + 新用户必传, 且 SSH key 成功拉取(非空)才会关闭密码登录
#     (否则保留密码登录, 防止锁死自己)
#   - SSH 端口变量化(默认38658), fail2ban 自动联动同一端口
#   - 不强行覆盖 apt 源(DD 已配好), 仅校验+提示

set -uo pipefail

RED="\033[31m"
GREEN="\033[32m"
YELLOW="\033[33m"
BLUE="\033[36m"
PLAIN='\033[0m'

coloredEcho() { echo -e "${1}${@:2}${PLAIN}"; }

# ---------- 参数 ----------
GH_USER="${1:-}"
NEW_USER="${2:-}"
SSH_PORT="${SSH_PORT:-38658}"   # 可用环境变量覆盖
RESOLV_CONF="${RESOLV_CONF:-/etc/resolv.conf}"
SMARTDNS_CONF="${SMARTDNS_CONF:-/etc/smartdns/smartdns.conf}"

checkRoot() {
  [[ "${SM_SKIP_ROOT:-0}" == "1" ]] && return 0
  if [[ "$(id -u)" != "0" ]]; then
    coloredEcho $RED " 请以 root 身份执行该脚本"
    exit 1
  fi
}

# ---------- apt 源: 不强行覆盖, 仅校验 ----------
# DD(leitbogioro)已写好正确的 trixie 源。这里只检查, 不对才提示。
checkAptSource() {
  coloredEcho $BLUE "\n========== 检查 apt 源 ==========\n"
  if grep -rq "trixie" /etc/apt/sources.list /etc/apt/sources.list.d/ 2>/dev/null; then
    coloredEcho $GREEN " apt 源已是 trixie ✓ (不覆盖)"
  else
    coloredEcho $YELLOW " 当前源不是 trixie, 写入标准 trixie 源..."
    cp /etc/apt/sources.list "/etc/apt/sources.list.bak.$(date +%s)" 2>/dev/null || true
    cat > /etc/apt/sources.list <<-EOF
deb http://deb.debian.org/debian trixie main contrib non-free non-free-firmware
deb http://deb.debian.org/debian trixie-updates main contrib non-free non-free-firmware
deb http://security.debian.org/debian-security trixie-security main contrib non-free non-free-firmware
EOF
    coloredEcho $GREEN " 已写入 trixie 源(含 contrib non-free)"
  fi
  apt update -y >/dev/null 2>&1 && coloredEcho $GREEN " apt update 完成" \
    || coloredEcho $RED " apt update 有警告, 请检查源"
}

# ---------- 基础工具 ----------
installBaseTools() {
  coloredEcho $BLUE "\n========== 安装基础工具 ==========\n"
  # Debian 13 兼容包名: dnsutils→bind9-dnsutils, mlocate→plocate
  apt -y install curl wget git less screen xz-utils bind9-dnsutils plocate \
    net-tools mtr-tiny unzip iperf3 jq nethogs iftop lsof sudo ca-certificates \
    chrony nftables >/dev/null 2>&1
  # 关键工具校验
  local miss=""
  for t in curl wget git jq; do command -v "$t" >/dev/null 2>&1 || miss+=" $t"; done
  [[ -n "$miss" ]] && coloredEcho $RED " 关键工具缺失:$miss (检查 apt 源)" \
    || coloredEcho $GREEN " 基础工具安装完成"
}

# ---------- fail2ban (端口与 SSH 联动) ----------
fail2ban_install() {
  coloredEcho $BLUE "\n========== 安装 Fail2Ban ==========\n"
  apt -y install fail2ban >/dev/null 2>&1
  [ ! -f /var/log/auth.log ] && touch /var/log/auth.log
  mkdir -p /etc/nftables/

  cat > /etc/nftables/fail2ban.conf <<-EOF
#!/usr/sbin/nft -f
table ip fail2ban {
        chain input {
                type filter hook input priority 100;
        }
}
EOF
  grep -q 'fail2ban.conf' /etc/nftables.conf 2>/dev/null \
    || echo "include \"/etc/nftables/fail2ban.conf\"" >> /etc/nftables.conf
  nft -f /etc/nftables/fail2ban.conf 2>/dev/null || true

  cat > /etc/fail2ban/action.d/nftables-common.local <<-EOF
[Init]
nftables_family = ip
nftables_table  = fail2ban
blocktype       = drop
nftables_set_prefix =
EOF

  # 端口跟随 SSH_PORT 变量
  cat > /etc/fail2ban/jail.local <<-EOF
[sshd]
enabled   = true
mode      = aggressive
bantime   = 48h
findtime  = 48h
maxretry  = 3
port      = ${SSH_PORT}
logpath   = /var/log/auth.log
banaction = nftables-multiport
chain     = input
EOF

  systemctl enable --now nftables >/dev/null 2>&1
  systemctl enable --now fail2ban >/dev/null 2>&1
  fail2ban-client reload >/dev/null 2>&1 || fail2ban-client restart >/dev/null 2>&1
  coloredEcho $GREEN " Fail2Ban 安装完成 (防护端口 ${SSH_PORT})"
}

# ---------- SSH key + 改端口 (防锁死) ----------
ssh_key_install() {
  coloredEcho $BLUE "\n========== 配置 SSH ==========\n"

  # 防锁死前置校验: 没传用户名/新用户, 跳过(不关密码登录)
  if [[ -z "$GH_USER" || -z "$NEW_USER" ]]; then
    coloredEcho $YELLOW " 未传 github用户名/新用户, 跳过 SSH key 配置"
    coloredEcho $YELLOW " (保留密码登录, 仅按需改端口)"
    changeSshPort
    return 0
  fi

  # 建用户
  if ! id "$NEW_USER" >/dev/null 2>&1; then
    useradd -d "/home/${NEW_USER}" -s /bin/bash -m "$NEW_USER"
  fi
  usermod -aG sudo "$NEW_USER"
  sed -i '/^%sudo/s/ALL$/NOPASSWD: ALL/' /etc/sudoers 2>/dev/null || true

  # 拉 GitHub 公钥
  mkdir -p "/home/${NEW_USER}/.ssh"
  local keys; keys=$(curl -fsSL "https://github.com/${GH_USER}.keys" 2>/dev/null)

  # 关键: 拉到的 key 非空(含 ssh- 开头)才写入并关密码登录, 否则保留密码登录防锁死
  if [[ -n "$keys" ]] && echo "$keys" | grep -q "^ssh-"; then
    echo "$keys" > "/home/${NEW_USER}/.ssh/authorized_keys"
    chmod 600 "/home/${NEW_USER}/.ssh/authorized_keys"
    chmod 700 "/home/${NEW_USER}/.ssh"
    chown -R "${NEW_USER}:${NEW_USER}" "/home/${NEW_USER}/.ssh"
    coloredEcho $GREEN " 已写入 ${GH_USER} 的 SSH key 到用户 ${NEW_USER}"

    # key 就位, 安全地关闭密码登录 + root 登录
    sed -ri 's/^#?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
    sed -ri 's/^#?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
    sed -ri 's/^#?PubkeyAuthentication.*/PubkeyAuthentication yes/' /etc/ssh/sshd_config
    coloredEcho $GREEN " 已关闭密码登录(仅 key 登录)"
  else
    coloredEcho $RED " ⚠ 拉取 ${GH_USER} 的 SSH key 失败或为空!"
    coloredEcho $YELLOW " 为防锁死, 保留密码登录。请检查 GitHub 用户名是否正确。"
  fi

  changeSshPort
}

# ---------- 改 SSH 端口(独立函数, 变量化) ----------
changeSshPort() {
  if [[ "$SSH_PORT" != "22" ]]; then
    sed -ri "s/^#?Port .*/Port ${SSH_PORT}/" /etc/ssh/sshd_config
    coloredEcho $GREEN " SSH 端口改为 ${SSH_PORT}"
    coloredEcho $YELLOW " ⚠ 记得在云安全组放行端口 ${SSH_PORT}, 否则重连不上!"
  fi
  systemctl restart ssh 2>/dev/null || systemctl restart sshd 2>/dev/null || true
}

# ---------- 辅助: 检测架构与公网地址族 ----------
detectArchTag() {
  case "$(uname -m)" in
    aarch64|arm64) echo "arm64" ;;
    *)             echo "amd64" ;;
  esac
}

hasGlobalIPv6() {
  ip -6 addr show scope global 2>/dev/null | grep -q "inet6"
}

hasGlobalIPv4() {
  ip -4 addr show scope global 2>/dev/null | grep -q "inet "
}

writeResolvConf() {
  local mode="${1:-direct}"
  chattr -i "$RESOLV_CONF" 2>/dev/null || true
  [[ -L "$RESOLV_CONF" ]] && rm -f "$RESOLV_CONF"

  if [[ "$mode" == "smartdns" ]]; then
    if hasGlobalIPv6; then
      cat > "$RESOLV_CONF" <<-EOF
nameserver 127.0.0.1
nameserver ::1
nameserver 2606:4700:4700::1111
EOF
    else
      cat > "$RESOLV_CONF" <<-EOF
nameserver 127.0.0.1
nameserver 1.1.1.1
nameserver 8.8.8.8
EOF
    fi
  else
    # 未启用 SmartDNS 时的直接回退策略 (严格遵守 glibc 最多 3 条 nameserver 限制)
    if hasGlobalIPv4 && hasGlobalIPv6; then
      cat > "$RESOLV_CONF" <<-EOF
nameserver 1.1.1.1
nameserver 2606:4700:4700::1111
nameserver 8.8.8.8
EOF
    elif hasGlobalIPv6; then
      cat > "$RESOLV_CONF" <<-EOF
nameserver 2606:4700:4700::1111
nameserver 2001:4860:4860::8888
nameserver 2606:4700:4700::1001
EOF
    else
      cat > "$RESOLV_CONF" <<-EOF
nameserver 1.1.1.1
nameserver 8.8.8.8
nameserver 1.0.0.1
EOF
    fi
  fi
  chattr +i "$RESOLV_CONF" 2>/dev/null || true
}

# ---------- nexttrace ----------
nexttrace_install() {
  coloredEcho $BLUE "\n========== 安装 NextTrace ==========\n"
  local arch; arch=$(detectArchTag)
  if [[ ! -f /usr/local/bin/nexttrace ]]; then
    wget -qO /usr/local/bin/nexttrace \
      "https://github.com/nxtrace/NTrace-core/releases/latest/download/nexttrace_linux_${arch}" 2>/dev/null
  fi
  if [[ -s /usr/local/bin/nexttrace ]]; then
    chmod +x /usr/local/bin/nexttrace
    coloredEcho $GREEN " NextTrace (${arch}) 安装完成"
  else
    rm -f /usr/local/bin/nexttrace
    coloredEcho $YELLOW " NextTrace 下载失败(网络?), 跳过"
  fi
}

# ---------- smartdns (IPv4 + IPv6 双栈上游与本地双回环监听) ----------
smartdns_install() {
  coloredEcho $BLUE "\n========== 安装 SmartDNS (IPv4/IPv6 双栈) ==========\n"
  local deb_arch="x86"
  [[ "$(detectArchTag)" == "arm64" ]] && deb_arch="aarch64"

  wget -qO /tmp/smartdns.deb \
    "https://github.com/pymumu/smartdns/releases/download/Release46.1/smartdns.1.2025.03.02-1533.${deb_arch}-debian-all.deb" 2>/dev/null
  if [[ ! -s /tmp/smartdns.deb ]]; then
    rm -f /tmp/smartdns.deb
    coloredEcho $YELLOW " SmartDNS 下载失败, 直接写入系统 IPv4/IPv6 公共 DNS"
    writeResolvConf direct
    return 0
  fi
  dpkg -i /tmp/smartdns.deb >/dev/null 2>&1; rm -f /tmp/smartdns.deb

  local conf="$SMARTDNS_CONF"
  sed -ri '/^bind(-tcp)? /d' "$conf" 2>/dev/null || true
  cat >> "$conf" <<-EOF
bind 127.0.0.1:53
bind-tcp 127.0.0.1:53
bind [::1]:53
bind-tcp [::1]:53
EOF

  # 写入 IPv4 + IPv6 Bootstrap 与 DoH 上游 (幂等防重)
  grep -q "2606:4700:4700::1111" "$conf" 2>/dev/null || cat >> "$conf" <<-EOF

# IPv4 + IPv6 Bootstrap & UDP/TCP Upstreams
server 1.1.1.1 -bootstrap-dns
server 8.8.8.8
server 2606:4700:4700::1111 -bootstrap-dns
server 2001:4860:4860::8888
# DoH Upstreams (支持双栈连接)
server-https https://1.1.1.1/dns-query
server-https https://cloudflare-dns.com/dns-query
server-https https://dns.google/dns-query
EOF

  systemctl enable --now smartdns >/dev/null 2>&1
  if systemctl restart smartdns >/dev/null 2>&1 && systemctl is-active --quiet smartdns; then
    writeResolvConf smartdns
    coloredEcho $GREEN " SmartDNS 双栈配置完成 (127.0.0.1 / ::1 + Cloudflare/Google v4&v6)"
  else
    coloredEcho $YELLOW " SmartDNS 启动异常, 自动回退为系统直连双栈 DNS"
    writeResolvConf direct
  fi
}

# ---------- 存量服务器无损新增/修复 IPv6 DNS (--ipv6-dns) ----------
upgrade_ipv6_dns_online() {
  coloredEcho $BLUE "\n========== 存量服务器无损启用 IPv4/IPv6 双栈 DNS ==========\n"
  local v4_st="无" v6_st="无"
  hasGlobalIPv4 && v4_st="有"
  hasGlobalIPv6 && v6_st="有"
  coloredEcho $GREEN " 网卡公网地址检测: IPv4=${v4_st} | IPv6=${v6_st}"

  if systemctl is-active --quiet smartdns 2>/dev/null && [[ -f "$SMARTDNS_CONF" ]]; then
    coloredEcho $BLUE " 检测到运行中的 SmartDNS，正在增量补齐 IPv6 监听与上游..."
    local bak="${SMARTDNS_CONF}.bak.$(date +%s)"
    cp -a "$SMARTDNS_CONF" "$bak"

    grep -qE '^bind \[::1\]:53' "$SMARTDNS_CONF" || echo "bind [::1]:53" >> "$SMARTDNS_CONF"
    grep -qE '^bind-tcp \[::1\]:53' "$SMARTDNS_CONF" || echo "bind-tcp [::1]:53" >> "$SMARTDNS_CONF"
    grep -q "2606:4700:4700::1111" "$SMARTDNS_CONF" || cat >> "$SMARTDNS_CONF" <<-EOF

# IPv6 Upstreams (Added by init.sh --ipv6-dns)
server 1.1.1.1 -bootstrap-dns
server 2606:4700:4700::1111 -bootstrap-dns
server 2001:4860:4860::8888
server-https https://cloudflare-dns.com/dns-query
EOF
    if systemctl restart smartdns >/dev/null 2>&1 && systemctl is-active --quiet smartdns 2>/dev/null; then
      writeResolvConf smartdns
      coloredEcho $GREEN " ✓ SmartDNS 双栈热更成功 (配置已备份至 ${bak})"
    else
      coloredEcho $RED " ⚠ SmartDNS 重启异常，正在回滚原配置并写入直连双栈 DNS..."
      cp -a "$bak" "$SMARTDNS_CONF"
      systemctl restart smartdns >/dev/null 2>&1 || true
      writeResolvConf direct
    fi
  else
    coloredEcho $BLUE " 未启用 SmartDNS，直接更新 ${RESOLV_CONF} 双栈公共 DNS..."
    [[ -f "$RESOLV_CONF" && ! -L "$RESOLV_CONF" ]] && cp -a "$RESOLV_CONF" "${RESOLV_CONF}.bak.$(date +%s)" 2>/dev/null || true
    writeResolvConf direct
    coloredEcho $GREEN " ✓ ${RESOLV_CONF} 已更新并重新加锁 (chattr +i)"
  fi

  coloredEcho $BLUE "\n--- 当前 ${RESOLV_CONF} 内容 ---"
  cat "$RESOLV_CONF"

  coloredEcho $BLUE "\n--- 只读检查本机代理内核 DNS 策略 ---"
  local found_cfg=0
  for cfg in /etc/sing-box/config.json /usr/local/etc/xray/config.json /etc/xray/config.json; do
    if [[ -f "$cfg" ]]; then
      found_cfg=1
      echo " 发现代理配置: $cfg"
      if grep -nE "ipv4_only|UseIPv4|domainStrategy|domain_strategy" "$cfg" 2>/dev/null; then
        coloredEcho $YELLOW " ↳ 注意: 上述字段限制了地址族策略，如需走 IPv6 出站请按需改为 prefer_ipv4 / AsIs"
      else
        coloredEcho $GREEN " ↳ 未限制 IPv4-only，默认跟随系统双栈解析 ✓"
      fi
    fi
  done
  [[ "$found_cfg" == "0" ]] && echo " (未在默认路径发现 sing-box / Xray 配置文件)"

  coloredEcho $BLUE "\n--- 验证 AAAA 记录解析 ---"
  local aaaa=""
  if command -v dig >/dev/null 2>&1; then
    aaaa=$(dig +short +time=2 +tries=1 AAAA www.cloudflare.com 2>/dev/null | head -n 2 || true)
  elif command -v getent >/dev/null 2>&1; then
    aaaa=$(getent ahostsv6 www.cloudflare.com 2>/dev/null | awk '{print $1}' | sort -u | head -n 2 || true)
  fi
  if [[ -n "$aaaa" ]]; then
    coloredEcho $GREEN " ✓ AAAA 解析正常: $(echo "$aaaa" | tr '\n' ' ')"
  else
    coloredEcho $YELLOW " ⚠ AAAA 解析暂未返回结果，请检查上游 UDP/TCP 53 或 443 出站连通性"
  fi
}

# ---------- 主流程 ----------
checkRoot
if [[ "${1:-}" == "--ipv6-dns" || "${1:-}" == "--dns-only" ]]; then
  upgrade_ipv6_dns_online
  exit 0
fi
checkAptSource
installBaseTools
fail2ban_install
ssh_key_install
nexttrace_install
smartdns_install

coloredEcho $GREEN "\n========== 系统初始化完成 ==========\n"
coloredEcho $YELLOW " 建议重启后再装代理(让内核/服务干净加载)"
[[ "$SSH_PORT" != "22" ]] && coloredEcho $YELLOW " 重连请用端口 ${SSH_PORT}, 确认云安全组已放行!"

# NO_REBOOT=1 时跳过重启询问(供 menu.sh 一键梭哈调用, 装完节点再统一重启)
if [[ "${NO_REBOOT:-}" == "1" ]]; then
  coloredEcho $BLUE " (NO_REBOOT=1, 跳过重启)"
  exit 0
fi

read -p " 是否现在重启? [Y/n] :" yn
[ -z "${yn}" ] && yn="y"
if [[ $yn == [Yy] ]]; then
  coloredEcho $BLUE " VPS 重启中..."
  reboot
fi
