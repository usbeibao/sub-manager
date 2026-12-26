import copy
from rich_templates import (
    CERT_SECRET_RE, strip_mitm_sections,
    build_loon_template, build_quanx_template, build_shadowrocket_template, reorder_clash_manual_group, ensure_clash_top_groups,
)
import ipaddress
import calendar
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
from datetime import datetime, timedelta, timezone, date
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
    "ip_over_action": "warn",
    "auto_rotate_days": 7,
    "rotate_grace_hours": 48,
    "show_guide_raw_nodes": False,
    "ios_appstore_note": "iPhone / iPad 受苹果系统限制仅支持从 App Store 下载客户端（推荐 Shadowrocket 或 Loon）。请使用非国区 Apple ID 登录 App Store 商店搜索下载，切勿在系统「设置 → iCloud」中登录共享账号。",
    "ios_guide_url": "",
    "office_ips": [],  # "warn" | "pause"
    "xhs_allowed_regions": ["us", "uk", "nz", "it"],
    "block_bt": True,
    "block_smtp": True,
    "block_games": True,
    "block_speedtest": True,
    "block_os_updates": False,
    "block_porn": False,
    "block_cn_return": False,
    "custom_block_domains": [],
    "custom_block_ips": [],
    "custom_allow_domains": [],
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

            CREATE TABLE IF NOT EXISTS token_proxy_ips (
                token_id   INTEGER NOT NULL,
                ip         TEXT NOT NULL,
                source_id  TEXT DEFAULT '',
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

            -- 单台服务器机房账单周期与月流量包配置表
            CREATE TABLE IF NOT EXISTS server_billing (
                host              TEXT PRIMARY KEY,
                label             TEXT DEFAULT '',
                pool              TEXT NOT NULL DEFAULT 'corp',
                billing_day       INTEGER NOT NULL DEFAULT 1,
                monthly_quota_gb  REAL NOT NULL DEFAULT 0,
                billing_mode      TEXT NOT NULL DEFAULT 'both',
                warn_pct          INTEGER NOT NULL DEFAULT 80,
                calibration_bytes INTEGER NOT NULL DEFAULT 0,
                calibration_cycle TEXT DEFAULT '',
                nic_name          TEXT DEFAULT '',
                note              TEXT DEFAULT '',
                updated_at        TEXT DEFAULT CURRENT_TIMESTAMP
            );

            -- 单台服务器按日物理网卡与代理净荷流量流水表 (保留最近 95 天)
            CREATE TABLE IF NOT EXISTS server_traffic_daily (
                host            TEXT NOT NULL,
                day             TEXT NOT NULL,
                rx_bytes        INTEGER NOT NULL DEFAULT 0,
                tx_bytes        INTEGER NOT NULL DEFAULT 0,
                xray_up_bytes   INTEGER NOT NULL DEFAULT 0,
                xray_down_bytes INTEGER NOT NULL DEFAULT 0,
                updated_at      TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (host, day)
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
            "last_proxy_seen": "TEXT DEFAULT ''",
            "prev_client_uuid": "TEXT DEFAULT ''",
            "prev_uuid_invalid_after": "TEXT DEFAULT ''",
            "uuid_rotated_at": "TEXT DEFAULT ''",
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

        hb_cols = {r["name"] for r in conn.execute("PRAGMA table_info(agent_heartbeats)").fetchall()}
        if "online_users" not in hb_cols:
            conn.execute("ALTER TABLE agent_heartbeats ADD COLUMN online_users INTEGER NOT NULL DEFAULT 0")
        if "reload_mode" not in hb_cols:
            conn.execute("ALTER TABLE agent_heartbeats ADD COLUMN reload_mode TEXT DEFAULT ''")
        conn.execute("UPDATE tokens SET uuid_rotated_at=CURRENT_TIMESTAMP WHERE COALESCE(uuid_rotated_at, '') = ''")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_nodes_source ON nodes(source_id, source_key) WHERE source_id != ''")
        clean_stored_templates(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_enabled_sort ON nodes(enabled, sort_order, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_pool ON nodes(pool, enabled, sort_order, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tokens_pool ON tokens(pool, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_identity ON nodes(server, port, type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tpl_hist_target ON template_history(target, id DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_traffic_day ON token_traffic_daily(day, token_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_srv_traffic_day ON server_traffic_daily(host, day)")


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
def parse_office_networks(raw_list) -> list:
    nets = []
    for item in (raw_list or []):
        s = str(item or "").strip()
        if not s:
            continue
        try:
            nets.append(ipaddress.ip_network(s, strict=False))
        except ValueError:
            continue
    return nets


def is_office_ip(ip_str: str, office_nets: list) -> bool:
    if not ip_str or not office_nets:
        return False
    try:
        ip_obj = ipaddress.ip_address(str(ip_str).strip().split("%")[0])
    except ValueError:
        return False
    return any(ip_obj.version == net.version and ip_obj in net for net in office_nets)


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
    if "auto_rotate_days" in patch_data:
        cur["auto_rotate_days"] = max(0, min(365, int(patch_data["auto_rotate_days"] or 0)))
    if "rotate_grace_hours" in patch_data:
        cur["rotate_grace_hours"] = max(0, min(168, int(patch_data["rotate_grace_hours"] or 0)))
    if "show_guide_raw_nodes" in patch_data:
        cur["show_guide_raw_nodes"] = bool(patch_data["show_guide_raw_nodes"])
    if "office_ips" in patch_data:
        raw_o = patch_data["office_ips"]
        parts = raw_o if isinstance(raw_o, list) else re.split(r"[\r\n,;]+", str(raw_o or ""))
        cleaned_o = []
        for p in parts[:100]:
            s = str(p).split("#", 1)[0].strip()
            if not s:
                continue
            try:
                net_str = str(ipaddress.ip_network(s, strict=False))
            except ValueError as exc:
                raise ValueError(f"无效的办公室白名单 IP/网段: {s}") from exc
            if net_str not in cleaned_o:
                cleaned_o.append(net_str)
        cur["office_ips"] = cleaned_o
    if "xhs_allowed_regions" in patch_data and isinstance(patch_data["xhs_allowed_regions"], list):
        regions = [str(r).strip().lower() for r in patch_data["xhs_allowed_regions"] if str(r).strip()]
        cur["xhs_allowed_regions"] = regions or ["us"]
    for bkey in ("block_bt", "block_smtp", "block_games", "block_speedtest", "block_os_updates", "block_porn", "block_cn_return"):
        if bkey in patch_data:
            cur[bkey] = bool(patch_data[bkey])
    if any(k in patch_data for k in ("custom_block_domains", "custom_block_ips", "custom_allow_domains")):
        import l7_rules
        bd, bi, ad = l7_rules.validate_and_clean_lists(
            patch_data.get("custom_block_domains", cur.get("custom_block_domains", [])),
            patch_data.get("custom_block_ips", cur.get("custom_block_ips", [])),
            patch_data.get("custom_allow_domains", cur.get("custom_allow_domains", [])),
        )
        cur["custom_block_domains"] = bd
        cur["custom_block_ips"] = bi
        cur["custom_allow_domains"] = ad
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
    office_nets = parse_office_networks(policy.get("office_ips"))

    ipc_all = {r["token_id"]: r["c"] for r in
               conn.execute("SELECT token_id, COUNT(*) c FROM token_ips GROUP BY token_id").fetchall()}
    proxy_ipc_all = {r["token_id"]: r["c"] for r in
                     conn.execute("SELECT token_id, COUNT(*) c FROM token_proxy_ips GROUP BY token_id").fetchall()}
    online_ids = {r["id"] for r in conn.execute(
        "SELECT id FROM tokens WHERE COALESCE(last_proxy_seen, '') != '' AND last_proxy_seen >= datetime('now', '-3 minutes')"
    ).fetchall()}

    ips_24h_map = {}
    for tbl in ("token_ips", "token_proxy_ips"):
        for r in conn.execute(f"SELECT token_id, ip FROM {tbl} WHERE last_seen >= datetime('now', '-24 hours')").fetchall():
            ips_24h_map.setdefault(r["token_id"], set()).add(r["ip"])

    today_tf = {r["token_id"]: (int(r["up_bytes"]), int(r["down_bytes"])) for r in
                conn.execute("SELECT token_id, up_bytes, down_bytes FROM token_traffic_daily WHERE day=?", (today,)).fetchall()}

    now = datetime.now()
    for t in toks:
        tid = t["id"]
        t["ip_count"] = ipc_all.get(tid, 0)
        t["proxy_ip_count"] = proxy_ipc_all.get(tid, 0)
        u_24h = ips_24h_map.get(tid, set())
        ext_24h = {ip for ip in u_24h if not is_office_ip(ip, office_nets)} if office_nets else u_24h
        t["ip_count_24h"] = len(u_24h)
        t["ext_ip_count_24h"] = len(ext_24h)

        up_b, down_b = today_tf.get(tid, (0, 0))
        t["today_up_bytes"] = up_b
        t["today_down_bytes"] = down_b
        t["today_total_bytes"] = up_b + down_b

        t["is_online"] = (tid in online_ids)
        t["proxy_activated"] = bool(t.get("last_proxy_seen") or (up_b + down_b) > 0)
        t["activated"] = bool(t["proxy_activated"] or (t.get("access_count") or 0) > 0)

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
        active_ips = t["ext_ip_count_24h"] if t["pool"] == "corp" else t["ip_count"]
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
        if rotate_uuid:
            conn.execute("DELETE FROM token_proxy_ips WHERE token_id=?", (token_id,))
    return new_tok


def delete_token(token_id):
    with get_db() as conn:
        conn.execute("DELETE FROM token_ips WHERE token_id=?", (token_id,))
        conn.execute("DELETE FROM token_proxy_ips WHERE token_id=?", (token_id,))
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
    office_nets = parse_office_networks(get_corp_policy().get("office_ips"))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT ip, first_seen, last_seen, hits FROM token_ips WHERE token_id=? ORDER BY last_seen DESC",
            (token_id,)).fetchall()
    return [{**dict(r), "is_office": is_office_ip(r["ip"], office_nets)} for r in rows]


def token_proxy_ips(token_id):
    office_nets = parse_office_networks(get_corp_policy().get("office_ips"))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT ip, source_id, first_seen, last_seen, hits FROM token_proxy_ips WHERE token_id=? ORDER BY last_seen DESC",
            (token_id,)).fetchall()
    return [{**dict(r), "is_office": is_office_ip(r["ip"], office_nets)} for r in rows]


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
def _clamp_billing_day(year: int, month: int, billing_day: int) -> int:
    last_day = calendar.monthrange(year, month)[1]
    return min(max(1, int(billing_day or 1)), last_day)


def compute_billing_window(today_str: str, billing_day: int):
    """根据当前日期与账单日 (1~31) 计算当前账单周期 [cycle_start, next_reset) 及剩余天数。"""
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    bday = max(1, min(31, int(billing_day or 1)))
    this_reset = date(today.year, today.month, _clamp_billing_day(today.year, today.month, bday))
    if today >= this_reset:
        start_d = this_reset
        ny, nm = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        next_d = date(ny, nm, _clamp_billing_day(ny, nm, bday))
    else:
        py, pm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        start_d = date(py, pm, _clamp_billing_day(py, pm, bday))
        next_d = this_reset
    return start_d.strftime("%Y-%m-%d"), next_d.strftime("%Y-%m-%d"), (next_d - today).days


def _calc_metered_bytes(rx_b: int, tx_b: int, xray_up: int, xray_down: int, mode: str) -> int:
    if rx_b > 0 or tx_b > 0:
        in_b, out_b = rx_b, tx_b
    else:
        in_b, out_b = xray_up + xray_down, xray_up + xray_down
    if mode == "out_only":
        return out_b
    if mode == "max_dir":
        return max(in_b, out_b)
    return in_b + out_b


def _load_deleted_billing_hosts(conn) -> set:
    r = conn.execute("SELECT value FROM settings WHERE key='deleted_billing_hosts'").fetchone()
    if not r or not r["value"]:
        return set()
    try:
        return set(json.loads(r["value"]))
    except Exception:
        return set()


def record_agent_traffic(source_id, stats, host="", version="", synced_users=0, throttled_users=0, nic=None, pool="corp", online=None, reload_mode=""):
    policy = get_corp_policy()
    day = current_policy_day(policy.get("utc_offset", "+08:00"))
    pool_clean = normalize_pool(pool)
    accepted, batch_up, batch_down = 0, 0, 0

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
            batch_up += up_b
            batch_down += down_b
            conn.execute(
                """INSERT INTO token_traffic_daily (token_id, day, up_bytes, down_bytes, updated_at)
                   VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(token_id, day) DO UPDATE SET
                     up_bytes = token_traffic_daily.up_bytes + excluded.up_bytes,
                     down_bytes = token_traffic_daily.down_bytes + excluded.down_bytes,
                     updated_at = CURRENT_TIMESTAMP""",
                (tid, day, up_b, down_b),
            )
            conn.execute("UPDATE tokens SET last_proxy_seen=CURRENT_TIMESTAMP WHERE id=?", (tid,))
            accepted += 1

        online_tids = set()
        for oitem in (online or []):
            if not isinstance(oitem, dict):
                continue
            otid = int(oitem.get("token_id") or 0)
            if otid <= 0 or not conn.execute("SELECT 1 FROM tokens WHERE id=?", (otid,)).fetchone():
                continue
            online_tids.add(otid)
            conn.execute("UPDATE tokens SET last_proxy_seen=CURRENT_TIMESTAMP WHERE id=?", (otid,))
            for raw_ip in (oitem.get("ips") or [])[:32]:
                try:
                    ip_obj = ipaddress.ip_address(str(raw_ip or "").strip().split("%")[0])
                    if ip_obj.is_loopback:
                        continue
                    ip_clean = str(ip_obj)
                except ValueError:
                    continue
                conn.execute(
                    """INSERT INTO token_proxy_ips (token_id, ip, source_id, first_seen, last_seen, hits)
                       VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
                       ON CONFLICT(token_id, ip) DO UPDATE SET
                         source_id=excluded.source_id, last_seen=CURRENT_TIMESTAMP,
                         hits=token_proxy_ips.hits + 1""",
                    (otid, ip_clean, str(source_id or "")[:128]),
                )

        srv_host = (str(host or "").strip() or (str(source_id or "").split(":")[0].strip()))[:120]
        if source_id:
            conn.execute(
                """INSERT INTO agent_heartbeats (source_id, pool, host, synced_users, throttled_users, online_users, reload_mode, version, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(source_id) DO UPDATE SET
                     pool=excluded.pool, host=excluded.host, synced_users=excluded.synced_users,
                     throttled_users=excluded.throttled_users, online_users=excluded.online_users,
                     reload_mode=CASE WHEN excluded.reload_mode != '' THEN excluded.reload_mode ELSE agent_heartbeats.reload_mode END,
                     version=excluded.version, last_seen=CURRENT_TIMESTAMP""",
                (str(source_id)[:128], pool_clean, srv_host, int(synced_users), int(throttled_users),
                 len(online_tids), str(reload_mode or "")[:24], str(version)[:32]),
            )

        nic_rx, nic_tx, nic_iface = 0, 0, ""
        if isinstance(nic, dict):
            nic_rx = max(0, int(nic.get("rx") or 0))
            nic_tx = max(0, int(nic.get("tx") or 0))
            nic_iface = str(nic.get("iface") or "").strip()[:32]
        if srv_host:
            if srv_host in _load_deleted_billing_hosts(conn):
                conn.execute(
                    "UPDATE server_billing SET nic_name = CASE WHEN ? != '' THEN ? ELSE nic_name END WHERE host=?",
                    (nic_iface, nic_iface, srv_host),
                )
            else:
                conn.execute(
                    """INSERT INTO server_billing (host, pool, nic_name) VALUES (?, ?, ?)
                       ON CONFLICT(host) DO UPDATE SET
                         nic_name = CASE WHEN excluded.nic_name != '' THEN excluded.nic_name ELSE server_billing.nic_name END""",
                    (srv_host, pool_clean, nic_iface),
                )
            if nic_rx > 0 or nic_tx > 0 or batch_up > 0 or batch_down > 0:
                conn.execute(
                    """INSERT INTO server_traffic_daily (host, day, rx_bytes, tx_bytes, xray_up_bytes, xray_down_bytes, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                       ON CONFLICT(host, day) DO UPDATE SET
                         rx_bytes = server_traffic_daily.rx_bytes + excluded.rx_bytes,
                         tx_bytes = server_traffic_daily.tx_bytes + excluded.tx_bytes,
                         xray_up_bytes = server_traffic_daily.xray_up_bytes + excluded.xray_up_bytes,
                         xray_down_bytes = server_traffic_daily.xray_down_bytes + excluded.xray_down_bytes,
                         updated_at = CURRENT_TIMESTAMP""",
                    (srv_host, day, nic_rx, nic_tx, batch_up, batch_down),
                )
        cutoff_tok = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
        cutoff_srv = (datetime.now() - timedelta(days=95)).strftime("%Y-%m-%d")
        conn.execute("DELETE FROM token_traffic_daily WHERE day < ?", (cutoff_tok,))
        conn.execute("DELETE FROM server_traffic_daily WHERE day < ?", (cutoff_srv,))
    return {"day": day, "accepted": accepted, "host": srv_host}


def list_server_billing(pool=None, today_override=None):
    """列出单机机房月流量账单状态（含周期起止、校准后已用流量、实名代理对照与预警等级）。"""
    policy = get_corp_policy()
    today_str = today_override or current_policy_day(policy.get("utc_offset", "+08:00"))
    with get_db() as conn:
        if pool in VALID_POOLS:
            rows = conn.execute("SELECT * FROM server_billing WHERE pool=? ORDER BY host ASC", (pool,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM server_billing ORDER BY pool DESC, host ASC").fetchall()
        hb_map = {}
        for h in conn.execute("SELECT * FROM agent_heartbeats ORDER BY last_seen DESC").fetchall():
            hk = h["host"] or h["source_id"].split(":")[0]
            if hk and hk not in hb_map:
                hb_map[hk] = dict(h)

        out = []
        for r in rows:
            d = dict(r)
            host = d["host"]
            c_start, c_next, days_left = compute_billing_window(today_str, d["billing_day"])
            agg = conn.execute(
                """SELECT COALESCE(SUM(rx_bytes), 0) AS s_rx,
                          COALESCE(SUM(tx_bytes), 0) AS s_tx,
                          COALESCE(SUM(xray_up_bytes), 0) AS s_xup,
                          COALESCE(SUM(xray_down_bytes), 0) AS s_xdown
                   FROM server_traffic_daily
                   WHERE host=? AND day >= ? AND day < ?""",
                (host, c_start, c_next),
            ).fetchone()
            td_row = conn.execute(
                "SELECT rx_bytes, tx_bytes, xray_up_bytes, xray_down_bytes FROM server_traffic_daily WHERE host=? AND day=?",
                (host, today_str),
            ).fetchone()

            s_rx, s_tx = int(agg["s_rx"]), int(agg["s_tx"])
            s_xup, s_xdown = int(agg["s_xup"]), int(agg["s_xdown"])
            mode = d.get("billing_mode") or "both"
            raw_metered = _calc_metered_bytes(s_rx, s_tx, s_xup, s_xdown, mode)

            calib = int(d.get("calibration_bytes") or 0) if d.get("calibration_cycle") == c_start else 0
            used_bytes = max(0, raw_metered + calib)

            td_used = 0
            if td_row:
                td_used = _calc_metered_bytes(
                    int(td_row["rx_bytes"]), int(td_row["tx_bytes"]),
                    int(td_row["xray_up_bytes"]), int(td_row["xray_down_bytes"]), mode
                )

            quota_gb = max(0.0, float(d.get("monthly_quota_gb") or 0))
            quota_bytes = int(quota_gb * (1024 ** 3)) if quota_gb > 0 else 0
            warn_pct = max(1, min(100, int(d.get("warn_pct") or 80)))
            usage_pct = round((used_bytes / quota_bytes) * 100, 1) if quota_bytes > 0 else 0.0

            status = "ok"
            if quota_bytes > 0:
                if usage_pct >= max(95, warn_pct):
                    status = "danger"
                elif usage_pct >= warn_pct:
                    status = "warn"

            hb = hb_map.get(host)
            d.update({
                "cycle_start": c_start,
                "next_reset": c_next,
                "days_left": days_left,
                "cycle_rx_bytes": s_rx,
                "cycle_tx_bytes": s_tx,
                "cycle_xray_bytes": s_xup + s_xdown,
                "raw_metered_bytes": raw_metered,
                "active_calibration_bytes": calib,
                "used_bytes": used_bytes,
                "today_used_bytes": td_used,
                "quota_bytes": quota_bytes,
                "usage_pct": usage_pct,
                "status": status,
                "last_seen": hb["last_seen"] if hb else "",
                "agent_version": hb["version"] if hb else "",
            })
            out.append(d)
    return out


def list_server_candidates():
    """从现有节点 source_id / 节点名前缀提取尚未配置机房账单的服务器候选列表。"""
    with get_db() as conn:
        existing = {r["host"] for r in conn.execute("SELECT host FROM server_billing").fetchall()}
        cands = []
        seen = set(existing)
        for r in conn.execute("SELECT name, server, source_id, pool, region FROM nodes ORDER BY id ASC").fetchall():
            sid = (r["source_id"] or "").strip()
            host = sid.split(":")[0].strip() if ":" in sid else ""
            if not host:
                nm = (r["name"] or "").strip()
                m = re.match(r"^([A-Za-z0-9]+-[A-Za-z0-9]+-\d+)", nm)
                host = m.group(1) if m else (r["server"] or nm)
            host = host[:120]
            if host and host not in seen:
                seen.add(host)
                cands.append({"host": host, "pool": normalize_pool(r["pool"]), "region": r["region"], "server": r["server"]})
    return cands


def upsert_server_billing(host: str, data: dict, today_override=None):
    host_clean = str(host or "").strip()[:120]
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", host_clean):
        raise ValueError("服务器标识仅允许字母、数字、点、冒号、下划线与短横线")
    policy = get_corp_policy()
    today_str = today_override or current_policy_day(policy.get("utc_offset", "+08:00"))

    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        dset = _load_deleted_billing_hosts(conn)
        if host_clean in dset:
            dset.discard(host_clean)
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('deleted_billing_hosts', ?)", (json.dumps(sorted(dset)),))
        cur = conn.execute("SELECT * FROM server_billing WHERE host=?", (host_clean,)).fetchone()
        cur_d = dict(cur) if cur else {}

        pool = normalize_pool(data.get("pool", cur_d.get("pool", "corp")))
        label = str(data.get("label", cur_d.get("label", "")) or "").strip()[:80]
        bday = max(1, min(31, int(data.get("billing_day", cur_d.get("billing_day", 1)) or 1)))
        quota_gb = max(0.0, float(data.get("monthly_quota_gb", cur_d.get("monthly_quota_gb", 0)) or 0))
        mode = str(data.get("billing_mode", cur_d.get("billing_mode", "both")) or "both")
        if mode not in ("both", "out_only", "max_dir"):
            mode = "both"
        warn_pct = max(1, min(100, int(data.get("warn_pct", cur_d.get("warn_pct", 80)) or 80)))
        nic_name = str(data.get("nic_name", cur_d.get("nic_name", "")) or "").strip()[:32]
        note = str(data.get("note", cur_d.get("note", "")) or "").strip()[:200]

        c_start, c_next, _ = compute_billing_window(today_str, bday)
        calib_bytes = int(cur_d.get("calibration_bytes") or 0)
        calib_cycle = cur_d.get("calibration_cycle") or ""

        if data.get("reset_calibration"):
            calib_bytes, calib_cycle = 0, ""
        elif data.get("sync_used_gb") not in (None, ""):
            target_bytes = max(0, int(float(data["sync_used_gb"]) * (1024 ** 3)))
            agg = conn.execute(
                """SELECT COALESCE(SUM(rx_bytes), 0) AS s_rx, COALESCE(SUM(tx_bytes), 0) AS s_tx,
                          COALESCE(SUM(xray_up_bytes), 0) AS s_xup, COALESCE(SUM(xray_down_bytes), 0) AS s_xdown
                   FROM server_traffic_daily WHERE host=? AND day >= ? AND day < ?""",
                (host_clean, c_start, c_next),
            ).fetchone()
            raw_metered = _calc_metered_bytes(
                int(agg["s_rx"]), int(agg["s_tx"]), int(agg["s_xup"]), int(agg["s_xdown"]), mode
            )
            calib_bytes = target_bytes - raw_metered
            calib_cycle = c_start

        conn.execute(
            """INSERT INTO server_billing
               (host, label, pool, billing_day, monthly_quota_gb, billing_mode, warn_pct,
                calibration_bytes, calibration_cycle, nic_name, note, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(host) DO UPDATE SET
                 label=excluded.label, pool=excluded.pool, billing_day=excluded.billing_day,
                 monthly_quota_gb=excluded.monthly_quota_gb, billing_mode=excluded.billing_mode,
                 warn_pct=excluded.warn_pct, calibration_bytes=excluded.calibration_bytes,
                 calibration_cycle=excluded.calibration_cycle, nic_name=excluded.nic_name,
                 note=excluded.note, updated_at=CURRENT_TIMESTAMP""",
            (host_clean, label, pool, bday, quota_gb, mode, warn_pct, calib_bytes, calib_cycle, nic_name, note),
        )
    items = [s for s in list_server_billing(today_override=today_str) if s["host"] == host_clean]
    return items[0] if items else None


def delete_server_billing(host: str, clear_traffic: bool = False):
    host_clean = str(host or "").strip()[:120]
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM server_billing WHERE host=?", (host_clean,))
        if host_clean:
            dset = _load_deleted_billing_hosts(conn)
            dset.add(host_clean)
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('deleted_billing_hosts', ?)", (json.dumps(sorted(dset)),))
        if clear_traffic:
            conn.execute("DELETE FROM server_traffic_daily WHERE host=?", (host_clean,))


def list_corp_traffic_ranking(day=None, limit=50):
    policy = get_corp_policy()
    target_day = day or current_policy_day(policy.get("utc_offset", "+08:00"))
    since_30d = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    with get_db() as conn:
        rows_day = conn.execute(
            """SELECT t.id AS token_id, t.label, t.dept, t.daily_quota_gb, t.throttle_rate, t.last_proxy_seen,
                      (CASE WHEN COALESCE(t.last_proxy_seen,'') != '' AND t.last_proxy_seen >= datetime('now', '-3 minutes') THEN 1 ELSE 0 END) AS is_online,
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
        d["is_online"] = bool(d.get("is_online"))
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


def _v36_orig_set_template(target, content, record_history=False, note="", pool="personal"):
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


def _v36_orig_init_templates(defaults: dict, pool="personal"):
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


def set_template(target, content, *args, **kwargs):
    """保存模板前：若含真实 CA 私钥/密码则抛错拦截；若仅含普通 [Mitm]/mitm: 段则自动剥离净化。"""
    raw = content or ""
    if CERT_SECRET_RE.search(raw):
        _v36_orig_set_template(target, raw, *args, **kwargs)
        raise ValueError("安全拦截：订阅模板严禁包含 CA 私钥证书或密码凭据")
    cleaned = strip_mitm_sections(raw)
    return _v36_orig_set_template(target, cleaned, *args, **kwargs)


def init_templates(defaults, pool="personal", *args, **kwargs):
    """启动时注入 v3.6 丰富无 MitM 默认模板，并自动平滑升级现网未手改过的旧版内置模板。"""
    import sqlite3 as _sq
    import time as _tm
    pool_clean = normalize_pool(pool)
    is_corp = (pool_clean == "corp")
    raw_Snapshot = dict(defaults or {})

    upgraded = {}
    for k, v in raw_Snapshot.items():
        base_k = k.split(":", 1)[1] if ":" in k else k
        k_corp = True if k.startswith("corp:") else is_corp
        if base_k == "loon":
            upgraded[k] = build_loon_template(k_corp)
        elif base_k == "quanx":
            upgraded[k] = build_quanx_template(k_corp)
        elif base_k == "shadowrocket":
            upgraded[k] = build_shadowrocket_template(k_corp)
        else:
            upgraded[k] = strip_mitm_sections(v or "")

    if isinstance(defaults, dict):
        defaults.update(upgraded)

    res = _v36_orig_init_templates(upgraded, pool=pool, *args, **kwargs)

    flag_key = f"tpl_v36_pool_{pool_clean}"
    for _attempt in range(5):
        try:
            with get_db() as conn:
                done = conn.execute("SELECT value FROM settings WHERE key=?", (flag_key,)).fetchone()
            if done:
                break
            for k, old_raw in raw_Snapshot.items():
                base_k = k.split(":", 1)[1] if ":" in k else k
                cur_c = get_template(base_k, pool=pool_clean) or ""
                if not cur_c or CERT_SECRET_RE.search(cur_c):
                    continue
                old_norm = (old_raw or "").strip()
                old_clean_norm = strip_mitm_sections(old_raw or "").strip()
                cur_norm = cur_c.strip()
                is_unedited_builtin = (
                    cur_norm in (old_norm, old_clean_norm)
                    or ("XiaoHongShu/XiaoHongShu.list" in cur_c and "tag=" not in cur_c)
                )
                target_new = upgraded[k] if is_unedited_builtin else strip_mitm_sections(cur_c)
                if target_new.strip() != cur_norm:
                    set_template(base_k, target_new, pool=pool_clean)
            with get_db() as conn:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, '1')", (flag_key,))
            break
        except _sq.OperationalError as exc:
            if "locked" in str(exc).lower() and _attempt < 4:
                _tm.sleep(0.05 * (_attempt + 1))
                continue
            raise
    return res


def rotate_corp_uuids(grace_hours=None, token_id=None):
    """无感轮换企业员工专属节点 UUID：新码立即下发，旧码保留 grace_hours 小时宽限期不断网。"""
    import uuid as _uuid
    policy = get_corp_policy()
    gh = int(policy.get("rotate_grace_hours", 48) if grace_hours is None else grace_hours)
    gh = max(0, min(168, gh))
    valid_until = (datetime.now(timezone.utc) + timedelta(hours=gh)).strftime("%Y-%m-%d %H:%M:%S") if gh > 0 else ""

    rotated = 0
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if token_id:
            rows = conn.execute("SELECT id, client_uuid FROM tokens WHERE id=? AND pool='corp'", (int(token_id),)).fetchall()
        else:
            rows = conn.execute("SELECT id, client_uuid FROM tokens WHERE pool='corp' AND enabled=1").fetchall()
        for r in rows:
            old_u = (r["client_uuid"] or "").strip()
            new_u = str(_uuid.uuid4())
            prev_u = old_u if (gh > 0 and old_u) else ""
            conn.execute(
                """UPDATE tokens
                   SET client_uuid=?, prev_client_uuid=?, prev_uuid_invalid_after=?, uuid_rotated_at=CURRENT_TIMESTAMP
                   WHERE id=?""",
                (new_u, prev_u, valid_until if prev_u else "", r["id"]),
            )
            rotated += 1
    return {"rotated_count": rotated, "grace_hours": gh, "valid_until_utc": valid_until}


def maybe_auto_rotate_corp_uuids():
    policy = get_corp_policy()
    days = int(policy.get("auto_rotate_days") or 0)
    if days <= 0:
        return 0
    gh = max(0, min(168, int(policy.get("rotate_grace_hours", 48))))
    valid_until = (datetime.now(timezone.utc) + timedelta(hours=gh)).strftime("%Y-%m-%d %H:%M:%S") if gh > 0 else ""
    import uuid as _uuid
    rotated = 0
    with get_db() as conn:
        due = conn.execute(
            """SELECT id, client_uuid FROM tokens
               WHERE pool='corp' AND enabled=1
                 AND COALESCE(uuid_rotated_at, '') != ''
                 AND uuid_rotated_at <= datetime('now', ?)""",
            (f"-{days} days",),
        ).fetchall()
        if not due:
            return 0
        conn.execute("BEGIN IMMEDIATE")
        for r in due:
            old_u = (r["client_uuid"] or "").strip()
            new_u = str(_uuid.uuid4())
            prev_u = old_u if (gh > 0 and old_u) else ""
            conn.execute(
                """UPDATE tokens
                   SET client_uuid=?, prev_client_uuid=?, prev_uuid_invalid_after=?, uuid_rotated_at=CURRENT_TIMESTAMP
                   WHERE id=?""",
                (new_u, prev_u, valid_until if prev_u else "", r["id"]),
            )
            rotated += 1
    return rotated


# === v3.7 Cloudflare IP 识别、节点回源豁免、IPv6 /64 聚合与双空间客户端下载管理 ===
CF_EDGE_NETS = [
    ipaddress.ip_network(c) for c in (
        "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
        "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
        "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
        "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
        "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
        "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
    )
]

DEFAULT_NETDISK_SLOTS = {
    "windows": [
        {"name": "Clash Verge Rev (Windows 64位)", "version": "桌面推荐", "url": "", "code": "", "note": "安装后直接点下方「一键导入」即可自动配好全套分流规则", "recommended": True},
        {"name": "v2rayN (Windows)", "version": "纯节点版", "url": "", "code": "", "note": "纯节点客户端，运营小红书请优先使用 Clash Verge", "recommended": False},
    ],
    "macos": [
        {"name": "Clash Verge Rev (Mac Apple M芯片)", "version": "arm64 .dmg", "url": "", "code": "", "note": "适用于 M1/M2/M3/M4 芯片 Mac 桌面端", "recommended": True},
        {"name": "Clash Verge Rev (Mac Intel 芯片)", "version": "x64 .dmg", "url": "", "code": "", "note": "适用于旧款 Intel 芯片 Mac 桌面端", "recommended": False},
    ],
    "android": [
        {"name": "FlClash (安卓推荐)", "version": "APK", "url": "", "code": "", "note": "安装后一键导入即带完整分流与小红书锁区", "recommended": True},
        {"name": "NekoBox for Android", "version": "APK", "url": "", "code": "", "note": "全协议支持，安装后可点一键导入或扫码", "recommended": True},
        {"name": "v2rayNG (安卓)", "version": "APK", "url": "", "code": "", "note": "轻量纯节点客户端", "recommended": False},
    ],
    "ios": [],
}


def is_cloudflare_ip(ip_str: str) -> bool:
    if not ip_str:
        return False
    try:
        ip_obj = ipaddress.ip_address(str(ip_str).strip().split("%")[0])
    except ValueError:
        return False
    return any(ip_obj.version == net.version and ip_obj in net for net in CF_EDGE_NETS)


def ip_device_key(ip_str: str) -> str:
    """将临时隐私 IPv6 归并到 /64 子网计数，防止同一台手机/电脑双栈轮换后缀虚增设备数。"""
    try:
        ip_obj = ipaddress.ip_address(str(ip_str).strip().split("%")[0])
        if ip_obj.version == 6:
            return str(ipaddress.ip_network(f"{ip_obj}/64", strict=False))
        return str(ip_obj)
    except ValueError:
        return str(ip_str or "").strip()


def _known_node_ips(conn) -> set[str]:
    out = set()
    for r in conn.execute("SELECT server, real_ip FROM nodes").fetchall():
        for raw in (r["server"], r["real_ip"]):
            s = str(raw or "").strip().strip("[]")
            if not s:
                continue
            try:
                out.add(str(ipaddress.ip_address(s)))
            except ValueError:
                continue
    return out


def sanitize_downloads_dict(raw_dl: dict) -> dict:
    res = {"windows": [], "macos": [], "android": [], "ios": []}
    if not isinstance(raw_dl, dict):
        return copy.deepcopy(DEFAULT_NETDISK_SLOTS)
    for os_k in ("windows", "macos", "android"):
        items = raw_dl.get(os_k)
        if not isinstance(items, list):
            continue
        for it in items[:15]:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()[:80]
            ver = str(it.get("version") or "").strip()[:40]
            url = str(it.get("url") or "").strip()[:500]
            # 自动过滤历史遗留在 macos 里的无链接 App Store 项
            if not url and ("app store" in ver.lower() or "shadowrocket" in name.lower()):
                continue
            if not name and not url:
                continue
            res[os_k].append({
                "name": name or "客户端安装包",
                "version": ver,
                "url": url,
                "code": str(it.get("code") or "").strip()[:40],
                "note": str(it.get("note") or "").strip()[:200],
                "recommended": bool(it.get("recommended", False)),
            })
    return res


_v37_prev_enrich = _enrich_tokens
def _enrich_tokens(toks, conn, policy):
    toks = _v37_prev_enrich(toks, conn, policy)
    office_nets = parse_office_networks(policy.get("office_ips"))
    node_ips = _known_node_ips(conn)

    ips_24h_map = {}
    for tbl in ("token_ips", "token_proxy_ips"):
        for r in conn.execute(f"SELECT token_id, ip FROM {tbl} WHERE last_seen >= datetime('now', '-24 hours')").fetchall():
            ip_s = r["ip"]
            if is_cloudflare_ip(ip_s):
                continue
            ips_24h_map.setdefault(r["token_id"], set()).add(ip_s)

    for t in toks:
        if t.get("pool") != "corp":
            continue
        raw_set = ips_24h_map.get(t["id"], set())
        all_keys = {ip_device_key(ip) for ip in raw_set if ip not in node_ips}
        ext_keys = {
            ip_device_key(ip) for ip in raw_set
            if ip not in node_ips and not is_office_ip(ip, office_nets)
        }
        t["ip_count_24h"] = len(all_keys)
        t["ext_ip_count_24h"] = len(ext_keys)
        limit_ips = t.get("effective_ip_limit") or 0
        t["ip_over"] = bool(limit_ips and len(ext_keys) > limit_ips)
    return toks


_v37_prev_token_ips = token_ips
def token_ips(token_id):
    rows = _v37_prev_token_ips(token_id)
    with get_db() as conn:
        node_ips = _known_node_ips(conn)
    for r in rows:
        r["is_node"] = (r.get("ip") in node_ips)
    return rows


_v37_prev_set_corp_policy = set_corp_policy
def set_corp_policy(patch_data):
    res = _v37_prev_set_corp_policy(patch_data or {})
    changed = False
    if isinstance(patch_data, dict):
        if "downloads" in patch_data:
            res["downloads"] = sanitize_downloads_dict(patch_data["downloads"])
            changed = True
        if "ios_appstore_note" in patch_data:
            res["ios_appstore_note"] = str(patch_data.get("ios_appstore_note") or "").strip()[:300]
            changed = True
        if "ios_guide_url" in patch_data:
            res["ios_guide_url"] = str(patch_data.get("ios_guide_url") or "").strip()[:500]
            changed = True
    if changed:
        with get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('corp_policy', ?)",
                         (json.dumps(res, ensure_ascii=False),))
    return res


def get_client_downloads_config(pool="corp") -> dict:
    if normalize_pool(pool) == "corp":
        pol = get_corp_policy()
        dl = sanitize_downloads_dict(pol.get("downloads"))
        if not any(dl[k] for k in ("windows", "macos", "android")):
            dl = copy.deepcopy(DEFAULT_NETDISK_SLOTS)
        return {
            "pool": "corp",
            "downloads": dl,
            "ios_appstore_note": pol.get("ios_appstore_note") or DEFAULT_CORP_POLICY["ios_appstore_note"],
            "ios_guide_url": pol.get("ios_guide_url") or "",
        }
    with get_db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='personal_downloads'").fetchone()
    saved = {}
    if row and row["value"]:
        try:
            saved = json.loads(row["value"])
        except Exception:
            saved = {}
    dl = sanitize_downloads_dict(saved.get("downloads")) if "downloads" in saved else copy.deepcopy(DEFAULT_NETDISK_SLOTS)
    return {
        "pool": "personal",
        "downloads": dl,
        "ios_appstore_note": saved.get("ios_appstore_note") or DEFAULT_CORP_POLICY["ios_appstore_note"],
        "ios_guide_url": saved.get("ios_guide_url") or "",
    }


def set_client_downloads_config(pool, data: dict) -> dict:
    pool_c = normalize_pool(pool)
    dl = sanitize_downloads_dict((data or {}).get("downloads"))
    note = str((data or {}).get("ios_appstore_note") or "").strip()[:300]
    gurl = str((data or {}).get("ios_guide_url") or "").strip()[:500]
    if pool_c == "corp":
        set_corp_policy({"downloads": dl, "ios_appstore_note": note, "ios_guide_url": gurl})
        return get_client_downloads_config("corp")
    payload = {"downloads": dl, "ios_appstore_note": note, "ios_guide_url": gurl}
    with get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('personal_downloads', ?)",
                     (json.dumps(payload, ensure_ascii=False),))
    return get_client_downloads_config("personal")


_v37_prev_init_templates = init_templates
def init_templates(defaults, pool="personal", *args, **kwargs):
    if isinstance(defaults, dict):
        for k, v in list(defaults.items()):
            if k.split(":")[-1] == "clash" and isinstance(v, str):
                defaults[k] = reorder_clash_manual_group(v)
    res = _v37_prev_init_templates(defaults, pool=pool, *args, **kwargs)

    # 一次性 v3.7 升级：清理历史误记的 Cloudflare CDN 边缘 IP、升级 Loon/QuanX/SR/Clash 顺序与网盘默认槽位
    flag_key = f"v37_migrated_{normalize_pool(pool)}"
    with get_db() as conn:
        done = conn.execute("SELECT value FROM settings WHERE key=?", (flag_key,)).fetchone()
        if not done:
            bad_cf_ips = [r["ip"] for r in conn.execute("SELECT DISTINCT ip FROM token_ips").fetchall() if is_cloudflare_ip(r["ip"])]
            for cip in bad_cf_ips:
                conn.execute("DELETE FROM token_ips WHERE ip=?", (cip,))
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, '1')", (flag_key,))

    if not done:
        p_clean = normalize_pool(pool)
        is_c = (p_clean == "corp")
        set_template("loon", build_loon_template(is_c), pool=p_clean)
        set_template("quanx", build_quanx_template(is_c), pool=p_clean)
        set_template("shadowrocket", build_shadowrocket_template(is_c), pool=p_clean)
        cur_clash = get_template("clash", pool=p_clean) or ""
        reordered_clash = reorder_clash_manual_group(cur_clash)
        if reordered_clash != cur_clash:
            set_template("clash", reordered_clash, pool=p_clean)
        if is_c:
            pol = get_corp_policy()
            clean_dl = sanitize_downloads_dict(pol.get("downloads"))
            if not any(x.get("name") == "NekoBox for Android" for x in clean_dl["android"]):
                clean_dl["android"].insert(1, dict(DEFAULT_NETDISK_SLOTS["android"][1]))
            if not clean_dl["macos"]:
                clean_dl["macos"] = copy.deepcopy(DEFAULT_NETDISK_SLOTS["macos"])
            set_corp_policy({"downloads": clean_dl})
    return res


_v38_prev_init_templates = init_templates
def init_templates(defaults, pool="personal", *args, **kwargs):
    p_clean = normalize_pool(pool)
    is_c = (p_clean == "corp")
    if isinstance(defaults, dict):
        for k, v in list(defaults.items()):
            if k.split(":")[-1] == "clash" and isinstance(v, str):
                defaults[k] = ensure_clash_top_groups(v, is_corp=(k.startswith("corp:") or is_c), has_us=True)
    res = _v38_prev_init_templates(defaults, pool=pool, *args, **kwargs)

    flag_key = f"v38_migrated_{p_clean}"
    with get_db() as conn:
        done = conn.execute("SELECT value FROM settings WHERE key=?", (flag_key,)).fetchone()
        if not done:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, '1')", (flag_key,))
    if not done:
        set_template("loon", build_loon_template(is_c), pool=p_clean)
        set_template("quanx", build_quanx_template(is_c), pool=p_clean)
        set_template("shadowrocket", build_shadowrocket_template(is_c), pool=p_clean)
        cur_cl = get_template("clash", pool=p_clean) or ""
        new_cl = ensure_clash_top_groups(cur_cl, is_corp=is_c, has_us=True)
        if new_cl != cur_cl:
            set_template("clash", new_cl, pool=p_clean)
    return res


# === v4.0 多企业多租户模型层透明桥接 ===
import tenants_store as _ts

_v40_orig_init_db = init_db
def init_db():
    _v40_orig_init_db()
    _ts.init_multi_tenant_db()

_v40_orig_enrich = _enrich_tokens
def _enrich_tokens(toks, conn, policy):
    return _ts.enrich_tokens_multi(toks, conn, _v40_orig_enrich, policy)

def get_corp_policy(tenant_id=1):
    return _ts.get_tenant_policy(tenant_id)

def set_corp_policy(patch_data, tenant_id=1, is_super=True):
    return _ts.set_tenant_policy(patch_data, tid=tenant_id, is_super=is_super)

def get_client_downloads_config(pool="corp", tenant_id=1):
    return _ts.get_downloads_cfg(pool, tid=tenant_id)

def set_client_downloads_config(pool, data: dict, tenant_id=1):
    return _ts.set_downloads_cfg(pool, data, tid=tenant_id)

_v40_orig_create_token = create_token
def create_token(*args, tenant_id=1, **kwargs):
    tok_s = _v40_orig_create_token(*args, **kwargs)
    pool = kwargs.get("pool") if "pool" in kwargs else (args[8] if len(args) > 8 else "personal")
    tid_val = int(tenant_id or 1) if normalize_pool(pool) == "corp" else 0
    with get_db() as conn:
        conn.execute("UPDATE tokens SET tenant_id=? WHERE token=?", (tid_val, tok_s))
    return tok_s

_v40_orig_batch_corp = batch_create_corp_tokens
def batch_create_corp_tokens(entries, tenant_id=1):
    created = _v40_orig_batch_corp(entries)
    tid_val = int(tenant_id or 1)
    if created:
        with get_db() as conn:
            conn.executemany("UPDATE tokens SET tenant_id=? WHERE id=?", [(tid_val, c["id"]) for c in created])
        for c in created: c["tenant_id"] = tid_val
    return created

_v40_orig_list_tokens = list_tokens
def list_tokens(pool=None, tenant_id=None):
    res = _v40_orig_list_tokens(pool=pool)
    if tenant_id is not None:
        return [t for t in res if int(t.get("tenant_id") or 0) == int(tenant_id)]
    return res

_v40_orig_record_traffic = record_agent_traffic
def record_agent_traffic(source_id, stats, host="", *args, **kwargs):
    res = _v40_orig_record_traffic(source_id, stats, host=host, *args, **kwargs)
    srv_host, day = res.get("host") or "", res.get("day") or ""
    if srv_host and day and stats:
        with get_db() as conn:
            tid_map = {r["id"]: int(r["tenant_id"] or 1) for r in conn.execute("SELECT id, tenant_id FROM tokens WHERE pool='corp'").fetchall()}
            for it in (stats or []):
                if not isinstance(it, dict): continue
                tk_id = int(it.get("token_id") or 0)
                ub, db = max(0, int(it.get("up") or 0)), max(0, int(it.get("down") or 0))
                if tk_id in tid_map and (ub > 0 or db > 0):
                    conn.execute(
                        """INSERT INTO server_tenant_traffic_daily (host, tenant_id, day, up_bytes, down_bytes, updated_at)
                           VALUES (?,?,?,?,?,CURRENT_TIMESTAMP)
                           ON CONFLICT(host, tenant_id, day) DO UPDATE SET
                             up_bytes=server_tenant_traffic_daily.up_bytes+excluded.up_bytes,
                             down_bytes=server_tenant_traffic_daily.down_bytes+excluded.down_bytes, updated_at=CURRENT_TIMESTAMP""",
                        (srv_host, tid_map[tk_id], day, ub, db),
                    )
    return res

_v40_orig_list_server_billing = list_server_billing
def list_server_billing(pool=None, today_override=None, role="super", tenant_id=1):
    return _ts.list_server_billing_v40(pool=pool, role=role, tid=tenant_id, today_override=today_override)

_v40_orig_rotate_uuids = rotate_corp_uuids
def rotate_corp_uuids(grace_hours=None, token_id=None, tenant_id=None):
    if token_id is not None or tenant_id is None:
        return _v40_orig_rotate_uuids(grace_hours=grace_hours, token_id=token_id)
    tid = int(tenant_id)
    tpol = get_corp_policy(tid)
    gh = tpol.get("rotate_grace_hours", 48) if grace_hours is None else int(grace_hours)
    cnt = 0
    with get_db() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM tokens WHERE pool='corp' AND tenant_id=? AND enabled=1", (tid,)).fetchall()]
    for i in ids:
        r = _v40_orig_rotate_uuids(grace_hours=gh, token_id=i)
        cnt += int(r.get("rotated_count") or 0)
    return {"rotated_count": cnt, "grace_hours": gh}

_v40_orig_ranking = list_corp_traffic_ranking
def list_corp_traffic_ranking(day=None, limit=50, tenant_id=None):
    res = _v40_orig_ranking(day=day, limit=500)
    if tenant_id is not None:
        tid = int(tenant_id)
        allowed_ids = {t["id"] for t in list_tokens(pool="corp", tenant_id=tid)}
        tpol = get_corp_policy(tid)
        tn = _ts.get_tenant(tid)
        ah = tn["allowed_hosts"] if tn else {}
        rk = []
        for r in res["ranking"]:
            if r["token_id"] not in allowed_ids: continue
            eq = effective_daily_quota_gb(r, tpol)
            er = effective_throttle_rate(r, tpol)
            d_thr = bool(eq > 0 and r["total_bytes"] >= int(eq * (1024 ** 3)))
            m_thr = bool(tn and tn["month_throttled"])
            r["effective_quota_gb"] = eq
            r["throttled"] = bool(d_thr or m_thr)
            r["effective_throttle_rate"] = _ts.stricter_rate(er, tn["over_throttle_rate"]) if (d_thr and m_thr) else ((tn["over_throttle_rate"] or "2mbps") if m_thr else er)
            rk.append(r)
        res["ranking"] = rk[:int(limit)]
        res["agents"] = [a for a in res["agents"] if (a.get("host") or a["source_id"].split(":")[0]) in ah]
    else:
        res["ranking"] = res["ranking"][:int(limit)]
    return res

maybe_auto_rotate_corp_uuids = _ts.maybe_auto_rotate_all_tenants


def _v40_auto_rotate():
    import uuid as _uuid
    rotated = 0
    for tn in _ts.list_tenants():
        tid = int(tn["id"])
        pol = get_corp_policy(tid)
        days = int(pol.get("auto_rotate_days") or 0)
        if days <= 0: continue
        gh = max(0, min(168, int(pol.get("rotate_grace_hours", 48))))
        vu = (datetime.now(timezone.utc) + timedelta(hours=gh)).strftime("%Y-%m-%d %H:%M:%S") if gh > 0 else ""
        with get_db() as conn:
            due = conn.execute("SELECT id, client_uuid FROM tokens WHERE pool='corp' AND tenant_id=? AND enabled=1 AND COALESCE(uuid_rotated_at,'')!='' AND uuid_rotated_at<=datetime('now',?)", (tid, f"-{days} days")).fetchall()
            if not due: continue
            conn.execute("BEGIN IMMEDIATE")
            for r in due:
                ou, nu = (r["client_uuid"] or "").strip(), str(_uuid.uuid4())
                pu = ou if (gh > 0 and ou) else ""
                conn.execute("UPDATE tokens SET client_uuid=?, prev_client_uuid=?, prev_uuid_invalid_after=?, uuid_rotated_at=CURRENT_TIMESTAMP WHERE id=?", (nu, pu, vu if pu else "", r["id"]))
                rotated += 1
    return rotated

maybe_auto_rotate_corp_uuids = _v40_auto_rotate
