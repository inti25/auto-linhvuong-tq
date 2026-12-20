"""Unit tests cho linhvuong.generals và các trường mới trong linhvuong.roster."""

import threading
from unittest.mock import MagicMock

import pytest

from linhvuong.generals import (
    EQUIP_MODE_ASSIGN,
    EQUIP_MODE_UNEQUIP,
    MODE_BY_LEVEL,
    MODE_BY_NAME,
    MODE_REMOVE,
    MODE_SEQUENTIAL,
    auto_swap_low_stamina_tacticians,
    classify_item_role,
    collect_reward_targets,
    configure_equipment,
    configure_tacticians,
    equip_general_item,
    fetch_equipment_inventory,
    general_stamina_percent,
    get_item_display_name,
    parse_stamina_threshold,
    reward_all_generals,
    reward_general,
    reward_money_needed,
    set_tactician,
)
from linhvuong.roster import City, General, Roster, fetch_roster


def _make_city(cid: int = 100, name: str = "Thanh1", base_type: str = "Thành") -> City:
    return City(id=cid, name=name, type=base_type, pos_x=10, pos_y=20, level=15)


def _make_gen(
    gid: int,
    name: str,
    role: str,
    city_id: int = 100,
    level: int = 10,
    loyalty: int = 100,
    status: int = 0,
    special_status: int = 0,
    tactician_id: int = 0,
    tactician_name: str = "",
    stamina: int = 100,
    stamina_max: int = 100,
) -> General:
    _ = city_id
    return General(
        id=gid,
        name=name,
        role=role,
        level=level,
        morale=100,
        stamina=stamina,
        stamina_max=stamina_max,
        loyalty=loyalty,
        status=status,
        special_status=special_status,
        tactician_id=tactician_id,
        tactician_name=tactician_name,
    )


class FakeGateway:
    """Fake GatewayClient ghi lại toàn bộ lệnh OPT.ashx & trả về phản hồi cấu hình trước."""

    def __init__(self, handler=None):
        self.calls: list[tuple[str, int, dict]] = []
        self._handler = handler

    def call(self, endpoint: str, op_id: int, payload: dict | None = None, **_kw):
        body = dict(payload or {})
        self.calls.append((endpoint, op_id, body))
        if self._handler:
            return self._handler(endpoint, op_id, body)
        return {"ret": 0, "loyalty": 100}

    def city_list(self):
        resp = self.call("Common.ashx", 29, {})
        c7 = self.call("City.ashx", 7, {"_": ""})
        coords = {}
        if isinstance(c7, dict):
            for it in c7.get("infos") or c7.get("citys") or []:
                if isinstance(it, list) and len(it) > 7:
                    coords[int(it[1])] = (int(it[4]), int(it[5]), int(it[7]), int(it[8]) if len(it) > 8 else 1)
        items = []
        if isinstance(resp, dict):
            for c in resp.get("city") or []:
                cid = int(c[0])
                px, py, lvl, ctype = coords.get(cid, (0, 0, 0, 1))
                items.append({"m_lid": cid, "m_szname": str(c[1]), "m_lx_pos": px, "m_ly_pos": py, "m_llevel": lvl, "m_ltype": ctype})
        return {"ret": 0, "data": {"items": items}}

    def page_official(self, hero_type: int = 2):
        return self.call("Common.ashx", 32, {"type": str(int(hero_type))})

    def page_mytroops_list(self, city_id: int):
        return self.call("Common.ashx", 76, {"cid": str(int(city_id))})

    def optimization(self, action: str, data: dict | None = None, **_kw):
        body = dict(data or {})
        self.calls.append(("Optimization.ashx", action, body))
        if action == "equipment":
            resp = self._handler("Common.ashx", 24, {"lType": str(body.get("type", "1"))}) if self._handler else {"ret": 0, "list": []}
            if isinstance(resp, dict) and "list" in resp and "total" not in resp:
                return {**resp, "total": len(resp["list"]), "pageSize": 50, "revision": [1, 1]}
            return resp
        return self._handler("Optimization.ashx", action, body) if self._handler else {"ret": 0}


def test_roster_parses_loyalty_special_status_and_tactician():
    """fetch_roster trích xuất đúng loyalty, special_status, tactician_id/name."""
    city29_resp = {"ret": 0, "city": [[15230, "ThanhChinh"]]}
    city7_resp = {"ret": 0, "infos": [[1, 15230, "ThanhChinh", 0, 100, 200, 0, 20, 1]]}
    civil_resp = {
        "ret": 0,
        "list": [
            [
                15230,
                "ThanhChinh",
                100,
                200,
                [
                    # id, name, _, _, special_status, status, level, loyalty, stamina, stamina_max
                    [417513, "GiaCatLuong", 100, 100, 1, 0, 35, 92, 100, 100],  # Thái thú, loyalty 92
                    [417514, "QuachGia", 100, 100, 3, 0, 30, 88, 100, 100],     # Mưu sĩ, loyalty 88
                    [417516, "TuanDu", 100, 100, 2, 0, 28, 95, 100, 100],       # Quân sư, loyalty 95
                    [417515, "TuanUc", 100, 100, 0, 0, 25, 100, 100, 100],      # Rảnh rỗi
                ],
            ]
        ],
    }
    martial_resp = {
        "ret": 0,
        "list": [
            [
                15230,
                "ThanhChinh",
                100,
                200,
                [
                    # [4]: special_status, [5]: status, [6]: level, [7]: loyalty, [8]: stamina, [9]: stamina_max
                    [417506, "TrieuVan", 95, 100, 0, 0, 40, 85, 95, 100],
                ],
            ]
        ],
    }
    detail_resp = {
        "ret": 0,
        "list": [
            [
                0,
                "",
                [
                    # [0]: gid, [2]: tactician_id, [3]: tactician_name, [5..7]: army, [9]: morale, [10]: upgrading_time
                    [417506, "TrieuVan", 417514, "QuachGia", 0, 100, 200, 300, 0, 95, 0],
                ],
            ]
        ],
    }

    gw = MagicMock()
    gw.city_list.return_value = {
        "ret": 0,
        "data": {"items": [{"m_lid": 15230, "m_szname": "ThanhChinh", "m_lx_pos": 100, "m_ly_pos": 200, "m_llevel": 20, "m_ltype": 1}]},
    }
    gw.page_official.side_effect = lambda hero_type=2: civil_resp if int(hero_type) == 1 else martial_resp
    gw.page_mytroops_list.return_value = detail_resp
    roster = fetch_roster(gw)

    by_id = {g.id: g for g in roster.generals_of(15230)}
    mayor = by_id[417513]
    assert mayor.loyalty == 92
    assert mayor.special_status == 1
    assert mayor.is_mayor is True
    assert mayor.is_available_tactician is False
    assert mayor.status_text == "Thái thú"

    tac = by_id[417514]
    assert tac.loyalty == 88
    assert tac.special_status == 3
    assert tac.is_tactician is True
    assert tac.is_advisor is False
    assert tac.is_available_tactician is False
    assert tac.status_text == "Mưu sĩ"

    adv = by_id[417516]
    assert adv.loyalty == 95
    assert adv.special_status == 2
    assert adv.is_advisor is True
    assert adv.is_tactician is False
    assert adv.is_available_tactician is False
    assert adv.status_text == "Quân sư"

    free_civ = by_id[417515]
    assert free_civ.is_available_tactician is True
    assert free_civ.status_text == "Rảnh rỗi"

    vo = by_id[417506]
    assert vo.loyalty == 85
    assert vo.tactician_id == 417514
    assert vo.tactician_name == "QuachGia"
    assert vo.morale == 95


def test_reward_money_needed_and_collect_targets():
    assert reward_money_needed(level=10, loyalty=80) == 2000
    assert reward_money_needed(level=10, loyalty=100) == 0
    assert reward_money_needed(level=0, loyalty=50) == 0

    c1 = _make_city(1, "ThanhA")
    camp = _make_city(-5, "TraiB", base_type="Doanh trại")
    g_van_low = _make_gen(11, "VanA", "van", city_id=1, level=15, loyalty=90)   # 10*15*10=1500
    g_van_full = _make_gen(12, "VanB", "van", city_id=1, level=20, loyalty=100)
    g_vo_low = _make_gen(21, "VoA", "vo", city_id=-5, level=25, loyalty=96)     # 4*25*10=1000

    roster = Roster(
        cities=[c1],
        camps=[camp],
        _generals={1: [g_van_low, g_van_full], -5: [g_vo_low]},
    )

    targets = collect_reward_targets(roster)
    assert [t.general.id for t in targets] == [11, 21]
    assert [t.city_id for t in targets] == [1, -5]
    assert sum(t.money_needed for t in targets) == 2500


def test_reward_all_generals_handles_failures_and_stop():
    c1 = _make_city(1, "ThanhA")
    g1 = _make_gen(11, "VanA", "van", city_id=1, level=10, loyalty=90)  # 1000
    g2 = _make_gen(12, "VoB", "vo", city_id=1, level=20, loyalty=95)    # 1000 (sẽ fail)
    g3 = _make_gen(13, "VoC", "vo", city_id=1, level=10, loyalty=80)    # 2000 (không chạy nếu stop)
    roster = Roster(cities=[c1], camps=[], _generals={1: [g1, g2, g3]})

    stop = threading.Event()

    def _handler(_ep, _id, body):
        if body["lGeneralID"] == "12":
            stop.set()
            return {"ret": -2}
        return {"ret": 0, "loyalty": 100}

    gw = FakeGateway(_handler)
    logs: list[str] = []
    summary = reward_all_generals(gw, roster=roster, stop_event=stop, on_log=logs.append)

    assert summary.total == 3
    assert summary.success == 1
    assert summary.failed == 1
    assert summary.stopped is True
    assert summary.total_gold_spent == 1000
    assert len(gw.calls) == 2
    assert gw.calls[0] == ("OPT.ashx", 46, {"lCityID": "1", "lGeneralID": "11", "lMoney": "1000", "_": ""})


def test_set_tactician_assign_remove_and_error_mapping():
    def _handler(_ep, _id, body):
        if body["lFollowGeneralID"] == "999":
            return {"ret": 10023}
        return {"ret": 0}

    gw = FakeGateway(_handler)
    ok, ret, msg = set_tactician(gw, city_id=100, civilian_id=10, military_id=20, remove=False)
    assert (ok, ret) == (True, 0)
    assert gw.calls[-1] == (
        "OPT.ashx",
        5,
        {"lGeneralID": "10", "lType": "3", "lFollowGeneralID": "20", "lCityID": "100", "_": ""},
    )

    ok2, ret2, _ = set_tactician(gw, city_id=100, civilian_id=10, remove=True)
    assert (ok2, ret2) == (True, 0)
    assert gw.calls[-1][2]["lType"] == "0"
    assert gw.calls[-1][2]["lFollowGeneralID"] == "0"

    ok3, ret3, msg3 = set_tactician(gw, city_id=100, civilian_id=10, military_id=999, remove=False)
    assert (ok3, ret3) == (False, 10023)
    assert "Không cùng thành" in msg3


def test_configure_tacticians_by_level_same_city_only():
    """MODE_BY_LEVEL ghép cặp cao->thấp trong từng thành, bỏ qua Thái thú và Văn quan bận."""
    c1 = _make_city(100, "ThanhA")
    c2 = _make_city(200, "ThanhB")
    # Thành A: 2 Võ (lv 30, lv 50), 1 Thái thú (lv 99), 1 bận (lv 90), 2 Văn rảnh (lv 45, lv 20)
    vo_a1 = _make_gen(1, "VoA1", "vo", city_id=100, level=30)
    vo_a2 = _make_gen(2, "VoA2", "vo", city_id=100, level=50)
    van_mayor = _make_gen(10, "ThaiThuA", "van", city_id=100, level=99, status=0, special_status=1)
    van_busy = _make_gen(11, "VanBanA", "van", city_id=100, level=90, status=2, special_status=0)
    van_a1 = _make_gen(12, "VanA1", "van", city_id=100, level=20)
    van_a2 = _make_gen(13, "VanA2", "van", city_id=100, level=45)

    # Thành B: 1 Võ (lv 60), KHÔNG có Văn quan rảnh ở B (chỉ có Thái thú)
    vo_b1 = _make_gen(3, "VoB1", "vo", city_id=200, level=60)
    van_b_mayor = _make_gen(20, "ThaiThuB", "van", city_id=200, level=80, status=0, special_status=1)

    roster = Roster(
        cities=[c1, c2],
        camps=[],
        _generals={
            100: [vo_a1, vo_a2, van_mayor, van_busy, van_a1, van_a2],
            200: [vo_b1, van_b_mayor],
        },
    )

    gw = FakeGateway()
    summary = configure_tacticians(
        gw,
        roster,
        selected_general_ids=[1, 2, 3],
        mode=MODE_BY_LEVEL,
        reassign_existing=False,
    )

    assert summary.assigned == 2
    assert summary.no_available_civilian == 1
    assert summary.failed == 0
    # Cặp 1: Võ cao nhất (VoA2 id=2 lv=50) <-> Văn cao nhất (VanA2 id=13 lv=45)
    # Cặp 2: Võ kế (VoA1 id=1 lv=30) <-> Văn kế (VanA1 id=12 lv=20)
    assign_pairs = [(c[2]["lCityID"], c[2]["lGeneralID"], c[2]["lFollowGeneralID"]) for c in gw.calls]
    assert assign_pairs == [("100", "13", "2"), ("100", "12", "1")]


def test_configure_tacticians_by_name_with_by_level_fallback():
    """MODE_BY_NAME match tên trước, còn lại fallback cao->thấp."""
    c1 = _make_city(100, "ThanhA")
    vo_tri_10 = _make_gen(1, "TrungTen", "vo", city_id=100, level=10)
    vo_other_50 = _make_gen(2, "LaBo", "vo", city_id=100, level=50)
    van_tri_5 = _make_gen(10, " TrungTen ", "van", city_id=100, level=5)
    van_high_40 = _make_gen(11, "GiaCat", "van", city_id=100, level=40)

    roster = Roster(cities=[c1], camps=[], _generals={100: [vo_tri_10, vo_other_50, van_tri_5, van_high_40]})
    gw = FakeGateway()
    summary = configure_tacticians(gw, roster, [1, 2], mode=MODE_BY_NAME)

    assert summary.assigned == 2
    assert summary.name_matched == 1
    assert summary.fallback_assigned == 1
    pairs = {(c[2]["lGeneralID"], c[2]["lFollowGeneralID"]) for c in gw.calls}
    assert pairs == {("10", "1"), ("11", "2")}


def test_configure_tacticians_reassign_checkbox_off_vs_on_and_excludes_mayor():
    """Kiểm tra checkbox 'Đổi mưu sĩ' tắt vs bật."""
    c1 = _make_city(100, "ThanhA")
    # Vo1 (lv 50) đã có VanOld (id=11, lv=20), được chọn
    # Vo2 (lv 30) chưa có MS, được chọn
    # Vo3 (lv 60) đang bận (status=1), đã có VanBusy (id=12), được chọn -> PHẢI BỎ QUA
    # Vo4 (lv 70) không được chọn, đang có VanUnselected (id=13) -> KHÔNG ĐƯỢC ĐỤNG VÀO
    # ThaiThu (id=14, special_status=1, status=0, lv=99) -> PHẢI LOẠI TRỪ
    # VanNew (id=15, lv=40, status=0, special_status=0) -> Khả dụng
    vo1 = _make_gen(1, "Vo1", "vo", city_id=100, level=50, tactician_id=11, tactician_name="VanOld")
    vo2 = _make_gen(2, "Vo2", "vo", city_id=100, level=30)
    vo3_busy = _make_gen(3, "Vo3Busy", "vo", city_id=100, level=60, status=1, tactician_id=12, tactician_name="VanBusy")
    vo4_unselected = _make_gen(4, "Vo4Other", "vo", city_id=100, level=70, tactician_id=13, tactician_name="VanOther")

    van_old = _make_gen(11, "VanOld", "van", city_id=100, level=20, special_status=3)
    van_busy_tac = _make_gen(12, "VanBusy", "van", city_id=100, level=80, special_status=3)
    van_unselected_tac = _make_gen(13, "VanOther", "van", city_id=100, level=85, special_status=3)
    van_mayor = _make_gen(14, "ThaiThu", "van", city_id=100, level=99, status=0, special_status=1)
    van_advisor = _make_gen(16, "QuanSu", "van", city_id=100, level=98, status=0, special_status=2)
    van_new = _make_gen(15, "VanNew", "van", city_id=100, level=40, status=0, special_status=0)

    roster = Roster(
        cities=[c1],
        camps=[],
        _generals={100: [vo1, vo2, vo3_busy, vo4_unselected, van_old, van_busy_tac, van_unselected_tac, van_mayor, van_advisor, van_new]},
    )

    # Case 1: reassign_existing=False -> giữ nguyên Vo1, chỉ gán cho Vo2
    gw_keep = FakeGateway()
    sum_keep = configure_tacticians(gw_keep, roster, [1, 2, 3], mode=MODE_BY_LEVEL, reassign_existing=False)
    assert sum_keep.skipped_has_tactician == 1
    assert sum_keep.skipped_busy == 1
    assert sum_keep.assigned == 1
    assert sum_keep.removed == 0
    assert gw_keep.calls == [
        ("OPT.ashx", 5, {"lGeneralID": "15", "lType": "3", "lFollowGeneralID": "2", "lCityID": "100", "_": ""})
    ]

    # Case 2: reassign_existing=True -> tháo VanOld khỏi Vo1, gộp pool {VanNew(40), VanOld(20)},
    # bỏ qua Vo3Busy & không đụng Vo4Other & loại trừ ThaiThu -> ghép Vo1(50)<->VanNew(40), Vo2(30)<->VanOld(20)
    gw_swap = FakeGateway()
    sum_swap = configure_tacticians(gw_swap, roster, [1, 2, 3], mode=MODE_BY_LEVEL, reassign_existing=True)
    assert sum_swap.removed == 1
    assert sum_swap.assigned == 2
    assert sum_swap.skipped_busy == 1
    assert [(c[2]["lType"], c[2]["lGeneralID"], c[2]["lFollowGeneralID"]) for c in gw_swap.calls] == [
        ("0", "11", "0"),  # Tháo VanOld
        ("3", "15", "1"),  # Vo1 (50) <-> VanNew (40)
        ("3", "11", "2"),  # Vo2 (30) <-> VanOld (20)
    ]


def test_configure_tacticians_remove_sequential_and_camp_warning():
    camp = _make_city(-10, "TienDon", base_type="Doanh trại")
    vo1 = _make_gen(1, "Vo1", "vo", city_id=-10, level=10, tactician_id=10, tactician_name="Van1")
    vo2 = _make_gen(2, "Vo2", "vo", city_id=-10, level=20)
    van1 = _make_gen(10, "Van1", "van", city_id=-10, level=15)
    roster = Roster(cities=[], camps=[camp], _generals={-10: [vo1, vo2, van1]})

    # Sequential mode on camp
    gw_seq = FakeGateway()
    logs: list[str] = []
    sum_seq = configure_tacticians(gw_seq, roster, [2], mode=MODE_SEQUENTIAL, on_log=logs.append)
    assert sum_seq.assigned == 1
    assert any("Doanh trại" in line for line in logs)

    # Remove mode
    gw_rem = FakeGateway()
    sum_rem = configure_tacticians(gw_rem, roster, [1, 2], mode=MODE_REMOVE)
    assert sum_rem.removed == 1
    assert sum_rem.no_tactician_to_remove == 1
    assert gw_rem.calls == [
        ("OPT.ashx", 5, {"lGeneralID": "10", "lType": "0", "lFollowGeneralID": "0", "lCityID": "-10", "_": ""})
    ]


def test_classify_item_role_and_fetch_equipment_inventory():
    """Phân hệ đúng đồ Võ (x1xx) / đồ Văn (x2xx), tách stack, cấp 0-based row[7]+1 và sắp xếp Cao -> Thấp."""
    assert classify_item_role(1135) == "vo"
    assert classify_item_role(4112) == "vo"
    assert classify_item_role(1220) == "van"
    assert classify_item_role(2217) == "van"
    assert classify_item_role(4216) == "van"
    assert classify_item_role(999) is None

    def _handler(_ep, _oid, body):
        lt = body.get("lType")
        if lt == "1":  # Mũ
            return {
                "ret": 0,
                "list": [
                    # [0]=id, [1]=qty, [2]=type_id, ..., [7]=level(0-based), [8]=gen_id, [9]=gen_name
                    [101, 2, 1104, 0, 0, 0, 0, 0, 0, ""],       # 2x Mũ võ Lv.1 (row[7]=0) trong kho
                    [105, 1, 1106, 0, 0, 0, 0, 1, 0, ""],       # 1x Mũ võ Lv.2 (row[7]=1) trong kho
                    [102, 1, 1135, 0, 0, 0, 0, 9, 0, ""],       # Mũ võ Lv.10 (row[7]=9) trong kho
                    [103, 1, 1120, 0, 0, 0, 0, 9, 0, ""],       # Mũ võ Lv.10 type thấp hơn 1135
                    [104, 1, 1220, 0, 0, 0, 0, 7, 10, "VanA"],   # Mũ văn Lv.8 (row[7]=7) đang mặc bởi ID 10
                ],
            }
        if lt == "2":  # Vũ khí
            return {
                "ret": 0,
                "list": [
                    [201, 1, 2217, 0, 0, 0, 0, 11, 0, ""],      # Quạt văn Lv.12 (row[7]=11)
                    [202, 1, 2142, 0, 0, 0, 0, 8, 0, ""],       # Phương thiên kích Lv.9 (row[7]=8)
                ],
            }
        if lt == "3":  # Giáp
            return {
                "ret": 0,
                "list": [
                    [301, 1, 3133, 0, 0, 0, 0, 14, 0, ""],      # Giáp võ Lv.15 (row[7]=14)
                ],
            }
        return {"ret": 0, "list": []}

    gw = FakeGateway(_handler)
    inv = fetch_equipment_inventory(gw)

    vo_helms = inv.free_items[("vo", 1)]
    assert [it.item_id for it in vo_helms] == [102, 103, 105, 101, 101]
    assert [it.level for it in vo_helms] == [10, 10, 2, 1, 1]
    assert [it.item_type_id for it in vo_helms] == [1135, 1120, 1106, 1104, 1104]
    assert inv.count_free("vo", 2) == 1
    assert inv.free_items[("vo", 2)][0].level == 9
    assert inv.count_free("van", 2) == 1
    assert inv.free_items[("van", 2)][0].level == 12
    assert inv.free_items[("vo", 3)][0].level == 15
    assert inv.equipped_by_general[10][1].item_id == 104
    assert inv.equipped_by_general[10][1].short_label == "Vũ Hầu Luân Cân (Lv.8)"


def test_configure_equipment_priority_role_separation_and_upgrade():
    """Võ/Văn tách hệ riêng, ưu tiên cấp tướng Cao -> Thấp, nâng cấp và hoàn trả đồ cũ về pool."""
    c1 = _make_city(100, "ThanhA")
    vo_high = _make_gen(1, "VoHigh", "vo", city_id=100, level=60)
    vo_low = _make_gen(2, "VoLow", "vo", city_id=100, level=25)
    vo_busy = _make_gen(3, "VoBusy", "vo", city_id=100, level=95, status=1)
    van_high = _make_gen(4, "VanHigh", "van", city_id=100, level=50)
    van_low = _make_gen(5, "VanLow", "van", city_id=100, level=15)

    roster = Roster(cities=[c1], camps=[], _generals={100: [vo_low, vo_high, vo_busy, van_low, van_high]})

    def _handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24:
            lt = body["lType"]
            if lt == "1":  # Mũ: VoHigh đang mặc 1104 Lv.1 (row[7]=0); kho có 1135 Lv.10 (row[7]=9) + Mũ văn 1220 Lv.7 & 1205 Lv.2
                return {
                    "ret": 0,
                    "list": [
                        [1001, 1, 1104, 0, 0, 0, 0, 0, 1, "VoHigh"],
                        [1002, 1, 1135, 0, 0, 0, 0, 9, 0, ""],
                        [1003, 1, 1220, 0, 0, 0, 0, 6, 0, ""],
                        [1004, 1, 1205, 0, 0, 0, 0, 1, 0, ""],
                    ],
                }
            if lt == "2":  # Vũ khí: 1 stack x2 món 2109 Lv.1 (row[7]=0) + 1 kích 2142 Lv.5 (row[7]=4)
                return {
                    "ret": 0,
                    "list": [
                        [2001, 2, 2109, 0, 0, 0, 0, 0, 0, ""],
                        [2002, 1, 2142, 0, 0, 0, 0, 4, 0, ""],
                    ],
                }
            return {"ret": 0, "list": []}
        return {"ret": 0}

    gw = FakeGateway(_handler)
    summary = configure_equipment(
        gw,
        roster,
        selected_general_ids=[1, 2, 3, 4, 5],
        mode=EQUIP_MODE_ASSIGN,
        reassign_existing=False,
    )

    assert summary.skipped_busy == 1
    assert summary.failed == 0

    opt_calls = [
        (int(body["lGeneralID"]), int(body["lEquipType"]), int(body["lEquipID"]))
        for ep, oid, body in gw.calls
        if ep == "OPT.ashx" and oid == 58
    ]
    # Kiểm tra thứ tự ưu tiên theo từng nhóm: VoHigh(1) mặc trước VoLow(2), VanHigh(4) mặc trước VanLow(5)
    assert opt_calls == [
        (1, 1, 1002),  # VoHigh nâng cấp Mũ 1135 (Lv.10), hoàn 1001 về pool
        (1, 2, 2002),  # VoHigh lấy Vũ khí 2142 (Lv.5)
        (2, 1, 1001),  # VoLow được hưởng Mũ 1104 (Lv.1) vừa hoàn lại từ VoHigh!
        (2, 2, 2001),  # VoLow lấy Vũ khí 2109 (Lv.1)
        (4, 1, 1003),  # VanHigh lấy Mũ Văn 1220 (Lv.7)
        (5, 1, 1004),  # VanLow lấy Mũ Văn 1205 (Lv.2)
    ]


def test_configure_equipment_reassign_existing_and_unequip_mode():
    """Checkbox Đổi trang bị thu hồi đồ về kho chia lại Cao->Thấp; Tháo trang bị gọi lEquipID=0."""
    c1 = _make_city(100, "ThanhA")
    vo_high = _make_gen(1, "VoHigh", "vo", city_id=100, level=80)
    vo_low = _make_gen(2, "VoLow", "vo", city_id=100, level=20)
    van_busy = _make_gen(3, "VanBusy", "van", city_id=100, level=60, status=2)
    roster = Roster(cities=[c1], camps=[], _generals={100: [vo_low, vo_high, van_busy]})

    def _mock_calls(_ep, oid, body):
        if _ep == "Common.ashx" and oid == 24:
            if body["lType"] == "2":
                return {
                    "ret": 0,
                    "list": [
                        [301, 1, 2109, 0, 0, 0, 0, 0, 1, "VoHigh"],   # Tướng cao đang mặc cùi (Lv.1 = row[7]=0)
                        [302, 1, 2142, 0, 0, 0, 0, 11, 2, "VoLow"],   # Tướng thấp đang mặc xịn (Lv.12 = row[7]=11)
                        [303, 1, 2217, 0, 0, 0, 0, 8, 3, "VanBusy"],  # Tướng bận không được đụng
                    ],
                }
            return {"ret": 0, "list": []}
        return {"ret": 0}

    # 1. Không bật Đổi trang bị -> không tháo, kho không có đồ -> 0 thay đổi
    gw_keep = FakeGateway(_mock_calls)
    sum_keep = configure_equipment(gw_keep, roster, [1, 2, 3], mode=EQUIP_MODE_ASSIGN, reassign_existing=False)
    assert sum_keep.skipped_busy == 1
    assert sum_keep.equipped == 0
    assert sum_keep.unequipped == 0

    # 2. Bật Đổi trang bị -> tháo 301 (của VoHigh) & 302 (của VoLow), chia lại 302 cho VoHigh, 301 cho VoLow
    gw_swap = FakeGateway(_mock_calls)
    sum_swap = configure_equipment(gw_swap, roster, [1, 2, 3], mode=EQUIP_MODE_ASSIGN, reassign_existing=True)
    assert sum_swap.skipped_busy == 1
    assert sum_swap.unequipped == 2
    assert sum_swap.equipped == 2
    swap_ops = [
        (int(body["lGeneralID"]), int(body["lEquipType"]), int(body["lEquipID"]))
        for ep, oid, body in gw_swap.calls
        if ep == "OPT.ashx" and oid == 58
    ]
    assert swap_ops == [
        (1, 2, 0),    # Tháo của VoHigh
        (2, 2, 0),    # Tháo của VoLow
        (1, 2, 302),  # VoHigh nhận 2142 (Lv.12)
        (2, 2, 301),  # VoLow nhận 2109 (Lv.1)
    ]

    # 3. Chế độ Tháo trang bị -> chỉ tháo tướng rảnh được chọn
    gw_unequip = FakeGateway(_mock_calls)
    sum_un = configure_equipment(gw_unequip, roster, [1, 2, 3], mode=EQUIP_MODE_UNEQUIP)
    assert sum_un.skipped_busy == 1
    assert sum_un.unequipped == 2
    assert [
        (int(body["lGeneralID"]), int(body["lEquipID"]))
        for ep, oid, body in gw_unequip.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [(1, 0), (2, 0)]


def test_configure_equipment_stacked_item_split_and_failed_item_eviction():
    """Làm mới item_id mới khi mặc stack > 1 và loại bỏ món lỗi khỏi pool để không lặp lỗi."""
    # Kiểm tra các mã đã bổ sung từ Dipan.SanGuo.Config.js (Arm)
    assert get_item_display_name(1103) == "Quang Vinh Đầu Khôi"
    assert get_item_display_name(2101) == "Mai Hoa Lượng Ngân Thương"
    assert get_item_display_name(2205) == "Tinh Cương Phiến"
    assert get_item_display_name(3208) == "Cẩm Tú Châu Bào"
    assert get_item_display_name(4120) == "Tường Thụy Kim Ngưu"
    assert get_item_display_name(4213) == "Bạch Thạch"

    # 1. Server tách item_id mới cho phần dư khi mặc trang bị stack > 1
    c1 = _make_city(100, "ThanhA")
    vo1 = _make_gen(1, "Vo1", "vo", city_id=100, level=90)
    vo2 = _make_gen(2, "Vo2", "vo", city_id=100, level=80)
    vo3 = _make_gen(3, "Vo3", "vo", city_id=100, level=70)
    roster = Roster(cities=[c1], camps=[], _generals={100: [vo3, vo1, vo2]})

    helm_rows = [[16950692, 3, 1113, 30, 0, 0, 15, 0, 0, ""]]

    def _stacked_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24:
            if body["lType"] == "1":
                return {"ret": 0, "list": [list(r) for r in helm_rows]}
            return {"ret": 0, "list": []}
        if ep == "OPT.ashx" and oid == 58:
            gid = int(body["lGeneralID"])
            eid = int(body["lEquipID"])
            for idx, r in enumerate(list(helm_rows)):
                if r[0] == eid and r[8] == 0:
                    qty = r[1]
                    helm_rows[idx] = [eid, 1, 1113, 30, 0, 0, 15, 0, gid, f"Vo{gid}"]
                    if qty > 1:
                        next_id = 16939353 if eid == 16950692 else 16900001
                        helm_rows.append([next_id, qty - 1, 1113, 30, 0, 0, 15, 0, 0, ""])
                    return {"ret": 0}
            return {"ret": 1}
        return {"ret": 0}

    gw = FakeGateway(_stacked_handler)
    summary = configure_equipment(gw, roster, [1, 2, 3], mode=EQUIP_MODE_ASSIGN, reassign_existing=False)
    assert summary.equipped == 3
    assert summary.failed == 0
    assert [
        (int(body["lGeneralID"]), int(body["lEquipType"]), int(body["lEquipID"]))
        for ep, oid, body in gw.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (1, 1, 16950692),
        (2, 1, 16939353),
        (3, 1, 16900001),
    ]

    # 2. Ứng viên ở đầu pool lỗi (ret=1) phải bị loại sạch để tướng sau lấy món hợp lệ đứng sau
    vo_a = _make_gen(11, "VoA", "vo", city_id=100, level=60)
    vo_b = _make_gen(12, "VoB", "vo", city_id=100, level=50)
    roster_err = Roster(cities=[c1], camps=[], _generals={100: [vo_b, vo_a]})

    def _error_eviction_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24:
            if body["lType"] == "2":
                return {
                    "ret": 0,
                    "list": [
                        [9001, 2, 2115, 0, 19, 7, 0, 0, 0, ""],
                        [9002, 1, 2101, 0, 2, 0, 0, 0, 0, ""],
                    ],
                }
            return {"ret": 0, "list": []}
        if ep == "OPT.ashx" and oid == 58:
            if int(body["lEquipID"]) == 9001:
                return {"ret": 1}
            return {"ret": 0}
        return {"ret": 0}

    gw_err = FakeGateway(_error_eviction_handler)
    sum_err = configure_equipment(gw_err, roster_err, [11, 12], mode=EQUIP_MODE_ASSIGN)
    assert sum_err.failed == 1
    assert sum_err.equipped == 1
    assert [
        (int(body["lGeneralID"]), int(body["lEquipType"]), int(body["lEquipID"]))
        for ep, oid, body in gw_err.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (11, 2, 9001),
        (12, 2, 9002),
    ]


def test_configure_equipment_smart_civil_mayor_tactician_idle_priority():
    """Thái thú ưu tiên đồ Nội chính > 0; đồ Nội chính = 0 nhường Mưu sĩ đang biên chế -> Nhàn rỗi -> Vét Thái thú."""
    c1 = _make_city(100, "ThanhA")
    vo_gen = General(
        id=1,
        name="VoMaster",
        role="vo",
        level=120,
        morale=100,
        stamina=100,
        stamina_max=100,
        tactician_id=13,
        tactician_name="MuuSiTheoTuong",
    )
    mayor = General(
        id=10,
        name="ThaiThu",
        role="van",
        level=200,
        morale=100,
        stamina=100,
        stamina_max=100,
        special_status=1,
    )
    tactician = General(
        id=11,
        name="MuuSi",
        role="van",
        level=100,
        morale=100,
        stamina=100,
        stamina_max=100,
        special_status=3,
    )
    # Văn quan biên chế được nhận diện qua active_tactician_ids() dù special_status=0
    tactician_via_vo = General(
        id=13,
        name="MuuSiTheoTuong",
        role="van",
        level=95,
        morale=100,
        stamina=100,
        stamina_max=100,
        special_status=0,
    )
    idle_van = General(
        id=12,
        name="NhanRoi",
        role="van",
        level=150,
        morale=100,
        stamina=100,
        stamina_max=100,
        special_status=0,
    )

    assert tactician.is_tactician is True
    assert tactician.status_text == "Mưu sĩ"

    roster = Roster(
        cities=[c1],
        camps=[],
        _generals={100: [idle_van, tactician, mayor]},
    )

    def _civil_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24:
            lt = body["lType"]
            if lt == "1":
                return {
                    "ret": 0,
                    "list": [
                        [1001, 1, 1220, 60, 10, 27, 0, 0, 0, ""],   # 武侯纶巾 (Nội chính = 0)
                        [1002, 1, 1207, 20, 0, 0, 14, 0, 0, ""],   # 状元冠 (Nội chính = 14)
                    ],
                }
            if lt == "2":
                return {
                    "ret": 0,
                    "list": [
                        [2000, 1, 2218, 0, 16, 30, 0, 0, 10, "ThaiThu"],  # 智多星羽扇 (Nội chính = 0)
                        [2001, 1, 2217, 0, 26, 0, 20, 0, 0, ""],           # 文曲星羽扇 (Nội chính = 20)
                    ],
                }
            if lt == "4":
                return {
                    "ret": 0,
                    "list": [
                        [4001, 1, 4213, 0, 3, 15, 0, 0, 0, ""],   # 白石 (Nội chính = 0)
                        [4002, 1, 4205, 0, 0, 10, 0, 0, 0, ""],   # 快航 (Nội chính = 0)
                    ],
                }
            return {"ret": 0, "list": []}
        return {"ret": 0}

    gw = FakeGateway(_civil_handler)
    summary = configure_equipment(
        gw,
        roster,
        [10, 11, 12],
        mode=EQUIP_MODE_ASSIGN,
        reassign_existing=False,
    )
    assert summary.equipped == 6
    assert summary.failed == 0
    assert [
        (int(body["lGeneralID"]), int(body["lEquipType"]), int(body["lEquipID"]))
        for ep, oid, body in gw.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (10, 1, 1002),  # Thái thú chọn 1207 (Nội chính = 14), nhường 1220
        (10, 2, 2001),  # Thái thú nâng cấp từ 2218 -> 2217 (Nội chính = 20), trả 2000 về kho
        (11, 1, 1001),  # Mưu sĩ (Lv.100) nhận 1220 trước Văn nhàn rỗi (Lv.150)
        (11, 2, 2000),  # Mưu sĩ nhận lại 2218 từ Thái thú
        (11, 4, 4001),  # Mưu sĩ nhận ngựa 白石 (4213)
        (12, 4, 4002),  # Văn nhàn rỗi nhận ngựa 快航 (4205)
    ]

    # Kiểm tra vòng vét cuối cho Thái thú + nhận diện Mưu sĩ qua active_tactician_ids()
    roster_sweep = Roster(
        cities=[c1],
        camps=[],
        _generals={100: [vo_gen, idle_van, tactician_via_vo, tactician, mayor]},
    )
    assert roster_sweep.active_tactician_ids() == {13}

    def _sweep_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24 and body["lType"] == "4":
            return {
                "ret": 0,
                "list": [
                    [4001, 1, 4213, 0, 3, 15, 0, 0, 0, ""],
                    [4002, 1, 4205, 0, 0, 10, 0, 0, 0, ""],
                    [4003, 1, 4201, 0, 0, 2, 0, 0, 0, ""],   # 松风 dư thứ 3 -> vét cho Thái thú ở cuối
                    [4004, 1, 4202, 0, 0, 4, 0, 0, 0, ""],   # 飞镰 -> nhường cho Nhàn rỗi trước Thái thú
                ],
            }
        return {"ret": 0, "list": []}

    gw_sweep = FakeGateway(_sweep_handler)
    sum_sweep = configure_equipment(
        gw_sweep,
        roster_sweep,
        [10, 11, 12, 13],
        mode=EQUIP_MODE_ASSIGN,
    )
    assert sum_sweep.equipped == 4
    assert [
        (int(body["lGeneralID"]), int(body["lEquipType"]), int(body["lEquipID"]))
        for ep, oid, body in gw_sweep.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (11, 4, 4001),  # Mưu sĩ Lv.100 lấy 白石 (4213)
        (13, 4, 4002),  # Mưu sĩ biên chế Lv.95 lấy 快航 (4205)
        (12, 4, 4004),  # Văn nhàn rỗi Lv.150 lấy 飞镰 (4202)
        (10, 4, 4003),  # Thái thú Lv.200 vét ô trống cuối cùng bằng 松风 (4201)
    ]


def test_auto_swap_low_stamina_tacticians_priority_filters_and_unassigned():
    """Đổi Mưu sĩ < ngưỡng và gán tướng chưa có MS theo cấp cao -> thấp, loại trừ Thái thú/bận/đang biên chế/thấp TL."""
    assert parse_stamina_threshold("30") == 30.0
    assert parse_stamina_threshold("-5") == 0.0
    assert parse_stamina_threshold("150") == 100.0
    assert parse_stamina_threshold("abc", 30.0) == 30.0

    c1 = _make_city(100, "ThanhA")
    c2 = _make_city(200, "ThanhB")
    # Võ tướng trong thành 100:
    vo_high = _make_gen(1, "VoHigh", "vo", city_id=100, level=80, tactician_id=11, tactician_name="MSLow1")
    vo_mid_unassigned = _make_gen(2, "VoUnassigned", "vo", city_id=100, level=60, tactician_id=0)
    vo_low_healthy = _make_gen(3, "VoHealthy", "vo", city_id=100, level=40, tactician_id=12, tactician_name="MSHealthy")
    vo_zero_max = _make_gen(4, "VoZeroMax", "vo", city_id=100, level=35, tactician_id=13, tactician_name="MSZeroMax")
    vo_busy = _make_gen(5, "VoBusy", "vo", city_id=100, level=90, status=16, tactician_id=14, tactician_name="MSBusy")
    vo_other_unselected = _make_gen(6, "VoOther", "vo", city_id=100, level=50, tactician_id=15, tactician_name="MSViaActive")

    # Mưu sĩ hiện tại + Văn quan ứng viên tại thành 100:
    ms_low1 = _make_gen(11, "MSLow1", "van", city_id=100, level=70, special_status=2, stamina=29, stamina_max=100)  # 29% < 30%
    ms_healthy = _make_gen(12, "MSHealthy", "van", city_id=100, level=50, special_status=2, stamina=30, stamina_max=100)  # đúng 30% -> giữ
    ms_zero_max = _make_gen(13, "MSZeroMax", "van", city_id=100, level=40, special_status=2, stamina=0, stamina_max=0)  # stamina_max=0 -> 100%
    ms_busy = _make_gen(14, "MSBusy", "van", city_id=100, level=50, special_status=2, stamina=10, stamina_max=100)
    # special_status=0 nhưng đang được VoOther biên chế -> active_tactician_ids() phải loại trừ
    ms_via_active = _make_gen(15, "MSViaActive", "van", city_id=100, level=99, special_status=0, stamina=100, stamina_max=100)

    van_mayor = _make_gen(20, "ThaiThu", "van", city_id=100, level=99, special_status=1, stamina=100, stamina_max=100)
    van_busy = _make_gen(21, "VanBan", "van", city_id=100, level=98, status=2, special_status=0, stamina=100, stamina_max=100)
    van_low_stam = _make_gen(22, "VanYeu", "van", city_id=100, level=95, special_status=0, stamina=25, stamina_max=100)
    van_ok_high = _make_gen(23, "VanCao", "van", city_id=100, level=85, special_status=0, stamina=40, stamina_max=100)
    van_ok_mid = _make_gen(24, "VanTrung", "van", city_id=100, level=55, special_status=0, stamina=90, stamina_max=100)
    van_other_city = _make_gen(30, "VanThanhKhac", "van", city_id=200, level=99, special_status=0, stamina=100, stamina_max=100)

    assert general_stamina_percent(ms_zero_max) == 100.0
    assert general_stamina_percent(ms_low1) == 29.0

    roster = Roster(
        cities=[c1, c2],
        camps=[],
        _generals={
            100: [
                vo_high, vo_mid_unassigned, vo_low_healthy, vo_zero_max, vo_busy, vo_other_unselected,
                ms_low1, ms_healthy, ms_zero_max, ms_busy, ms_via_active,
                van_mayor, van_busy, van_low_stam, van_ok_high, van_ok_mid,
            ],
            200: [van_other_city],
        },
    )
    gw = FakeGateway()
    logs: list[str] = []
    summary = auto_swap_low_stamina_tacticians(
        gw, roster, base_id=100, general_ids=[1, 2, 3, 4, 5], min_stamina_pct=30.0, on_log=logs.append
    )

    assert summary.checked == 5
    assert summary.swapped == 1
    assert summary.assigned == 1
    assert summary.kept_healthy == 2
    assert summary.skipped_busy == 1
    assert summary.no_replacement == 0
    assert summary.failed == 0
    # VoHigh (lv80) lấy VanCao (lv85); VoUnassigned (lv60) lấy VanTrung (lv55)
    assert [(c[2]["lType"], c[2]["lGeneralID"], c[2]["lFollowGeneralID"], c[2]["lCityID"]) for c in gw.calls] == [
        ("0", "11", "0", "100"),
        ("3", "23", "1", "100"),
        ("3", "24", "2", "100"),
    ]


def test_auto_swap_low_stamina_tacticians_no_replacement_keeps_existing():
    """Khi không có Văn quan cùng thành đạt ngưỡng, tuyệt đối không tháo Mưu sĩ hiện tại."""
    c1 = _make_city(100, "ThanhA")
    vo = _make_gen(1, "Vo1", "vo", city_id=100, level=80, tactician_id=11, tactician_name="MSYeu")
    ms_low = _make_gen(11, "MSYeu", "van", city_id=100, level=70, special_status=2, stamina=10, stamina_max=100)
    van_low = _make_gen(12, "VanYeu", "van", city_id=100, level=90, special_status=0, stamina=29, stamina_max=100)
    roster = Roster(cities=[c1], camps=[], _generals={100: [vo, ms_low, van_low]})

    gw = FakeGateway()
    logs: list[str] = []
    summary = auto_swap_low_stamina_tacticians(gw, roster, 100, [1], min_stamina_pct=30.0, on_log=logs.append)

    assert summary.no_replacement == 1
    assert summary.swapped == 0
    assert gw.calls == []
    assert any("giữ nguyên và tiếp tục xuất quân" in m for m in logs)


def test_auto_swap_low_stamina_tacticians_rollback_and_captcha():
    """Nếu gán Văn quan mới thất bại sau khi tháo Mưu sĩ cũ -> rollback gán lại cũ; gặp 110 -> CaptchaRequired."""
    from linhvuong.tasks.base import CaptchaRequired

    c1 = _make_city(100, "ThanhA")
    vo = _make_gen(1, "Vo1", "vo", city_id=100, level=80, tactician_id=11, tactician_name="MSCu")
    ms_low = _make_gen(11, "MSCu", "van", city_id=100, level=70, special_status=2, stamina=5, stamina_max=100)
    van_new = _make_gen(12, "VanMoi", "van", city_id=100, level=85, special_status=0, stamina=90, stamina_max=100)
    roster = Roster(cities=[c1], camps=[], _generals={100: [vo, ms_low, van_new]})

    def _fail_new(_ep, _oid, body):
        if body["lType"] == "3" and body["lGeneralID"] == "12":
            return {"ret": 10022}
        return {"ret": 0}

    gw = FakeGateway(_fail_new)
    logs: list[str] = []
    summary = auto_swap_low_stamina_tacticians(gw, roster, 100, [1], min_stamina_pct=30.0, on_log=logs.append)
    assert summary.failed == 1
    assert summary.rolled_back == 1
    assert summary.swapped == 0
    assert [(c[2]["lType"], c[2]["lGeneralID"], c[2]["lFollowGeneralID"]) for c in gw.calls] == [
        ("0", "11", "0"),   # Tháo MSCu
        ("3", "12", "1"),   # Gán VanMoi thất bại
        ("3", "11", "1"),   # Rollback gán lại MSCu
    ]

    gw_cap = FakeGateway(lambda _ep, _oid, _body: {"ret": 110})
    with pytest.raises(CaptchaRequired):
        auto_swap_low_stamina_tacticians(gw_cap, roster, 100, [1], min_stamina_pct=30.0)


def test_add_points_generals_pair_fixed_and_ret77_continuation():
    from linhvuong.generals import ADD_POINT_MODE_PAIR_1_3, add_points_generals

    # Mô phỏng tướng có skill_point=50; thuộc tính 1 đang bằng trần (200 == 50 + 150)
    # Lượt 1: +10 vào 1 -> ret=77; +10 vào 3 -> thành công (160) -> nới trần cho 1!
    # Lượt 2: +10 vào 1 -> thành công; +10 vào 3 -> thành công
    state = {"sp": 50, "s1": 200, "s2": 50, "s3": 150}

    def _handler(_ep, _op_id, body):
        attr = int(body["lAttribType"])
        amt = int(body["lAdd"])
        if amt > state["sp"]:
            return {"ret": 38}
        if attr == 1 and state["s1"] + amt > state["s2"] + state["s3"]:
            return {"ret": 77}
        if attr == 3 and state["s3"] + amt > state["s1"] + state["s2"]:
            return {"ret": 77}
        state["sp"] -= amt
        state[f"s{attr}"] += amt
        return {"ret": 0}

    g = General(id=10, name="QuanVũ", role="vo", level=50, morale=100, stamina=100, stamina_max=100, skill_point=50)
    roster = Roster(cities=[_make_city(10129, "1")], _generals={10129: [g]})
    gw = FakeGateway(_handler)

    summary = add_points_generals(gw, roster, [10], mode=ADD_POINT_MODE_PAIR_1_3, points_per_add=10, times=2)
    assert summary.generals_succeeded == 1
    assert summary.total_points_added == 30
    assert summary.requests_sent == 4
    assert summary.requests_succeeded == 3
    assert state == {"sp": 20, "s1": 210, "s2": 50, "s3": 170}


def test_add_points_generals_add_all_steps_down_10_3_1_max_and_pair():
    from linhvuong.generals import ADD_POINT_MODE_MAX_1, ADD_POINT_MODE_PAIR_1_3, add_points_generals

    # 1) Max 1 với 24 điểm: +10, +10, (thử +10 -> ret=38), +3, (thử +3 -> ret=38), +1, (thử +1 -> ret=38)
    sp_max = {"sp": 24, "s1": 100, "s2": 100, "s3": 100}

    def _max_handler(_ep, _op_id, body):
        amt = int(body["lAdd"])
        if amt > sp_max["sp"]:
            return {"ret": 38}
        sp_max["sp"] -= amt
        sp_max["s1"] += amt
        return {"ret": 0}

    g_max = General(id=11, name="TriệuVân", role="vo", level=50, morale=100, stamina=100, stamina_max=100, skill_point=24)
    r_max = Roster(cities=[_make_city(10129, "1")], _generals={10129: [g_max]})
    gw_max = FakeGateway(_max_handler)
    s_max = add_points_generals(gw_max, r_max, [11], mode=ADD_POINT_MODE_MAX_1, add_all=True)
    assert s_max.total_points_added == 24
    assert sp_max["sp"] == 0
    assert [int(b["lAdd"]) for _, _, b in gw_max.calls] == [10, 10, 10, 3, 3, 1, 1]

    # 2) Pair 1 & 3 với 27 điểm: +10 (1), +10 (3), thử +10 (1) -> ret=38 => hạ +3 (1), +3 (3), thử +3 (1) -> ret=38 => hạ +1 (1), thử +1 (3) -> ret=38
    sp_pair = {"sp": 27, "s1": 100, "s2": 100, "s3": 100}

    def _pair_handler(_ep, _op_id, body):
        attr = int(body["lAttribType"])
        amt = int(body["lAdd"])
        if amt > sp_pair["sp"]:
            return {"ret": 38}
        sp_pair["sp"] -= amt
        sp_pair[f"s{attr}"] += amt
        return {"ret": 0}

    g_pair = General(id=12, name="GiaCát", role="van", level=50, morale=100, stamina=100, stamina_max=100, skill_point=27)
    r_pair = Roster(cities=[_make_city(10129, "1")], _generals={10129: [g_pair]})
    gw_pair = FakeGateway(_pair_handler)
    s_pair = add_points_generals(gw_pair, r_pair, [12], mode=ADD_POINT_MODE_PAIR_1_3, add_all=True)
    assert s_pair.total_points_added == 27
    assert sp_pair == {"sp": 0, "s1": 114, "s2": 100, "s3": 113}


def test_add_points_generals_allows_busy_skips_zero_points_and_supports_stop():
    import threading
    from linhvuong.generals import ADD_POINT_MODE_MAX_1, add_points_generals

    g_busy = General(id=1, name="Busy", role="vo", level=10, morale=100, stamina=100, stamina_max=100, status=16, skill_point=20)
    g_zero = General(id=2, name="Zero", role="van", level=10, morale=100, stamina=100, stamina_max=100, status=0, skill_point=0)
    g_ok = General(id=3, name="Ready", role="vo", level=10, morale=100, stamina=100, stamina_max=100, status=0, skill_point=30)
    roster = Roster(cities=[_make_city(10129, "1")], _generals={10129: [g_busy, g_zero, g_ok]})

    stop_ev = threading.Event()
    calls = []

    def _handler(_ep, _op_id, body):
        calls.append(int(body["lGeneralID"]))
        if len(calls) == 1:
            return {"ret": 0}
        if len(calls) == 2:
            # Lần 2 của g_busy gặp hết điểm -> sang g_ok
            return {"ret": 38}
        stop_ev.set()
        return {"ret": 0}

    gw = FakeGateway(_handler)
    s = add_points_generals(gw, roster, [1, 2, 3, 999], mode=ADD_POINT_MODE_MAX_1, points_per_add=10, stop_event=stop_ev)
    assert s.skipped_no_points == 1
    assert s.total_points_added == 20
    assert s.generals_succeeded == 2
    assert calls == [1, 1, 3]
    assert s.stopped is True


def test_civil_priority_tier_places_advisor_at_tier_1():
    from linhvuong.generals import civil_priority_tier

    mayor = _make_gen(1, "TT", "van", city_id=100, special_status=1)
    advisor = _make_gen(2, "QS", "van", city_id=100, special_status=2)
    tactician = _make_gen(3, "MS", "van", city_id=100, special_status=3)
    idle = _make_gen(4, "Idle", "van", city_id=100, special_status=0)

    assert civil_priority_tier(mayor) == 0
    assert civil_priority_tier(advisor) == 1
    assert civil_priority_tier(tactician) == 1
    assert civil_priority_tier(idle) == 2


def test_equipment_item_stat_parsing_and_log_label():
    """Đọc đúng row[4..6] thành stat1/stat2/stat3 và hiển thị chỉ số khác 0 trong log_label."""
    from linhvuong.generals import EquipmentItem

    def _handler(_ep, _oid, body):
        if body.get("lType") == "2":
            return {
                "ret": 0,
                "list": [
                    [901, 1, 2142, 12, 50, 10, 30, 7, 0, ""],   # Vũ khí Võ: SM=50, NN=10, TL=30, Lv.8
                    [902, 1, 2217, 5, 15, 40, 20, 9, 10, "VanA"],  # Quạt Văn: Mị=15, Mưu=40, Nội=20, Lv.10
                ],
            }
        return {"ret": 0, "list": []}

    gw = FakeGateway(_handler)
    inv = fetch_equipment_inventory(gw)
    vo_wp = inv.free_items[("vo", 2)][0]
    assert (vo_wp.stat1, vo_wp.stat2, vo_wp.stat3, vo_wp.politics) == (50, 10, 30, 30)
    assert vo_wp.short_label == "Phương Thiên Họa Kích (Lv.8)"
    assert vo_wp.log_label("132") == "Phương Thiên Họa Kích (Lv.8 | SM+50, TL+30, NN+10)"

    van_wp = inv.equipped_by_general[10][2]
    assert (van_wp.stat1, van_wp.stat2, van_wp.stat3, van_wp.politics) == (15, 40, 20, 20)
    assert van_wp.log_label("213") == "Văn Khúc Tinh Vũ Phiến (Lv.10 | Mưu+40, Mị+15, Nội+20)"

    plain = EquipmentItem(item_id=1, equip_type=1, item_type_id=1104, level=3)
    assert plain.log_label("132") == "Tinh Thiết Đầu Khôi (Lv.3)"


def test_configure_equipment_vo_stat_priority_and_non_reassign_swap():
    """Võ tướng so sánh tuần tự thuần theo chỉ số và nhất quán thay đồ khi reassign_existing=False."""
    from linhvuong.generals import EQUIP_PRIORITY_LEVEL

    c1 = _make_city(100, "ThanhA")
    vo1 = _make_gen(1, "Vo1", "vo", city_id=100, level=90)
    vo2 = _make_gen(2, "Vo2", "vo", city_id=100, level=70)
    vo3 = _make_gen(3, "Vo3", "vo", city_id=100, level=50)
    roster = Roster(cities=[c1], camps=[], _generals={100: [vo3, vo1, vo2]})

    # X (Lv.8): +50 SM, +0 NN, +0 TL
    # Y (Lv.12): +45 SM, +20 NN, +35 TL
    # Z (Lv.15): +0 SM, +10 NN, +90 TL
    def _vo_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24 and body["lType"] == "2":
            return {
                "ret": 0,
                "list": [
                    [101, 1, 2142, 0, 50, 0, 0, 7, 0, ""],    # X (Lv.8)
                    [102, 1, 2141, 0, 45, 20, 35, 11, 0, ""], # Y (Lv.12)
                    [103, 1, 2140, 0, 0, 10, 90, 14, 0, ""],  # Z (Lv.15)
                ],
            }
        return {"ret": 0, "list": []}

    # 1. Mặc định "132" (SM -> TL -> NN): X > Y > Z
    gw_132 = FakeGateway(_vo_handler)
    logs_132: list[str] = []
    sum_132 = configure_equipment(
        gw_132, roster, [1, 2, 3], mode=EQUIP_MODE_ASSIGN, on_log=logs_132.append, vo_stat_priority="132"
    )
    assert sum_132.equipped == 3
    assert [
        (int(b["lGeneralID"]), int(b["lEquipID"]))
        for ep, oid, b in gw_132.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [(1, 101), (2, 102), (3, 103)]
    assert any("SM+50" in line for line in logs_132)

    # 2. Đổi sang "312" (TL -> SM -> NN): Z > Y > X
    gw_312 = FakeGateway(_vo_handler)
    configure_equipment(gw_312, roster, [1, 2, 3], mode=EQUIP_MODE_ASSIGN, vo_stat_priority="312")
    assert [
        (int(b["lGeneralID"]), int(b["lEquipID"]))
        for ep, oid, b in gw_312.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [(1, 103), (2, 102), (3, 101)]

    # 3. Chế độ "level": Z (Lv.15) > Y (Lv.12) > X (Lv.8)
    gw_lvl = FakeGateway(_vo_handler)
    configure_equipment(
        gw_lvl, roster, [1, 2, 3], mode=EQUIP_MODE_ASSIGN, vo_stat_priority=EQUIP_PRIORITY_LEVEL
    )
    assert [
        (int(b["lGeneralID"]), int(b["lEquipID"]))
        for ep, oid, b in gw_lvl.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [(1, 103), (2, 102), (3, 101)]

    # 4. reassign_existing=False vẫn thay món Lv.12 (+0 SM, +80 TL) bằng món Lv.1 (+15 SM, +0 TL) và hoàn trả về kho
    def _swap_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24 and body["lType"] == "2":
            return {
                "ret": 0,
                "list": [
                    [201, 1, 2142, 0, 0, 10, 80, 11, 1, "Vo1"],  # Vo1 đang mặc Lv.12 (0 SM, 80 TL)
                    [202, 1, 2104, 0, 15, 0, 0, 0, 0, ""],        # Kho có Lv.1 (15 SM, 0 TL)
                ],
            }
        return {"ret": 0, "list": []}

    gw_swap = FakeGateway(_swap_handler)
    logs_swap: list[str] = []
    sum_swap = configure_equipment(
        gw_swap,
        roster,
        [1, 2],
        mode=EQUIP_MODE_ASSIGN,
        reassign_existing=False,
        vo_stat_priority="132",
        on_log=logs_swap.append,
    )
    assert sum_swap.equipped == 2
    assert [
        (int(b["lGeneralID"]), int(b["lEquipID"]))
        for ep, oid, b in gw_swap.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (1, 202),  # Vo1 đổi sang 202 (+15 SM), trả 201 về kho
        (2, 201),  # Vo2 nhận lại 201
    ]
    assert any("thay " in line for line in logs_swap)


def test_configure_equipment_van_stat_priority_and_mayor_tiebreaker():
    """Thái thú giữ luật Nội chính > 0 + tie-breaker theo Văn; Mưu sĩ/Nhàn rỗi/Vét theo thứ tự Văn."""
    c1 = _make_city(100, "ThanhA")
    mayor = _make_gen(10, "ThaiThu", "van", city_id=100, level=200, special_status=1)
    tactician = _make_gen(11, "MuuSi", "van", city_id=100, level=100, special_status=3)
    idle_van = _make_gen(12, "VanIdle", "van", city_id=100, level=150, special_status=0)
    roster = Roster(cities=[c1], camps=[], _generals={100: [idle_van, tactician, mayor]})

    def _civil_handler(ep, oid, body):
        if ep == "Common.ashx" and oid == 24:
            lt = body["lType"]
            if lt == "1":  # Mũ Nội=20 bằng nhau: 101 (Lv.5, Mưu=30, Mị=10) vs 102 (Lv.10, Mưu=10, Mị=35)
                return {
                    "ret": 0,
                    "list": [
                        [101, 1, 1220, 0, 10, 30, 20, 4, 0, ""],
                        [102, 1, 1217, 0, 35, 10, 20, 9, 0, ""],
                    ],
                }
            if lt == "2":  # Vũ khí Nội=0: 201 (Lv.5, Mưu=40, Mị=10) vs 202 (Lv.12, Mưu=25, Mị=50)
                return {
                    "ret": 0,
                    "list": [
                        [201, 1, 2220, 0, 10, 40, 0, 4, 0, ""],
                        [202, 1, 2217, 0, 50, 25, 0, 11, 0, ""],
                    ],
                }
            if lt == "4":  # Ngựa dư thứ 3 vét cho Thái thú ở Lượt 3
                return {
                    "ret": 0,
                    "list": [
                        [401, 1, 4213, 0, 5, 30, 0, 1, 0, ""],
                        [402, 1, 4212, 0, 10, 20, 0, 1, 0, ""],
                        [403, 1, 4205, 0, 15, 10, 0, 1, 0, ""],
                    ],
                }
            return {"ret": 0, "list": []}
        return {"ret": 0}

    # 1. Mặc định "213" (Mưu Trí -> Mị Lực -> Nội Chính)
    gw_213 = FakeGateway(_civil_handler)
    sum_213 = configure_equipment(gw_213, roster, [10, 11, 12], mode=EQUIP_MODE_ASSIGN, van_stat_priority="213")
    assert sum_213.equipped == 7
    assert [
        (int(b["lGeneralID"]), int(b["lEquipType"]), int(b["lEquipID"]))
        for ep, oid, b in gw_213.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (10, 1, 101),  # Thái thú: cùng Nội=20, Mưu=30 (101) thắng Mưu=10 (102)
        (11, 1, 102),  # Mưu sĩ nhận mũ còn lại 102
        (11, 2, 201),  # Mưu sĩ nhận vũ khí Mưu=40 (Lv.5)
        (11, 4, 401),  # Mưu sĩ nhận ngựa Mưu=30
        (12, 2, 202),  # Văn nhàn rỗi nhận vũ khí Mưu=25 (Lv.12)
        (12, 4, 402),  # Văn nhàn rỗi nhận ngựa Mưu=20
        (10, 4, 403),  # Thái thú vét ngựa còn dư ở Lượt 3 (không ghi đè mũ Nội=20)
    ]

    # 2. Đổi sang "123" (Mị Lực -> Mưu Trí -> Nội Chính): Thái thú tie-break chọn 102 (Mị=35), Mưu sĩ chọn 202 (Mị=50)
    gw_123 = FakeGateway(_civil_handler)
    configure_equipment(gw_123, roster, [10, 11, 12], mode=EQUIP_MODE_ASSIGN, van_stat_priority="123")
    assert [
        (int(b["lGeneralID"]), int(b["lEquipType"]), int(b["lEquipID"]))
        for ep, oid, b in gw_123.calls
        if ep == "OPT.ashx" and oid == 58
    ] == [
        (10, 1, 102),  # Thái thú: cùng Nội=20, Mị=35 (102) thắng Mị=10 (101)
        (11, 1, 101),  # Mưu sĩ nhận mũ còn lại 101
        (11, 2, 202),  # Mưu sĩ nhận vũ khí Mị=50
        (11, 4, 403),  # Mưu sĩ nhận ngựa Mị=15
        (12, 2, 201),  # Văn nhàn rỗi nhận vũ khí Mị=10
        (12, 4, 402),  # Văn nhàn rỗi nhận ngựa Mị=10
        (10, 4, 401),  # Thái thú vét ngựa còn dư 401
    ]


def test_fetch_all_equipment_rows_retries_transient_and_raises_captcha_73():
    from linhvuong.generals import _fetch_all_equipment_rows
    from linhvuong.tasks.base import CaptchaRequired

    # 1. Thử lại tối đa 3 lần khi trả về None tạm thời rồi thành công
    seq: list[dict | None] = [
        None,
        {"ret": 500},
        {"ret": 0, "list": [[1, 1, 1135, 0, 0, 0, 0, 0, 0, ""]], "page": 0, "pageSize": 50, "total": 1, "revision": [1, 1]},
    ]

    class _RetryOptGw:
        _sleep = staticmethod(lambda _s: None)

        def optimization(self, action, payload=None):
            return seq.pop(0)

    rows = _fetch_all_equipment_rows(_RetryOptGw(), 1, raise_on_captcha=True)  # type: ignore[arg-type]
    assert rows is not None and len(rows) == 1
    assert seq == []

    # 2. ret=73 (hoặc 110) phải ném CaptchaRequired ngay lập tức không retry
    for cap_ret in (73, 110):
        attempts = []

        class _CapOptGw:
            _sleep = staticmethod(lambda _s: None)

            def optimization(self, action, payload=None):
                attempts.append(1)
                return {"ret": cap_ret}

        with pytest.raises(CaptchaRequired):
            _fetch_all_equipment_rows(_CapOptGw(), 1, raise_on_captcha=True)  # type: ignore[arg-type]
        assert len(attempts) == 1

