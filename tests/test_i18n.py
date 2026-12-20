"""Kiểm thử toàn diện cho module Việt hóa nội bộ linhvuong/i18n.py và tích hợp liên quan."""

import re

from linhvuong.armament import ArmamentSnapshot
from linhvuong.generals import get_item_display_name, get_item_zh_name
from linhvuong.i18n import (
    EQUIPMENT_VI_NAMES,
    EQUIPMENT_ZH_NAMES,
    matches_equipment_query,
    strip_vi_accents,
    translate_game_term,
    translate_npc_troop_name,
)
from linhvuong.profile import ResearchProfile
from linhvuong.tasks.building import CHEST_MAPPING, RESOURCE_BOX_NAMES
from linhvuong.tasks.research import TECH_NAMES


_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_OLD_TONE_RE = re.compile(r"(?<!\w)(?:Hoá|hoá|Hoạ|hoạ|Hoả|hoả|Thuỷ|thuỷ|Khoả|khoả|Nguỵ|nguỵ|Kị|kị|Kì|kì|Uý|uý|Tuỷ|tuỷ)(?!\w)")


def test_equipment_mappings_complete_clean_and_proofread():
    assert len(EQUIPMENT_ZH_NAMES) == 297
    assert set(EQUIPMENT_VI_NAMES.keys()) == set(EQUIPMENT_ZH_NAMES.keys())

    for tid, vi in EQUIPMENT_VI_NAMES.items():
        assert vi == vi.strip() and vi, f"Empty or unstripped name for {tid}"
        assert not _CJK_RE.search(vi), f"Unexpected CJK in EQUIPMENT_VI_NAMES[{tid}]: {vi}"
        assert not _OLD_TONE_RE.search(vi), f"Old tone placement in EQUIPMENT_VI_NAMES[{tid}]: {vi}"

    expected_fixes = {
        1134: "Thúc Phát Kim Quán",
        1221: "Phượng Sồ Đấu Lạp",
        2103: "Thất Tinh Côn Ngô Kiếm",
        2110: "Song Dực Linh Lung Kích",
        2125: "Thanh Long Yển Nguyệt Đao",
        2141: "Thanh Long Yển Nguyệt Đao",
        2131: "Kim Cương Chử",
        2185: "Bách Cân Đại Phủ",
        2205: "Tinh Cương Phiến",
        2253: "Chu Tước Vũ Phiến",
        2281: "Giang Đông Cổ Cầm",
        3113: "Đồng Hoàn Khải",
        3208: "Cẩm Tú Châu Bào",
        3212: "Hỗn Thiên Đoạt Nhật Bào",
        3216: "Thanh Liên Nghê Thường",
        3217: "Văn Khúc Tinh Cẩm Bào",
        3218: "Trí Đa Tinh Cẩm Bào",
        3221: "Phượng Sồ Đấu Bồng",
        3280: "Ngự Tứ Cẩm Y",
        4119: "Ô Truy Thú",
        4137: "Thích Vân Ô Truy",
        4138: "Lý Phi Sa",
        4212: "Ngũ Hành Bát Quái Xa",
        4215: "Tái Ngoại Danh Câu",
        4223: "Chân Ngũ Hành Bát Quái",
    }
    for tid, expected in expected_fixes.items():
        assert get_item_display_name(tid) == expected

    # Tên bộ Man khớp GLOSSARY.md
    assert get_item_display_name(1118) == "Mạnh Hoạch Đầu Khôi"
    assert get_item_display_name(4104) == "Mạnh Hoạch Tượng"
    assert get_item_zh_name(1220) == "武侯纶巾"


def test_strip_vi_accents_and_equipment_query_matching():
    assert strip_vi_accents("Vũ Hầu Luân Cân") == "vu hau luan can"
    assert strip_vi_accents("Đích Lư Mã") == "dich lu ma"

    assert matches_equipment_query("vu hau", "Vũ Hầu Luân Cân", 1220, 8, 9001)
    assert matches_equipment_query("Vũ Hầu", "Vũ Hầu Luân Cân", 1220, 8, 9001)
    assert matches_equipment_query("武侯", "Vũ Hầu Luân Cân", 1220, 8, 9001)
    assert matches_equipment_query("9001", "Vũ Hầu Luân Cân", 1220, 8, 9001)
    assert matches_equipment_query("8", "Vũ Hầu Luân Cân", 1220, 8, 9001)
    assert not matches_equipment_query("xich tho", "Vũ Hầu Luân Cân", 1220, 8, 9001)


def test_translate_game_term_respects_glossary_and_preserves_unknowns():
    assert translate_game_term("锻造精铁") == "Huyền Thiết"
    assert translate_game_term("铁匠之锤") == "Búa Bảo Hộ"
    assert translate_game_term("锻造水晶") == "Pha Lê"
    assert translate_game_term("【玉兔呈祥】") == "Ngọc Thỏ Trình Tường"
    assert translate_game_term("镇国军资*30") == "Long Phi Rương*30"
    assert translate_game_term("青龙偃月刀") == "Thanh Long Yển Nguyệt Đao"
    assert translate_game_term("Tên Tướng Tự Đặt") == "Tên Tướng Tự Đặt"


def test_translate_npc_troop_name_only_translates_standard_npc():
    assert translate_npc_troop_name("鲜卑部队") == "Quân đội Tiên Ti"
    assert translate_npc_troop_name("亡灵部队") == "Quân đội Vong Linh"
    assert translate_npc_troop_name("Thành Của Tôi") == "Thành Của Tôi"


def test_armament_snapshot_label_returns_vietnamese():
    snap = ArmamentSnapshot(
        infantry=(150, 0, 0),
        cavalry=(450, 0, 0),
        bowman=(999, 0, 0),
        mangonel=0,
        names={150: "东洋刀", 450: "匈奴膘骑", 999: "神鸢弓"},
    )
    assert snap.label("infantry") == "Đông dương đao"
    assert snap.label("cavalry") == "Hung Nô phiêu kị"
    assert snap.label("bowman") == "Thần Diên Cung"
    assert snap.label("mangonel") == "-"


def test_research_profile_migrates_legacy_tech_names_preserving_order():
    prof = ResearchProfile.from_dict(
        {
            "city_id": 1001,
            "techs": [
                {"id": 28, "target_level": 15, "name": "抚民技巧 - an ủi dân", "enabled": True},
                {"id": 1, "target_level": 20, "name": "种植技巧 - làm thực", "enabled": False},
            ],
        }
    )
    assert [t["id"] for t in prof.techs] == [28, 1]
    assert prof.techs[0]["name"] == TECH_NAMES[28] == "抚民技巧 - Vỗ Về Dân"
    assert prof.techs[1]["name"] == TECH_NAMES[1] == "种植技巧 - Trồng Trọt"
    assert prof.techs[0]["target_level"] == 15
    assert prof.techs[0]["enabled"] is True


def test_chest_names_unified_across_building_dicts():
    assert RESOURCE_BOX_NAMES[1] == "民生之囊 - Dân Sinh Bảo Nang"
    assert RESOURCE_BOX_NAMES[11] == "民生之匣 - Dân Sinh Bảo Hạp"
    assert RESOURCE_BOX_NAMES[16] == "民生之椟 - Dân Sinh Bảo Độc"
    assert "白金资源礼盒 - Bạch Kim Tài Nguyên Lễ Hộp" in CHEST_MAPPING
    assert CHEST_MAPPING["白金资源礼盒 - Bạch Kim Tài Nguyên Lễ Hộp"] == 35
