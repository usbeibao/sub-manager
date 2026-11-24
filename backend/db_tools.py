"""Consistent SQLite snapshots and validation for offline restoration."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time

REQUIRED = {
    "nodes": {"id", "name", "type", "server", "port", "region", "params", "enabled", "sort_order"},
    "tokens": {"id", "token", "label", "enabled", "node_filter", "region_filter", "expire_at"},
    "settings": {"key", "value"},
}



def _clean_sidecars(path):
    p = Path(path)
    for suffix in ("-wal", "-shm"):
        Path(str(p) + suffix).unlink(missing_ok=True)

def validate(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
            raise ValueError("SQLite 完整性检查失败")
        schema = conn.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if any(kind in {"trigger", "view"} for kind, _ in schema):
            raise ValueError("恢复文件含非预期触发器或视图")
        for table, columns in REQUIRED.items():
            if ("table", table) not in schema:
                raise ValueError("缺少数据表: " + table)
            existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not columns <= existing:
                raise ValueError("数据表结构不兼容: " + table)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("数据库外键检查失败")
        import json
        for row in conn.execute("SELECT params FROM nodes"):
            if not isinstance(json.loads(row[0] or "{}"), dict):
                raise ValueError("节点 params 不是对象")
        for row in conn.execute("SELECT node_filter,region_filter FROM tokens"):
            if any(not isinstance(json.loads(value or "[]"), list) for value in row):
                raise ValueError("Token 筛选结构错误")


def snapshot(source, destination):
    dest = Path(destination)
    fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    deadline = time.monotonic() + 30
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("数据库快照超时，请稍后重试")
    try:
        with closing(sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(dest)) as dst:
                src.backup(dst, pages=256, progress=progress, sleep=0.05)
        validate(dest)
        _clean_sidecars(dest)
    except Exception:
        dest.unlink(missing_ok=True)
        _clean_sidecars(dest)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["validate", "snapshot", "prepare"])
    parser.add_argument("source")
    parser.add_argument("destination", nargs="?")
    args = parser.parse_args()
    if args.operation == "validate":
        validate(args.source)
    else:
        if not args.destination:
            parser.error("需要目标路径")
        snapshot(args.source, args.destination)
        if args.operation == "prepare":
            os.environ["DB_PATH"] = str(Path(args.destination).resolve())
            import models
            models.init_db()
            validate(args.destination)
    print("数据库检查通过")
