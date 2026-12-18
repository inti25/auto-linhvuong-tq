import json
import pytest
from pathlib import Path

from linhvuong.profile import (
    BuildingProfile,
    CityBuildingConfig,
    CombatProfile,
    Profile,
    ProfileStore,
    ResearchProfile,
    ThaoPhatProfile,
)


def test_profile_default_values():
    prof = Profile()
    assert prof.version == 1
    assert prof.building.slots == 3
    assert prof.building.auto_boost is True
    assert prof.research.interval == "30"
    assert prof.thao_phat.min_morale == "95"
    assert prof.thao_phat.auto_recruit is True
    assert prof.combat.auto_counter_formation is True
    assert prof.combat.formation_window_seconds == "15"


def test_profile_to_dict_and_from_dict_roundtrip():
    prof = Profile()
    prof.building.slots = 5
    prof.building.cities["101"] = CityBuildingConfig(
        name="Thành Chủ",
        enabled=True,
        resource=False,
        plans=[{"pid": 1, "gid": 1, "target_level": 20, "name": "Quan Phủ"}],
    )
    prof.research.techs = [{"id": 1, "target_level": 20, "name": "Khai Khoáng"}]
    prof.thao_phat.target_infantry = "8000"
    prof.thao_phat.target_cavalry = "2000"

    d = prof.to_dict()
    assert d["version"] == 1
    assert d["building"]["slots"] == 5
    assert "101" in d["building"]["cities"]
    assert d["building"]["cities"]["101"]["name"] == "Thành Chủ"

    loaded = Profile.from_dict(d)
    assert loaded.building.slots == 5
    assert "101" in loaded.building.cities
    assert loaded.building.cities["101"].name == "Thành Chủ"
    assert len(loaded.building.cities["101"].plans) == 1
    assert loaded.thao_phat.target_infantry == "8000"
    assert loaded.thao_phat.target_cavalry == "2000"


def test_profile_legacy_format_compatibility():
    legacy_data = {
        "plans": [{"pid": 2, "gid": 2, "target_level": 10}],
        "techs": [{"id": 5, "target_level": 15}],
        "cities": {
            "202": {"name": "Doanh Trại", "enabled": True, "plans": []}
        },
    }
    prof = Profile.from_dict(legacy_data)
    assert len(prof.building.plans) == 1
    assert prof.building.plans[0]["gid"] == 2
    assert len(prof.research.techs) == 1
    assert prof.research.techs[0]["id"] == 5
    assert "202" in prof.building.cities
    assert prof.building.cities["202"].name == "Doanh Trại"


def test_profile_store_default_profile_name():
    assert ProfileStore.default_profile_name() == "auto_profile.json"
    assert ProfileStore.default_profile_name("player1", 10) == "auto_profile_player1_10.json"


def test_profile_store_save_and_load(tmp_path: Path):
    target = tmp_path / "test_profile.json"
    prof = Profile()
    prof.building.slots = 4
    prof.thao_phat.mission_idx = 3

    saved_path = ProfileStore.save(prof, target)
    assert saved_path == target
    assert target.exists()

    # Check tmp files are cleaned up
    tmp_files = list(tmp_path.glob("*.tmp*"))
    assert len(tmp_files) == 0

    loaded = ProfileStore.load(target)
    assert loaded.building.slots == 4
    assert loaded.thao_phat.mission_idx == 3


def test_profile_store_load_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        ProfileStore.load(Path("non_existent_profile_file_12345.json"))


def test_profile_binh_man_and_goi_man_fields():
    data = {
        "binh_man": {
            "mode": 2,
            "radius": "12",
            "threshold": "40",
            "mantypes": "5,6,7",
        },
        "goi_man": {
            "target_type": 8,  # Đột Quyết
            "radius": "7",
            "interval": "15",
        },
    }
    prof = Profile.from_dict(data)
    assert prof.binh_man.mode == 2
    assert prof.binh_man.radius == "12"
    assert prof.binh_man.threshold == "40"
    assert prof.binh_man.mantypes == "5,6,7"

    assert prof.goi_man.target_type == 8
    assert prof.goi_man.radius == "7"
    assert prof.goi_man.interval == "15"

    d = prof.to_dict()
    assert d["binh_man"]["mode"] == 2
    assert d["goi_man"]["target_type"] == 8
    assert "goi_dan" not in d


def test_profile_target_types_multiselect_roundtrip():
    data = {
        "binh_man": {
            "mode": 1,
            "mantypes": "7,8,9,10,301",
            "target_types": [7, 8, 9, 10, 301],
        },
        "goi_man": {
            "target_types": [7, 8, 301],
            "radius": "6",
        },
    }
    prof = Profile.from_dict(data)
    assert prof.binh_man.target_types == [7, 8, 9, 10, 301]
    assert prof.binh_man.mantypes == "7,8,9,10,301"

    assert prof.goi_man.target_types == [7, 8, 301]
    assert prof.goi_man.target_type == 7  # first type

    d = prof.to_dict()
    assert d["binh_man"]["target_types"] == [7, 8, 9, 10, 301]
    assert d["goi_man"]["target_types"] == [7, 8, 301]
    assert d["goi_man"]["target_type"] == 7


def test_profile_binh_man_and_goi_man_generals_roundtrip():
    data = {
        "binh_man": {
            "mode": 1,
            "generals": [417506, 417520, 99999],
        },
        "goi_man": {
            "generals": [417506, "invalid", 417513],
        },
    }
    prof = Profile.from_dict(data)
    assert prof.binh_man.generals == [417506, 417520, 99999]
    assert prof.goi_man.generals == [417506, 417513]

    d = prof.to_dict()
    assert d["binh_man"]["generals"] == [417506, 417520, 99999]
    assert d["goi_man"]["generals"] == [417506, 417513]


def test_profile_legacy_goi_dan_key_migrates_to_goi_man(tmp_path):
    legacy_payload = {
        "version": 1,
        "goi_dan": {
            "city_id": 10254,
            "mode_idx": 2,
            "radius": "9",
            "auto_recover": False,
            "interval": "15",
            "target_type": 7,
            "target_types": [7, 8],
            "generals": [6330, 6331],
            "target_infantry": "1200",
            "target_cavalry": "800",
            "target_archers": "400",
            "auto_recruit": False,
            "auto_morale": False,
            "even_troops": True,
            "min_morale": "92",
            "auto_swap_tactician": True,
            "min_tactician_stamina": "45",
            "attack_action_mode": "fixed",
            "action_combo_idx": 4,
            "caller_enabled": True,
            "caller_username": "helper_old",
            "scan_full_map": False,
        },
    }
    legacy_path = tmp_path / "auto_profile_old_53.json"
    legacy_path.write_text(json.dumps(legacy_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    prof = ProfileStore.load(legacy_path)
    gm = prof.goi_man
    assert gm.city_id == 10254
    assert gm.mode_idx == 2
    assert gm.radius == "9"
    assert gm.auto_recover is False
    assert gm.interval == "15"
    assert gm.target_type == 7
    assert gm.target_types == [7, 8]
    assert gm.generals == [6330, 6331]
    assert gm.target_infantry == "1200"
    assert gm.target_cavalry == "800"
    assert gm.target_archers == "400"
    assert gm.auto_recruit is False
    assert gm.auto_morale is False
    assert gm.even_troops is True
    assert gm.min_morale == "92"
    assert gm.auto_swap_tactician is True
    assert gm.min_tactician_stamina == "45"
    assert gm.attack_action_mode == "fixed"
    assert gm.action_combo_idx == 4
    assert gm.caller_enabled is True
    assert gm.caller_username == "helper_old"
    assert gm.scan_full_map is False

    ProfileStore.save(prof, legacy_path)
    saved_json = json.loads(legacy_path.read_text(encoding="utf-8"))
    assert "goi_man" in saved_json
    assert "goi_dan" not in saved_json
    assert saved_json["goi_man"]["city_id"] == 10254
    assert saved_json["goi_man"]["caller_username"] == "helper_old"

    # Nếu bản ghi hỗn hợp có goi_man={} rỗng kèm goi_dan có dữ liệu -> vẫn ưu tiên dữ liệu goi_dan
    merged = Profile.from_dict({"goi_man": {}, "goi_dan": {"city_id": 10254, "radius": "11"}})
    assert merged.goi_man.city_id == 10254
    assert merged.goi_man.radius == "11"


def test_profile_binh_man_and_goi_man_army_provisioning_fields():
    # Kiểm tra giá trị mặc định chuẩn: 0 / 0 / 0
    prof = Profile()
    assert prof.binh_man.target_infantry == "0"
    assert prof.binh_man.target_cavalry == "0"
    assert prof.binh_man.target_archers == "0"
    assert prof.binh_man.auto_recruit is True
    assert prof.binh_man.auto_morale is True
    assert prof.binh_man.min_morale == "95"

    assert prof.goi_man.target_infantry == "0"
    assert prof.goi_man.target_cavalry == "0"
    assert prof.goi_man.target_archers == "0"
    assert prof.goi_man.auto_recruit is True
    assert prof.goi_man.auto_morale is True
    assert prof.goi_man.min_morale == "95"

    # Kiểm tra roundtrip to_dict và from_dict
    data = {
        "binh_man": {
            "target_infantry": "3000",
            "target_cavalry": "1000",
            "target_archers": "500",
            "auto_recruit": False,
            "auto_morale": True,
            "min_morale": "90",
        },
        "goi_man": {
            "target_infantry": "1500",
            "target_cavalry": "2500",
            "target_archers": "0",
            "auto_recruit": True,
            "auto_morale": False,
            "min_morale": "85",
        },
    }
    loaded = Profile.from_dict(data)
    assert loaded.binh_man.target_infantry == "3000"
    assert loaded.binh_man.target_cavalry == "1000"
    assert loaded.binh_man.target_archers == "500"
    assert loaded.binh_man.auto_recruit is False
    assert loaded.binh_man.auto_morale is True
    assert loaded.binh_man.min_morale == "90"

    assert loaded.goi_man.target_infantry == "1500"
    assert loaded.goi_man.target_cavalry == "2500"
    assert loaded.goi_man.target_archers == "0"
    assert loaded.goi_man.auto_recruit is True
    assert loaded.goi_man.auto_morale is False
    assert loaded.goi_man.min_morale == "85"

    d = loaded.to_dict()
    assert d["binh_man"]["target_infantry"] == "3000"
    assert d["goi_man"]["target_cavalry"] == "2500"


def test_binh_man_multi_base_profile():
    from linhvuong.profile import BaseBinhManConfig
    prof = Profile()
    prof.binh_man.bases["101"] = BaseBinhManConfig(
        name="Thành Chủ",
        enabled=True,
        mode=2,
        radius="8",
        target_types=[1, 2, 3],
        generals=[10, 11, 12],
        target_infantry="5000",
    )
    prof.binh_man.bases["-999"] = BaseBinhManConfig(
        name="Doanh Trại Tiền Tuyến",
        enabled=False,
        mode=1,
        radius="15",
        camp_id="999",
        parent_city_id="101",
        target_types=[7, 8, 9, 10],
        generals=[20, 21],
        target_cavalry="8000",
    )

    d = prof.to_dict()
    assert "101" in d["binh_man"]["bases"]
    assert "-999" in d["binh_man"]["bases"]
    assert d["binh_man"]["bases"]["101"]["name"] == "Thành Chủ"
    assert d["binh_man"]["bases"]["101"]["enabled"] is True
    assert d["binh_man"]["bases"]["101"]["mode"] == 2
    assert d["binh_man"]["bases"]["-999"]["mode"] == 1
    assert d["binh_man"]["bases"]["-999"]["target_cavalry"] == "8000"

    loaded = Profile.from_dict(d)
    assert len(loaded.binh_man.bases) == 2
    b101 = loaded.binh_man.bases["101"]
    assert b101.name == "Thành Chủ"
    assert b101.enabled is True
    assert b101.generals == [10, 11, 12]
    assert b101.target_infantry == "5000"

    b999 = loaded.binh_man.bases["-999"]
    assert b999.name == "Doanh Trại Tiền Tuyến"
    assert b999.enabled is False
    assert b999.camp_id == "999"
    assert b999.parent_city_id == "101"
    assert b999.target_cavalry == "8000"


def test_notification_and_combat_profile_roundtrip():
    prof = Profile()
    prof.combat.auto_capture_boss = True
    prof.combat.capture_boss_max_morale = "55"
    prof.notifications.notify_desktop_toast = True
    prof.notifications.notify_sound = False
    prof.notifications.notify_telegram = True
    prof.notifications.telegram_bot_token = "12345:TOKEN"
    prof.notifications.telegram_chat_id = "-100123456"

    d = prof.to_dict()
    assert d["combat"]["auto_capture_boss"] is True
    assert d["combat"]["capture_boss_max_morale"] == "55"
    assert d["notifications"]["notify_desktop_toast"] is True
    assert d["notifications"]["notify_sound"] is False
    assert d["notifications"]["notify_telegram"] is True
    assert d["notifications"]["telegram_bot_token"] == "12345:TOKEN"
    assert d["notifications"]["telegram_chat_id"] == "-100123456"

    loaded = Profile.from_dict(d)
    assert loaded.combat.auto_capture_boss is True
    assert loaded.combat.capture_boss_max_morale == "55"
    assert loaded.notifications.notify_desktop_toast is True
    assert loaded.notifications.notify_sound is False
    assert loaded.notifications.notify_telegram is True
    assert loaded.notifications.telegram_bot_token == "12345:TOKEN"
    assert loaded.notifications.telegram_chat_id == "-100123456"


def test_nien_thu_profile_defaults_and_roundtrip(tmp_path):
    from linhvuong.profile import NienThuProfile, ProfileStore

    legacy = Profile.from_dict({"version": 1})
    assert isinstance(legacy.nien_thu, NienThuProfile)
    assert legacy.nien_thu.city_id == 0
    assert legacy.nien_thu.generals == []
    assert legacy.nien_thu.min_morale == "95"
    assert legacy.nien_thu.use_world_chat is True
    assert legacy.nien_thu.run_immediately is True
    assert legacy.nien_thu.enabled is False

    prof = Profile()
    prof.nien_thu = NienThuProfile(
        city_id=21936,
        generals=[103242, 103243],
        target_infantry="1000",
        target_cavalry="500",
        target_archers="2000",
        auto_recruit=True,
        auto_morale=True,
        min_morale="90",
        speed_up_march=True,
        speed_up_return=True,
        stop_on_jade=True,
        use_world_chat=False,
        run_immediately=False,
        enabled=True,
    )

    path = tmp_path / "profile.json"
    ProfileStore.save(prof, path)
    loaded = ProfileStore.load(path)

    nt = loaded.nien_thu
    assert nt.city_id == 21936
    assert nt.generals == [103242, 103243]
    assert nt.target_infantry == "1000"
    assert nt.target_cavalry == "500"
    assert nt.target_archers == "2000"
    assert nt.auto_recruit is True
    assert nt.auto_morale is True
    assert nt.min_morale == "90"
    assert nt.speed_up_march is True
    assert nt.speed_up_return is True
    assert nt.stop_on_jade is True
    assert nt.use_world_chat is False
    assert nt.run_immediately is False
    assert nt.enabled is True


def test_goi_man_and_binh_man_attack_action_profile_roundtrip():
    from linhvuong.profile import BaseBinhManConfig

    # Giá trị mặc định
    prof = Profile()
    assert prof.goi_man.attack_action_mode == "adaptive"
    assert prof.goi_man.action_combo_idx == 0
    assert prof.binh_man.attack_action_mode == "adaptive"
    assert prof.binh_man.action_combo_idx == 0
    default_base = BaseBinhManConfig()
    assert default_base.attack_action_mode == "adaptive"
    assert default_base.action_combo_idx == 0

    # Thiết lập Phản kích (14 - index 4) & Đột kích (10 - index 2) và kiểm tra roundtrip
    prof.goi_man.attack_action_mode = "fixed"
    prof.goi_man.action_combo_idx = 4
    prof.binh_man.attack_action_mode = "fixed"
    prof.binh_man.action_combo_idx = 4
    prof.binh_man.bases["101"] = BaseBinhManConfig(
        name="Thành Chủ",
        enabled=True,
        mode=2,
        attack_action_mode="fixed",
        action_combo_idx=4,
    )
    prof.binh_man.bases["-999"] = BaseBinhManConfig(
        name="Trại Tiền Tuyến",
        enabled=True,
        mode=1,
        attack_action_mode="fixed",
        action_combo_idx=2,
    )

    loaded = Profile.from_dict(prof.to_dict())
    assert loaded.goi_man.attack_action_mode == "fixed"
    assert loaded.goi_man.action_combo_idx == 4
    assert loaded.binh_man.attack_action_mode == "fixed"
    assert loaded.binh_man.action_combo_idx == 4
    assert loaded.binh_man.bases["101"].attack_action_mode == "fixed"
    assert loaded.binh_man.bases["101"].action_combo_idx == 4
    assert loaded.binh_man.bases["-999"].attack_action_mode == "fixed"
    assert loaded.binh_man.bases["-999"].action_combo_idx == 2


def test_even_troops_profile_defaults_and_roundtrip():
    from linhvuong.profile import BaseBinhManConfig, BinhManProfile, GoiManProfile

    prof = Profile()
    assert prof.goi_man.even_troops is False
    assert prof.binh_man.even_troops is False
    assert BaseBinhManConfig().even_troops is False
    assert GoiManProfile.from_dict({"city_id": 101}).even_troops is False
    assert BinhManProfile.from_dict({"mode": 2}).even_troops is False

    prof.goi_man.even_troops = True
    prof.binh_man.even_troops = True
    prof.binh_man.bases["101"] = BaseBinhManConfig(name="T1", enabled=True, mode=2, even_troops=True)
    loaded = Profile.from_dict(prof.to_dict())
    assert loaded.goi_man.even_troops is True
    assert loaded.binh_man.even_troops is True
    assert loaded.binh_man.bases["101"].even_troops is True


def test_sync_with_bases_prunes_deleted_adds_new_and_updates_names():
    from linhvuong.profile import BaseBinhManConfig, CityCraftConfig
    from linhvuong.roster import City

    prof = Profile()
    prof.building.cities = {
        "10129": CityBuildingConfig(name="Cũ", enabled=False, resource=False, plans=[{"pid": 1, "gid": 1, "target_level": 20}]),
        "10229": CityBuildingConfig(name="", enabled=True, resource=True, plans=[{"pid": 1, "gid": 1, "target_level": 20}]),
        "-500": CityBuildingConfig(name="Trại cũ", enabled=True, resource=False, plans=[]),
    }
    prof.resource.resource_cities = [10129, 10229, -500]
    prof.research.city_id = 10229
    prof.thao_phat.city_id = 10229
    prof.goi_man.city_id = 10229
    prof.nien_thu.city_id = 10229
    prof.binh_man.current_base_id = -500
    prof.binh_man.bases = {
        "10129": BaseBinhManConfig(name="Cũ", enabled=False, parent_city_id="10229"),
        "10229": BaseBinhManConfig(name="Đã mất", enabled=True),
        "-500": BaseBinhManConfig(name="Trại cũ", enabled=True, camp_id="-500"),
    }
    prof.crafting.cities = {
        "10129": CityCraftConfig(city_id=10129, enabled=True),
        "10229": CityCraftConfig(city_id=10229, enabled=True),
        "-600": CityCraftConfig(city_id=-600, enabled=True),
    }

    live_bases = [
        City(id=10129, name="1", type="Thành"),
        City(id=10254, name="TT", type="Thành"),
        City(id=-600, name="Trại Mới", type="Doanh trại"),
    ]
    res = prof.sync_with_bases(live_bases)

    assert res.changed is True
    assert set(res.removed_ids) == {10229, -500, -600}
    assert set(res.added_ids) == {10254, -600}
    assert 10129 in res.renamed_ids

    assert list(prof.building.cities.keys()) == ["10129", "10254", "-600"]
    assert prof.building.cities["10129"].name == "1"
    assert prof.building.cities["10129"].enabled is False
    assert prof.building.cities["10254"].name == "TT"
    assert prof.building.cities["10254"].enabled is False
    assert prof.building.cities["-600"].name == "Trại Mới"
    assert prof.building.cities["-600"].enabled is False

    assert prof.resource.resource_cities == [10129]
    assert prof.research.city_id == 10129
    assert prof.thao_phat.city_id == 10129
    assert prof.goi_man.city_id == 10129
    assert prof.nien_thu.city_id == 10129

    assert list(prof.binh_man.bases.keys()) == ["10129"]
    assert prof.binh_man.bases["10129"].name == "1"
    assert prof.binh_man.bases["10129"].parent_city_id == "10129"
    assert prof.binh_man.current_base_id == 10129

    assert list(prof.crafting.cities.keys()) == ["10129"]


def test_sync_with_bases_empty_roster_does_not_prune():
    prof = Profile()
    prof.building.cities["10129"] = CityBuildingConfig(name="1", enabled=True, resource=True)
    prof.resource.resource_cities = [10129]
    prof.research.city_id = 10129

    res = prof.sync_with_bases([])
    assert res.changed is False
    assert "10129" in prof.building.cities
    assert prof.resource.resource_cities == [10129]
    assert prof.research.city_id == 10129


def test_sync_with_bases_initializes_first_enabled_when_empty():
    from linhvuong.roster import City

    prof = Profile()
    res = prof.sync_with_bases([
        City(id=10129, name="1", type="Thành"),
        City(id=10254, name="TT", type="Thành"),
    ])
    assert res.changed is True
    assert prof.building.cities["10129"].enabled is True
    assert prof.building.cities["10254"].enabled is False


def test_auto_swap_tactician_profile_defaults_and_roundtrip():
    from linhvuong.profile import BaseBinhManConfig, BinhManProfile, GoiManProfile

    # Giá trị mặc định và tương thích ngược với hồ sơ cũ chưa có trường mới
    prof = Profile()
    assert prof.goi_man.auto_swap_tactician is False
    assert prof.goi_man.min_tactician_stamina == "30"
    assert prof.binh_man.auto_swap_tactician is False
    assert prof.binh_man.min_tactician_stamina == "30"
    legacy_base = BaseBinhManConfig.from_dict({"enabled": True, "mode": 2})
    assert legacy_base.auto_swap_tactician is False
    assert legacy_base.min_tactician_stamina == "30"
    legacy_gm = GoiManProfile.from_dict({"city_id": 101})
    assert legacy_gm.auto_swap_tactician is False
    assert legacy_gm.min_tactician_stamina == "30"
    legacy_bm = BinhManProfile.from_dict({"mode": 1})
    assert legacy_bm.auto_swap_tactician is False
    assert legacy_bm.min_tactician_stamina == "30"

    # Roundtrip cấu hình mới
    prof.goi_man.auto_swap_tactician = True
    prof.goi_man.min_tactician_stamina = "45"
    prof.binh_man.auto_swap_tactician = True
    prof.binh_man.min_tactician_stamina = "50"
    prof.binh_man.bases["101"] = BaseBinhManConfig(
        name="Thanh1",
        enabled=True,
        mode=2,
        auto_swap_tactician=True,
        min_tactician_stamina="35",
    )

    loaded = Profile.from_dict(prof.to_dict())
    assert loaded.goi_man.auto_swap_tactician is True
    assert loaded.goi_man.min_tactician_stamina == "45"
    assert loaded.binh_man.auto_swap_tactician is True
    assert loaded.binh_man.min_tactician_stamina == "50"
    assert loaded.binh_man.bases["101"].auto_swap_tactician is True
    assert loaded.binh_man.bases["101"].min_tactician_stamina == "35"


def test_training_profile_defaults_dedup_order_and_roundtrip():
    from linhvuong.profile import TrainingProfile

    # Tương thích ngược với hồ sơ cũ chưa có key training
    legacy = Profile.from_dict({"version": 1})
    assert legacy.training.enabled is False
    assert legacy.training.vo_general_ids == []
    assert legacy.training.van_general_ids == []

    tp = TrainingProfile.from_dict({
        "enabled": True,
        "vo_general_ids": ["103", 101, 103, -5, "abc", 102],
        "van_general_ids": [202, "201", 202, 0],
    })
    assert tp.enabled is True
    assert tp.vo_general_ids == [103, 101, 102]
    assert tp.van_general_ids == [202, 201]

    prof = Profile()
    prof.training = tp
    roundtrip = Profile.from_dict(prof.to_dict())
    assert roundtrip.training.enabled is True
    assert roundtrip.training.vo_general_ids == [103, 101, 102]
    assert roundtrip.training.van_general_ids == [202, 201]


def test_resource_profile_market_fields_defaults_and_roundtrip():
    # Tương thích ngược với hồ sơ cũ chưa có trường Chợ
    legacy = Profile.from_dict({"resource": {"gold_threshold": "5000", "wood_pct": "65"}})
    assert legacy.resource.prefer_market_buy is False
    assert legacy.resource.auto_sell_resource is False
    assert legacy.resource.sell_threshold_pct == "90"

    prof = Profile()
    prof.resource.prefer_market_buy = True
    prof.resource.auto_sell_resource = True
    prof.resource.sell_threshold_pct = "92"

    loaded = Profile.from_dict(prof.to_dict())
    assert loaded.resource.prefer_market_buy is True
    assert loaded.resource.auto_sell_resource is True
    assert loaded.resource.sell_threshold_pct == "92"


def test_goi_man_helper_caller_profile_roundtrip_never_persists_password(tmp_path):
    raw = {
        "goi_man": {
            "city_id": 10254,
            "target_types": [1, 2],
            "generals": [6330],
            "caller_enabled": True,
            "caller_username": "helper01",
            "caller_password": "should_never_be_saved",
        }
    }
    prof = Profile.from_dict(raw)
    assert prof.goi_man.caller_enabled is True
    assert prof.goi_man.caller_username == "helper01"

    saved_path = tmp_path / "auto_profile_main_53.json"
    ProfileStore.save(prof, saved_path)
    content = saved_path.read_text(encoding="utf-8")
    assert "should_never_be_saved" not in content
    assert "caller_password" not in content

    reloaded = ProfileStore.load(saved_path)
    assert reloaded.goi_man.caller_enabled is True
    assert reloaded.goi_man.caller_username == "helper01"


def test_binh_man_split_stamina_and_army_thresholds_roundtrip_and_legacy_migration():
    from linhvuong.profile import BaseBinhManConfig

    # Hồ sơ cũ chỉ có "threshold" phải tự động ánh xạ sang cả 2 ngưỡng mới
    legacy_prof = Profile.from_dict(
        {
            "binh_man": {
                "threshold": "45",
                "bases": {
                    "15230": {"mode": 2, "threshold": "45"},
                },
            }
        }
    )
    assert legacy_prof.binh_man.stamina_threshold == "45"
    assert legacy_prof.binh_man.army_threshold == "45"
    assert legacy_prof.binh_man.bases["15230"].stamina_threshold == "45"
    assert legacy_prof.binh_man.bases["15230"].army_threshold == "45"

    # Hồ sơ mới giữ độc lập stamina_threshold và army_threshold qua from_dict / to_dict
    new_prof = Profile.from_dict(
        {
            "binh_man": {
                "stamina_threshold": "20",
                "army_threshold": "60",
                "bases": {
                    "15230": {
                        "mode": 2,
                        "stamina_threshold": "20",
                        "army_threshold": "60",
                    }
                },
            }
        }
    )
    assert new_prof.binh_man.stamina_threshold == "20"
    assert new_prof.binh_man.army_threshold == "60"
    d = new_prof.to_dict()
    assert d["binh_man"]["stamina_threshold"] == "20"
    assert d["binh_man"]["army_threshold"] == "60"
    assert d["binh_man"]["bases"]["15230"]["stamina_threshold"] == "20"
    assert d["binh_man"]["bases"]["15230"]["army_threshold"] == "60"

    base_cfg = BaseBinhManConfig.from_dict({"stamina_threshold": "15", "army_threshold": "75"})
    assert base_cfg.stamina_threshold == "15"
    assert base_cfg.army_threshold == "75"
    assert base_cfg.to_dict()["stamina_threshold"] == "15"
    assert base_cfg.to_dict()["army_threshold"] == "75"


def test_equip_profile_defaults_legacy_and_roundtrip(tmp_path):
    from linhvuong.profile import EquipProfile

    # Mặc định chuẩn theo ADR-0056
    prof = Profile()
    assert prof.equip.vo_stat_priority == "132"
    assert prof.equip.van_stat_priority == "213"

    # Tương thích ngược hồ sơ cũ chưa có mục equip & fallback khi giá trị không hợp lệ
    legacy = Profile.from_dict({"version": 1})
    assert legacy.equip.vo_stat_priority == "132"
    assert legacy.equip.van_stat_priority == "213"

    invalid = EquipProfile.from_dict({"vo_stat_priority": "999", "van_stat_priority": ""})
    assert invalid.vo_stat_priority == "132"
    assert invalid.van_stat_priority == "213"

    # Chuẩn hóa từ nhãn hiển thị sang mã
    from_labels = EquipProfile.from_dict(
        {
            "vo_stat_priority": "Thống Lĩnh → Sức Mạnh → Nhanh Nhẹn",
            "van_stat_priority": "Theo cấp trang bị (Cao → Thấp)",
        }
    )
    assert from_labels.vo_stat_priority == "312"
    assert from_labels.van_stat_priority == "level"

    # Roundtrip lưu & nạp
    prof.equip.vo_stat_priority = "312"
    prof.equip.van_stat_priority = "321"
    saved_path = tmp_path / "auto_profile_eq_53.json"
    ProfileStore.save(prof, saved_path)
    reloaded = ProfileStore.load(saved_path)
    assert reloaded.equip.vo_stat_priority == "312"
    assert reloaded.equip.van_stat_priority == "321"


