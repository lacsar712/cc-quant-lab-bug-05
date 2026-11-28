"""风控灯读写分裂审计汇总（修复后：灯实对齐，两轨分查）。"""
from __future__ import annotations

from services import rskamp as core
from backend.services import rskamp_cutover as cut
from backend.services import rskamp_dualwrite as dual


def audit_summary() -> dict:
    return {
        "core": core.dashboard(),
        "cutover": cut.board(),
        "dual": dual.dual_board(),
        "half": core.half_fix_display(),
    }
