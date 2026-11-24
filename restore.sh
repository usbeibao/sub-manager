#!/usr/bin/env bash
# Offline restore. Requires an already unpacked project and configured .env.
# RESTORE_DB=/path/backup.db[.gz] APP_DIR=/opt/sub-manager bash restore.sh
set -euo pipefail
umask 077
APP_DIR="${APP_DIR:-${OPT_DIR:-/opt}/sub-manager}"
RESTORE_DB="${RESTORE_DB:-}"
[[ -n "$RESTORE_DB" && -f "$RESTORE_DB" ]] || { echo '请用 RESTORE_DB 指定 .db 或 .db.gz 文件；不会自动选择或启动空库' >&2; exit 1; }
RESTORE_DB=$(realpath "$RESTORE_DB")
cd "$APP_DIR"
[[ -f .env && -f docker-compose.yml && -f backend/db_tools.py ]] || { echo '请先解压新版项目、配置 .env，再运行恢复脚本' >&2; exit 1; }
command -v python3 >/dev/null
command -v flock >/dev/null
exec 9>.restore.lock
flock -n 9 || { echo '已有恢复或升级在执行' >&2; exit 1; }
docker compose version >/dev/null
docker compose config --quiet
mkdir -p data backups
stage=$(mktemp -d "$APP_DIR/data/restore-stage.XXXXXX")
backup=""
stopped=0
replaced=0
had_db=0
finish() {
  status=$?
  trap - EXIT
  if [[ "$status" != 0 && "$stopped" == 1 ]]; then
    echo '恢复未通过，尝试回退恢复前数据库' >&2
    if docker compose stop sub-manager; then
      if [[ "$replaced" == 1 ]]; then
        if [[ "$had_db" == 1 && -f "$backup" ]]; then
          rm -f data/sub.db-wal data/sub.db-shm
          cp "$backup" data/sub.db
          chmod 600 data/sub.db
        elif [[ "$had_db" == 0 ]]; then
          rm -f data/sub.db data/sub.db-wal data/sub.db-shm
        fi
      fi
      docker compose up -d --no-build sub-manager || echo '自动重启失败，请人工检查' >&2
    else
      echo '停止容器失败，未替换数据库；请人工处理' >&2
    fi
  fi
  rm -rf "$stage"
  exit "$status"
}
trap finish EXIT
case "$RESTORE_DB" in
  *.gz) gzip -dc -- "$RESTORE_DB" > "$stage/input.db" ;;
  *) python3 backend/db_tools.py snapshot "$RESTORE_DB" "$stage/input.db" ;;
esac
# Validate, migrate, and sanitize a candidate BEFORE stopping the live service.
python3 backend/db_tools.py prepare "$stage/input.db" "$stage/ready.db"
if [[ "${RESTORE_YES:-0}" != 1 ]]; then
  read -rp '即将暂停面板并替换节点/Token/模板，输入 RESTORE 继续: ' answer
  [[ "$answer" == RESTORE ]] || { echo '已取消，当前数据库未修改'; exit 0; }
fi
# Ensure the image is available before the maintenance window.
docker compose build sub-manager
docker compose stop sub-manager
stopped=1
if [[ -f data/sub.db ]]; then
  had_db=1
  backup="$APP_DIR/backups/before-restore-$(date +%Y%m%d-%H%M%S)-$$.db"
  python3 backend/db_tools.py snapshot data/sub.db "$backup"
  chown --reference=data/sub.db "$stage/ready.db"
fi
# All workers are stopped. Stale WAL/SHM must not accompany the replacement.
replaced=1
rm -f data/sub.db-wal data/sub.db-shm
mv "$stage/ready.db" data/sub.db
chmod 600 data/sub.db
docker compose up -d --no-build sub-manager
healthy=0
for attempt in {1..30}; do
  if docker compose exec -T sub-manager python -c 'import json,urllib.request; r=urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=3); assert r.status==200 and json.load(r).get("status")=="ok"' >/dev/null 2>&1; then
    healthy=1; break
  fi
  sleep 2
done
[[ "$healthy" == 1 ]] || { echo '健康检查未通过，将回退；检查 REPORT_TOKEN/PUSH_TOKEN 配置与容器日志' >&2; exit 1; }
stopped=0
printf '恢复完成。恢复前快照：%s\n' "${backup:-新环境，无旧库}"
echo '请重新登录，核对节点、Token 和订阅；Nginx、CF、cron 和 daily.py 仍需单独核对。'
