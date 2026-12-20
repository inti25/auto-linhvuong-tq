import threading
from unittest.mock import MagicMock
import pytest

from linhvuong.gateway import GatewayClient
from linhvuong.tasks.morale import MoraleTrainer


class FakeServer:
    def __init__(self, step_callback=None, initial_morale=None):
        self.calls = []
        self.step_callback = step_callback
        self.morale_state = dict(initial_morale or {})
        self.cookies = {"uid": "95"}

    def get(self, url, params=None, headers=None, proxies=None, timeout=None):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0]
        p = dict(params or {})
        if path == "/api/city/pagemytroopslist":
            return self.post(
                "http://sg58.dipan.com/GateWay/Common.ashx?id=76",
                data={"cid": str(p.get("cityTentId", 0))},
                headers=headers,
                proxies=proxies,
                timeout=timeout,
            )
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    def post(self, url, data=None, headers=None, proxies=None, timeout=None):
        endpoint = url.split("/")[-1]
        payload = data or {}
        self.calls.append((endpoint, payload))
        if self.step_callback:
            return self.step_callback(endpoint, data)
        if "Common.ashx?id=76" in endpoint:
            cid = int(payload.get("cid", 0))
            city_gens = self.morale_state.get(cid, {})
            rows = [
                [gid, f"Gen_{gid}", 0, "", 0, 100, 0, 0, 0, m, 0, 500]
                for gid, m in city_gens.items()
            ]
            return MagicMock(status_code=200, json=lambda: {"ret": 0, "list": [[cid, "Thành", rows]]})
        if "OPT.ashx?id=47" in endpoint:
            cid = int(payload.get("tid", 0))
            gid = int(payload.get("lGeneralID", 0))
            add_pt = int(payload.get("lAddPoint", 0))
            city_gens = self.morale_state.setdefault(cid, {})
            if gid in city_gens:
                city_gens[gid] = min(100, city_gens[gid] + add_pt)
            return MagicMock(status_code=200, json=lambda: {"ret": 0})
        return MagicMock(status_code=200, json=lambda: {"ret": 0})


def test_train_general_morale_increments_by_ten_until_target():
    # Ban đầu morale = 75, mục tiêu = 100 -> cần 3 đợt: +10 (lên 85), +10 (lên 95), +5 (lên 100)
    server = FakeServer(initial_morale={15230: {417506: 75}})
    gw = GatewayClient(57, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    steps = []
    success, final_morale, msg = trainer.train_general_morale(
        city_id=15230,
        general_id=417506,
        current_morale=75,
        target_morale=100,
        on_step=lambda cur, tgt, m="": steps.append((cur, tgt)),
    )

    assert success is True
    assert final_morale == 100
    morale_calls = [c for c in server.calls if "OPT.ashx" in c[0]]
    assert len(morale_calls) == 3

    # Kiểm tra các điểm cộng qua từng đợt
    add_points = [int(c[1]["lAddPoint"]) for c in morale_calls]
    assert add_points == [10, 10, 5]
    assert steps == [(100, 100)]


def test_train_general_morale_stops_when_error():
    # Đợt 2 server báo lỗi 15 (hết lúa)
    opt_count = 0
    morale_val = 70

    def mock_cb(endpoint, data):
        nonlocal opt_count, morale_val
        if "Common.ashx?id=76" in endpoint:
            return MagicMock(
                status_code=200,
                json=lambda: {"ret": 0, "list": [[15230, "Thành", [[417506, "Gen", 0, "", 0, 100, 0, 0, 0, morale_val, 0, 500]]]]},
            )
        if "OPT.ashx" in endpoint:
            opt_count += 1
            if opt_count == 2:
                return MagicMock(status_code=200, json=lambda: {"ret": 15})
            morale_val += int((data or {}).get("lAddPoint", 0))
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    server = FakeServer(step_callback=mock_cb)
    gw = GatewayClient(57, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    success, final_morale, msg = trainer.train_general_morale(
        city_id=15230,
        general_id=417506,
        current_morale=70,
        target_morale=100,
    )

    assert success is False
    assert final_morale == 80  # Lên được 1 lần +10 trước khi lỗi
    assert "15" in msg


def test_train_general_morale_respects_stop_event():
    stop_event = threading.Event()
    stop_event.set()

    server = FakeServer()
    gw = GatewayClient(57, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    success, final_morale, msg = trainer.train_general_morale(
        city_id=15230,
        general_id=417506,
        current_morale=60,
        target_morale=100,
        stop_event=stop_event,
    )

    assert success is False
    assert final_morale == 60
    assert len(server.calls) == 0


def test_train_multiple_generals_concurrency():
    server = FakeServer(initial_morale={15230: {101: 90, 102: 80}, 15237: {103: 95}})
    gw = GatewayClient(57, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    targets = [
        {"city_id": 15230, "general_id": 101, "current_morale": 90, "name": "Triệu Vân"},
        {"city_id": 15230, "general_id": 102, "current_morale": 80, "name": "Quan Vũ"},
        {"city_id": 15237, "general_id": 103, "current_morale": 95, "name": "Trương Phi"},
    ]

    progress_reports = []

    def on_prog(done, total, res):
        progress_reports.append((done, total, res["general_id"]))

    results = trainer.train_multiple_generals(
        targets=targets,
        target_morale=100,
        max_workers=3,
        on_progress=on_prog,
    )

    assert len(results) == 3
    assert all(r["success"] for r in results.values())
    assert results[101]["final_morale"] == 100
    assert results[102]["final_morale"] == 100
    assert results[103]["final_morale"] == 100
    assert len(progress_reports) == 3


def test_train_general_morale_waits_when_upgrading_in_progress():
    """Kiểm tra khi tướng đang luyện dở (upgrading_time > 0):
    - Bot phải đợi hoàn tất lượt đang luyện dở, cập nhật lại sĩ khí mới từ API 76.
    - Tiếp tục gọi API 47 cho các lượt tiếp theo cho đến khi đạt target_morale mới dừng.
    """
    api_76_call_count = 0

    def mock_cb(endpoint, data):
        nonlocal api_76_call_count
        if "Common.ashx" in endpoint and data.get("id") == "76" or "id=76" in endpoint or endpoint == "Common.ashx":
            # API 76
            api_76_call_count += 1
            if api_76_call_count == 1:
                # Lần 1: đang luyện dở, morale 80, upgrading_time 2s
                return MagicMock(status_code=200, json=lambda: {
                    "ret": 0,
                    "list": [[15230, "Thành", [[417506, "Triệu Vân", 0, "", 0, 100, 0, 0, 0, 80, 2, 500]]]]
                })
            elif api_76_call_count == 2:
                # Lần 2: sau khi đợi 2s xong, morale đã lên 90, upgrading_time = 0
                return MagicMock(status_code=200, json=lambda: {
                    "ret": 0,
                    "list": [[15230, "Thành", [[417506, "Triệu Vân", 0, "", 0, 100, 0, 0, 0, 90, 0, 500]]]]
                })
            elif api_76_call_count == 3:
                # Lần 3: sau khi bot gọi API 47 lần 2, đang luyện tiếp lên 100, upgrading_time 2s
                return MagicMock(status_code=200, json=lambda: {
                    "ret": 0,
                    "list": [[15230, "Thành", [[417506, "Triệu Vân", 0, "", 0, 100, 0, 0, 0, 90, 2, 500]]]]
                })
            else:
                # Lần 4: hoàn tất, morale 100, upgrading_time = 0
                return MagicMock(status_code=200, json=lambda: {
                    "ret": 0,
                    "list": [[15230, "Thành", [[417506, "Triệu Vân", 0, "", 0, 100, 0, 0, 0, 100, 0, 500]]]]
                })
        elif "OPT.ashx" in endpoint and (data.get("id") == "47" or "id=47" in endpoint or endpoint == "OPT.ashx"):
            # Nếu gọi API 47 khi đang upgrading_time > 0 (ví dụ api_76_call_count == 1) -> lỗi 40
            if api_76_call_count < 2:
                return MagicMock(status_code=200, json=lambda: {"ret": 40})
            return MagicMock(status_code=200, json=lambda: {"ret": 0})
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    server = FakeServer(step_callback=mock_cb)
    gw = GatewayClient(57, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw)

    steps = []
    success, final_morale, msg = trainer.train_general_morale(
        city_id=15230,
        general_id=417506,
        current_morale=80,
        target_morale=100,
        on_step=lambda cur, tgt: steps.append((cur, tgt)),
    )

    assert success is True
    assert final_morale == 100
    assert "Đã luyện thành công" in msg or "đạt mục tiêu" in msg


def test_train_multiple_generals_tick_scheduler_ten_generals_all_concurrent():
    """Kiểm tra Phương án 2 (Tick Scheduler):
    Luyện 10 võ tướng cùng lúc mà không bị giới hạn 3 luồng.
    Tất cả 10 tướng đều được kích hoạt gọi OPT.ashx?id=47 và hoàn thành đồng loạt.
    """
    server = FakeServer(initial_morale={21936: {1000 + i: 90 for i in range(10)}})
    gw = GatewayClient(53, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    targets = [
        {"city_id": 21936, "general_id": 1000 + i, "current_morale": 90, "name": f"General_{i}"}
        for i in range(10)
    ]

    progress_reports = []
    step_reports = []

    def on_prog(done, total, res):
        progress_reports.append((done, total, res["general_id"]))

    def on_step(gid, cur, tgt, msg):
        step_reports.append((gid, cur, tgt, msg))

    results = trainer.train_multiple_generals(
        targets=targets,
        target_morale=100,
        on_progress=on_prog,
        on_step=on_step,
    )

    # Đảm bảo toàn bộ 10 tướng đều được luyện thành công
    assert len(results) == 10
    assert all(r["success"] for r in results.values())
    for i in range(10):
        gid = 1000 + i
        assert results[gid]["final_morale"] == 100
        assert results[gid]["name"] == f"General_{i}"

    assert len(progress_reports) == 10
    # Đã gọi API 47 cho cả 10 tướng
    opt47_calls = [c for c in server.calls if "OPT.ashx" in c[0]]
    assert len(opt47_calls) == 10
    called_gids = {int(c[1]["lGeneralID"]) for c in opt47_calls}
    assert called_gids == {1000 + i for i in range(10)}


def test_train_multiple_generals_tick_scheduler_with_server_upgrading_time():
    """Kiểm tra Tick Scheduler khi máy chủ trả về upgrading_time > 0 từ Common.ashx?id=76.
    Scheduler đếm ngược và đồng bộ theo từng thành, sau đó hoàn tất khi đạt target.
    """
    # 2 tướng ở thành 21936
    city_data = {
        201: {"morale": 90, "up_t": 2},
        202: {"morale": 90, "up_t": 1},
    }
    opt_calls = []

    def mock_cb(endpoint, data):
        if "Common.ashx" in endpoint and (data.get("id") == "76" or "id=76" in endpoint or endpoint == "Common.ashx"):
            # Trả về danh sách tướng thành 21936
            generals_list = [
                [gid, f"Gen_{gid}", 0, "", 0, 100, 0, 0, 0, d["morale"], d["up_t"], 500]
                for gid, d in city_data.items()
            ]
            # Giả lập thời gian đếm ngược máy chủ trôi qua mỗi lần query
            for d in city_data.values():
                d["up_t"] = max(0, d["up_t"] - 1)
            return MagicMock(status_code=200, json=lambda: {
                "ret": 0,
                "list": [[21936, "Thành", generals_list]]
            })
        elif "OPT.ashx" in endpoint and (data.get("id") == "47" or "id=47" in endpoint or endpoint == "OPT.ashx"):
            gid = int(data.get("lGeneralID", 0))
            opt_calls.append(gid)
            city_data[gid]["morale"] += 10
            city_data[gid]["up_t"] = 0
            return MagicMock(status_code=200, json=lambda: {"ret": 0})
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    server = FakeServer(step_callback=mock_cb)
    gw = GatewayClient(53, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    targets = [
        {"city_id": 21936, "general_id": 201, "current_morale": 90, "name": "Gen_201"},
        {"city_id": 21936, "general_id": 202, "current_morale": 90, "name": "Gen_202"},
    ]

    results = trainer.train_multiple_generals(targets=targets, target_morale=100)
    assert len(results) == 2
    assert results[201]["success"] is True
    assert results[201]["final_morale"] == 100
    assert results[202]["success"] is True
    assert results[202]["final_morale"] == 100
    assert set(opt_calls) == {201, 202}


def test_train_multiple_generals_tick_scheduler_handles_stop_event():
    """Kiểm tra khi stop_event được kích hoạt giữa chừng."""
    stop_event = threading.Event()
    call_count = 0

    def mock_cb(endpoint, data):
        nonlocal call_count
        if "Common.ashx?id=76" in endpoint:
            rows = [[300 + i, f"Gen_{i}", 0, "", 0, 100, 0, 0, 0, 80, 0, 500] for i in range(5)]
            return MagicMock(status_code=200, json=lambda: {"ret": 0, "list": [[100, "Thành", rows]]})
        if "OPT.ashx" in endpoint:
            call_count += 1
            if call_count >= 2:
                stop_event.set()
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    server = FakeServer(step_callback=mock_cb)
    gw = GatewayClient(53, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    targets = [
        {"city_id": 100, "general_id": 300 + i, "current_morale": 80, "name": f"Gen_{i}"}
        for i in range(5)
    ]

    results = trainer.train_multiple_generals(
        targets=targets,
        target_morale=100,
        stop_event=stop_event,
    )

    assert len(results) == 5
    # Ít nhất một số tướng bị dừng
    assert any("dừng" in r["message"].lower() for r in results.values())


def test_train_multiple_generals_with_travel_time_early_march():
    """Kiểm tra tính năng Xuất Quân Sớm Theo Sĩ Khí (travel_time > 0):
    - Tướng có morale 90, target 95, travel_time 300s.
    - API 76 trả về upgrading_time = 120s (120s <= 300s, 90+10=100 >= 95).
    - MoraleTrainer coi tướng là sẵn sàng xuất quân ngay và không chờ hết 120s.
    """
    server = FakeServer(step_callback=lambda ep, d: MagicMock(
        status_code=200,
        json=lambda: {
            "ret": 0,
            "list": [[100, "Thành", [[501, "Triệu Vân", 0, "", 0, 100, 0, 0, 0, 90, 120, 500]]]]
        }
    ))
    gw = GatewayClient(53, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    targets = [{"city_id": 100, "general_id": 501, "current_morale": 90, "name": "Triệu Vân"}]
    results = trainer.train_multiple_generals(
        targets=targets,
        target_morale=95,
        travel_time=300.0,
    )

    assert results[501]["success"] is True
    assert "Sẵn sàng xuất quân" in results[501]["message"]
    # Không cần gọi thêm lệnh OPT 47 nào vì tướng đang đếm ngược và sẽ đủ khi tới ải
    opt_calls = [c for c in server.calls if "OPT.ashx" in c[0]]
    assert len(opt_calls) == 0


def test_adjust_squad_morale_concurrent_trigger_and_anti_ret_40():
    """Kiểm tra adjust_squad_morale:
    - Kích hoạt đồng thời tất cả các tướng thiếu sĩ khí và up_t == 0.
    - Tướng đang có up_t > 0 tuyệt đối KHÔNG được gửi OPT.ashx?id=47 (ngăn lỗi 40).
    - Trả về ready=False và danh sách lý do chờ.
    """
    opt_calls = []

    def mock_cb(ep, d):
        if "OPT.ashx" in ep:
            opt_calls.append(d)
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    server = FakeServer(step_callback=mock_cb)
    gw = GatewayClient(53, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    # 3 tướng:
    # - Tướng 1: 80/95, up_t = 0 -> PHẢI kích hoạt
    # - Tướng 2: 70/95, up_t = 60 -> ĐANG ĐẾM NGƯỢC, CẤM gửi API 47
    # - Tướng 3: 85/95, up_t = 0 -> PHẢI kích hoạt
    class MockGen:
        def __init__(self, gid, name, morale, up_t):
            self.id = gid
            self.name = name
            self.morale = morale
            self.upgrading_time = up_t

    base_gens = {
        101: MockGen(101, "G1", 80, 0),
        102: MockGen(102, "G2", 70, 60),
        103: MockGen(103, "G3", 85, 0),
    }

    logs = []
    ready, wait_reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101, 102, 103],
        target_morale=95,
        base_gens=base_gens,
        on_notify=logs.append,
    )

    assert ready is False
    assert len(wait_reasons) == 3
    # Phải gọi OPT 47 cho đúng tướng 101 và 103 (2 tướng up_t == 0)
    assert len(opt_calls) == 2
    called_gids = {int(c["lGeneralID"]) for c in opt_calls}
    assert called_gids == {101, 103}
    assert 102 not in called_gids  # Tướng 102 đang đếm ngược nên không bị spam lệnh


def test_adjust_squad_morale_resource_shortage_error_15():
    """Kiểm tra xử lý an toàn khi máy chủ báo lỗi 15 (thiếu lương thảo)."""
    server = FakeServer(step_callback=lambda ep, d: MagicMock(
        status_code=200,
        json=lambda: {"ret": 15}
    ))
    gw = GatewayClient(53, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    class MockGen:
        def __init__(self, gid, name, morale, up_t):
            self.id = gid
            self.name = name
            self.morale = morale
            self.upgrading_time = up_t

    base_gens = {201: MockGen(201, "Quan Vũ", 70, 0)}
    logs = []
    ready, wait_reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[201],
        target_morale=95,
        base_gens=base_gens,
        on_notify=logs.append,
    )

    assert ready is False
    assert any("Thiếu tài nguyên" in r for r in wait_reasons)
    assert any("Mã lỗi 15" in l for l in logs)


def test_morale_trainer_fails_safely_when_api76_errors_after_3_retries():
    def bad_cb(endpoint, _data):
        if "Common.ashx?id=76" in endpoint:
            return MagicMock(status_code=200, json=lambda: {"ret": 1})
        return MagicMock(status_code=200, json=lambda: {"ret": 0})

    server = FakeServer(step_callback=bad_cb)
    gw = GatewayClient(57, server, sleep=lambda s: None)
    trainer = MoraleTrainer(gw, poll_interval=0.001)

    ok, final_m, msg = trainer.train_general_morale(
        city_id=15230, general_id=417506, current_morale=75, target_morale=100
    )
    assert ok is False
    assert final_m == 75
    assert "/api/city/pagemytroopslist" in msg
    assert len([c for c in server.calls if "Common.ashx?id=76" in c[0]]) == 3
    assert not any("OPT.ashx?id=47" in c[0] for c in server.calls)

    # adjust_squad_morale với base_gens không tin cậy (morale_reliable=False) cũng không tự fallback về 0/loyalty
    class UnreliableGen:
        id = 417506
        name = "TV"
        morale = 100
        upgrading_time = 0
        morale_reliable = False

    server.calls.clear()
    ready, reasons = trainer.adjust_squad_morale(
        base_id=15230,
        general_ids=[417506],
        target_morale=95,
        base_gens={417506: UnreliableGen()},
    )
    assert ready is False
    assert any("/api/city/pagemytroopslist" in r for r in reasons)
    assert len([c for c in server.calls if "Common.ashx?id=76" in c[0]]) == 3
    assert not any("OPT.ashx?id=47" in c[0] for c in server.calls)


def test_adjust_squad_morale_trains_to_100_while_allowing_march_at_min_morale():
    """ADR-0058: Luôn ưu tiên nâng sĩ khí về 100, nhưng chỉ chặn khi cur_m < min_morale."""
    class MockGen:
        def __init__(self, gid, name, morale, up_t):
            self.id = gid
            self.name = name
            self.morale = morale
            self.upgrading_time = up_t

    def _make_trainer(opt_ret=0):
        opt_calls = []

        def _cb(ep, d):
            if "OPT.ashx" in ep:
                opt_calls.append(dict(d))
            return MagicMock(status_code=200, json=lambda: {"ret": opt_ret})

        srv = FakeServer(step_callback=_cb)
        gw = GatewayClient(53, srv, sleep=lambda s: None)
        return MoraleTrainer(gw, poll_interval=0.001), opt_calls

    # 1. cur_m = 95, min_morale = 95, up_t = 0 -> bấm +5 lên 100 VÀ sẵn sàng xuất quân ngay
    trainer, calls = _make_trainer()
    logs = []
    ready, reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101],
        target_morale=95,
        base_gens={101: MockGen(101, "G1", 95, 0)},
        on_notify=logs.append,
    )
    assert ready is True
    assert reasons == []
    assert len(calls) == 1
    assert calls[0]["lAddPoint"] == "5"

    # 2. cur_m = 90, min_morale = 95, up_t = 0 -> bấm +10 (hướng tới 100, không phải +5) VÀ chờ
    trainer, calls = _make_trainer()
    ready, reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101],
        target_morale=95,
        base_gens={101: MockGen(101, "G1", 90, 0)},
    )
    assert ready is False
    assert len(reasons) == 1
    assert len(calls) == 1
    assert calls[0]["lAddPoint"] == "10"

    # 3. cur_m = 96, min_morale = 95, up_t = 120 -> KHÔNG gọi OPT 47 (chống lỗi 40) VÀ sẵn sàng xuất quân
    trainer, calls = _make_trainer()
    ready, reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101],
        target_morale=95,
        base_gens={101: MockGen(101, "G1", 96, 120)},
    )
    assert ready is True
    assert reasons == []
    assert calls == []

    # 4. cur_m = 95, min_morale = 95, up_t = 0 nhưng OPT 47 lỗi ret=15 -> cảnh báo nhưng vẫn xuất quân
    trainer, calls = _make_trainer(opt_ret=15)
    logs = []
    ready, reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101],
        target_morale=95,
        base_gens={101: MockGen(101, "G1", 95, 0)},
        on_notify=logs.append,
    )
    assert ready is True
    assert reasons == []
    assert len(calls) == 1
    assert any("Mã lỗi 15" in m for m in logs)

    # 5. Đội hỗn hợp: A(95, 0) + B(85, 0), min_morale = 95 -> kích hoạt đồng thời A(+5) và B(+10), trả False vì B
    trainer, calls = _make_trainer()
    ready, reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101, 102],
        target_morale=95,
        base_gens={
            101: MockGen(101, "G1", 95, 0),
            102: MockGen(102, "G2", 85, 0),
        },
    )
    assert ready is False
    assert len(reasons) == 1
    assert {int(c["lGeneralID"]): c["lAddPoint"] for c in calls} == {101: "5", 102: "10"}

    # 6. min_morale = 0, cur_m = 80, up_t = 0 -> vẫn kích hoạt +10 lên 100 và cho xuất quân ngay
    trainer, calls = _make_trainer()
    ready, reasons = trainer.adjust_squad_morale(
        base_id=1001,
        general_ids=[101],
        target_morale=0,
        base_gens={101: MockGen(101, "G1", 80, 0)},
    )
    assert ready is True
    assert reasons == []
    assert len(calls) == 1
    assert calls[0]["lAddPoint"] == "10"



