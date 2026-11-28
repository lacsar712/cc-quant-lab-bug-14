# -*- coding: utf-8 -*-
"""quant-bug-14 读轨红测丙：改规与下单并发，读轨必须稳定在生效轨。

争用场景：多线程一边改规（草稿轨）、一边下单走风控（生效轨）。
任何一次风控/下单读取都不得读到未发布的草稿键，也不得因读轨分叉抛错。
工作台与风控同源——同一只读生效键集合。
"""
import threading

from app.db import connect, init_db
from app.seed import seed_database
from services import 规则 as rule_svc
from services import 风控 as risk_svc


def test_concurrent_rule_edit_and_order_read_effective_track(monkeypatch, tmp_path):
    db_path = str(tmp_path / "contention.db")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    init_db(db_path)
    seed_database(db_path)

    # 生效基线
    with connect(db_path) as conn:
        assert rule_svc.get_effective_rule(conn, "max_lots") == "50"

    errors: list[Exception] = []
    reads: list[str] = []
    blocked: list[bool] = []
    lock = threading.Lock()
    THREADS = 8
    ROUNDS = 60

    def writer():
        # 持续把上限"草稿改"成 1，但从未发布
        for _ in range(ROUNDS):
            try:
                conn = connect(db_path)
                try:
                    rule_svc.upsert_rule(conn, "max_lots", "1", "并发草稿收紧")
                    conn.commit()
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

    def order_reader():
        for _ in range(ROUNDS):
            try:
                conn = connect(db_path)
                try:
                    # 风控下单口径：open_lots=0，请求10手。生效上限50应始终放行。
                    guard = risk_svc.check_order_guard(conn, 1, "开", 10, 0)
                    eff = rule_svc.get_effective_rule(conn, "max_lots")
                    with lock:
                        reads.append(eff)
                        blocked.append(not guard.get("ok"))
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

    threads = []
    for i in range(THREADS):
        target = writer if i % 2 == 0 else order_reader
        threads.append(threading.Thread(target=target))
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"并发读轨出现异常（读分叉/合成查询问题）: {errors[:3]}"
    assert reads, "未采集到任何生效读轨结果"
    assert not any(blocked), "下单读到未发布草稿键，被误拦截"
    assert set(reads) == {"50"}, f"生效读轨被草稿污染: {set(reads)}"
