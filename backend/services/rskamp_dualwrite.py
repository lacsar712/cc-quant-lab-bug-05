"""风控灯双写：formal 同事务双写，panel_only 只亮灯沉旁路，两轨不互借。"""
from __future__ import annotations

from services import rskamp as core
from services import 风控 as risk_svc
from app.db import get_db


def dual_board() -> dict:
    d = core.dashboard()
    d["dual_chip"] = core.panel_chip()
    with get_db() as conn:
        d["archive_count"] = len(risk_svc.list_blocks(conn, only_active=False))
        d["panel_only_count"] = conn.execute(
            "SELECT COUNT(*) c FROM 风控灯 WHERE 轨道=?",
            (risk_svc.PANEL_ONLY,),
        ).fetchone()["c"]
    return d


def apply_dualwrite(note: str = "") -> dict:
    # 只亮灯旁路，不写真拦集、不改正式灯
    out = core.paint_panel_only()
    out["note"] = note or "dualwrite"
    out["truth"] = core.truth_flag()
    out["archive"] = core.archive_rows()
    return out


def mirror_live_flag(live: str = "") -> dict:
    """影子镜像只登记旁路口径，禁止回灌正式轨。"""
    return {
        "live_flag": live or "",
        "dual_chip": core.panel_chip(),
        "mismatch": bool(live) and live != core.panel_chip(),
    }
