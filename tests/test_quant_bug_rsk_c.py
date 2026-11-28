# -*- coding: utf-8 -*-
"""骨签 quant-bug-05-风控灯分裂

争用失败测：改灯与下单并发互盖。
并发双请求顶超限：两单都得拦、拦截字段与灯同事务双写联查，禁止丢更。
"""
import asyncio
import threading

import pytest


@pytest.fixture()
def threaded_db(tmp_path, monkeypatch):
    db_file = tmp_path / "thread.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    from app.db import init_db
    from app.seed import seed_database

    init_db(str(db_file))
    seed_database(str(db_file))
    return str(db_file)


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


@pytest.mark.asyncio(loop_scope="function")
async def test_丙_并发双超限单_双写联查不丢更(client):  # noqa: RUF029
    await _login(client)
    sym = await client.get("/api/symbols")
    sid = (await sym.get_json())["items"][0]["id"]
    await client.put("/api/rules/max_lots", json={"value": "5", "note": "丙测收紧"})

    trades_before = len((await (await client.get("/api/sim/trades")).get_json())["items"])

    # 双请求并发顶超限
    async def fire(lots, direction):
        return await client.post(
            "/api/sim/order",
            json={"symbol_id": sid, "direction": direction, "offset": "开", "lots": lots},
        )

    r1, r2 = await asyncio.gather(fire(8, "多"), fire(9, "空"))
    assert r1.status_code == 400
    assert r2.status_code == 400
    j1, j2 = await r1.get_json(), await r2.get_json()
    assert j1["ok"] is False and j1.get("risk") is True
    assert j2["ok"] is False and j2.get("risk") is True

    # 双写联查：两条有效拦截字段都在，灯红且灯实一致，没有丢更
    blocks = await (await client.get("/api/risk/blocks")).get_json()
    formal = [b for b in blocks["items"] if b["状态"] == "有效" and b["来源"] == "order_guard"]
    assert len(formal) == 2
    assert blocks["lamp"]["灯色"] == "红"
    assert blocks["lamp"]["已拦"] is True
    assert blocks["lamp"]["aligned"] is True

    trades_after = len((await (await client.get("/api/sim/trades")).get_json())["items"])
    assert trades_after == trades_before


def test_丙_线程争用_改灯与下单互盖不串轨(threaded_db):
    import os

    from app.config import Config
    from app.db import get_db
    from services import rskamp
    from services import 仿真 as sim_svc
    from services import 规则 as rule_svc

    db_path = os.environ["DATABASE_PATH"]
    assert Config.database() == db_path
    assert threaded_db == db_path

    with get_db() as conn:
        rule_svc.upsert_rule(conn, "max_lots", "5", "丙线程收紧")
        sid = conn.execute("SELECT MIN(id) i FROM 品种").fetchone()["i"]

    errors: list[Exception] = []

    def formal_order():
        try:
            with get_db() as conn:
                out = sim_svc.simulate_order(conn, sid, "多", "开", 7)
                assert out["ok"] is False and out.get("risk") is True
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def panel_only_paint():
        try:
            rskamp.commit_action({"lane": "panel_only"})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def rule_update():
        try:
            with get_db() as conn:
                rule_svc.upsert_rule(conn, "slippage_ticks", "3", "丙线程争用")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=formal_order),
        threading.Thread(target=panel_only_paint),
        threading.Thread(target=rule_update),
        threading.Thread(target=panel_only_paint),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert errors == [], f"并发写发生锁冲突或异常: {errors!r}"

    with get_db() as conn:
        blocks = conn.execute(
            "SELECT COUNT(*) c FROM 风控拦截 WHERE 状态='有效' AND 来源='order_guard'"
        ).fetchone()["c"]
        assert blocks == 1
        lamp = conn.execute(
            "SELECT 灯色, 已拦, 对齐 FROM 风控灯 WHERE 轨道='formal'"
        ).fetchone()
        assert lamp is not None
        assert lamp["灯色"] == "红"
        assert lamp["已拦"] == 1
        assert lamp["对齐"] == 1
        # 只亮灯沉旁路，不与正式互借
        only = conn.execute(
            "SELECT COUNT(*) c FROM 风控灯 WHERE 轨道='panel_only'"
        ).fetchone()["c"]
        assert only >= 1
        # 规则更新未被并发覆盖
        assert rule_svc.get_rule(conn, "slippage_ticks") == "3"
        assert rule_svc.get_rule(conn, "max_lots") == "5"
        trades = conn.execute("SELECT COUNT(*) c FROM 仿真成交").fetchone()["c"]
        assert trades == 0
