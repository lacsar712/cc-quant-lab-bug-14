"""规则键值维护：草稿轨 / 生效轨分轨。

读轨约定（quant-bug-14）：
- 规则工作台的保存只写「草稿轨」，草稿沉冷层，永不顶替生效值；
- 现行风控 / 仿真下单 / 回测只读「生效轨」键集合（get_effective_rule）；
- 发布（publish）把草稿提升为生效，双写两轨后草稿沉入只读键集；
- 禁止把两轨做合成合并查询后再让下单口径读取——回写当场即读分叉。
"""
from __future__ import annotations

from app.db import rows_to_list

EFFECTIVE = "生效"
DRAFT = "草稿"


def ensure_track_schema(conn) -> None:
    """幂等迁移：为 规则键值 增加 轨 列并重建复合主键。

    单轨老数据一律视为「生效轨」基线，避免把历史值错当草稿。
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(规则键值)").fetchall()}
    if "轨" in cols:
        return
    conn.execute("ALTER TABLE 规则键值 RENAME TO 规则键值_单轨旧表")
    conn.execute(
        """CREATE TABLE 规则键值 (
               键 TEXT NOT NULL,
               轨 TEXT NOT NULL,
               值 TEXT NOT NULL,
               说明 TEXT,
               更新时间 TEXT NOT NULL DEFAULT (datetime('now')),
               PRIMARY KEY (键, 轨)
           )"""
    )
    conn.execute(
        """INSERT INTO 规则键值 (键, 轨, 值, 说明, 更新时间)
           SELECT 键, ?, 值, 说明, 更新时间 FROM 规则键值_单轨旧表""",
        (EFFECTIVE,),
    )
    conn.execute("DROP TABLE 规则键值_单轨旧表")
    conn.commit()


def get_effective_rule(conn, key: str, default: str = "") -> str:
    """现行风控/下单/回测唯一读口：只读生效轨，绝不读草稿。"""
    ensure_track_schema(conn)
    row = conn.execute(
        "SELECT 值 FROM 规则键值 WHERE 键=? AND 轨=?",
        (key, EFFECTIVE),
    ).fetchone()
    return str(row["值"]) if row else default


def get_draft_rule(conn, key: str) -> str | None:
    ensure_track_schema(conn)
    row = conn.execute(
        "SELECT 值 FROM 规则键值 WHERE 键=? AND 轨=?",
        (key, DRAFT),
    ).fetchone()
    return str(row["值"]) if row else None


def get_rule(conn, key: str, default: str = "") -> str:
    """兼容旧调用名：语义固定为生效轨读取。"""
    return get_effective_rule(conn, key, default)


def upsert_rule(conn, key: str, value: str, note: str = "") -> dict:
    """工作台保存：只写草稿轨，生效轨保持不动（草稿沉冷层）。"""
    ensure_track_schema(conn)
    key = key.strip()
    value = str(value)
    conn.execute(
        """INSERT INTO 规则键值 (键, 轨, 值, 说明) VALUES (?,?,?,?)
           ON CONFLICT(键, 轨) DO UPDATE SET 值=excluded.值, 说明=excluded.说明,
           更新时间=datetime('now')""",
        (key, DRAFT, value, note),
    )
    conn.commit()
    return _merged_one(conn, key)


def _merged_one(conn, key: str) -> dict:
    eff = conn.execute(
        "SELECT 值, 说明, 更新时间 FROM 规则键值 WHERE 键=? AND 轨=?",
        (key, EFFECTIVE),
    ).fetchone()
    draft = conn.execute(
        "SELECT 值, 说明, 更新时间 FROM 规则键值 WHERE 键=? AND 轨=?",
        (key, DRAFT),
    ).fetchone()
    draft_value = str(draft["值"]) if draft else None
    eff_value = str(eff["值"]) if eff else ""
    return {
        "键": key,
        "值": eff_value,  # 生效值，绝不被草稿顶替
        "草稿值": draft_value,
        "待生效": draft is not None and draft_value != eff_value,
        "说明": (eff["说明"] if eff else None) or (draft["说明"] if draft else ""),
        "更新时间": eff["更新时间"] if eff else (draft["更新时间"] if draft else None),
    }


def list_rules(conn) -> list[dict]:
    """规页列表：以生效键集合为主，草稿单列标注，禁止草稿回刷生效列。"""
    ensure_track_schema(conn)
    rows = conn.execute(
        "SELECT 键, 轨, 值, 说明, 更新时间 FROM 规则键值 ORDER BY 键, 轨"
    ).fetchall()
    grouped: dict[str, dict] = {}
    order: list[str] = []
    for r in rows:
        k = r["键"]
        if k not in grouped:
            grouped[k] = {"键": k, "值": "", "草稿值": None, "说明": "", "更新时间": None}
            order.append(k)
        item = grouped[k]
        if r["轨"] == EFFECTIVE:
            item["值"] = str(r["值"])
            item["说明"] = r["说明"]
            item["更新时间"] = r["更新时间"]
        elif r["轨"] == DRAFT:
            item["草稿值"] = str(r["值"])
            if not item["说明"]:
                item["说明"] = r["说明"]
    out = []
    for k in order:
        item = grouped[k]
        item["待生效"] = item["草稿值"] is not None and item["草稿值"] != item["值"]
        out.append(item)
    return out


def publish_rules(conn, keys: list[str] | None = None) -> dict:
    """切流发布：草稿提升为生效；双写后清除该键草稿（草稿沉只读键集）。"""
    ensure_track_schema(conn)
    draft_rows = conn.execute(
        "SELECT 键, 值, 说明 FROM 规则键值 WHERE 轨=?",
        (DRAFT,),
    ).fetchall()
    targets = [r for r in draft_rows if keys is None or r["键"] in keys]
    for r in targets:
        conn.execute(
            """INSERT INTO 规则键值 (键, 轨, 值, 说明) VALUES (?,?,?,?)
               ON CONFLICT(键, 轨) DO UPDATE SET 值=excluded.值, 说明=excluded.说明,
               更新时间=datetime('now')""",
            (r["键"], EFFECTIVE, r["值"], r["说明"]),
        )
        conn.execute(
            "DELETE FROM 规则键值 WHERE 键=? AND 轨=?",
            (r["键"], DRAFT),
        )
    conn.commit()
    return track_status(conn)


def effective_snapshot(conn, keys: list[str] | None = None) -> dict[str, str]:
    """回测/对账的生效键快照：只取生效轨，草稿不入快照。"""
    ensure_track_schema(conn)
    sql = "SELECT 键, 值 FROM 规则键值 WHERE 轨=?"
    params: tuple = (EFFECTIVE,)
    if keys is not None:
        placeholders = ",".join("?" for _ in keys)
        sql += f" AND 键 IN ({placeholders})"
        params = (EFFECTIVE, *keys)
    return {r["键"]: str(r["值"]) for r in conn.execute(sql, params).fetchall()}


def pending_keys(conn) -> list[str]:
    ensure_track_schema(conn)
    rows = conn.execute(
        """SELECT d.键 FROM 规则键值 d
           JOIN 规则键值 e ON e.键=d.键 AND e.轨=?
           WHERE d.轨=? AND d.值 <> e.值""",
        (EFFECTIVE, DRAFT),
    ).fetchall()
    return [r["键"] for r in rows]


def track_status(conn) -> dict:
    """如实反映读轨与对齐状态，禁止虚构生效绿。"""
    ensure_track_schema(conn)
    pending = pending_keys(conn)
    return {
        "读轨": EFFECTIVE,
        "aligned": len(pending) == 0,
        "pending_keys": pending,
        "effective": effective_snapshot(conn),
    }
