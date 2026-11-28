# -*- coding: utf-8 -*-
"""quant-bug-14 读轨红测甲：草稿不得当生效读。

规则工作台（PUT /api/rules/<key>）的改动只能落草稿轨；现行风控/下单只读生效键集合。
未发布前，下单口径必须仍走旧生效键；发布切流后才允许按新键拦截。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def test_draft_rule_not_effective_until_publish(client):
    await _login(client)

    # 生效基线：种子 max_lots=50
    rules = await client.get("/api/rules")
    body = await rules.get_json()
    effective = {r["键"]: r["值"] for r in body["items"]}
    assert effective["max_lots"] == "50"

    # 工作台改规：只许写草稿轨
    put = await client.put("/api/rules/max_lots", json={"value": "3", "note": "收紧到3手"})
    assert put.status_code == 200

    # 规页列表的生效值仍是旧键，草稿值单列、不得顶替生效值
    rules2 = await client.get("/api/rules")
    items = {r["键"]: r for r in (await rules2.get_json())["items"]}
    assert items["max_lots"]["值"] == "50", "草稿被当成生效值回刷"
    assert items["max_lots"].get("草稿值") == "3"
    assert items["max_lots"].get("待生效") is True

    # 读轨状态：存在待生效草稿，尚未对齐
    status = await client.get("/api/rules/track-status")
    assert status.status_code == 200
    st = await status.get_json()
    assert st["读轨"] == "生效"
    assert st["aligned"] is False
    assert "max_lots" in st["pending_keys"]

    # 下单口径仍走旧生效键(50)：先开 1 手，再开 10 手。
    # 若草稿3手被当生效，1+10>3 必被拦截；生效50 应放行。
    o1 = await client.post(
        "/api/sim/order",
        json={"symbol_id": 1, "direction": "多", "offset": "开", "lots": 1},
    )
    assert (await o1.get_json()).get("ok") is True
    o2 = await client.post(
        "/api/sim/order",
        json={"symbol_id": 1, "direction": "多", "offset": "开", "lots": 10},
    )
    j2 = await o2.get_json()
    assert j2.get("ok") is True, f"草稿键提前生效，下单被误拦: {j2}"

    # 发布切流：草稿提升为生效（双写两轨，草稿沉只读键集）
    pub = await client.post("/api/rules/publish", json={})
    assert pub.status_code == 200
    pubj = await pub.get_json()
    assert pubj["effective"]["max_lots"] == "3"

    # 发布后生效值更新、读轨对齐
    rules3 = await client.get("/api/rules")
    items3 = {r["键"]: r for r in (await rules3.get_json())["items"]}
    assert items3["max_lots"]["值"] == "3"
    assert items3["max_lots"].get("待生效") is False
    st3 = await (await client.get("/api/rules/track-status")).get_json()
    assert st3["aligned"] is True

    # 此刻再开 10 手：生效上限3手，open_lots=11，必被风控拦截
    o3 = await client.post(
        "/api/sim/order",
        json={"symbol_id": 1, "direction": "多", "offset": "开", "lots": 10},
    )
    j3 = await o3.get_json()
    assert j3.get("ok") is False and j3.get("risk") is True, "发布后新生效键未参与拦截"
