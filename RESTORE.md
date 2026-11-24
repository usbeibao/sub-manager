# 数据库恢复（可靠性修复版）

本版不再覆盖运行中的 SQLite 数据库，也不再自动解压旧代码包或自动选最新备份。

1. 新机器先解压本版完整源码至 `/opt/sub-manager`，准备 Docker Compose、Python 3 和 `.env`。已有机器直接使用本版目录。
2. 明确选择 `.db` 或 `.db.gz` 一致性备份。面板上传只会校验并生成 `data/restore-pending-*.db`，不会立即恢复。
3. 在宿主机执行：

```bash
cd /opt/sub-manager
RESTORE_DB=/绝对路径/备份.db.gz bash restore.sh
```

脚本先对候选文件做完整性和结构检查、迁移并清理共享模板中的 CA 字段；确认后构建镜像、停容器、保存旧库一致性快照，再替换数据库并启动。只有 HTTP 200 且 health.status=ok 才认定恢复成功，失败会尝试回退旧数据库并启动服务。`RESTORE_YES=1` 可跳过交互确认，谨慎用于已审阅的自动化。

- 脚本与升级工具共用 `.restore.lock`，不会并行修改同一个项目。
- 本脚本恢复数据库，不回退代码或镜像版本。版本升级回滚使用交付包中的 deploy_update.py。
- 恢复会替换管理员密码、Token、模板等数据，需要重新登录；PUSH_TOKEN/REPORT_TOKEN/CF 凭据仍按 `.env` 优先。
- 当前 Web 上传默认最多 1 MiB；较大的备份可直接传到宿主机使用脚本恢复。
- 候选上传文件和恢复前快照含凭据，权限为 600。验收后按需手动清理，脚本不会自动删除它们。
- Nginx、Cloudflare、cron、daily.py 和节点机配置不包含在 SQLite 备份内，需另行恢复与核对。
- 设备已信任的 CA 不会随模板清理自动撤销，仍需在设备上核对。

## 定时备份

`backup_db.sh` 要求宿主机 Python 3，使用 SQLite backup API，不再退化为 cp。生成本地 gzip 快照后复制到已确认挂载的 GDrive。保留策略沿用本地/异地各 14 份。

退出码 0 表示本地和异地均完成；2 表示本地成功但异地失败；其他非零表示备份过程中发生错误。请让定时任务/日志监控识别非零结果。
