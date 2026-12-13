"""Danh sách thành, doanh trại, tướng và biên chế quân đội.

Nguồn:
- Common.ashx?id=29: Danh sách Thành chính.
- City.ashx?id=7: Danh sách chi tiết Thành và Doanh trại kèm tọa độ và cấp độ.
- Common.ashx?id=32 type=1 (Văn quan) / type=2 (Võ tướng): Tướng trong Thành và Doanh trại (id âm).
- Common.ashx?id=76: Chi tiết biên chế quân đội (bộ binh, kỵ binh, cung binh).
"""

from dataclasses import dataclass, field
from typing import Iterable, Optional

from .gateway import GatewayClient, call_read_api


@dataclass(frozen=True)
class City:
    id: int
    name: str
    type: str = "Thành"  # "Thành" hoặc "Doanh trại"
    pos_x: int = 0
    pos_y: int = 0
    level: int = 0

    @property
    def is_camp(self) -> bool:
        return self.type == "Doanh trại" or self.id < 0

    @property
    def display_name(self) -> str:
        prefix = "[Trại]" if self.is_camp else "[Thành]"
        coords = f" | {self.pos_x},{self.pos_y}" if (self.pos_x or self.pos_y) else ""
        return f"{prefix} {self.name} (ID: {self.id}{coords})"


GENERAL_STATUS_NAMES = {
    0: "Rảnh rỗi",
    1: "Trọng thương",
    2: "Dưỡng thương",
    16: "Xuất chinh",
    17: "Tăng viện",
    18: "Tỉ võ",
    19: "Tầm phỏng",
    20: "Trinh sát",
    21: "Phái khiển",
    22: "Xây thành",
    23: "Xây doanh trại",
    24: "Nhiệm vụ / Thảo phạt",
    25: "Đang bận",
    26: "Phòng thủ",
    27: "Luyện binh",
    28: "Lôi đài liên minh",
    29: "Trú đóng",
    30: "Đang đấu giá",
    32: "Đang quay về",
    33: "Tầm bảo",
}


@dataclass(frozen=True)
class General:
    id: int
    name: str
    role: str  # "van" (Văn quan) hoặc "vo" (Võ tướng)
    level: int
    morale: int
    stamina: int
    stamina_max: int
    status: int = 0  # 0: rảnh rỗi, != 0: bận
    upgrading_time: int = 0  # thời gian nâng sĩ khí còn lại (giây)
    loyalty: int = 100  # Lòng trung thành (0-100)
    special_status: int = 0  # 0: bình thường, 1: Thái thú, 2: Quân sư, 3: Mưu sĩ
    tactician_id: int = 0  # ID Mưu sĩ đang theo (chỉ áp dụng cho Võ tướng)
    tactician_name: str = ""  # Tên Mưu sĩ đang theo
    stat1: int = 0
    stat2: int = 0
    stat3: int = 0
    skill_point: int = 0  # Điểm Tiềm Năng còn lại chưa phân bổ
    morale_reliable: bool = True

    @property
    def is_idle(self) -> bool:
        return self.status == 0 and self.upgrading_time <= 0

    @property
    def is_mayor(self) -> bool:
        """Văn quan đang giữ chức Thái thú."""
        return self.special_status == 1

    @property
    def is_advisor(self) -> bool:
        """Văn quan đang giữ chức Quân sư cấp Thành."""
        return self.special_status == 2

    @property
    def is_tactician(self) -> bool:
        """Văn quan đang được biên chế làm Mưu sĩ cho Võ tướng."""
        return self.special_status == 3

    @property
    def is_available_tactician(self) -> bool:
        """Văn quan nhàn rỗi có thể gán làm Mưu sĩ (không bận, không giữ chức Thái thú/Quân sư/Mưu sĩ)."""
        return self.role == "van" and self.status == 0 and self.special_status == 0

    @property
    def status_text(self) -> str:
        if self.status != 0:
            return GENERAL_STATUS_NAMES.get(self.status, f"Bận ({self.status})")
        if self.upgrading_time > 0:
            return f"Nâng SK ({self.upgrading_time}s)"
        if self.special_status == 1:
            return "Thái thú"
        if self.special_status == 2:
            return "Quân sư"
        if self.special_status == 3:
            return "Mưu sĩ"
        return "Rảnh rỗi"

    @property
    def role_text(self) -> str:
        return "Văn quan" if self.role == "van" else "Võ tướng"


@dataclass(frozen=True)
class Army:
    infantry: int
    cavalry: int
    archers: int

    @property
    def total(self) -> int:
        return self.infantry + self.cavalry + self.archers


@dataclass
class Roster:
    cities: list[City] = field(default_factory=list)
    camps: list[City] = field(default_factory=list)
    _generals: dict[int, list[General]] = field(default_factory=dict)
    _armies: dict[int, Army] = field(default_factory=dict)
    _stale_armies: dict[int, Army] = field(default_factory=dict)
    _upgrading_time: dict[int, int] = field(default_factory=dict)
    _army_fetch_failed_bases: set[int] = field(default_factory=set)
    _generals_fetch_failed: bool = False
    _cities_fetch_failed: bool = False
    _camps_fetch_failed: bool = False

    def has_reliable_armies(self, base_id: int) -> bool:
        """Trả về True nếu dữ liệu quân số (Common.ashx?id=76) và tướng của căn cứ đã đọc thành công."""
        return (not self._generals_fetch_failed) and (int(base_id) not in self._army_fetch_failed_bases)

    def has_reliable_bases(self) -> bool:
        """Trả về True nếu danh sách Thành, Doanh trại và Tướng đều đọc thành công."""
        return (
            not self._cities_fetch_failed
            and not self._camps_fetch_failed
            and not self._generals_fetch_failed
        )

    @property
    def bases(self) -> list[City]:
        """Tất cả căn cứ gồm cả Thành và Doanh trại."""
        return self.cities + self.camps

    def base_by_id(self, base_id: int) -> Optional[City]:
        for b in self.bases:
            if b.id == base_id:
                return b
        return None

    def generals_of(self, base_id: int) -> list[General]:
        return list(self._generals.get(base_id, []))

    def active_tactician_ids(self) -> set[int]:
        """Tập hợp ID các Văn quan đang được biên chế làm Mưu sĩ cho Võ tướng."""
        return {
            gen.tactician_id
            for base in self.bases
            for gen in self.generals_of(base.id)
            if gen.role == "vo" and gen.tactician_id > 0
        }

    def army_of(self, general_id: int) -> Optional[Army]:
        return self._armies.get(general_id)

    def display_army_of(self, general_id: int, base_id: Optional[int] = None) -> tuple[Optional[Army], bool]:
        """Trả về (Army|None, is_reliable) phục vụ hiển thị UI/Web mà không ghi nhận lỗi là 0."""
        if general_id in self._armies:
            return self._armies[general_id], True
        if general_id in self._stale_armies:
            return self._stale_armies[general_id], False
        if base_id is not None and not self.has_reliable_armies(base_id):
            return None, False
        return None, True

    def upgrading_time_of(self, general_id: int) -> int:
        return self._upgrading_time.get(general_id, 0)

    def update_camp_position(self, camp_id: int, pos_x: int, pos_y: int) -> None:
        """Cập nhật tọa độ mới cho Doanh trại sau mỗi bước di chuyển thành công."""
        for i, c in enumerate(self.camps):
            if c.id == camp_id:
                self.camps[i] = City(
                    id=c.id, name=c.name, type=c.type, pos_x=pos_x, pos_y=pos_y, level=c.level
                )
                return
        for i, c in enumerate(self.cities):
            if c.id == camp_id:
                self.cities[i] = City(
                    id=c.id, name=c.name, type=c.type, pos_x=pos_x, pos_y=pos_y, level=c.level
                )
                return


_ROLES = {1: "van", 2: "vo"}


def _resolve_missing_tacticians(
    gateway: GatewayClient,
    raw_generals_by_cid: dict[int, list[tuple[int, list]]],
    target_ids: Optional[set[int]],
    tactician_map: dict[int, tuple[int, str]],
) -> None:
    """Bổ sung ánh xạ Mưu sĩ cho Võ tướng chưa có quân (vắng mặt ở Common.ashx?id=76) qua Common.ashx?id=14."""
    call_fn = getattr(gateway, "call", None)
    if not callable(call_fn):
        return

    resolved_tac_ids = {tid for tid, _ in tactician_map.values() if tid > 0}
    for cid, glist in raw_generals_by_cid.items():
        if target_ids is not None and cid not in target_ids:
            continue
        for type_, g in glist:
            if type_ != 1:
                continue
            spec = int(g[4]) if len(g) > 4 else 0
            if spec != 3:
                continue
            van_id = int(g[0])
            if van_id in resolved_tac_ids:
                continue
            van_name = str(g[1])
            resp = call_fn("Common.ashx", 14, {"lGeneralID": str(van_id), "lCityID": str(cid)})
            if not isinstance(resp, dict) or resp.get("ret") != 0:
                continue
            raw_vo = resp.get("partner_id")
            try:
                vo_id = int(raw_vo) if raw_vo not in (None, "", 0, "0") else 0
            except (TypeError, ValueError):
                vo_id = 0
            if vo_id > 0 and tactician_map.get(vo_id, (0, ""))[0] <= 0:
                tactician_map[vo_id] = (van_id, van_name)
                resolved_tac_ids.add(van_id)


def fetch_roster(
    gateway: GatewayClient,
    only_base_ids: Optional[Iterable[int]] = None,
    include_civil: bool = True,
    include_cities: bool = True,
) -> Roster:
    roster = Roster()
    cities_map = {}
    camps_map = {}

    if include_cities:
        # 1. Lấy danh sách Thành chính từ Common.ashx?id=29
        resp = call_read_api(
            gateway,
            "Common.ashx",
            29,
            {},
            validator=lambda r: isinstance(r.get("city"), list),
        )
        if resp is None:
            roster._cities_fetch_failed = True
        else:
            for c in resp.get("city", []):
                cid = int(c[0])
                cities_map[cid] = City(id=cid, name=str(c[1]), type="Thành")
            roster.cities = list(cities_map.values())

        # 2. Bổ sung Doanh trại và tọa độ từ City.ashx?id=7 nếu có
        resp_c7 = call_read_api(
            gateway,
            "City.ashx",
            7,
            {"_": ""},
            validator=lambda r: isinstance(r.get("infos") if "infos" in r else r.get("citys"), list),
        )
        if resp_c7 is None:
            roster._camps_fetch_failed = True
        else:
            infos = resp_c7.get("infos") or resp_c7.get("citys", [])
            if isinstance(infos, list):
                for item in infos:
                    if isinstance(item, list) and len(item) > 7:
                        cid = int(item[1])
                        cname = str(item[2])
                        cx = int(item[4])
                        cy = int(item[5])
                        clevel = int(item[7])
                        ctype_val = int(item[8]) if len(item) > 8 else 1
                        is_camp = ctype_val not in (1, 2, 3, 4)
                        if is_camp:
                            camps_map[cid] = City(
                                id=cid, name=cname, type="Doanh trại", pos_x=cx, pos_y=cy, level=clevel
                            )
                        elif cid in cities_map:
                            cities_map[cid] = City(
                                id=cid, name=cname, type="Thành", pos_x=cx, pos_y=cy, level=clevel
                            )
                roster.cities = list(cities_map.values())

    # 3. Quét danh sách Văn quan (type=1, tùy chọn) và Võ tướng (type=2) từ Common.ashx?id=32
    raw_generals_by_cid: dict[int, list[tuple[int, list]]] = {}
    martial_cids: set[int] = set()
    city_ids = set(cities_map.keys())
    types_to_fetch = (1, 2) if include_civil else (2,)

    for type_ in types_to_fetch:
        resp = call_read_api(
            gateway,
            "Common.ashx",
            32,
            {"type": str(type_)},
            validator=lambda r: isinstance(r.get("list"), list),
        )
        if resp is None:
            roster._generals_fetch_failed = True
            continue
        for entry in resp.get("list", []):
            cid = int(entry[0])
            cname = str(entry[1])
            cx = int(entry[2]) if len(entry) > 2 else 0
            cy = int(entry[3]) if len(entry) > 3 else 0

            # Nếu là Doanh trại (cid âm hoặc chưa có trong danh sách thành)
            if cid < 0:
                if cid not in camps_map:
                    camps_map[cid] = City(
                        id=cid, name=cname, type="Doanh trại", pos_x=cx, pos_y=cy
                    )
            elif cid not in city_ids:
                if cid not in cities_map:
                    cities_map[cid] = City(
                        id=cid, name=cname, type="Thành", pos_x=cx, pos_y=cy
                    )
                city_ids.add(cid)

            g_entries = entry[4] if len(entry) > 4 else []
            if g_entries and type_ == 2:
                martial_cids.add(cid)
            for g in g_entries:
                raw_generals_by_cid.setdefault(cid, []).append((type_, g))

    # 4. Lấy thông tin chi tiết biên chế, sĩ khí đội quân và thời gian nâng sĩ khí (API 76)
    # Bao gồm cả Thành và Doanh trại (đặc biệt là các căn cứ có võ tướng)
    morale_map = {}
    upgrading_map = {}
    tactician_map: dict[int, tuple[int, str]] = {}
    all_bases = list(cities_map.values()) + list(camps_map.values())
    target_ids: Optional[set[int]] = None
    if only_base_ids is not None:
        target_ids = {int(x) for x in only_base_ids}
        bases_to_query = [b for b in all_bases if b.id in target_ids]
    else:
        bases_to_query = [b for b in all_bases if not martial_cids or b.id in martial_cids or b.is_camp]

    for base in bases_to_query:
        resp = call_read_api(
            gateway,
            "Common.ashx",
            76,
            {"cid": str(base.id)},
            validator=lambda r: isinstance(r.get("list"), list),
        )
        if resp is None:
            roster._army_fetch_failed_bases.add(int(base.id))
            continue
        for entry in resp.get("list", []):
            if len(entry) > 2 and isinstance(entry[2], list):
                for g in entry[2]:
                    gid = int(g[0])
                    roster._armies[gid] = Army(int(g[5]), int(g[6]), int(g[7]))
                    tid = int(g[2]) if len(g) > 2 and g[2] not in (None, "", 0, "0") else 0
                    tname = str(g[3]) if len(g) > 3 and g[3] else ""
                    tactician_map[gid] = (tid, tname)
                    if len(g) > 9:
                        morale_map[gid] = int(g[9])
                    if len(g) > 10:
                        up_t = int(g[10])
                        upgrading_map[gid] = up_t
                        roster._upgrading_time[gid] = up_t

    # Võ tướng 0 quân không xuất hiện trong Common.ashx?id=76: tra cứu thêm qua Văn quan special_status 3 (Mưu sĩ)
    if include_civil:
        _resolve_missing_tacticians(gateway, raw_generals_by_cid, target_ids, tactician_map)

    # 5. Khởi tạo đối tượng General hoàn chỉnh
    for cid, glist in raw_generals_by_cid.items():
        base_army_ok = (not roster._generals_fetch_failed) and (int(cid) not in roster._army_fetch_failed_bases)
        for type_, g in glist:
            gid = int(g[0])
            loyalty_val = int(g[7]) if len(g) > 7 else 100
            morale_val = morale_map.get(gid, loyalty_val)
            morale_reliable = (type_ != 2) or (gid in morale_map) or base_army_ok
            # Nếu là võ tướng mà chưa có trong API 76 (và API 76 đọc thành công), khởi tạo Army(0, 0, 0)
            if type_ == 2 and gid not in roster._armies and base_army_ok:
                roster._armies[gid] = Army(0, 0, 0)
            tac_id, tac_name = tactician_map.get(gid, (0, ""))

            roster._generals.setdefault(cid, []).append(
                General(
                    id=gid,
                    name=str(g[1]),
                    role=_ROLES.get(type_, "vo"),
                    level=int(g[6]),
                    morale=morale_val,
                    stamina=int(g[8]),
                    stamina_max=int(g[9]),
                    status=int(g[5]) if len(g) > 5 else 0,
                    upgrading_time=upgrading_map.get(gid, 0),
                    loyalty=loyalty_val,
                    special_status=int(g[4]) if len(g) > 4 else 0,
                    tactician_id=tac_id,
                    tactician_name=tac_name,
                    stat1=int(g[10]) if len(g) > 10 else 0,
                    stat2=int(g[11]) if len(g) > 11 else 0,
                    stat3=int(g[12]) if len(g) > 12 else 0,
                    skill_point=int(g[14]) if len(g) > 14 else 0,
                    morale_reliable=morale_reliable,
                )
            )

    roster.cities = list(cities_map.values())
    roster.camps = list(camps_map.values())
    return roster


def preserve_stale_armies(old_roster: Optional[Roster], new_roster: Roster) -> None:
    """Bảo lưu quân số hợp lệ trước đó cho các căn cứ lỗi Common.ashx?id=76 (chỉ dùng hiển thị UI/Web)."""
    if old_roster is None:
        return
    failed_bases = getattr(new_roster, "_army_fetch_failed_bases", None)
    if not failed_bases:
        return
    old_armies = getattr(old_roster, "_armies", {})
    old_stale = getattr(old_roster, "_stale_armies", {})
    for failed_bid in failed_bases:
        for g in new_roster.generals_of(failed_bid):
            prev_army = old_armies.get(g.id) or old_stale.get(g.id)
            if prev_army is not None:
                new_roster._stale_armies[g.id] = prev_army
