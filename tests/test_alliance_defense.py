"""Kiểm thử toàn diện ADR-0062: Cảnh báo sớm, Thủ Quận Thành & Thủ Huyện Thành Liên Minh."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from linhvuong.accounts import RESUMABLE_TASKS
from linhvuong.alliance_cities import (
    AllianceCityCache,
    MIN_REINFORCE_TROOPS,
    dispatch_reinforce,
    enroll_shire_general,
    fetch_alliance_county_cities,
    fetch_county_alarm,
    fetch_county_defend_info,
    fetch_shire_eligible_generals,
    fetch_shire_enrolled_troops,
    fetch_shire_event,
    parse_alliance_county_cities_html,
    parse_reinforce_preview,
    parse_shire_event,
    preview_reinforce,
    recall_general,
    resolve_county_mid_to_nid,
)
from linhvuong.battle import BattleState
from linhvuong.gateway import NON_IDEMPOTENT_APIS
from linhvuong.notifications import NotificationConfig, clear_alliance_defense_alerts, reset_notified_bosses
from linhvuong.profile import CountyDefenseConfig, Profile, ShireDefenseConfig
from linhvuong.runtime import AccountSession, AUTO_START_TASK_LABELS, LOG_CHANNELS, WorkspaceManager
from linhvuong.tasks.base import CaptchaRequired, WORLD_ACTIVE_STATUSES
from linhvuong.tasks.county_defense import CountyDefenseTask, compute_county_window_status
from linhvuong.tasks.shire_defense import ShireDefenseTask
from linhvuong.web.app import create_app

_UTC8 = timezone(timedelta(hours=8))


def _make_battle_troop_raw(pos: int, user_id: int, general_id: int, name: str, soldiers: int = 5000) -> list:
    # Khớp BattleTroop.from_raw: [pos, pname, uid, gname, gid, ..., fid(8), morale(9), status(10), inf(11), ...]
    raw = [0] * 20
    raw[0] = pos
    raw[1] = f"u{user_id}"
    raw[2] = user_id
    raw[3] = name
    raw[4] = general_id
    raw[8] = 1
    raw[9] = 100
    raw[10] = 0
    raw[11] = soldiers
    raw[13] = soldiers
    return raw


def test_battle_state_expected_side_and_controllable_troops():
    # Khi tướng của tài khoản 1067 đang ở hàng chờ defend_wait (chưa lên ô 11..20)
    data = {
        "ret": 0,
        "site": "武威",
        "mapid": 64589,
        "bout": 1,
        "bout_left": 85,
        "defend_wait": 2,
        "troops": [
            _make_battle_troop_raw(1, 9999, 101, "Địch A"),
            _make_battle_troop_raw(11, 2222, 202, "Đồng minh B"),
        ],
    }
    st_def = BattleState.from_json(data, current_user_id=1067, expected_side="defender")
    assert st_def.is_attacker is False
    assert [t.general_id for t in st_def.our_troops] == [202]
    assert [t.general_id for t in st_def.enemy_troops] == [101]
    # Không được fallback sang điều khiển tướng đồng minh (user_id=2222)
    assert st_def.controllable_troops(1067) == []

    # Khi ret=13 vẫn tôn trọng expected_side="defender"
    st_end = BattleState.from_json({"ret": 13}, current_user_id=1067, expected_side="defender")
    assert st_end.is_ended is True
    assert st_end.is_attacker is False

    # Tương thích ngược với unit test cũ không truyền user_id
    st_legacy = BattleState.from_json(
        {"ret": 0, "troops": [_make_battle_troop_raw(1, 0, 1, "T1")]},
        current_user_id=1067,
    )
    assert len(st_legacy.controllable_troops(1067)) == 1


def test_foundation_constants_and_member_only_surface():
    assert {16, 17, 26, 29}.issubset(WORLD_ACTIVE_STATUSES)
    assert ("OPT.ashx", 182) in NON_IDEMPOTENT_APIS
    assert "shire_defense" in RESUMABLE_TASKS
    assert "county_defense" in RESUMABLE_TASKS
    assert "alliance_defense" in LOG_CHANNELS
    labels = {k for k, _ in AUTO_START_TASK_LABELS}
    assert "shire_defense" in labels and "county_defense" in labels

    # Đảm bảo tuyệt đối không có code gọi API quan chức trong adapter
    src = Path("linhvuong/alliance_cities.py").read_text(encoding="utf-8")
    code_only = src.split('"""', 2)[2]
    assert "183" not in code_only
    assert "184" not in code_only
    assert '"tag": 2' not in code_only and "'tag': 2" not in code_only


def test_alliance_cities_parsers_and_shared_cache():
    s57_144 = {
        "ret": 0,
        "rule": [4, 213, 100, 5, 30, 100, 90],
        "type": 3,
        "stage": 2,
        "left": 600,
        "ally_id": 1,
        "level": 0,
        "shire": [
            [107, "云中", 1, "盖世英雄", 0, "", 0, 0, 2, 197505],
            [422, "咸阳", 12, "种田世家", 0, "", 0, 0, 6, 860368],
        ],
    }
    st = parse_shire_event(s57_144)
    assert st.max_per_member == 5
    assert st.bout_seconds == 90
    assert [s.npccity_id for s in st.defense_shires()] == [107]

    html_sample = """
    <table>
      <tr><td>STT</td></tr>
      <tr><td width="10%">1</td><td class="yellow11">荆州</td>
      <td><a onclick="Dipan.SanGuo.Map.GoToMap(1025932);return false;">x</a></td>
      <td>等级33</td><td>等级1</td></tr>
    </table>
    """
    cities = parse_alliance_county_cities_html(html_sample)
    assert len(cities) == 1
    assert cities[0].mid == 1025932
    assert cities[0].state_name == "荆州"
    assert cities[0].gov_level == 33 and cities[0].wall_level == 1
    assert (cities[0].x, cities[0].y) == (-178, -125)

    pv = parse_reinforce_preview({
        "ret": 0,
        "dest": [496, "县城", 657111, 0, "", 1, "盖世英雄", -178, -125],
        "duration": 2235,
        "money-fee": 6418,
        "generals": [[514167, "NB07", 0, 10000, 0, 0, 85]],
    })
    assert pv.dest_id == 496 and pv.duration_seconds == 2235 and pv.money_fee == 6418

    # Shared cache TTL theo (server_id, ally_id)
    now_box = [1000.0]
    cache = AllianceCityCache(shire_ttl=20.0, time_fn=lambda: now_box[0])
    gw = MagicMock()
    gw.server_id = 57
    gw.call.return_value = s57_144

    r1 = fetch_shire_event(gw, cache=cache, ally_id=1)
    r2 = fetch_shire_event(gw, cache=cache, ally_id=1)
    assert r1 is not None and r2 is not None and gw.call.call_count == 1
    now_box[0] += 25.0
    fetch_shire_event(gw, cache=cache, ally_id=1)
    assert gw.call.call_count == 2

    # resolve_county_mid_to_nid cache
    gw.map_view.return_value = {"npc": [[496, "县城", 2, 1, "盖世英雄", 0]]}
    assert resolve_county_mid_to_nid(gw, 1025932, cache=cache) == 496
    assert resolve_county_mid_to_nid(gw, 1025932, cache=cache) == 496
    assert gw.map_view.call_count == 1


def test_non_idempotent_write_calls():
    gw = MagicMock()
    gw.call.return_value = {"ret": 0}
    ok, ret, _ = enroll_shire_general(gw, 107, 514167)
    assert ok and ret == 0
    assert gw.call.call_args.kwargs.get("retry_on_error") is False

    ok2, ret2, _ = dispatch_reinforce(gw, 15230, 1025932, [1, 2, 3, 4], batch_delay=0.0)
    assert ok2 and ret2 == 0
    assert gw.call.call_count == 3  # 1 enroll + 2 batches (3+1)
    for c in gw.call.call_args_list:
        assert c.kwargs.get("retry_on_error") is False

    # Kiểm tra tham số chính tả gốc lPlusDextY của Common.ashx?id=49
    gw.call.return_value = {
        "ret": 0, "dest": [496, "县城", 1, 0, "", 1, "LM", -178, -125],
        "duration": 100, "money-fee": 500, "generals": [],
    }
    pv, _, _ = preview_reinforce(gw, 15230, -178, -125, [514167])
    assert pv is not None
    payload = gw.call.call_args.args[2]
    assert "lPlusDextY" in payload and payload["lType"] == 2

    ok3, _, _ = recall_general(gw, 514167, 15230)
    assert ok3 and gw.call.call_args.kwargs.get("retry_on_error") is False


def test_shire_defense_early_alerts_enroll_and_pve_pause_restore():
    reset_notified_bosses()
    events: list[dict] = []
    suspended: list[tuple[str, ShireDefenseConfig]] = []
    restored: list[bool] = []

    cfg = ShireDefenseConfig(
        alert_only=False,
        auto_enroll=True,
        auto_battle=False,
        selected_base_ids=[15230],
        max_generals_per_shire=2,
        min_troops=5000,
        min_morale=80,
        early_alert_minutes=[60, 30, 15],
        pause_pve_for_shire_defense=True,
        pause_pve_lead_minutes=20,
    )
    notif = NotificationConfig(desktop_enabled=False, sound_enabled=False, web_enabled=True, telegram_enabled=False)

    gw = MagicMock()
    gw.server_id = 57
    stage_payload = {
        "ret": 0,
        "rule": [4, 213, 100, 5, 30, 100, 90],
        "type": 3,
        "stage": 1,
        "left": 900,  # 15 phút -> kích hoạt cả cảnh báo sớm lẫn tạm dừng PvE
        "ally_id": 1,
        "level": 0,
        "shire": [[107, "云中", 1, "盖世英雄", 0, "", 0, 0, 2, 197505]],
    }

    def fake_call(ep, aid, data=None, **_kw):
        if ep == "Common.ashx" and aid == 144:
            return stage_payload
        if ep == "Common.ashx" and aid == 146:
            return {"ret": 0, "troops": []}
        if ep == "Common.ashx" and aid == 60:
            return {
                "ret": 0,
                "generals": [
                    ["G1", 101, "", 100, 10000, 0, 0, 0, 95, "", 0],
                    ["G2", 102, "", 100, 0, 8000, 0, 0, 90, "", 0],
                    ["LowMorale", 103, "", 100, 20000, 0, 0, 0, 40, "", 0],
                ],
            }
        if ep == "OPT.ashx" and aid == 182:
            return {"ret": 0}
        return {"ret": 0}

    gw.call.side_effect = fake_call

    task = ShireDefenseTask(
        gateway=gw,
        account_key="inti00 @ S57",
        get_config=lambda: cfg,
        get_notification_config=lambda: notif,
        get_combat_config=lambda: MagicMock(),
        get_base_ids=lambda: [15230],
        suspend_pve_cb=lambda k, c: suspended.append((k, c)) or ["binhman"],
        restore_pve_cb=lambda: restored.append(True) or ["binhman"],
        web_event_cb=lambda ev: events.append(ev),
        sleep_fn=lambda _s: None,
    )

    # Pha 1 (15m): phát detected + stage1_pre_enroll + tạm dừng PvE
    delay1 = task.run_once()
    assert delay1 >= 15.0
    assert len(suspended) == 1
    assert any(e["stage_or_kind"] == "detected" for e in events)
    assert any(e["stage_or_kind"] == "stage1_pre_enroll" for e in events)

    # Lặp lại pha 1 cùng mốc không phát trùng
    prev_len = len(events)
    task.run_once()
    assert len(events) == prev_len

    # Chuyển sang pha 2 -> tự báo danh 2 tướng đủ điều kiện (bỏ qua LowMorale)
    stage_payload["stage"] = 2
    stage_payload["left"] = 300
    task.run_once()
    enrolled_calls = [c.args[2] for c in gw.call.call_args_list if c.args[0] == "OPT.ashx" and c.args[1] == 182]
    assert [p["HeroID"] for p in enrolled_calls] == [101, 102]

    # Kết thúc sự kiện (stage=0) -> gọi restore_pve_cb
    stage_payload["stage"] = 0
    stage_payload["left"] = 0
    stage_payload["shire"] = []
    task.run_once()
    assert len(restored) == 1


def test_county_defense_window_alert_reinforce_and_recall():
    reset_notified_bosses()
    events: list[dict] = []
    # 19:40 UTC+8 = 20 phút trước giờ công chiếm 20:00 UTC+8 (18:40 VN)
    now_dt = datetime(2026, 12, 24, 19, 40, 0, tzinfo=_UTC8)
    now_box = [now_dt.timestamp()]
    win = compute_county_window_status(now_box[0])
    assert win["occupy_active"] is False and win["occupy_seconds_to_open"] == 1200

    cfg = CountyDefenseConfig(
        alert_only=False,
        watchlist_nids=[496],
        window_early_alert_minutes=[30, 10],
        auto_reinforce=True,
        auto_battle=False,
        auto_recall=True,
        recall_grace_minutes=5,
        source_base_id=15230,
        general_ids=[514167],
        min_troops=MIN_REINFORCE_TROOPS,
        min_morale=80,
        max_travel_minutes=60,
        only_if_arrives_in_time=True,
    )
    notif = NotificationConfig(desktop_enabled=False, sound_enabled=False, web_enabled=True, telegram_enabled=False)

    alarm_state = {"battle_id": 0, "next_bout_left": 0, "list": [[1, 888, "Địch", 1, "Thành địch", 10, 10, 1800]]}
    stationed = {"inothers": []}
    gw = MagicMock()
    gw.server_id = 57

    def fake_call(ep, aid, data=None, **_kw):
        if ep == "Common.ashx" and aid == 18:
            return {"ret": 0, **alarm_state}
        if ep == "Common.ashx" and aid == 49:
            return {
                "ret": 0,
                "dest": [496, "县城", 1000, 0, "", 1, "LM", -178, -125],
                "duration": 600,  # kịp trước 1800s!
                "money-fee": 1000,
                "generals": [[514167, "NB07", 0, 12000, 0, 0, 90]],
            }
        if ep == "OPT.ashx" and aid == 53:
            return {"ret": 0}
        if ep == "Common.ashx" and aid == 42:
            return {"ret": 0, **stationed}
        if ep == "OPT.ashx" and aid == 40:
            return {"ret": 0}
        return {"ret": 0}

    gw.call.side_effect = fake_call

    task = CountyDefenseTask(
        gateway=gw,
        account_key="inti00 @ S57",
        get_config=lambda: cfg,
        get_notification_config=lambda: notif,
        get_combat_config=lambda: MagicMock(),
        get_county_coords=lambda _nid: (1025932, -178, -125, "Kinh Châu"),
        web_event_cb=lambda ev: events.append(ev),
        now_fn=lambda: now_box[0],
        sleep_fn=lambda _s: None,
    )

    task.run_once()
    assert any(e["kind"] == "county_window" for e in events)
    assert any(e["stage_or_kind"] == "initial" for e in events)
    sent_53 = [c.args[2] for c in gw.call.call_args_list if c.args[0] == "OPT.ashx" and c.args[1] == 53]
    assert len(sent_53) == 1 and sent_53[0]["lType"] == "2"

    # Hết chiến sự -> sau grace period 5 phút sẽ tự triệu hồi
    alarm_state["list"] = []
    stationed["inothers"] = [[0, 1067, "NguyenDao", 496, "Kinh Châu", -178, -125, 514167, "NB07", 0, 12000, 0, 0, 90, 100]]
    task.run_once()
    assert not any(c.args[0] == "OPT.ashx" and c.args[1] == 40 for c in gw.call.call_args_list)

    now_box[0] += 360.0
    task.run_once()
    recalls = [c.args[2] for c in gw.call.call_args_list if c.args[0] == "OPT.ashx" and c.args[1] == 40]
    assert len(recalls) == 1 and recalls[0]["lGeneralID"] == 514167


def test_profile_v2_roundtrip_and_sync_with_bases():
    p = Profile()
    p.alliance_defense.shire.selected_base_ids = [100, 999]
    p.alliance_defense.county.source_base_id = 999
    p.alliance_defense.county.min_troops = 500  # phải tự kẹp >= 10000
    d = p.to_dict()
    p2 = Profile.from_dict(d)
    assert p2.alliance_defense.county.min_troops == 10000

    res = p2.sync_with_bases([SimpleNamespace(id=100, name="Thành 1", is_camp=False)])
    assert res.changed is True
    assert p2.alliance_defense.shire.selected_base_ids == [100]
    assert p2.alliance_defense.county.source_base_id == 100


def test_runtime_pve_pause_manual_override_and_restart_persistence(tmp_path: Path):
    ws = WorkspaceManager(data_dir=tmp_path)
    req = MagicMock()
    sess = AccountSession(
        account_key="u1 @ S57",
        session=req,
        server_id=57,
        username="u1",
        data_dir=tmp_path,
        workspace=ws,
    )
    ws.sessions["u1 @ S57"] = sess

    sess.profile.alliance_defense.shire.selected_base_ids = [15230]
    sess.profile.thao_phat.city_id = 15230
    sess.profile.goi_man.city_id = 15230
    orig_profile_dict = sess.profile.to_dict()

    # Giả lập đang chạy cả thaophat & goiman
    running_map = {"thaophat": True, "goiman": True, "binhman": False}
    sess.engine = MagicMock()
    sess.engine.is_running.side_effect = lambda name: running_map.get(name, False)
    sess.engine.stop.side_effect = lambda name: running_map.__setitem__(name, False)
    sess.resume_tasks = MagicMock(return_value=["thaophat"])

    stopped = sess.suspend_pve_for_shire("shire:type3:ally1:107")
    assert set(stopped) == {"thaophat", "goiman"}
    # Không làm thay đổi profile gốc
    assert sess.profile.to_dict() == orig_profile_dict

    # Đã lưu vào runtime_state.json
    ws._save_runtime_state()
    rstate = json.loads((tmp_path / "runtime_state.json").read_text(encoding="utf-8"))
    assert set(rstate["accounts"]["u1 @ S57"]["shire_suspended_pve"]["tasks"]) == {"thaophat", "goiman"}

    # Người dùng thao tác thủ công lên goiman -> loại khỏi danh sách tự khôi phục
    sess._on_manual_pve_toggle("goiman")
    assert sess._shire_suspended_pve["tasks"] == ["thaophat"]

    # Hết event -> chỉ khôi phục thaophat
    resumed = sess.restore_pve_after_shire()
    assert resumed == ["thaophat"]
    assert sess._shire_suspended_pve is None
    sess.resume_tasks.assert_called_once_with(["thaophat"])


def test_web_alliance_defense_routes(tmp_path: Path):
    ws = WorkspaceManager(data_dir=tmp_path)
    sess = AccountSession(
        account_key="u1 @ S57",
        session=MagicMock(),
        server_id=57,
        username="u1",
        data_dir=tmp_path,
        workspace=ws,
    )
    sess.gateway.call = MagicMock(return_value={
        "ret": 0, "rule": [4, 213, 100, 5, 30, 100, 90],
        "type": 3, "stage": 1, "left": 1800, "ally_id": 1, "level": 0,
        "shire": [[107, "云中", 1, "LM", 0, "", 0, 0, 2, 197505]],
    })
    ws.sessions["u1 @ S57"] = sess

    app = create_app(workspace=ws, allow_no_auth=True, auto_restore=False)
    client = TestClient(app)
    r_status = client.get("/api/accounts/u1%20@%20S57/alliance-defense/status")
    assert r_status.status_code == 200
    assert "county_window" in r_status.json()

    r_ref = client.post("/api/accounts/u1%20@%20S57/alliance-defense/shire/refresh")
    assert r_ref.status_code == 200
    assert r_ref.json()["snapshot"]["shire_state"]["stage"] == 1

    # Deep merge profile.alliance_defense.shire
    r_prof = client.put(
        "/api/accounts/u1%20@%20S57/profile",
        json={"alliance_defense": {"shire": {"pause_pve_lead_minutes": 35}}},
    )
    assert r_prof.status_code == 200
    assert r_prof.json()["profile"]["alliance_defense"]["shire"]["pause_pve_lead_minutes"] == 35
    assert r_prof.json()["profile"]["alliance_defense"]["county"]["min_troops"] == 10000

    # Stop/Start shire & county
    assert client.post("/api/accounts/u1%20@%20S57/alliance-defense/shire/stop").status_code == 200
    assert client.post("/api/accounts/u1%20@%20S57/alliance-defense/county/stop").status_code == 200
    clear_alliance_defense_alerts()


def test_startup_restore_excludes_shire_suspended_pve(tmp_path: Path):
    ws = WorkspaceManager(data_dir=tmp_path)
    rstate = {
        "version": 1,
        "accounts": {
            "u1 @ S57": {
                "running_tasks": ["shire_defense", "binhman", "goiman"],
                "shire_suspended_pve": {
                    "tasks": ["binhman", "goiman"],
                    "event_key": "shire:type3:ally1:107",
                    "suspended_at": 1700000000,
                },
            }
        },
    }
    (tmp_path / "runtime_state.json").write_text(json.dumps(rstate), encoding="utf-8")
    ws.accounts = {
        "u1 @ S57": {
            "server": 57,
            "username": "u1",
            "auto_resume": True,
            "auto_start_tasks": ["binhman"],
        }
    }
    ws.vault = MagicMock()
    ws.vault.is_unlocked.return_value = True
    ws.vault.has_vault_file.return_value = True
    ws.vault.get_entry.return_value = {"password": "pw", "auto_resume": True}

    sess = AccountSession(
        account_key="u1 @ S57",
        session=MagicMock(),
        server_id=57,
        username="u1",
        data_dir=tmp_path,
        workspace=ws,
    )
    sess.resume_tasks = MagicMock(return_value=["shire_defense"])
    ws.login_account = MagicMock(return_value=sess)

    res = ws.auto_restore_on_startup()
    assert res["restored_accounts"] == ["u1 @ S57"]
    assert sess._shire_suspended_pve["tasks"] == ["binhman", "goiman"]
    sess.resume_tasks.assert_called_once_with(["shire_defense"])


def test_review_fixes_milestones_fire_in_sequence():
    reset_notified_bosses()
    events: list[dict] = []
    cfg = ShireDefenseConfig(
        alert_only=True,
        early_alert_minutes=[60, 30, 15],
        pause_pve_for_shire_defense=False,
    )
    notif = NotificationConfig(desktop_enabled=False, sound_enabled=False, web_enabled=True, telegram_enabled=False)
    left_box = [3500]
    gw = MagicMock()
    gw.server_id = 57
    gw.call.side_effect = lambda ep, aid, *_a, **_kw: {
        "ret": 0, "rule": [4, 213, 100, 5, 30, 100, 90],
        "type": 3, "stage": 1, "left": left_box[0], "ally_id": 1, "level": 0,
        "shire": [[107, "云中", 1, "LM", 0, "", 0, 0, 2, 197505]],
    }
    task = ShireDefenseTask(
        gateway=gw,
        account_key="u1 @ S57",
        get_config=lambda: cfg,
        get_notification_config=lambda: notif,
        get_combat_config=lambda: MagicMock(),
        get_base_ids=lambda: [15230],
        web_event_cb=lambda ev: events.append(ev),
        sleep_fn=lambda _s: None,
    )
    for sec in (3500, 1700, 800):
        left_box[0] = sec
        task.run_once()
    milestones = [e["milestone"] for e in events if e["stage_or_kind"] == "stage1_pre_enroll"]
    assert milestones == ["60m", "30m", "15m"]

    # County window milestones 30m -> 10m
    c_events: list[dict] = []
    c_cfg = CountyDefenseConfig(alert_only=True, watchlist_nids=[496], window_early_alert_minutes=[30, 10])
    now_box = [datetime(2026, 12, 24, 19, 35, 0, tzinfo=_UTC8).timestamp()]  # 25m trước 20:00
    c_gw = MagicMock()
    c_gw.server_id = 57
    c_gw.call.return_value = {"ret": 0, "battle_id": 0, "next_bout_left": 0, "list": []}
    c_task = CountyDefenseTask(
        gateway=c_gw,
        account_key="u1 @ S57",
        get_config=lambda: c_cfg,
        get_notification_config=lambda: notif,
        get_combat_config=lambda: MagicMock(),
        get_county_coords=lambda _n: (1025932, -178, -125, "Kinh Châu"),
        web_event_cb=lambda ev: c_events.append(ev),
        now_fn=lambda: now_box[0],
        sleep_fn=lambda _s: None,
    )
    c_task.run_once()
    now_box[0] = datetime(2026, 12, 24, 19, 52, 0, tzinfo=_UTC8).timestamp()  # 8m trước 20:00
    c_task.run_once()
    c_ms = [e["milestone"] for e in c_events if e["kind"] == "county_window" and e["stage_or_kind"] == "occupy"]
    assert c_ms == ["30m", "10m"]


def test_review_fixes_strict_validators_and_defend_info_unwrap():
    gw = MagicMock()
    gw._sleep = lambda _s: None
    gw.call.return_value = {"ret": 0}  # thiếu khóa bắt buộc "shire" / "list" / "battle_id"
    assert fetch_shire_event(gw, force=True) is None
    assert fetch_county_alarm(gw, 496, force=True) is None

    gw.get_user_id.return_value = 1067
    gw.rest_get.return_value = {
        "ret": 0,
        "data": {"m_lwall_level": 5, "m_lcurrent": 120, "m_lmax": 500, "m_ltrap": 10},
    }
    info = fetch_county_defend_info(gw, 496)
    assert info is not None
    assert info["wall_level"] == 5 and info["current"] == 120 and info["max"] == 500 and info["trap"] == 10


def test_review_fixes_shire_stage3_requires_selected_troop():
    reset_notified_bosses()
    cfg = ShireDefenseConfig(alert_only=False, auto_battle=True)
    notif = NotificationConfig(desktop_enabled=False, sound_enabled=False, web_enabled=False, telegram_enabled=False)
    enrolled_rows = [[1, 1067, "u", 101, "T1", "", 0, 100, 5000, 0, 0, 0, 100]]  # row[6] selected=0
    gw = MagicMock()
    gw.server_id = 57
    gw.call.side_effect = lambda ep, aid, *_a, **_kw: (
        {
            "ret": 0, "rule": [4, 213, 100, 5, 30, 100, 90],
            "type": 3, "stage": 3, "left": 300, "ally_id": 1, "level": 0,
            "shire": [[107, "云中", 1, "LM", 0, "", 0, 30, 2, 197505]],
        }
        if aid == 144
        else {"ret": 0, "troops": enrolled_rows}
    )
    task = ShireDefenseTask(
        gateway=gw,
        account_key="u1 @ S57",
        get_config=lambda: cfg,
        get_notification_config=lambda: notif,
        get_combat_config=lambda: MagicMock(),
        get_base_ids=lambda: [15230],
        sleep_fn=lambda _s: None,
    )
    with patch("linhvuong.tasks.shire_defense.BattleEngine") as mock_eng:
        task.run_once()
        mock_eng.assert_not_called()

        enrolled_rows[0][6] = 1  # selected=1
        task.run_once()
        mock_eng.assert_called_once()
        mock_eng.return_value.track_battle.assert_called_once()


def test_review_fixes_county_stationed_battle_and_eta_without_general_ids():
    reset_notified_bosses()
    events: list[dict] = []
    cfg = CountyDefenseConfig(
        alert_only=False,
        watchlist_nids=[496],
        auto_reinforce=False,
        auto_battle=True,
        source_base_id=15230,
        general_ids=[],  # trống -> phải lấy qua get_eligible_generals để tính ETA
    )
    notif = NotificationConfig(desktop_enabled=False, sound_enabled=False, web_enabled=True, telegram_enabled=False)
    gw = MagicMock()
    gw.server_id = 57
    gw.call.side_effect = lambda ep, aid, *_a, **_kw: (
        {
            "ret": 0, "battle_id": 777, "next_bout_left": 25,
            "list": [[1, 888, "Địch", 1, "Thành địch", 10, 10, 900]],
        }
        if aid == 18
        else (
            {
                "ret": 0,
                "dest": [496, "县城", 1000, 0, "", 1, "LM", -178, -125],
                "duration": 420,
                "money-fee": 500,
                "generals": [[514167, "NB07", 0, 12000, 0, 0, 90]],
            }
            if aid == 49
            else {
                "ret": 0,
                "inothers": [[0, 1067, "u1", 496, "Kinh Châu", -178, -125, 514167, "NB07", 0, 12000, 0, 0, 90, 100]],
            }
        )
    )
    task = CountyDefenseTask(
        gateway=gw,
        account_key="u1 @ S57",
        get_config=lambda: cfg,
        get_notification_config=lambda: notif,
        get_combat_config=lambda: MagicMock(),
        get_county_coords=lambda _n: (1025932, -178, -125, "Kinh Châu"),
        get_eligible_generals=lambda _b, _c: [514167],
        web_event_cb=lambda ev: events.append(ev),
        sleep_fn=lambda _s: None,
    )
    with patch("linhvuong.tasks.county_defense.BattleEngine") as mock_eng:
        task.run_once()
        mock_eng.assert_called_once()
        mock_eng.return_value.track_battle.assert_called_once()
    assert any("KỊP" in e.get("body", "") for e in events if e.get("stage_or_kind") == "initial")


def test_review_fixes_reinforce_validation_and_resolve_captcha_409(tmp_path: Path):
    ws = WorkspaceManager(data_dir=tmp_path)
    sess = AccountSession(
        account_key="u1 @ S57",
        session=MagicMock(),
        server_id=57,
        username="u1",
        data_dir=tmp_path,
        workspace=ws,
    )
    sess._county_cities = [
        parse_alliance_county_cities_html(
            '<table><tr></tr><tr><td>1</td><td>荆州</td>'
            '<td><a onclick="Dipan.SanGuo.Map.GoToMap(1025932);return false;">x</a></td>'
            '<td>等级33</td><td>等级1</td></tr></table>'
        )[0]
    ]
    sess._county_cities[0].nid = 496
    sess.profile.alliance_defense.county.max_money_fee = 5000
    sess.gateway.call = MagicMock(return_value={
        "ret": 0,
        "dest": [496, "县城", 1000, 0, "", 1, "LM", -178, -125],
        "duration": 600,
        "money-fee": 8000,  # vượt max_money_fee=5000
        "generals": [[514167, "NB07", 0, 12000, 0, 0, 90]],
    })
    with pytest.raises(ValueError, match="vượt hạn mức"):
        sess.reinforce_county_now(496, 15230, [514167])

    sess.profile.alliance_defense.county.max_money_fee = 0
    sess.gateway.call = MagicMock(return_value={
        "ret": 0,
        "dest": [496, "县城", 1000, 0, "", 1, "LM", -178, -125],
        "duration": 600,
        "money-fee": 500,
        "generals": [[514167, "NB07", 0, 5000, 0, 0, 90]],  # < 10.000 binh
    })
    with pytest.raises(ValueError, match="10,000"):
        sess.reinforce_county_now(496, 15230, [514167])

    # Endpoint /county/resolve trả HTTP 409 khi gặp CaptchaRequired
    sess.resolve_county_nid = MagicMock(side_effect=CaptchaRequired("captcha"))
    ws.sessions["u1 @ S57"] = sess
    client = TestClient(create_app(workspace=ws, allow_no_auth=True, auto_restore=False))
    r = client.post("/api/accounts/u1%20@%20S57/alliance-defense/county/resolve", json={"mid": 1025932})
    assert r.status_code == 409


def test_review_fixes_app_js_no_stray_battle_subtab_bar():
    js = Path("linhvuong/web/static/app.js").read_text(encoding="utf-8")
    for fn_name in ("renderThaoPhatTab", "renderGoiManTab", "renderOverviewTab", "renderNienThuTab"):
        idx = js.index(f"function {fn_name}(")
        snippet = js[idx:idx + 1200]
        assert "renderBattleSubTabBar()" not in snippet, f"Stray renderBattleSubTabBar() in {fn_name}"


def test_fetch_alliance_county_cities_uses_get_html_and_recovers_from_login_redirect():
    from linhvuong.gateway import GatewayClient

    login_html = (
        '<!DOCTYPE html><html lang="zh-CN"><head>'
        '<title>通行证登录 - 兵临城下</title></head></html>'
    )
    real_html = """
    <table>
      <tr><td>STT</td></tr>
      <tr><td width="10%">1</td><td class="yellow11">荆州</td>
      <td><a onclick="Dipan.SanGuo.Map.GoToMap(1025932);return false;">x</a></td>
      <td>等级33</td><td>等级1</td></tr>
    </table>
    """

    class _Resp:
        def __init__(self, text, status_code=200, url=""):
            self.text = text
            self.status_code = status_code
            self.url = url
            self.history = []
            self.headers = {}
            self.encoding = None

    class _Sess:
        def __init__(self):
            self.responses = [
                _Resp(login_html, 200, "http://sg53.dipan.com/login.html"),
                _Resp(real_html, 200, "http://sg53.dipan.com/Interfaces/Alliance_npc_cities.aspx"),
            ]
            self.calls = 0

        def get(self, url, params=None, headers=None, timeout=None):
            self.calls += 1
            return self.responses.pop(0)

    sess = _Sess()
    relogins = []
    gw = GatewayClient(
        53,
        sess,
        sleep=lambda _s: None,
        relogin_callback=lambda: relogins.append(True) or True,
    )
    cities = fetch_alliance_county_cities(gw, force=True)
    assert len(relogins) == 1
    assert sess.calls == 2
    assert cities is not None and len(cities) == 1
    assert cities[0].mid == 1025932

