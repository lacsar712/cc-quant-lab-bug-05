# -*- coding: utf-8 -*-
"""骨签 quant-bug-05-风控灯分裂

失败测甲：风控灯绿但拦截字段未写，超限单仍进簿。
超限下单必须在同一事务内同时落【真拦集拦截字段】与【风控灯】，缺一即假绿。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def test_甲_超限下单_拦截字段与灯同事务_不得假绿(client):
    await _login(client)
    sym = await client.get("/api/symbols")
    sid = (await sym.get_json())["items"][0]["id"]

    # 收紧规则上限，制造必拦口径
    put = await client.put("/api/rules/max_lots", json={"value": "5", "note": "甲测收紧"})
    assert put.status_code == 200

    # 基线：无拦截、灯绿且灯实一致
    base = await client.get("/api/risk/blocks")
    assert base.status_code == 200
    base_json = await base.get_json()
    assert base_json["items"] == []
    assert base_json["lamp"]["已拦"] is False
    assert base_json["lamp"]["灯色"] == "绿"
    assert base_json["lamp"]["aligned"] is True

    trades_before = len((await (await client.get("/api/sim/trades")).get_json())["items"])

    # 超限单：6 > 5，必须被拦
    order = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 6},
    )
    assert order.status_code == 400
    oj = await order.get_json()
    assert oj["ok"] is False
    assert oj.get("risk") is True

    # 真拦集必须落下有效拦截字段（不能只亮灯）
    blocks = await (await client.get("/api/risk/blocks")).get_json()
    formal = [b for b in blocks["items"] if b["状态"] == "有效"]
    assert len(formal) == 1
    row = formal[0]
    assert row["键"] == "max_lots"
    assert row["来源"] == "order_guard"
    assert row["品种_id"] == sid

    # 灯必须随拦截同事务翻红，且灯实一致
    lamp = blocks["lamp"]
    assert lamp["灯色"] == "红"
    assert lamp["已拦"] is True
    assert lamp["aligned"] is True

    # 看板页灯与真拦集同源，禁止面板包 mismatch
    board = await (await client.get("/api/rskamp/看板")).get_json()
    assert board["panel_chip"] == "红"
    assert board["aligned"] is True
    assert board["panel_pack_mismatch"] is False
    assert len(board["真拦集"]) == 1

    # 拦截详情（告警）同事务可见
    alerts = (await (await client.get("/api/risk/alerts")).get_json())["items"]
    assert any(a["级别"] == "拦截" and a["类别"] == "下单超额" for a in alerts)

    # 被拒单不得进簿
    trades_after = len((await (await client.get("/api/sim/trades")).get_json())["items"])
    assert trades_after == trades_before
    positions = (await (await client.get("/api/sim/positions")).get_json())["items"]
    assert all(not (p["品种_id"] == sid and p["手数"] >= 6) for p in positions)

    # 第二发超限单仍拦，拦截字段累计，灯保持红
    again = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "空", "offset": "开", "lots": 100},
    )
    assert again.status_code == 400
    blocks2 = await (await client.get("/api/risk/blocks")).get_json()
    assert len([b for b in blocks2["items"] if b["状态"] == "有效"]) == 2
    assert blocks2["lamp"]["灯色"] == "红"
    assert blocks2["lamp"]["aligned"] is True
