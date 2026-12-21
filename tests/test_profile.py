import json
from pathlib import Path
import pytest

from linhvuong.notifications import NotificationConfig
from linhvuong.profile import (
    PROFILE_SCHEMA_VERSION,
    BaseBinhManConfig,
    BinhManProfile,
    CityBuildingConfig,
    CityCraftConfig,
    EquipProfile,
    GoiManProfile,
    NienThuProfile,
    Profile,
    ProfileStore,
    TrainingProfile,
)
from linhvuong.roster import City


def test_profile_default_values():
    prof = Profile()
    assert prof.version == PROFILE_SCHEMA_VERSION == 2
    assert prof.building.slots == 3
    assert prof.building.auto_boost is True
    assert prof.building.speedup_item == "Ngân Bảo"
    assert prof.building.speedup_hours == 1.0
    assert prof.building.interval == 20
    assert prof.research.interval == 30
    assert prof.resource.gold_threshold == 100_000_000
    assert prof.resource.gold_box_id == 11
    assert prof.resource.resource_box_id == 24
    assert prof.thao_phat.mission_id == 0
    assert prof.thao_phat.min_morale == 95
    assert prof.thao_phat.auto_recruit is True
    assert prof.combat.auto_counter_formation is True
    assert prof.combat.formation_window_seconds == 15
    assert prof.combat.attack_action_mode == "adaptive"
    assert prof.combat.stratagem_id == 0
    assert prof.binh_man.interval == 15
    assert not hasattr(prof.binh_man, "threshold")
    assert not hasattr(prof.binh_man, "mantypes")
    assert not hasattr(prof.building, "plans")
    assert not hasattr(prof.building, "box_type_idx")


def test_profile_to_dict_and_from_dict_roundtrip():
    prof = Profile()
    prof.building.slots = 2
    prof.building.even_upgrade = True
    prof.building.speedup_item = "Coin"
    prof.building.speedup_hours = 0.5
    prof.building.cities["101"] = CityBuildingConfig(
        name="Thành Chủ",
        enabled=True,
        plans=[{"pid": 1, "gid": 1, "target_level": 20, "name": "Quan Phủ"}],
    )
    prof.research.techs = [{"id": 1, "target_level": 20, "name": "Làm thực", "enabled": True}]
    prof.thao_phat.target_infantry = 8000
    prof.thao_phat.target_cavalry = 2000
    prof.thao_phat.mission_id = 28

    d = prof.to_dict()
    assert d["version"] == 2
    assert d["building"]["slots"] == 2
    assert d["building"]["even_upgrade"] is True
    assert d["building"]["speedup_item"] == "Coin"
    assert "plans" not in d["building"]
    assert "box_type_idx" not in d["building"]
    assert "resource" not in d["building"]["cities"]["101"]
    assert d["thao_phat"]["mission_id"] == 28
    assert "mission_idx" not in d["thao_phat"]
    assert "min_army" not in d["thao_phat"]

    loaded = Profile.from_dict(d)
    assert loaded.building.slots == 2
    assert loaded.building.even_upgrade is True
    assert loaded.building.speedup_paytype == 1
    assert "101" in loaded.building.cities
    assert loaded.building.cities["101"].name == "Thành Chủ"
    assert len(loaded.building.cities["101"].plans) == 1
    assert loaded.thao_phat.target_infantry == 8000
    assert loaded.thao_phat.target_cavalry == 2000
    assert loaded.thao_phat.mission_id == 28


def test_profile_ignores_removed_legacy_sections_and_keys():
    legacy_data = {
        "version": 1,
        "plans": [{"pid": 2, "gid": 2, "target_level": 10}],
        "techs": [{"id": 5, "target_level": 15}],
        "cities": {"202": {"name": "Doanh Trại", "enabled": True, "plans": []}},
        "goi_dan": {"city_id": 10254, "radius": 9, "caller_username": "helper_old"},
        "weapon_crafting": {"cities": {"101": {"city_id": 101, "weapon_id": 103}}},
        "building": {
            "speedup_paytype": 1,
            "plans": [{"pid": 9, "gid": 9, "target_level": 10}],
            "cities": {"101": {"name": "A", "enabled": True, "resource": True, "plans": []}},
        },
        "research": {
            "plans": [{"id": 3, "target_level": 10}],
        },
        "thao_phat": {
            "min_army": 9999,
            "mission_idx": 3,
        },
        "binh_man": {
            "mode": 2,
            "radius": 12,
            "threshold": 45,
            "mantypes": "5,6,7",
            "bases": {
                "15230": {
                    "mode": 2,
                    "threshold": 45,
                    "mantypes": "5,6",
                    "min_army": 5000,
                    "min_hp": 50,
                    "auto_comfort": False,
                    "action_combo_idx": 4,
                }
            },
        },
        "notifications": {
            "notify_desktop_toast": False,
            "notify_telegram": True,
        },
        "crafting": {
            "cities": {"101": {"city_id": 101, "weapon_id": 105}},
        },
    }
    prof = Profile.from_dict(legacy_data)
    assert prof.version == 2
    assert prof.building.cities.keys() == {"101"}
    assert prof.building.speedup_item == "Ngân Bảo"
    assert prof.research.techs == []
    assert prof.goi_man.city_id is None
    assert prof.goi_man.caller_username == ""
    assert prof.thao_phat.target_infantry == 5000
    assert prof.thao_phat.mission_id == 0
    assert prof.binh_man.bases["15230"].stamina_threshold == 30
    assert prof.binh_man.bases["15230"].army_threshold == 30
    assert prof.binh_man.bases["15230"].target_types == [7, 8, 9, 10]
    assert prof.binh_man.bases["15230"].attack_action_mode == "adaptive"
    assert prof.notifications.desktop_enabled is True
    assert prof.notifications.telegram_enabled is False
    assert prof.crafting.cities["101"].weapon_ids == [101]


def test_profile_store_requires_username_and_server_and_no_shared_fallback(tmp_path: Path):
    assert ProfileStore.default_profile_name("player1", 10) == "auto_profile_player1_10.json"
    with pytest.raises(ValueError):
        ProfileStore.default_profile_name("", 0)
    with pytest.raises(ValueError):
        ProfileStore.default_profile_name("player1", 0)
    with pytest.raises(ValueError):
        ProfileStore.default_profile_name("", 53)

    # Dù có sẵn auto_profile.json dùng chung cũng tuyệt đối KHÔNG fallback về nó
    shared = tmp_path / "auto_profile.json"
    shared.write_text('{"version": 2}', encoding="utf-8")
    resolved = ProfileStore.resolve_profile_path(username="player1", server_id=58, data_dir=tmp_path)
    assert resolved == tmp_path / "auto_profile_player1_58.json"
    assert resolved.name != "auto_profile.json"


def test_profile_store_save_and_load(tmp_path: Path):
    target = tmp_path / "auto_profile_p1_58.json"
    prof = Profile()
    prof.building.slots = 2
    prof.thao_phat.mission_id = 3

    saved_path = ProfileStore.save(prof, target)
    assert saved_path == target
    assert target.exists()
    assert len(list(tmp_path.glob("*.tmp*"))) == 0

    loaded = ProfileStore.load(target)
    assert loaded.version == 2
    assert loaded.building.slots == 2
    assert loaded.thao_phat.mission_id == 3


def test_profile_store_load_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        ProfileStore.load(Path("non_existent_profile_file_12345.json"))


def test_profile_domain_ids_and_numeric_types():
    data = {
        "resource": {
            "gold_threshold": "50000000",
            "wood_pct": "65",
            "gold_box_id": 16,
            "resource_box_id": 35,
            "sell_threshold_pct": "92",
        },
        "binh_man": {
            "interval": "18",
            "current_base_id": "-999",
            "bases": {
                "-999": {
                    "name": "Trại",
                    "enabled": True,
                    "mode": 1,
                    "radius": "12",
                    "camp_id": "-999",
                    "parent_city_id": "101",
                    "stamina_threshold": "20",
                    "army_threshold": "60",
                    "target_types": [7, 8, 9, 10],
                    "generals": [417506, "invalid", 417520],
                    "attack_action_mode": "fixed_14",
                }
            },
        },
        "goi_man": {
            "target_types": [7, 8, 301],
            "radius": "7",
            "interval": "15",
            "generals": [417506, "invalid", 417513],
            "attack_action_mode": "fixed_10",
            "caller_enabled": True,
            "caller_username": "helper01",
            "caller_password": "should_never_be_saved",
        },
        "combat": {
            "formation_window_seconds": "12",
            "attack_action_mode": "fixed_13",
            "stratagem_id": 95,
            "auto_capture_boss": True,
            "capture_boss_max_morale": "55",
        },
        "ditrai": {
            "dest_x": "123",
            "dest_y": "",
        },
    }
    prof = Profile.from_dict(data)
    assert prof.resource.gold_threshold == 50_000_000
    assert prof.resource.wood_pct == 65
    assert prof.resource.gold_box_id == 16
    assert prof.resource.resource_box_id == 35
    assert prof.resource.sell_threshold_pct == 92

    assert prof.binh_man.interval == 18
    assert prof.binh_man.current_base_id == -999
    base = prof.binh_man.bases["-999"]
    assert base.radius == 12
    assert base.camp_id == -999
    assert base.parent_city_id == 101
    assert base.stamina_threshold == 20
    assert base.army_threshold == 60
    assert base.generals == [417506, 417520]
    assert base.attack_action_mode == "fixed_14"

    assert prof.goi_man.target_types == [7, 8, 301]
    assert prof.goi_man.radius == 7
    assert prof.goi_man.interval == 15
    assert prof.goi_man.generals == [417506, 417513]
    assert prof.goi_man.attack_action_mode == "fixed_10"

    assert prof.combat.formation_window_seconds == 12
    assert prof.combat.attack_action_mode == "fixed_13"
    assert prof.combat.stratagem_id == 95
    assert prof.combat.capture_boss_max_morale == 55

    assert prof.ditrai.dest_x == 123
    assert prof.ditrai.dest_y is None

    serialized = json.dumps(prof.to_dict(), ensure_ascii=False)
    assert "caller_password" not in serialized
    assert "should_never_be_saved" not in serialized


def test_sync_with_bases_prunes_deleted_including_logistics_and_updates_names():
    prof = Profile()
    prof.building.cities = {
        "10129": CityBuildingConfig(name="Cũ", enabled=False, plans=[{"pid": 1, "gid": 1, "target_level": 20}]),
        "10229": CityBuildingConfig(name="", enabled=True, plans=[{"pid": 1, "gid": 1, "target_level": 20}]),
        "-500": CityBuildingConfig(name="Trại cũ", enabled=True, plans=[]),
    }
    prof.resource.resource_cities = [10129, 10229, -500]
    prof.research.city_id = 10229
    prof.thao_phat.city_id = 10229
    prof.goi_man.city_id = 10229
    prof.nien_thu.city_id = 10229
    prof.binh_man.current_base_id = -500
    prof.binh_man.bases = {
        "10129": BaseBinhManConfig(name="Cũ", enabled=False, parent_city_id=10229),
        "10229": BaseBinhManConfig(name="Đã mất", enabled=True),
        "-500": BaseBinhManConfig(name="Trại cũ", enabled=True, camp_id=-500),
    }
    prof.crafting.cities = {
        "10129": CityCraftConfig(city_id=10129, enabled=True),
        "10229": CityCraftConfig(city_id=10229, enabled=True),
        "-600": CityCraftConfig(city_id=-600, enabled=True),
    }
    prof.logistics.transfer_orders = [
        {"from_city_id": 10129, "to_city_id": 10254, "army_id": 101, "amount": 100},
        {"from_city_id": 10129, "to_city_id": 10229, "army_id": 101, "amount": 100},
    ]
    prof.logistics.army_transfer_from_city_id = 10129
    prof.logistics.army_transfer_to_city_id = 10229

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
    assert prof.building.cities["-600"].name == "Trại Mới"

    assert prof.resource.resource_cities == [10129]
    assert prof.research.city_id == 10129
    assert prof.thao_phat.city_id == 10129
    assert prof.goi_man.city_id == 10129
    assert prof.nien_thu.city_id == 10129

    assert list(prof.binh_man.bases.keys()) == ["10129"]
    assert prof.binh_man.bases["10129"].parent_city_id == 10129
    assert prof.binh_man.current_base_id == 10129
    assert list(prof.crafting.cities.keys()) == ["10129"]

    assert prof.logistics.transfer_orders == [
        {"from_city_id": 10129, "to_city_id": 10254, "army_id": 101, "amount": 100}
    ]
    assert prof.logistics.army_transfer_from_city_id == 10129
    assert prof.logistics.army_transfer_to_city_id is None


def test_sync_with_bases_empty_roster_does_not_prune():
    prof = Profile()
    prof.building.cities["10129"] = CityBuildingConfig(name="1", enabled=True)
    prof.resource.resource_cities = [10129]
    prof.research.city_id = 10129

    res = prof.sync_with_bases([])
    assert res.changed is False
    assert "10129" in prof.building.cities
    assert prof.resource.resource_cities == [10129]
    assert prof.research.city_id == 10129


def test_sync_with_bases_initializes_first_enabled_when_empty():
    prof = Profile()
    res = prof.sync_with_bases([
        City(id=10129, name="1", type="Thành"),
        City(id=10254, name="TT", type="Thành"),
    ])
    assert res.changed is True
    assert prof.building.cities["10129"].enabled is True
    assert prof.building.cities["10254"].enabled is False


def test_training_nien_thu_and_equip_profile_roundtrip(tmp_path):
    prof = Profile()
    prof.training = TrainingProfile.from_dict({
        "enabled": True,
        "vo_general_ids": ["103", 101, 103, -5, "abc", 102],
        "van_general_ids": [202, "201", 202, 0],
    })
    prof.nien_thu = NienThuProfile(
        city_id=21936,
        generals=[103242, 103243],
        target_infantry=1000,
        target_cavalry=500,
        target_archers=2000,
        auto_recruit=True,
        auto_morale=True,
        min_morale=90,
        speed_up_march=True,
        speed_up_return=True,
        stop_on_jade=True,
        use_world_chat=False,
        run_immediately=False,
        enabled=True,
    )
    prof.equip = EquipProfile(vo_stat_priority="312", van_stat_priority="321")
    prof.notifications = NotificationConfig(
        desktop_enabled=True,
        sound_enabled=False,
        telegram_enabled=True,
        telegram_bot_token="12345:TOKEN",
        telegram_chat_id="-100123456",
    )

    path = tmp_path / "auto_profile_full_58.json"
    ProfileStore.save(prof, path)
    loaded = ProfileStore.load(path)

    assert loaded.training.enabled is True
    assert loaded.training.vo_general_ids == [103, 101, 102]
    assert loaded.training.van_general_ids == [202, 201]
    assert loaded.nien_thu.city_id == 21936
    assert loaded.nien_thu.min_morale == 90
    assert loaded.equip.vo_stat_priority == "312"
    assert loaded.equip.van_stat_priority == "321"
    assert loaded.notifications.telegram_enabled is True
    assert loaded.notifications.sound_enabled is False
