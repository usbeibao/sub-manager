#!/usr/bin/env bash
# sing-box installation pushes four protocols; append mode pushes Reality only.
set -euo pipefail
SUB_API="${SUB_API:?需要 SUB_API}"
PUSH_TOKEN="${PUSH_TOKEN:?需要 PUSH_TOKEN}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common_lib.sh"
command -v jq >/dev/null || { echo "需要 jq" >&2; exit 1; }
SERVER_IP="${SERVER_IP:-$(detect_public_ip)}"
REGION="${REGION:-${NODE_REGION:-}}"
if [[ -z "$REGION" || "$REGION" == "other" ]]; then REGION=$(detect_region "$SERVER_IP"); fi
NODE_NAME="${NODE_NAME:-$(hostname)}"
PUSH_MODE="${PUSH_MODE:-all}"
[[ "$PUSH_MODE" == all || "$PUSH_MODE" == reality ]] || { echo "无效 PUSH_MODE" >&2; exit 1; }
SOURCE_ID="${SOURCE_ID:-${NODE_NAME}:sing-box}"
SYNC_MODE="${SYNC_MODE:-snapshot}"
[[ "${CLEANUP_OLD:-1}" == 0 ]] && SYNC_MODE=merge
if [[ "$PUSH_MODE" == reality ]]; then
  SOURCE_ID="${SOURCE_ID_OVERRIDE:-${NODE_NAME}:sing-box-extra}"
  SYNC_MODE=merge
fi

build_json() {
  local nodes
  nodes=$(jq -n --arg name "$NODE_NAME" --arg ip "$SERVER_IP" --arg region "$REGION" \
    --arg domain "${NODE_DOMAIN:-}" --argjson port "${REALITY_PORT:-443}" \
    --arg uuid "${UUID:?缺 UUID}" --arg pbk "${realityPublicKey:?缺公钥}" \
    --arg sid "${realityShortId:-}" --arg sni "${realityDestDomain:?缺 SNI}" \
    --arg key "${SOURCE_KEY:-reality-vision}" --arg suffix "$PUSH_MODE" '
    [{name:($name + (if $suffix=="reality" then "-Reality-add-"+($port|tostring) else "-Reality" end)),
      source_key:$key,type:"reality",server:$ip,port:$port,region:$region,
      params:{uuid:$uuid,pbk:$pbk,sid:$sid,sni:$sni,flow:"xtls-rprx-vision",fp:"chrome",network:"tcp"}}
      + (if $domain!="" then {domain:$domain,ip:$ip} else {} end)]')
  if [[ "$PUSH_MODE" == all ]]; then
    nodes=$(jq --arg name "$NODE_NAME" --arg ip "$SERVER_IP" --arg region "$REGION" \
      --arg domain "${NODE_DOMAIN:-}" --arg sni "${CERT_DOMAIN:-www.bing.com}" \
      --argjson hp "${HY2_PORT:?缺 HY2_PORT}" --arg hw "${HY2_PASSWORD:?缺 HY2_PASSWORD}" \
      --arg mport "${HY2_MPORT:-}" --argjson hopint "${HY2_HOP_INTERVAL:-60}" \
      --argjson tp "${TUIC_PORT:?缺 TUIC_PORT}" --arg tu "${TUIC_UUID:?缺 TUIC_UUID}" --arg tw "${TUIC_PASSWORD:?缺 TUIC_PASSWORD}" \
      --argjson sp "${SS_PORT:?缺 SS_PORT}" --arg sw "${SS_PASSWORD:?缺 SS_PASSWORD}" \
      --arg cert "${USE_REAL_CERT:-0}" '
      . + ([
        {name:($name+"-Hy2"),source_key:"hy2",type:"hysteria2",port:$hp,params:({password:$hw,sni:$sni,insecure:($cert!="1")} + (if $mport!="" then {mport:$mport,hop_interval:$hopint} else {} end))},
        {name:($name+"-TUIC"),source_key:"tuic",type:"tuic",port:$tp,params:{uuid:$tu,password:$tw,sni:$sni,alpn:"h3",congestion:"bbr",insecure:($cert!="1")}},
        {name:($name+"-SS"),source_key:"ss",type:"shadowsocks",port:$sp,params:{method:"chacha20-ietf-poly1305",password:$sw}}
      ] | map(. + {server:$ip,region:$region} + (if $domain!="" then {domain:$domain,ip:$ip} else {} end)))' <<< "$nodes")
  fi
  jq -n --arg source "$SOURCE_ID" --arg mode "$SYNC_MODE" --arg pool "${NODE_POOL:-}" --arg mu "${MULTI_USER:-}" --argjson nodes "$nodes" \
    '({sync_version:1,source_id:$source,mode:$mode,nodes:$nodes} + (if $pool != "" then {pool:$pool} else {} end) + (if $mu != "" then {multi_user:($mu=="1")} else {} end))'
}

payload=$(build_json)  # Build and validate before any HTTP call.
push_subscription_nodes "$payload"
