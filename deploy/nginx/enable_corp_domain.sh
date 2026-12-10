#!/usr/bin/env bash
# 一键部署企业专属只读订阅域名 (仅暴露 /sub/ 与 /vendor/，彻底屏蔽管理后台与 /api/*)
# 用法: bash deploy/nginx/enable_corp_domain.sh sub-corp.yourcompany.com
set -euo pipefail

CORP_DOMAIN="${1:-}"
if [[ -z "$CORP_DOMAIN" || ! "$CORP_DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then
  echo "用法: bash $0 <已解析到本机的企业订阅域名>" >&2
  exit 1
fi

CERT_DIR="/etc/letsencrypt/live/${CORP_DOMAIN}"
if [[ ! -s "${CERT_DIR}/fullchain.pem" ]]; then
  echo "正在通过 certbot 申请 ${CORP_DOMAIN} 证书..."
  certbot certonly --nginx -d "$CORP_DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email
fi

CONF_OUT="/etc/nginx/conf.d/sub-corp.conf"
cat > "${CONF_OUT}.tmp" <<NGX
server {
    listen 80;
    listen [::]:80;
    server_name ${CORP_DOMAIN};
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${CORP_DOMAIN};
    access_log /var/log/nginx/sub-corp.access.log;
    error_log  /var/log/nginx/sub-corp.error.log;

    ssl_certificate     ${CERT_DIR}/fullchain.pem;
    ssl_certificate_key ${CERT_DIR}/privkey.pem;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    proxy_buffering off;

    location ^~ /sub/ {
        proxy_pass http://127.0.0.1:8090;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 30s;
    }

    location ^~ /vendor/ {
        proxy_pass http://127.0.0.1:8090;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
    }

    location = /favicon.ico { return 204; }
    location / { return 404; }
}
NGX

mv -f "${CONF_OUT}.tmp" "$CONF_OUT"
if ! nginx -t; then
  rm -f "$CONF_OUT"
  echo "✗ Nginx 配置校验未通过，已自动回滚移除 $CONF_OUT" >&2
  exit 1
fi
systemctl reload nginx

docker exec -e CORP_URL="https://${CORP_DOMAIN}" sub-manager python -c '
import os, sys; sys.path.insert(0, "/app")
import models
models.set_corp_policy({"corp_sub_base_url": os.environ["CORP_URL"]})
'
echo "✓ 企业专属订阅域名已启用并写入面板策略: https://${CORP_DOMAIN}"
