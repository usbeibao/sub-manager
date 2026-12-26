"""v4.0 多企业多租户 RBAC、机房比例共享池与月流量封顶核心存储层"""
import copy, json, re
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
import models


def node_host_key(n) -> str:
    g = (lambda k: n[k] if k in n.keys() else "") if hasattr(n, "keys") else n.get
    sid = str(g("source_id") or "").strip()
    if sid:
        return sid.split(":")[0].strip()[:120]
    nm = str(g("name") or "").strip()
    m = re.match(r"^([A-Za-z0-9]+-[A-Za-z0-9]+-\d+)", nm)
    return (m.group(1) if m else (str(g("server") or "").strip() or nm))[:120]


def init_multi_tenant_db():
    import sqlite3 as _sq, time as _tm
    ddls = [
        """CREATE TABLE IF NOT EXISTS tenants (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
            brand_title TEXT DEFAULT '', brand_subtitle TEXT DEFAULT '', sub_base_url TEXT DEFAULT '',
            monthly_quota_gb REAL NOT NULL DEFAULT 0, billing_day INTEGER NOT NULL DEFAULT 1,
            over_action TEXT NOT NULL DEFAULT 'warn', over_throttle_rate TEXT NOT NULL DEFAULT '2mbps',
            all_corp_nodes INTEGER NOT NULL DEFAULT 0, policy_json TEXT DEFAULT '{}', downloads_json TEXT DEFAULT '{}',
            note TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS tenant_admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL,
            tenant_id INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, note TEXT DEFAULT '',
            last_login TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS tenant_server_shares (
            tenant_id INTEGER NOT NULL, host TEXT NOT NULL, share_pct REAL NOT NULL DEFAULT 100,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (tenant_id, host))""",
        """CREATE TABLE IF NOT EXISTS server_tenant_traffic_daily (
            host TEXT NOT NULL, tenant_id INTEGER NOT NULL, day TEXT NOT NULL,
            up_bytes INTEGER NOT NULL DEFAULT 0, down_bytes INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (host, tenant_id, day))""",
    ]
    for _i in range(6):
        try:
            with models.get_db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                for sql in ddls:
                    conn.execute(sql)
                tcols = {r["name"] for r in conn.execute("PRAGMA table_info(tokens)").fetchall()}
                if "tenant_id" not in tcols:
                    conn.execute("ALTER TABLE tokens ADD COLUMN tenant_id INTEGER NOT NULL DEFAULT 1")
                    conn.execute("UPDATE tokens SET tenant_id = 0 WHERE pool != 'corp'")
                if not conn.execute("SELECT 1 FROM tenants WHERE id=1").fetchone():
                    raw = conn.execute("SELECT value FROM settings WHERE key='corp_policy'").fetchone()
                    pol = json.loads(raw["value"]) if (raw and raw["value"]) else {}
                    dl = models.sanitize_downloads_dict(pol.get("downloads"))
                    if not any(dl[k] for k in ("windows", "macos", "android")):
                        dl = copy.deepcopy(models.DEFAULT_NETDISK_SLOTS)
                    dl_pkg = {"downloads": dl, "ios_appstore_note": pol.get("ios_appstore_note") or models.DEFAULT_CORP_POLICY["ios_appstore_note"], "ios_guide_url": pol.get("ios_guide_url") or ""}
                    pol_clean = {k: v for k, v in pol.items() if k not in ("downloads", "ios_appstore_note", "ios_guide_url")}
                    conn.execute("INSERT OR IGNORE INTO tenants (id,name,enabled,sub_base_url,all_corp_nodes,policy_json,downloads_json) VALUES (1,'默认企业',1,?,1,?,?)",
                                 (str(pol.get("corp_sub_base_url") or ""), json.dumps(pol_clean, ensure_ascii=False), json.dumps(dl_pkg, ensure_ascii=False)))
                    conn.execute("INSERT OR IGNORE INTO server_tenant_traffic_daily (host,tenant_id,day,up_bytes,down_bytes) SELECT host,1,day,xray_up_bytes,xray_down_bytes FROM server_traffic_daily WHERE xray_up_bytes>0 OR xray_down_bytes>0")
            return
        except _sq.OperationalError as exc:
            if ("locked" in str(exc).lower() or "duplicate column" in str(exc).lower()) and _i < 5:
                _tm.sleep(0.05 * (_i + 1)); continue
            raise


def _rate_bps(s: str) -> int:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*([kmg]?b(?:ps)?)\s*$", str(s or "2mbps").lower())
    if not m:
        return 2_000_000
    val, u = float(m.group(1)), m.group(2)
    mul = 1_000_000_000 if u.startswith("g") else (1_000 if u.startswith("k") else 1_000_000)
    return max(10_000, int(val * mul))


def stricter_rate(r1: str, r2: str) -> str:
    if not r1: return r2 or "2mbps"
    if not r2: return r1
    return r1 if _rate_bps(r1) <= _rate_bps(r2) else r2


def list_corp_hosts(conn=None):
    own = conn is None
    if own:
        ctx = models.get_db()
        conn = ctx.__enter__()
    try:
        hosts = {}
        for r in conn.execute("SELECT host, label, monthly_quota_gb FROM server_billing WHERE pool='corp' ORDER BY host").fetchall():
            hosts[r["host"]] = {"host": r["host"], "label": r["label"] or "", "monthly_quota_gb": float(r["monthly_quota_gb"] or 0), "node_count": 0}
        for r in conn.execute("SELECT name, server, source_id FROM nodes WHERE pool='corp'").fetchall():
            hk = node_host_key(r)
            if hk:
                hosts.setdefault(hk, {"host": hk, "label": "", "monthly_quota_gb": 0.0, "node_count": 0})
                hosts[hk]["node_count"] += 1
        return list(hosts.values())
    finally:
        if own:
            ctx.__exit__(None, None, None)


def allowed_hosts_for_tenant(conn, trow) -> dict:
    tid = int(trow["id"])
    rows = conn.execute("SELECT host, share_pct FROM tenant_server_shares WHERE tenant_id=?", (tid,)).fetchall()
    raw = {r["host"]: float(r["share_pct"]) for r in rows}
    if bool(trow["all_corp_nodes"]):
        all_h = {h["host"] for h in list_corp_hosts(conn)}
        out = {h: raw.get(h, 100.0) for h in all_h if raw.get(h, 100.0) > 0}
        for h, p in raw.items():
            if p > 0: out[h] = p
        return out
    return {h: p for h, p in raw.items() if p > 0}


def tenant_month_usage(conn, trow) -> dict:
    pol = json.loads(trow["policy_json"] or "{}")
    today = models.current_policy_day(pol.get("utc_offset") or "+08:00")
    bday = max(1, min(31, int(trow["billing_day"] or 1)))
    c_start, c_next, days_left = models.compute_billing_window(today, bday)
    agg = conn.execute(
        """SELECT COALESCE(SUM(d.up_bytes),0) AS u, COALESCE(SUM(d.down_bytes),0) AS dn
           FROM token_traffic_daily d JOIN tokens t ON t.id=d.token_id
           WHERE t.pool='corp' AND t.tenant_id=? AND d.day>=? AND d.day<?""",
        (int(trow["id"]), c_start, c_next),
    ).fetchone()
    used = int(agg["u"]) + int(agg["dn"])
    q_gb = max(0.0, float(trow["monthly_quota_gb"] or 0))
    q_bytes = int(q_gb * (1024 ** 3)) if q_gb > 0 else 0
    over = bool(q_bytes > 0 and used >= q_bytes)
    act = trow["over_action"] or "warn"
    return {
        "cycle_start": c_start, "next_reset": c_next, "cycle_days_left": days_left,
        "month_used_bytes": used, "month_quota_bytes": q_bytes,
        "month_usage_pct": round(used / q_bytes * 100, 1) if q_bytes > 0 else 0.0,
        "month_over": over, "month_paused": bool(over and act == "pause"),
        "month_throttled": bool(over and act == "throttle"),
    }


def _row_to_tenant(conn, r) -> dict:
    d = dict(r)
    tid = int(d["id"])
    d["enabled"] = bool(d["enabled"])
    d["all_corp_nodes"] = bool(d["all_corp_nodes"])
    d["monthly_quota_gb"] = float(d["monthly_quota_gb"] or 0)
    d["billing_day"] = int(d["billing_day"] or 1)
    shares = [dict(x) for x in conn.execute("SELECT host, share_pct FROM tenant_server_shares WHERE tenant_id=? ORDER BY host", (tid,)).fetchall()]
    d["server_shares"] = shares
    d["allowed_hosts"] = allowed_hosts_for_tenant(conn, r)
    d.update(tenant_month_usage(conn, r))
    d["token_count"] = conn.execute("SELECT COUNT(*) c FROM tokens WHERE pool='corp' AND tenant_id=?", (tid,)).fetchone()["c"]
    d["admin_count"] = conn.execute("SELECT COUNT(*) c FROM tenant_admins WHERE tenant_id=?", (tid,)).fetchone()["c"]
    d.pop("policy_json", None)
    d.pop("downloads_json", None)
    return d


def list_tenants():
    with models.get_db() as conn:
        return [_row_to_tenant(conn, r) for r in conn.execute("SELECT * FROM tenants ORDER BY id ASC").fetchall()]


def get_tenant(tid=1):
    with models.get_db() as conn:
        r = conn.execute("SELECT * FROM tenants WHERE id=?", (int(tid or 1),)).fetchone()
        return _row_to_tenant(conn, r) if r else None


def _save_shares(conn, tid: int, shares_in):
    if shares_in is None:
        return
    conn.execute("DELETE FROM tenant_server_shares WHERE tenant_id=?", (tid,))
    items = shares_in.items() if isinstance(shares_in, dict) else [(x.get("host"), x.get("share_pct", 0)) for x in (shares_in or []) if isinstance(x, dict)]
    for h, pct in items:
        hc = str(h or "").strip()[:120]
        pv = max(0.0, min(100.0, float(pct or 0)))
        if hc and pv > 0:
            conn.execute("INSERT OR REPLACE INTO tenant_server_shares (tenant_id, host, share_pct, updated_at) VALUES (?,?,?,CURRENT_TIMESTAMP)", (tid, hc, pv))


def create_tenant(data: dict) -> dict:
    name = str(data.get("name") or "").strip()[:60]
    if not name:
        raise ValueError("企业名称不能为空")
    act = data.get("over_action") if data.get("over_action") in ("warn", "throttle", "pause") else "warn"
    sub_url = str(data.get("sub_base_url") or "").strip().rstrip("/")[:200]
    bt = str(data.get("brand_title") or "").strip()[:80]
    bs = str(data.get("brand_subtitle") or "").strip()[:100]
    dl_pkg = {"downloads": copy.deepcopy(models.DEFAULT_NETDISK_SLOTS), "ios_appstore_note": models.DEFAULT_CORP_POLICY.get("ios_appstore_note", "请使用非国区 Apple ID 在 App Store 搜索下载 Shadowrocket / Loon / Quantumult X。"), "ios_guide_url": ""}
    with models.get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM tenants WHERE name=?", (name,)).fetchone():
            raise ValueError(f"企业名称「{name}」已存在")
        cur = conn.execute(
            """INSERT INTO tenants (name, enabled, brand_title, brand_subtitle, sub_base_url, monthly_quota_gb,
               billing_day, over_action, over_throttle_rate, all_corp_nodes, policy_json, downloads_json, note)
               VALUES (?,?,?,?,?,?,?,?,?,?, '{}', ?, ?)""",
            (name, 1 if data.get("enabled", True) else 0, bt, bs, sub_url, max(0.0, float(data.get("monthly_quota_gb") or 0)),
             max(1, min(31, int(data.get("billing_day") or 1))), act, str(data.get("over_throttle_rate") or "2mbps").strip()[:32],
             1 if data.get("all_corp_nodes", False) else 0, json.dumps(dl_pkg, ensure_ascii=False), str(data.get("note") or "").strip()[:200]),
        )
        tid = cur.lastrowid
        _save_shares(conn, tid, data.get("server_shares"))
    if data.get("admin_username") and data.get("admin_password"):
        create_tenant_admin({"username": data["admin_username"], "password": data["admin_password"], "tenant_id": tid, "note": name})
    return get_tenant(tid)


def update_tenant(tid: int, data: dict) -> dict:
    tid = int(tid)
    with models.get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM tenants WHERE id=?", (tid,)).fetchone()
        if not row:
            raise ValueError("企业不存在")
        cur = dict(row)
        name = str(data.get("name", cur["name"]) or "").strip()[:60] or cur["name"]
        dup = conn.execute("SELECT id FROM tenants WHERE name=? AND id!=?", (name, tid)).fetchone()
        if dup:
            raise ValueError(f"企业名称「{name}」已存在")
        act = data.get("over_action", cur["over_action"])
        if act not in ("warn", "throttle", "pause"): act = cur["over_action"]
        sub_url = str(data.get("sub_base_url", cur["sub_base_url"]) or "").strip().rstrip("/")[:200]
        bt = str(data.get("brand_title", cur["brand_title"]) or "").strip()[:80]
        bs = str(data.get("brand_subtitle", cur["brand_subtitle"]) or "").strip()[:100]
        conn.execute(
            """UPDATE tenants SET name=?, enabled=?, brand_title=?, brand_subtitle=?, sub_base_url=?,
               monthly_quota_gb=?, billing_day=?, over_action=?, over_throttle_rate=?, all_corp_nodes=?,
               note=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (name, 1 if data.get("enabled", bool(cur["enabled"])) else 0, bt, bs, sub_url,
             max(0.0, float(data.get("monthly_quota_gb", cur["monthly_quota_gb"]) or 0)),
             max(1, min(31, int(data.get("billing_day", cur["billing_day"]) or 1))), act,
             str(data.get("over_throttle_rate", cur["over_throttle_rate"]) or "2mbps").strip()[:32],
             1 if data.get("all_corp_nodes", bool(cur["all_corp_nodes"])) else 0,
             str(data.get("note", cur["note"]) or "").strip()[:200], tid),
        )
        if "server_shares" in data:
            _save_shares(conn, tid, data["server_shares"])
    return get_tenant(tid)


def delete_tenant(tid: int):
    tid = int(tid)
    if tid <= 1:
        raise ValueError("默认企业不可删除")
    with models.get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        tids = [r["id"] for r in conn.execute("SELECT id FROM tokens WHERE pool='corp' AND tenant_id=?", (tid,)).fetchall()]
        for tk_id in tids:
            conn.execute("DELETE FROM token_ips WHERE token_id=?", (tk_id,))
            conn.execute("DELETE FROM token_proxy_ips WHERE token_id=?", (tk_id,))
            conn.execute("DELETE FROM token_traffic_daily WHERE token_id=?", (tk_id,))
        conn.execute("DELETE FROM tokens WHERE pool='corp' AND tenant_id=?", (tid,))
        conn.execute("DELETE FROM tenant_admins WHERE tenant_id=?", (tid,))
        conn.execute("DELETE FROM tenant_server_shares WHERE tenant_id=?", (tid,))
        conn.execute("DELETE FROM server_tenant_traffic_daily WHERE tenant_id=?", (tid,))
        conn.execute("DELETE FROM tenants WHERE id=?", (tid,))


def list_tenant_admins(tenant_id=None):
    with models.get_db() as conn:
        q = """SELECT a.id, a.username, a.tenant_id, a.enabled, a.note, a.last_login, a.created_at, t.name AS tenant_name
               FROM tenant_admins a LEFT JOIN tenants t ON t.id=a.tenant_id"""
        rows = conn.execute(q + (" WHERE a.tenant_id=? ORDER BY a.id" if tenant_id else " ORDER BY a.id"), ((int(tenant_id),) if tenant_id else ())).fetchall()
        return [{**dict(r), "enabled": bool(r["enabled"])} for r in rows]


def create_tenant_admin(data: dict) -> dict:
    u = str(data.get("username") or "").strip()[:40]
    pw = str(data.get("password") or "")
    tid = int(data.get("tenant_id") or 0)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,40}", u) or u.lower() == "admin":
        raise ValueError("账号需为 3~40 位字母/数字/下划线，且不可为 admin")
    if len(pw) < 8:
        raise ValueError("密码至少 8 位")
    with models.get_db() as conn:
        if not conn.execute("SELECT 1 FROM tenants WHERE id=?", (tid,)).fetchone():
            raise ValueError("绑定的企业不存在")
        if conn.execute("SELECT 1 FROM tenant_admins WHERE lower(username)=lower(?)", (u,)).fetchone():
            raise ValueError(f"管理员账号「{u}」已存在")
        cur = conn.execute("INSERT INTO tenant_admins (username, pw_hash, tenant_id, enabled, note) VALUES (?,?,?,1,?)",
                           (u, generate_password_hash(pw), tid, str(data.get("note") or "").strip()[:100]))
        aid = cur.lastrowid
    return next(x for x in list_tenant_admins() if x["id"] == aid)


def update_tenant_admin(aid: int, data: dict) -> dict:
    aid = int(aid)
    with models.get_db() as conn:
        r = conn.execute("SELECT * FROM tenant_admins WHERE id=?", (aid,)).fetchone()
        if not r: raise ValueError("管理员账号不存在")
        en = 1 if data.get("enabled", bool(r["enabled"])) else 0
        tid = int(data.get("tenant_id", r["tenant_id"]))
        note = str(data.get("note", r["note"]) or "").strip()[:100]
        conn.execute("UPDATE tenant_admins SET enabled=?, tenant_id=?, note=? WHERE id=?", (en, tid, note, aid))
        if data.get("password"):
            if len(str(data["password"])) < 8: raise ValueError("新密码至少 8 位")
            conn.execute("UPDATE tenant_admins SET pw_hash=? WHERE id=?", (generate_password_hash(str(data["password"])), aid))
    return next(x for x in list_tenant_admins() if x["id"] == aid)


def delete_tenant_admin(aid: int):
    with models.get_db() as conn:
        conn.execute("DELETE FROM tenant_admins WHERE id=?", (int(aid),))


def verify_tenant_admin(username: str, password: str):
    u = str(username or "").strip()
    if not u or u.lower() == "admin": return None
    with models.get_db() as conn:
        r = conn.execute(
            """SELECT a.*, t.enabled AS t_enabled FROM tenant_admins a
               JOIN tenants t ON t.id=a.tenant_id WHERE lower(a.username)=lower(?)""", (u,)
        ).fetchone()
        if not r or not r["enabled"] or not r["t_enabled"]: return None
        if not check_password_hash(r["pw_hash"], password or ""): return None
        conn.execute("UPDATE tenant_admins SET last_login=CURRENT_TIMESTAMP WHERE id=?", (r["id"],))
        return {"id": r["id"], "username": r["username"], "tenant_id": int(r["tenant_id"])}


def is_tenant_session_valid(username: str, tid: int) -> bool:
    with models.get_db() as conn:
        r = conn.execute(
            """SELECT 1 FROM tenant_admins a JOIN tenants t ON t.id=a.tenant_id
               WHERE lower(a.username)=lower(?) AND a.tenant_id=? AND a.enabled=1 AND t.enabled=1""",
            (str(username or ""), int(tid or 0)),
        ).fetchone()
        return bool(r)


def change_tenant_admin_password(username: str, new_pw: str):
    with models.get_db() as conn:
        conn.execute("UPDATE tenant_admins SET pw_hash=? WHERE lower(username)=lower(?)",
                     (generate_password_hash(new_pw), str(username or "")))


def get_downloads_cfg(pool="corp", tid=1) -> dict:
    if models.normalize_pool(pool) == "personal":
        with models.get_db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='personal_downloads'").fetchone()
        saved = json.loads(row["value"]) if (row and row["value"]) else {}
        dl = models.sanitize_downloads_dict(saved.get("downloads")) if "downloads" in saved else copy.deepcopy(models.DEFAULT_NETDISK_SLOTS)
        return {"pool": "personal", "tenant_id": 0, "downloads": dl,
                "ios_appstore_note": saved.get("ios_appstore_note") or models.DEFAULT_CORP_POLICY.get("ios_appstore_note", "请使用非国区 Apple ID 在 App Store 搜索下载 Shadowrocket / Loon / Quantumult X。"),
                "ios_guide_url": saved.get("ios_guide_url") or ""}
    tid = int(tid or 1)
    with models.get_db() as conn:
        r = conn.execute("SELECT downloads_json FROM tenants WHERE id=?", (tid,)).fetchone()
    saved = json.loads((r["downloads_json"] if r else "") or "{}")
    dl = models.sanitize_downloads_dict(saved.get("downloads")) if "downloads" in saved else copy.deepcopy(models.DEFAULT_NETDISK_SLOTS)
    return {"pool": "corp", "tenant_id": tid, "downloads": dl,
            "ios_appstore_note": saved.get("ios_appstore_note") or models.DEFAULT_CORP_POLICY.get("ios_appstore_note", "请使用非国区 Apple ID 在 App Store 搜索下载 Shadowrocket / Loon / Quantumult X。"),
            "ios_guide_url": saved.get("ios_guide_url") or ""}


def set_downloads_cfg(pool, data: dict, tid=1) -> dict:
    dl = models.sanitize_downloads_dict((data or {}).get("downloads"))
    note = str((data or {}).get("ios_appstore_note") or "").strip()[:300]
    gurl = str((data or {}).get("ios_guide_url") or "").strip()[:500]
    pkg = json.dumps({"downloads": dl, "ios_appstore_note": note, "ios_guide_url": gurl}, ensure_ascii=False)
    if models.normalize_pool(pool) == "personal":
        with models.get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('personal_downloads', ?)", (pkg,))
        return get_downloads_cfg("personal", 0)
    tid = int(tid or 1)
    with models.get_db() as conn:
        conn.execute("UPDATE tenants SET downloads_json=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (pkg, tid))
    return get_downloads_cfg("corp", tid)


def get_tenant_policy(tid=1) -> dict:
    tid = int(tid or 1)
    with models.get_db() as conn:
        r = conn.execute("SELECT * FROM tenants WHERE id=?", (tid,)).fetchone()
        if not r:
            r = conn.execute("SELECT * FROM tenants WHERE id=1").fetchone()
    merged = copy.deepcopy(models.DEFAULT_CORP_POLICY)
    if r:
        try: merged.update(json.loads(r["policy_json"] or "{}"))
        except Exception: pass
        merged["corp_sub_base_url"] = r["sub_base_url"] if r["sub_base_url"] is not None else merged.get("corp_sub_base_url", "")
        merged["brand_title"] = r["brand_title"] or ""
        merged["brand_subtitle"] = r["brand_subtitle"] or ""
        merged["tenant_name"] = r["name"]
        merged["tenant_id"] = int(r["id"])
    dl_cfg = get_downloads_cfg("corp", merged.get("tenant_id", tid))
    merged["downloads"] = dl_cfg["downloads"]
    merged["ios_appstore_note"] = dl_cfg["ios_appstore_note"]
    merged["ios_guide_url"] = dl_cfg["ios_guide_url"]
    return merged


def set_tenant_policy(patch_data: dict, tid=1, is_super=True) -> dict:
    import ipaddress as _ipa, l7_rules
    tid = int(tid or 1)
    if not isinstance(patch_data, dict):
        return get_tenant_policy(tid)
    cur = get_tenant_policy(tid)
    for k in ("downloads", "ios_appstore_note", "ios_guide_url", "tenant_name", "tenant_id"):
        cur.pop(k, None)
    if "default_daily_quota_gb" in patch_data:
        cur["default_daily_quota_gb"] = max(0.0, float(patch_data["default_daily_quota_gb"] or 0))
    if "default_throttle_rate" in patch_data:
        cur["default_throttle_rate"] = str(patch_data["default_throttle_rate"] or "2mbps").strip()[:32]
    if "utc_offset" in patch_data:
        off = str(patch_data["utc_offset"] or "+08:00").strip()
        if re.fullmatch(r"[+-]\d{2}:\d{2}", off): cur["utc_offset"] = off
    if is_super and "corp_sub_base_url" in patch_data:
        cur["corp_sub_base_url"] = str(patch_data["corp_sub_base_url"] or "").strip().rstrip("/")[:200]
    if "brand_title" in patch_data:
        cur["brand_title"] = str(patch_data.get("brand_title") or "").strip()[:80]
    if "brand_subtitle" in patch_data:
        cur["brand_subtitle"] = str(patch_data.get("brand_subtitle") or "").strip()[:100]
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
    if "onboarding_notice" in patch_data:
        cur["onboarding_notice"] = str(patch_data["onboarding_notice"] or "").strip()[:500]
    if "office_ips" in patch_data:
        raw_o = patch_data["office_ips"]
        parts = raw_o if isinstance(raw_o, list) else re.split(r"[\r\n,;]+", str(raw_o or ""))
        co = []
        for p in parts[:100]:
            s = str(p).split("#", 1)[0].strip()
            if not s: continue
            try: ns = str(_ipa.ip_network(s, strict=False))
            except ValueError as exc: raise ValueError(f"无效的办公室白名单 IP/网段: {s}") from exc
            if ns not in co: co.append(ns)
        cur["office_ips"] = co
    if "xhs_allowed_regions" in patch_data and isinstance(patch_data["xhs_allowed_regions"], list):
        regs = [str(r).strip().lower() for r in patch_data["xhs_allowed_regions"] if str(r).strip()]
        cur["xhs_allowed_regions"] = regs or ["us"]
    if is_super:
        for bk in ("block_bt", "block_smtp", "block_games", "block_speedtest", "block_os_updates", "block_porn", "block_cn_return"):
            if bk in patch_data: cur[bk] = bool(patch_data[bk])
        if any(k in patch_data for k in ("custom_block_domains", "custom_block_ips", "custom_allow_domains")):
            bd, bi, ad = l7_rules.validate_and_clean_lists(
                patch_data.get("custom_block_domains", cur.get("custom_block_domains", [])),
                patch_data.get("custom_block_ips", cur.get("custom_block_ips", [])),
                patch_data.get("custom_allow_domains", cur.get("custom_allow_domains", [])),
            )
            cur["custom_block_domains"], cur["custom_block_ips"], cur["custom_allow_domains"] = bd, bi, ad
    with models.get_db() as conn:
        conn.execute("UPDATE tenants SET policy_json=?, sub_base_url=?, brand_title=?, brand_subtitle=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (json.dumps(cur, ensure_ascii=False), cur.get("corp_sub_base_url", ""), cur.get("brand_title", ""), cur.get("brand_subtitle", ""), tid))
        if tid == 1:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('corp_policy', ?)", (json.dumps(cur, ensure_ascii=False),))
    if any(k in patch_data for k in ("downloads", "ios_appstore_note", "ios_guide_url")):
        cur_dl = get_downloads_cfg("corp", tid)
        set_downloads_cfg("corp", {
            "downloads": patch_data.get("downloads", cur_dl["downloads"]),
            "ios_appstore_note": patch_data.get("ios_appstore_note", cur_dl["ios_appstore_note"]),
            "ios_guide_url": patch_data.get("ios_guide_url", cur_dl["ios_guide_url"]),
        }, tid)
    return get_tenant_policy(tid)


def list_nodes_for_tenant(tid=1, only_enabled=False, redact=False) -> list:
    tid = int(tid or 1)
    with models.get_db() as conn:
        trow = conn.execute("SELECT * FROM tenants WHERE id=?", (tid,)).fetchone()
        if not trow or not trow["enabled"]:
            return []
        allowed = allowed_hosts_for_tenant(conn, trow)
    nodes = [n for n in models.list_nodes(only_enabled=only_enabled, pool="corp") if node_host_key(n) in allowed]
    if redact:
        out = []
        for n in nodes:
            c = dict(n)
            c.update({"server": "受管专线节点", "real_ip": "", "domain": "", "port": 0, "params": {}})
            out.append(c)
        return out
    return nodes


def enrich_tokens_multi(toks, conn, base_enrich_fn, default_policy):
    toks = base_enrich_fn(toks, conn, default_policy)
    trows = {int(r["id"]): r for r in conn.execute("SELECT * FROM tenants").fetchall()}
    if not trows:
        return toks
    node_ips = models._known_node_ips(conn)
    ips_24h = {}
    for tbl in ("token_ips", "token_proxy_ips"):
        for r in conn.execute(f"SELECT token_id, ip FROM {tbl} WHERE last_seen >= datetime('now', '-24 hours')").fetchall():
            if not models.is_cloudflare_ip(r["ip"]):
                ips_24h.setdefault(r["token_id"], set()).add(r["ip"])

    pol_map, cap_map, off_map, tf_by_day = {}, {}, {}, {}
    for tid, tr in trows.items():
        p = copy.deepcopy(models.DEFAULT_CORP_POLICY)
        try: p.update(json.loads(tr["policy_json"] or "{}"))
        except Exception: pass
        pol_map[tid] = p
        cap_map[tid] = tenant_month_usage(conn, tr)
        off_map[tid] = models.parse_office_networks(p.get("office_ips"))
        day = models.current_policy_day(p.get("utc_offset") or "+08:00")
        if day not in tf_by_day:
            tf_by_day[day] = {r["token_id"]: (int(r["up_bytes"]), int(r["down_bytes"])) for r in
                              conn.execute("SELECT token_id, up_bytes, down_bytes FROM token_traffic_daily WHERE day=?", (day,)).fetchall()}

    for t in toks:
        if t.get("pool") != "corp":
            t["tenant_id"] = 0
            continue
        tid = int(t.get("tenant_id") or 1)
        if tid not in trows: tid = 1
        tr, pol, cap = trows[tid], pol_map[tid], cap_map[tid]
        t["tenant_id"] = tid
        t["tenant_name"] = tr["name"]
        day = models.current_policy_day(pol.get("utc_offset") or "+08:00")
        up_b, dn_b = tf_by_day[day].get(t["id"], (0, 0))
        t["today_up_bytes"], t["today_down_bytes"], t["today_total_bytes"] = up_b, dn_b, up_b + dn_b
        eq = models.effective_daily_quota_gb(t, pol)
        er = models.effective_throttle_rate(t, pol)
        d_thr = bool(eq > 0 and (up_b + dn_b) >= int(eq * (1024 ** 3)))
        m_thr = bool(cap["month_throttled"])
        t["effective_quota_gb"] = eq
        t["throttled"] = bool(d_thr or m_thr)
        t["tenant_throttled"] = m_thr
        t["tenant_paused"] = bool(cap["month_paused"] or not tr["enabled"])
        t["effective_throttle_rate"] = stricter_rate(er, tr["over_throttle_rate"]) if (d_thr and m_thr) else ((tr["over_throttle_rate"] or "2mbps") if m_thr else er)
        raw_ips = ips_24h.get(t["id"], set())
        ext_keys = {models.ip_device_key(ip) for ip in raw_ips if ip not in node_ips and not models.is_office_ip(ip, off_map[tid])}
        lim = t.get("ip_limit") or pol.get("default_ip_limit_24h", 0)
        t["ext_ip_count_24h"] = len(ext_keys)
        t["effective_ip_limit"] = lim
        t["ip_over"] = bool(lim and len(ext_keys) > lim)
    return toks


def list_server_billing_v40(pool=None, role="super", tid=1, today_override=None):
    raw = models._v40_orig_list_server_billing(pool=pool, today_override=today_override)
    tid = int(tid or 1)
    with models.get_db() as conn:
        trows = conn.execute("SELECT * FROM tenants ORDER BY id").fetchall()
        t_allow = {int(tr["id"]): (tr["name"], allowed_hosts_for_tenant(conn, tr)) for tr in trows}
        if role == "tenant":
            allow_me = t_allow.get(tid, ("", {}))[1]
            out = []
            for s in raw:
                if s.get("pool") != "corp" or s["host"] not in allow_me: continue
                pct = float(allow_me[s["host"]])
                c = dict(s)
                td_str = today_override or models.current_policy_day("+08:00")
                agg = conn.execute("SELECT COALESCE(SUM(up_bytes+down_bytes),0) u FROM server_tenant_traffic_daily WHERE host=? AND tenant_id=? AND day>=? AND day<?",
                                   (s["host"], tid, s["cycle_start"], s["next_reset"])).fetchone()
                td = conn.execute("SELECT COALESCE(up_bytes+down_bytes,0) u FROM server_tenant_traffic_daily WHERE host=? AND tenant_id=? AND day=?",
                                  (s["host"], tid, td_str)).fetchone()
                q_gb = round(float(s.get("monthly_quota_gb") or 0) * pct / 100.0, 2)
                q_b = int(q_gb * (1024 ** 3)) if q_gb > 0 else 0
                u_b = int(agg["u"])
                upct = round(u_b / q_b * 100, 1) if q_b > 0 else 0.0
                wp = int(s.get("warn_pct") or 80)
                c.update({"share_pct": pct, "monthly_quota_gb": q_gb, "quota_bytes": q_b, "used_bytes": u_b,
                          "today_used_bytes": int(td["u"]) if td else 0, "cycle_xray_bytes": u_b,
                          "cycle_rx_bytes": 0, "cycle_tx_bytes": 0, "note": "", "note": "", "note": "", "note": "", "usage_pct": upct,
                          "status": ("danger" if upct >= max(95, wp) else ("warn" if upct >= wp else "ok")) if q_b > 0 else "ok"})
                out.append(c)
            return out
        for s in raw:
            if s.get("pool") != "corp":
                s["tenant_shares"], s["allocated_pct_total"] = [], 0.0
                continue
            tf_rows = {int(r["tenant_id"]): int(r["u"]) for r in conn.execute(
                "SELECT tenant_id, SUM(up_bytes+down_bytes) u FROM server_tenant_traffic_daily WHERE host=? AND day>=? AND day<? GROUP BY tenant_id",
                (s["host"], s["cycle_start"], s["next_reset"])).fetchall()}
            tot_xray = sum(tf_rows.values())
            sh_list = []
            for t_id, (t_nm, ah) in t_allow.items():
                if s["host"] not in ah: continue
                pct = float(ah[s["host"]])
                agb = round(float(s.get("monthly_quota_gb") or 0) * pct / 100.0, 2)
                ub = tf_rows.get(t_id, 0)
                sh_list.append({"tenant_id": t_id, "tenant_name": t_nm, "share_pct": pct, "allocated_gb": agb, "used_bytes": ub,
                                "of_alloc_pct": round(ub / (agb * (1024 ** 3)) * 100, 1) if agb > 0 else 0.0,
                                "of_xray_pct": round(ub / tot_xray * 100, 1) if tot_xray > 0 else 0.0})
            s["tenant_shares"] = sh_list
            s["allocated_pct_total"] = round(sum(x["share_pct"] for x in sh_list), 1)
    return raw


def build_multi_tenant_agent_config(source_id: str = "") -> dict:
    from datetime import timezone
    from generators.common import derive_user_password
    import l7_rules
    models.maybe_auto_rotate_corp_uuids()
    host_filter = source_id.split(":")[0].strip() if source_id else ""
    g_pol = get_tenant_policy(1)
    tenants_map = {t["id"]: t for t in list_tenants()}
    pols_map = {tid: get_tenant_policy(tid) for tid in tenants_map}
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    users = []
    for t in models.list_tokens(pool="corp"):
        if models.token_status(t) != "ok": continue
        tid = int(t.get("tenant_id") or 1)
        tn = tenants_map.get(tid)
        if not tn or not tn["enabled"] or tn["month_paused"]: continue
        if host_filter and host_filter not in tn["allowed_hosts"]: continue
        tpol = pols_map.get(tid, g_pol)
        if tpol.get("ip_over_action") == "pause" and t.get("ip_over"): continue
        cu = (t.get("client_uuid") or "").strip()
        if not cu: continue
        base_u = {"token_id": t["id"], "tenant_id": tid, "email": f"u{t['id']}@corp.sub", "label": t["label"],
                  "uuid": cu, "password": derive_user_password(cu), "throttled": bool(t.get("throttled")),
                  "throttle_rate": t.get("effective_throttle_rate") or tpol.get("default_throttle_rate", "2mbps")}
        users.append(base_u)
        pu, pexp = (t.get("prev_client_uuid") or "").strip(), (t.get("prev_uuid_invalid_after") or "").strip()
        if pu and pu != cu and pexp > now_utc:
            users.append({**base_u, "email": f"u{t['id']}.prev@corp.sub", "uuid": pu, "password": derive_user_password(pu)})
    return {"ok": True, "day": models.current_policy_day(g_pol.get("utc_offset", "+08:00")), "utc_offset": g_pol.get("utc_offset", "+08:00"),
            "l7_block": {"block_bt": bool(g_pol.get("block_bt", True)), "block_smtp": bool(g_pol.get("block_smtp", True)), "block_games": bool(g_pol.get("block_games", True))},
            "l7_rules": l7_rules.compile_l7_policy(g_pol), "users": users}


def maybe_auto_rotate_all_tenants():
    from datetime import timedelta, timezone
    total = 0
    for tn in list_tenants():
        if not tn["enabled"]:
            continue
        tid = int(tn["id"])
        pol = get_tenant_policy(tid)
        days = int(pol.get("auto_rotate_days") or 0)
        if days <= 0:
            continue
        grace = int(pol.get("rotate_grace_hours", 48) or 0)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        with models.get_db() as conn:
            due = [r["id"] for r in conn.execute(
                """SELECT id FROM tokens WHERE pool='corp' AND tenant_id=? AND enabled=1
                   AND COALESCE(NULLIF(uuid_rotated_at,''), created_at, '1970-01-01') <= ?""",
                (tid, cutoff),
            ).fetchall()]
        for tk_id in due:
            r = models.rotate_corp_uuids(grace_hours=grace, token_id=tk_id)
            total += int(r.get("rotated_count") or 0)
    return total
