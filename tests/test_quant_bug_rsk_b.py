# -*- coding: utf-8 -*-
"""骨签 quant-bug-05-风控灯分裂

失败测乙：规则层把【只亮灯】误标成【已拦绿】。
只写面板灯的旁路操作不得污染真拦集，灯实两轨必须分查、禁止互借。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def test_乙_只亮灯不得被规则误标已拦_两轨分查(client):
    await _login(client)
    sym = await client.get("/api/symbols")
    sid = (await sym.get_json())["items"][0]["id"]
    await client.put("/api/rules/max_lots", json={"value": "5", "note": "乙测收紧"})

    # 前置：无拦截，绿且一致
    before = await (await client.get("/api/risk/blocks")).get_json()
    assert before["lamp"]["灯色"] == "绿"
    assert before["lamp"]["aligned"] is True

    # 只亮灯旁路：只刷面板，不走下单拦截
    paint = await client.post(
        "/api/rskamp/动作",
        json={"lane": "panel_only"},
    )
    assert paint.status_code == 200
    paint_json = await paint.get_json()

    # 只亮灯轨：面板包保持绿，但不得宣称已拦、不得齐套
    assert paint_json["lane"] == "panel_only"
    assert paint_json["只亮灯"] is True
    assert paint_json["已拦"] is False
    assert paint_json["齐套"] is False
    assert paint_json["aligned"] is False

    # 真拦集仍为空，正式灯仍绿；只亮灯沉旁路，禁止影子与正式互借
    blocks = await (await client.get("/api/risk/blocks")).get_json()
    assert blocks["items"] == []
    assert blocks["lamp"]["灯色"] == "绿"
    assert blocks["lamp"]["已拦"] is False
    assert blocks["lamp"]["aligned"] is True

    # 规则层齐套判定：只亮灯不算齐套
    kit = await (await client.get("/api/risk/guard-kit")).get_json()
    assert kit["chip"] == "绿"
    assert kit["已拦"] is False
    assert kit["齐套"] is False

    # 此后真实超限单仍被真拦集拦截，并同事务写拦截字段 + 翻红灯
    order = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 9},
    )
    assert order.status_code == 400
    blocks2 = await (await client.get("/api/risk/blocks")).get_json()
    formal = [b for b in blocks2["items"] if b["状态"] == "有效" and b["来源"] == "order_guard"]
    assert len(formal) == 1
    assert blocks2["lamp"]["灯色"] == "红"
    assert blocks2["lamp"]["已拦"] is True
    assert blocks2["lamp"]["aligned"] is True

    # 正式拦截后齐套判定才成立
    kit2 = await (await client.get("/api/risk/guard-kit")).get_json()
    assert kit2["已拦"] is True
    assert kit2["齐套"] is True

    # 再发只亮灯不得清掉真拦集、不得把红灯刷绿
    paint2 = await client.post("/api/rskamp/动作", json={"lane": "panel_only"})
    p2 = await paint2.get_json()
    assert p2["只亮灯"] is True
    blocks3 = await (await client.get("/api/risk/blocks")).get_json()
    assert len([b for b in blocks3["items"] if b["状态"] == "有效"]) == 1
    assert blocks3["lamp"]["灯色"] == "红"
    assert blocks3["lamp"]["aligned"] is True
