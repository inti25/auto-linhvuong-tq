"""Kho Lưu Trữ Hồ Sơ Cấu Hình (ProfileStore & Profile — lược đồ v2).

Module hướng miền độc lập chịu trách nhiệm:
- Lưu trữ toàn bộ quy hoạch và thiết lập tự động hóa trong một Hồ Sơ Cấu Hình duy nhất.
- Bắt buộc gắn Hồ Sơ Tài Khoản Riêng Biệt (`auto_profile_{username}_{server_id}.json`),
  loại bỏ hoàn toàn fallback `auto_profile.json` dùng chung và mọi alias/schema cũ.
- Chuẩn hóa toàn bộ trường số sang `int` / `float` / `Optional[int]` và thay các chỉ số
  dropdown UI bằng ID miền thực sự.
- Ghi nguyên tử (`atomic_write_text`) bảo vệ toàn vẹn dữ liệu chống crash.
"""

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Optional, Union

from .battle import STRATAGEMS, normalize_attack_action_mode
from .generals import (
    EQUIP_VAN_PRIORITY_DEFAULT,
    EQUIP_VO_PRIORITY_DEFAULT,
    normalize_equip_priority,
)
from .market import BOX_OPTION_IDS
from .notifications import NotificationConfig
from .paths import atomic_write_text, get_data_dir
from .tasks.thao_phat import THAOPHAT_MISSIONS

PROFILE_SCHEMA_VERSION = 2
ALLOWED_SPEEDUP_ITEMS: tuple[str, ...] = ("Ngân Bảo", "Coin")


def _to_int(
    val: Any,
    default: int = 0,
    *,
    min_val: Optional[int] = None,
    max_val: Optional[int] = None,
) -> int:
    if val is None or isinstance(val, bool):
        num = default
    elif isinstance(val, int):
        num = val
    elif isinstance(val, float):
        num = int(val)
    else:
        s = str(val).replace(",", "").strip()
        if not s:
            num = default
        else:
            try:
                num = int(s)
            except ValueError:
                try:
                    num = int(float(s))
                except ValueError:
                    num = default
    if min_val is not None and num < min_val:
        num = min_val
    if max_val is not None and num > max_val:
        num = max_val
    return num


def _to_float(
    val: Any,
    default: float = 0.0,
    *,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
) -> float:
    if val is None or isinstance(val, bool):
        num = default
    elif isinstance(val, (int, float)):
        num = float(val)
    else:
        s = str(val).lower().replace(",", ".").replace("giờ", "").replace("gio", "").replace("h", "").strip()
        if not s:
            num = default
        else:
            try:
                num = float(s)
            except ValueError:
                num = default
    if min_val is not None and num < min_val:
        num = min_val
    if max_val is not None and num > max_val:
        num = max_val
    return num


def _to_opt_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    s = str(val).strip()
    if not s or s == "-":
        return None
    if s.lstrip("-").isdigit():
        return int(s)
    return None


def _to_opt_pos_int(val: Any) -> Optional[int]:
    parsed = _to_opt_int(val)
    if parsed is None or parsed <= 0:
        return None
    return parsed


def _parse_int_list(
    raw: Any,
    *,
    positive_only: bool = False,
    unique: bool = False,
    sort_items: bool = False,
) -> list[int]:
    if not isinstance(raw, list):
        return []
    out: list[int] = []
    seen: set[int] = set()
    for item in raw:
        parsed = _to_opt_int(item)
        if parsed is None:
            continue
        if positive_only and parsed <= 0:
            continue
        if unique and parsed in seen:
            continue
        seen.add(parsed)
        out.append(parsed)
    return sorted(out) if sort_items else out


def _normalize_speedup_item(raw: Any) -> str:
    val = str(raw or "").strip()
    return val if val in ALLOWED_SPEEDUP_ITEMS else "Ngân Bảo"


def _normalize_box_id(raw: Any, default: int) -> int:
    bid = _to_int(raw, default)
    return bid if bid in BOX_OPTION_IDS else default


@dataclass
class CityBuildingConfig:
    name: str = ""
    enabled: bool = True
    plans: list[dict] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Any) -> "CityBuildingConfig":
        if not isinstance(data, dict):
            return cls()
        raw_plans = data.get("plans")
        plans = [dict(p) for p in raw_plans if isinstance(p, dict)] if isinstance(raw_plans, list) else []
        return cls(
            name=str(data.get("name", "") or ""),
            enabled=bool(data.get("enabled", True)),
            plans=plans,
        )


@dataclass
class BuildingProfile:
    slots: int = 3
    auto_speedup: bool = False
    speedup_item: str = "Ngân Bảo"
    speedup_hours: float = 1.0
    auto_boost: bool = True
    auto_comfort: bool = True
    even_upgrade: bool = False
    auto_open_box: bool = False
    box_max: int = 5
    auto_fallback_box: bool = True
    interval: int = 20
    cities: dict[str, CityBuildingConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.slots = _to_int(self.slots, 3, min_val=1, max_val=3)
        self.auto_speedup = bool(self.auto_speedup)
        self.speedup_item = _normalize_speedup_item(self.speedup_item)
        self.speedup_hours = _to_float(self.speedup_hours, 1.0, min_val=0.0)
        self.auto_boost = bool(self.auto_boost)
        self.auto_comfort = bool(self.auto_comfort)
        self.even_upgrade = bool(self.even_upgrade)
        self.auto_open_box = bool(self.auto_open_box)
        self.box_max = _to_int(self.box_max, 5, min_val=1)
        self.auto_fallback_box = bool(self.auto_fallback_box)
        self.interval = _to_int(self.interval, 20, min_val=3)

    @property
    def speedup_paytype(self) -> int:
        return 1 if self.speedup_item == "Coin" else 2

    @classmethod
    def from_dict(cls, data: Any) -> "BuildingProfile":
        if not isinstance(data, dict):
            return cls()
        cities_map: dict[str, CityBuildingConfig] = {}
        raw_cities = data.get("cities")
        if isinstance(raw_cities, dict):
            for cid_str, cinfo in raw_cities.items():
                parsed_cid = _to_opt_int(cid_str)
                if parsed_cid is None:
                    continue
                cities_map[str(parsed_cid)] = CityBuildingConfig.from_dict(cinfo)

        return cls(
            slots=_to_int(data.get("slots", 3), 3, min_val=1, max_val=3),
            auto_speedup=bool(data.get("auto_speedup", False)),
            speedup_item=_normalize_speedup_item(data.get("speedup_item")),
            speedup_hours=_to_float(data.get("speedup_hours", 1.0), 1.0, min_val=0.0),
            auto_boost=bool(data.get("auto_boost", True)),
            auto_comfort=bool(data.get("auto_comfort", True)),
            even_upgrade=bool(data.get("even_upgrade", False)),
            auto_open_box=bool(data.get("auto_open_box", False)),
            box_max=_to_int(data.get("box_max", 5), 5, min_val=1),
            auto_fallback_box=bool(data.get("auto_fallback_box", True)),
            interval=_to_int(data.get("interval", 20), 20, min_val=3),
            cities=cities_map,
        )


@dataclass
class ResearchProfile:
    art_speedup: bool = False
    even_research: bool = False
    interval: int = 30
    city_id: Optional[int] = None
    techs: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.art_speedup = bool(self.art_speedup)
        self.even_research = bool(self.even_research)
        self.interval = _to_int(self.interval, 30, min_val=3)
        self.city_id = _to_opt_pos_int(self.city_id)

    @classmethod
    def from_dict(cls, data: Any) -> "ResearchProfile":
        if not isinstance(data, dict):
            return cls()
        from .tasks.research import TECH_NAMES

        normalized_techs: list[dict] = []
        raw_techs = data.get("techs")
        if isinstance(raw_techs, list):
            for raw_t in raw_techs:
                if not isinstance(raw_t, dict):
                    continue
                tid = _to_int(raw_t.get("id", 0), 0)
                if tid <= 0:
                    continue
                item = dict(raw_t)
                item["id"] = tid
                item["target_level"] = _to_int(item.get("target_level", 20), 20, min_val=0)
                item["enabled"] = bool(item.get("enabled", True))
                if tid in TECH_NAMES:
                    item["name"] = TECH_NAMES[tid]
                normalized_techs.append(item)

        return cls(
            art_speedup=bool(data.get("art_speedup", False)),
            even_research=bool(data.get("even_research", False)),
            interval=_to_int(data.get("interval", 30), 30, min_val=3),
            city_id=_to_opt_pos_int(data.get("city_id")),
            techs=normalized_techs,
        )


@dataclass
class ResourceProfile:
    gold_threshold: int = 100_000_000
    wood_pct: int = 70
    iron_pct: int = 70
    stone_pct: int = 70
    food_pct: int = 70
    gold_box_id: int = 11
    resource_box_id: int = 24
    auto_open_box: bool = False
    prefer_market_buy: bool = False
    auto_sell_resource: bool = False
    sell_threshold_pct: int = 90
    resource_cities: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.gold_threshold = _to_int(self.gold_threshold, 100_000_000, min_val=0)
        self.wood_pct = _to_int(self.wood_pct, 70, min_val=0, max_val=100)
        self.iron_pct = _to_int(self.iron_pct, 70, min_val=0, max_val=100)
        self.stone_pct = _to_int(self.stone_pct, 70, min_val=0, max_val=100)
        self.food_pct = _to_int(self.food_pct, 70, min_val=0, max_val=100)
        self.gold_box_id = _normalize_box_id(self.gold_box_id, 11)
        self.resource_box_id = _normalize_box_id(self.resource_box_id, 24)
        self.auto_open_box = bool(self.auto_open_box)
        self.prefer_market_buy = bool(self.prefer_market_buy)
        self.auto_sell_resource = bool(self.auto_sell_resource)
        self.sell_threshold_pct = _to_int(self.sell_threshold_pct, 90, min_val=1, max_val=100)
        self.resource_cities = _parse_int_list(self.resource_cities, unique=True, sort_items=True)

    @classmethod
    def from_dict(cls, data: Any) -> "ResourceProfile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            gold_threshold=_to_int(data.get("gold_threshold", 100_000_000), 100_000_000, min_val=0),
            wood_pct=_to_int(data.get("wood_pct", 70), 70, min_val=0, max_val=100),
            iron_pct=_to_int(data.get("iron_pct", 70), 70, min_val=0, max_val=100),
            stone_pct=_to_int(data.get("stone_pct", 70), 70, min_val=0, max_val=100),
            food_pct=_to_int(data.get("food_pct", 70), 70, min_val=0, max_val=100),
            gold_box_id=_normalize_box_id(data.get("gold_box_id", 11), 11),
            resource_box_id=_normalize_box_id(data.get("resource_box_id", 24), 24),
            auto_open_box=bool(data.get("auto_open_box", False)),
            prefer_market_buy=bool(data.get("prefer_market_buy", False)),
            auto_sell_resource=bool(data.get("auto_sell_resource", False)),
            sell_threshold_pct=_to_int(data.get("sell_threshold_pct", 90), 90, min_val=1, max_val=100),
            resource_cities=_parse_int_list(data.get("resource_cities"), unique=True, sort_items=True),
        )


@dataclass
class ThaoPhatProfile:
    target_infantry: int = 5000
    target_cavalry: int = 0
    target_archers: int = 0
    mission_id: int = 0
    auto_recruit: bool = True
    auto_morale: bool = True
    min_morale: int = 95
    interval: int = 10
    city_id: Optional[int] = None
    generals: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.target_infantry = _to_int(self.target_infantry, 5000, min_val=0)
        self.target_cavalry = _to_int(self.target_cavalry, 0, min_val=0)
        self.target_archers = _to_int(self.target_archers, 0, min_val=0)
        mid = _to_int(self.mission_id, 0)
        self.mission_id = mid if mid in THAOPHAT_MISSIONS else 0
        self.auto_recruit = bool(self.auto_recruit)
        self.auto_morale = bool(self.auto_morale)
        self.min_morale = _to_int(self.min_morale, 95, min_val=0, max_val=100)
        self.interval = _to_int(self.interval, 10, min_val=3)
        self.city_id = _to_opt_int(self.city_id)
        self.generals = _parse_int_list(self.generals, positive_only=True, unique=True)

    @classmethod
    def from_dict(cls, data: Any) -> "ThaoPhatProfile":
        if not isinstance(data, dict):
            return cls()
        mid = _to_int(data.get("mission_id", 0), 0)
        return cls(
            target_infantry=_to_int(data.get("target_infantry", 5000), 5000, min_val=0),
            target_cavalry=_to_int(data.get("target_cavalry", 0), 0, min_val=0),
            target_archers=_to_int(data.get("target_archers", 0), 0, min_val=0),
            mission_id=mid if mid in THAOPHAT_MISSIONS else 0,
            auto_recruit=bool(data.get("auto_recruit", True)),
            auto_morale=bool(data.get("auto_morale", True)),
            min_morale=_to_int(data.get("min_morale", 95), 95, min_val=0, max_val=100),
            interval=_to_int(data.get("interval", 10), 10, min_val=3),
            city_id=_to_opt_int(data.get("city_id")),
            generals=_parse_int_list(data.get("generals"), positive_only=True, unique=True),
        )


@dataclass
class GoiManProfile:
    city_id: Optional[int] = None
    radius: int = 5
    interval: int = 10
    target_types: list[int] = field(default_factory=lambda: [301])
    generals: list[int] = field(default_factory=list)
    target_infantry: int = 0
    target_cavalry: int = 0
    target_archers: int = 0
    auto_recruit: bool = True
    auto_morale: bool = True
    even_troops: bool = False
    min_morale: int = 95
    auto_swap_tactician: bool = False
    min_tactician_stamina: int = 30
    attack_action_mode: str = "adaptive"
    caller_enabled: bool = False
    caller_username: str = ""
    scan_full_map: bool = True

    def __post_init__(self) -> None:
        self.city_id = _to_opt_pos_int(self.city_id)
        self.radius = _to_int(self.radius, 5, min_val=1)
        self.interval = _to_int(self.interval, 10, min_val=3)
        parsed_types = _parse_int_list(self.target_types, positive_only=True, unique=True)
        self.target_types = parsed_types if parsed_types else [301]
        self.generals = _parse_int_list(self.generals, positive_only=True, unique=True)
        self.target_infantry = _to_int(self.target_infantry, 0, min_val=0)
        self.target_cavalry = _to_int(self.target_cavalry, 0, min_val=0)
        self.target_archers = _to_int(self.target_archers, 0, min_val=0)
        self.auto_recruit = bool(self.auto_recruit)
        self.auto_morale = bool(self.auto_morale)
        self.even_troops = bool(self.even_troops)
        self.min_morale = _to_int(self.min_morale, 95, min_val=0, max_val=100)
        self.auto_swap_tactician = bool(self.auto_swap_tactician)
        self.min_tactician_stamina = _to_int(self.min_tactician_stamina, 30, min_val=0, max_val=100)
        self.attack_action_mode = normalize_attack_action_mode(self.attack_action_mode)
        self.caller_enabled = bool(self.caller_enabled)
        self.caller_username = str(self.caller_username or "").strip()
        self.scan_full_map = bool(self.scan_full_map)

    @classmethod
    def from_dict(cls, data: Any) -> "GoiManProfile":
        if not isinstance(data, dict):
            return cls()
        raw_types = _parse_int_list(data.get("target_types"), positive_only=True, unique=True)
        return cls(
            city_id=_to_opt_pos_int(data.get("city_id")),
            radius=_to_int(data.get("radius", 5), 5, min_val=1),
            interval=_to_int(data.get("interval", 10), 10, min_val=3),
            target_types=raw_types if raw_types else [301],
            generals=_parse_int_list(data.get("generals"), positive_only=True, unique=True),
            target_infantry=_to_int(data.get("target_infantry", 0), 0, min_val=0),
            target_cavalry=_to_int(data.get("target_cavalry", 0), 0, min_val=0),
            target_archers=_to_int(data.get("target_archers", 0), 0, min_val=0),
            auto_recruit=bool(data.get("auto_recruit", True)),
            auto_morale=bool(data.get("auto_morale", True)),
            even_troops=bool(data.get("even_troops", False)),
            min_morale=_to_int(data.get("min_morale", 95), 95, min_val=0, max_val=100),
            auto_swap_tactician=bool(data.get("auto_swap_tactician", False)),
            min_tactician_stamina=_to_int(data.get("min_tactician_stamina", 30), 30, min_val=0, max_val=100),
            attack_action_mode=normalize_attack_action_mode(data.get("attack_action_mode")),
            caller_enabled=bool(data.get("caller_enabled", False)),
            caller_username=str(data.get("caller_username", "") or "").strip(),
            scan_full_map=bool(data.get("scan_full_map", True)),
        )


@dataclass
class BaseBinhManConfig:
    name: str = ""
    enabled: bool = False
    mode: int = 1  # 1: Di Doanh trại đến cạnh Man, 2: Xuất quân thẳng từ Thành
    radius: int = 5
    camp_id: Optional[int] = None
    parent_city_id: Optional[int] = None
    stamina_threshold: int = 30
    army_threshold: int = 30
    target_types: list[int] = field(default_factory=lambda: [7, 8, 9, 10])
    generals: list[int] = field(default_factory=list)
    target_infantry: int = 0
    target_cavalry: int = 0
    target_archers: int = 0
    auto_recruit: bool = True
    auto_morale: bool = True
    even_troops: bool = False
    min_morale: int = 95
    auto_swap_tactician: bool = False
    min_tactician_stamina: int = 30
    attack_action_mode: str = "adaptive"

    def __post_init__(self) -> None:
        self.name = str(self.name or "")
        self.enabled = bool(self.enabled)
        mode_val = _to_int(self.mode, 1)
        self.mode = mode_val if mode_val in (1, 2) else 1
        self.radius = _to_int(self.radius, 5, min_val=1)
        self.camp_id = _to_opt_int(self.camp_id)
        self.parent_city_id = _to_opt_pos_int(self.parent_city_id)
        self.stamina_threshold = _to_int(self.stamina_threshold, 30, min_val=0, max_val=100)
        self.army_threshold = _to_int(self.army_threshold, 30, min_val=0, max_val=100)
        parsed_types = _parse_int_list(self.target_types, positive_only=True, unique=True)
        self.target_types = parsed_types if parsed_types else [7, 8, 9, 10]
        self.generals = _parse_int_list(self.generals, positive_only=True, unique=True)
        self.target_infantry = _to_int(self.target_infantry, 0, min_val=0)
        self.target_cavalry = _to_int(self.target_cavalry, 0, min_val=0)
        self.target_archers = _to_int(self.target_archers, 0, min_val=0)
        self.auto_recruit = bool(self.auto_recruit)
        self.auto_morale = bool(self.auto_morale)
        self.even_troops = bool(self.even_troops)
        self.min_morale = _to_int(self.min_morale, 95, min_val=0, max_val=100)
        self.auto_swap_tactician = bool(self.auto_swap_tactician)
        self.min_tactician_stamina = _to_int(self.min_tactician_stamina, 30, min_val=0, max_val=100)
        self.attack_action_mode = normalize_attack_action_mode(self.attack_action_mode)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "BaseBinhManConfig":
        if not isinstance(data, dict):
            return cls()
        raw_types = _parse_int_list(data.get("target_types"), positive_only=True, unique=True)
        mode_val = _to_int(data.get("mode", 1), 1)
        return cls(
            name=str(data.get("name", "") or ""),
            enabled=bool(data.get("enabled", False)),
            mode=mode_val if mode_val in (1, 2) else 1,
            radius=_to_int(data.get("radius", 5), 5, min_val=1),
            camp_id=_to_opt_int(data.get("camp_id")),
            parent_city_id=_to_opt_pos_int(data.get("parent_city_id")),
            stamina_threshold=_to_int(data.get("stamina_threshold", 30), 30, min_val=0, max_val=100),
            army_threshold=_to_int(data.get("army_threshold", 30), 30, min_val=0, max_val=100),
            target_types=raw_types if raw_types else [7, 8, 9, 10],
            generals=_parse_int_list(data.get("generals"), positive_only=True, unique=True),
            target_infantry=_to_int(data.get("target_infantry", 0), 0, min_val=0),
            target_cavalry=_to_int(data.get("target_cavalry", 0), 0, min_val=0),
            target_archers=_to_int(data.get("target_archers", 0), 0, min_val=0),
            auto_recruit=bool(data.get("auto_recruit", True)),
            auto_morale=bool(data.get("auto_morale", True)),
            even_troops=bool(data.get("even_troops", False)),
            min_morale=_to_int(data.get("min_morale", 95), 95, min_val=0, max_val=100),
            auto_swap_tactician=bool(data.get("auto_swap_tactician", False)),
            min_tactician_stamina=_to_int(data.get("min_tactician_stamina", 30), 30, min_val=0, max_val=100),
            attack_action_mode=normalize_attack_action_mode(data.get("attack_action_mode")),
        )


@dataclass
class BinhManProfile:
    interval: int = 15
    current_base_id: Optional[int] = None
    bases: dict[str, BaseBinhManConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.interval = _to_int(self.interval, 15, min_val=3)
        self.current_base_id = _to_opt_int(self.current_base_id)

    @classmethod
    def from_dict(cls, data: Any) -> "BinhManProfile":
        if not isinstance(data, dict):
            return cls()
        bases_map: dict[str, BaseBinhManConfig] = {}
        raw_bases = data.get("bases")
        if isinstance(raw_bases, dict):
            for bid_str, binfo in raw_bases.items():
                parsed_bid = _to_opt_int(bid_str)
                if parsed_bid is None:
                    continue
                bases_map[str(parsed_bid)] = BaseBinhManConfig.from_dict(binfo)
        return cls(
            interval=_to_int(data.get("interval", 15), 15, min_val=3),
            current_base_id=_to_opt_int(data.get("current_base_id")),
            bases=bases_map,
        )


def _normalize_resource_transfer_orders(raw: Any) -> list[dict]:
    """Chuẩn hóa danh sách lệnh Chuyển Tài Nguyên bằng Chợ (tái sử dụng `ResourceTransferOrder`)."""
    if not isinstance(raw, list):
        return []
    from .tasks.logistics import ResourceTransferOrder

    orders: list[dict] = []
    for o in raw:
        if not isinstance(o, dict):
            continue
        order = ResourceTransferOrder.from_dict(o)
        if order.from_city_id <= 0:
            continue
        if order.dest_type == "base":
            if order.to_base_id is None or order.to_base_id == order.from_city_id:
                continue
            order.dest_x = None
            order.dest_y = None
        else:
            if order.dest_x is None or order.dest_y is None:
                continue
            if order.to_base_id == order.from_city_id:
                continue
        if order.total_amount() <= 0:
            continue
        orders.append(order.to_dict())
    return orders


@dataclass
class LogisticsProfile:
    amount: int = 1000
    auto_daily_reward: bool = True
    auto_explore: bool = False
    explore_use_whip: bool = False
    explore_use_coin: bool = False
    explore_turns: int = 1
    transfer_mode: str = "market"  # "market" | "army"
    transfer_orders: list[dict] = field(default_factory=list)
    transfer_interval: int = 60
    resource_transfer_orders: list[dict] = field(default_factory=list)
    resource_transfer_interval: int = 60
    resource_transfer_keep_source_pct: int = 0
    resource_transfer_max_dest_pct: int = 95
    army_transfer_from_city_id: Optional[int] = None
    army_transfer_to_city_id: Optional[int] = None
    army_transfer_weapon_id: int = 406
    army_transfer_general_ids: list[int] = field(default_factory=list)
    army_transfer_loop: bool = True
    tribute_enabled: bool = False
    tribute_building_gid: int = 1  # 1: Quan Phủ, 2: Tường Thành
    notify_general_visit: bool = True

    def __post_init__(self) -> None:
        self.amount = _to_int(self.amount, 1000, min_val=1)
        self.auto_daily_reward = bool(self.auto_daily_reward)
        self.auto_explore = bool(self.auto_explore)
        self.explore_use_whip = bool(self.explore_use_whip)
        self.explore_use_coin = bool(self.explore_use_coin)
        if self.explore_use_whip and self.explore_use_coin:
            self.explore_use_coin = False
        self.explore_turns = _to_int(self.explore_turns, 1, min_val=1)
        raw_mode = str(self.transfer_mode or "market").strip().lower()
        self.transfer_mode = raw_mode if raw_mode in ("market", "army") else "market"
        self.transfer_interval = _to_int(self.transfer_interval, 60, min_val=3)
        self.resource_transfer_orders = _normalize_resource_transfer_orders(self.resource_transfer_orders)
        self.resource_transfer_interval = _to_int(self.resource_transfer_interval, 60, min_val=3)
        self.resource_transfer_keep_source_pct = _to_int(
            self.resource_transfer_keep_source_pct, 0, min_val=0, max_val=99
        )
        self.resource_transfer_max_dest_pct = _to_int(
            self.resource_transfer_max_dest_pct, 95, min_val=1, max_val=100
        )
        self.army_transfer_from_city_id = _to_opt_pos_int(self.army_transfer_from_city_id)
        self.army_transfer_to_city_id = _to_opt_pos_int(self.army_transfer_to_city_id)
        self.army_transfer_weapon_id = _to_int(self.army_transfer_weapon_id, 406, min_val=1)
        self.army_transfer_general_ids = _parse_int_list(
            self.army_transfer_general_ids, positive_only=True, unique=True
        )
        self.army_transfer_loop = bool(self.army_transfer_loop)
        self.tribute_enabled = bool(self.tribute_enabled)
        t_gid = _to_int(self.tribute_building_gid, 1)
        self.tribute_building_gid = t_gid if t_gid in (1, 2) else 1
        self.notify_general_visit = bool(self.notify_general_visit)

    @classmethod
    def from_dict(cls, data: Any) -> "LogisticsProfile":
        if not isinstance(data, dict):
            return cls()
        orders: list[dict] = []
        raw_orders = data.get("transfer_orders")
        if isinstance(raw_orders, list):
            for o in raw_orders:
                if not isinstance(o, dict):
                    continue
                try:
                    orders.append({
                        "from_city_id": int(o["from_city_id"]),
                        "to_city_id": int(o["to_city_id"]),
                        "army_id": int(o["army_id"]),
                        "amount": max(1, int(o["amount"])),
                    })
                except (KeyError, TypeError, ValueError):
                    continue
        return cls(
            amount=_to_int(data.get("amount", 1000), 1000, min_val=1),
            auto_daily_reward=bool(data.get("auto_daily_reward", True)),
            auto_explore=bool(data.get("auto_explore", False)),
            explore_use_whip=bool(data.get("explore_use_whip", False)),
            explore_use_coin=bool(data.get("explore_use_coin", False)),
            explore_turns=_to_int(data.get("explore_turns", 1), 1, min_val=1),
            transfer_mode=str(data.get("transfer_mode", "market") or "market"),
            transfer_orders=orders,
            transfer_interval=_to_int(data.get("transfer_interval", 60), 60, min_val=3),
            resource_transfer_orders=_normalize_resource_transfer_orders(data.get("resource_transfer_orders")),
            resource_transfer_interval=_to_int(data.get("resource_transfer_interval", 60), 60, min_val=3),
            resource_transfer_keep_source_pct=_to_int(
                data.get("resource_transfer_keep_source_pct", 0), 0, min_val=0, max_val=99
            ),
            resource_transfer_max_dest_pct=_to_int(
                data.get("resource_transfer_max_dest_pct", 95), 95, min_val=1, max_val=100
            ),
            army_transfer_from_city_id=_to_opt_pos_int(data.get("army_transfer_from_city_id")),
            army_transfer_to_city_id=_to_opt_pos_int(data.get("army_transfer_to_city_id")),
            army_transfer_weapon_id=_to_int(data.get("army_transfer_weapon_id", 406), 406, min_val=1),
            army_transfer_general_ids=_parse_int_list(
                data.get("army_transfer_general_ids"), positive_only=True, unique=True
            ),
            army_transfer_loop=bool(data.get("army_transfer_loop", True)),
            tribute_enabled=bool(data.get("tribute_enabled", False)),
            tribute_building_gid=_to_int(data.get("tribute_building_gid", 1), 1),
            notify_general_visit=bool(data.get("notify_general_visit", True)),
        )


@dataclass
class DiTraiProfile:
    dest_x: Optional[int] = None
    dest_y: Optional[int] = None

    def __post_init__(self) -> None:
        self.dest_x = _to_opt_int(self.dest_x)
        self.dest_y = _to_opt_int(self.dest_y)

    @classmethod
    def from_dict(cls, data: Any) -> "DiTraiProfile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            dest_x=_to_opt_int(data.get("dest_x")),
            dest_y=_to_opt_int(data.get("dest_y")),
        )


@dataclass
class CombatProfile:
    auto_counter_formation: bool = True
    formation_window_seconds: int = 15
    attack_action_mode: str = "adaptive"
    skip_confused_enemy: bool = True
    leave_boss_last: bool = True
    auto_cleanse_confusion: bool = True
    emergency_retreat_threshold: int = 0
    stratagem_id: int = 0
    auto_capture_boss: bool = False
    capture_boss_max_morale: int = 60

    def __post_init__(self) -> None:
        self.auto_counter_formation = bool(self.auto_counter_formation)
        self.formation_window_seconds = _to_int(self.formation_window_seconds, 15, min_val=0)
        self.attack_action_mode = normalize_attack_action_mode(self.attack_action_mode)
        self.skip_confused_enemy = bool(self.skip_confused_enemy)
        self.leave_boss_last = bool(self.leave_boss_last)
        self.auto_cleanse_confusion = bool(self.auto_cleanse_confusion)
        self.emergency_retreat_threshold = _to_int(self.emergency_retreat_threshold, 0, min_val=0, max_val=100)
        sid = _to_int(self.stratagem_id, 0)
        self.stratagem_id = sid if sid in STRATAGEMS else 0
        self.auto_capture_boss = bool(self.auto_capture_boss)
        self.capture_boss_max_morale = _to_int(self.capture_boss_max_morale, 60, min_val=0, max_val=100)

    @classmethod
    def from_dict(cls, data: Any) -> "CombatProfile":
        if not isinstance(data, dict):
            return cls()
        sid = _to_int(data.get("stratagem_id", 0), 0)
        return cls(
            auto_counter_formation=bool(data.get("auto_counter_formation", True)),
            formation_window_seconds=_to_int(data.get("formation_window_seconds", 15), 15, min_val=0),
            attack_action_mode=normalize_attack_action_mode(data.get("attack_action_mode")),
            skip_confused_enemy=bool(data.get("skip_confused_enemy", True)),
            leave_boss_last=bool(data.get("leave_boss_last", True)),
            auto_cleanse_confusion=bool(data.get("auto_cleanse_confusion", True)),
            emergency_retreat_threshold=_to_int(data.get("emergency_retreat_threshold", 0), 0, min_val=0, max_val=100),
            stratagem_id=sid if sid in STRATAGEMS else 0,
            auto_capture_boss=bool(data.get("auto_capture_boss", False)),
            capture_boss_max_morale=_to_int(data.get("capture_boss_max_morale", 60), 60, min_val=0, max_val=100),
        )


@dataclass
class CityCraftConfig:
    city_id: int = 0
    weapon_ids: list[int] = field(default_factory=lambda: [101])
    amount: int = 1000
    interval: int = 5
    enabled: bool = False

    def __post_init__(self) -> None:
        self.city_id = _to_int(self.city_id, 0, min_val=0)
        parsed_wids = _parse_int_list(self.weapon_ids, positive_only=True, unique=True)
        self.weapon_ids = parsed_wids if parsed_wids else [101]
        self.amount = _to_int(self.amount, 1000, min_val=1)
        self.interval = _to_int(self.interval, 5, min_val=1)
        self.enabled = bool(self.enabled)

    @classmethod
    def from_dict(cls, data: Any) -> "CityCraftConfig":
        if not isinstance(data, dict):
            return cls()
        wids = _parse_int_list(data.get("weapon_ids"), positive_only=True, unique=True)
        return cls(
            city_id=_to_int(data.get("city_id", 0), 0, min_val=0),
            weapon_ids=wids if wids else [101],
            amount=_to_int(data.get("amount", 1000), 1000, min_val=1),
            interval=_to_int(data.get("interval", 5), 5, min_val=1),
            enabled=bool(data.get("enabled", False)),
        )


@dataclass
class CraftProfile:
    cities: dict[str, CityCraftConfig] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Any) -> "CraftProfile":
        if not isinstance(data, dict):
            return cls()
        cities_map: dict[str, CityCraftConfig] = {}
        raw_cities = data.get("cities")
        if isinstance(raw_cities, dict):
            for cid_str, cinfo in raw_cities.items():
                parsed_cid = _to_opt_pos_int(cid_str)
                if parsed_cid is None:
                    continue
                cfg = CityCraftConfig.from_dict(cinfo)
                if cfg.city_id <= 0:
                    cfg.city_id = parsed_cid
                cities_map[str(parsed_cid)] = cfg
        return cls(cities=cities_map)


@dataclass
class ArmyUpgradeItemConfig:
    city_id: int = 0
    weapon_id: int = 450
    batch_mode: str = "max_8h"
    amount: int = 1000
    reserve: int = 0
    enabled: bool = True

    def __post_init__(self) -> None:
        self.city_id = _to_int(self.city_id, 0, min_val=0)
        self.weapon_id = _to_int(self.weapon_id, 450, min_val=1)
        self.batch_mode = "fixed" if str(self.batch_mode or "").strip() == "fixed" else "max_8h"
        self.amount = _to_int(self.amount, 1000, min_val=1)
        self.reserve = _to_int(self.reserve, 0, min_val=0)
        self.enabled = bool(self.enabled)

    @classmethod
    def from_dict(cls, data: Any) -> "ArmyUpgradeItemConfig":
        if not isinstance(data, dict):
            return cls()
        raw_mode = str(data.get("batch_mode", "max_8h") or "max_8h").strip()
        return cls(
            city_id=_to_int(data.get("city_id", 0), 0, min_val=0),
            weapon_id=_to_int(data.get("weapon_id", 450), 450, min_val=1),
            batch_mode="fixed" if raw_mode == "fixed" else "max_8h",
            amount=_to_int(data.get("amount", 1000), 1000, min_val=1),
            reserve=_to_int(data.get("reserve", 0), 0, min_val=0),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class ArmyUpgradeProfile:
    items: list[ArmyUpgradeItemConfig] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Any) -> "ArmyUpgradeProfile":
        if not isinstance(data, dict):
            return cls()
        items: list[ArmyUpgradeItemConfig] = []
        raw_items = data.get("items")
        if isinstance(raw_items, list):
            for entry in raw_items:
                if isinstance(entry, dict):
                    cfg = ArmyUpgradeItemConfig.from_dict(entry)
                    if cfg.city_id > 0:
                        items.append(cfg)
        return cls(items=items)


@dataclass
class NienThuProfile:
    city_id: Optional[int] = None
    generals: list[int] = field(default_factory=list)
    target_infantry: int = 0
    target_cavalry: int = 0
    target_archers: int = 0
    auto_recruit: bool = False
    auto_morale: bool = False
    min_morale: int = 95
    speed_up_march: bool = False
    speed_up_return: bool = False
    stop_on_jade: bool = False
    use_world_chat: bool = True
    run_immediately: bool = True
    enabled: bool = False

    def __post_init__(self) -> None:
        self.city_id = _to_opt_pos_int(self.city_id)
        self.generals = _parse_int_list(self.generals, positive_only=True, unique=True)
        self.target_infantry = _to_int(self.target_infantry, 0, min_val=0)
        self.target_cavalry = _to_int(self.target_cavalry, 0, min_val=0)
        self.target_archers = _to_int(self.target_archers, 0, min_val=0)
        self.auto_recruit = bool(self.auto_recruit)
        self.auto_morale = bool(self.auto_morale)
        self.min_morale = _to_int(self.min_morale, 95, min_val=0, max_val=100)
        self.speed_up_march = bool(self.speed_up_march)
        self.speed_up_return = bool(self.speed_up_return)
        self.stop_on_jade = bool(self.stop_on_jade)
        self.use_world_chat = bool(self.use_world_chat)
        self.run_immediately = bool(self.run_immediately)
        self.enabled = bool(self.enabled)

    @classmethod
    def from_dict(cls, data: Any) -> "NienThuProfile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            city_id=_to_opt_pos_int(data.get("city_id")),
            generals=_parse_int_list(data.get("generals"), positive_only=True, unique=True),
            target_infantry=_to_int(data.get("target_infantry", 0), 0, min_val=0),
            target_cavalry=_to_int(data.get("target_cavalry", 0), 0, min_val=0),
            target_archers=_to_int(data.get("target_archers", 0), 0, min_val=0),
            auto_recruit=bool(data.get("auto_recruit", False)),
            auto_morale=bool(data.get("auto_morale", False)),
            min_morale=_to_int(data.get("min_morale", 95), 95, min_val=0, max_val=100),
            speed_up_march=bool(data.get("speed_up_march", False)),
            speed_up_return=bool(data.get("speed_up_return", False)),
            stop_on_jade=bool(data.get("stop_on_jade", False)),
            use_world_chat=bool(data.get("use_world_chat", True)),
            run_immediately=bool(data.get("run_immediately", True)),
            enabled=bool(data.get("enabled", False)),
        )


@dataclass
class TrainingProfile:
    enabled: bool = False
    vo_general_ids: list[int] = field(default_factory=list)
    van_general_ids: list[int] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Any) -> "TrainingProfile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            enabled=bool(data.get("enabled", False)),
            vo_general_ids=_parse_int_list(data.get("vo_general_ids"), positive_only=True, unique=True),
            van_general_ids=_parse_int_list(data.get("van_general_ids"), positive_only=True, unique=True),
        )


@dataclass
class CityCivilLevelingConfig:
    city_id: int = 0
    name: str = ""
    mayor_enabled: bool = False
    advisor_enabled: bool = False

    @classmethod
    def from_dict(cls, data: Any, default_city_id: int = 0) -> "CityCivilLevelingConfig":
        if not isinstance(data, dict):
            return cls(city_id=int(default_city_id or 0))
        parsed_cid = _to_opt_pos_int(data.get("city_id")) or (default_city_id if default_city_id > 0 else 0)
        return cls(
            city_id=int(parsed_cid),
            name=str(data.get("name", "") or ""),
            mayor_enabled=bool(data.get("mayor_enabled", False)),
            advisor_enabled=bool(data.get("advisor_enabled", False)),
        )


@dataclass
class CivilLevelingProfile:
    target_level: int = 100
    interval: int = 10
    cities: dict[str, CityCivilLevelingConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.target_level = _to_int(self.target_level, 100, min_val=1)
        self.interval = _to_int(self.interval, 10, min_val=1)

    @classmethod
    def from_dict(cls, data: Any) -> "CivilLevelingProfile":
        if not isinstance(data, dict):
            return cls()
        cities_map: dict[str, CityCivilLevelingConfig] = {}
        raw_cities = data.get("cities")
        if isinstance(raw_cities, dict):
            for cid_str, cinfo in raw_cities.items():
                parsed_key = _to_opt_pos_int(cid_str)
                if parsed_key is None:
                    continue
                cfg = CityCivilLevelingConfig.from_dict(cinfo, default_city_id=parsed_key)
                if cfg.city_id <= 0:
                    cfg.city_id = parsed_key
                cities_map[str(parsed_key)] = cfg
        return cls(
            target_level=_to_int(data.get("target_level", 100), 100, min_val=1),
            interval=_to_int(data.get("interval", 10), 10, min_val=1),
            cities=cities_map,
        )


@dataclass
class EquipProfile:
    vo_stat_priority: str = EQUIP_VO_PRIORITY_DEFAULT
    van_stat_priority: str = EQUIP_VAN_PRIORITY_DEFAULT

    @classmethod
    def from_dict(cls, data: Any) -> "EquipProfile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            vo_stat_priority=normalize_equip_priority(data.get("vo_stat_priority"), "vo"),
            van_stat_priority=normalize_equip_priority(data.get("van_stat_priority"), "van"),
        )


@dataclass
class BaseSyncResult:
    """Kết quả Đồng Bộ Danh Sách Căn Cứ vào Hồ Sơ Cấu Hình."""

    changed: bool = False
    added_ids: list[int] = field(default_factory=list)
    removed_ids: list[int] = field(default_factory=list)
    renamed_ids: list[int] = field(default_factory=list)
    updated_refs: list[str] = field(default_factory=list)


def _normalize_bases(bases: Any) -> list[tuple[int, str, bool]]:
    """Chuẩn hóa danh sách Căn Cứ (City hoặc dict) thành (id, name, is_camp)."""
    if not bases:
        return []
    out: list[tuple[int, str, bool]] = []
    seen: set[int] = set()
    for b in bases:
        if isinstance(b, dict):
            bid = _to_opt_int(b.get("id"))
            name = str(b.get("name", ""))
            is_camp = bool(b.get("is_camp", False) or b.get("type") == "Doanh trại" or (bid is not None and bid < 0))
        else:
            bid = _to_opt_int(getattr(b, "id", None))
            name = str(getattr(b, "name", ""))
            is_camp = bool(
                getattr(b, "is_camp", False)
                or getattr(b, "type", "") == "Doanh trại"
                or (bid is not None and bid < 0)
            )
        if bid is None or bid in seen:
            continue
        seen.add(bid)
        out.append((bid, name, is_camp))
    return out


def _prune_id_dict(mapping: dict[str, Any], valid_ids: set[int]) -> tuple[dict[str, Any], list[int], bool]:
    """Lọc bỏ các khóa ID không còn nằm trong tập hợp lệ."""
    kept: dict[str, Any] = {}
    removed: list[int] = []
    changed = False
    for k, v in mapping.items():
        parsed = _to_opt_int(k)
        if parsed is None or parsed not in valid_ids:
            if parsed is not None:
                removed.append(parsed)
            changed = True
            continue
        kept[str(parsed)] = v
        if str(parsed) != k:
            changed = True
    return kept, removed, changed


def _parse_minute_list(raw: Any, default: list[int]) -> list[int]:
    if raw is None:
        return list(default)
    items: list[Any]
    if isinstance(raw, str):
        items = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        return list(default)
    out: list[int] = []
    seen: set[int] = set()
    for it in items:
        try:
            val = int(float(str(it).strip()))
        except (TypeError, ValueError):
            continue
        if 1 <= val <= 720 and val not in seen:
            seen.add(val)
            out.append(val)
    out.sort(reverse=True)
    return out or list(default)


def _parse_int_id_list(raw: Any, *, max_items: int = 0) -> list[int]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: list[int] = []
    seen: set[int] = set()
    for it in raw:
        val = _to_opt_int(it)
        if val is None or val == 0 or val in seen:
            continue
        seen.add(val)
        out.append(val)
        if max_items > 0 and len(out) >= max_items:
            break
    return out


@dataclass
class ShireDefenseConfig:
    """Cấu hình Thủ Quận Thành Liên Minh ở cấp thành viên (ADR-0062)."""

    enabled: bool = False
    alert_only: bool = True
    join_attack_events: bool = False
    auto_enroll: bool = False
    auto_battle: bool = True
    selected_base_ids: list[int] = field(default_factory=list)
    general_ids: list[int] = field(default_factory=list)
    target_shire_ids: list[int] = field(default_factory=list)
    max_generals_per_shire: int = 5
    min_troops: int = 1000
    min_morale: int = 80
    auto_provision: bool = False
    early_alert_minutes: list[int] = field(default_factory=lambda: [60, 30, 15])
    closing_alert_minutes: list[int] = field(default_factory=lambda: [15, 5])
    battle_alert_minutes: list[int] = field(default_factory=lambda: [30, 10, 5])
    pause_pve_for_shire_defense: bool = True
    pause_pve_lead_minutes: int = 20
    pause_all_pve_on_shire_defense: bool = False

    def __post_init__(self) -> None:
        self.enabled = bool(self.enabled)
        self.alert_only = bool(self.alert_only)
        self.join_attack_events = bool(self.join_attack_events)
        self.auto_enroll = bool(self.auto_enroll)
        self.auto_battle = bool(self.auto_battle)
        self.selected_base_ids = _parse_int_id_list(self.selected_base_ids)
        self.general_ids = _parse_int_id_list(self.general_ids)
        self.target_shire_ids = [x for x in _parse_int_id_list(self.target_shire_ids) if x > 0]
        self.max_generals_per_shire = max(1, min(5, _to_int(self.max_generals_per_shire, 5)))
        self.min_troops = max(1, _to_int(self.min_troops, 1000))
        self.min_morale = max(0, min(100, _to_int(self.min_morale, 80)))
        self.auto_provision = bool(self.auto_provision)
        self.early_alert_minutes = _parse_minute_list(self.early_alert_minutes, [60, 30, 15])
        self.closing_alert_minutes = _parse_minute_list(self.closing_alert_minutes, [15, 5])
        self.battle_alert_minutes = _parse_minute_list(self.battle_alert_minutes, [30, 10, 5])
        self.pause_pve_for_shire_defense = bool(self.pause_pve_for_shire_defense)
        self.pause_pve_lead_minutes = max(1, min(120, _to_int(self.pause_pve_lead_minutes, 20)))
        self.pause_all_pve_on_shire_defense = bool(self.pause_all_pve_on_shire_defense)

    @classmethod
    def from_dict(cls, data: Any) -> "ShireDefenseConfig":
        if not isinstance(data, dict):
            return cls()
        return cls(
            enabled=data.get("enabled", False),
            alert_only=data.get("alert_only", True),
            join_attack_events=data.get("join_attack_events", False),
            auto_enroll=data.get("auto_enroll", False),
            auto_battle=data.get("auto_battle", True),
            selected_base_ids=data.get("selected_base_ids", []),
            general_ids=data.get("general_ids", []),
            target_shire_ids=data.get("target_shire_ids", []),
            max_generals_per_shire=data.get("max_generals_per_shire", 5),
            min_troops=data.get("min_troops", 1000),
            min_morale=data.get("min_morale", 80),
            auto_provision=data.get("auto_provision", False),
            early_alert_minutes=data.get("early_alert_minutes", [60, 30, 15]),
            closing_alert_minutes=data.get("closing_alert_minutes", [15, 5]),
            battle_alert_minutes=data.get("battle_alert_minutes", [30, 10, 5]),
            pause_pve_for_shire_defense=data.get("pause_pve_for_shire_defense", True),
            pause_pve_lead_minutes=data.get("pause_pve_lead_minutes", 20),
            pause_all_pve_on_shire_defense=data.get("pause_all_pve_on_shire_defense", False),
        )


@dataclass
class CountyDefenseConfig:
    """Cấu hình Giám sát & Thủ Huyện Thành Liên Minh qua Watchlist (ADR-0062)."""

    enabled: bool = False
    alert_only: bool = True
    watchlist_nids: list[int] = field(default_factory=list)
    poll_interval_normal_sec: int = 300
    poll_interval_window_sec: int = 45
    window_early_alert_minutes: list[int] = field(default_factory=lambda: [30, 10])
    alert_map_rob_window: bool = False
    alert_supply_rob_window: bool = False
    auto_reinforce: bool = False
    auto_battle: bool = True
    auto_recall: bool = True
    recall_grace_minutes: int = 8
    source_base_id: Optional[int] = None
    general_ids: list[int] = field(default_factory=list)
    min_troops: int = 10000
    min_morale: int = 80
    max_travel_minutes: int = 60
    max_money_fee: int = 0
    only_if_arrives_in_time: bool = True

    def __post_init__(self) -> None:
        self.enabled = bool(self.enabled)
        self.alert_only = bool(self.alert_only)
        self.watchlist_nids = [
            x for x in _parse_int_id_list(self.watchlist_nids, max_items=30) if x > 0
        ]
        self.poll_interval_normal_sec = max(60, min(1800, _to_int(self.poll_interval_normal_sec, 300)))
        self.poll_interval_window_sec = max(15, min(300, _to_int(self.poll_interval_window_sec, 45)))
        self.window_early_alert_minutes = _parse_minute_list(self.window_early_alert_minutes, [30, 10])
        self.alert_map_rob_window = bool(self.alert_map_rob_window)
        self.alert_supply_rob_window = bool(self.alert_supply_rob_window)
        self.auto_reinforce = bool(self.auto_reinforce)
        self.auto_battle = bool(self.auto_battle)
        self.auto_recall = bool(self.auto_recall)
        self.recall_grace_minutes = max(1, min(60, _to_int(self.recall_grace_minutes, 8)))
        self.source_base_id = _to_opt_int(self.source_base_id)
        self.general_ids = _parse_int_id_list(self.general_ids)
        self.min_troops = max(10000, _to_int(self.min_troops, 10000))
        self.min_morale = max(0, min(100, _to_int(self.min_morale, 80)))
        self.max_travel_minutes = max(1, min(720, _to_int(self.max_travel_minutes, 60)))
        self.max_money_fee = max(0, _to_int(self.max_money_fee, 0))
        self.only_if_arrives_in_time = bool(self.only_if_arrives_in_time)

    @classmethod
    def from_dict(cls, data: Any) -> "CountyDefenseConfig":
        if not isinstance(data, dict):
            return cls()
        return cls(
            enabled=data.get("enabled", False),
            alert_only=data.get("alert_only", True),
            watchlist_nids=data.get("watchlist_nids", []),
            poll_interval_normal_sec=data.get("poll_interval_normal_sec", 300),
            poll_interval_window_sec=data.get("poll_interval_window_sec", 45),
            window_early_alert_minutes=data.get("window_early_alert_minutes", [30, 10]),
            alert_map_rob_window=data.get("alert_map_rob_window", False),
            alert_supply_rob_window=data.get("alert_supply_rob_window", False),
            auto_reinforce=data.get("auto_reinforce", False),
            auto_battle=data.get("auto_battle", True),
            auto_recall=data.get("auto_recall", True),
            recall_grace_minutes=data.get("recall_grace_minutes", 8),
            source_base_id=data.get("source_base_id"),
            general_ids=data.get("general_ids", []),
            min_troops=data.get("min_troops", 10000),
            min_morale=data.get("min_morale", 80),
            max_travel_minutes=data.get("max_travel_minutes", 60),
            max_money_fee=data.get("max_money_fee", 0),
            only_if_arrives_in_time=data.get("only_if_arrives_in_time", True),
        )


@dataclass
class AllianceDefenseProfile:
    shire: ShireDefenseConfig = field(default_factory=ShireDefenseConfig)
    county: CountyDefenseConfig = field(default_factory=CountyDefenseConfig)

    @classmethod
    def from_dict(cls, data: Any) -> "AllianceDefenseProfile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            shire=ShireDefenseConfig.from_dict(data.get("shire")),
            county=CountyDefenseConfig.from_dict(data.get("county")),
        )


@dataclass
class Profile:
    version: int = PROFILE_SCHEMA_VERSION
    building: BuildingProfile = field(default_factory=BuildingProfile)
    research: ResearchProfile = field(default_factory=ResearchProfile)
    resource: ResourceProfile = field(default_factory=ResourceProfile)
    thao_phat: ThaoPhatProfile = field(default_factory=ThaoPhatProfile)
    goi_man: GoiManProfile = field(default_factory=GoiManProfile)
    binh_man: BinhManProfile = field(default_factory=BinhManProfile)
    logistics: LogisticsProfile = field(default_factory=LogisticsProfile)
    ditrai: DiTraiProfile = field(default_factory=DiTraiProfile)
    combat: CombatProfile = field(default_factory=CombatProfile)
    crafting: CraftProfile = field(default_factory=CraftProfile)
    army_upgrade: ArmyUpgradeProfile = field(default_factory=ArmyUpgradeProfile)
    notifications: NotificationConfig = field(default_factory=NotificationConfig)
    nien_thu: NienThuProfile = field(default_factory=NienThuProfile)
    training: TrainingProfile = field(default_factory=TrainingProfile)
    civil_leveling: CivilLevelingProfile = field(default_factory=CivilLevelingProfile)
    equip: EquipProfile = field(default_factory=EquipProfile)
    alliance_defense: AllianceDefenseProfile = field(default_factory=AllianceDefenseProfile)

    def sync_with_bases(
        self,
        bases: Any,
        *,
        add_missing_building_cities: bool = True,
    ) -> BaseSyncResult:
        """Đồng bộ toàn bộ Hồ Sơ theo danh sách Căn Cứ thực tế từ máy chủ (ADR-0040).

        Chỉ thanh lọc khi `bases` hợp lệ và khác rỗng; tuyệt đối không xóa dữ liệu khi
        danh sách máy chủ rỗng do lỗi mạng hoặc phiên hết hạn.
        """
        norm = _normalize_bases(bases)
        if not norm:
            return BaseSyncResult(changed=False)

        valid_base_ids = {bid for bid, _, _ in norm}
        valid_city_ids = {bid for bid, _, is_camp in norm if not is_camp}
        base_name_map = {bid: name for bid, name, _ in norm}
        first_base_id = norm[0][0]
        first_city_id = next((bid for bid, _, is_camp in norm if not is_camp), None)

        res = BaseSyncResult()
        removed_set: set[int] = set()

        # 1. Building.cities (áp dụng cho cả Thành và Doanh trại)
        old_bld_cities = self.building.cities
        had_bld_cities = bool(old_bld_cities)
        parsed_old_bld: dict[int, CityBuildingConfig] = {}
        for k, cfg in old_bld_cities.items():
            pid = _to_opt_int(k)
            if pid is None or pid not in valid_base_ids:
                if pid is not None:
                    removed_set.add(pid)
                res.changed = True
                continue
            parsed_old_bld[pid] = cfg

        if add_missing_building_cities:
            new_bld_cities: dict[str, CityBuildingConfig] = {}
            for idx, (bid, bname, _is_camp) in enumerate(norm):
                if bid in parsed_old_bld:
                    cfg = parsed_old_bld[bid]
                    if cfg.name != bname:
                        cfg.name = bname
                        res.renamed_ids.append(bid)
                        res.changed = True
                    new_bld_cities[str(bid)] = cfg
                else:
                    new_bld_cities[str(bid)] = CityBuildingConfig(
                        name=bname,
                        enabled=(not had_bld_cities and idx == 0),
                        plans=[],
                    )
                    res.added_ids.append(bid)
                    res.changed = True
            self.building.cities = new_bld_cities
        else:
            new_bld_cities = {}
            for bid, cfg in parsed_old_bld.items():
                bname = base_name_map[bid]
                if cfg.name != bname:
                    cfg.name = bname
                    res.renamed_ids.append(bid)
                    res.changed = True
                new_bld_cities[str(bid)] = cfg
            self.building.cities = new_bld_cities

        # 2. Resource.resource_cities (cùng tập roster.bases với building.cities)
        old_res_cities = list(self.resource.resource_cities)
        filtered_res_cities = sorted({cid for cid in old_res_cities if cid in valid_base_ids})
        for cid in old_res_cities:
            if cid not in valid_base_ids:
                removed_set.add(cid)
        if filtered_res_cities != old_res_cities:
            self.resource.resource_cities = filtered_res_cities
            res.changed = True

        # 3. BinhMan.bases & tham chiếu current_base_id / parent_city_id / camp_id
        new_bm_bases, bm_removed, bm_changed = _prune_id_dict(self.binh_man.bases, valid_base_ids)
        removed_set.update(bm_removed)
        if bm_changed:
            res.changed = True
        for bid_str, bcfg in new_bm_bases.items():
            bid = int(bid_str)
            bname = base_name_map.get(bid, "")
            if bname and bcfg.name != bname:
                bcfg.name = bname
                if bid not in res.renamed_ids:
                    res.renamed_ids.append(bid)
                res.changed = True
            if bcfg.parent_city_id is not None and bcfg.parent_city_id not in valid_city_ids:
                bcfg.parent_city_id = first_city_id
                res.updated_refs.append(f"binh_man.bases.{bid_str}.parent_city_id")
                res.changed = True
            if bcfg.camp_id is not None and bcfg.camp_id not in valid_base_ids:
                bcfg.camp_id = None
                res.updated_refs.append(f"binh_man.bases.{bid_str}.camp_id")
                res.changed = True
        self.binh_man.bases = new_bm_bases

        if self.binh_man.current_base_id is not None and self.binh_man.current_base_id not in valid_base_ids:
            self.binh_man.current_base_id = first_base_id
            res.updated_refs.append("binh_man.current_base_id")
            res.changed = True

        # 4. Crafting.cities (chỉ Thành)
        new_craft_cities, craft_removed, craft_changed = _prune_id_dict(self.crafting.cities, valid_city_ids)
        removed_set.update(craft_removed)
        if craft_changed:
            self.crafting.cities = new_craft_cities
            res.changed = True

        # 5. ArmyUpgrade.items (chỉ Thành)
        if self.army_upgrade.items:
            kept_au: list[ArmyUpgradeItemConfig] = []
            for au_item in self.army_upgrade.items:
                if au_item.city_id in valid_city_ids:
                    kept_au.append(au_item)
                else:
                    if au_item.city_id != 0:
                        removed_set.add(au_item.city_id)
                    res.changed = True
            self.army_upgrade.items = kept_au

        # 6. CivilLeveling.cities (chỉ Thành)
        new_cl_cities, cl_removed, cl_changed = _prune_id_dict(self.civil_leveling.cities, valid_city_ids)
        removed_set.update(cl_removed)
        if cl_changed:
            res.changed = True
        for cid_str, ccfg in new_cl_cities.items():
            cid = int(cid_str)
            cname = base_name_map.get(cid, "")
            if cname and ccfg.name != cname:
                ccfg.name = cname
                if cid not in res.renamed_ids:
                    res.renamed_ids.append(cid)
                res.changed = True
        self.civil_leveling.cities = new_cl_cities

        # 7. Logistics (chỉ Thành cho chuyển quân giới qua Chợ và qua Quân đội)
        if self.logistics.transfer_orders:
            kept_orders: list[dict] = []
            for order in self.logistics.transfer_orders:
                f_cid = _to_opt_int(order.get("from_city_id"))
                t_cid = _to_opt_int(order.get("to_city_id"))
                if f_cid in valid_city_ids and t_cid in valid_city_ids:
                    kept_orders.append(order)
                else:
                    if f_cid is not None and f_cid not in valid_city_ids:
                        removed_set.add(f_cid)
                    if t_cid is not None and t_cid not in valid_city_ids:
                        removed_set.add(t_cid)
                    res.changed = True
            if len(kept_orders) != len(self.logistics.transfer_orders):
                self.logistics.transfer_orders = kept_orders
                res.updated_refs.append("logistics.transfer_orders")

        if self.logistics.resource_transfer_orders:
            kept_res_orders: list[dict] = []
            for order in self.logistics.resource_transfer_orders:
                f_cid = _to_opt_int(order.get("from_city_id"))
                dest_type = str(order.get("dest_type", "base") or "base")
                t_bid = _to_opt_int(order.get("to_base_id"))
                src_ok = f_cid in valid_city_ids
                dst_ok = (dest_type == "coord") or (t_bid in valid_base_ids)
                if src_ok and dst_ok:
                    kept_res_orders.append(order)
                else:
                    if f_cid is not None and f_cid not in valid_city_ids:
                        removed_set.add(f_cid)
                    if dest_type != "coord" and t_bid is not None and t_bid not in valid_base_ids:
                        removed_set.add(t_bid)
                    res.changed = True
            if len(kept_res_orders) != len(self.logistics.resource_transfer_orders):
                self.logistics.resource_transfer_orders = kept_res_orders
                res.updated_refs.append("logistics.resource_transfer_orders")

        if (
            self.logistics.army_transfer_from_city_id is not None
            and self.logistics.army_transfer_from_city_id not in valid_city_ids
        ):
            self.logistics.army_transfer_from_city_id = None
            res.updated_refs.append("logistics.army_transfer_from_city_id")
            res.changed = True

        if (
            self.logistics.army_transfer_to_city_id is not None
            and self.logistics.army_transfer_to_city_id not in valid_city_ids
        ):
            self.logistics.army_transfer_to_city_id = None
            res.updated_refs.append("logistics.army_transfer_to_city_id")
            res.changed = True

        # 8. Các trường tham chiếu đơn theo Thành (roster.cities)
        for attr_name, section in (
            ("research.city_id", self.research),
            ("thao_phat.city_id", self.thao_phat),
            ("goi_man.city_id", self.goi_man),
            ("nien_thu.city_id", self.nien_thu),
        ):
            cur_val = section.city_id
            if cur_val is not None and cur_val not in valid_city_ids:
                section.city_id = first_city_id
                res.updated_refs.append(attr_name)
                res.changed = True

        # 9. Thủ thành Liên Minh (ADR-0062)
        if self.alliance_defense.shire.selected_base_ids:
            kept_shire_bases = [
                bid for bid in self.alliance_defense.shire.selected_base_ids
                if bid in valid_base_ids
            ]
            if len(kept_shire_bases) != len(self.alliance_defense.shire.selected_base_ids):
                for bid in self.alliance_defense.shire.selected_base_ids:
                    if bid not in valid_base_ids:
                        removed_set.add(bid)
                self.alliance_defense.shire.selected_base_ids = kept_shire_bases
                res.updated_refs.append("alliance_defense.shire.selected_base_ids")
                res.changed = True

        c_src = self.alliance_defense.county.source_base_id
        if c_src is not None and c_src not in valid_base_ids:
            removed_set.add(c_src)
            self.alliance_defense.county.source_base_id = first_base_id
            res.updated_refs.append("alliance_defense.county.source_base_id")
            res.changed = True

        res.removed_ids = sorted(removed_set)
        return res

    def to_dict(self) -> dict:
        data = asdict(self)
        data["version"] = PROFILE_SCHEMA_VERSION
        data["notifications"] = self.notifications.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: Any) -> "Profile":
        if not isinstance(data, dict):
            return cls()
        return cls(
            version=PROFILE_SCHEMA_VERSION,
            building=BuildingProfile.from_dict(data.get("building")),
            research=ResearchProfile.from_dict(data.get("research")),
            resource=ResourceProfile.from_dict(data.get("resource")),
            thao_phat=ThaoPhatProfile.from_dict(data.get("thao_phat")),
            goi_man=GoiManProfile.from_dict(data.get("goi_man")),
            binh_man=BinhManProfile.from_dict(data.get("binh_man")),
            logistics=LogisticsProfile.from_dict(data.get("logistics")),
            ditrai=DiTraiProfile.from_dict(data.get("ditrai")),
            combat=CombatProfile.from_dict(data.get("combat")),
            crafting=CraftProfile.from_dict(data.get("crafting")),
            army_upgrade=ArmyUpgradeProfile.from_dict(data.get("army_upgrade")),
            notifications=NotificationConfig.from_dict(data.get("notifications")),
            nien_thu=NienThuProfile.from_dict(data.get("nien_thu")),
            training=TrainingProfile.from_dict(data.get("training")),
            civil_leveling=CivilLevelingProfile.from_dict(data.get("civil_leveling")),
            equip=EquipProfile.from_dict(data.get("equip")),
            alliance_defense=AllianceDefenseProfile.from_dict(data.get("alliance_defense")),
        )


class ProfileStore:
    """Kho Lưu Trữ Hồ Sơ Cấu Hình (Domain Repository — lược đồ v2)."""

    @classmethod
    def default_profile_name(cls, username: str, server_id: int) -> str:
        """Tạo tên file hồ sơ riêng biệt bắt buộc theo tài khoản và server (ADR-0012 / ADR-0061)."""
        clean_user = str(username or "").strip()
        try:
            sid = int(server_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("Server ID không hợp lệ để định danh hồ sơ cấu hình.") from exc
        if not clean_user or sid <= 0:
            raise ValueError(
                "Hồ Sơ Tài Khoản Riêng Biệt bắt buộc có username và server_id > 0."
            )
        return f"auto_profile_{clean_user}_{sid}.json"

    @classmethod
    def resolve_profile_path(
        cls,
        target_path: Optional[Union[str, Path]] = None,
        username: str = "",
        server_id: int = 0,
        data_dir: Optional[Union[str, Path]] = None,
    ) -> Path:
        """Giải quyết đường dẫn file hồ sơ riêng biệt (không fallback `auto_profile.json`)."""
        if target_path:
            return Path(target_path)
        base_dir = get_data_dir(data_dir)
        return base_dir / cls.default_profile_name(username, server_id)

    @classmethod
    def load(cls, filepath: Union[str, Path]) -> Profile:
        """Nạp hồ sơ cấu hình từ tập tin JSON theo lược đồ v2."""
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Không tìm thấy tập tin hồ sơ: {path.name}")
        content = path.read_text(encoding="utf-8")
        data = json.loads(content)
        return Profile.from_dict(data)

    @classmethod
    def save(cls, profile: Profile, filepath: Union[str, Path]) -> Path:
        """Lưu hồ sơ cấu hình nguyên tử (atomic write-and-replace)."""
        target = Path(filepath)
        data = profile.to_dict()
        json_content = json.dumps(data, ensure_ascii=False, indent=2)
        return atomic_write_text(target, json_content)
