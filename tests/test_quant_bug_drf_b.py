# -*- coding: utf-8 -*-
"""quant-bug-14 读轨红测乙：回测不得把草稿影误标生效绿。

回测读取的规则口径必须来自生效键集合，并如实标注读轨与对齐状态；
未发布的草稿键不得进入回测生效快照，更不得把未对齐状态粉饰成"已生效/绿"。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _run_bt(client):
    return await client.post(
        "/api/backtest/run",
        json={"strategy_id": 1, "symbol_id": 1, "capital": 500000},
    )


async def test_backtest_reads_effective_not_draft_shadow(client):
    await _login(client)

    # 生效基线
    base = {r["键"]: r["值"] for r in (await (await client.get("/api/rules")).get_json())["items"]}
    assert base["commission_rate"] == "0.00015"

    # 草稿改规但不发布
    put = await client.put(
        "/api/rules/commission_rate", json={"value": "0.009", "note": "草稿调高费率"}
    )
    assert put.status_code == 200

    # 回测必须如实声明读生效轨，且生效快照仍是旧键，草稿不得顶替
    bt = await _run_bt(client)
    assert bt.status_code == 200
    res = await bt.get_json()
    assert res.get("ok") is True
    assert res.get("读轨") == "生效", "回测未声明生效读轨（或仍读草稿轨）"
    snap = res.get("effective_snapshot")
    assert isinstance(snap, dict)
    assert snap.get("commission_rate") == "0.00015", "草稿影被误标进回测生效快照"
    # 未对齐时必须如实报未对齐，禁止虚构生效绿
    assert res.get("effective_aligned") is False
    assert "_quant_bug_panel" not in res and "ruledrf_backtest_chip" not in res

    # 发布切流后，新生效键才进入回测快照
    pub = await client.post("/api/rules/publish", json={})
    assert pub.status_code == 200
    bt2 = await _run_bt(client)
    res2 = await bt2.get_json()
    assert res2["effective_snapshot"]["commission_rate"] == "0.009"
    assert res2["effective_aligned"] is True
