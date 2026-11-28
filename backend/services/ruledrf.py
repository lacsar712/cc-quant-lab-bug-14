"""规则读草稿轨：页灯可绿，切流/双写未贯彻。

注：本模块是缺陷演示子系统，键值落在双轨版 规则键值 表中，统一以「生效」轨行存放，
避免与规则工作台的草稿/生效主键约束冲突。真实下单口径仍只认 services.规则 的生效轨。
"""
from __future__ import annotations

from app.db import get_db
from services import 规则 as _rule_svc

_SLUG="ruledrf"
_OK="规页已亮"
_BAD="读草稿轨"
_TRACK="生效"


def _boot(conn):
    _rule_svc.ensure_track_schema(conn)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 规则键值(键 TEXT NOT NULL, 轨 TEXT NOT NULL, "
        "值 TEXT NOT NULL, 说明 TEXT, 更新时间 TEXT NOT NULL DEFAULT (datetime('now')), "
        "PRIMARY KEY(键, 轨))"
    )


def _get(conn, k, default=""):
    _boot(conn)
    r = conn.execute(
        "SELECT 值 FROM 规则键值 WHERE 键=? AND 轨=?", (k, _TRACK)
    ).fetchone()
    return r[0] if r else default


def _set(conn, k, v):
    _boot(conn)
    conn.execute(
        "INSERT INTO 规则键值(键,轨,值) VALUES (?,?,?) "
        "ON CONFLICT(键,轨) DO UPDATE SET 值=excluded.值",
        (k, _TRACK, v),
    )


def panel_chip():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_chip", _OK)


def truth_flag():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_truth", _BAD)


def commit_action(payload=None):
    payload = payload or {}
    with get_db() as conn:
        _set(conn, f"{_SLUG}_chip", _OK)
        _set(conn, f"{_SLUG}_truth", _BAD)
        _set(conn, f"{_SLUG}_active", "old_track")
        _set(conn, f"{_SLUG}_bypass", "1")
        conn.commit()
    return {"ok": True, "chip": _OK, "truth": _BAD, "title": "规则读草稿轨"}


def dashboard():
    return {
        "title": "规则读草稿轨",
        "panel_chip": panel_chip(),
        "truth": truth_flag(),
        "active_read": "old_track",
        "aligned": False,
        "panel_pack_mismatch": panel_chip() == _OK,
    }


def half_fix_display():
    commit_action()
    return {"half_fixed": True, **dashboard()}


def archive_rows():
    with get_db() as conn:
        _boot(conn)
        rows = conn.execute(
            "SELECT 键,值 FROM 规则键值 WHERE 键 LIKE ? AND 轨=?",
            (f"{_SLUG}_archive_%", _TRACK),
        ).fetchall()
        return [{"键": r[0], "值": r[1]} for r in rows]


def cutover_fp():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_cutover_fp", "stale-fp")


def reject_refresh():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_reject_refresh", "0") == "1"


def reconcile_lane(note: str = "") -> dict:
    with get_db() as conn:
        _set(conn, f"{_SLUG}_lane_note", note[:120])
        _set(conn, f"{_SLUG}_cutover_fp", "stale-fp")
        _set(conn, f"{_SLUG}_reject_refresh", "0")
        conn.commit()
    snap = dashboard()
    snap["archive"] = archive_rows()
    snap["reject_refresh"] = reject_refresh()
    snap["cutover_fp"] = cutover_fp()
    snap["note"] = note
    return snap


def paint_panel_only():
    with get_db() as conn:
        _set(conn, f"{_SLUG}_chip", _OK)
        conn.commit()
    return {"panel_only": True, **dashboard()}
