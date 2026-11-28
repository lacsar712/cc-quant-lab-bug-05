"""风控尺：超额拦截与告警写库。

修复 quant-bug-05 风控灯分裂：
- 拦截字段（真拦集 风控拦截）与风控灯（风控灯 formal 轨）在同一事务内双写，
  下单改读真拦集，页灯由真拦集派生，灯实同事务对齐，杜绝假绿。
- 只亮灯写 panel_only 旁路轨，不进真拦集、不与正式轨互借。
"""
from __future__ import annotations

from app.config import Config
from app.db import rows_to_list

from services import 规则 as rule_svc

FORMAL = "formal"
PANEL_ONLY = "panel_only"
灯绿 = "绿"
灯红 = "红"


def list_alerts(conn, only_open: bool = True) -> list[dict]:
    sql = "SELECT id, 级别, 类别, 摘要, 详情, 已处置, 产生时间 FROM 风控告警"
    if only_open:
        sql += " WHERE 已处置=0"
    sql += " ORDER BY id DESC"
    return rows_to_list(conn.execute(sql))


def raise_alert(conn, level: str, category: str, summary: str, detail: str = "") -> dict:
    conn.execute(
        """INSERT INTO 风控告警 (级别, 类别, 摘要, 详情) VALUES (?,?,?,?)""",
        (level, category, summary, detail),
    )
    aid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    row = conn.execute("SELECT * FROM 风控告警 WHERE id=?", (aid,)).fetchone()
    return {k: row[k] for k in row.keys()}


def dismiss_alert(conn, alert_id: int) -> bool:
    cur = conn.execute("UPDATE 风控告警 SET 已处置=1 WHERE id=?", (alert_id,))
    return cur.rowcount > 0


def check_order_guard(conn, symbol_id: int, offset: str, lots: int, open_lots: int) -> dict:
    max_lots = int(rule_svc.get_rule(conn, "max_lots", str(Config.MAX_POSITION_LOTS)))
    if offset == "开" and open_lots + lots > max_lots:
        return {
            "ok": False,
            "key": "max_lots",
            "threshold": str(max_lots),
            "message": f"超过单品种上限 {max_lots} 手（当前 {open_lots}）",
        }
    daily = conn.execute(
        """SELECT COALESCE(SUM(净盈亏),0) s FROM 盈亏日结
           WHERE 交易日 = date('now')"""
    ).fetchone()["s"]
    max_loss = float(rule_svc.get_rule(conn, "max_daily_loss", str(Config.MAX_DAILY_LOSS)))
    if daily < -max_loss:
        return {
            "ok": False,
            "key": "max_daily_loss",
            "threshold": str(max_loss),
            "message": f"当日亏损已触线 {max_loss}，禁止加仓",
        }
    return {"ok": True}


def _record_block(
    conn,
    source: str,
    key: str,
    summary: str,
    symbol_id: int | None = None,
    offset: str | None = None,
    lots: int | None = None,
    threshold: str = "",
    detail: str = "",
    alert_id: int | None = None,
) -> dict:
    """写真拦集（formal 轨有效拦截字段）。"""
    conn.execute(
        """INSERT INTO 风控拦截
           (轨道, 来源, 键, 品种_id, 开平, 手数, 阈值, 口径, 摘要, 告警_id, 状态)
           VALUES (?,?,?,?,?,?,?,?,?,?, '有效')""",
        (FORMAL, source, key, symbol_id, offset, lots, threshold, detail, summary, alert_id),
    )
    bid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    row = conn.execute("SELECT * FROM 风控拦截 WHERE id=?", (bid,)).fetchone()
    return {k: row[k] for k in row.keys()}


def list_blocks(conn, only_active: bool = True) -> list[dict]:
    """真拦集：只返回 formal 轨；panel_only 旁路禁止混入。"""
    sql = "SELECT * FROM 风控拦截 WHERE 轨道=?"
    if only_active:
        sql += " AND 状态='有效'"
    sql += " ORDER BY id DESC"
    return rows_to_list(conn.execute(sql, (FORMAL,)))


def _refresh_formal_lamp(conn) -> dict:
    """灯由真拦集派生并同库同事务写入 formal 轨，灯实必然对齐。"""
    active = conn.execute(
        "SELECT COUNT(*) c FROM 风控拦截 WHERE 轨道=? AND 状态='有效'",
        (FORMAL,),
    ).fetchone()["c"]
    blocked = active > 0
    color = 灯红 if blocked else 灯绿
    conn.execute(
        """INSERT INTO 风控灯 (轨道, 灯色, 已拦, 对齐, 备注, 更新时间)
           VALUES (?,?,?,1,?,datetime('now'))
           ON CONFLICT(轨道) DO UPDATE SET
             灯色=excluded.灯色, 已拦=excluded.已拦, 对齐=1,
             备注=excluded.备注, 更新时间=datetime('now')""",
        (FORMAL, color, 1 if blocked else 0, "由真拦集 formal 派生"),
    )
    row = conn.execute("SELECT * FROM 风控灯 WHERE 轨道=?", (FORMAL,)).fetchone()
    return {k: row[k] for k in row.keys()}


def guard_lamp(conn) -> dict:
    """正式风控灯状态；无记录时以真拦集口径初始化（绿且一致）。"""
    row = conn.execute("SELECT * FROM 风控灯 WHERE 轨道=?", (FORMAL,)).fetchone()
    if row is None:
        row = _refresh_formal_lamp(conn)
    active = conn.execute(
        "SELECT COUNT(*) c FROM 风控拦截 WHERE 轨道=? AND 状态='有效'",
        (FORMAL,),
    ).fetchone()["c"]
    blocked = active > 0
    color = 灯红 if blocked else 灯绿
    return {
        "灯色": color,
        "已拦": blocked,
        "aligned": bool(row["对齐"]) and row["灯色"] == color,
        "轨道": FORMAL,
        "有效拦截数": active,
    }


def reject_order(
    conn,
    guard: dict,
    symbol_id: int,
    offset: str,
    lots: int,
    symbol_code: str,
) -> dict:
    """拦截与灯同事务：告警 -> 真拦集 -> 翻灯，一次提交，缺一即假绿。"""
    alert = raise_alert(
        conn,
        "拦截",
        "下单超额",
        guard.get("message", "风控拒绝"),
        f"品种 {symbol_code} 请求 {offset}{lots}手",
    )
    block = _record_block(
        conn,
        source="order_guard",
        key=guard.get("key", "max_lots"),
        summary=guard.get("message", "风控拒绝"),
        symbol_id=symbol_id,
        offset=offset,
        lots=int(lots),
        threshold=str(guard.get("threshold", "")),
        detail=f"品种 {symbol_code} 请求 {offset}{lots}手",
        alert_id=alert["id"],
    )
    lamp = _refresh_formal_lamp(conn)
    return {"alert": alert, "block": block, "lamp": lamp}


def paint_panel_only(conn, note: str = "") -> dict:
    """只亮灯：写 panel_only 旁路轨，不碰真拦集与正式灯。"""
    conn.execute(
        """INSERT INTO 风控灯 (轨道, 灯色, 已拦, 对齐, 备注, 更新时间)
           VALUES (?, ?, 0, 0, ?, datetime('now'))
           ON CONFLICT(轨道) DO UPDATE SET
             灯色=excluded.灯色, 已拦=0, 对齐=0,
             备注=excluded.备注, 更新时间=datetime('now')""",
        (PANEL_ONLY, 灯绿, note or "只亮灯旁路，非正式拦截"),
    )
    row = conn.execute("SELECT * FROM 风控灯 WHERE 轨道=?", (PANEL_ONLY,)).fetchone()
    return {k: row[k] for k in row.keys()}


def guard_kit(conn) -> dict:
    """规则层齐套判定：灯色 + 真拦集已拦口径，只亮灯不算齐套。"""
    lamp = guard_lamp(conn)
    blocked = lamp["已拦"]
    return {
        "chip": lamp["灯色"],
        "truth": "一致" if lamp["aligned"] else "读写分裂",
        "已拦": blocked,
        "齐套": blocked and lamp["aligned"],
        "aligned": lamp["aligned"],
    }


def scan_portfolio_risk(conn) -> list[dict]:
    alerts = []
    pos = conn.execute(
        "SELECT 品种_id, SUM(手数) lots FROM 仿真仓位 WHERE 状态='持仓' GROUP BY 品种_id"
    ).fetchall()
    max_lots = int(rule_svc.get_rule(conn, "max_lots", "50"))
    for p in pos:
        if p["lots"] >= max_lots * 0.9:
            item = raise_alert(
                conn,
                "预警",
                "仓位集中",
                f"品种#{p['品种_id']} 持仓 {p['lots']} 手接近上限",
            )
            alerts.append(item)
    float_pnl = conn.execute(
        "SELECT COALESCE(SUM(浮盈),0) s FROM 仿真仓位 WHERE 状态='持仓'"
    ).fetchone()["s"]
    if float_pnl < -20000:
        item = raise_alert(
            conn,
            "预警",
            "浮动亏损",
            f"组合浮亏 {float_pnl:.2f} 元，请减仓",
        )
        alerts.append(item)
    return alerts
