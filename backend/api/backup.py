"""Export snapshots; uploaded databases are staged for an offline restore."""
import io
import os
from pathlib import Path
import tempfile
import uuid
from datetime import datetime
from flask import Blueprint, request, jsonify, send_file
import models
from db_tools import snapshot, validate
from auth import super_admin_required as admin_required

bp = Blueprint("backup", __name__)


@bp.get("/api/admin/backup/export")
@admin_required
def export_db():
    if not os.path.exists(models.DB_PATH):
        return jsonify({"error": "数据库不存在"}), 404
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "backup.db"
        snapshot(models.DB_PATH, path)
        data = io.BytesIO(path.read_bytes())
    return send_file(data, as_attachment=True,
                     download_name=f"sub-manager-{datetime.now():%Y%m%d-%H%M%S}.db",
                     mimetype="application/x-sqlite3")


@bp.post("/api/admin/backup/import")
@admin_required
def import_db():
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "未上传文件"}), 400
    name = "restore-pending-" + uuid.uuid4().hex + ".db"
    path = Path(models.DB_PATH).parent / name
    try:
        with path.open("xb") as out:
            os.chmod(path, 0o600)
            upload.save(out)
        validate(path)
    except Exception:
        path.unlink(missing_ok=True)
        return jsonify({"error": "恢复文件校验失败；当前数据库未修改"}), 400
    return jsonify({"ok": True, "staged": True, "filename": name,
                    "msg": "文件校验通过，尚未恢复。请在宿主机用 restore.sh 停服务恢复此文件。"}), 202
