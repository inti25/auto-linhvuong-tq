"""Kiểm thử tính năng Luyện Văn (xoay vòng Thái thú & Quân sư theo Cấp Mục Tiêu)."""

import threading
import pytest

from linhvuong.generals import (
    OFFICE_TYPE_ADVISOR,
    OFFICE_TYPE_MAYOR,
    OFFICE_TYPE_REMOVE,
    set_city_official,
)
from linhvuong.profile import CityCivilLevelingConfig, CivilLevelingProfile, Profile
from linhvuong.roster import City, General, Roster
from linhvuong.tasks.base import CaptchaRequired
from linhvuong.tasks.civil_leveling import (
    ROLE_ADVISOR,
    ROLE_MAYOR,
    CivilLevelingTask,
    count_eligible_candidates,
    eligible_civil_candidates,
    find_city_officials,
    parse_interval_minutes,
    parse_target_level,
    run_civil_leveling_cycle,
)


def _city(cid: int, name: str = "ThanhA", is_camp: bool = False) -> City:
    return City(
        id=cid,
        name=name,
        type="Doanh trại" if is_camp else "Thành",
        pos_x=100,
        pos_y=100,
    )


def _gen(
    gid: int,
    name: str,
    *,
    role: str = "van",
    level: int = 10,
    status: int = 0,
    special_status: int = 0,
    tactician_id: int = 0,
    stat1: int = 10,
    stat2: int = 10,
    stat3: int = 10,
) -> General:
    return General(
        id=gid,
        name=name,
        role=role,
        level=level,
        morale=100,
        stamina=100,
        stamina_max=100,
        status=status,
        special_status=special_status,
        tactician_id=tactician_id,
        stat1=stat1,
        stat2=stat2,
        stat3=stat3,
    )


class _FakeGateway:
    def __init__(self, handler=None):
        self.calls: list[tuple[str, int, dict]] = []
        self._handler = handler

    def call(self, endpoint: str, op_id: int, data: dict):
        payload = dict(data or {})
        self.calls.append((endpoint, op_id, payload))
        if self._handler is not None:
            return self._handler(endpoint, op_id, payload)
        return {"ret": 0}


def test_set_city_official_protocol_and_validation():
    gw = _FakeGateway()
    ok, ret, _ = set_city_official(gw, city_id=100, civilian_id=11, office_type=OFFICE_TYPE_MAYOR)
    assert (ok, ret) == (True, 0)
    ok2, ret2, _ = set_city_official(gw, city_id=100, civilian_id=12, office_type=OFFICE_TYPE_ADVISOR)
    assert (ok2, ret2) == (True, 0)
    ok3, ret3, _ = set_city_official(gw, city_id=100, civilian_id=11, office_type=OFFICE_TYPE_REMOVE)
    assert (ok3, ret3) == (True, 0)

    assert gw.calls == [
        ("OPT.ashx", 5, {"lGeneralID": "11", "lType": "1", "lFollowGeneralID": "0", "lCityID": "100", "_": ""}),
        ("OPT.ashx", 5, {"lGeneralID": "12", "lType": "2", "lFollowGeneralID": "0", "lCityID": "100", "_": ""}),
        ("OPT.ashx", 5, {"lGeneralID": "11", "lType": "0", "lFollowGeneralID": "0", "lCityID": "100", "_": ""}),
    ]

    with pytest.raises(ValueError):
        set_city_official(gw, city_id=100, civilian_id=11, office_type=3)

    gw_err = _FakeGateway(lambda *_a: {"ret": 10022})
    ok_e, ret_e, msg_e = set_city_official(gw_err, city_id=100, civilian_id=11, office_type=OFFICE_TYPE_MAYOR)
    assert (ok_e, ret_e) == (False, 10022)
    assert "bận" in msg_e.lower()

    gw_none = _FakeGateway(lambda *_a: None)
    ok_n, ret_n, _ = set_city_official(gw_none, city_id=100, civilian_id=11, office_type=OFFICE_TYPE_MAYOR)
    assert (ok_n, ret_n) == (False, -1)


def test_parse_helpers_and_candidate_sorting():
    assert parse_target_level("120") == 120
    assert parse_target_level("0") == 1
    assert parse_target_level("abc", default=85) == 85
    assert parse_interval_minutes("15") == 15.0
    assert parse_interval_minutes("0.2") == 1.0
    assert parse_interval_minutes("bad", default=10.0) == 10.0

    # Đánh giá lọc và tie-break theo Nội chính (Thái thú) vs Mưu trí (Quân sư)
    gens = [
        _gen(1, "Vo", role="vo", level=10),
        _gen(2, "Ban", status=16, level=80),
        _gen(3, "ThaiThu", special_status=1, level=50),
        _gen(4, "QuanSu", special_status=2, level=50),
        _gen(5, "MuuSi", special_status=3, level=50),
        _gen(6, "MuuSiVo", special_status=0, level=50),  # có trong active_tactician_ids
        _gen(7, "DatMoc", level=100),
        _gen(8, "A_NoiChinh", level=60, stat2=40, stat3=95),
        _gen(9, "B_MuuTri", level=60, stat2=99, stat3=50),
        _gen(10, "C_CaoHon", level=85, stat2=30, stat3=30),
    ]
    mayor_cands = eligible_civil_candidates(
        gens, target_level=100, active_tactician_ids={6}, exclude_ids=set(), slot_role=ROLE_MAYOR
    )
    assert [g.id for g in mayor_cands] == [10, 8, 9]

    adv_cands = eligible_civil_candidates(
        gens, target_level=100, active_tactician_ids={6}, exclude_ids=set(), slot_role=ROLE_ADVISOR
    )
    assert [g.id for g in adv_cands] == [10, 9, 8]
    assert count_eligible_candidates(gens, 100, {6}) == 3

    mayor, adv = find_city_officials(gens)
    assert mayor is not None and mayor.id == 3
    assert adv is not None and adv.id == 4


def test_run_cycle_keeps_training_swaps_two_step_and_handles_two_slots(monkeypatch):
    c1 = _city(1001, "Thanh1")
    c2 = _city(1002, "Thanh2")
    camp = _city(-501, "Trai", is_camp=True)

    # Thành 1: TT=100 (đạt), QS=80 (chưa đạt), dự bị gồm 13 (lv 60) và 14 (lv 40)
    # Thành 2: TT=110 (đạt), QS=105 (đạt), chỉ có 1 dự bị 23 (lv 50) -> ưu tiên đổi TT trước, QS giữ nguyên
    roster_before = Roster(
        cities=[c1, c2],
        camps=[camp],
        _generals={
            1001: [
                _gen(11, "TT1", special_status=1, level=100),
                _gen(12, "QS1", special_status=2, level=80),
                _gen(13, "DuBi1A", level=60, stat3=70),
                _gen(14, "DuBi1B", level=40, stat3=90),
            ],
            1002: [
                _gen(21, "TT2", special_status=1, level=110),
                _gen(22, "QS2", special_status=2, level=105),
                _gen(23, "DuBi2", level=50),
            ],
            -501: [_gen(99, "CampVan", level=100)],
        },
    )
    roster_after = Roster(cities=[c1, c2], camps=[camp], _generals={1001: [], 1002: []})

    import linhvuong.tasks.civil_leveling as cl_mod

    fetch_calls = []
    monkeypatch.setattr(
        cl_mod,
        "fetch_roster",
        lambda gw, include_civil=True, include_cities=True: (fetch_calls.append((include_civil, include_cities)) or roster_after),
    )

    gw = _FakeGateway()
    cfgs = {
        1001: CityCivilLevelingConfig(city_id=1001, name="Thanh1", mayor_enabled=True, advisor_enabled=True),
        1002: CityCivilLevelingConfig(city_id=1002, name="Thanh2", mayor_enabled=True, advisor_enabled=True),
        -501: CityCivilLevelingConfig(city_id=-501, name="Trai", mayor_enabled=True, advisor_enabled=True),
    }

    logs: list[str] = []
    summary, out_roster = run_civil_leveling_cycle(
        gw, city_configs=cfgs, target_level=100, roster=roster_before, on_log=logs.append
    )

    assert out_roster is roster_after
    assert fetch_calls == [(True, True)]
    assert summary.checked_cities == 2  # Bỏ qua Doanh trại -501
    assert summary.swapped == 2
    assert summary.kept_training == 1
    assert summary.kept_no_candidate == 1
    assert summary.failed == 0

    assert gw.calls == [
        ("OPT.ashx", 5, {"lGeneralID": "11", "lType": "0", "lFollowGeneralID": "0", "lCityID": "1001", "_": ""}),
        ("OPT.ashx", 5, {"lGeneralID": "13", "lType": "1", "lFollowGeneralID": "0", "lCityID": "1001", "_": ""}),
        ("OPT.ashx", 5, {"lGeneralID": "21", "lType": "0", "lFollowGeneralID": "0", "lCityID": "1002", "_": ""}),
        ("OPT.ashx", 5, {"lGeneralID": "23", "lType": "1", "lFollowGeneralID": "0", "lCityID": "1002", "_": ""}),
    ]


def test_run_cycle_appoints_empty_slots_without_duplicate_and_skips_busy(monkeypatch):
    c1 = _city(1001, "ThanhTrong")
    roster = Roster(
        cities=[c1],
        camps=[],
        _generals={
            1001: [
                _gen(10, "DuBiA", level=70, stat2=50, stat3=90),
                _gen(11, "DuBiB", level=70, stat2=95, stat3=40),
            ]
        },
    )
    import linhvuong.tasks.civil_leveling as cl_mod

    monkeypatch.setattr(cl_mod, "fetch_roster", lambda *_a, **_kw: roster)
    gw = _FakeGateway()
    cfgs = {1001: CityCivilLevelingConfig(city_id=1001, mayor_enabled=True, advisor_enabled=True)}

    summary, _ = run_civil_leveling_cycle(gw, cfgs, target_level=100, roster=roster)
    assert summary.appointed == 2
    assert gw.calls == [
        # TT chọn DuBiA (stat3=90), QS không trùng DuBiA nên chọn DuBiB (stat2=95)
        ("OPT.ashx", 5, {"lGeneralID": "10", "lType": "1", "lFollowGeneralID": "0", "lCityID": "1001", "_": ""}),
        ("OPT.ashx", 5, {"lGeneralID": "11", "lType": "2", "lFollowGeneralID": "0", "lCityID": "1001", "_": ""}),
    ]

    # Tướng đạt cấp nhưng đang bận (status != 0) -> bỏ qua
    busy_roster = Roster(
        cities=[c1],
        _generals={
            1001: [
                _gen(20, "TTBan", special_status=1, status=21, level=120),
                _gen(21, "DuBi", level=10),
            ]
        },
    )
    gw_busy = _FakeGateway()
    cfgs_mayor_only = {1001: CityCivilLevelingConfig(city_id=1001, mayor_enabled=True, advisor_enabled=False)}
    sum_busy, _ = run_civil_leveling_cycle(gw_busy, cfgs_mayor_only, target_level=100, roster=busy_roster)
    assert sum_busy.skipped_busy == 1
    assert gw_busy.calls == []


def test_run_cycle_rollback_and_captcha():
    c1 = _city(1001, "ThanhLoi")
    roster = Roster(
        cities=[c1],
        _generals={
            1001: [
                _gen(1, "TTCu", special_status=1, level=100),
                _gen(2, "MoiFail", level=50),
            ]
        },
    )

    def _fail_new(_ep, _oid, data):
        # Bãi nhiệm thành công (0), bổ nhiệm mới (1) thất bại chỉ khi là ID 2
        if data["lType"] == "1" and data["lGeneralID"] == "2":
            return {"ret": 10022}
        return {"ret": 0}

    gw = _FakeGateway(_fail_new)
    cfgs = {1001: CityCivilLevelingConfig(city_id=1001, mayor_enabled=True, advisor_enabled=False)}
    summary, _ = run_civil_leveling_cycle(gw, cfgs, target_level=100, roster=roster)
    assert summary.swapped == 0
    assert summary.rolled_back == 1
    assert summary.failed == 1
    assert [(c[2]["lType"], c[2]["lGeneralID"]) for c in gw.calls] == [
        ("0", "1"),
        ("1", "2"),
        ("1", "1"),
    ]

    # Captcha ret=110 phải phát CaptchaRequired ngay lập tức
    gw_cap = _FakeGateway(lambda *_a: {"ret": 110})
    with pytest.raises(CaptchaRequired):
        run_civil_leveling_cycle(gw_cap, cfgs, target_level=100, roster=roster)


def test_civil_leveling_task_keeps_loop_running_and_profile_sync():
    c1 = _city(1001, "ThanhA")
    roster = Roster(
        cities=[c1],
        _generals={1001: [_gen(1, "TT", special_status=1, level=120)]},  # Hết dự bị
    )

    import linhvuong.tasks.civil_leveling as cl_mod

    orig_fetch = cl_mod.fetch_roster
    try:
        cl_mod.fetch_roster = lambda *_a, **_kw: roster
        prof = CivilLevelingProfile(
            target_level="100",
            interval="10",
            cities={"1001": CityCivilLevelingConfig(city_id=1001, name="ThanhA", mayor_enabled=True)},
        )
        done_calls = []
        task = CivilLevelingTask(
            gateway=_FakeGateway(),
            get_profile=lambda: prof,
            on_cycle_done=lambda s, r: done_calls.append((s.kept_no_candidate, r)),
        )
        assert task.run_step() == "ok"
        assert len(done_calls) == 1
        assert done_calls[0][0] == 1
    finally:
        cl_mod.fetch_roster = orig_fetch

    # Profile roundtrip & sync_with_bases
    old_profile = Profile.from_dict({})
    assert old_profile.civil_leveling.target_level == "100"
    assert old_profile.civil_leveling.interval == "10"
    assert old_profile.civil_leveling.cities == {}

    p = Profile.from_dict(
        {
            "civil_leveling": {
                "target_level": "120",
                "interval": "15",
                "cities": {
                    "1001": {"city_id": 1001, "name": "Cu", "mayor_enabled": True, "advisor_enabled": False},
                    "9999": {"city_id": 9999, "name": "ThanhMa", "mayor_enabled": True},
                    "-501": {"city_id": -501, "name": "Trai", "mayor_enabled": True},
                },
            }
        }
    )
    assert "-501" not in p.civil_leveling.cities
    sync_res = p.sync_with_bases([_city(1001, "TenMoi"), _city(-501, "Trai", is_camp=True)])
    assert sync_res.changed is True
    assert 9999 in sync_res.removed_ids
    assert set(p.civil_leveling.cities.keys()) == {"1001"}
    assert p.civil_leveling.cities["1001"].name == "TenMoi"
    assert p.to_dict()["civil_leveling"]["target_level"] == "120"
