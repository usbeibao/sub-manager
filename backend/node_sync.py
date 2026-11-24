"""Atomic database ingestion. DNS is external and cannot share this transaction."""
import json
import models


class SyncConflict(ValueError):
    pass


def sync_nodes(items, source_id="", mode="merge"):
    results = []
    with models.get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        matched_ids = set()
        for item in items:
            key = item.get("source_key", "") if source_id else ""
            row = None
            if source_id:
                row = conn.execute("SELECT * FROM nodes WHERE source_id=? AND source_key=?",
                                   (source_id, key)).fetchone()
                if row is None:
                    # Adopt a pre-upgrade row only when there is one unambiguous candidate.
                    candidates = conn.execute(
                        "SELECT * FROM nodes WHERE COALESCE(source_id,'')='' AND "
                        "((name=? AND type=?) OR (server=? AND port=? AND type=?))",
                        (item["name"], item["type"], item["server"], item["port"], item["type"]),
                    ).fetchall()
                    if len(candidates) > 1:
                        raise SyncConflict("旧节点匹配不唯一，请先在面板核对重复节点")
                    row = candidates[0] if candidates else None
            else:
                candidates = conn.execute("SELECT * FROM nodes WHERE server=? AND port=? AND type=?",
                                          (item["server"], item["port"], item["type"])).fetchall()
                if len(candidates) > 1:
                    raise SyncConflict("相同地址/端口/协议存在多个节点，请使用 source_id/source_key 推送")
                row = candidates[0] if candidates else None
            if row and row["id"] in matched_ids:
                raise SyncConflict("同一批次多个条目匹配到同一个旧节点")
            params = dict(item.get("params", {}))
            params.pop("prikey", None)
            if row:
                node_id = row["id"]
                # Keep UI-owned name (for sourced rows), note, order, enabled, and region.
                conn.execute(
                    """UPDATE nodes SET name=?,type=?,server=?,port=?,domain=?,real_ip=?,params=?,isp=?,
                    source_id=?,source_key=?,source_active=1,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                    (row["name"] if row["source_id"] else item["name"], item["type"], item["server"],
                     item["port"], item.get("domain", row["domain"]), item.get("real_ip", row["real_ip"]),
                     json.dumps(params, ensure_ascii=False), item.get("isp", row["isp"]),
                     source_id or row["source_id"], key or row["source_key"], node_id),
                )
                created = False
            else:
                cur = conn.execute(
                    """INSERT INTO nodes (name,type,server,port,domain,real_ip,region,params,isp,source_id,source_key)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (item["name"], item["type"], item["server"], item["port"], item.get("domain", ""),
                     item.get("real_ip", ""), item.get("region", "other"), json.dumps(params, ensure_ascii=False),
                     item.get("isp", ""), source_id, key),
                )
                node_id, created = cur.lastrowid, True
            matched_ids.add(node_id)
            results.append({"id": node_id, "created": created, "name": item["name"], "server": item["server"]})
        deactivated = 0
        if source_id and mode == "snapshot":
            placeholders = ",".join("?" for _ in matched_ids)
            cur = conn.execute(
                f"UPDATE nodes SET source_active=0,updated_at=CURRENT_TIMESTAMP WHERE source_id=? "
                f"AND source_active=1 AND id NOT IN ({placeholders})", [source_id, *matched_ids])
            deactivated = cur.rowcount
        created_cnt = sum(1 for r in results if r["created"])
        updated_cnt = len(results) - created_cnt
        conn.execute(
            """INSERT INTO sync_logs (source_id, mode, total_count, created_count, updated_count, deactivated)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (source_id or "(manual/legacy)", mode, len(results), created_cnt, updated_cnt, deactivated),
        )
        conn.execute(
            "DELETE FROM sync_logs WHERE id NOT IN (SELECT id FROM sync_logs ORDER BY id DESC LIMIT 100)"
        )
    return {"ok": True, "sync_version": 1, "results": results, "deactivated": deactivated}
