"""Kiểm thử Chuyển Tài Nguyên bằng Thương Đội Chợ (ADR-0063)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from linhvuong.accounts import RESUMABLE_TASKS
from linhvuong.gateway import NON_IDEMPOTENT_APIS
from linhvuong.market import CityMarketCache, fetch_market_trader_info
from linhvuong.profile import LogisticsProfile, Profile
from linhvuong.runtime import AccountSession, WorkspaceManager
from linhvuong.tasks.base import CaptchaRequired
from linhvuong.tasks.logistics import (
    LogisticsTask,
    ResourceTransferOrder,
    compute_effective_transfer_amounts,
    scale_amounts_to_capacity,
)
from linhvuong.web.app import create_app


class _FakeGateway:
    def __init__(self, *, buildings=None, resources=None, cities=None, calls_map=None):
        self.buildings = buildings or {}
        self.resources = resources or {}
        self.cities = cities or {}
        self.calls_map = calls_map or {}
        self.calls: list[tuple[str, int, dict]] = []
        self.switched_cities: list[int] = []

    def set_current_city(self, city_id: int):
        cid = int(city_id)
        self.switched_cities.append(cid)
        self.calls.append(("city_current", cid, {}))
        return {"ret": 0}

    def building_list(self, city_id: int):
        return self.buildings.get(int(city_id))

    def resource_info(self, city_id: int):
        return self.resources.get(int(city_id))

    def city_info(self, city_id: int):
        return self.cities.get(int(city_id))

    def call(self, endpoint: str, api_id: int, data=None, **kwargs):
        payload = dict(data or {})
        self.calls.append((endpoint, int(api_id), payload))
        handler = self.calls_map.get((endpoint, int(api_id)))
        if callable(handler):
            return handler(payload)
        return handler


def test_opt_52_is_non_idempotent():
    assert ("OPT.ashx", 52) in NON_IDEMPOTENT_APIS


def test_scale_amounts_to_capacity_exact_sum():
    amounts = {"wood": 100_000, "iron": 100_000, "stone": 100_000, "food": 0, "money": 0}
    assert scale_amounts_to_capacity(amounts, 500_000) == amounts
    assert scale_amounts_to_capacity(amounts, 0) == {k: 0 for k in amounts}

    scaled = scale_amounts_to_capacity(amounts, 10_000)
    assert sum(scaled.values()) == 10_000
    assert scaled["wood"] == 3334
    assert scaled["iron"] == 3333
    assert scaled["stone"] == 3333
    assert scaled["food"] == 0
    assert scaled["money"] == 0


def test_compute_effective_transfer_amounts_caps_and_independence():
    order = ResourceTransferOrder(
        from_city_id=101,
        dest_type="base",
        to_base_id=102,
        wood=50_000,
        iron=50_000,
        stone=50_000,
        food=50_000,
        money=10_000,
    )
    src = {
        "ret": 0,
        "max_storage": 100_000,
        "wood": 80_000,   # giữ 20% = 20k -> khả dụng 60k >= 50k -> gửi 50k
        "iron": 60_000,   # giữ 20k -> khả dụng 40k < 50k -> chờ đủ -> 0
        "stone": 80_000,  # đích còn trống 30k dưới trần 95% -> cắt vừa khít 30k
        "food": 80_000,   # đích đã ở 94.5k (còn trống 500 < 1000) -> 0
        "money": 15_000,  # Vàng không bị % giữ/trần kho -> gửi 10k
    }
    dst = {
        "ret": 0,
        "max_storage": 100_000,
        "wood": 10_000,
        "iron": 10_000,
        "stone": 65_000,
        "food": 94_500,
        "money": 0,
    }
    eff, reason = compute_effective_transfer_amounts(
        order,
        src,
        dest_res=dst,
        dest_is_camp=False,
        enforce_caps=True,
        keep_source_pct=20,
        max_dest_pct=95,
    )
    assert reason == "ok"
    assert eff == {"wood": 50_000, "iron": 0, "stone": 30_000, "food": 0, "money": 10_000}

    # Khi enforce_caps=False ("Chuyển ngay"), bỏ qua giữ nguồn % và trần đích %
    eff_now, reason_now = compute_effective_transfer_amounts(
        order,
        src,
        dest_res=dst,
        dest_is_camp=False,
        enforce_caps=False,
    )
    assert reason_now == "ok"
    assert eff_now == {"wood": 50_000, "iron": 50_000, "stone": 50_000, "food": 50_000, "money": 10_000}


def test_compute_effective_blocks_gold_for_camp():
    order = ResourceTransferOrder(from_city_id=101, dest_type="coord", dest_x=10, dest_y=20, money=5000)
    src = {"ret": 0, "max_storage": 100_000, "wood": 10_000, "iron": 0, "stone": 0, "food": 0, "money": 50_000}
    eff, reason = compute_effective_transfer_amounts(order, src, dest_is_camp=True)
    assert sum(eff.values()) == 0
    assert reason == "camp_gold_blocked"


def test_fetch_market_trader_info_uses_ttid_and_double_buff():
    gw = _FakeGateway(
        buildings={
            101: {"ret": 0, "items": [{"m_lpos": 14, "m_lgid": 11, "m_llevel": 5}]},
            102: {"ret": 0, "items": [{"m_lpos": 3, "m_lgid": 64, "m_llevel": 10}]},
            103: {"ret": 0, "items": [{"m_lpos": 1, "m_lgid": 4, "m_llevel": 5}]},
        },
        calls_map={
            ("Build.ashx", 2): lambda p: {
                "ret": 0,
                "trader": 3,
                "plus_left2": 1200 if p.get("ttid") == "102" else 0,
            }
        },
    )
    cache = CityMarketCache()
    assert cache.get_market_building(gw, 101) == (14, 11, 5)
    assert cache.get_market_building(gw, 103) is None
    assert cache.get_market_building(gw, -5) is None

    info_normal = fetch_market_trader_info(gw, 101, cache)
    assert info_normal is not None
    assert info_normal.per_trader_capacity == 10_000
    assert info_normal.total_capacity == 30_000
    assert info_normal.has_double_buff is False

    info_double = fetch_market_trader_info(gw, 102, cache)
    assert info_double is not None
    assert info_double.per_trader_capacity == 20_000
    assert info_double.total_capacity == 60_000
    assert info_double.has_double_buff is True

    # Đảm bảo chuyển ngữ cảnh thành trước Build.ashx?id=2 (tránh ret=8 trên S57), gửi ttid/optQueues=0 và không dư tid
    b_calls = [c for c in gw.calls if c[:2] == ("Build.ashx", 2)]
    assert b_calls[0][2]["ttid"] == "101"
    assert b_calls[0][2]["optQueues"] == "0"
    assert "tid" not in b_calls[0][2]
    assert gw.switched_cities[:2] == [101, 102]
    assert fetch_market_trader_info(gw, 103, cache) is None


def test_fetch_market_trader_info_captcha_raises():
    gw = _FakeGateway(
        buildings={101: {"ret": 0, "items": [{"m_lpos": 14, "m_lgid": 11, "m_llevel": 5}]}},
        calls_map={("Build.ashx", 2): {"ret": 110}},
    )
    with pytest.raises(CaptchaRequired):
        fetch_market_trader_info(gw, 101, CityMarketCache())


def test_resolve_and_transfer_resources_coord_and_trader_scaling():
    gw = _FakeGateway(
        buildings={101: {"ret": 0, "items": [{"m_lpos": 7, "m_lgid": 11, "m_llevel": 5}]}},
        resources={
            101: {
                "ret": 0,
                "m_lwood_balance": 100_000,
                "m_liron_balance": 100_000,
                "m_lstone_balance": 0,
                "m_lfood_balance": 0,
                "m_lmax_storage": 200_000,
            }
        },
        cities={101: {"ret": 0, "m_lmoney_balance": 50_000}},
        calls_map={
            ("Build.ashx", 2): {"ret": 0, "trader": 2, "plus_left2": 0},  # 20k tổng tải
            ("OPT.ashx", 59): {
                "ret": 0,
                "dest": ["ThanhBan", 999, 0, 0, 0, 0, "ChuBan", 420],
            },
            ("OPT.ashx", 52): {"ret": 0},
        },
    )
    logs: list[str] = []
    task = LogisticsTask(gw, notify=logs.append)
    order = ResourceTransferOrder(
        from_city_id=101,
        dest_type="coord",
        dest_x=123,
        dest_y=456,
        wood=30_000,
        iron=10_000,
    )
    res = task.transfer_resources(order, enforce_caps=False)
    assert res.ok is True
    assert res.status == "sent"
    assert res.sent_amounts == {"wood": 15_000, "iron": 5_000, "stone": 0, "food": 0, "money": 0}
    assert order.to_base_id == 999

    sent_payload = [c[2] for c in gw.calls if c[:2] == ("OPT.ashx", 52)][0]
    assert sent_payload["dest"] == "999"
    assert sent_payload["tid"] == "101"
    assert sent_payload["gid"] == "0"
    assert sent_payload["gamount"] == "0"
    assert sent_payload["times"] == "1"
    assert sent_payload["Wood"] == "15000"
    assert sent_payload["Iron"] == "5000"
    assert sent_payload["Money"] == "0"

    # Kiểm chứng OPT.ashx?id=59 probe không gửi Vàng (res_5 == "0")
    p59 = [c[2] for c in gw.calls if c[:2] == ("OPT.ashx", 59)][0]
    assert p59["res_5"] == "0"

    # Kiểm chứng set_current_city(101) được gọi trước từng lệnh Build.ashx?id=2, OPT.ashx?id=59, OPT.ashx?id=52
    seq = [c[:2] for c in gw.calls]
    for target in (("Build.ashx", 2), ("OPT.ashx", 59), ("OPT.ashx", 52)):
        idx = seq.index(target)
        assert idx > 0 and seq[idx - 1] == ("city_current", 101)


def test_fetch_market_trader_info_missing_trader_and_ret73_not_captcha():
    # Thiếu khóa "trader" khi ret=0 -> fail-safe RuntimeError (ADR-0054)
    gw_missing = _FakeGateway(
        buildings={101: {"ret": 0, "items": [{"m_lpos": 14, "m_lgid": 11, "m_llevel": 5}]}},
        calls_map={("Build.ashx", 2): {"ret": 0}},
    )
    with pytest.raises(RuntimeError):
        fetch_market_trader_info(gw_missing, 101, CityMarketCache())

    # ret=73 trên endpoint Chợ không phải Captcha (chỉ 110 là Captcha)
    gw_73 = _FakeGateway(
        buildings={101: {"ret": 0, "items": [{"m_lpos": 14, "m_lgid": 11, "m_llevel": 5}]}},
        resources={
            101: {
                "ret": 0,
                "m_lwood_balance": 100_000,
                "m_liron_balance": 0,
                "m_lstone_balance": 0,
                "m_lfood_balance": 0,
                "m_lmax_storage": 200_000,
            }
        },
        cities={101: {"ret": 0, "m_lmoney_balance": 0}},
        calls_map={
            ("Build.ashx", 2): {"ret": 0, "trader": 2, "plus_left2": 0},
            ("OPT.ashx", 52): {"ret": 73},
        },
    )
    task = LogisticsTask(gw_73, notify=lambda _m: None)
    order = ResourceTransferOrder(from_city_id=101, dest_type="base", to_base_id=102, wood=5_000)
    res = task.transfer_resources(order)
    assert res.ok is False
    assert res.ret == 73
    assert res.status == "error"


def test_resolved_coord_camp_blocks_gold_in_order_and_profile():
    order = ResourceTransferOrder(
        from_city_id=101, dest_type="coord", to_base_id=-99, dest_x=10, dest_y=20, wood=1000, money=5000
    )
    assert order.money == 0

    prof = Profile.from_dict({
        "version": 2,
        "logistics": {
            "resource_transfer_orders": [
                {"from_city_id": 101, "dest_type": "coord", "to_base_id": -99, "dest_x": 10, "dest_y": 20, "money": 5000},
                {"from_city_id": 101, "dest_type": "coord", "to_base_id": 101, "dest_x": 10, "dest_y": 20, "wood": 5000},
            ]
        },
    })
    assert prof.logistics.resource_transfer_orders == []


def test_transfer_resources_ret_232_invalidates_market_cache():
    gw = _FakeGateway(
        buildings={101: {"ret": 0, "items": [{"m_lpos": 7, "m_lgid": 11, "m_llevel": 5}]}},
        resources={
            101: {
                "ret": 0,
                "m_lwood_balance": 100_000,
                "m_liron_balance": 0,
                "m_lstone_balance": 0,
                "m_lfood_balance": 0,
                "m_lmax_storage": 200_000,
            }
        },
        cities={101: {"ret": 0, "m_lmoney_balance": 0}},
        calls_map={
            ("Build.ashx", 2): {"ret": 0, "trader": 5, "plus_left2": 0},
            ("OPT.ashx", 52): {"ret": 232},
        },
    )
    cache = CityMarketCache()
    task = LogisticsTask(gw, notify=lambda _m: None, market_cache=cache)
    order = ResourceTransferOrder(from_city_id=101, dest_type="base", to_base_id=102, wood=5_000)
    res = task.transfer_resources(order)
    assert res.ok is False
    assert res.status == "skipped_invalid"
    assert res.ret == 232
    assert cache.has_market(gw, 101) is False


def test_profile_normalization_and_base_sync():
    prof = Profile.from_dict({
        "version": 2,
        "logistics": {
            "resource_transfer_interval": 1,  # clamp -> 3
            "resource_transfer_keep_source_pct": 120,  # clamp -> 99
            "resource_transfer_max_dest_pct": 0,  # clamp -> 1
            "resource_transfer_orders": [
                {"from_city_id": 101, "dest_type": "base", "to_base_id": -5, "wood": 1000, "money": 9999},
                {"from_city_id": 101, "dest_type": "base", "to_base_id": 102, "wood": 5000},
                {"from_city_id": 101, "dest_type": "coord", "dest_x": 10, "dest_y": 20, "food": 2000},
                {"from_city_id": 101, "dest_type": "base", "to_base_id": -5, "money": 500},  # bị loại vì sau chặn vàng tổng=0
                {"from_city_id": 101, "dest_type": "base", "to_base_id": 101, "wood": 1000},  # trùng nguồn -> loại
            ],
        },
    })
    lg = prof.logistics
    assert isinstance(lg, LogisticsProfile)
    assert lg.resource_transfer_interval == 3
    assert lg.resource_transfer_keep_source_pct == 99
    assert lg.resource_transfer_max_dest_pct == 1
    assert len(lg.resource_transfer_orders) == 3
    assert lg.resource_transfer_orders[0]["money"] == 0  # Doanh trại bị xóa Vàng

    # Sync bases: giữ lại 101 (city) và -5 (camp), xóa 102 -> chỉ còn lệnh tới -5 và coord
    sync_res = prof.sync_with_bases([
        SimpleNamespace(id=101, name="A", is_camp=False),
        SimpleNamespace(id=-5, name="Camp", is_camp=True),
    ])
    assert sync_res.changed is True
    assert "logistics.resource_transfer_orders" in sync_res.updated_refs
    assert len(prof.logistics.resource_transfer_orders) == 2
    assert prof.logistics.resource_transfer_orders[0]["to_base_id"] == -5
    assert prof.logistics.resource_transfer_orders[1]["dest_type"] == "coord"


def test_resumable_and_web_endpoints(tmp_path):
    assert "resource_transfer_loop" in RESUMABLE_TASKS

    sess = MagicMock(spec=AccountSession)
    sess.account_key = "tester @ S58"
    sess.get_status_snapshot.return_value = {"account_key": "tester @ S58", "tasks": {}}
    sess.resolve_market_destination.return_value = {
        "dest_id": 999,
        "dest_name": "BanBe",
        "owner_name": "Alice",
        "travel_seconds": 300,
        "is_camp": False,
    }
    wm = MagicMock(spec=WorkspaceManager)
    wm.get_session.return_value = sess
    wm.data_dir = tmp_path

    app = create_app(workspace=wm, allow_no_auth=True, auto_restore=False)
    client = TestClient(app)

    r_res = client.post(
        "/api/accounts/tester%20%40%20S58/aux/resolve-market-dest",
        json={"from_city_id": 101, "dest_x": 10, "dest_y": 20},
    )
    assert r_res.status_code == 200
    assert r_res.json()["dest_id"] == 999

    r_once = client.post(
        "/api/accounts/tester%20%40%20S58/aux/transfer-resources",
        json={"from_city_id": 101, "dest_type": "base", "to_base_id": 102, "wood": 5000},
    )
    assert r_once.status_code == 200
    sess.transfer_resources_once.assert_called_once()

    r_start = client.post("/api/accounts/tester%20%40%20S58/tasks/resource_transfer_loop/start")
    assert r_start.status_code == 200
    sess.start_resource_transfer_loop.assert_called_once()

    r_stop = client.post("/api/accounts/tester%20%40%20S58/tasks/resource_transfer_loop/stop")
    assert r_stop.status_code == 200
    sess.stop_resource_transfer_loop.assert_called_once()


def test_start_all_accounts_excludes_resource_transfer_loop():
    sess = MagicMock()
    sess.resume_tasks.return_value = []
    wm = object.__new__(WorkspaceManager)
    wm._lock = MagicMock()
    wm._lock.__enter__ = MagicMock(return_value=None)
    wm._lock.__exit__ = MagicMock(return_value=None)
    wm.sessions = {"a": sess}

    wm.start_all_accounts()
    called_tasks = sess.resume_tasks.call_args[0][0]
    assert "resource_transfer_loop" not in called_tasks
    assert "transfer_loop" not in called_tasks
    assert "resource_monitor" not in called_tasks
