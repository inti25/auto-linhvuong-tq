import pytest

from linhvuong.coords import mid_from_coords
from linhvuong.gateway import GatewayClient
from linhvuong.locks import TargetLocks
from linhvuong.scan import Scanner
from linhvuong.tasks.base import CaptchaRequired, TaskContext
from linhvuong.tasks.goi_man import VONG_LINH, GoiMan


class Resp:
    status_code = 200

    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p


class FakeServer:
    def __init__(self, map_views=None, handlers=None):
        self.map_views = map_views or {}
        self.handlers = handlers or {}
        self.calls = []
        self.cookies = {"uid": "95"}

    def _dispatch(self, key, params_or_data):
        d = dict(params_or_data or {})
        self.calls.append((key, d))
        if key == "Map.ashx?id=6":
            return Resp(self.map_views.get(int(d["mid"]), {"npc_tent": []}))
        default_payload = {"ret": 0, "list": []} if key == "Common.ashx?id=32" else {"ret": 0}
        handler = self.handlers.get(key, default_payload)
        if callable(handler):
            return Resp(handler())
        if isinstance(handler, list):
            return Resp(handler.pop(0))
        return Resp(handler)

    def get(self, url, params=None, headers=None, timeout=None):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0]
        p = dict(params or {})
        if path == "/api/map/query":
            return self._dispatch("Map.ashx?id=6", p)
        if path == "/api/city/pageofficial":
            mapped = {"type": str(p.get("heroType", "2"))}
            return self._dispatch("Common.ashx?id=32", mapped)
        if path == "/api/city/pagemytroopslist":
            mapped = {"cid": str(p.get("cityTentId", ""))}
            return self._dispatch("Common.ashx?id=76", mapped)
        if path == "/api/city/pagearmament":
            return self._dispatch("Common.ashx?id=27", p)
        if path == "/api/city/info":
            mapped = {"tid": str(p.get("cityId", ""))}
            return self._dispatch("City.ashx?id=6", mapped)
        if path == "/api/city/list":
            return self._dispatch("City.ashx?id=7", p)
        return self._dispatch(path, p)

    def post(self, url, data=None, headers=None, timeout=None):
        if "/GateWay/" in url:
            key = url.split("/GateWay/")[1]
        else:
            path = "/" + url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0]
            if path == "/api/city/current":
                key = "City.ashx?id=50"
            else:
                key = path
        return self._dispatch(key, data)


def ctx_for(server, locks=None):
    gw = GatewayClient(53, server, sleep=lambda s: None)
    locks = locks or TargetLocks()
    alerts = []
    scanner = Scanner(gw, locks, delay=0.0, sleep=lambda s: None)
    return TaskContext(gw, scanner, locks, notify=alerts.append), alerts


def man(x, y, tid, mtype):
    return [tid, mtype, mid_from_coords(x, y)]


def test_goi_man_vong_linh_uses_item_268():
    mid = mid_from_coords(2, 2)
    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update({mid: {"npc_tent": [man(2, 2, 888, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(2, 2), radius=5, mode="vong_linh", city_id=123)
    out = task.run_once()
    assert out == "called_and_attacked"

    # Kiểm tra các API đã được gọi
    api_names = [k for k, _ in server.calls if k != "Map.ashx?id=6"]
    assert "City.ashx?id=50" in api_names
    assert "OPT.ashx?id=69" in api_names
    assert "OPT.ashx?id=53" in api_names

    # Kiểm tra payload gọi Vong Linh (type 33, param1 268)
    call_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"][0]
    assert call_69["type"] == "33"
    assert call_69["param1"] == "268"


def test_goi_man_thuong_calculates_mid_and_uses_type_63():
    origin_mid = mid_from_coords(5, 5)
    dest_mid = mid_from_coords(5, 6)
    distant_mid = mid_from_coords(12, 12)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            distant_mid: {
                "npc_tent": [man(12, 12, 999, 10)],
            },
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: (
                server.map_views.update(
                    {
                        origin_mid: {
                            "infos": [
                                [origin_mid, 1, 0, 0, 0, 123],
                                [dest_mid, 1, 0, 0, 0, 0],
                            ],
                            "npc_tent": [man(5, 6, 999, 10)],
                        },
                        distant_mid: {"npc_tent": []},
                    }
                )
                or {"ret": 0}
            ),
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(5, 5), radius=5, mode="man", target_type=10, city_id=123)
    out = task.run_once()
    assert out == "called_and_attacked"

    # Kiểm tra payload kéo Man về ô đất trống gần thành (type=63, param1=target_id, param2=dest_mid)
    call_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"][0]
    assert call_69["type"] == "63"
    assert call_69["param1"] == "999"
    assert call_69["param2"] == str(dest_mid)


def test_goi_man_auto_recover_triggers_heal_and_refill():
    mid = mid_from_coords(1, 1)
    server = FakeServer(
        map_views={mid: {"npc_tent": [man(1, 1, 777, VONG_LINH)]}},
        handlers={
            "OPT.ashx?id=53": {"ret": 0},
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=6": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[15, 16],
        origin=(1, 1),
        radius=5,
        city_id=123,
        auto_recover=True,
        refill_amount=500,
        soldier_type=2,
    )
    out = task.run_once()
    assert out == "attacked"

    # Kiểm tra gọi trị thương (id=31) cho 2 tướng
    heal_calls = [d for k, d in server.calls if k == "OPT.ashx?id=31"]
    assert len(heal_calls) == 2
    assert {c["lGeneralID"] for c in heal_calls} == {"15", "16"}

    # Kiểm tra gọi bổ sung tân binh (id=6)
    refill_calls = [d for k, d in server.calls if k == "OPT.ashx?id=6"]
    assert len(refill_calls) == 2
    assert refill_calls[0]["lAmount"] == "500"
    assert refill_calls[0]["lSoldierType"] == "2"


def test_goi_man_stops_on_captcha_at_call():
    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 110},
        }
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(0, 0), radius=5, city_id=123)
    with pytest.raises(CaptchaRequired):
        task.run_once()


def test_goi_man_level_selection_uses_correct_target_type():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(3, 3)
    dest_mid = mid_from_coords(4, 3)
    distant_mid = mid_from_coords(10, 10)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            distant_mid: {
                "npc_tent": [man(10, 10, 777, 7)],
            },
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: (
                server.map_views.update(
                    {
                        origin_mid: {
                            "infos": [
                                [origin_mid, 1, 0, 0, 0, 123],
                                [dest_mid, 1, 0, 0, 0, 0],
                            ],
                            "npc_tent": [man(4, 3, 777, 7)],
                        },
                        distant_mid: {"npc_tent": []},
                    }
                )
                or {"ret": 0}
            ),
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    # Chọn Cấp 7 - Hung Nô
    task = GoiMan(ctx, generals=[10], origin=(3, 3), radius=5, target_type=7, city_id=123)
    out = task.run_once()
    assert out == "called_and_attacked"

    call_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"][0]
    assert call_69["type"] == "63"
    assert call_69["param1"] == "777"
    assert call_69["param2"] == str(dest_mid)


def test_goi_man_vong_linh_special_type_301():
    from linhvuong.tasks.goi_man import GoiMan

    mid = mid_from_coords(3, 3)
    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update({mid: {"npc_tent": [man(3, 3, 3010, 301)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    # Chọn Vong Linh (ID 301)
    task = GoiMan(ctx, generals=[10], origin=(3, 3), radius=5, target_type=301, city_id=123)
    out = task.run_once()
    assert out == "called_and_attacked"

    call_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"][0]
    assert call_69["type"] == "33"
    assert call_69["param1"] == "268"


def test_goi_man_multiple_target_types_round_robin():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(4, 4)
    dest_mid = mid_from_coords(5, 4)
    mid_7 = mid_from_coords(11, 11)
    mid_8 = mid_from_coords(18, 18)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            mid_7: {"npc_tent": [man(11, 11, 7001, 7)]},
            mid_8: {"npc_tent": [man(18, 18, 8001, 8)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": [
                {"ret": 0, "new_target_id": 7001, "new_target_mid": dest_mid, "new_target_type": 7},
                {"ret": 0, "new_target_id": 8001, "new_target_mid": dest_mid, "new_target_type": 8},
            ],
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(4, 4), radius=5, target_types=[7, 8], city_id=123)

    # Lượt 1: Kéo loại 7 (#7001)
    res1 = task.run_once()
    assert res1 == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert calls_69[0]["param1"] == "7001"
    assert calls_69[0]["param2"] == str(dest_mid)

    # Lượt 2: Xoay vòng kéo loại 8 (#8001)
    res2 = task.run_once()
    assert res2 == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert calls_69[1]["param1"] == "8001"
    assert calls_69[1]["param2"] == str(dest_mid)


def test_goi_man_multiple_target_types_fallback_on_failure():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(4, 4)
    dest_mid = mid_from_coords(5, 4)
    mid_7 = mid_from_coords(25, 25)
    mid_8 = mid_from_coords(18, 18)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            mid_7: {"npc_tent": [man(25, 25, 7001, 7)]},
            mid_8: {"npc_tent": [man(18, 18, 8002, 8)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": [
                {"ret": 201},  # Lượt đầu kéo loại 7 thất bại
                {"ret": 0, "new_target_id": 8002, "new_target_mid": dest_mid, "new_target_type": 8},  # Fallback sang loại 8 thành công
            ],
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(4, 4), radius=5, target_types=[7, 8], city_id=123)

    out = task.run_once()
    assert out == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 2
    assert calls_69[0]["param1"] == "7001"
    assert calls_69[1]["param1"] == "8002"


def test_goi_man_idle_check_returns_generals_busy():
    server = FakeServer(
        handlers={
            "Common.ashx?id=32": {
                "ret": 0,
                "list": [
                    [123, "City", 0, 0, [[50, "Gen 50", 1, 100, 100, 1]]],  # status=1 (bận)
                ],
            }
        }
    )
    ctx, alerts = ctx_for(server)
    task = GoiMan(ctx, generals=[50], origin=(2, 2), radius=5, city_id=123, check_idle=True)
    out = task.run_once()
    assert out == "generals_busy"
    assert any("đang bận" in a for a in alerts)
    # Không phát sinh request gọi Man hay đánh
    assert [k for k, _ in server.calls if k != "Common.ashx?id=32"] == []


def test_goi_man_attacks_multiple_batches_for_more_than_3_generals():
    mid = mid_from_coords(2, 2)
    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update({mid: {"npc_tent": [man(2, 2, 888, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    delays = []
    ctx, alerts = ctx_for(server)
    # Chọn 4 tướng: Đợt 1 (3 tướng: 10, 11, 12) -> Đợt 2 (1 tướng: 13)
    task = GoiMan(
        ctx,
        generals=[10, 11, 12, 13],
        origin=(2, 2),
        radius=5,
        mode="vong_linh",
        city_id=123,
        sleep_fn=delays.append,
    )
    out = task.run_once()
    assert out == "called_and_attacked"

    attack_calls = [d for k, d in server.calls if k == "OPT.ashx?id=53"]
    assert len(attack_calls) == 2
    assert attack_calls[0]["generals"] == "10,11,12"
    assert attack_calls[0]["target_id"] == "888"
    assert attack_calls[1]["generals"] == "13"
    assert attack_calls[1]["target_id"] == "888"
    assert delays == [0.5]
    assert any("Đợt 1/2" in a for a in alerts)
    assert any("Đợt 2/2" in a for a in alerts)


def test_goi_man_enters_active_battle_and_switches_formation_when_generals_in_battlefield():
    """Khi tướng Gọi Man đã ở trong chiến trường (status=16), GoiMan.run_once() tự động vào
    chiến trường điều khiển và đổi trận hình khắc chế thay vì bỏ qua với generals_busy.
    """
    server = FakeServer(
        handlers={
            "Common.ashx?id=32": {
                "ret": 0,
                "list": [
                    [123, "City", 2, 2, [[50, "Gen 50", "", 2, 0, 16]]],
                ],
            },
            "Common.ashx?id=40": {
                "ret": 0,
                "come": [],
                "goto": [],
                "battle": [[1002, 888, "亡灵部队", 2, 2, 8]],
            },
            "Common.ashx?id=4": {
                "ret": 0,
                "battle_id": 777001,
                "next_left": 8,
                "atside": 1,
                "city": [888, "亡灵部队", 2, 2],
                "myside": [[1, 123, "City", 2, 2, 100, "Player", "Gen 50", 0, 5000, 0, 0, 100, 50]],
                "enemy": [],
            },
            "OPT.ashx?id=24": [
                {
                    "ret": 0,
                    "site": "亡灵部队",
                    "mapid": 888,
                    "bout": 1,
                    "bout_left": 8,
                    "attack_total": 1,
                    "defend_total": 1,
                    "troops": [
                        [1, "Player", 100, "Gen 50", 50, "", 123, 0, 1, 100, 0, 0, 5000, 5000, 0, 0, 0, 0, "", 1],
                        [11, "", 0, "亡灵部队", 0, "", 0, 0, 4, 100, 0, 3000, 0, 3000, 0, 0, 0, 0, "", 16],
                    ],
                },
                {"ret": 13, "troops": []},
            ],
            "OPT.ashx?id=54": {"ret": 0},
            "OPT.ashx?id=57": {"ret": 0},
            "OPT.ashx?id=26": {"ret": 0, "last_tips_id": 0, "tips": []},
        }
    )
    server.cookies = {"uid": "100"}
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[50],
        origin=(2, 2),
        radius=5,
        city_id=123,
        check_idle=True,
        sleep_fn=lambda s: None,
    )

    out = task.run_once()
    assert out == "battle_tracked"
    opt57_calls = [d for k, d in server.calls if k == "OPT.ashx?id=57"]
    assert len(opt57_calls) == 1
    assert opt57_calls[0]["lGeneralID"] == "50"
    assert opt57_calls[0]["lBattleArray"] == "2"


def test_goi_man_target_army_provisioning_and_morale_waiting():
    from linhvuong.troops import TargetArmy

    mid = mid_from_coords(2, 2)
    # Giả lập:
    # 1. Common.ashx?id=32: Tướng rảnh rỗi (status=0), morale=80, upgrading_time=0
    # 2. Common.ashx?id=76: Tướng có 200 lính bộ
    # 3. Server handlers cho OPT.ashx:
    #    id=31: trị thương
    #    id=41: chiêu mộ tân binh
    #    id=6: biên chế lính
    #    id=47: nâng sĩ khí
    #    id=69: gọi quái
    #    id=53: xuất quân
    c32 = {
        "ret": 0,
        "list": [
            [123, "City", 0, 0, [[50, "Gen 50", "", 2, 0, 0, 4, 80, 240, 240, 0]]]
        ],
    }
    c76 = {
        "ret": 0,
        "list": [
            [123, "City", [[50, "Gen 50", 0, "", 0, 200, 0, 0, 0, 80, 0, 200]]]
        ],
    }
    server = FakeServer(
        map_views={mid: {"npc_tent": []}},
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "Common.ashx?id=32": c32,
            "Common.ashx?id=76": c76,
            "Common.ashx?id=27": {"ret": 0, "list": [[123, "City", 10000]]},
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=41": {"ret": 0},
            "OPT.ashx?id=6": {"ret": 0},
            "OPT.ashx?id=47": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update({mid: {"npc_tent": [man(2, 2, 999, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[50],
        origin=(2, 2),
        radius=5,
        city_id=123,
        target_army=TargetArmy(infantry=1000, cavalry=0, archers=0),
        auto_recruit=True,
        auto_morale=True,
        min_morale=95,
        sleep_fn=lambda s: None,
    )

    # Lần chạy 1: Morale hiện tại là 80 < 95 -> Bổ sung quân (+800), kích hoạt nâng sĩ khí (+10), trả về waiting_morale và CHƯA xuất quân
    out1 = task.run_once()
    assert out1 == "waiting_morale"

    # Kiểm tra đã trị thương (id=31)
    assert any(k == "OPT.ashx?id=31" for k, d in server.calls)
    # Kiểm tra đã biên chế +800 lính bộ (id=6)
    opt6_calls = [d for k, d in server.calls if k == "OPT.ashx?id=6"]
    assert len(opt6_calls) == 1
    assert opt6_calls[0]["lAmount"] == "800"
    assert opt6_calls[0]["lSoldierType"] == "1"

    # Kiểm tra đã kích hoạt nâng sĩ khí (id=47)
    opt47_calls = [d for k, d in server.calls if k == "OPT.ashx?id=47"]
    assert len(opt47_calls) == 1
    assert opt47_calls[0]["lAddPoint"] == "10"

    # Không được gọi quái (id=69) hay xuất quân (id=53) khi sĩ khí chưa hoàn tất
    assert not any(k == "OPT.ashx?id=69" for k, d in server.calls)
    assert not any(k == "OPT.ashx?id=53" for k, d in server.calls)

    # Giả lập lần chạy 2: Morale đã đạt 95 và upgrading_time = 0
    server.calls.clear()
    c32["list"][0][4][0][7] = 95
    c76["list"][0][2][0][5] = 1000  # Đã đủ 1000 lính bộ
    c76["list"][0][2][0][9] = 95    # Morale đạt 95

    out2 = task.run_once()
    assert out2 in ("attacked", "called_and_attacked")
    assert any(k == "OPT.ashx?id=69" for k, d in server.calls)
    assert any(k == "OPT.ashx?id=53" for k, d in server.calls)


def test_goi_man_concurrent_morale_training_all_generals():
    from linhvuong.troops import TargetArmy

    mid = mid_from_coords(2, 2)
    # Giả lập 3 tướng trong đội Gọi Man đều có sĩ khí thấp (80, 85, 75 < 95)
    c32 = {
        "ret": 0,
        "list": [
            [
                123,
                "City",
                0,
                0,
                [
                    [50, "Gen 50", "", 2, 0, 0, 4, 80, 240, 240, 0],
                    [51, "Gen 51", "", 2, 0, 0, 4, 85, 240, 240, 0],
                    [52, "Gen 52", "", 2, 0, 0, 4, 75, 240, 240, 0],
                ],
            ]
        ],
    }
    c76 = {
        "ret": 0,
        "list": [
            [
                123,
                "City",
                [
                    [50, "Gen 50", 0, "", 0, 1000, 0, 0, 0, 80, 0, 200],
                    [51, "Gen 51", 0, "", 0, 1000, 0, 0, 0, 85, 0, 200],
                    [52, "Gen 52", 0, "", 0, 1000, 0, 0, 0, 75, 0, 200],
                ],
            ]
        ],
    }
    server = FakeServer(
        map_views={mid: {"npc_tent": []}},
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "Common.ashx?id=32": c32,
            "Common.ashx?id=76": c76,
            "Common.ashx?id=27": {"ret": 0, "list": [[123, "City", 10000]]},
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=41": {"ret": 0},
            "OPT.ashx?id=6": {"ret": 0},
            "OPT.ashx?id=47": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update({mid: {"npc_tent": [man(2, 2, 999, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[50, 51, 52],
        origin=(2, 2),
        radius=5,
        city_id=123,
        target_army=TargetArmy(infantry=1000),
        auto_recruit=True,
        auto_morale=True,
        min_morale=95,
        sleep_fn=lambda s: None,
    )

    out = task.run_once()
    assert out == "waiting_morale"

    # Kiểm tra: CẢ 3 TƯỚNG đều được gửi lệnh nâng sĩ khí OPT 47 trong cùng chu kỳ!
    opt47_calls = [d for k, d in server.calls if k == "OPT.ashx?id=47"]
    assert len(opt47_calls) == 3
    called_gids = {int(d["lGeneralID"]) for d in opt47_calls}
    assert called_gids == {50, 51, 52}

    # Chưa được gọi quái (id=69) hay xuất quân (id=53) khi đang chờ sĩ khí
    assert not any(k == "OPT.ashx?id=69" for k, d in server.calls)
    assert not any(k == "OPT.ashx?id=53" for k, d in server.calls)


def test_goi_man_detects_and_logs_boss_man():
    """Kiểm tra Gọi Man nhận diện Boss Man (VD: 卑弥呼 tại vị trí 19 với flag=32)
    và log cảnh báo chính xác ra nhật ký:
    VD: 🐉 PHÁT HIỆN BOSS [卑弥呼] tại vị trí 19!"""
    server = FakeServer(
        handlers={
            "Common.ashx?id=32": {
                "ret": 0,
                "list": [
                    [123, "City", 2, 2, [[50, "Gen 50", "", 2, 0, 16]]],
                ],
            },
            "Common.ashx?id=40": {
                "ret": 0,
                "come": [],
                "goto": [],
                "battle": [[1002, 888, "倭国部队", 2, 2, 8]],
            },
            "Common.ashx?id=4": {
                "ret": 0,
                "battle_id": 777001,
                "next_left": 8,
                "atside": 1,
                "city": [888, "倭国部队", 2, 2],
                "myside": [[1, 123, "City", 2, 2, 100, "Player", "Gen 50", 0, 5000, 0, 0, 100, 50]],
                "enemy": [],
            },
            "OPT.ashx?id=24": [
                {
                    "ret": 0,
                    "site": "倭国部队",
                    "mapid": 888,
                    "bout": 1,
                    "bout_left": 8,
                    "attack_total": 1,
                    "defend_total": 1,
                    "troops": [
                        [1, "Player", 100, "Gen 50", 50, "", 123, 0, 1, 100, 0, 0, 5000, 5000, 0, 0, 0, 0, "", 1],
                        [19, "", 0, "卑弥呼", 0, "", 0, 0, 4, 100, 0, 3000, 0, 3000, 0, 0, 0, 0, "", 32],
                    ],
                },
                {"ret": 13, "troops": []},
            ],
            "OPT.ashx?id=54": {"ret": 0},
            "OPT.ashx?id=57": {"ret": 0},
            "OPT.ashx?id=26": {"ret": 0, "last_tips_id": 0, "tips": []},
        }
    )
    server.cookies = {"uid": "100"}
    ctx, _ = ctx_for(server)
    notifies = []
    ctx.notify = lambda m: notifies.append(m)

    task = GoiMan(
        ctx,
        generals=[50],
        origin=(2, 2),
        radius=5,
        city_id=123,
        check_idle=True,
        sleep_fn=lambda s: None,
    )

    out = task.run_once()
    assert out == "battle_tracked"

    boss_alerts = [m for m in notifies if "🐉 PHÁT HIỆN BOSS [卑弥呼] tại vị trí 19!" in m]
    assert len(boss_alerts) == 1, f"Gọi Man phải log cảnh báo boss đúng 1 lần: {notifies}"
    assert "🐉 PHÁT HIỆN BOSS [卑弥呼] tại vị trí 19!" in boss_alerts[0]


def test_goi_man_vong_linh_call_error_notifications():
    """Kiểm tra gọi Vong Linh (ID 301) thông báo chính xác mã lỗi 236, 90, 39."""
    # 1. Mã 236: Chưa mở sự kiện Vong Linh
    server236 = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": {"ret": 236},
        }
    )
    ctx236, alerts236 = ctx_for(server236)
    task236 = GoiMan(ctx236, generals=[10], origin=(2, 2), radius=5, mode="vong_linh", city_id=123)
    out236 = task236.run_once()
    assert out236 == "call_failed:236"
    assert any("chưa mở sự kiện Vong Linh" in a and "236" in a for a in alerts236)

    # 2. Mã 90: Hết đạo cụ
    server90 = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": {"ret": 90},
        }
    )
    ctx90, alerts90 = ctx_for(server90)
    task90 = GoiMan(ctx90, generals=[10], origin=(2, 2), radius=5, mode="vong_linh", city_id=123)
    out90 = task90.run_once()
    assert out90 == "call_failed:90"
    assert any("Hết Bùa Vong Linh" in a and "90" in a for a in alerts90)


def test_goi_man_vong_linh_retries_scanning_with_delay_after_call():
    """Khi OPT.ashx?id=69 thành công (ret=0), Vong Linh cần 1-2s mới xuất hiện trên map.
    GoiMan phải thử quét lại có trễ và mở rộng bán kính quét tìm Vong Linh.
    """
    sleeps = []

    def delayed_map_view():
        if len(sleeps) >= 1:
            return {"npc_tent": [man(2, 4, 888, VONG_LINH)]}
        return {"npc_tent": []}

    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        }
    )
    orig_get = server.get

    def custom_get(url, params=None, headers=None, timeout=None):
        if "/api/map/query" in url:
            return Resp(delayed_map_view())
        return orig_get(url, params, headers, timeout)

    server.get = custom_get

    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[10],
        origin=(2, 2),
        radius=5,
        mode="vong_linh",
        city_id=123,
        sleep_fn=sleeps.append,
    )
    out = task.run_once()
    assert out == "called_and_attacked"
    assert len(sleeps) >= 1  # Có gọi sleep giữa các lượt quét


def test_goi_man_locks_existing_target_before_attack():
    """Mục tiêu có sẵn quanh thành phải được khóa (TargetLocks) trước khi tấn công."""
    mid = mid_from_coords(2, 2)
    server = FakeServer(
        map_views={mid: {"npc_tent": [man(2, 2, 777, VONG_LINH)]}},
        handlers={"OPT.ashx?id=53": {"ret": 0}},
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(2, 2), radius=5, mode="vong_linh", city_id=123)
    out = task.run_once()
    assert out == "attacked"
    assert ctx.locks.is_locked(777)


def test_goi_man_runner_stops_on_call_failed_236_and_90():
    """GoiManAutoRunner phải dừng nhiệm vụ khi gặp mã lỗi 236 (chưa mở sự kiện) hoặc 90 (hết bùa)
    thay vì spam vòng lặp vô hạn lên server.
    """
    from linhvuong.dashboard import GoiManAutoRunner

    class MockTask:
        mode = "vong_linh"
        stop_event = None

        def __init__(self, ret_err):
            self.ret_err = ret_err
            self.calls = 0

        def run_once(self):
            self.calls += 1
            return self.ret_err

    # 1. Thử nghiệm mã lỗi 236
    task236 = MockTask("call_failed:236")
    logs236, statuses236 = [], []
    runner236 = GoiManAutoRunner(task236, interval=0.01, log_cb=logs236.append, status_cb=statuses236.append)
    runner236.run()
    assert task236.calls == 1
    assert any("236" in l for l in logs236)
    assert "Sự kiện chưa mở" in statuses236

    # 2. Thử nghiệm mã lỗi 90
    task90 = MockTask("call_failed:90")
    logs90, statuses90 = [], []
    runner90 = GoiManAutoRunner(task90, interval=0.01, log_cb=logs90.append, status_cb=statuses90.append)
    runner90.run()
    assert task90.calls == 1
    assert any("90" in l for l in logs90)
    assert "Hết đạo cụ" in statuses90


def test_goi_man_returns_no_target_when_no_pullable_man_exists():
    from linhvuong.tasks.goi_man import GoiMan

    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": {"ret": 0},
        },
    )
    ctx, alerts = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(5, 5), radius=5, target_type=10, city_id=123)
    out = task.run_once()
    assert out == "no_target"
    assert [d for k, d in server.calls if k == "OPT.ashx?id=69"] == []
    assert any("Không tìm thấy Man cấp 10" in a for a in alerts)


def test_goi_man_retries_another_empty_tile_when_ret_39():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(5, 5)
    dest_1 = mid_from_coords(5, 6)
    dest_2 = mid_from_coords(6, 5)
    dest_3 = mid_from_coords(5, 4)
    dest_4 = mid_from_coords(4, 5)
    distant_mid = mid_from_coords(12, 12)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_1, 1, 0, 0, 0, 0],
                    [dest_2, 1, 0, 0, 0, 0],
                    [dest_3, 1, 0, 0, 0, 0],
                    [dest_4, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            distant_mid: {"npc_tent": [man(12, 12, 999, 10)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": [
                {"ret": 39},
                {"ret": 39},
                {"ret": 39},
                {"ret": 0, "new_target_id": 999, "new_target_mid": dest_4, "new_target_type": 10},
            ],
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(5, 5), radius=5, target_type=10, city_id=123)
    out = task.run_once()
    assert out == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 4
    assert {c["param2"] for c in calls_69} == {str(dest_1), str(dest_2), str(dest_3), str(dest_4)}


def test_goi_man_releases_pull_lock_when_pull_fails():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(5, 5)
    dest_mid = mid_from_coords(5, 6)
    distant_mid = mid_from_coords(12, 12)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            distant_mid: {"npc_tent": [man(12, 12, 7001, 7)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": {"ret": 90},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(5, 5), radius=5, target_type=7, city_id=123)
    out = task.run_once()
    assert out == "call_failed:90"
    assert not ctx.locks.is_locked(7001)


def test_goi_man_round_robin_falls_back_when_target_not_found_after_call():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(4, 4)
    dest_mid = mid_from_coords(5, 4)
    mid_7 = mid_from_coords(25, 25)
    mid_8 = mid_from_coords(18, 18)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            mid_7: {"npc_tent": [man(25, 25, 7001, 7)]},
            mid_8: {"npc_tent": [man(18, 18, 8002, 8)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": [
                {"ret": 0},  # Loại 7 gọi xong nhưng không thấy Man trên bản đồ
                {"ret": 0, "new_target_id": 8002, "new_target_mid": dest_mid, "new_target_type": 8},
            ],
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(4, 4), radius=5, target_types=[7, 8], city_id=123, sleep_fn=lambda _: None)
    out = task.run_once()
    assert out == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert [c["param1"] for c in calls_69] == ["7001", "8002"]


def test_goi_man_fallback_empty_tiles_respect_map_bounds():
    from linhvuong.coords import MAP_MAX, MAP_MIN, coords_from_mid
    from linhvuong.tasks.goi_man import GoiMan

    server = FakeServer()
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(MAP_MAX, MAP_MAX), radius=5, city_id=123)
    mids = task._find_empty_mids_near_origin()
    assert mids
    for mid in mids:
        x, y = coords_from_mid(mid)
        assert MAP_MIN <= x <= MAP_MAX
        assert MAP_MIN <= y <= MAP_MAX


def test_goi_man_taken_invalidates_map_cache_and_locks_with_owner():
    from linhvuong.tasks.base import RET_TAKEN_BY_OTHER
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(4, 4)
    dest_mid = mid_from_coords(5, 4)
    distant_mid = mid_from_coords(11, 11)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [origin_mid, 1, 0, 0, 0, 123],
                    [dest_mid, 1, 0, 0, 0, 0],
                ],
                "npc_tent": [],
            },
            distant_mid: {"npc_tent": [man(11, 11, 8002, 8)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": {"ret": 0, "new_target_id": 8002, "new_target_mid": dest_mid, "new_target_type": 8},
            "OPT.ashx?id=53": {"ret": RET_TAKEN_BY_OTHER},
        },
    )
    ctx, _ = ctx_for(server)
    invalidate_calls = []
    ctx.gateway.invalidate_map_cache = lambda: invalidate_calls.append(True)

    task = GoiMan(ctx, generals=[10], origin=(4, 4), radius=5, target_type=8, city_id=123)
    out = task.run_once()
    assert out == "taken"
    assert len(invalidate_calls) == 1
    # Chủ sở hữu khóa phải là city_id=123 -> owner=999 bị coi là đang khóa bởi người khác
    assert ctx.locks.is_locked_by_other(8002, owner=999)
    assert not ctx.locks.is_locked_by_other(8002, owner=123)


def test_goi_man_refuses_attack_if_pulled_target_not_near_city():
    """Chỉ xuất quân sau khi đã xác nhận Man thực sự nằm sát thành (dist <= 6)."""
    origin_mid = mid_from_coords(20, 20)
    far_mid = mid_from_coords(34, 20)
    empty_mid = mid_from_coords(21, 20)
    server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            far_mid: {"npc_tent": [man(34, 20, 1107, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            # Server báo ret=0 nhưng trả tọa độ vẫn ở xa thành
            "OPT.ashx?id=69": {"ret": 0, "new_target_id": 1107, "new_target_mid": far_mid, "new_target_type": 1},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(20, 20), radius=5, mode="man", target_type=1, city_id=123)
    out = task.run_once()

    assert out == "target_not_found_after_call"
    assert not [k for k, _ in server.calls if k == "OPT.ashx?id=53"]
    assert not ctx.locks.is_locked(1107)


def test_goi_man_large_radius_pulls_distant_man_to_city_before_attack():
    """Khi đặt bán kính quét lớn (vd radius=100), phải dùng đạo cụ kéo Man ở xa về sát thành rồi mới xuất quân."""
    origin_mid = mid_from_coords(180, 67)
    far_mid = mid_from_coords(250, 67)  # 70 ô (10 * step=7)
    empty_mid = mid_from_coords(181, 67)

    def handle_call_69():
        server.map_views[far_mid] = {"npc_tent": []}
        server.map_views[origin_mid] = {"npc_tent": [man(181, 67, 2201, 1)]}
        return {"ret": 0}

    server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            far_mid: {"npc_tent": [man(250, 67, 2201, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": handle_call_69,
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[6330], origin=(180, 67), radius=100, mode="man", target_type=1, city_id=10254)
    out = task.run_once()

    assert out == "called_and_attacked"
    api_seq = [k for k, _ in server.calls if k in ("OPT.ashx?id=69", "OPT.ashx?id=53")]
    assert api_seq == ["OPT.ashx?id=69", "OPT.ashx?id=53"]
    call_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"][0]
    assert call_69["param1"] == "2201"
    assert call_69["param2"] == str(empty_mid)
    call_53 = [d for k, d in server.calls if k == "OPT.ashx?id=53"][0]
    assert call_53["lDestID"] == str(empty_mid)


def test_goi_man_existing_man_outside_near_city_radius_is_pulled_not_marched():
    """Man nằm trong viewport gốc nhưng ngoài ngưỡng sát thành (dist > 6) cũng phải kéo về sát thành trước khi đánh."""
    origin_mid = mid_from_coords(180, 67)
    empty_mid = mid_from_coords(181, 67)

    def handle_call_69():
        server.map_views[origin_mid] = {"npc_tent": [man(181, 67, 2202, 1)]}
        return {"ret": 0}

    server = FakeServer(
        map_views={
            origin_mid: {
                "npc_tent": [man(189, 67, 2202, 1)],  # Cách 9 ô (> 6 ô)
                "infos": [[empty_mid, 1, 0, 0, 0, 0]],
            },
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": handle_call_69,
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    ctx.scanner.workers = 1
    task = GoiMan(ctx, generals=[6330], origin=(180, 67), radius=5, mode="man", target_type=1, city_id=10254)
    out = task.run_once()

    assert out == "called_and_attacked"
    call_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"][0]
    assert call_69["param1"] == "2202"
    assert call_69["param2"] == str(empty_mid)
    call_53 = [d for k, d in server.calls if k == "OPT.ashx?id=53"][0]
    assert call_53["lDestID"] == str(empty_mid)


def test_find_empty_mids_near_supports_negative_coordinates():
    """Fallback ô trống khi map_view không trả infos phải hỗ trợ tọa độ âm hợp lệ (MAP_MIN..MAP_MAX)."""
    from linhvuong.coords import coords_from_mid

    server = FakeServer(map_views={mid_from_coords(-1, -1): {"npc_tent": []}})
    ctx, _ = ctx_for(server)
    mids = ctx.scanner.find_empty_mids_near(-1, -1, max_dist=5)

    assert mids
    coords = {coords_from_mid(m) for m in mids}
    assert (-2, -1) in coords
    assert (-1, -2) in coords


def test_goi_man_vong_linh_209_not_found_falls_back_to_next_type():
    """ADR-0024 §5: Khi Vong Linh (301) trả ret=209 nhưng không quét thấy quanh thành, phải fallback sang loại kế tiếp."""
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(20, 20)
    far_mid = mid_from_coords(34, 20)
    empty_mid = mid_from_coords(21, 20)
    server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            far_mid: {"npc_tent": [man(34, 20, 3301, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": [
                {"ret": 209},  # Vong Linh (301) báo 209 nhưng quanh thành không có mục tiêu
                {"ret": 0, "new_target_id": 3301, "new_target_mid": empty_mid, "new_target_type": 1},
            ],
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[10],
        origin=(20, 20),
        radius=5,
        target_types=[301, 1],
        city_id=123,
        sleep_fn=lambda _s: None,
    )
    out = task.run_once()

    assert out == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 2
    assert calls_69[0]["type"] == "33"
    assert calls_69[1]["type"] == "63"
    assert calls_69[1]["param1"] == "3301"


def test_find_empty_mids_near_s58_excludes_infos_and_npc_not_city_user_id():
    """Trên S58, city[3] là user_id (không phải mid); ô thành được đánh dấu qua infos (tile_type=71..74)."""
    from linhvuong.coords import coords_from_mid

    ox, oy = 50, 50
    origin_mid = mid_from_coords(ox, oy)
    occupied_mid_info = mid_from_coords(51, 50)
    occupied_mid_city = mid_from_coords(50, 51)
    occupied_mid_man = mid_from_coords(49, 50)
    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [
                    [occupied_mid_info, 3, 0, 0, 0, 0],
                    [occupied_mid_city, 71, 0, 0, occupied_mid_city, 1],
                    [mid_from_coords(50, 49), 1, 0, 0, 0, 0],
                ],
                "citys": [[1, "Other", 5, 95]],
                "npc_tent": [man(49, 50, 5001, 7)],
            }
        }
    )
    ctx, _ = ctx_for(server)
    mids = ctx.scanner.find_empty_mids_near(ox, oy, max_dist=5)

    assert mids
    assert occupied_mid_info not in mids
    assert occupied_mid_city not in mids
    assert occupied_mid_man not in mids
    assert origin_mid not in mids
    assert mid_from_coords(50, 49) in mids
    assert all(coords_from_mid(m) != (ox, oy) for m in mids)


def test_goi_man_marks_busy_target_on_209_and_tries_next_candidate():
    """Khi kéo một Man gặp ret=209 (đang đóng băng/giao chiến), phải đánh dấu khóa nó và thử Man khác."""
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(20, 20)
    empty_mid = mid_from_coords(21, 20)
    near_far_mid = mid_from_coords(34, 20)
    farther_mid = mid_from_coords(41, 20)
    server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            near_far_mid: {"npc_tent": [man(34, 20, 1184, 1)]},
            farther_mid: {"npc_tent": [man(41, 20, 1054, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": [
                {"ret": 209},
                {"ret": 0, "new_target_id": 1054, "new_target_mid": empty_mid, "new_target_type": 1},
            ],
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(ctx, generals=[10], origin=(20, 20), radius=5, target_type=1, city_id=123)
    out = task.run_once()

    assert out == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert [c["param1"] for c in calls_69] == ["1184", "1054"]
    assert ctx.locks.is_locked_by_other(1184, owner=123)


def test_goi_man_auto_swap_tactician_and_fallback_when_no_replacement():
    """Gọi Man tự động đổi Mưu sĩ dưới ngưỡng (kể cả khi target_army=None) và giữ nguyên nếu không có Văn quan thay thế."""
    mid = mid_from_coords(2, 2)

    # Case 1: Có Văn quan đạt ngưỡng -> tháo cũ, gán mới (cao -> thấp), sau đó gọi & đánh
    def _c32_ok(body):
        if body.get("type") == "1":
            return {
                "ret": 0,
                "list": [[123, "ThanhA", 2, 2, [
                    [301, "MSYeu", "", 1, 2, 0, 60, 100, 20, 100, 0, 0, 0, 0, 0],
                    [302, "VanThap", "", 1, 0, 0, 30, 100, 100, 100, 0, 0, 0, 0, 0],
                    [303, "VanCao", "", 1, 0, 0, 90, 100, 35, 100, 0, 0, 0, 0, 0],
                ]]],
            }
        return {"ret": 0, "list": [[123, "ThanhA", 2, 2, [[10, "TrieuVan", "", 2, 0, 0, 80, 100, 90, 100, 0, 0, 0, 0, 0]]]]}

    server1 = FakeServer(
        handlers={
            "Common.ashx?id=32": lambda: _c32_ok(server1.calls[-1][1]),
            "Common.ashx?id=76": {"ret": 0, "list": [[123, "ThanhA", [[10, "TrieuVan", 301, "MSYeu", 0, 0, 5000, 0, 0, 100, 0]]]]},
            "OPT.ashx?id=5": {"ret": 0},
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: server1.map_views.update({mid: {"npc_tent": [man(2, 2, 888, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        }
    )
    ctx1, alerts1 = ctx_for(server1)
    task1 = GoiMan(
        ctx1,
        generals=[10],
        origin=(2, 2),
        radius=5,
        mode="vong_linh",
        city_id=123,
        check_idle=False,
        auto_swap_tactician=True,
        min_tactician_stamina=30,
    )
    assert task1.run_once() == "called_and_attacked"
    tac_calls1 = [d for k, d in server1.calls if k == "OPT.ashx?id=5"]
    assert [(d["lType"], d["lGeneralID"], d["lFollowGeneralID"]) for d in tac_calls1] == [
        ("0", "301", "0"),
        ("3", "303", "10"),
    ]
    assert any("VanCao" in m for m in alerts1)

    # Case 2: Không có Văn quan nào >= 40% -> không gọi OPT.ashx?id=5, vẫn gọi & đánh bình thường
    def _c32_none(body):
        if body.get("type") == "1":
            return {
                "ret": 0,
                "list": [[123, "ThanhA", 2, 2, [
                    [301, "MSYeu", "", 1, 2, 0, 60, 100, 20, 100, 0, 0, 0, 0, 0],
                    [302, "VanYeu", "", 1, 0, 0, 90, 100, 35, 100, 0, 0, 0, 0, 0],
                ]]],
            }
        return {"ret": 0, "list": [[123, "ThanhA", 2, 2, [[10, "TrieuVan", "", 2, 0, 0, 80, 100, 90, 100, 0, 0, 0, 0, 0]]]]}

    server2 = FakeServer(
        handlers={
            "Common.ashx?id=32": lambda: _c32_none(server2.calls[-1][1]),
            "Common.ashx?id=76": {"ret": 0, "list": [[123, "ThanhA", [[10, "TrieuVan", 301, "MSYeu", 0, 0, 5000, 0, 0, 100, 0]]]]},
            "OPT.ashx?id=5": {"ret": 0},
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: server2.map_views.update({mid: {"npc_tent": [man(2, 2, 889, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        }
    )
    ctx2, alerts2 = ctx_for(server2)
    task2 = GoiMan(
        ctx2,
        generals=[10],
        origin=(2, 2),
        radius=5,
        mode="vong_linh",
        city_id=123,
        check_idle=False,
        auto_swap_tactician=True,
        min_tactician_stamina=40,
    )
    assert task2.run_once() == "called_and_attacked"
    assert [d for k, d in server2.calls if k == "OPT.ashx?id=5"] == []
    assert any("không có Văn quan đủ thể lực" in m for m in alerts2)


def test_goi_man_vong_linh_prioritizes_provisioning_and_morale_before_stamina_wait():
    from linhvuong.troops import TargetArmy

    mid = mid_from_coords(2, 2)
    c32 = {
        "ret": 0,
        "list": [[123, "City", 2, 2, [[50, "Gen 50", "", 2, 0, 0, 10, 80, 15, 100, 0]]]],
    }
    c76 = {
        "ret": 0,
        "list": [[123, "City", [[50, "Gen 50", 0, "", 0, 0, 15000, 0, 0, 80, 0, 500]]]],
    }
    server = FakeServer(
        map_views={mid: {"npc_tent": []}},
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "Common.ashx?id=32": c32,
            "Common.ashx?id=76": c76,
            "Common.ashx?id=27": {"ret": 0, "list": [[123, "City", 10000]]},
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=41": {"ret": 0},
            "OPT.ashx?id=6": {"ret": 0},
            "OPT.ashx?id=47": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update({mid: {"npc_tent": [man(2, 2, 999, VONG_LINH)]}}) or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, alerts = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[50],
        origin=(2, 2),
        radius=5,
        mode="vong_linh",
        city_id=123,
        target_army=TargetArmy(cavalry=20000),
        auto_recruit=True,
        auto_morale=True,
        min_morale=95,
        return_threshold=30,
        sleep_fn=lambda s: None,
    )

    # Lượt 1: Thể lực 15/100 < 30% -> vẫn trị thương, bù +5000 kỵ và nâng sĩ khí trước
    out1 = task.run_once()
    assert out1 == "waiting_morale"
    assert any(k == "OPT.ashx?id=31" for k, _ in server.calls)
    opt6_1 = [d for k, d in server.calls if k == "OPT.ashx?id=6"]
    assert len(opt6_1) == 1
    assert opt6_1[0]["lAmount"] == "5000"
    opt47_1 = [d for k, d in server.calls if k == "OPT.ashx?id=47"]
    assert len(opt47_1) == 1
    assert opt47_1[0]["lAddPoint"] == "10"
    assert not any(k in ("OPT.ashx?id=69", "OPT.ashx?id=53") for k, _ in server.calls)

    # Lượt 2: Quân đủ 20000, sĩ khí đủ 95, thể lực vẫn 20/100 < 30% -> chờ thể lực, chưa gọi Vong Linh hay xuất quân
    server.calls.clear()
    alerts.clear()
    c32["list"][0][4][0][7] = 95
    c32["list"][0][4][0][8] = 20
    c76["list"][0][2][0][6] = 20000
    c76["list"][0][2][0][9] = 95
    c76["list"][0][2][0][10] = 0

    out2 = task.run_once()
    assert out2 == "waiting_stamina"
    assert any("Thể lực" in a for a in alerts)
    assert not any(k in ("OPT.ashx?id=69", "OPT.ashx?id=53") for k, _ in server.calls)

    # Lượt 3: Thể lực hồi lên 35/100 >= 30% -> gọi Vong Linh & xuất kích
    server.calls.clear()
    c32["list"][0][4][0][8] = 35
    out3 = task.run_once()
    assert out3 == "called_and_attacked"
    assert any(k == "OPT.ashx?id=69" for k, _ in server.calls)
    assert any(k == "OPT.ashx?id=53" for k, _ in server.calls)


def test_goi_man_helper_caller_pulls_via_alt_gateway_and_main_attacks():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(180, 67)
    far_mid = mid_from_coords(194, 67)
    empty_mid = mid_from_coords(181, 67)

    main_server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            far_mid: {"npc_tent": [man(194, 67, 5501, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )

    def alt_handle_call_69():
        main_server.map_views[far_mid] = {"npc_tent": []}
        main_server.map_views[origin_mid] = {
            "npc_tent": [man(181, 67, 5501, 1)],
            "infos": [[empty_mid, 1, 0, 0, 0, 0]],
        }
        return {"ret": 0}

    alt_server = FakeServer(
        handlers={
            "OPT.ashx?id=69": alt_handle_call_69,
        }
    )
    alt_gw = GatewayClient(53, alt_server, sleep=lambda _s: None)
    ctx, alerts = ctx_for(main_server)

    task = GoiMan(
        ctx,
        generals=[6330],
        origin=(180, 67),
        radius=5,
        target_types=[1, 2],
        city_id=10254,
        caller_gateway=alt_gw,
        caller_username="helper01",
        sleep_fn=lambda _s: None,
    )
    out = task.run_once()
    assert out == "called_and_attacked"

    # Tài khoản chính chuyển thành qua City.ashx?id=50 & xuất quân, không gọi id=69
    assert any(k == "City.ashx?id=50" for k, _ in main_server.calls)
    assert not any(k == "OPT.ashx?id=69" for k, _ in main_server.calls)
    assert any(k == "OPT.ashx?id=53" and d["target_id"] == "5501" for k, d in main_server.calls)

    # Tài khoản gọi hộ chỉ gọi OPT.ashx?id=69 (type=63), không đổi thành sang thành tài khoản chính
    assert not any(k == "City.ashx?id=50" for k, _ in alt_server.calls)
    alt_69 = [d for k, d in alt_server.calls if k == "OPT.ashx?id=69"]
    assert len(alt_69) == 1
    assert alt_69[0]["type"] == "63"
    assert alt_69[0]["param1"] == "5501"
    assert alt_69[0]["param2"] == str(empty_mid)
    assert any("[helper01]" in m for m in alerts)


def test_goi_man_helper_caller_blocks_vong_linh_301():
    from linhvuong.tasks.goi_man import GoiMan

    main_server = FakeServer()
    alt_gw = GatewayClient(53, FakeServer(), sleep=lambda _s: None)
    ctx, _ = ctx_for(main_server)

    with pytest.raises(ValueError, match="Vong Linh"):
        GoiMan(ctx, generals=[10], origin=(10, 10), target_types=[301], city_id=101, caller_gateway=alt_gw)

    with pytest.raises(ValueError, match="Vong Linh"):
        GoiMan(ctx, generals=[10], origin=(10, 10), target_types=[1, 301], city_id=101, caller_gateway=alt_gw)


def test_goi_man_helper_caller_errors_stop_without_fallback_and_near_man_skips_alt():
    from linhvuong.helper_caller import HelperCallerLoginError
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(20, 20)
    far_mid = mid_from_coords(34, 20)
    empty_mid = mid_from_coords(21, 20)

    # 1. Đã có Man sát thành -> tài khoản chính tự đánh không đụng tới tài khoản gọi hộ
    near_server = FakeServer(
        map_views={origin_mid: {"npc_tent": [man(21, 20, 4444, 1)], "infos": [[empty_mid, 1, 0, 0, 0, 0]]}},
        handlers={"OPT.ashx?id=53": {"ret": 0}},
    )
    alt_server = FakeServer()
    alt_gw = GatewayClient(53, alt_server, sleep=lambda _s: None)
    ctx_near, _ = ctx_for(near_server)
    assert GoiMan(ctx_near, generals=[10], origin=(20, 20), radius=5, target_types=[1], city_id=123, caller_gateway=alt_gw).run_once() == "attacked"
    assert alt_server.calls == []

    # 2. Hết đạo cụ (ret=90) -> trả call_failed:90, nhả khóa, không fallback sang main
    main_server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            far_mid: {"npc_tent": [man(34, 20, 5555, 1)]},
        },
        handlers={"City.ashx?id=50": {"ret": 0}},
    )
    alt_90 = FakeServer(handlers={"OPT.ashx?id=69": {"ret": 90}})
    ctx, alerts = ctx_for(main_server)
    caller_alerts = []
    t90 = GoiMan(
        ctx,
        generals=[10],
        origin=(20, 20),
        radius=5,
        target_types=[1, 2],
        city_id=123,
        caller_gateway=GatewayClient(53, alt_90, sleep=lambda _s: None),
        caller_username="helper01",
        on_caller_alert=lambda kind, msg: caller_alerts.append((kind, msg)),
    )
    assert t90.run_once() == "call_failed:90"
    assert not ctx.locks.is_locked(5555)
    assert not any(k == "OPT.ashx?id=69" for k, _ in main_server.calls)
    assert any("helper01" in m and "90" in m for m in alerts)
    assert caller_alerts and caller_alerts[0][0] == "out_of_items"

    # 3. Captcha ở tài khoản gọi hộ -> caller_captcha (không raise CaptchaRequired khóa tài khoản chính)
    alt_cap = FakeServer(handlers={"OPT.ashx?id=69": {"ret": 110}})
    caller_alerts.clear()
    t_cap = GoiMan(
        ctx,
        generals=[10],
        origin=(20, 20),
        radius=5,
        target_types=[1],
        city_id=123,
        caller_gateway=GatewayClient(53, alt_cap, sleep=lambda _s: None),
        caller_username="helper01",
        on_caller_alert=lambda kind, msg: caller_alerts.append((kind, msg)),
    )
    assert t_cap.run_once() == "caller_captcha"
    assert not ctx.locks.is_locked(5555)
    assert caller_alerts and caller_alerts[0][0] == "captcha"

    # 4. Lỗi đăng nhập tài khoản gọi hộ -> caller_login_failed & nhả khóa
    class BadProvider:
        username = "helper01"

        def acquire_gateway(self):
            raise HelperCallerLoginError("Sai mật khẩu")

    caller_alerts.clear()
    t_bad = GoiMan(
        ctx,
        generals=[10],
        origin=(20, 20),
        radius=5,
        target_types=[1],
        city_id=123,
        caller_provider=BadProvider(),
        caller_username="helper01",
        on_caller_alert=lambda kind, msg: caller_alerts.append((kind, msg)),
    )
    assert t_bad.run_once() == "caller_login_failed"
    assert not ctx.locks.is_locked(5555)
    assert caller_alerts and caller_alerts[0][0] == "login_failed"


def test_helper_caller_session_lifecycle_and_runner_stop():
    from linhvuong.dashboard.runners import GoiManAutoRunner
    from linhvuong.engine import AutomationEngine
    from linhvuong.helper_caller import HelperCallerSession

    reused_gw = GatewayClient(53, FakeServer(), sleep=lambda _s: None)
    login_calls = []
    p_reuse = HelperCallerSession(
        server_id=53,
        username="helper01",
        password="",
        session_lookup=lambda sid, usr: reused_gw if sid == 53 and usr == "helper01" else None,
        login_fn=lambda *a, **kw: login_calls.append((a, kw)),
    )
    assert p_reuse.acquire_gateway() is reused_gw
    assert p_reuse.reused is True
    assert login_calls == []
    p_reuse.close()

    p_own = HelperCallerSession(
        server_id=53,
        username="helper01",
        password="secret",
        proxy_raw="1.2.3.4:8080",
        login_fn=lambda sess, sid, u, p, proxy=None: login_calls.append((sess, sid, u, p, proxy)),
    )
    gw_own = p_own.acquire_gateway()
    assert gw_own is not None
    assert p_own.reused is False
    assert len(login_calls) == 1
    assert login_calls[0][1:5] == (53, "helper01", "secret", "http://1.2.3.4:8080")
    assert p_own._session is not None
    p_own.close()
    assert p_own._session is None
    assert p_own._gateway is None

    closed = []

    class DummyTask:
        mode = "man"

        def run_once(self):
            return "caller_captcha"

        def close(self):
            closed.append("closed")

    eng = AutomationEngine()
    eng.start("goiman", DummyTask(), interval=30.0, jitter=0.0)
    eng.get_runner("goiman").join(timeout=2.0)
    assert not eng.is_running("goiman")
    assert closed == ["closed"]

    runner = GoiManAutoRunner(DummyTask(), interval=30.0, log_cb=lambda _m: None, status_cb=lambda _s: None)
    runner.start()
    runner.join(timeout=2.0)
    assert not runner.is_alive()
    assert closed == ["closed", "closed"]


def test_goi_man_helper_caller_fallback_scans_around_helper_city_via_c7_and_c32():
    from linhvuong.tasks.goi_man import GoiMan

    origin_mid = mid_from_coords(180, 67)
    empty_mid = mid_from_coords(179, 67)
    alt_city_mid = mid_from_coords(412, 204)
    alt_man_mid = mid_from_coords(426, 204)

    # 1. Lấy tọa độ thành Tài Khoản Gọi Hộ qua City.ashx?id=7
    main_server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]},
            alt_city_mid: {"npc_tent": []},
            alt_man_mid: {"npc_tent": [man(426, 204, 8802, 2)]},
        },
        handlers={"City.ashx?id=50": {"ret": 0}, "OPT.ashx?id=53": {"ret": 0}},
    )

    def alt_call_69():
        main_server.map_views[alt_man_mid] = {"npc_tent": []}
        main_server.map_views[origin_mid] = {
            "npc_tent": [man(179, 67, 8802, 2)],
            "infos": [[empty_mid, 1, 0, 0, 0, 0]],
        }
        return {"ret": 0}

    alt_server_c7 = FakeServer(
        handlers={
            "City.ashx?id=7": {
                "ret": 0,
                "data": {"items": [{"m_lid": 11082, "m_szname": "AltCity", "m_lx_pos": 412, "m_ly_pos": 204}]},
            },
            "OPT.ashx?id=69": alt_call_69,
        }
    )
    task_c7 = GoiMan(
        ctx_for(main_server)[0],
        generals=[6330],
        origin=(180, 67),
        radius=5,
        target_types=[2],
        city_id=10254,
        caller_gateway=GatewayClient(58, alt_server_c7, sleep=lambda _s: None),
        caller_username="helper01",
        sleep_fn=lambda _s: None,
    )
    assert task_c7.run_once() == "called_and_attacked"
    alt_69 = [d for k, d in alt_server_c7.calls if k == "OPT.ashx?id=69"]
    assert len(alt_69) == 1 and alt_69[0]["param1"] == "8802"
    assert len([k for k, _ in alt_server_c7.calls if k == "City.ashx?id=7"]) == 1

    # Khi /api/city/list không có thành phù hợp, trả về empty origins an toàn
    main_server2 = FakeServer(
        map_views={origin_mid: {"npc_tent": [], "infos": [[empty_mid, 1, 0, 0, 0, 0]]}},
        handlers={"City.ashx?id=50": {"ret": 0}, "OPT.ashx?id=53": {"ret": 0}},
    )
    alt_server_empty = FakeServer(
        handlers={
            "City.ashx?id=7": {"ret": 0, "data": {"items": []}},
            "OPT.ashx?id=69": {"ret": 0},
        }
    )
    task_empty = GoiMan(
        ctx_for(main_server2)[0],
        generals=[6330],
        origin=(180, 67),
        radius=5,
        target_types=[2],
        city_id=10254,
        caller_gateway=GatewayClient(58, alt_server_empty, sleep=lambda _s: None),
        caller_username="helper01",
        sleep_fn=lambda _s: None,
    )
    assert task_empty._get_helper_city_origins() == []


def test_goi_man_even_troops_balances_before_recruit_and_refreshes_morale():
    from linhvuong.troops import TargetArmy

    mid = mid_from_coords(2, 2)
    c32 = {
        "ret": 0,
        "list": [
            [
                123,
                "City",
                2,
                2,
                [
                    [50, "Gen 50", "", 2, 0, 0, 4, 100, 240, 240, 0],
                    [51, "Gen 51", "", 2, 0, 0, 4, 100, 240, 240, 0],
                ],
            ]
        ],
    }
    c76 = {
        "ret": 0,
        "list": [
            [
                123,
                "City",
                [
                    [50, "Gen 50", 0, "", 0, 2000, 0, 0, 0, 100, 0, 0],
                    [51, "Gen 51", 0, "", 0, 1000, 0, 0, 0, 100, 0, 0],
                ],
            ]
        ],
    }
    server = FakeServer(
        map_views={mid: {"npc_tent": [man(2, 2, 777, VONG_LINH)]}},
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "Common.ashx?id=32": c32,
            "Common.ashx?id=76": c76,
            "Common.ashx?id=27": {"ret": 0, "list": [[123, "City", 5000]]},
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=39": {"ret": 0},
            "OPT.ashx?id=6": {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx,
        generals=[50, 51],
        origin=(2, 2),
        radius=5,
        city_id=123,
        target_army=TargetArmy(infantry=1800),
        auto_recruit=True,
        auto_morale=True,
        min_morale=95,
        even_troops=True,
        sleep_fn=lambda s: None,
    )
    assert task.run_once() == "attacked"
    eps = [k for k, _ in server.calls]
    assert eps.index("OPT.ashx?id=39") < eps.index("OPT.ashx?id=6")
    opt39 = [d for k, d in server.calls if k == "OPT.ashx?id=39"]
    assert len(opt39) == 1
    assert opt39[0]["lFromGeneralID"] == "50"
    assert opt39[0]["lToGeneralID"] == "51"
    assert opt39[0]["infantry"] == "500"
    opt6 = [d for k, d in server.calls if k == "OPT.ashx?id=6"]
    assert [(d["lGeneralID"], d["lAmount"]) for d in opt6] == [("50", "300"), ("51", "300")]
    assert sum(1 for k, _ in server.calls if k == "Common.ashx?id=76") >= 2


def test_goi_man_partial_provision_trains_morale_and_waits_for_100pct_even_with_zero_threshold():
    from linhvuong.troops import ArmyProvisioner, TargetArmy

    mid = mid_from_coords(2, 2)
    state = {"recruits": 0, "idle_pop": 800, "troops": 1000, "morale": 85, "comfort_ok": False}

    class StatefulServer:
        def __init__(self):
            self.calls = []
            self.cookies = {"uid": "95"}

        def get(self, url, params=None, headers=None, timeout=None):
            path = "/" + url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0]
            p = dict(params or {})
            aliases = {
                "/api/map/query": ("Map.ashx?id=6", p),
                "/api/city/pageofficial": ("Common.ashx?id=32", {"type": str(p.get("heroType", "2"))}),
                "/api/city/pagemytroopslist": ("Common.ashx?id=76", {"cid": str(p.get("cityTentId", ""))}),
                "/api/city/pagearmament": ("Common.ashx?id=27", p),
                "/api/city/info": ("City.ashx?id=6", {"tid": str(p.get("cityId", ""))}),
            }
            ep, mapped = aliases.get(path, (path, p))
            return self.post(f"http://sg58.dipan.com/GateWay/{ep}", data=mapped)

        def post(self, url, data=None, headers=None, timeout=None):
            key = url.split("/GateWay/")[1]
            self.calls.append((key, dict(data or {})))
            if key == "Map.ashx?id=6":
                return Resp({"npc_tent": [man(2, 2, 777, VONG_LINH)]})
            if key == "Common.ashx?id=32":
                return Resp({"ret": 0, "list": [[123, "City", 0, 0, [[50, "G50", "", 2, 0, 0, 4, 100, 240, 240, 0]]]]})
            if key == "Common.ashx?id=76":
                return Resp({"ret": 0, "list": [[123, "City", [[50, "G50", 0, "", 0, state["troops"], 0, 0, 0, state["morale"], 0, 0]]]]})
            if key == "Common.ashx?id=27":
                return Resp({"ret": 0, "list": [[123, "City", state["recruits"]]]})
            if key == "City.ashx?id=6":
                return Resp({"ret": 0, "population": [10000, 10000, 2000, 0, state["idle_pop"]]})
            if key == "OPT.ashx?id=4":
                if not state["comfort_ok"]:
                    return Resp({"ret": 55})
                state["idle_pop"] += 1500
                return Resp({"ret": 0})
            if key == "OPT.ashx?id=41":
                amt = int(data["lAmount"])
                if amt <= state["idle_pop"]:
                    state["idle_pop"] -= amt
                    state["recruits"] += amt
                    return Resp({"ret": 0})
                return Resp({"ret": 34})
            if key == "OPT.ashx?id=6":
                amt = int(data["lAmount"])
                if amt <= state["recruits"]:
                    state["recruits"] -= amt
                    state["troops"] += amt
                    return Resp({"ret": 0})
                return Resp({"ret": 53})
            if key == "OPT.ashx?id=47":
                state["morale"] = min(100, state["morale"] + int(data["lAddPoint"]))
                return Resp({"ret": 0})
            if key == "OPT.ashx?id=53":
                return Resp({"ret": 0})
            return Resp({"ret": 0})

    clock = [0.0]
    srv = StatefulServer()
    ctx, _ = ctx_for(srv)
    prov = ArmyProvisioner(ctx.gateway, sleep_fn=lambda s: None, clock_fn=lambda: clock[0])
    task = GoiMan(
        ctx,
        generals=[50],
        origin=(2, 2),
        radius=5,
        city_id=123,
        target_army=TargetArmy(infantry=2000),
        auto_recruit=True,
        auto_morale=True,
        min_morale=95,
        return_threshold=0,
        sleep_fn=lambda s: None,
        provisioner=prov,
    )

    out1 = task.run_once()
    assert out1 in ("waiting_morale", "waiting_troops")
    assert state["troops"] == 1800
    assert any(k == "OPT.ashx?id=47" for k, _ in srv.calls)
    assert not any(k in ("OPT.ashx?id=69", "OPT.ashx?id=53") for k, _ in srv.calls)

    if out1 == "waiting_morale":
        assert task.run_once() == "waiting_troops"
        assert not any(k in ("OPT.ashx?id=69", "OPT.ashx?id=53") for k, _ in srv.calls)

    clock[0] = 100.0
    state["comfort_ok"] = True
    state["morale"] = 96
    out2 = task.run_once()
    assert out2 == "attacked"
    assert state["troops"] == 2000
    assert any(k == "OPT.ashx?id=53" for k, _ in srv.calls)


def test_goi_man_full_map_pulls_distant_target_ignores_source_capital_and_protects_dest_tile(tmp_path):
    """Quét toàn bản đồ kéo được Man Thường ở rất xa, không lọc Man nguồn theo Thiên Thành ở xa
    nhưng vẫn tôn trọng skip_capital_radius cho ô trống đích quanh Thành."""
    from linhvuong.tasks.goi_man import GoiMan
    from linhvuong.world_map_index import WorldMapIndex

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    # Chebyshev từ (0,0): (19, 20) -> 20 <= 20 (bị loại), (21, 20) -> 21 > 20 (an toàn)
    near_cap_empty = mid_from_coords(19, 20)
    safe_empty = mid_from_coords(21, 20)
    far_chunk = mid_from_coords(390, -260)
    far_man_xy = (392, -258)

    server = FakeServer(
        map_views={
            origin_mid: {
                "npc_tent": [],
                "infos": [
                    [near_cap_empty, 1, 0, 0, 0, 0],
                    [safe_empty, 1, 0, 0, 0, 0],
                ],
            },
            far_chunk: {
                "citys": [[9, "Thiên Thành Xa", 6, mid_from_coords(391, -259)]],
                "npc_tent": [man(far_man_xy[0], far_man_xy[1], 7701, 7)],
            },
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": lambda: server.map_views.update(
                {origin_mid: {"npc_tent": [man(21, 20, 7701, 7)]}}
            )
            or {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    idx = WorldMapIndex(53, tmp_path / "idx.json", grid=[origin_mid, far_chunk])

    task = GoiMan(
        ctx,
        generals=[10],
        origin=origin,
        radius=5,
        skip_capital_radius=20,
        target_type=7,
        city_id=123,
        scan_full_map=True,
        world_map_index=idx,
        sleep_fn=lambda _: None,
    )
    res = task.run_once()
    assert res == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 1
    assert calls_69[0]["param1"] == "7701"
    assert calls_69[0]["param2"] == str(safe_empty)


def test_goi_man_full_map_retries_next_pooled_target_on_208_and_helper_split(tmp_path):
    """Khi mục tiêu trong Bộ Đệm trả ret=208, phải xóa khỏi đệm, thử ứng viên kế và Acc gọi hộ chỉ gọi OPT.ashx?id=69."""
    from linhvuong.tasks.goi_man import GoiMan
    from linhvuong.world_map_index import WorldMapIndex

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    dest_mid = mid_from_coords(21, 20)
    far_chunk = mid_from_coords(-390, 260)

    main_server = FakeServer(
        map_views={
            origin_mid: {"npc_tent": [], "infos": [[dest_mid, 1, 0, 0, 0, 0]]},
            far_chunk: {
                "npc_tent": [
                    man(-390, 260, 8801, 1),
                    man(-388, 261, 8802, 1),
                ]
            },
        },
        handlers={"City.ashx?id=50": {"ret": 0}, "OPT.ashx?id=53": {"ret": 0}},
    )
    helper_calls_69 = [0]

    def _helper_opt69():
        helper_calls_69[0] += 1
        if helper_calls_69[0] == 1:
            return {"ret": 208}
        main_server.map_views.update({origin_mid: {"npc_tent": [man(21, 20, 8802, 1)]}})
        return {"ret": 0}

    helper_server = FakeServer(handlers={"OPT.ashx?id=69": _helper_opt69})

    ctx, _ = ctx_for(main_server)
    helper_gw = GatewayClient(53, helper_server, sleep=lambda _: None)
    idx = WorldMapIndex(53, tmp_path / "idx_helper.json", grid=[origin_mid, far_chunk])

    task = GoiMan(
        ctx,
        generals=[10],
        origin=origin,
        radius=5,
        target_types=[1],
        city_id=123,
        caller_gateway=helper_gw,
        caller_username="acc_phu",
        scan_full_map=True,
        world_map_index=idx,
        sleep_fn=lambda _: None,
    )
    res = task.run_once()
    assert res == "called_and_attacked"
    helper_apis = [k for k, _ in helper_server.calls]
    assert "Map.ashx?id=6" not in helper_apis
    assert [d["param1"] for k, d in helper_server.calls if k == "OPT.ashx?id=69"] == ["8801", "8802"]
    assert idx.pop_pooled_target(1, ctx.locks) is None


def test_goiman_profile_scan_full_map_defaults_true_and_roundtrips():
    from linhvuong.profile import GoiManProfile

    p_default = GoiManProfile.from_dict({})
    assert p_default.scan_full_map is True
    p_off = GoiManProfile.from_dict({"scan_full_map": False})
    assert p_off.scan_full_map is False


def _ring_mids(ox: int, oy: int, ring: int) -> list[int]:
    mids = []
    for dx in range(-ring, ring + 1):
        for dy in range(-ring, ring + 1):
            if max(abs(dx), abs(dy)) == ring:
                mids.append(mid_from_coords(ox + dx, oy + dy))
    return mids


def test_dest_rotator_ring1_cycle_no_repeat_and_no_consecutive_duplicate():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator

    origin = (50, 50)
    ring1 = _ring_mids(*origin, 1)
    ring2 = _ring_mids(*origin, 2)
    assert len(ring1) == 8
    assert len(ring2) == 16

    rotator = DestTileRotator(rng=random.Random(42))
    picks = []
    for _ in range(20):
        ordered, pool = rotator.order_candidates(123, origin, ring1 + ring2)
        chosen = ordered[0]
        rotator.mark_used(123, origin, chosen, cycle_pool=pool)
        picks.append(chosen)

    assert all(p in ring1 for p in picks)
    assert len(set(picks[:8])) == 8
    assert len(set(picks[8:16])) == 8
    for i in range(1, len(picks)):
        assert picks[i] != picks[i - 1]


def test_dest_rotator_ring1_with_two_or_more_tiles_stays_in_ring1():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator

    origin = (50, 50)
    ring1 = _ring_mids(*origin, 1)[:3]
    ring2 = _ring_mids(*origin, 2)[:8]

    rotator = DestTileRotator(rng=random.Random(7))
    picks = []
    for _ in range(9):
        ordered, pool = rotator.order_candidates(123, origin, ring1 + ring2)
        chosen = ordered[0]
        rotator.mark_used(123, origin, chosen, cycle_pool=pool)
        picks.append(chosen)

    assert all(p in ring1 for p in picks)
    assert len(set(picks[0:3])) == 3
    assert len(set(picks[3:6])) == 3
    assert len(set(picks[6:9])) == 3
    for i in range(1, len(picks)):
        assert picks[i] != picks[i - 1]


def test_dest_rotator_expands_to_ring2_when_ring1_has_fewer_than_two_empty_tiles():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator

    origin = (50, 50)
    ring1 = _ring_mids(*origin, 1)[:1]
    ring2 = _ring_mids(*origin, 2)[:3]
    combined = ring1 + ring2

    rotator = DestTileRotator(rng=random.Random(9))
    picks = []
    for _ in range(8):
        ordered, pool = rotator.order_candidates(123, origin, combined)
        chosen = ordered[0]
        rotator.mark_used(123, origin, chosen, cycle_pool=pool)
        picks.append(chosen)

    assert len(set(picks[0:4])) == 4
    assert len(set(picks[4:8])) == 4
    for i in range(1, len(picks)):
        assert picks[i] != picks[i - 1]


def test_dest_rotator_isolates_history_per_city_id():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator

    origin = (10, 10)
    ring1 = _ring_mids(*origin, 1)[:2]
    rotator = DestTileRotator(rng=random.Random(11))

    ordered_c1, pool_c1 = rotator.order_candidates(1, origin, ring1)
    first_c1 = ordered_c1[0]
    rotator.mark_used(1, origin, first_c1, cycle_pool=pool_c1)

    ordered_c2, pool_c2 = rotator.order_candidates(2, origin, ring1)
    assert set(ordered_c2) == set(ring1)
    rotator.mark_used(2, origin, ring1[0], cycle_pool=pool_c2)
    ordered_c2_next, _ = rotator.order_candidates(2, origin, ring1)
    assert ordered_c2_next[0] == ring1[1]

    ordered_c1_next, _ = rotator.order_candidates(1, origin, ring1)
    assert ordered_c1_next[0] != first_c1


def test_goi_man_rotates_destination_tiles_across_turns_and_shared_rotator():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator, GoiMan

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    ring1 = _ring_mids(*origin, 1)
    distant_mid = mid_from_coords(34, 20)

    def _reset_map_for_turn(tid: int):
        server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [],
        }
        server.map_views[distant_mid] = {"npc_tent": [man(34, 20, tid, 1)]}

    def _on_opt69():
        call_data = server.calls[-1][1]
        dest_mid = int(call_data["param2"])
        tid = int(call_data["param1"])
        server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [[tid, 1, dest_mid]],
        }
        server.map_views[distant_mid] = {"npc_tent": []}
        return {"ret": 0, "new_target_id": tid, "new_target_mid": dest_mid, "new_target_type": 1}

    server = FakeServer(
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": _on_opt69,
            "OPT.ashx?id=53": {"ret": 0},
        }
    )
    ctx, _ = ctx_for(server)
    rotator = DestTileRotator(rng=random.Random(123))

    pulled_mids = []
    # 3 lượt trên cùng 1 instance GoiMan
    task_main = GoiMan(
        ctx, generals=[10], origin=origin, radius=5, target_type=1, city_id=123,
        sleep_fn=lambda _: None, dest_rotator=rotator,
    )
    for idx in range(3):
        _reset_map_for_turn(9000 + idx)
        assert task_main.run_once() == "called_and_attacked"
        pulled_mids.append(int([d for k, d in server.calls if k == "OPT.ashx?id=69"][-1]["param2"]))

    # 5 lượt tiếp theo trên các instance GoiMan mới dùng chung rotator (mô phỏng Chạy 1 lượt / Dừng-Chạy lại)
    for idx in range(3, 8):
        _reset_map_for_turn(9000 + idx)
        sub_task = GoiMan(
            ctx, generals=[10], origin=origin, radius=5, target_type=1, city_id=123,
            sleep_fn=lambda _: None, dest_rotator=rotator,
        )
        assert sub_task.run_once() == "called_and_attacked"
        pulled_mids.append(int([d for k, d in server.calls if k == "OPT.ashx?id=69"][-1]["param2"]))

    assert len(set(pulled_mids)) == 8
    assert set(pulled_mids) == set(ring1)


def test_goi_man_ret39_tries_beyond_five_tiles_and_does_not_mark_occupied_tiles_used():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator, GoiMan

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    ring1 = _ring_mids(*origin, 1)
    distant_mid = mid_from_coords(34, 20)

    turn_state = {"attempt_in_turn1": 0, "turn": 1}

    def _on_opt69():
        call_data = server.calls[-1][1]
        dest_mid = int(call_data["param2"])
        tid = int(call_data["param1"])
        if turn_state["turn"] == 1:
            turn_state["attempt_in_turn1"] += 1
            if turn_state["attempt_in_turn1"] <= 6:
                return {"ret": 39}
        server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [[tid, 1, dest_mid]],
        }
        server.map_views[distant_mid] = {"npc_tent": []}
        return {"ret": 0, "new_target_id": tid, "new_target_mid": dest_mid, "new_target_type": 1}

    server = FakeServer(
        map_views={
            origin_mid: {"infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1], "npc_tent": []},
            distant_mid: {"npc_tent": [man(34, 20, 5101, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": _on_opt69,
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    rotator = DestTileRotator(rng=random.Random(0))
    task = GoiMan(
        ctx, generals=[10], origin=origin, radius=5, target_type=1, city_id=123,
        sleep_fn=lambda _: None, dest_rotator=rotator,
    )

    assert task.run_once() == "called_and_attacked"
    calls_turn1 = [int(d["param2"]) for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_turn1) == 7
    assert len(set(calls_turn1)) == 7
    first_success_mid = calls_turn1[-1]

    # 7 lượt sau phải đi hết 7 ô còn lại (kể cả 6 ô từng bị ret=39 ở lượt 1) trước khi quay lại ô đầu tiên
    turn_state["turn"] = 2
    subsequent_success = []
    for idx in range(7):
        server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [],
        }
        server.map_views[distant_mid] = {"npc_tent": [man(34, 20, 5200 + idx, 1)]}
        assert task.run_once() == "called_and_attacked"
        subsequent_success.append(int([d for k, d in server.calls if k == "OPT.ashx?id=69"][-1]["param2"]))

    assert first_success_mid not in subsequent_success
    assert set([first_success_mid] + subsequent_success) == set(ring1)


def test_goi_man_ret39_all_ring1_falls_back_to_ring2():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator, GoiMan

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    ring1 = _ring_mids(*origin, 1)[:2]
    ring2 = _ring_mids(*origin, 2)[:2]
    distant_mid = mid_from_coords(34, 20)

    def _on_opt69():
        call_data = server.calls[-1][1]
        dest_mid = int(call_data["param2"])
        tid = int(call_data["param1"])
        if dest_mid in ring1:
            return {"ret": 39}
        server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1 + ring2],
            "npc_tent": [[tid, 1, dest_mid]],
        }
        server.map_views[distant_mid] = {"npc_tent": []}
        return {"ret": 0, "new_target_id": tid, "new_target_mid": dest_mid, "new_target_type": 1}

    server = FakeServer(
        map_views={
            origin_mid: {"infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1 + ring2], "npc_tent": []},
            distant_mid: {"npc_tent": [man(34, 20, 6101, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": _on_opt69,
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx, generals=[10], origin=origin, radius=5, target_type=1, city_id=123,
        sleep_fn=lambda _: None, dest_rotator=DestTileRotator(rng=random.Random(3)),
    )

    assert task.run_once() == "called_and_attacked"
    calls_69 = [int(d["param2"]) for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 3
    assert set(calls_69[:2]) == set(ring1)
    assert calls_69[2] in ring2


def test_goi_man_ret209_source_error_does_not_consume_dest_tile():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator, GoiMan

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    ring1 = _ring_mids(*origin, 1)[:2]
    far1 = mid_from_coords(34, 20)
    far2 = mid_from_coords(41, 20)

    def _on_opt69():
        call_data = server.calls[-1][1]
        tid = int(call_data["param1"])
        dest_mid = int(call_data["param2"])
        if tid == 1001:
            return {"ret": 209}
        server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [[tid, 1, dest_mid]],
        }
        return {"ret": 0, "new_target_id": tid, "new_target_mid": dest_mid, "new_target_type": 1}

    server = FakeServer(
        map_views={
            origin_mid: {"infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1], "npc_tent": []},
            far1: {"npc_tent": [man(34, 20, 1001, 1)]},
            far2: {"npc_tent": [man(41, 20, 1002, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": _on_opt69,
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    rotator = DestTileRotator(rng=random.Random(5))
    task = GoiMan(
        ctx, generals=[10], origin=origin, radius=5, target_type=1, city_id=123,
        sleep_fn=lambda _: None, dest_rotator=rotator,
    )

    assert task.run_once() == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 2
    assert calls_69[0]["param1"] == "1001"
    assert calls_69[1]["param1"] == "1002"
    first_ok_mid = int(calls_69[1]["param2"])

    # Lượt 2 phải chọn ô còn lại (vì lỗi 209 ở lần thử đầu không tiêu hao ô nào)
    server.map_views[origin_mid] = {
        "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
        "npc_tent": [],
    }
    server.map_views[far1] = {"npc_tent": []}
    server.map_views[far2] = {"npc_tent": [man(41, 20, 1003, 1)]}
    assert task.run_once() == "called_and_attacked"
    second_ok_mid = int([d for k, d in server.calls if k == "OPT.ashx?id=69"][-1]["param2"])
    assert second_ok_mid != first_ok_mid
    assert {first_ok_mid, second_ok_mid} == set(ring1)


def test_goi_man_existing_near_target_avoids_same_tile_on_next_pull():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator, GoiMan

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    tile_a = mid_from_coords(21, 20)
    tile_b = mid_from_coords(20, 21)
    tx_a, ty_a = 21, 20
    distant_mid = mid_from_coords(34, 20)

    def _on_opt69():
        call_data = server.calls[-1][1]
        tid = int(call_data["param1"])
        dest_mid = int(call_data["param2"])
        server.map_views[origin_mid] = {
            "infos": [[tile_a, 1, 0, 0, 0, 0], [tile_b, 1, 0, 0, 0, 0]],
            "npc_tent": [[tid, 1, dest_mid]],
        }
        server.map_views[distant_mid] = {"npc_tent": []}
        return {"ret": 0, "new_target_id": tid, "new_target_mid": dest_mid, "new_target_type": 1}

    server = FakeServer(
        map_views={
            origin_mid: {
                "infos": [[tile_a, 1, 0, 0, 0, 0], [tile_b, 1, 0, 0, 0, 0]],
                "npc_tent": [man(tx_a, ty_a, 4444, 1)],
            },
            distant_mid: {"npc_tent": [man(34, 20, 4445, 1)]},
        },
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "OPT.ashx?id=69": _on_opt69,
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    ctx, _ = ctx_for(server)
    task = GoiMan(
        ctx, generals=[10], origin=origin, radius=5, target_type=1, city_id=123,
        sleep_fn=lambda _: None, dest_rotator=DestTileRotator(rng=random.Random(1)),
    )

    # Lượt 1: đánh trực tiếp Man có sẵn tại tile_a (không gọi OPT.ashx?id=69)
    assert task.run_once() == "attacked"
    assert [d for k, d in server.calls if k == "OPT.ashx?id=69"] == []

    # Lượt 2: cả tile_a và tile_b đều trống -> kéo Man mới phải chọn tile_b != tile_a
    server.map_views[origin_mid] = {
        "infos": [[tile_a, 1, 0, 0, 0, 0], [tile_b, 1, 0, 0, 0, 0]],
        "npc_tent": [],
    }
    assert task.run_once() == "called_and_attacked"
    calls_69 = [d for k, d in server.calls if k == "OPT.ashx?id=69"]
    assert len(calls_69) == 1
    assert calls_69[0]["param2"] == str(tile_b)


def test_goi_man_helper_caller_also_rotates_destination_tiles():
    import random
    from linhvuong.tasks.goi_man import DestTileRotator, GoiMan

    origin = (20, 20)
    origin_mid = mid_from_coords(*origin)
    ring1 = _ring_mids(*origin, 1)
    distant_mid = mid_from_coords(34, 20)

    def _helper_opt69():
        call_data = helper_server.calls[-1][1]
        tid = int(call_data["param1"])
        dest_mid = int(call_data["param2"])
        main_server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [[tid, 1, dest_mid]],
        }
        main_server.map_views[distant_mid] = {"npc_tent": []}
        return {"ret": 0, "new_target_id": tid, "new_target_mid": dest_mid, "new_target_type": 1}

    main_server = FakeServer(
        handlers={"City.ashx?id=50": {"ret": 0}, "OPT.ashx?id=53": {"ret": 0}},
    )
    helper_server = FakeServer(handlers={"OPT.ashx?id=69": _helper_opt69})
    ctx, _ = ctx_for(main_server)
    helper_gw = GatewayClient(53, helper_server, sleep=lambda _: None)

    task = GoiMan(
        ctx,
        generals=[10],
        origin=origin,
        radius=5,
        target_types=[1],
        city_id=123,
        caller_gateway=helper_gw,
        caller_username="acc_phu",
        sleep_fn=lambda _: None,
        dest_rotator=DestTileRotator(rng=random.Random(99)),
    )

    for idx in range(3):
        main_server.map_views[origin_mid] = {
            "infos": [[mid, 1, 0, 0, 0, 0] for mid in ring1],
            "npc_tent": [],
        }
        main_server.map_views[distant_mid] = {"npc_tent": [man(34, 20, 7100 + idx, 1)]}
        assert task.run_once() == "called_and_attacked"

    helper_dests = [int(d["param2"]) for k, d in helper_server.calls if k == "OPT.ashx?id=69"]
    assert len(helper_dests) == 3
    assert len(set(helper_dests)) == 3
    assert set(helper_dests).issubset(set(ring1))


def test_runtime_and_dashboard_share_goiman_dest_rotator_across_task_creations(tmp_path):
    from unittest.mock import MagicMock
    import requests
    from linhvuong.dashboard.goiman import GoiManMixin
    from linhvuong.roster import City, Roster
    from linhvuong.runtime import AccountSession

    city = City(id=1001, name="ThanhChinh", type="Thành", pos_x=50, pos_y=50, level=10)
    roster = Roster(cities=[city])

    sess = AccountSession("rotator_user @ S53", requests.Session(), 53, "rotator_user", data_dir=tmp_path)
    sess.roster = roster
    sess.profile.goi_man.city_id = 1001
    sess.profile.goi_man.generals = [10]

    rt_task1 = sess._create_goiman_task()
    rt_task2 = sess._create_goiman_task()
    assert rt_task1.dest_rotator is sess._goiman_dest_rotator
    assert rt_task2.dest_rotator is sess._goiman_dest_rotator

    class _DummyVar:
        def __init__(self, val):
            self._val = val

        def get(self):
            return self._val

    class _DummyCombo:
        def current(self):
            return 0

        def get(self):
            return ""

    class _DummyTree:
        def get_children(self):
            return ["10"]

        def item(self, _iid, _opt):
            return ["☑"]

    class _DummyDropdown:
        def get_selected(self):
            return [1]

    class _DummyHolder(GoiManMixin):
        def __init__(self):
            self.gateway = MagicMock(server_id=53)
            self.roster = roster
            self.shared_target_locks = TargetLocks()
            self.gm_city_combo = _DummyCombo()
            self.gm_gen_tree = _DummyTree()
            self.gm_target_dropdown = _DummyDropdown()
            self.gm_radius_var = _DummyVar("5")
            self.gm_recover_var = _DummyVar(True)
            self.gm_target_inf_var = _DummyVar("0")
            self.gm_target_cav_var = _DummyVar("0")
            self.gm_target_arc_var = _DummyVar("0")
            self.gm_min_morale_var = _DummyVar("95")
            self.gm_scan_full_map_var = _DummyVar(False)

        def after(self, *_a, **_kw):
            return None

        def _build_gm_caller_provider(self, *_a, **_kw):
            return None, ""

        def _build_combat_config(self, **_kw):
            return None

        def _resolve_gm_server_id(self):
            return 53

    holder = _DummyHolder()
    ui_task1 = holder._create_goiman_task()
    ui_task2 = holder._create_goiman_task()
    assert ui_task1 is not None and ui_task2 is not None
    assert ui_task1.dest_rotator is holder._goiman_dest_rotator
    assert ui_task2.dest_rotator is holder._goiman_dest_rotator


def test_goi_man_trains_to_100_and_marches_when_above_min_morale():
    from linhvuong.troops import TargetArmy

    mid = mid_from_coords(2, 2)

    def _make_server(morale: int, up_t: int, inf: int, gid2_inf: int = None):
        gens_32 = [[50, "Gen 50", "", 2, 0, 0, 4, morale, 240, 240, up_t]]
        gens_76 = [[50, "Gen 50", 0, "", 0, inf, 0, 0, 0, morale, up_t, 200]]
        if gid2_inf is not None:
            gens_32.append([51, "Gen 51", "", 2, 0, 0, 4, morale, 240, 240, 0])
            gens_76.append([51, "Gen 51", 0, "", 0, gid2_inf, 0, 0, 0, morale, 0, 200])
        srv = FakeServer(
            map_views={mid: {"npc_tent": []}},
            handlers={
                "City.ashx?id=50": {"ret": 0},
                "Common.ashx?id=32": {"ret": 0, "list": [[123, "City", 2, 2, gens_32]]},
                "Common.ashx?id=76": {"ret": 0, "list": [[123, "City", gens_76]]},
                "Common.ashx?id=27": {"ret": 0, "list": [[123, "City", 10000]]},
                "OPT.ashx?id=31": {"ret": 0},
                "OPT.ashx?id=41": {"ret": 0},
                "OPT.ashx?id=6": {"ret": 0},
                "OPT.ashx?id=39": {"ret": 0},
                "OPT.ashx?id=47": {"ret": 0},
                "OPT.ashx?id=53": {"ret": 0},
            },
        )
        srv.handlers["OPT.ashx?id=69"] = (
            lambda: srv.map_views.update({mid: {"npc_tent": [man(2, 2, 999, VONG_LINH)]}}) or {"ret": 0}
        )
        return srv

    # 1. 95/100, up_t=0, đủ quân -> nâng +5 TRƯỚC OPT 69 & OPT 53 rồi gọi & đánh ngay
    srv1 = _make_server(morale=95, up_t=0, inf=1000)
    ctx1, _ = ctx_for(srv1)
    t1 = GoiMan(
        ctx1, generals=[50], origin=(2, 2), radius=5, city_id=123,
        target_army=TargetArmy(infantry=1000), auto_recruit=True, auto_morale=True,
        min_morale=95, sleep_fn=lambda s: None,
    )
    assert t1.run_once() == "called_and_attacked"
    api_seq = [k for k, _ in srv1.calls]
    assert api_seq.index("OPT.ashx?id=47") < api_seq.index("OPT.ashx?id=69") < api_seq.index("OPT.ashx?id=53")
    assert [d for k, d in srv1.calls if k == "OPT.ashx?id=47"][0]["lAddPoint"] == "5"

    # 2. 96/100, up_t=120, đủ quân -> không gọi OPT 47, gọi & đánh ngay
    srv2 = _make_server(morale=96, up_t=120, inf=1000)
    ctx2, _ = ctx_for(srv2)
    t2 = GoiMan(
        ctx2, generals=[50], origin=(2, 2), radius=5, city_id=123,
        target_army=TargetArmy(infantry=1000), auto_recruit=True, auto_morale=True,
        min_morale=95, sleep_fn=lambda s: None,
    )
    assert t2.run_once() == "called_and_attacked"
    assert not any(k == "OPT.ashx?id=47" for k, _ in srv2.calls)

    # 3. 96/100, up_t=120, thiếu quân (600/1000) -> waiting_troops, không gọi OPT 69 hay OPT 53
    srv3 = _make_server(morale=96, up_t=120, inf=600)
    ctx3, _ = ctx_for(srv3)
    t3 = GoiMan(
        ctx3, generals=[50], origin=(2, 2), radius=5, city_id=123,
        target_army=TargetArmy(infantry=1000), auto_recruit=True, auto_morale=True,
        min_morale=95, sleep_fn=lambda s: None,
    )
    assert t3.run_once() == "waiting_troops"
    assert not any(k in ("OPT.ashx?id=69", "OPT.ashx?id=53") for k, _ in srv3.calls)

    # 4. even_troops=True: lệch quân (1000 vs 400) và tướng 50 đang up_t=120, auto_recruit=False -> waiting_troops
    srv4 = _make_server(morale=96, up_t=120, inf=1000, gid2_inf=400)
    ctx4, _ = ctx_for(srv4)
    t4 = GoiMan(
        ctx4, generals=[50, 51], origin=(2, 2), radius=5, city_id=123,
        target_army=TargetArmy(infantry=1000), auto_recruit=False, auto_morale=True,
        even_troops=True, min_morale=95, sleep_fn=lambda s: None,
    )
    assert t4.run_once() == "waiting_troops"
    assert not any(k in ("OPT.ashx?id=69", "OPT.ashx?id=53") for k, _ in srv4.calls)


def test_goi_man_auto_morale_false_unchanged_and_recover_skips_upgrading():
    from linhvuong.troops import TargetArmy

    mid = mid_from_coords(2, 2)

    # 1. auto_morale=False với tướng đang up_t=120 -> giữ hành vi cũ, không gọi OPT 47, gọi & đánh bình thường
    srv1 = FakeServer(
        map_views={mid: {"npc_tent": []}},
        handlers={
            "City.ashx?id=50": {"ret": 0},
            "Common.ashx?id=32": {
                "ret": 0,
                "list": [[123, "City", 2, 2, [[50, "Gen 50", "", 2, 0, 0, 4, 80, 240, 240, 120]]]],
            },
            "Common.ashx?id=76": {
                "ret": 0,
                "list": [[123, "City", [[50, "Gen 50", 0, "", 0, 600, 0, 0, 0, 80, 120, 200]]]],
            },
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=47": {"ret": 0},
            "OPT.ashx?id=53": {"ret": 0},
        },
    )
    srv1.handlers["OPT.ashx?id=69"] = (
        lambda: srv1.map_views.update({mid: {"npc_tent": [man(2, 2, 999, VONG_LINH)]}}) or {"ret": 0}
    )
    ctx1, _ = ctx_for(srv1)
    t1 = GoiMan(
        ctx1, generals=[50], origin=(2, 2), radius=5, city_id=123,
        target_army=TargetArmy(infantry=1000), auto_recruit=True, auto_morale=False,
        even_troops=True, min_morale=95, sleep_fn=lambda s: None,
    )
    assert t1.run_once() == "called_and_attacked"
    assert not any(k == "OPT.ashx?id=47" for k, _ in srv1.calls)

    # 2. recover_generals: bỏ qua OPT 6 cho tướng đang up_t=120, vẫn bổ sung cho tướng rảnh
    srv2 = FakeServer(
        handlers={
            "Common.ashx?id=32": {
                "ret": 0,
                "list": [[
                    123, "City", 2, 2,
                    [
                        [50, "Gen 50", "", 2, 0, 0, 4, 96, 240, 240, 120],
                        [51, "Gen 51", "", 2, 0, 0, 4, 96, 240, 240, 0],
                    ],
                ]],
            },
            "Common.ashx?id=76": {
                "ret": 0,
                "list": [[
                    123, "City",
                    [
                        [50, "Gen 50", 0, "", 0, 500, 0, 0, 0, 96, 120, 200],
                        [51, "Gen 51", 0, "", 0, 500, 0, 0, 0, 96, 0, 200],
                    ],
                ]],
            },
            "Common.ashx?id=27": {"ret": 0, "list": [[123, "City", 5000]]},
            "OPT.ashx?id=31": {"ret": 0},
            "OPT.ashx?id=6": {"ret": 0},
        },
    )
    ctx2, _ = ctx_for(srv2)
    t2 = GoiMan(
        ctx2, generals=[50, 51], origin=(2, 2), radius=5, city_id=123,
        target_army=TargetArmy(infantry=1000), auto_recruit=True, auto_morale=True,
        sleep_fn=lambda s: None,
    )
    t2.recover_generals()
    opt6_gids = {int(d["lGeneralID"]) for k, d in srv2.calls if k == "OPT.ashx?id=6"}
    assert opt6_gids == {51}


def test_goi_man_legacy_dan_mode_normalizes_to_man():
    ctx, _ = ctx_for(FakeServer())
    t = GoiMan(ctx, generals=[10], origin=(0, 0), radius=5, mode="dan", target_type=1, city_id=123)
    assert t.mode == "man"


def test_goi_man_helper_origins_does_not_cache_empty_on_transient_error():
    """Lỗi tạm thời khi gọi caller_gw.city_list() không được cache cứng [] làm tắt seeding cả phiên."""
    ctx, _ = ctx_for(FakeServer())
    t = GoiMan(
        ctx,
        generals=[10],
        origin=(10, 10),
        radius=5,
        mode="man",
        target_type=1,
        city_id=123,
        caller_username="alt",
        sleep_fn=lambda _s: None,
    )

    state = {"ok": False, "calls": 0}

    class _HelperGw:
        _sleep = staticmethod(lambda _s: None)

        def city_list(self):
            state["calls"] += 1
            if not state["ok"]:
                return {"ret": 500}
            return {"ret": 0, "data": {"items": [{"m_lid": 999, "m_lx_pos": 50, "m_ly_pos": 60}]}}

    helper_gw = _HelperGw()
    t._resolve_caller_gateway = lambda: (helper_gw, True, "alt")

    # Lần 1: lỗi cả 3 lượt retry -> trả [], KHÔNG cache cứng self._helper_origins
    assert t._get_helper_city_origins() == []
    assert t._helper_origins is None
    assert state["calls"] == 3

    # Lần 2: hồi phục -> đọc được tọa độ thành tài khoản gọi hộ và cache lại
    state["ok"] = True
    assert t._get_helper_city_origins() == [(50, 60)]
    assert t._helper_origins == [(50, 60)]
















