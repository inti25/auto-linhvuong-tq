"""Unit & integration tests cho tính năng Nâng Cấp Quân Giới (ADR-0055)."""

from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi.testclient import TestClient

from linhvuong.dashboard import Dashboard
from linhvuong.gateway import NON_IDEMPOTENT_APIS
from linhvuong.profile import ArmyUpgradeItemConfig, ArmyUpgradeProfile, Profile, ProfileStore
from linhvuong.roster import City, Roster
from linhvuong.runtime import AUTO_START_TASK_LABELS, LOG_CHANNELS, RESUMABLE_TASKS, WorkspaceManager
from linhvuong.security import WebAdminAuth
from linhvuong.tasks.army_upgrade import (
    ARMY_UPGRADE_ORDER,
    ARMY_UPGRADE_PAIRS,
    UPGRADE_BATCH_MODE_FIXED,
    UPGRADE_BATCH_MODE_MAX_8H,
    ArmoryState,
    ArmyEquipmentUpgrader,
    calculate_upgrade_batch,
    get_upgrade_pair,
    preview_upgrade_amount,
)
from linhvuong.tasks.base import CaptchaRequired
from linhvuong.tasks.crafting import WEAPONS_DATA
from linhvuong.tasks.logistics import TRANSFER_WEAPONS_DATA, get_transfer_weapon_name
from linhvuong.web.app import create_app

try:
    import _tkinter
except ImportError:
    _tkinter = None


def test_upgrade_catalog_and_shared_weapons_data():
    assert len(WEAPONS_DATA) == 67
    assert len(ARMY_UPGRADE_ORDER) == 10
    assert len(ARMY_UPGRADE_PAIRS) == 10
    assert get_upgrade_pair(450)["dst_id"] == 451
    assert get_upgrade_pair(252)["dst_id"] == 255
    for src_id in ARMY_UPGRADE_ORDER:
        pair = ARMY_UPGRADE_PAIRS[src_id]
        assert src_id in TRANSFER_WEAPONS_DATA
        assert pair["dst_id"] in TRANSFER_WEAPONS_DATA
    assert get_transfer_weapon_name(252) == "Hồng vũ cung"
    assert get_transfer_weapon_name(451) == "Cường hóa Hung Nô phiêu kị"
    assert ("OPT.ashx", 186) in NON_IDEMPOTENT_APIS


def test_calculate_upgrade_batch_and_preview():
    # S53 thực tế: rate=824/1000, batch=3340/10p -> max 8h = 48 * 3340 = 160320
    calc_max = calculate_upgrade_batch(
        stock=1_587_596,
        reserve=0,
        rate_per_1000=824,
        batch_per_10min=3340,
        batch_mode=UPGRADE_BATCH_MODE_MAX_8H,
        fixed_amount=1000,
    )
    assert calc_max.send_amount == 160320
    assert calc_max.expected_output == (160320 * 824) // 1000
    assert calc_max.blocks == 48
    assert calc_max.duration_seconds == 48 * 600

    # Fixed 1000 giống mẫu API của user
    calc_fixed = calculate_upgrade_batch(
        stock=1_587_596,
        reserve=0,
        rate_per_1000=824,
        batch_per_10min=3340,
        batch_mode=UPGRADE_BATCH_MODE_FIXED,
        fixed_amount=1000,
    )
    assert calc_fixed.send_amount == 1000
    assert calc_fixed.expected_output == 824
    assert calc_fixed.blocks == 1
    assert calc_fixed.duration_seconds == 600

    # Reserve giữ lại tối thiểu và phần lẻ cuối cùng vẫn nâng nếu expected_output >= 1
    calc_tail = calculate_upgrade_batch(
        stock=5010,
        reserve=5000,
        rate_per_1000=824,
        batch_per_10min=3340,
        batch_mode=UPGRADE_BATCH_MODE_MAX_8H,
    )
    assert calc_tail.available == 10
    assert calc_tail.send_amount == 10
    assert calc_tail.expected_output == 8
    assert calc_tail.duration_seconds == 600

    # Phần lẻ quá nhỏ (expected_output == 0)
    calc_zero = calculate_upgrade_batch(stock=1, reserve=0, rate_per_1000=824, batch_per_10min=3340)
    assert calc_zero.send_amount == 0
    assert calc_zero.expected_output == 0

    # Chưa đủ cấp Quân Giới Khố (p[0] == 0)
    calc_locked = calculate_upgrade_batch(stock=5000, reserve=0, rate_per_1000=0, batch_per_10min=0)
    assert calc_locked.send_amount == 0

    send_pv, out_pv, dur_pv = preview_upgrade_amount(UPGRADE_BATCH_MODE_FIXED, 1000, 824, 3340)
    assert (send_pv, out_pv, dur_pv) == (1000, 824, 600)


def test_upgrader_fetch_status_fail_closed_and_captcha():
    gw = MagicMock()
    gw.call.return_value = {"ret": 0, "p": [824, 3340], "q": [450, 1000, 824, 597]}
    up = ArmyEquipmentUpgrader(gw)
    st = up.fetch_status()
    assert st is not None
    assert st.rate_per_1000 == 824
    assert st.batch_per_10min == 3340
    assert st.is_unlocked is True
    assert st.is_busy is True
    assert st.active_src_gid == 450

    gw.call.return_value = {"ret": 1}
    assert up.fetch_status() is None
    assert gw.call.call_count == 4  # 1 + 3 retries

    gw.call.return_value = {"ret": 110}
    with pytest.raises(CaptchaRequired):
        up.fetch_status()


def test_upgrader_cookie_context_and_upgrade_once():
    jar = requests.cookies.RequestsCookieJar()
    jar.set("tid", "0", domain="sg53.dipan.com", path="/")
    jar.set("cid", "21953", domain="sg53.dipan.com", path="/")
    session = SimpleNamespace(cookies=jar)
    seen_cookies_at_opt = {}

    gw = MagicMock()
    gw.server_id = 53
    gw.session = session

    status_calls = [
        {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]},
        {"ret": 0, "p": [824, 3340], "q": [450, 1000, 824, 600]},
    ]

    def fake_set_current_city(city_id):
        assert int(city_id) == 21936
        assert jar.get("tid", domain="sg53.dipan.com") == "21936"
        assert jar.get("cid", domain="sg53.dipan.com") == "21936"
        return {"ret": 0}

    def fake_call(ep, api_id, data=None, **kwargs):
        if ep == "Common.ashx" and api_id == 149:
            return status_calls.pop(0)
        if ep == "Common.ashx" and api_id == 16:
            return {"ret": 0, "list": [[450, "匈奴膘骑", 8, 5000]]}
        if ep == "OPT.ashx" and api_id == 186:
            assert kwargs.get("retry_on_error") is False
            seen_cookies_at_opt["tid"] = jar.get("tid", domain="sg53.dipan.com")
            seen_cookies_at_opt["cid"] = jar.get("cid", domain="sg53.dipan.com")
            assert data == {"ArmyEquipGID": "450", "Amount": "1000"}
            return {"ret": 0}
        raise AssertionError(f"Unexpected call {ep}?id={api_id}")

    gw.set_current_city.side_effect = fake_set_current_city
    gw.call.side_effect = fake_call
    up = ArmyEquipmentUpgrader(gw)
    ok, ret, msg, new_st = up.upgrade_once(21936, 450, batch_mode=UPGRADE_BATCH_MODE_FIXED, amount=1000)
    assert ok is True
    assert ret == 0
    gw.set_current_city.assert_called_once_with(21936)
    assert "Hung Nô phiêu kị" in msg
    assert new_st is not None and new_st.active_src_gid == 450
    assert seen_cookies_at_opt == {"tid": "21936", "cid": "21936"}
    # Cookies phải được khôi phục về giá trị trước đó
    assert jar.get("tid", domain="sg53.dipan.com") == "0"
    assert jar.get("cid", domain="sg53.dipan.com") == "21953"

    # Kiểm tra khôi phục cookie ngay cả khi OPT.ashx?id=186 trả Captcha 110
    def fake_captcha(ep, api_id, data=None, **kwargs):
        if ep == "Common.ashx" and api_id == 149:
            return {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]}
        if ep == "Common.ashx" and api_id == 16:
            return {"ret": 0, "list": [[450, "匈奴膘骑", 8, 5000]]}
        if ep == "OPT.ashx" and api_id == 186:
            return {"ret": 110}
        return {"ret": 0}

    gw.set_current_city.return_value = {"ret": 0}
    gw.call.side_effect = fake_captcha
    with pytest.raises(CaptchaRequired):
        up.upgrade_once(21936, 450, batch_mode=UPGRADE_BATCH_MODE_FIXED, amount=1000)
    assert jar.get("tid", domain="sg53.dipan.com") == "0"
    assert jar.get("cid", domain="sg53.dipan.com") == "21953"

    # Khi đang bận q[3] > 0 -> không gửi OPT.ashx?id=186 và trả ret=48
    busy_state = ArmoryState(rate_per_1000=824, batch_per_10min=3340, active_src_gid=450, active_src_amount=1000, remaining_seconds=120)
    ok_b, ret_b, _msg_b, _ = up.upgrade_once(21936, 450, state=busy_state)
    assert ok_b is False and ret_b == 48


def test_profile_army_upgrade_roundtrip_and_base_sync(tmp_path):
    # Tương thích ngược profile cũ không có key army_upgrade
    old_prof = Profile.from_dict({"version": 1})
    assert old_prof.army_upgrade.items == []

    prof = Profile(
        army_upgrade=ArmyUpgradeProfile(
            items=[
                ArmyUpgradeItemConfig(city_id=21936, weapon_id=450, batch_mode="max_8h", reserve="100", enabled=True),
                ArmyUpgradeItemConfig(city_id=-3035, weapon_id=150, batch_mode="fixed", amount="1000", enabled=True),
                ArmyUpgradeItemConfig(city_id=99999, weapon_id=250, batch_mode="fixed", amount="500", enabled=True),
            ]
        )
    )
    saved = ProfileStore.save(prof, tmp_path / "p.json")
    loaded = ProfileStore.load(saved)
    # ArmyUpgradeProfile.from_dict tự bỏ Doanh trại (-3035), giữ 2 Thành (21936 và 99999)
    assert [it.city_id for it in loaded.army_upgrade.items] == [21936, 99999]
    assert loaded.army_upgrade.items[1].batch_mode == "fixed"

    bases = [
        City(id=21936, name="Sylveon", type="Thành", pos_x=1, pos_y=1),
        City(id=-3035, name="Nup", type="Doanh trại", pos_x=2, pos_y=2),
    ]
    # Đồng thời kiểm tra sync_with_bases loại cả mục Thành không còn tồn tại lẫn mục Doanh trại nếu có sẵn trong bộ nhớ
    loaded.army_upgrade.items.append(ArmyUpgradeItemConfig(city_id=-3035, weapon_id=150, enabled=True))
    sync_res = loaded.sync_with_bases(bases)
    assert sync_res.changed is True
    assert [it.city_id for it in loaded.army_upgrade.items] == [21936]


def _mock_offline(monkeypatch):
    import linhvuong.runtime as rt

    monkeypatch.setattr(rt, "login", lambda *a, **kw: None)
    monkeypatch.setattr(rt, "fetch_roster", lambda *a, **kw: Roster(cities=[], camps=[], _generals={}))


def test_runtime_and_web_army_upgrade_lifecycle(tmp_path, monkeypatch):
    _mock_offline(monkeypatch)
    assert "army_upgrade" in RESUMABLE_TASKS
    assert any(tid == "army_upgrade" for tid, _ in AUTO_START_TASK_LABELS)
    assert "army_upgrade" in LOG_CHANNELS

    wm = WorkspaceManager(data_dir=tmp_path, acquire_lock=False)
    auth = WebAdminAuth(data_dir=tmp_path, host="127.0.0.1", env_username="admin", env_password="pw")
    app = create_app(workspace=wm, auth=auth, host="127.0.0.1", auto_restore=False)

    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 200
        assert client.post("/api/accounts/login", json={"server_id": 53, "username": "auuser", "password": "pw"}).status_code == 200
        sess = wm.get_session("auuser @ S53")
        sess.roster = Roster(
            cities=[
                City(id=21936, name="Sylveon", type="Thành", pos_x=10, pos_y=20),
                City(id=21953, name="Leafeon", type="Thành", pos_x=12, pos_y=22),
            ],
            camps=[],
            _generals={},
        )

        # Kiểm tra /api/meta trả army_upgrade_weapons
        meta = client.get("/api/meta").json()
        assert len(meta["army_upgrade_weapons"]) == 10
        assert any(w["src_id"] == 450 and w["dst_id"] == 451 for w in meta["army_upgrade_weapons"])

        # Chưa có mục nào bật -> start lỗi 400
        assert client.post("/api/accounts/auuser%20%40%20S53/tasks/army_upgrade/start").status_code == 400

        # Cấu hình 2 mục ở 2 Thành qua PUT /profile
        r_put = client.put(
            "/api/accounts/auuser%20%40%20S53/profile",
            json={
                "army_upgrade": {
                    "items": [
                        {"city_id": 21936, "weapon_id": 450, "batch_mode": "fixed", "amount": "1000", "reserve": "0", "enabled": True},
                        {"city_id": 21953, "weapon_id": 150, "batch_mode": "fixed", "amount": "500", "reserve": "0", "enabled": True},
                    ]
                }
            },
        )
        assert r_put.status_code == 200

        stocks = {21936: {450: 1000}, 21953: {150: 500}}
        opt_calls = []
        status_seq = [
            {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]},   # GET /status
            {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]},   # loop 1: rảnh -> nâng 450 ở 21936
            {"ret": 0, "p": [824, 3340], "q": [450, 1000, 824, 0]},  # refresh sau OPT 1
            {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]},   # loop 2: rảnh -> chuyển sang 150 ở 21953
            {"ret": 0, "p": [824, 3340], "q": [150, 500, 412, 0]},   # refresh sau OPT 2
            {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]},   # loop 3: rảnh -> cả 2 hết kho -> tự dừng gọn
        ]

        def fake_gw_call(ep, api_id, data=None, **_kw):
            if ep == "Common.ashx" and api_id == 149:
                return status_seq.pop(0) if status_seq else {"ret": 0, "p": [824, 3340], "q": [0, 0, 0, 0]}
            if ep == "Common.ashx" and api_id == 16:
                cid = int((data or {}).get("tid", 0))
                return {"ret": 0, "list": [[wid, f"W{wid}", 1, cnt] for wid, cnt in stocks.get(cid, {}).items()]}
            if ep == "City.ashx" and api_id == 50:
                return {"ret": 0}
            if ep == "OPT.ashx" and api_id == 186:
                wid = int(data["ArmyEquipGID"])
                amt = int(data["Amount"])
                cid = int(sess.session.cookies.get("tid", domain="sg53.dipan.com"))
                opt_calls.append((cid, wid, amt))
                stocks[cid][wid] = max(0, stocks[cid][wid] - amt)
                return {"ret": 0}
            return {"ret": 0}

        monkeypatch.setattr(sess.gateway, "call", fake_gw_call)
        monkeypatch.setattr(sess.gateway, "set_current_city", lambda _cid: {"ret": 0})

        r_st = client.get("/api/accounts/auuser%20%40%20S53/tasks/army_upgrade/status")
        assert r_st.status_code == 200
        assert r_st.json()["state"]["rate_per_1000"] == 824

        r_stk = client.get("/api/accounts/auuser%20%40%20S53/tasks/army_upgrade/stocks?city_id=21936")
        assert r_stk.status_code == 200
        assert r_stk.json()["stocks"]["450"] == 1000

        r_start = client.post("/api/accounts/auuser%20%40%20S53/tasks/army_upgrade/start")
        assert r_start.status_code == 200
        deadline = time.monotonic() + 3.0
        while sess._army_upgrade_running and time.monotonic() < deadline:
            time.sleep(0.02)

        assert opt_calls == [(21936, 450, 1000), (21953, 150, 500)]
        assert sess._army_upgrade_running is False
        assert sess._army_upgrade_status == "Hoàn tất / Hết kho"

        # Kiểm tra /now và /stop
        stocks[21936][450] = 1000
        r_now = client.post(
            "/api/accounts/auuser%20%40%20S53/tasks/army_upgrade/now",
            json={"city_id": 21936, "weapon_id": 450, "batch_mode": "fixed", "amount": 1000, "reserve": 0},
        )
        assert r_now.status_code == 200
        deadline = time.monotonic() + 2.0
        while sess._army_upgrade_once_running and time.monotonic() < deadline:
            time.sleep(0.02)
        assert opt_calls[-1] == (21936, 450, 1000)

        assert client.post("/api/accounts/auuser%20%40%20S53/tasks/army_upgrade/stop").status_code == 200

    wm.graceful_shutdown()
    app_js = (Path(__file__).resolve().parent.parent / "linhvuong" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    for token in ("btn-qg-tab-craft", "btn-qg-tab-upgrade", "btn-tgl-army-upgrade", "au-queue-tbody", "army_upgrade"):
        assert token in app_js


def test_runtime_army_upgrade_locked_and_captcha_stops(tmp_path, monkeypatch):
    _mock_offline(monkeypatch)
    wm = WorkspaceManager(data_dir=tmp_path, acquire_lock=False)
    sess = wm.login_account(server_id=53, username="aucap", password="pw")
    sess.roster = Roster(cities=[City(id=21936, name="Sylveon", type="Thành", pos_x=1, pos_y=1)], camps=[], _generals={})
    sess.profile.army_upgrade.items = [
        ArmyUpgradeItemConfig(city_id=21936, weapon_id=450, batch_mode="max_8h", enabled=True)
    ]

    # 1. p[0] == 0 -> dừng ngay báo chưa đủ cấp Quân Giới Khố
    monkeypatch.setattr(sess.gateway, "call", lambda *a, **kw: {"ret": 0, "p": [0, 0], "q": [0, 0, 0, 0]})
    sess.start_army_upgrade()
    deadline = time.monotonic() + 2.0
    while sess._army_upgrade_running and time.monotonic() < deadline:
        time.sleep(0.02)
    assert sess._army_upgrade_running is False
    assert "323" in sess._army_upgrade_status

    # 2. Captcha 110 -> tạm dừng và bật captcha_required
    monkeypatch.setattr(sess.gateway, "call", lambda *a, **kw: {"ret": 110})
    sess.start_army_upgrade()
    deadline = time.monotonic() + 2.0
    while sess._army_upgrade_running and time.monotonic() < deadline:
        time.sleep(0.02)
    assert sess._army_upgrade_running is False
    assert sess.captcha_required is True
    assert "Captcha" in sess._army_upgrade_status
    wm.graceful_shutdown()


def test_dashboard_army_upgrade_subtab_and_profile_roundtrip():
    if _tkinter is None:
        pytest.skip("tkinter not available")
    session = MagicMock()
    with patch("threading.Thread"):
        try:
            dash = Dashboard(session, 53)
            dash._auto_save_enabled = False
            dash.withdraw()
        except Exception as e:
            pytest.skip(f"Tkinter display error: {e}")
    try:
        roster = Roster(
            cities=[City(id=21936, name="Sylveon", type="Thành", pos_x=10, pos_y=20)],
            camps=[],
            _generals={},
        )
        dash._loaded(roster)

        # Kiểm tra không phá layout test cũ: craft_tree.master.master vẫn là Frame nằm trong bottom_body
        mo_frame = dash.mo_tree.master.master
        craft_frame = dash.craft_tree.master.master
        assert mo_frame.master == craft_frame.master

        # Chuyển sang sub-tab Nâng Cấp Quân Giới và quay lại
        dash._switch_qg_subtab("upgrade")
        assert dash._qg_active_subtab == "upgrade"
        assert dash._au_container.winfo_manager() == "pack"

        dash._au_add_or_update()
        assert len(dash.au_items) == 1
        assert dash.au_items[0].city_id == 21936
        assert dash.au_items[0].weapon_id == 450

        exported = dash._collect_unified_profile()
        assert exported["army_upgrade"]["items"][0]["city_id"] == 21936

        dash.au_items = []
        dash._apply_unified_profile(exported)
        assert len(dash.au_items) == 1
        assert len(dash.au_tree.get_children()) == 1

        dash._switch_qg_subtab("craft")
        assert dash._qg_active_subtab == "craft"
        assert dash._au_container.winfo_manager() == ""
    finally:
        dash.destroy()
