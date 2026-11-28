"""风控灯切流账册：读真拦集 formal，影子与正式禁止互借。"""
from __future__ import annotations

from services import rskamp as core
from services import 风控 as risk_svc
from app.db import get_db


def board() -> dict:
    d = core.dashboard()
    d["cutover_fp"] = core.cutover_fp()
    d["reject_refresh"] = core.reject_refresh()
    return d


def append_cutover(ref_id: int, note: str = "") -> dict:
    snap = core.reconcile_lane(note or f"cutover-{ref_id}")
    snap["ref_id"] = ref_id
    # 灯实对齐后不存在面板包错配
    with get_db() as conn:
        snap["panel_pack_mismatch"] = not risk_svc.guard_lamp(conn)["aligned"]
    return snap


def stale_refresh_guard() -> dict:
    return {
        "reject_refresh": core.reject_refresh(),
        "stale": core.reject_refresh(),
        "chip": core.panel_chip(),
    }
