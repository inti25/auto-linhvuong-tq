"""Adapter API & Domain Models cho Thủ Quận Thành & Huyện Thành Liên Minh (ADR-0062).

Chỉ cung cấp nghiệp vụ cấp Thành viên (Member-only):
- Đọc trạng thái Quận thành (`Common.ashx?id=144/145/146 tag=1/60`) & báo danh (`OPT.ashx?id=182`).
- Đọc danh sách Huyện thành (`/Interfaces/Alliance_npc_cities.aspx`), ánh xạ `mid -> nid`,
  quân tình Phong Hỏa Đài (`Common.ashx?id=18`), công trình (`City.ashx?id=5`), thành phòng (`/api/defend/info`).
- Xem trước & gửi quân Chi viện (`Common.ashx?id=49`, `OPT.ashx?id=53 lType=2`, tối thiểu 10.000 binh),
  hủy hành quân (`OPT.ashx?id=14`), xem quân trú đóng (`Common.ashx?id=42`), triệu hồi (`OPT.ashx?id=40`),
  và bật/tắt tham chiến phòng thủ (`OPT.ashx?id=101`).

Tuyệt đối KHÔNG triển khai nghiệp vụ quan chức (`OPT.ashx?id=183/184`, `Common.ashx?id=146 tag=2`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
import threading
import time
from typing import Any, Callable, Optional

from .coords import coords_from_mid
from .gateway import GatewayClient, call_read_api, call_read_fn
from .tasks.base import CaptchaRequired

logger = logging.getLogger("linhvuong.alliance_cities")

MIN_REINFORCE_TROOPS = 10000

SHIRE_TYPE_NAMES: dict[int, str] = {
    0: "Không có sự kiện",
    1: "Chiếm quận vô chủ",
    2: "Tranh đoạt quận PvP",
    3: "Bảo vệ quận (NPC + Siêu BOSS)",
}

SHIRE_STAGE_NAMES: dict[int, str] = {
    0: "Tu chỉnh",
    1: "Đấu giá Hổ Phù",
    2: "Báo danh & Phái binh",
    3: "Đang chiến đấu",
    4: "Chờ khai chiến",
}

ALLIANCE_DEFENSE_ERROR_MESSAGES: dict[int, str] = {
    73: "Máy chủ yêu cầu giải Captcha (73)",
    110: "Máy chủ yêu cầu giải Captcha (110)",
    204: "Không thể chi viện mục tiêu này (204)",
    211: "Chưa đến giờ báo danh (211)",
    214: "Võ tướng không đủ thể lực (214)",
    215: "Võ tướng không mang binh (215)",
    218: "Thời gian gia nhập liên minh chưa đủ điều kiện (218)",
    219: "Đã đạt giới hạn số đội cá nhân được phép báo danh (219)",
    220: "Liên minh đã đạt giới hạn số đội tối đa (220)",
    236: "Hiện không có hoạt động Quận thành (236)",
    239: "Mục tiêu chưa mở (239)",
    246: "Đang trong trạng thái miễn chiến (246)",
    251: "Đã hết hạn báo danh (251)",
    253: "Danh sách báo danh đã đầy (253)",
    284: "Thành chủ đã thiết lập hành động cho quân (284)",
    318: "Không đủ quyền quan chức liên minh (318)",
    319: "Thiếu số Huyện thành tối thiểu để chiếm thêm Quận thành (319)",
    331: "Quân số chi viện dưới ngưỡng tối thiểu 10.000 binh (331)",
    332: "Không đủ binh lực xuất chinh (332)",
    198599: "Phiên đăng nhập đã hết hạn (198599)",
}

# Khung giờ sự kiện Huyện thành theo Config.Time_type (giờ server UTC+8)
COUNTY_OCCUPY_WINDOW_UTC8: tuple[int, int] = (20 * 3600, 22 * 3600)
COUNTY_SUPPLY_ROB_WINDOW_UTC8: tuple[int, int] = (15 * 3600, 18 * 3600)
COUNTY_MAP_ROB_WINDOWS_UTC8: tuple[tuple[int, int], ...] = (
    (13 * 3600, 14 * 3600),
    (21 * 3600, 22 * 3600),
)

_CAPTCHA_RETS = frozenset({73, 110})


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or isinstance(val, bool):
            return default
        s = str(val).strip()
        if not s:
            return default
        return int(float(s))
    except (ValueError, TypeError):
        return default


def _raise_if_captcha(resp: Any) -> None:
    if isinstance(resp, dict) and _safe_int(resp.get("ret"), 0) in _CAPTCHA_RETS:
        raise CaptchaRequired(f"Máy chủ yêu cầu giải Captcha (ret={resp.get('ret')}).")


def format_alliance_error(ret: int, fallback: str = "") -> str:
    return ALLIANCE_DEFENSE_ERROR_MESSAGES.get(
        int(ret), fallback or f"Lỗi máy chủ (ret={ret})"
    )


def _gateway_server_id(gateway: Any) -> int:
    return _safe_int(getattr(gateway, "server_id", 0), 0)


# ---------------------------------------------------------------------------
# Domain Models
# ---------------------------------------------------------------------------


@dataclass
class ShireEntry:
    npccity_id: int
    name: str
    owner_ally_id: int = 0
    owner_ally_name: str = ""
    challenger_ally_id: int = 0
    challenger_ally_name: str = ""
    bid_votes: int = 0
    next_round_left: int = 0
    state_id: int = 0
    mid: int = 0

    @property
    def coords(self) -> tuple[int, int]:
        return coords_from_mid(self.mid) if self.mid > 0 else (0, 0)

    def is_defending(self, ally_id: int, event_type: int) -> bool:
        return ally_id > 0 and event_type in (2, 3) and self.owner_ally_id == ally_id

    def is_attacking(self, ally_id: int, event_type: int) -> bool:
        return ally_id > 0 and event_type in (1, 2) and self.challenger_ally_id == ally_id

    def can_join(self, ally_id: int, event_type: int, include_attack: bool = False) -> bool:
        if self.is_defending(ally_id, event_type):
            return True
        if include_attack and self.is_attacking(ally_id, event_type):
            return True
        return False

    def to_dict(self, ally_id: int = 0, event_type: int = 0) -> dict[str, Any]:
        x, y = self.coords
        return {
            "npccity_id": self.npccity_id,
            "name": self.name,
            "owner_ally_id": self.owner_ally_id,
            "owner_ally_name": self.owner_ally_name,
            "challenger_ally_id": self.challenger_ally_id,
            "challenger_ally_name": self.challenger_ally_name,
            "bid_votes": self.bid_votes,
            "next_round_left": self.next_round_left,
            "state_id": self.state_id,
            "mid": self.mid,
            "x": x,
            "y": y,
            "is_defending": self.is_defending(ally_id, event_type),
            "is_attacking": self.is_attacking(ally_id, event_type),
        }


@dataclass
class ShireEventState:
    event_type: int = 0
    stage: int = 0
    left_seconds: int = 0
    ally_id: int = 0
    level: int = 0
    rule: list[int] = field(default_factory=list)
    shires: list[ShireEntry] = field(default_factory=list)
    fetched_at: float = 0.0

    @property
    def max_per_member(self) -> int:
        return max(1, _safe_int(self.rule[3], 5)) if len(self.rule) > 3 else 5

    @property
    def max_per_ally(self) -> int:
        return max(1, _safe_int(self.rule[4], 30)) if len(self.rule) > 4 else 30

    @property
    def bout_seconds(self) -> int:
        return max(30, _safe_int(self.rule[6], 90)) if len(self.rule) > 6 else 90

    def defense_shires(self, target_ids: Optional[list[int]] = None) -> list[ShireEntry]:
        allow = {int(x) for x in (target_ids or []) if int(x) > 0}
        out = [s for s in self.shires if s.is_defending(self.ally_id, self.event_type)]
        if allow:
            out = [s for s in out if s.npccity_id in allow]
        return out

    def joinable_shires(
        self,
        *,
        include_attack: bool = False,
        target_ids: Optional[list[int]] = None,
    ) -> list[ShireEntry]:
        allow = {int(x) for x in (target_ids or []) if int(x) > 0}
        out = [
            s
            for s in self.shires
            if s.can_join(self.ally_id, self.event_type, include_attack=include_attack)
        ]
        if allow:
            out = [s for s in out if s.npccity_id in allow]
        return out

    def event_key(self, target_ids: Optional[list[int]] = None) -> str:
        ids = sorted(s.npccity_id for s in self.defense_shires(target_ids=target_ids))
        return f"shire:type{self.event_type}:ally{self.ally_id}:{','.join(str(i) for i in ids)}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type,
            "event_type_name": SHIRE_TYPE_NAMES.get(self.event_type, f"Loại {self.event_type}"),
            "stage": self.stage,
            "stage_name": SHIRE_STAGE_NAMES.get(self.stage, f"Pha {self.stage}"),
            "left_seconds": self.left_seconds,
            "ally_id": self.ally_id,
            "level": self.level,
            "rule": list(self.rule),
            "max_per_member": self.max_per_member,
            "max_per_ally": self.max_per_ally,
            "bout_seconds": self.bout_seconds,
            "event_key": self.event_key(),
            "fetched_at": self.fetched_at,
            "shires": [s.to_dict(ally_id=self.ally_id, event_type=self.event_type) for s in self.shires],
        }


@dataclass
class ShireTroopEntry:
    seqno: int
    uid: int
    uname: str
    hero_id: int
    hero_name: str
    hist_series: str = ""
    selected: bool = False
    level: int = 0
    infantry: int = 0
    cavalry: int = 0
    bowman: int = 0
    mangonel: int = 0
    morale: int = 0

    @property
    def total_troops(self) -> int:
        return self.infantry + self.cavalry + self.bowman + self.mangonel

    def to_dict(self) -> dict[str, Any]:
        return {
            "seqno": self.seqno,
            "uid": self.uid,
            "uname": self.uname,
            "hero_id": self.hero_id,
            "hero_name": self.hero_name,
            "hist_series": self.hist_series,
            "selected": self.selected,
            "level": self.level,
            "infantry": self.infantry,
            "cavalry": self.cavalry,
            "bowman": self.bowman,
            "mangonel": self.mangonel,
            "total_troops": self.total_troops,
            "morale": self.morale,
        }


@dataclass
class ShireEligibleGeneral:
    name: str
    hero_id: int
    hist_series: str = ""
    level: int = 0
    infantry: int = 0
    cavalry: int = 0
    bowman: int = 0
    mangonel: int = 0
    morale: int = 0
    tactician_name: str = ""
    tactician_id: int = 0
    base_id: int = 0

    @property
    def total_troops(self) -> int:
        return self.infantry + self.cavalry + self.bowman + self.mangonel

    @property
    def can_enroll(self) -> bool:
        return (self.infantry + self.cavalry + self.bowman) > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "hero_id": self.hero_id,
            "hist_series": self.hist_series,
            "level": self.level,
            "infantry": self.infantry,
            "cavalry": self.cavalry,
            "bowman": self.bowman,
            "mangonel": self.mangonel,
            "total_troops": self.total_troops,
            "morale": self.morale,
            "tactician_name": self.tactician_name,
            "tactician_id": self.tactician_id,
            "base_id": self.base_id,
            "can_enroll": self.can_enroll,
        }


@dataclass
class CountyCitySummary:
    index: int
    state_name: str
    mid: int
    x: int
    y: int
    gov_level: int = 0
    wall_level: int = 0
    nid: int = 0
    name: str = "Huyện thành"

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "state_name": self.state_name,
            "mid": self.mid,
            "x": self.x,
            "y": self.y,
            "gov_level": self.gov_level,
            "wall_level": self.wall_level,
            "nid": self.nid,
            "name": self.name,
        }


@dataclass
class CountyMarch:
    move_type: int
    attacker_uid: int
    attacker_name: str
    source_id: int
    source_name: str
    source_x: int
    source_y: int
    remaining_seconds: int
    arrival_epoch: float = 0.0

    @property
    def is_attack(self) -> bool:
        return self.move_type == 1

    @property
    def signature(self) -> tuple[int, int, int, int]:
        return (self.attacker_uid, self.source_id, self.source_x, self.source_y)

    def to_dict(self) -> dict[str, Any]:
        return {
            "move_type": self.move_type,
            "is_attack": self.is_attack,
            "attacker_uid": self.attacker_uid,
            "attacker_name": self.attacker_name,
            "source_id": self.source_id,
            "source_name": self.source_name,
            "source_x": self.source_x,
            "source_y": self.source_y,
            "remaining_seconds": self.remaining_seconds,
            "arrival_epoch": self.arrival_epoch,
        }


@dataclass
class CountyAlarmState:
    nid: int
    battle_id: int = 0
    next_bout_left: int = 0
    marches: list[CountyMarch] = field(default_factory=list)
    fetched_at: float = 0.0

    @property
    def attack_marches(self) -> list[CountyMarch]:
        return [m for m in self.marches if m.is_attack]

    @property
    def under_attack(self) -> bool:
        return self.battle_id > 0 or bool(self.attack_marches)

    @property
    def earliest_attack_seconds(self) -> Optional[int]:
        secs = [m.remaining_seconds for m in self.attack_marches if m.remaining_seconds >= 0]
        return min(secs) if secs else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "nid": self.nid,
            "battle_id": self.battle_id,
            "next_bout_left": self.next_bout_left,
            "under_attack": self.under_attack,
            "earliest_attack_seconds": self.earliest_attack_seconds,
            "marches": [m.to_dict() for m in self.marches],
            "fetched_at": self.fetched_at,
        }


@dataclass
class StationedOutTroop:
    state: int
    owner_uid: int
    owner_name: str
    target_id: int
    target_name: str
    target_x: int
    target_y: int
    general_id: int
    general_name: str
    infantry: int = 0
    cavalry: int = 0
    bowman: int = 0
    mangonel: int = 0
    morale: int = 0
    food_cost: int = 0
    origin_base_id: int = 0

    @property
    def total_troops(self) -> int:
        return self.infantry + self.cavalry + self.bowman + self.mangonel

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "owner_uid": self.owner_uid,
            "owner_name": self.owner_name,
            "target_id": self.target_id,
            "target_name": self.target_name,
            "target_x": self.target_x,
            "target_y": self.target_y,
            "general_id": self.general_id,
            "general_name": self.general_name,
            "infantry": self.infantry,
            "cavalry": self.cavalry,
            "bowman": self.bowman,
            "mangonel": self.mangonel,
            "total_troops": self.total_troops,
            "morale": self.morale,
            "food_cost": self.food_cost,
            "origin_base_id": self.origin_base_id,
        }


@dataclass
class ReinforcePreview:
    dest_id: int
    dest_name: str
    dest_food: int
    dest_ally_id: int
    dest_ally_name: str
    dest_x: int
    dest_y: int
    duration_seconds: int
    money_fee: int
    generals: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dest_id": self.dest_id,
            "dest_name": self.dest_name,
            "dest_food": self.dest_food,
            "dest_ally_id": self.dest_ally_id,
            "dest_ally_name": self.dest_ally_name,
            "dest_x": self.dest_x,
            "dest_y": self.dest_y,
            "duration_seconds": self.duration_seconds,
            "money_fee": self.money_fee,
            "generals": list(self.generals),
        }


# ---------------------------------------------------------------------------
# Shared Read-Only Cache theo (server_id, ally_id)
# ---------------------------------------------------------------------------


class AllianceCityCache:
    """Bộ nhớ đệm read-only dùng chung giữa nhiều tài khoản cùng liên minh."""

    def __init__(
        self,
        *,
        shire_ttl: float = 20.0,
        county_list_ttl: float = 300.0,
        county_alarm_ttl: float = 15.0,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        self._shire_ttl = max(1.0, float(shire_ttl))
        self._county_list_ttl = max(10.0, float(county_list_ttl))
        self._county_alarm_ttl = max(1.0, float(county_alarm_ttl))
        self._time_fn = time_fn
        self._lock = threading.Lock()
        self._shire: dict[tuple[int, int], tuple[float, ShireEventState]] = {}
        self._county_lists: dict[tuple[int, int], tuple[float, list[CountyCitySummary]]] = {}
        self._county_alarms: dict[tuple[int, int], tuple[float, CountyAlarmState]] = {}
        self._mid_to_nid: dict[tuple[int, int], int] = {}

    def get_shire(self, server_id: int, ally_id: int) -> Optional[ShireEventState]:
        key = (int(server_id), int(ally_id))
        now = self._time_fn()
        with self._lock:
            item = self._shire.get(key)
            if item and (now - item[0]) < self._shire_ttl:
                return item[1]
        return None

    def set_shire(self, server_id: int, ally_id: int, state: ShireEventState) -> None:
        now = self._time_fn()
        with self._lock:
            self._shire[(int(server_id), int(ally_id))] = (now, state)
            if ally_id == 0 and state.ally_id > 0:
                self._shire[(int(server_id), int(state.ally_id))] = (now, state)

    def get_county_list(self, server_id: int, ally_id: int) -> Optional[list[CountyCitySummary]]:
        key = (int(server_id), int(ally_id))
        now = self._time_fn()
        with self._lock:
            item = self._county_lists.get(key)
            if item and (now - item[0]) < self._county_list_ttl:
                return [
                    CountyCitySummary(
                        index=c.index,
                        state_name=c.state_name,
                        mid=c.mid,
                        x=c.x,
                        y=c.y,
                        gov_level=c.gov_level,
                        wall_level=c.wall_level,
                        nid=c.nid or self._mid_to_nid.get((int(server_id), int(c.mid)), 0),
                        name=c.name,
                    )
                    for c in item[1]
                ]
        return None

    def set_county_list(self, server_id: int, ally_id: int, items: list[CountyCitySummary]) -> None:
        now = self._time_fn()
        with self._lock:
            self._county_lists[(int(server_id), int(ally_id))] = (now, list(items))
            for c in items:
                if c.nid > 0:
                    self._mid_to_nid[(int(server_id), int(c.mid))] = int(c.nid)

    def get_county_alarm(self, server_id: int, nid: int) -> Optional[CountyAlarmState]:
        key = (int(server_id), int(nid))
        now = self._time_fn()
        with self._lock:
            item = self._county_alarms.get(key)
            if item and (now - item[0]) < self._county_alarm_ttl:
                return item[1]
        return None

    def set_county_alarm(self, server_id: int, nid: int, alarm: CountyAlarmState) -> None:
        with self._lock:
            self._county_alarms[(int(server_id), int(nid))] = (self._time_fn(), alarm)

    def get_mid_nid(self, server_id: int, mid: int) -> int:
        with self._lock:
            return self._mid_to_nid.get((int(server_id), int(mid)), 0)

    def set_mid_nid(self, server_id: int, mid: int, nid: int) -> None:
        if nid > 0:
            with self._lock:
                self._mid_to_nid[(int(server_id), int(mid))] = int(nid)


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------


def parse_shire_event(resp: dict[str, Any], *, now_epoch: Optional[float] = None) -> ShireEventState:
    shires: list[ShireEntry] = []
    for row in resp.get("shire") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        shires.append(
            ShireEntry(
                npccity_id=_safe_int(row[0], 0),
                name=str(row[1] or ""),
                owner_ally_id=_safe_int(row[2], 0) if len(row) > 2 else 0,
                owner_ally_name=str(row[3] or "") if len(row) > 3 else "",
                challenger_ally_id=_safe_int(row[4], 0) if len(row) > 4 else 0,
                challenger_ally_name=str(row[5] or "") if len(row) > 5 else "",
                bid_votes=_safe_int(row[6], 0) if len(row) > 6 else 0,
                next_round_left=_safe_int(row[7], 0) if len(row) > 7 else 0,
                state_id=_safe_int(row[8], 0) if len(row) > 8 else 0,
                mid=_safe_int(row[9], 0) if len(row) > 9 else 0,
            )
        )
    rule_raw = resp.get("rule") or []
    rule = [_safe_int(x, 0) for x in rule_raw] if isinstance(rule_raw, (list, tuple)) else []
    return ShireEventState(
        event_type=_safe_int(resp.get("type"), 0),
        stage=_safe_int(resp.get("stage"), 0),
        left_seconds=max(0, _safe_int(resp.get("left"), 0)),
        ally_id=_safe_int(resp.get("ally_id"), 0),
        level=_safe_int(resp.get("level"), 0),
        rule=rule,
        shires=shires,
        fetched_at=time.time() if now_epoch is None else float(now_epoch),
    )


def parse_shire_enrolled_troops(resp: dict[str, Any]) -> list[ShireTroopEntry]:
    out: list[ShireTroopEntry] = []
    for row in resp.get("troops") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        out.append(
            ShireTroopEntry(
                seqno=_safe_int(row[0], 0),
                uid=_safe_int(row[1], 0),
                uname=str(row[2] or ""),
                hero_id=_safe_int(row[3], 0),
                hero_name=str(row[4] or ""),
                hist_series=str(row[5] or "") if len(row) > 5 else "",
                selected=(_safe_int(row[6], 0) == 1) if len(row) > 6 else False,
                level=_safe_int(row[7], 0) if len(row) > 7 else 0,
                infantry=_safe_int(row[8], 0) if len(row) > 8 else 0,
                cavalry=_safe_int(row[9], 0) if len(row) > 9 else 0,
                bowman=_safe_int(row[10], 0) if len(row) > 10 else 0,
                mangonel=_safe_int(row[11], 0) if len(row) > 11 else 0,
                morale=_safe_int(row[12], 0) if len(row) > 12 else 0,
            )
        )
    return out


def parse_shire_eligible_generals(resp: dict[str, Any], *, base_id: int = 0) -> list[ShireEligibleGeneral]:
    out: list[ShireEligibleGeneral] = []
    for row in resp.get("generals") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        out.append(
            ShireEligibleGeneral(
                name=str(row[0] or ""),
                hero_id=_safe_int(row[1], 0),
                hist_series=str(row[2] or "") if len(row) > 2 else "",
                level=_safe_int(row[3], 0) if len(row) > 3 else 0,
                infantry=_safe_int(row[4], 0) if len(row) > 4 else 0,
                cavalry=_safe_int(row[5], 0) if len(row) > 5 else 0,
                bowman=_safe_int(row[6], 0) if len(row) > 6 else 0,
                mangonel=_safe_int(row[7], 0) if len(row) > 7 else 0,
                morale=_safe_int(row[8], 0) if len(row) > 8 else 0,
                tactician_name=str(row[9] or "") if len(row) > 9 else "",
                tactician_id=_safe_int(row[10], 0) if len(row) > 10 else 0,
                base_id=int(base_id),
            )
        )
    return out


def parse_alliance_county_cities_html(html_text: str) -> list[CountyCitySummary]:
    """Phân tích HTML bảng Huyện thành từ `/Interfaces/Alliance_npc_cities.aspx`."""
    if not html_text:
        return []
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html_text, re.I | re.S)
    out: list[CountyCitySummary] = []
    for idx, row in enumerate(rows):
        m_mid = re.search(r"GoToMap\((\d+)\)", row)
        if not m_mid:
            continue
        mid = _safe_int(m_mid.group(1), 0)
        if mid <= 0:
            continue
        m_state = re.search(r'class=["\']?yellow11["\']?[^>]*>([^<]+)<', row, re.I)
        levels = re.findall(r"等级\s*(\d+)", row)
        gov_lv = _safe_int(levels[0], 0) if len(levels) >= 1 else 0
        wall_lv = _safe_int(levels[1], 0) if len(levels) >= 2 else 0
        m_idx = re.search(r"<td[^>]*>\s*(\d+)\s*</td>", row, re.I)
        row_idx = _safe_int(m_idx.group(1), idx) if m_idx else idx
        x, y = coords_from_mid(mid)
        out.append(
            CountyCitySummary(
                index=row_idx,
                state_name=(m_state.group(1).strip() if m_state else ""),
                mid=mid,
                x=x,
                y=y,
                gov_level=gov_lv,
                wall_level=wall_lv,
            )
        )
    return out


def parse_county_alarm(nid: int, resp: dict[str, Any], *, now_epoch: Optional[float] = None) -> CountyAlarmState:
    now = time.time() if now_epoch is None else float(now_epoch)
    marches: list[CountyMarch] = []
    for row in resp.get("list") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 8:
            continue
        rem = max(0, _safe_int(row[7], 0))
        marches.append(
            CountyMarch(
                move_type=_safe_int(row[0], 0),
                attacker_uid=_safe_int(row[1], 0),
                attacker_name=str(row[2] or ""),
                source_id=_safe_int(row[3], 0),
                source_name=str(row[4] or ""),
                source_x=_safe_int(row[5], 0),
                source_y=_safe_int(row[6], 0),
                remaining_seconds=rem,
                arrival_epoch=now + rem,
            )
        )
    return CountyAlarmState(
        nid=int(nid),
        battle_id=max(0, _safe_int(resp.get("battle_id"), 0)),
        next_bout_left=max(0, _safe_int(resp.get("next_bout_left"), 0)),
        marches=marches,
        fetched_at=now,
    )


def parse_stationed_out_troops(resp: dict[str, Any], *, origin_base_id: int = 0) -> list[StationedOutTroop]:
    out: list[StationedOutTroop] = []
    for row in resp.get("inothers") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 13:
            continue
        out.append(
            StationedOutTroop(
                state=_safe_int(row[0], 0),
                owner_uid=_safe_int(row[1], 0),
                owner_name=str(row[2] or ""),
                target_id=_safe_int(row[3], 0),
                target_name=str(row[4] or ""),
                target_x=_safe_int(row[5], 0),
                target_y=_safe_int(row[6], 0),
                general_id=_safe_int(row[7], 0),
                general_name=str(row[8] or ""),
                infantry=_safe_int(row[9], 0),
                cavalry=_safe_int(row[10], 0),
                bowman=_safe_int(row[11], 0),
                mangonel=_safe_int(row[12], 0),
                morale=_safe_int(row[13], 0) if len(row) > 13 else 0,
                food_cost=_safe_int(row[14], 0) if len(row) > 14 else 0,
                origin_base_id=int(origin_base_id),
            )
        )
    return out


def parse_reinforce_preview(resp: dict[str, Any]) -> ReinforcePreview:
    dest = resp.get("dest") or []
    dest_id = _safe_int(dest[0], 0) if len(dest) > 0 else 0
    dest_name = str(dest[1] or "") if len(dest) > 1 else ""
    dest_food = _safe_int(dest[2], 0) if len(dest) > 2 else 0
    dest_ally_id = _safe_int(dest[5], 0) if len(dest) > 5 else 0
    dest_ally_name = str(dest[6] or "") if len(dest) > 6 else ""
    dest_x = _safe_int(dest[7], 0) if len(dest) > 7 else 0
    dest_y = _safe_int(dest[8], 0) if len(dest) > 8 else 0
    money_fee = _safe_int(resp.get("money-fee", resp.get("money_fee", 0)), 0)
    generals: list[dict[str, Any]] = []
    for row in resp.get("generals") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            continue
        generals.append({
            "hero_id": _safe_int(row[0], 0),
            "name": str(row[1] or ""),
            "infantry": _safe_int(row[2], 0),
            "cavalry": _safe_int(row[3], 0),
            "bowman": _safe_int(row[4], 0),
            "mangonel": _safe_int(row[5], 0),
            "morale": _safe_int(row[6], 0),
        })
    return ReinforcePreview(
        dest_id=dest_id,
        dest_name=dest_name,
        dest_food=dest_food,
        dest_ally_id=dest_ally_id,
        dest_ally_name=dest_ally_name,
        dest_x=dest_x,
        dest_y=dest_y,
        duration_seconds=max(0, _safe_int(resp.get("duration"), 0)),
        money_fee=max(0, money_fee),
        generals=generals,
    )


# ---------------------------------------------------------------------------
# Fail-safe Read APIs
# ---------------------------------------------------------------------------


def fetch_shire_event(
    gateway: GatewayClient,
    *,
    cache: Optional[AllianceCityCache] = None,
    ally_id: int = 0,
    force: bool = False,
) -> Optional[ShireEventState]:
    sid = _gateway_server_id(gateway)
    if cache is not None and not force:
        cached = cache.get_shire(sid, ally_id)
        if cached is not None:
            return cached
    resp = call_read_api(
        gateway,
        "Common.ashx",
        144,
        {},
        validator=lambda r: "stage" in r and isinstance(r.get("shire"), list),
    )
    if resp is None:
        return None
    state = parse_shire_event(resp)
    if cache is not None:
        cache.set_shire(sid, ally_id or state.ally_id, state)
    return state


def fetch_occupied_shires(gateway: GatewayClient) -> Optional[dict[str, Any]]:
    resp = call_read_api(gateway, "Common.ashx", 145, {})
    if resp is None:
        return None
    return {
        "ally_id": _safe_int(resp.get("ally_id"), 0),
        "county_count": _safe_int(resp.get("npccity2"), 0),
        "shire_count": _safe_int(resp.get("npccity3"), 0),
    }


def fetch_shire_enrolled_troops(
    gateway: GatewayClient,
    npccity_id: int,
) -> Optional[list[ShireTroopEntry]]:
    """Đọc danh sách tướng của chính thành viên đã báo danh (`tag=1` duy nhất)."""
    resp = call_read_api(
        gateway,
        "Common.ashx",
        146,
        {"npccityID": int(npccity_id), "tag": 1},
        validator=lambda r: isinstance(r.get("troops"), list),
    )
    if resp is None:
        return None
    return parse_shire_enrolled_troops(resp)


def fetch_shire_eligible_generals(
    gateway: GatewayClient,
    base_id: int,
) -> Optional[list[ShireEligibleGeneral]]:
    resp = call_read_api(
        gateway,
        "Common.ashx",
        60,
        {"status": 0, "tid": int(base_id)},
        validator=lambda r: isinstance(r.get("generals"), list),
    )
    if resp is None:
        return None
    return parse_shire_eligible_generals(resp, base_id=int(base_id))


def fetch_alliance_county_cities(
    gateway: GatewayClient,
    *,
    cache: Optional[AllianceCityCache] = None,
    ally_id: int = 0,
    force: bool = False,
    max_attempts: int = 3,
) -> Optional[list[CountyCitySummary]]:
    sid = _gateway_server_id(gateway)
    if cache is not None and not force:
        cached = cache.get_county_list(sid, ally_id)
        if cached is not None:
            return cached
    get_html = getattr(gateway, "get_html", None)
    if callable(get_html):
        html = get_html("/Interfaces/Alliance_npc_cities.aspx")
        if html is None:
            return None
        items = parse_alliance_county_cities_html(html)
    else:
        url = f"{gateway.base_url}/Interfaces/Alliance_npc_cities.aspx"
        sleep_fn = getattr(gateway, "_sleep", time.sleep)
        items = None
        for attempt in range(max(1, int(max_attempts))):
            try:
                resp = gateway.session.get(url, timeout=getattr(gateway, "timeout", 30))
                status = getattr(resp, "status_code", 200)
                if status != 200:
                    logger.warning(f"Tải danh sách Huyện thành thất bại (HTTP {status}, lần {attempt + 1}/{max_attempts})")
                else:
                    resp.encoding = "utf-8"
                    items = parse_alliance_county_cities_html(resp.text)
                    break
            except Exception as exc:
                logger.warning(f"Lỗi tải /Interfaces/Alliance_npc_cities.aspx (lần {attempt + 1}/{max_attempts}): {exc}")
            if attempt + 1 < max_attempts:
                try:
                    sleep_fn(0.5 * (attempt + 1))
                except Exception:
                    pass
        if items is None:
            return None

    if cache is not None:
        for c in items:
            if c.nid <= 0:
                c.nid = cache.get_mid_nid(sid, c.mid)
        cache.set_county_list(sid, ally_id, items)
    return items


def resolve_county_mid_to_nid(
    gateway: GatewayClient,
    mid: int,
    *,
    cache: Optional[AllianceCityCache] = None,
) -> int:
    sid = _gateway_server_id(gateway)
    if cache is not None:
        cached = cache.get_mid_nid(sid, mid)
        if cached > 0:
            return cached
    mv = gateway.map_view(int(mid))
    if not isinstance(mv, dict):
        return 0
    for row in mv.get("npc") or []:
        if isinstance(row, (list, tuple)) and len(row) >= 3 and _safe_int(row[2], 0) == 2:
            nid = _safe_int(row[0], 0)
            if nid > 0:
                if cache is not None:
                    cache.set_mid_nid(sid, mid, nid)
                return nid
    return 0


def fetch_county_alarm(
    gateway: GatewayClient,
    nid: int,
    *,
    cache: Optional[AllianceCityCache] = None,
    force: bool = False,
) -> Optional[CountyAlarmState]:
    sid = _gateway_server_id(gateway)
    if cache is not None and not force:
        cached = cache.get_county_alarm(sid, nid)
        if cached is not None:
            return cached
    resp = call_read_api(
        gateway,
        "Common.ashx",
        18,
        {"nid": int(nid)},
        validator=lambda r: "battle_id" in r and isinstance(r.get("list"), list),
    )
    if resp is None:
        return None
    alarm = parse_county_alarm(nid, resp)
    if cache is not None:
        cache.set_county_alarm(sid, nid, alarm)
    return alarm


def fetch_county_buildings(gateway: GatewayClient, nid: int) -> Optional[list[dict[str, Any]]]:
    """Đọc công trình Huyện thành qua `City.ashx?id=5` (ổn định hơn `/api/building/list` trên S57)."""
    resp = call_read_api(
        gateway,
        "City.ashx",
        5,
        {"tid": int(nid)},
        validator=lambda r: isinstance(r.get("infos"), list),
    )
    if resp is None:
        return None
    out: list[dict[str, Any]] = []
    for row in resp.get("infos") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 4:
            continue
        out.append({
            "pos": _safe_int(row[0], 0),
            "gid": _safe_int(row[1], 0),
            "name": str(row[2] or ""),
            "level": _safe_int(row[3], 0),
        })
    return out


def fetch_county_defend_info(gateway: GatewayClient, nid: int) -> Optional[dict[str, Any]]:
    uid = gateway.get_user_id()
    resp = call_read_fn(
        lambda: gateway.rest_get("/api/defend/info", params={"userId": uid, "cityTentId": int(nid)}),
        gateway=gateway,
        log_label=f"GET /api/defend/info?cityTentId={nid}",
        validator=lambda r: isinstance(r.get("data"), dict) or "m_lwall_level" in r,
    )
    if resp is None:
        return None
    payload = resp["data"] if isinstance(resp.get("data"), dict) else resp
    return {
        "wall_level": _safe_int(payload.get("m_lwall_level"), 0),
        "current": _safe_int(payload.get("m_lcurrent"), 0),
        "max": _safe_int(payload.get("m_lmax"), 0),
        "trap": _safe_int(payload.get("m_ltrap"), 0),
        "arrow_tower": _safe_int(payload.get("m_larrow_tower"), 0),
        "roll_wood": _safe_int(payload.get("m_lroll_wood"), 0),
        "fall_stone": _safe_int(payload.get("m_lfall_stone"), 0),
        "anti_horse": _safe_int(payload.get("m_lanti_horse"), 0),
    }


def fetch_stationed_out_troops(
    gateway: GatewayClient,
    base_id: int,
) -> Optional[list[StationedOutTroop]]:
    resp = call_read_api(
        gateway,
        "Common.ashx",
        42,
        {"tid": int(base_id)},
        validator=lambda r: isinstance(r.get("inothers"), list),
    )
    if resp is None:
        return None
    return parse_stationed_out_troops(resp, origin_base_id=int(base_id))


def preview_reinforce(
    gateway: GatewayClient,
    origin_base_id: int,
    dest_x: int,
    dest_y: int,
    general_ids: list[int],
    *,
    max_attempts: int = 3,
) -> tuple[Optional[ReinforcePreview], int, str]:
    """Xem trước hành quân chi viện (read-only `Common.ashx?id=49`, `lType=2`).

    Lưu ý tham số gốc của máy chủ dùng `lPlusDextY` (Build/barracks.js:1071).
    """
    batch = [int(g) for g in general_ids if int(g) > 0][:3]
    if not batch:
        return None, 1, "Chưa chọn võ tướng chi viện."
    slots = [batch[0] if len(batch) > 0 else 0, batch[1] if len(batch) > 1 else 0, batch[2] if len(batch) > 2 else 0]
    payload = {
        "strDestName": "",
        "lDestX": int(dest_x),
        "lDestY": int(dest_y),
        "lType": 2,
        "lGeneralID1": slots[0],
        "lGeneralID2": slots[1],
        "lGeneralID3": slots[2],
        "lBout": -1,
        "lTarget1GID": 0,
        "lTarget2GID": 0,
        "lTarget3GID": 0,
        "lPlusFuncID": 0,
        "lPlusDestX": -1000,
        "lPlusDextY": -1000,
        "tid": int(origin_base_id),
    }
    sleep_fn = getattr(gateway, "_sleep", time.sleep)
    resp: Any = None
    for attempt in range(max(1, int(max_attempts))):
        resp = gateway.call("Common.ashx", 49, payload)
        _raise_if_captcha(resp)
        if isinstance(resp, dict):
            break
        if attempt + 1 < max_attempts:
            try:
                sleep_fn(0.4 * (attempt + 1))
            except Exception:
                pass
    if not isinstance(resp, dict):
        return None, -1, "Lỗi mạng khi xem trước hành quân chi viện."
    ret = _safe_int(resp.get("ret"), -1)
    if ret != 0:
        return None, ret, format_alliance_error(ret, str(resp.get("errMsg") or ""))
    return parse_reinforce_preview(resp), 0, ""


# ---------------------------------------------------------------------------
# Non-idempotent Member Write APIs
# ---------------------------------------------------------------------------


def _handle_write_resp(resp: Any, net_err: str) -> tuple[bool, int, str]:
    _raise_if_captcha(resp)
    if not isinstance(resp, dict):
        return False, -1, net_err
    ret = _safe_int(resp.get("ret"), -1)
    if ret != 0:
        return False, ret, format_alliance_error(ret, str(resp.get("errMsg") or ""))
    return True, 0, ""


def enroll_shire_general(
    gateway: GatewayClient,
    npccity_id: int,
    hero_id: int,
) -> tuple[bool, int, str]:
    """Báo danh Võ tướng tham gia Quận thành (`OPT.ashx?id=182`, non-idempotent)."""
    resp = gateway.call(
        "OPT.ashx",
        182,
        {"NpcCityID": int(npccity_id), "HeroID": int(hero_id)},
        retry_on_error=False,
    )
    return _handle_write_resp(resp, "Lỗi mạng khi báo danh Quận thành.")


def dispatch_reinforce(
    gateway: GatewayClient,
    origin_base_id: int,
    dest_mid: int,
    general_ids: list[int],
    *,
    batch_delay: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, int, str]:
    """Gửi quân Chi viện (`OPT.ashx?id=53`, `lType=2`, non-idempotent, tối đa 3 tướng/đợt)."""
    clean_ids = [int(g) for g in general_ids if int(g) > 0]
    if not clean_ids:
        return False, 1, "Chưa chọn võ tướng chi viện."

    batches = [clean_ids[i:i + 3] for i in range(0, len(clean_ids), 3)]
    for idx, batch in enumerate(batches):
        if idx > 0 and batch_delay > 0:
            sleep_fn(batch_delay)
        slots = [batch[0] if len(batch) > 0 else 0, batch[1] if len(batch) > 1 else 0, batch[2] if len(batch) > 2 else 0]
        resp = gateway.call(
            "OPT.ashx",
            53,
            {
                "lDestID": str(int(dest_mid)),
                "lType": "2",
                "lGeneralID1": str(slots[0]),
                "lGeneralID2": str(slots[1]),
                "lGeneralID3": str(slots[2]),
                "lBout": "-1",
                "lTarget1GID": "0",
                "lTarget2GID": "0",
                "lTarget3GID": "0",
                "lPlusFuncID": "0",
                "lPlusDestID": "0",
                "tid": str(int(origin_base_id)),
            },
            retry_on_error=False,
        )
        ok, ret, err = _handle_write_resp(resp, f"Lỗi mạng khi gửi đợt chi viện {idx + 1}/{len(batches)}.")
        if not ok:
            return False, ret, err
    return True, 0, ""


def cancel_march(
    gateway: GatewayClient,
    origin_base_id: int,
    move_id: int,
) -> tuple[bool, int, str]:
    """Hủy hành quân chi viện đang đi (`OPT.ashx?id=14`, non-idempotent)."""
    resp = gateway.call(
        "OPT.ashx",
        14,
        {"tid": int(origin_base_id), "lMoveID": int(move_id)},
        retry_on_error=False,
    )
    return _handle_write_resp(resp, "Lỗi mạng khi hủy hành quân.")


def recall_general(
    gateway: GatewayClient,
    general_id: int,
    origin_base_id: int,
) -> tuple[bool, int, str]:
    """Triệu hồi võ tướng đang đồn trú về thành mẹ (`OPT.ashx?id=40`, non-idempotent)."""
    resp = gateway.call(
        "OPT.ashx",
        40,
        {"lGeneralID": int(general_id), "lOwnerCityTentID": int(origin_base_id)},
        retry_on_error=False,
    )
    return _handle_write_resp(resp, "Lỗi mạng khi triệu hồi tướng.")


def set_battle_defend_act(
    gateway: GatewayClient,
    battle_id: int,
    general_id: int,
    act: int,
) -> tuple[bool, int, str]:
    """Bật/tắt tham chiến khi đang đồn trú trong trận phòng thủ (`OPT.ashx?id=101`)."""
    resp = gateway.call(
        "OPT.ashx",
        101,
        {"BattleID": int(battle_id), "General": int(general_id), "Act": 1 if int(act) else 0},
        retry_on_error=False,
    )
    return _handle_write_resp(resp, "Lỗi mạng khi đổi trạng thái tham chiến.")
