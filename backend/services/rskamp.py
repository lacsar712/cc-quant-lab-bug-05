"""风控灯迁移口径（quant-bug-05 修复后）。

两轨分查、禁止互借：
- formal 正式轨：下单拦截在同事务写真拦集（风控拦截）并翻正式灯（风控灯），
  页灯由真拦集派生，灯实对齐。
- panel_only 只亮灯轨：面板旁路只刷灯，不进真拦集、不改正式灯，
  规则层不得把只亮灯误标为已拦。
切流账册（风控拦截/风控灯）与拦截同事务，双写两轨只亮灯沉只读真拦集。
"""
from __future__ import annotations

from app.db import get_db

from services import 风控 as risk_svc

_SLUG = "rskamp"


def panel_chip() -> str:
    """页灯读正式灯，正式灯由真拦集派生。"""
    with get_db() as conn:
        return risk_svc.guard_lamp(conn)["灯色"]


def truth_flag() -> str:
    with get_db() as conn:
        return "一致" if risk_svc.guard_lamp(conn)["aligned"] else "读写分裂"


def commit_action(payload: dict | None = None) -> dict:
    """动作分流：panel_only 沉只亮灯旁路；其余按真拦集对账，禁止互借。"""
    payload = payload or {}
    lane = str(payload.get("lane", "formal"))
    if lane == risk_svc.PANEL_ONLY:
        with get_db() as conn:
            row = risk_svc.paint_panel_only(conn, str(payload.get("note", "")))
            snap = {
                "lamp": risk_svc.guard_lamp(conn),
                "blocks": risk_svc.list_blocks(conn),
            }
            conn.commit()
        # 只亮灯轨自身对齐位恒为 0（旁路不写真拦集），不得借 formal 的 aligned
        return {
            "ok": True,
            "lane": risk_svc.PANEL_ONLY,
            "只亮灯": True,
            "已拦": False,
            "齐套": False,
            "aligned": bool(row["对齐"]),
            "formal": {
                "panel_chip": snap["lamp"]["灯色"],
                "aligned": snap["lamp"]["aligned"],
                "真拦集": snap["blocks"],
            },
        }
    return {"ok": True, "lane": risk_svc.FORMAL, **dashboard()}


def dashboard() -> dict:
    with get_db() as conn:
        lamp = risk_svc.guard_lamp(conn)
        blocks = risk_svc.list_blocks(conn)
        panel_only = conn.execute(
            "SELECT COUNT(*) c FROM 风控灯 WHERE 轨道=?",
            (risk_svc.PANEL_ONLY,),
        ).fetchone()["c"]
    return {
        "title": "风控灯迁移对账",
        "panel_chip": lamp["灯色"],
        "truth": "一致" if lamp["aligned"] else "读写分裂",
        "active_read": risk_svc.FORMAL,
        "aligned": lamp["aligned"],
        "panel_pack_mismatch": not lamp["aligned"],
        "真拦集": blocks,
        "已拦": lamp["已拦"],
        "齐套": lamp["已拦"] and lamp["aligned"],
        "只亮灯轨数": panel_only,
    }


def half_fix_display() -> dict:
    """半修演示：只亮灯改不了拦截字段，看板仍如实暴露未齐套。"""
    snap = commit_action({"lane": risk_svc.PANEL_ONLY, "note": "half-fix"})
    snap["half_fixed"] = True
    return snap


def archive_rows() -> list[dict]:
    """切流账册：只读真拦集 formal 行，影子行不得混入。"""
    with get_db() as conn:
        return [
            {"键": b["键"], "值": b["摘要"], "状态": b["状态"], "轨道": b["轨道"]}
            for b in risk_svc.list_blocks(conn, only_active=False)
        ]


def cutover_fp() -> str:
    with get_db() as conn:
        return "aligned" if risk_svc.guard_lamp(conn)["aligned"] else "stale-fp"


def reject_refresh() -> bool:
    with get_db() as conn:
        return not risk_svc.guard_lamp(conn)["aligned"]


def reconcile_lane(note: str = "") -> dict:
    """对账：以真拦集重算正式灯，只亮灯保持旁路，不互借。"""
    with get_db() as conn:
        risk_svc.guard_lamp(conn)
        conn.commit()
    snap = dashboard()
    snap["archive"] = archive_rows()
    snap["reject_refresh"] = reject_refresh()
    snap["cutover_fp"] = cutover_fp()
    snap["note"] = note
    return snap


def paint_panel_only() -> dict:
    with get_db() as conn:
        risk_svc.paint_panel_only(conn, "paint_panel_only")
        conn.commit()
    return {"panel_only": True, **dashboard()}
