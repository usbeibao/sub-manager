"""
数据库模型 (SQLite)
支持双空间隔离 (pool: 'personal' | 'corp')、员工专属 UUID、每日流量账单与可调企业策略。
"""
import sqlite3
import json
import os
import re
import secrets
import uuid as _uuid
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from template_safety import sanitize_template, clean_stored_templates

DB_PATH = os.environ.get("DB_PATH", "/data/sub.db")
VALID_POOLS = ("personal", "corp")

DEFAULT_CORP_POLICY = {
    "default_daily_quota_gb": 5.0,
    "default_throttle_rate": "2mbps",
    "utc_offset": "+08:00",
    "corp_sub_base_url": "",
    "default_ip_limit_24h": 5,
    "ip_over_action": "warn",  # "warn" | "pause"
    "xhs_allowed_regions": ["us", "uk", "nz", "it"],
    "block_bt": True,
    "block_smtp": True,
    "block_games": True,
    "onboarding_notice": "手机端运营小红书建议拔除国内 SIM 卡并关闭小红书定位权限，避免基站/GPS 暴露国内属地。",
    "downloads": {
        "windows": [
            {"name": "Clash Verge Rev (Windows 64位 · 推荐)", "version": "v2.2+", "url": "", "code": "", "note": "安装后直接点下方「一键导入」即可自动配好全套分流规则", "recommended": True},
            {"name": "v2rayN (Windows 旧版过渡)", "version": "", "url": "", "code": "", "note": "仅支持纯节点导入，运营小红书请优先安装 Clash Verge", "recommended": False},
        ],
        "macos": [
            {"name": "Shadowrocket (Apple Silicon Mac)", "version": "App Store", "url": "", "code": "", "note": "M1/M2/M3/M4 Mac 装有小火箭可直接点下方两步一键导入", "recommended": True},
            {"name": "Clash Verge Rev (macOS Apple/Intel)", "version": "v2.2+", "url": "", "code": "", "note": "桌面端完整支持自动分流，下载对应芯片安装包", "recommended": True},
        ],
        "android": [
            {"name": "FlClash / Clash Meta (安卓推荐)", "version": "", "url": "", "code": "", "note": "安装后一键导入即带小红书美区与海外办公规则", "recommended": True},
            {"name": "v2rayNG (安卓旧版过渡)", "version": "", "url": "", "code": "", "note": "纯节点客户端，不带自动分流策略组", "recommended": False},
        ],
        "ios": [
            {"name": "Shadowrocket (iPhone / iPad)", "version": "App Store", "url": "", "code": "", "note": "需登录外区 Apple ID 在 App Store 下载（切勿登录 iCloud 设置）", "recommended": True},
        ],
    },
}


def normalize_pool(pool):
    return "corp" if pool == "corp" else "personal"


def parse_utc_offset(offset_str):
    s = str(offset_str or "+08:00").strip()
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", s)
    if not m:
        return timezone(timedelta(hours=8))
    sign = 1 if m.group(1) == "+" else -1
    mins = int(m.group(2)) * 60 + int(m.group(3))
    return timezone(timedelta(minutes=sign * mins))


def current_policy_day(offset_str="+08:00"):
    tz = parse_utc_offset(offset_str)
    return datetime.now(tz).strftime("%Y-%m-%d")


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with get_db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA cache_size = -8000")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS nodes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                type        TEXT NOT NULL,
                server      TEXT NOT NULL,
                domain      TEXT DEFAULT '',
                real_ip     TEXT DEFAULT '',
                port        INTEGER NOT NULL,
                region      TEXT DEFAULT 'other',
                params      TEXT DEFAULT '{}',
                enabled     INTEGER DEFAULT 1,
                sort_order  INTEGER DEFAULT 0,
                created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at  TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS tokens (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                token       TEXT UNIQUE NOT NULL,
                label       TEXT DEFAULT '',
                enabled     INTEGER DEFAULT 1,
                node_filter TEXT DEFAULT '[]',
                region_filter TEXT DEFAULT '[]',
                include_regex TEXT DEFAULT '',
                exclude_regex TEXT DEFAULT '',
                expire_at   TEXT DEFAULT NULL,
                last_access TEXT DEFAULT NULL,
                access_count INTEGER DEFAULT 0,
                created_at  TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS token_ips (
                token_id   INTEGER NOT NULL,
                ip         TEXT NOT NULL,
                first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
                last_seen  TEXT DEFAULT CURRENT_TIMESTAMP,
                hits       INTEGER DEFAULT 1,
                PRIMARY KEY (token_id, ip)
            );

            CREATE TABLE IF NOT EXISTS template_history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                target     TEXT NOT NULL,
                content    TEXT NOT NULL,
                note       TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS sync_logs (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id     TEXT DEFAULT '',
                mode          TEXT DEFAULT '',
                total_count   INTEGER DEFAULT 0,
                created_count INTEGER DEFAULT 0,
                updated_count INTEGER DEFAULT 0,
                deactivated   INTEGER DEFAULT 0,
                created_at    TEXT DEFAULT CURRENT_TIMESTAMP
            );

            -- 员工按日流量统计表 (由节点端 sub-agent 增量回传汇总)
            CREATE TABLE IF NOT EXISTS token_traffic_daily (
                token_id   INTEGER NOT NULL,
                day        TEXT NOT NULL,
                up_bytes   INTEGER NOT NULL DEFAULT 0,
                down_bytes INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (token_id, day)
            );

            -- 节点端 sub-agent 心跳状态表
            CREATE TABLE IF NOT EXISTS agent_heartbeats (
                source_id       TEXT PRIMARY KEY,
                pool            TEXT NOT NULL DEFAULT 'corp',
                host            TEXT DEFAULT '',
                synced_users    INTEGER NOT NULL DEFAULT 0,
                throttled_users INTEGER NOT NULL DEFAULT 0,
                version         TEXT DEFAULT '',
                last_seen       TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        # Serialize schema inspection and migration across Gunicorn workers.
        conn.execute("BEGIN IMMEDIATE")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(tokens)").fetchall()}
        token_migrations = {
            "ip_limit": "INTEGER DEFAULT 0",
            "include_regex": "TEXT DEFAULT ''",
            "exclude_regex": "TEXT DEFAULT ''",
            "traffic_limit_gb": "REAL DEFAULT 0",
            "last_access": "TEXT DEFAULT ''",
            "access_count": "INTEGER DEFAULT 0",
            "last_ip": "TEXT DEFAULT ''",
            "last_ua": "TEXT DEFAULT ''",
            "pool": "TEXT NOT NULL DEFAULT 'personal'",
            "dept": "TEXT DEFAULT ''",
            "client_uuid": "TEXT DEFAULT ''",
            "daily_quota_gb": "REAL NOT NULL DEFAULT -1",
            "throttle_rate": "TEXT DEFAULT ''",
            "xhs_default_region": "TEXT DEFAULT ''",
        }
        for col, defn in token_migrations.items():
            if col not in cols:
                conn.execute(f"ALTER TABLE tokens ADD COLUMN {col} {defn}")

        # 为尚未拥有 client_uuid 的存量/企业 token 补齐唯一 UUID
        missing_uuids = conn.execute("SELECT id FROM tokens WHERE COALESCE(client_uuid, '') = ''").fetchall()
        for r in missing_uuids:
            conn.execute("UPDATE tokens SET client_uuid=? WHERE id=?", (str(_uuid.uuid4()), r["id"]))

        ncols = {r["name"] for r in conn.execute("PRAGMA table_info(nodes)").fetchall()}
        node_migrations = {
            "domain": "TEXT DEFAULT ''",
            "real_ip": "TEXT DEFAULT ''",
            "isp": "TEXT DEFAULT ''",
            "note": "TEXT DEFAULT ''",
            "source_id": "TEXT DEFAULT ''",
            "source_key": "TEXT DEFAULT ''",
            "source_active": "INTEGER NOT NULL DEFAULT 1",
            "pool": "TEXT NOT NULL DEFAULT 'personal'",
            "multi_user": "INTEGER NOT NULL DEFAULT 0",
        }
        for col, defn in node_migrations.items():
            if col not in ncols:
                conn.execute(f"ALTER TABLE nodes ADD COLUMN {col} {defn}")

        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_nodes_source ON nodes(source_id, source_key) WHERE source_id != ''")
        clean_stored_templates(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_enabled_sort ON nodes(enabled, sort_order, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_pool ON nodes(pool, enabled, sort_order, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tokens_pool ON tokens(pool, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_identity ON nodes(server, port, type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tpl_hist_target ON template_history(target, id DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_traffic_day ON token_traffic_daily(day, token_id)")


# ---------------- 节点操作 ----------------
def node_to_dict(row):
    d = dict(row)
    d.pop("real_ip", None)
    d["params"] = json.loads(d.get("params") or "{}")
    d["params"].pop("prikey", None)
    d["enabled"] = bool(d["enabled"])
    d["pool"] = normalize_pool(d.get("pool"))
    d["multi_user"] = bool(d.get("multi_user", 0))
    return d


def list_nodes(only_enabled=False, pool=None):
    with get_db() as conn:
        clauses, params = [], []
        if only_enabled:
            clauses.append("enabled = 1 AND source_active = 1")
        if pool in VALID_POOLS:
            clauses.append("pool = ?")
            params.append(pool)
        sql = "SELECT * FROM nodes"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY sort_order ASC, id ASC"
        return [node_to_dict(r) for r in conn.execute(sql, params).fetchall()]


def get_node(node_id):
    with get_db() as conn:
        r = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
        return node_to_dict(r) if r else None


def create_node(data):
    pool = normalize_pool(data.get("pool"))
    multi_user = 1 if data.get("multi_user", False) else 0
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO nodes (name, type, server, domain, real_ip, port, region, params, enabled, sort_order, note, pool, multi_user)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["name"], data["type"], data["server"],
                data.get("domain", ""), data.get("real_ip", ""),
                int(data["port"]),
                data.get("region", "other"),
                json.dumps(data.get("params", {}), ensure_ascii=False),
                1 if data.get("enabled", True) else 0,
                int(data.get("sort_order", 0)),
                data.get("note", ""),
                pool,
                multi_user,
            ),
        )
        return cur.lastrowid


def update_node(node_id, data):
    pool_val = normalize_pool(data["pool"]) if "pool" in data and data["pool"] is not None else None
    mu_val = (1 if data["multi_user"] else 0) if "multi_user" in data and data["multi_user"] is not None else None
    with get_db() as conn:
        conn.execute(
            """UPDATE nodes SET name=?, type=?, server=?, domain=?, real_ip=COALESCE(?,real_ip), port=?, region=?,
               params=?, enabled=?, sort_order=?, note=?, pool=COALESCE(?,pool), multi_user=COALESCE(?,multi_user),
               updated_at=CURRENT_TIMESTAMP
               WHERE id=?""",
            (
                data["name"], data["type"], data["server"],
                data.get("domain", ""), data.get("real_ip"),
                int(data["port"]),
                data.get("region", "other"),
                json.dumps(data.get("params", {}), ensure_ascii=False),
                1 if data.get("enabled", True) else 0,
                int(data.get("sort_order", 0)),
                data.get("note", ""),
                pool_val,
                mu_val,
                node_id,
            ),
        )


def delete_node(node_id):
    with get_db() as conn:
        conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))


def list_nodes_by_ids(ids):
    clean_ids = [int(i) for i in ids]
    if not clean_ids:
        return []
    placeholders = ",".join("?" for _ in clean_ids)
    with get_db() as conn:
        rows = conn.execute(f"SELECT * FROM nodes WHERE id IN ({placeholders})", clean_ids).fetchall()
        return [node_to_dict(r) for r in rows]


def delete_nodes(ids):
    clean_ids = [int(i) for i in ids]
    if not clean_ids:
        return 0
    placeholders = ",".join("?" for _ in clean_ids)
    with get_db() as conn:
        cur = conn.execute(f"DELETE FROM nodes WHERE id IN ({placeholders})", clean_ids)
        return cur.rowcount


def bulk_update_nodes(ids, fields):
    clean_ids = [int(i) for i in ids]
    allowed = {"enabled", "region", "pool", "multi_user"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed:
            if k == "pool":
                v = normalize_pool(v)
            elif k == "multi_user":
                v = 1 if v else 0
            sets.append(f"{k}=?")
            vals.append(v)
    if not clean_ids or not sets:
        return 0
    sets.append("updated_at=CURRENT_TIMESTAMP")
    placeholders = ",".join("?" for _ in clean_ids)
    with get_db() as conn:
        cur = conn.execute(
            f"UPDATE nodes SET {', '.join(sets)} WHERE id IN ({placeholders})",
            vals + clean_ids)
        return cur.rowcount


def delete_nodes_by_name_prefix(prefix):
    with get_db() as conn:
        esc = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        cur = conn.execute(
            "DELETE FROM nodes WHERE name LIKE ? ESCAPE '\\'", (esc + "%",))
        return cur.rowcount


def upsert_node_by_identity(data):
    from node_sync import sync_nodes
    result = sync_nodes([data], pool=data.get("pool", "personal"))["results"][0]
    return result["id"], result["created"]


# ---------------- 企业策略配置 ----------------
def get_corp_policy():
    raw = get_setting("corp_policy")
    merged = json.loads(json.dumps(DEFAULT_CORP_POLICY))
    if raw:
        try:
            saved = json.loads(raw)
            if isinstance(saved, dict):
                dl = saved.pop("downloads", None)
                merged.update(saved)
                if isinstance(dl, dict):
                    for os_key in ("windows", "macos", "android", "ios"):
                        if isinstance(dl.get(os_key), list):
                            merged["downloads"][os_key] = dl[os_key]
        except Exception:
            pass
    return merged


def set_corp_policy(patch_data):
    cur = get_corp_policy()
    if not isinstance(patch_data, dict):
        return cur
    if "default_daily_quota_gb" in patch_data:
        cur["default_daily_quota_gb"] = max(0.0, float(patch_data["default_daily_quota_gb"] or 0))
    if "default_throttle_rate" in patch_data:
        cur["default_throttle_rate"] = str(patch_data["default_throttle_rate"] or "2mbps").strip()[:32]
    if "utc_offset" in patch_data:
        off = str(patch_data["utc_offset"] or "+08:00").strip()
        if re.fullmatch(r"[+-]\d{2}:\d{2}", off):
            cur["utc_offset"] = off
    if "corp_sub_base_url" in patch_data:
        cur["corp_sub_base_url"] = str(patch_data["corp_sub_base_url"] or "").strip().rstrip("/")[:200]
    if "default_ip_limit_24h" in patch_data:
        cur["default_ip_limit_24h"] = max(0, int(patch_data["default_ip_limit_24h"] or 0))
    if "ip_over_action" in patch_data and patch_data["ip_over_action"] in ("warn", "pause"):
        cur["ip_over_action"] = patch_data["ip_over_action"]
    if "xhs_allowed_regions" in patch_data and isinstance(patch_data["xhs_allowed_regions"], list):
        regions = [str(r).strip().lower() for r in patch_data["xhs_allowed_regions"] if str(r).strip()]
        cur["xhs_allowed_regions"] = regions or ["us"]
    for bkey in ("block_bt", "block_smtp", "block_games"):
        if bkey in patch_data:
            cur[bkey] = bool(patch_data[bkey])
    if "onboarding_notice" in patch_data:
        cur["onboarding_notice"] = str(patch_data["onboarding_notice"] or "").strip()[:500]
    if "downloads" in patch_data and isinstance(patch_data["downloads"], dict):
        for os_key in ("windows", "macos", "android", "ios"):
            items = patch_data["downloads"].get(os_key)
            if isinstance(items, list):
                cleaned = []
                for it in items[:8]:
                    if isinstance(it, dict) and str(it.get("name", "")).strip():
                        cleaned.append({
                            "name": str(it.get("name", "")).strip()[:80],
                            "version": str(it.get("version", "")).strip()[:30],
                            "url": str(it.get("url", "")).strip()[:500],
                            "code": str(it.get("code", "")).strip()[:40],
                            "note": str(it.get("note", "")).strip()[:200],
                            "recommended": bool(it.get("recommended", False)),
                        })
                cur["downloads"][os_key] = cleaned
    set_setting("corp_policy", json.dumps(cur, ensure_ascii=False))
    return cur


def effective_daily_quota_gb(tok, policy=None):
    """返回该 token 当日生效的高速流量配额(GB); 0 表示不限额。"""
    if normalize_pool(tok.get("pool")) != "corp":
        return 0.0
    q = tok.get("daily_quota_gb")
    if q is not None and float(q) >= 0:
        return float(q)
    policy = policy or get_corp_policy()
    return float(policy.get("default_daily_quota_gb") or 0)


def effective_throttle_rate(tok, policy=None):
    r = (tok.get("throttle_rate") or "").strip()
    if r:
        return r
    policy = policy or get_corp_policy()
    return str(policy.get("default_throttle_rate") or "2mbps")


# ---------------- Token 操作 ----------------
def token_to_dict(row):
    d = dict(row)
    d["node_filter"] = json.loads(d.get("node_filter") or "[]")
    d["region_filter"] = json.loads(d.get("region_filter") or "[]")
    d["enabled"] = bool(d["enabled"])
    d["ip_limit"] = d.get("ip_limit") or 0
    d["pool"] = normalize_pool(d.get("pool"))
    d["dept"] = d.get("dept") or ""
    d["client_uuid"] = d.get("client_uuid") or ""
    d["daily_quota_gb"] = float(d["daily_quota_gb"]) if d.get("daily_quota_gb") is not None else -1.0
    d["throttle_rate"] = d.get("throttle_rate") or ""
    d["xhs_default_region"] = d.get("xhs_default_region") or ""
    return d


def _enrich_tokens(toks, conn, policy):
    today = current_policy_day(policy.get("utc_offset", "+08:00"))
    ipc_all = {r["token_id"]: r["c"] for r in
               conn.execute("SELECT token_id, COUNT(*) c FROM token_ips GROUP BY token_id").fetchall()}
    ipc_24h = {r["token_id"]: r["c"] for r in
               conn.execute("SELECT token_id, COUNT(*) c FROM token_ips WHERE last_seen >= datetime('now', '-24 hours') GROUP BY token_id").fetchall()}
    today_tf = {r["token_id"]: (int(r["up_bytes"]), int(r["down_bytes"])) for r in
                conn.execute("SELECT token_id, up_bytes, down_bytes FROM token_traffic_daily WHERE day=?", (today,)).fetchall()}

    now = datetime.now()
    for t in toks:
        t["ip_count"] = ipc_all.get(t["id"], 0)
        t["ip_count_24h"] = ipc_24h.get(t["id"], 0)
        up_b, down_b = today_tf.get(t["id"], (0, 0))
        t["today_up_bytes"] = up_b
        t["today_down_bytes"] = down_b
        t["today_total_bytes"] = up_b + down_b

        eff_q = effective_daily_quota_gb(t, policy)
        t["effective_quota_gb"] = eff_q
        t["throttled"] = bool(t["pool"] == "corp" and eff_q > 0 and (up_b + down_b) >= int(eff_q * (1024 ** 3)))
        t["effective_throttle_rate"] = effective_throttle_rate(t, policy) if t["pool"] == "corp" else ""

        t["days_left"] = None
        t["expiring"] = False
        t["expired"] = False
        if t.get("expire_at"):
            try:
                exp = datetime.fromisoformat(t["expire_at"])
                delta = (exp - now).total_seconds() / 86400
                t["days_left"] = round(delta, 1)
                if delta < 0:
                    t["expired"] = True
                elif delta <= 7:
                    t["expiring"] = True
            except Exception:
                pass
        # 企业空间按滚动 24h 活跃 IP 判定是否超限（防手机基站历史累加误报）；个人空间保持历史口径兼容
        active_ips = t["ip_count_24h"] if t["pool"] == "corp" else t["ip_count"]
        limit_ips = t["ip_limit"] or (policy.get("default_ip_limit_24h", 0) if t["pool"] == "corp" else 0)
        t["effective_ip_limit"] = limit_ips
        t["ip_over"] = bool(limit_ips and active_ips > limit_ips)
    return toks


def list_tokens(pool=None):
    policy = get_corp_policy()
    with get_db() as conn:
        if pool in VALID_POOLS:
            rows = conn.execute("SELECT * FROM tokens WHERE pool=? ORDER BY id ASC", (pool,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM tokens ORDER BY id ASC").fetchall()
        toks = [token_to_dict(r) for r in rows]
        return _enrich_tokens(toks, conn, policy)


def get_token(token_str):
    policy = get_corp_policy()
    with get_db() as conn:
        r = conn.execute("SELECT * FROM tokens WHERE token = ?", (token_str,)).fetchone()
        if not r:
            return None
        return _enrich_tokens([token_to_dict(r)], conn, policy)[0]


def get_token_by_id(token_id):
    policy = get_corp_policy()
    with get_db() as conn:
        r = conn.execute("SELECT * FROM tokens WHERE id = ?", (int(token_id),)).fetchone()
        if not r:
            return None
        return _enrich_tokens([token_to_dict(r)], conn, policy)[0]


def create_token(label="", node_filter=None, region_filter=None, expire_at=None,
                 include_regex="", exclude_regex="", traffic_limit_gb=0, ip_limit=0,
                 pool="personal", dept="", daily_quota_gb=-1, throttle_rate="",
                 xhs_default_region="", client_uuid=""):
    token_str = secrets.token_urlsafe(24)
    c_uuid = (client_uuid or "").strip() or str(_uuid.uuid4())
    pool_clean = normalize_pool(pool)
    dq = float(daily_quota_gb) if daily_quota_gb is not None and daily_quota_gb != "" else -1.0
    with get_db() as conn:
        conn.execute(
            """INSERT INTO tokens (token, label, node_filter, region_filter, expire_at,
                                   include_regex, exclude_regex, traffic_limit_gb, ip_limit,
                                   pool, dept, client_uuid, daily_quota_gb, throttle_rate, xhs_default_region)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (token_str, label,
             json.dumps(node_filter or []),
             json.dumps(region_filter or []),
             expire_at, include_regex or "", exclude_regex or "",
             float(traffic_limit_gb or 0), int(ip_limit or 0),
             pool_clean, (dept or "").strip()[:60], c_uuid, dq,
             (throttle_rate or "").strip()[:32], (xhs_default_region or "").strip().lower()[:16]),
        )
    return token_str


def batch_create_corp_tokens(entries):
    """批量创建企业员工令牌。entries: [{label, dept?, daily_quota_gb?, xhs_default_region?}]"""
    created = []
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for item in entries:
            label = str(item.get("label") or "").strip()[:80]
            if not label:
                continue
            dept = str(item.get("dept") or "").strip()[:60]
            dq_raw = item.get("daily_quota_gb", -1)
            try:
                dq = float(dq_raw) if dq_raw not in (None, "") else -1.0
            except (TypeError, ValueError):
                dq = -1.0
            xhs_reg = str(item.get("xhs_default_region") or "").strip().lower()[:16]
            tok_str = secrets.token_urlsafe(24)
            c_uuid = str(_uuid.uuid4())
            cur = conn.execute(
                """INSERT INTO tokens (token, label, pool, dept, client_uuid, daily_quota_gb, xhs_default_region)
                   VALUES (?, ?, 'corp', ?, ?, ?, ?)""",
                (tok_str, label, dept, c_uuid, dq, xhs_reg),
            )
            created.append({
                "id": cur.lastrowid,
                "label": label,
                "dept": dept,
                "token": tok_str,
                "client_uuid": c_uuid,
                "daily_quota_gb": dq,
                "xhs_default_region": xhs_reg,
            })
    return created


def set_token_enabled(token_id, enabled):
    with get_db() as conn:
        conn.execute("UPDATE tokens SET enabled=? WHERE id=?",
                     (1 if enabled else 0, token_id))


UNSET = object()


def update_token(token_id, label=None, node_filter=None, region_filter=None, expire_at=UNSET,
                 include_regex=None, exclude_regex=None, traffic_limit_gb=None, ip_limit=None,
                 dept=None, daily_quota_gb=None, throttle_rate=None, xhs_default_region=None):
    with get_db() as conn:
        sets, vals = [], []
        if label is not None:
            sets.append("label=?"); vals.append(label)
        if node_filter is not None:
            sets.append("node_filter=?"); vals.append(json.dumps(node_filter))
        if region_filter is not None:
            sets.append("region_filter=?"); vals.append(json.dumps(region_filter))
        if expire_at is not UNSET:
            sets.append("expire_at=?"); vals.append(expire_at or None)
        if include_regex is not None:
            sets.append("include_regex=?"); vals.append(include_regex)
        if exclude_regex is not None:
            sets.append("exclude_regex=?"); vals.append(exclude_regex)
        if traffic_limit_gb is not None:
            sets.append("traffic_limit_gb=?"); vals.append(float(traffic_limit_gb or 0))
        if ip_limit is not None:
            sets.append("ip_limit=?"); vals.append(int(ip_limit or 0))
        if dept is not None:
            sets.append("dept=?"); vals.append(str(dept).strip()[:60])
        if daily_quota_gb is not None:
            sets.append("daily_quota_gb=?"); vals.append(float(daily_quota_gb))
        if throttle_rate is not None:
            sets.append("throttle_rate=?"); vals.append(str(throttle_rate).strip()[:32])
        if xhs_default_region is not None:
            sets.append("xhs_default_region=?"); vals.append(str(xhs_default_region).strip().lower()[:16])
        if not sets:
            return
        vals.append(token_id)
        conn.execute(f"UPDATE tokens SET {', '.join(sets)} WHERE id=?", vals)


def rotate_token(token_id, rotate_uuid=False):
    new_tok = secrets.token_urlsafe(24)
    with get_db() as conn:
        if rotate_uuid:
            cur = conn.execute(
                """UPDATE tokens SET token=?, client_uuid=?, last_access=NULL, access_count=0,
                   last_ip='', last_ua='' WHERE id=?""",
                (new_tok, str(_uuid.uuid4()), token_id),
            )
        else:
            cur = conn.execute(
                """UPDATE tokens SET token=?, last_access=NULL, access_count=0,
                   last_ip='', last_ua='' WHERE id=?""",
                (new_tok, token_id),
            )
        if cur.rowcount == 0:
            return None
        conn.execute("DELETE FROM token_ips WHERE token_id=?", (token_id,))
    return new_tok


def delete_token(token_id):
    with get_db() as conn:
        conn.execute("DELETE FROM token_ips WHERE token_id=?", (token_id,))
        conn.execute("DELETE FROM token_traffic_daily WHERE token_id=?", (token_id,))
        conn.execute("DELETE FROM tokens WHERE id=?", (token_id,))


def touch_token(token_str, ip="", ua=""):
    with get_db() as conn:
        conn.execute(
            """UPDATE tokens SET last_access=CURRENT_TIMESTAMP, access_count=access_count+1,
               last_ip=?, last_ua=? WHERE token=?""",
            ((ip or "")[:120], (ua or "")[:300], token_str),
        )
        if ip:
            row = conn.execute("SELECT id FROM tokens WHERE token=?", (token_str,)).fetchone()
            if row:
                conn.execute(
                    """INSERT INTO token_ips (token_id, ip, first_seen, last_seen, hits)
                       VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
                       ON CONFLICT(token_id, ip) DO UPDATE SET
                         last_seen=CURRENT_TIMESTAMP, hits=hits+1""",
                    (row["id"], ip[:120]),
                )


def token_ip_count(token_id):
    with get_db() as conn:
        r = conn.execute("SELECT COUNT(*) c FROM token_ips WHERE token_id=?", (token_id,)).fetchone()
        return r["c"] if r else 0


def token_ips(token_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT ip, first_seen, last_seen, hits FROM token_ips WHERE token_id=? ORDER BY last_seen DESC",
            (token_id,)).fetchall()
        return [dict(r) for r in rows]


def token_valid(tok):
    return token_status(tok) == "ok"


def token_status(tok):
    if not tok:
        return "notfound"
    if not tok["enabled"]:
        return "disabled"
    if tok["expire_at"]:
        try:
            if datetime.fromisoformat(tok["expire_at"]) < datetime.now():
                return "expired"
        except ValueError:
            pass
    return "ok"


# ---------------- 节点端 sub-agent 流量记账与心跳 ----------------
def record_agent_traffic(source_id, stats, host="", version="", synced_users=0, throttled_users=0):
    """原子累加各员工当日上下行流量并更新节点 Agent 心跳。"""
    policy = get_corp_policy()
    day = current_policy_day(policy.get("utc_offset", "+08:00"))
    accepted = 0
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for item in (stats or []):
            if not isinstance(item, dict):
                continue
            tid = int(item.get("token_id") or 0)
            up_b = max(0, int(item.get("up") or 0))
            down_b = max(0, int(item.get("down") or 0))
            if tid <= 0 or (up_b == 0 and down_b == 0):
                continue
            conn.execute(
                """INSERT INTO token_traffic_daily (token_id, day, up_bytes, down_bytes, updated_at)
                   VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(token_id, day) DO UPDATE SET
                     up_bytes = token_traffic_daily.up_bytes + excluded.up_bytes,
                     down_bytes = token_traffic_daily.down_bytes + excluded.down_bytes,
                     updated_at = CURRENT_TIMESTAMP""",
                (tid, day, up_b, down_b),
            )
            accepted += 1
        if source_id:
            conn.execute(
                """INSERT INTO agent_heartbeats (source_id, pool, host, synced_users, throttled_users, version, last_seen)
                   VALUES (?, 'corp', ?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(source_id) DO UPDATE SET
                     host=excluded.host,
                     synced_users=excluded.synced_users,
                     throttled_users=excluded.throttled_users,
                     version=excluded.version,
                     last_seen=CURRENT_TIMESTAMP""",
                (str(source_id)[:128], str(host)[:120], int(synced_users), int(throttled_users), str(version)[:32]),
            )
        # 自动清理 60 天以前的日流量流水，保持 SQLite 轻量
        cutoff = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
        conn.execute("DELETE FROM token_traffic_daily WHERE day < ?", (cutoff,))
    return {"day": day, "accepted": accepted}


def list_corp_traffic_ranking(day=None, limit=50):
    policy = get_corp_policy()
    target_day = day or current_policy_day(policy.get("utc_offset", "+08:00"))
    since_30d = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    with get_db() as conn:
        rows_day = conn.execute(
            """SELECT t.id AS token_id, t.label, t.dept, t.daily_quota_gb, t.throttle_rate,
                      COALESCE(d.up_bytes, 0) AS up_bytes, COALESCE(d.down_bytes, 0) AS down_bytes,
                      (COALESCE(d.up_bytes, 0) + COALESCE(d.down_bytes, 0)) AS total_bytes
               FROM tokens t
               LEFT JOIN token_traffic_daily d ON d.token_id = t.id AND d.day = ?
               WHERE t.pool = 'corp'
               ORDER BY total_bytes DESC, t.id ASC LIMIT ?""",
            (target_day, int(limit)),
        ).fetchall()
        map_30d = {
            r["token_id"]: int(r["sum_bytes"])
            for r in conn.execute(
                """SELECT token_id, SUM(up_bytes + down_bytes) AS sum_bytes
                   FROM token_traffic_daily WHERE day >= ? GROUP BY token_id""",
                (since_30d,),
            ).fetchall()
        }
        agents = [dict(r) for r in conn.execute("SELECT * FROM agent_heartbeats ORDER BY last_seen DESC").fetchall()]

    ranking = []
    for r in rows_day:
        d = dict(r)
        d["pool"] = "corp"
        eq = effective_daily_quota_gb(d, policy)
        d["effective_quota_gb"] = eq
        d["throttled"] = bool(eq > 0 and d["total_bytes"] >= int(eq * (1024 ** 3)))
        d["effective_throttle_rate"] = effective_throttle_rate(d, policy)
        d["month_bytes"] = map_30d.get(d["token_id"], 0)
        ranking.append(d)
    return {"day": target_day, "ranking": ranking, "agents": agents}


# ---------------- Settings & Templates (按 pool 隔离) ----------------
def get_setting(key, default=None):
    with get_db() as conn:
        r = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default


def set_setting(key, value):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def _tpl_setting_key(target, pool="personal"):
    return f"template:corp:{target}" if normalize_pool(pool) == "corp" else f"template:{target}"


def _tpl_hist_key(target, pool="personal"):
    return f"corp:{target}" if normalize_pool(pool) == "corp" else target


def get_template(target, pool="personal"):
    return sanitize_template(target, get_setting(_tpl_setting_key(target, pool)))


def set_template(target, content, record_history=False, note="", pool="personal"):
    clean = sanitize_template(target, content)
    skey = _tpl_setting_key(target, pool)
    hkey = _tpl_hist_key(target, pool)
    with get_db() as conn:
        if record_history:
            cur_row = conn.execute("SELECT value FROM settings WHERE key=?", (skey,)).fetchone()
            old_val = cur_row["value"] if cur_row else None
            if old_val is not None and old_val != clean:
                conn.execute(
                    "INSERT INTO template_history (target, content, note) VALUES (?, ?, ?)",
                    (hkey, sanitize_template(target, old_val), (note or "修改前自动备份")[:80]),
                )
                conn.execute(
                    """DELETE FROM template_history WHERE target=? AND id NOT IN (
                        SELECT id FROM template_history WHERE target=? ORDER BY id DESC LIMIT 10
                    )""",
                    (hkey, hkey),
                )
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (skey, clean),
        )


def list_template_history(target, pool="personal"):
    hkey = _tpl_hist_key(target, pool)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, target, LENGTH(content) AS size, note, created_at FROM template_history WHERE target=? ORDER BY id DESC LIMIT 10",
            (hkey,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_template_history_item(target, hist_id, pool="personal"):
    hkey = _tpl_hist_key(target, pool)
    with get_db() as conn:
        r = conn.execute(
            "SELECT id, target, content, note, created_at FROM template_history WHERE target=? AND id=?",
            (hkey, int(hist_id)),
        ).fetchone()
        return dict(r) if r else None


def list_sync_logs(limit=30):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM sync_logs ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [dict(r) for r in rows]


def get_known_isp_map():
    with get_db() as conn:
        rows = conn.execute("SELECT server, real_ip, isp FROM nodes WHERE isp != ''").fetchall()
    mp = {}
    for r in rows:
        if r["server"]:
            mp[r["server"]] = r["isp"]
        if r["real_ip"]:
            mp[r["real_ip"]] = r["isp"]
    return mp


def init_templates(defaults: dict, pool="personal"):
    for target, content in defaults.items():
        if get_template(target, pool=pool) is None:
            set_template(target, content, pool=pool)


DEFAULT_CLASH_RULES = [
    {"rule": "netflix", "target": "流媒体"},
    {"rule": "disney", "target": "流媒体"},
    {"rule": "hbo", "target": "流媒体"},
    {"rule": "youtube", "target": "流媒体"},
    {"rule": "spotify", "target": "流媒体"},
    {"rule": "bahamut", "target": "港台流媒体"},
    {"rule": "paypal", "target": "us"},
    {"rule": "google", "target": "兜底"},
    {"rule": "telegram", "target": "兜底"},
    {"rule": "github", "target": "兜底"},
    {"rule": "openai", "target": "兜底"},
]


def get_clash_rules():
    raw = get_setting("clash_rules")
    if raw is None:
        return list(DEFAULT_CLASH_RULES)
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return list(DEFAULT_CLASH_RULES)


def set_clash_rules(rules):
    set_setting("clash_rules", json.dumps(rules, ensure_ascii=False))


def init_clash_rules():
    if get_setting("clash_rules") is None:
        set_clash_rules(DEFAULT_CLASH_RULES)
