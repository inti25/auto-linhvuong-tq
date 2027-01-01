"""Nhiệm vụ Logistics Hậu Cần & Chuyển Quân Giới Liên Thành.

Hỗ trợ 2 chế độ Chuyển Quân Giới (chọn bằng radio trên giao diện):
1. Chuyển bằng Chợ (`market`):
   - Kiểm tra kho quân giới tại Thành xuất phát: `Common.ashx?id=16` (`tid: from_city_id`)
     -> `list`: `[[weapon_id, name, category_mask, count], ...]`.
   - Vận chuyển qua Chợ: `OPT.ashx?id=52` (`dest`, `tid`, `gid`, `gamount`, `times=1`, ...).
     Chỉ hỗ trợ giữa các Thành (`city_id > 0`), giới hạn theo số thương đội rảnh.
2. Chuyển bằng Quân đội (`army` — theo cơ chế `ZFunction.exe` `execute_chuyen_ngua_loop`):
   - Dùng Võ tướng mang quân điều phái qua lại giữa Thành chứa QG (`from_city_id`) và
     Thành nhận QG (`to_city_id`), tận dụng ô 2 & ô 3 của `OPT.ashx?id=56` để rút quân giới
     từ kho nguồn và nhả vào kho đích qua `OPT.ashx?id=50` + `Common.ashx?id=40`.

Ngoài ra còn quản lý:
- An Dân toàn bộ các thành: `City.ashx?id=6` -> `OPT.ashx?id=4` (`lType=1`).
- Nhận thưởng chuyên cần hằng ngày: `OPT.ashx?id=63`.
"""

from dataclasses import dataclass, replace
import math
import threading
from typing import Any, Callable, Iterable, Optional

from ..armament import (
    SCOPE_BOWMAN,
    SCOPE_CAVALRY,
    SCOPE_INFANTRY,
    ArmamentSnapshot,
    fetch_general_armament_state,
    find_general_base,
    set_general_armament,
)
from ..gateway import GatewayClient, call_read_api, call_read_fn
from ..market import (
    CityMarketCache,
    _check_market_captcha_ret,
    fetch_city_resources_s58,
    fetch_market_trader_info,
    market_city_context,
)
from ..roster import Roster
from .base import RET_CAPTCHA_REQUIRED, RET_OK, CaptchaRequired
from .crafting import WEAPONS_DATA

# Các quân giới mở rộng (Server 58+, Hồng vũ cung 252 và 10 loại cường hóa từ Quân Giới Khố).
EXTRA_WEAPONS_DATA: dict[int, tuple[str, str]] = {
    153: ("Cường hóa Đông dương đao", "Binh khí"),
    154: ("Cường hóa Thú vương thương", "Binh khí"),
    155: ("Cường hóa Đồ mã qua", "Binh khí"),
    252: ("Hồng vũ cung", "Cung nỗ"),
    253: ("Cường hóa Ngưu giác cung", "Cung nỗ"),
    254: ("Cường hóa Xạ ảnh cung", "Cung nỗ"),
    255: ("Cường hóa Hồng vũ cung", "Cung nỗ"),
    256: ("Long phi hỏa nộ", "Cung nỗ"),
    257: ("Cường hóa Long phi hỏa nộ", "Cung nỗ"),
    258: ("Thiên mệnh thần cung", "Cung nỗ"),
    351: ("Long phi chiến giáp", "Khôi giáp"),
    352: ("Cường hóa Long phi chiến giáp", "Khôi giáp"),
    353: ("Thiên mệnh thần giáp", "Khôi giáp"),
    451: ("Cường hóa Hung Nô phiêu kị", "Chiến mã"),
    452: ("Long phi thiết kỵ", "Chiến mã"),
    453: ("Cường hóa Long phi thiết kỵ", "Chiến mã"),
    454: ("Thiên mệnh bảo câu", "Chiến mã"),
}

TRANSFER_WEAPONS_DATA: dict[int, tuple[str, str]] = {**WEAPONS_DATA, **EXTRA_WEAPONS_DATA}

RESOURCE_TRANSFER_KEYS: tuple[str, ...] = ("wood", "iron", "stone", "food", "money")
RESOURCE_TRANSFER_MIN_ROOM = 1000
RESOURCE_TRANSFER_VI_NAMES: dict[str, str] = {
    "wood": "Gỗ",
    "iron": "Sắt",
    "stone": "Đá",
    "food": "Thực",
    "money": "Vàng",
}
_MINERAL_KEYS: tuple[str, ...] = ("wood", "iron", "stone", "food")

TRANSFER_ERROR_MESSAGES: dict[int, str] = {
    4: "Thành gửi và Thành nhận không hợp lệ hoặc trùng nhau",
    32: "Kho Thành xuất phát không đủ tài nguyên",
    40: "Tướng đang bận hoặc đang hành quân",
    42: "Kho Thành xuất phát không đủ quân giới",
    52: "Số lượng thương đội khả dụng không đủ (hoặc Thành chưa xây Chợ)",
    57: "Thành đích đã đầy Võ tướng hoặc chưa xây Điểm tướng đài",
    71: "Tướng đã có lính, bắt buộc có quân giới chính ở ô 1",
    110: "Máy chủ yêu cầu mã xác thực Captcha",
    232: "Thành xuất phát chưa xây Chợ/Tập Thị",
}

_BRANCH_SLOT1_CATEGORY: dict[str, int] = {
    SCOPE_INFANTRY: 4,  # Khôi giáp
    SCOPE_CAVALRY: 8,   # Chiến mã
    SCOPE_BOWMAN: 2,    # Cung nỗ
}

_CATEGORY_TO_PREFERRED_BRANCH: dict[int, str] = {
    4: SCOPE_INFANTRY,
    8: SCOPE_CAVALRY,
    2: SCOPE_BOWMAN,
}


def get_transfer_weapon_name(weapon_id: int) -> str:
    """Lấy tên hiển thị của Quân giới theo mã ID (hỗ trợ cả Server 58)."""
    info = TRANSFER_WEAPONS_DATA.get(int(weapon_id))
    return info[0] if info else f"Quân giới #{weapon_id}"


def get_weapon_category_mask(weapon_id: int) -> int:
    """Suy ra bitmask chủng loại quân giới: 1=Binh khí, 2=Cung, 4=Giáp, 8=Ngựa, 16=Xe."""
    wid = int(weapon_id)
    if 100 <= wid < 200:
        return 1
    if 200 <= wid < 300:
        return 2
    if 300 <= wid < 400:
        return 4
    if 400 <= wid < 500:
        return 8
    if 500 <= wid < 600:
        return 16
    return 0


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _check_captcha_ret(ret: int) -> None:
    if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
        raise CaptchaRequired()


@dataclass
class ArmyTransferOrder:
    from_city_id: int
    to_city_id: int
    army_id: int  # Mã Quân giới (vd: 108, 206, 351, 406, 452, ...)
    amount: int


@dataclass
class ResourceTransferOrder:
    """Lệnh Chuyển Tài Nguyên bằng Thương Đội Chợ (`OPT.ashx?id=52`)."""

    from_city_id: int
    dest_type: str = "base"  # "base" | "coord"
    to_base_id: Optional[int] = None
    dest_x: Optional[int] = None
    dest_y: Optional[int] = None
    dest_label: str = ""
    wood: int = 0
    iron: int = 0
    stone: int = 0
    food: int = 0
    money: int = 0

    def __post_init__(self) -> None:
        self.from_city_id = _to_int(self.from_city_id, 0)
        raw_dt = str(self.dest_type or "base").strip().lower()
        self.dest_type = "coord" if raw_dt == "coord" else "base"
        self.to_base_id = _to_int(self.to_base_id, 0) if self.to_base_id not in (None, "", "-") else None
        if self.to_base_id == 0:
            self.to_base_id = None
        self.dest_x = _to_int(self.dest_x, 0) if self.dest_x not in (None, "", "-") else None
        self.dest_y = _to_int(self.dest_y, 0) if self.dest_y not in (None, "", "-") else None
        self.dest_label = str(self.dest_label or "").strip()
        self.wood = max(0, _to_int(self.wood, 0))
        self.iron = max(0, _to_int(self.iron, 0))
        self.stone = max(0, _to_int(self.stone, 0))
        self.food = max(0, _to_int(self.food, 0))
        self.money = max(0, _to_int(self.money, 0))
        if self.to_base_id is not None and self.to_base_id < 0:
            self.money = 0

    def amounts_dict(self) -> dict[str, int]:
        return {
            "wood": self.wood,
            "iron": self.iron,
            "stone": self.stone,
            "food": self.food,
            "money": self.money,
        }

    def total_amount(self) -> int:
        return self.wood + self.iron + self.stone + self.food + self.money

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_city_id": self.from_city_id,
            "dest_type": self.dest_type,
            "to_base_id": self.to_base_id,
            "dest_x": self.dest_x,
            "dest_y": self.dest_y,
            "dest_label": self.dest_label,
            "wood": self.wood,
            "iron": self.iron,
            "stone": self.stone,
            "food": self.food,
            "money": self.money,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResourceTransferOrder":
        return cls(
            from_city_id=_to_int(data.get("from_city_id"), 0),
            dest_type=str(data.get("dest_type", "base") or "base"),
            to_base_id=data.get("to_base_id"),
            dest_x=data.get("dest_x"),
            dest_y=data.get("dest_y"),
            dest_label=str(data.get("dest_label", "") or ""),
            wood=_to_int(data.get("wood"), 0),
            iron=_to_int(data.get("iron"), 0),
            stone=_to_int(data.get("stone"), 0),
            food=_to_int(data.get("food"), 0),
            money=_to_int(data.get("money"), 0),
        )


@dataclass
class ResolvedMarketDest:
    """Kết quả phân giải đích vận chuyển Chợ từ `OPT.ashx?id=59`."""

    dest_id: int
    dest_name: str
    owner_name: str
    travel_seconds: int
    is_camp: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "dest_id": self.dest_id,
            "dest_name": self.dest_name,
            "owner_name": self.owner_name,
            "travel_seconds": self.travel_seconds,
            "is_camp": self.is_camp,
        }


@dataclass
class ResourceTransferResult:
    ok: bool
    status: str  # "sent" | "skipped_busy" | "skipped_insufficient" | "skipped_capped" | "skipped_invalid" | "error"
    sent_amounts: dict[str, int]
    ret: int = 0
    message: str = ""


def format_transfer_amounts(amounts: dict[str, int]) -> str:
    parts = [
        f"{RESOURCE_TRANSFER_VI_NAMES[k]}: {int(amounts.get(k, 0)):,}"
        for k in RESOURCE_TRANSFER_KEYS
        if int(amounts.get(k, 0)) > 0
    ]
    return " | ".join(parts) if parts else "0"


def scale_amounts_to_capacity(amounts: dict[str, int], max_total: int) -> dict[str, int]:
    """Cắt tỷ lệ 5 loại tài nguyên sao cho tổng <= `max_total`, bảo toàn chính xác tổng."""
    clean = {k: max(0, _to_int(amounts.get(k, 0))) for k in RESOURCE_TRANSFER_KEYS}
    total = sum(clean.values())
    cap = max(0, _to_int(max_total, 0))
    if total == 0 or cap == 0:
        return {k: 0 for k in RESOURCE_TRANSFER_KEYS}
    if total <= cap:
        return clean

    scaled: dict[str, int] = {}
    remainders: list[tuple[int, int, str]] = []
    for idx, k in enumerate(RESOURCE_TRANSFER_KEYS):
        val = clean[k]
        num = val * cap
        base = num // total
        rem = num % total
        scaled[k] = base
        if base < val:
            remainders.append((rem, -idx, k))

    leftover = cap - sum(scaled.values())
    remainders.sort(reverse=True)
    for _, _, k in remainders:
        if leftover <= 0:
            break
        if scaled[k] < clean[k]:
            scaled[k] += 1
            leftover -= 1
    return scaled


def compute_effective_transfer_amounts(
    order: ResourceTransferOrder,
    source_res: dict[str, Any],
    *,
    dest_res: Optional[dict[str, Any]] = None,
    dest_is_camp: bool = False,
    enforce_caps: bool = False,
    keep_source_pct: int = 0,
    max_dest_pct: int = 95,
    min_room: int = RESOURCE_TRANSFER_MIN_ROOM,
) -> tuple[dict[str, int], str]:
    """Tính lượng tài nguyên thực sự được phép gửi cho từng loại độc lập.

    Trả `(amounts_dict, reason)` với `reason` trong:
    `"ok"`, `"camp_gold_blocked"`, `"capped_dest"`, `"insufficient_source"`.
    """
    effective = {k: 0 for k in RESOURCE_TRANSFER_KEYS}
    saw_camp_gold_block = False
    saw_capped = False
    saw_insufficient = False

    src_max = max(0, _to_int(source_res.get("max_storage"), 0))
    src_gold = source_res.get("money")
    src_floor_pct = max(0, min(99, _to_int(keep_source_pct, 0)))
    dest_cap_pct = max(1, min(100, _to_int(max_dest_pct, 95)))
    dst_max = max(0, _to_int(dest_res.get("max_storage"), 0)) if isinstance(dest_res, dict) else 0

    for key in RESOURCE_TRANSFER_KEYS:
        requested = max(0, _to_int(getattr(order, key, 0)))
        if requested <= 0:
            continue

        if key == "money":
            if dest_is_camp:
                saw_camp_gold_block = True
                continue
            if src_gold is None or _to_int(src_gold, 0) < requested:
                saw_insufficient = True
                continue
            effective["money"] = requested
            continue

        # Khoáng sản (wood, iron, stone, food)
        desired = requested
        if enforce_caps and isinstance(dest_res, dict) and dest_cap_pct < 100 and dst_max > 0:
            dst_cur = dest_res.get(key)
            if dst_cur is None:
                saw_capped = True
                continue
            dest_cap = int(dst_max * dest_cap_pct / 100)
            room = dest_cap - _to_int(dst_cur, 0)
            if room < max(0, _to_int(min_room, RESOURCE_TRANSFER_MIN_ROOM)):
                saw_capped = True
                continue
            desired = min(requested, room)

        src_cur = source_res.get(key)
        if src_cur is None:
            saw_insufficient = True
            continue
        source_floor = int(src_max * src_floor_pct / 100) if (enforce_caps and src_floor_pct > 0 and src_max > 0) else 0
        spendable = max(0, _to_int(src_cur, 0) - source_floor)
        if spendable < desired:
            saw_insufficient = True
            continue
        effective[key] = desired

    if sum(effective.values()) > 0:
        return effective, "ok"
    if saw_insufficient:
        return effective, "insufficient_source"
    if saw_capped:
        return effective, "capped_dest"
    if saw_camp_gold_block:
        return effective, "camp_gold_blocked"
    return effective, "insufficient_source"


class LogisticsTask:
    def __init__(
        self,
        gateway: GatewayClient,
        transfer_orders: Optional[list[ArmyTransferOrder]] = None,
        monitored_city_ids: Optional[list[int]] = None,
        auto_comfort: bool = True,
        auto_daily_reward: bool = True,
        notify: Callable[[str], None] = print,
        market_cache: Optional[CityMarketCache] = None,
    ):
        self.gateway = gateway
        self.transfer_orders = transfer_orders or []
        self.monitored_city_ids = monitored_city_ids or []
        self.auto_comfort = auto_comfort
        self.auto_daily_reward = auto_daily_reward
        self.notify = notify
        self.market_cache = market_cache if market_cache is not None else CityMarketCache()

    def get_city_weapon_stocks(self, city_id: int) -> list[dict]:
        """Lấy danh sách Quân giới hiện có trong kho Thành qua Common.ashx?id=16."""
        resp = call_read_api(
            self.gateway,
            "Common.ashx",
            16,
            {"tid": str(int(city_id)), "_": ""},
            validator=lambda r: isinstance(r.get("list"), list),
        )
        if resp is None:
            raise RuntimeError(
                f"Không đọc được tồn kho quân giới từ máy chủ (Common.ashx?id=16) tại Thành {city_id}."
            )

        items: list[dict] = []
        for item in resp.get("list", []):
            if isinstance(item, dict):
                wid = _to_int(item.get("gid", item.get("id", 0)))
                count = _to_int(item.get("count", 0))
                cat = _to_int(item.get("type", get_weapon_category_mask(wid)))
                name = str(item.get("name") or get_transfer_weapon_name(wid))
            elif isinstance(item, (list, tuple)) and len(item) >= 3:
                wid = _to_int(item[0])
                if len(item) >= 4:
                    # Server 57/58: [weapon_id, raw_name, category_mask, count, ...]
                    cat = _to_int(item[2], get_weapon_category_mask(wid))
                    count = _to_int(item[3])
                else:
                    # Dạng 3 phần tử: [weapon_id, name, count]
                    cat = get_weapon_category_mask(wid)
                    count = _to_int(item[2])
                vn_info = TRANSFER_WEAPONS_DATA.get(wid)
                raw_name = str(item[1] or "").strip()
                name = (
                    f"{vn_info[0]} ({raw_name})"
                    if (vn_info and raw_name)
                    else (vn_info[0] if vn_info else raw_name or f"Quân giới #{wid}")
                )
            else:
                continue
            if wid > 0:
                items.append({
                    "id": wid,
                    "name": name,
                    "category_mask": cat,
                    "count": max(0, count),
                })
        return items

    def get_garrison_troops(self, city_id: int) -> dict[int, int]:
        """Lấy tồn kho Quân giới trong Thành qua Common.ashx?id=16: {weapon_id: count}."""
        return {item["id"]: item["count"] for item in self.get_city_weapon_stocks(city_id)}

    def transfer_army(self, order: ArmyTransferOrder) -> bool:
        """Thực hiện chuyển Quân giới giữa 2 Thành qua Chợ (OPT.ashx?id=52)."""
        if order.from_city_id <= 0 or order.to_city_id <= 0:
            self.notify("⚠️ [Chợ] Chuyển quân giới bằng Chợ chỉ hỗ trợ giữa các Thành (không hỗ trợ Doanh trại).")
            return False
        if order.from_city_id == order.to_city_id:
            self.notify("⚠️ [Chợ] Thành xuất phát và Thành đích phải khác nhau.")
            return False
        if order.army_id <= 0 or order.amount <= 0:
            self.notify("⚠️ [Chợ] Mã quân giới hoặc số lượng không hợp lệ.")
            return False

        wname = get_transfer_weapon_name(order.army_id)
        payload = {
            "dest": str(order.to_city_id),
            "tid": str(order.from_city_id),
            "gid": str(order.army_id),
            "gamount": str(order.amount),
            "times": "1",
            "Food": "0",
            "Wood": "0",
            "Stone": "0",
            "Iron": "0",
            "Money": "0",
            "_": "",
        }
        resp = self.gateway.call("OPT.ashx", 52, payload) or {}
        ret = _to_int(resp.get("ret"), -1)
        _check_captcha_ret(ret)

        if ret == RET_OK:
            self.notify(
                f"🚚 [Chợ] Đã chuyển {order.amount:,} {wname} (ID {order.army_id}) "
                f"từ Thành {order.from_city_id} → Thành {order.to_city_id}"
            )
            return True
        err_detail = TRANSFER_ERROR_MESSAGES.get(ret, f"Mã lỗi máy chủ {ret}")
        self.notify(
            f"❌ [Chợ] Chuyển {order.amount:,} {wname} (ID {order.army_id}) "
            f"từ Thành {order.from_city_id} → Thành {order.to_city_id} thất bại (ret={ret}): {err_detail}"
        )
        return False

    def resolve_market_destination(
        self,
        from_city_id: int,
        *,
        dest_x: int,
        dest_y: int,
    ) -> ResolvedMarketDest:
        """Phân giải tọa độ đích `(X, Y)` qua `OPT.ashx?id=59` trước khi gửi `OPT.ashx?id=52`.

        Luôn thăm dò bằng 1 đơn vị khoáng sản (`res_1..res_4`, không gửi Vàng `res_5`) để tránh
        bị từ chối nếu tọa độ đích là Doanh trại.
        """
        src_cid = int(from_city_id)
        if src_cid <= 0:
            raise ValueError("Thành xuất phát không hợp lệ (chỉ hỗ trợ Thành có Chợ).")

        res_map = {"res_1": 0, "res_2": 0, "res_3": 0, "res_4": 0, "res_5": 0}
        picked = False
        try:
            src_res = fetch_city_resources_s58(self.gateway, src_cid)
            for idx, key in enumerate(_MINERAL_KEYS, start=1):
                if _to_int(src_res.get(key), 0) > 0:
                    res_map[f"res_{idx}"] = 1
                    picked = True
                    break
        except CaptchaRequired:
            raise
        except Exception:
            picked = False
        if not picked:
            res_map["res_1"] = 1

        payload = {
            "tid": str(src_cid),
            "dest": "",
            "pos_x": str(int(dest_x)),
            "pos_y": str(int(dest_y)),
            "res_1": str(res_map["res_1"]),
            "res_2": str(res_map["res_2"]),
            "res_3": str(res_map["res_3"]),
            "res_4": str(res_map["res_4"]),
            "res_5": "0",
            "gid": "0",
            "gamount": "0",
            "_float_float_hidden": "1",
            "_": "",
        }
        with market_city_context(self.gateway, src_cid):
            resp = self.gateway.call("OPT.ashx", 59, payload) or {}
        ret = _to_int(resp.get("ret"), -1)
        _check_market_captcha_ret(ret)
        dest = resp.get("dest")
        if ret != RET_OK or not isinstance(dest, (list, tuple)) or len(dest) < 2:
            err_detail = TRANSFER_ERROR_MESSAGES.get(ret, resp.get("errMsg") or f"Mã lỗi máy chủ {ret}")
            raise ValueError(
                f"Không xác minh được tọa độ ({dest_x}, {dest_y}) từ Thành {src_cid} (ret={ret}): {err_detail}"
            )
        dest_id = _to_int(dest[1], 0)
        if dest_id == 0:
            raise ValueError(f"Tọa độ ({dest_x}, {dest_y}) không trả về mã đích hợp lệ.")
        dest_name = str(dest[0] or "").strip()
        owner_name = str(dest[6] or "").strip() if len(dest) > 6 else ""
        travel_seconds = max(0, _to_int(dest[7], 0)) if len(dest) > 7 else 0
        return ResolvedMarketDest(
            dest_id=dest_id,
            dest_name=dest_name,
            owner_name=owner_name,
            travel_seconds=travel_seconds,
            is_camp=dest_id < 0,
        )

    def transfer_resources(
        self,
        order: ResourceTransferOrder,
        *,
        enforce_caps: bool = False,
        keep_source_pct: int = 0,
        max_dest_pct: int = 95,
    ) -> ResourceTransferResult:
        """Chuyển tối đa 5 loại tài nguyên bằng Thương Đội Chợ (`OPT.ashx?id=52`, luôn `times=1`)."""
        empty = {k: 0 for k in RESOURCE_TRANSFER_KEYS}
        if order.from_city_id <= 0:
            msg = "Chuyển Tài Nguyên bằng Chợ chỉ hỗ trợ xuất phát từ Thành."
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_invalid", empty, message=msg)
        if order.total_amount() <= 0:
            msg = "Số lượng tài nguyên cần chuyển phải lớn hơn 0."
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_invalid", empty, message=msg)

        # 1. Kiểm tra Chợ & Thương Đội rảnh
        try:
            trader_info = fetch_market_trader_info(self.gateway, order.from_city_id, self.market_cache)
        except CaptchaRequired:
            raise
        except Exception as exc:
            msg = f"Lỗi đọc Thương Đội tại Thành {order.from_city_id}: {exc}"
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "error", empty, message=msg)

        if trader_info is None:
            msg = f"Thành {order.from_city_id} chưa xây Chợ/Tập Thị — bỏ qua."
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_invalid", empty, ret=232, message=msg)

        if trader_info.free_traders <= 0 or trader_info.total_capacity <= 0:
            msg = f"Thành {order.from_city_id} đang hết Thương Đội rảnh (0 khả dụng) — chờ chu kỳ sau."
            self.notify(f"⏳ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_busy", empty, ret=52, message=msg)

        # 2. Xác định đích đến
        dest_id: int
        dest_desc: str
        if order.dest_type == "coord":
            if order.to_base_id is not None and order.to_base_id != 0:
                dest_id = int(order.to_base_id)
                dest_desc = f"({order.dest_x}, {order.dest_y})" + (f" {order.dest_label}" if order.dest_label else "")
            else:
                if order.dest_x is None or order.dest_y is None:
                    msg = "Thiếu tọa độ đích (X, Y)."
                    self.notify(f"⚠️ [Chuyển TN] {msg}")
                    return ResourceTransferResult(False, "skipped_invalid", empty, message=msg)
                try:
                    resolved = self.resolve_market_destination(
                        order.from_city_id,
                        dest_x=order.dest_x,
                        dest_y=order.dest_y,
                    )
                except CaptchaRequired:
                    raise
                except Exception as exc:
                    msg = str(exc)
                    self.notify(f"⚠️ [Chuyển TN] {msg}")
                    return ResourceTransferResult(False, "skipped_invalid", empty, message=msg)
                dest_id = resolved.dest_id
                order.to_base_id = dest_id
                if not order.dest_label:
                    owner_part = f" — {resolved.owner_name}" if resolved.owner_name else ""
                    order.dest_label = f"{resolved.dest_name}{owner_part}"
                dest_desc = f"({order.dest_x}, {order.dest_y}) {order.dest_label}".strip()
        else:
            dest_id = int(order.to_base_id or 0)
            if dest_id == 0:
                msg = "Thiếu Căn Cứ đích."
                self.notify(f"⚠️ [Chuyển TN] {msg}")
                return ResourceTransferResult(False, "skipped_invalid", empty, message=msg)
            dest_desc = order.dest_label or (f"Doanh trại {dest_id}" if dest_id < 0 else f"Thành {dest_id}")

        if dest_id == order.from_city_id:
            msg = "Thành xuất phát và đích đến không được trùng nhau."
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_invalid", empty, ret=4, message=msg)

        dest_is_camp = dest_id < 0
        if dest_is_camp and order.money > 0:
            self.notify(
                f"ℹ️ [Chuyển TN] Đích {dest_desc} là Doanh trại — bỏ qua Vàng (game không cho gửi Vàng tới Doanh trại)."
            )

        # 3. Đọc tồn kho nguồn (& đích nếu bật trần kho nội bộ)
        try:
            source_res = fetch_city_resources_s58(self.gateway, order.from_city_id)
        except CaptchaRequired:
            raise
        except Exception as exc:
            msg = f"Không đọc được tồn kho Thành {order.from_city_id}: {exc}"
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "error", empty, message=msg)

        if not isinstance(source_res, dict) or _to_int(source_res.get("ret"), -1) != RET_OK:
            msg = f"Không đọc được tồn kho tin cậy tại Thành {order.from_city_id} — bỏ qua lượt."
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "error", empty, message=msg)

        dest_res: Optional[dict[str, Any]] = None
        if enforce_caps and order.dest_type == "base" and max_dest_pct < 100:
            try:
                dest_res = fetch_city_resources_s58(self.gateway, dest_id)
            except CaptchaRequired:
                raise
            except Exception as exc:
                msg = f"Không đọc được tồn kho đích {dest_desc}: {exc}"
                self.notify(f"⚠️ [Chuyển TN] {msg}")
                return ResourceTransferResult(False, "error", empty, message=msg)
            if not isinstance(dest_res, dict) or _to_int(dest_res.get("ret"), -1) != RET_OK:
                msg = f"Không đọc được tồn kho tin cậy tại đích {dest_desc} — bỏ qua lượt."
                self.notify(f"⚠️ [Chuyển TN] {msg}")
                return ResourceTransferResult(False, "error", empty, message=msg)

        # 4. Lọc theo ngưỡng giữ lại nguồn / trần kho đích / chặn Vàng Doanh trại
        effective, reason = compute_effective_transfer_amounts(
            order,
            source_res,
            dest_res=dest_res,
            dest_is_camp=dest_is_camp,
            enforce_caps=enforce_caps,
            keep_source_pct=keep_source_pct,
            max_dest_pct=max_dest_pct,
        )
        eff_total = sum(effective.values())
        if eff_total <= 0:
            if reason == "capped_dest":
                msg = f"Đích {dest_desc} đã chạm trần kho ({max_dest_pct}%) — chờ chu kỳ sau."
                self.notify(f"⏳ [Chuyển TN] {msg}")
                return ResourceTransferResult(False, "skipped_capped", empty, message=msg)
            if reason == "camp_gold_blocked":
                msg = f"Không thể gửi chỉ Vàng tới Doanh trại {dest_desc}."
                self.notify(f"⚠️ [Chuyển TN] {msg}")
                return ResourceTransferResult(False, "skipped_invalid", empty, message=msg)
            msg = f"Thành {order.from_city_id} chưa đủ tài nguyên khả dụng để gửi tới {dest_desc} — chờ chu kỳ sau."
            self.notify(f"⏳ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_insufficient", empty, message=msg)

        # 5. Tự cắt theo sức chứa Thương Đội rảnh
        scaled = scale_amounts_to_capacity(effective, trader_info.total_capacity)
        sent_total = sum(scaled.values())
        if sent_total <= 0:
            msg = f"Thành {order.from_city_id} hết sức chứa Thương Đội rảnh — chờ chu kỳ sau."
            self.notify(f"⏳ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_busy", empty, ret=52, message=msg)

        # 6. Gửi lệnh OPT.ashx?id=52 (luôn times=1, gid=0, gamount=0)
        payload = {
            "dest": str(dest_id),
            "tid": str(order.from_city_id),
            "gid": "0",
            "gamount": "0",
            "times": "1",
            "Food": str(scaled["food"]),
            "Wood": str(scaled["wood"]),
            "Stone": str(scaled["stone"]),
            "Iron": str(scaled["iron"]),
            "Money": str(scaled["money"]),
            "_": "",
        }
        try:
            with market_city_context(self.gateway, order.from_city_id):
                resp = self.gateway.call("OPT.ashx", 52, payload) or {}
        except CaptchaRequired:
            raise
        except RuntimeError as exc:
            msg = str(exc)
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "error", empty, message=msg)
        ret = _to_int(resp.get("ret"), -1)
        _check_market_captcha_ret(ret)

        if ret == RET_OK:
            traders_used = max(1, math.ceil(sent_total / trader_info.per_trader_capacity))
            cut_note = f" (đã cắt theo {trader_info.free_traders} Thương Đội rảnh)" if sent_total < eff_total else ""
            summary = format_transfer_amounts(scaled)
            msg = (
                f"Đã gửi [{summary}] từ Thành {order.from_city_id} → {dest_desc} "
                f"({traders_used} Thương Đội){cut_note}"
            )
            self.notify(f"🚚 [Chuyển TN] {msg}")
            return ResourceTransferResult(True, "sent", scaled, ret=0, message=msg)

        err_detail = TRANSFER_ERROR_MESSAGES.get(ret, f"Mã lỗi máy chủ {ret}")
        msg = f"Thành {order.from_city_id} → {dest_desc} thất bại (ret={ret}): {err_detail}"
        if ret == 52:
            self.notify(f"⏳ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_busy", empty, ret=ret, message=msg)
        if ret == 232:
            self.market_cache.mark_no_market(order.from_city_id)
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_invalid", empty, ret=ret, message=msg)
        if ret == 32:
            self.notify(f"⏳ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_insufficient", empty, ret=ret, message=msg)
        if ret == 4:
            self.notify(f"⚠️ [Chuyển TN] {msg}")
            return ResourceTransferResult(False, "skipped_invalid", empty, ret=ret, message=msg)
        self.notify(f"❌ [Chuyển TN] {msg}")
        return ResourceTransferResult(False, "error", empty, ret=ret, message=msg)

    def comfort_city_if_needed(self, city_id: int) -> bool:
        """Kiểm tra và An Dân nếu sĩ khí thành tụt xuống dưới 90% (/api/city/info)."""
        resp = call_read_fn(
            lambda: self.gateway.city_info(city_id),
            validator=lambda r: isinstance(r, dict) and (
                "m_lmorale_current" in r
                or "m_lmorale_complaint" in r
                or isinstance(r.get("data"), dict)
                or "morale" in r
                or "anger" in r
            ),
            gateway=self.gateway,
            log_label=f"GET /api/city/info?cityId={city_id}",
        )
        if resp is None:
            self.notify(f"⚠️ Không đọc được trạng thái Thành {city_id} (/api/city/info), bỏ qua An Dân.")
            return False

        data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        morale = _to_int(data.get("m_lmorale_current", data.get("morale", 100)), 100)
        anger = _to_int(data.get("m_lmorale_complaint", data.get("anger", 0)), 0)

        if morale < 90 or anger > 0:
            self.notify(f"🕊️ Sĩ khí Thành {city_id} tụt ({morale}%), tiến hành An Dân...")
            c_resp = self.gateway.call("OPT.ashx", 4, {"lType": "1", "tid": str(city_id), "_": ""}) or {}
            return _to_int(c_resp.get("ret"), -1) == RET_OK
        return True

    def claim_daily_reward(self) -> bool:
        """Nhận điểm danh / phần thưởng hằng ngày qua OPT.ashx?id=63."""
        resp = self.gateway.call("OPT.ashx", 63, {"_": ""}) or {}
        ret = _to_int(resp.get("ret"), -1)
        if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
            self.notify("⚠️ Nhận thưởng chuyên cần: Máy chủ yêu cầu mã Captcha!")
            raise CaptchaRequired()
        if ret == RET_OK:
            self.notify("🎁 Nhận phần thưởng chuyên cần hằng ngày thành công!")
            return True
        if ret == 86:
            self.notify("ℹ️ Hôm nay bạn đã nhận thưởng chuyên cần rồi (mã 86: đã nhận trong ngày).")
            return True
        self.notify(f"❌ Nhận thưởng chuyên cần thất bại (mã phản hồi từ máy chủ: {ret})")
        return False

    def run_once(self) -> str:
        if self.auto_daily_reward:
            self.claim_daily_reward()

        if self.auto_comfort:
            for cid in self.monitored_city_ids:
                self.comfort_city_if_needed(cid)

        transferred_count = 0
        for order in self.transfer_orders:
            try:
                stock = self.get_garrison_troops(order.from_city_id)
            except RuntimeError as exc:
                self.notify(f"❌ {exc}")
                break
            available = stock.get(order.army_id, 0)
            if available < order.amount:
                wname = get_transfer_weapon_name(order.army_id)
                self.notify(
                    f"⏹️ Thành {order.from_city_id} không đủ {wname} (ID {order.army_id}) "
                    f"để chuyển ({available:,}/{order.amount:,}) — dừng lượt chuyển."
                )
                break
            if not self.transfer_army(order):
                break
            transferred_count += 1

        return f"transferred:{transferred_count}" if self.transfer_orders else "logistics_idle"


class ArmyWeaponTransferTask:
    """Chuyển Quân giới bằng Quân đội (Võ tướng điều phái qua lại giữa 2 Thành).

    Quy trình 1 vòng (tương thích ZFunction.exe `execute_chuyen_ngua_loop`, mở rộng cho mọi
    loại quân giới 1xx..4xx và nhiều Võ tướng song song):
    1. Kiểm tra tồn kho Quân giới tại Thành nguồn (`from_city_id`).
    2. Với tướng đang đứng tại Thành đích (`to_city_id`): dọn ô 2 & ô 3 về 0 (giữ nguyên ô 1).
    3. Điều phái các tướng tại Thành đích sang Thành nguồn (`OPT.ashx?id=50`), chờ hành quân (`Common.ashx?id=40`).
    4. Tại Thành nguồn: gán Quân giới cần chuyển vào ô 2 & ô 3 (và ô 1 nếu đang trống & hợp loại) qua `OPT.ashx?id=56`.
    5. Điều phái các tướng về lại Thành đích (`OPT.ashx?id=50`), chờ hành quân về.
    6. Tại Thành đích: đặt ô 2 & ô 3 về 0 qua `OPT.ashx?id=56` để nhả toàn bộ Quân giới vào kho đích.
    """

    def __init__(
        self,
        gateway: GatewayClient,
        notify: Callable[[str], None] = print,
    ):
        self.gateway = gateway
        self.notify = notify

    @staticmethod
    def select_carrier_branch(counts: dict[str, int], weapon_id: int) -> Optional[str]:
        """Chọn binh chủng có quân số để mang Quân giới (ưu tiên binh chủng khớp ô 1)."""
        cat = get_weapon_category_mask(weapon_id)
        preferred = _CATEGORY_TO_PREFERRED_BRANCH.get(cat)
        if preferred and counts.get(preferred, 0) > 0:
            return preferred
        best_branch = max((SCOPE_INFANTRY, SCOPE_CAVALRY, SCOPE_BOWMAN), key=lambda b: counts.get(b, 0))
        return best_branch if counts.get(best_branch, 0) > 0 else None

    @staticmethod
    def build_carry_snapshot(
        snap: ArmamentSnapshot, branch: str, weapon_id: int, *, load: bool
    ) -> Optional[ArmamentSnapshot]:
        """Tạo ArmamentSnapshot để nạp (load=True) hoặc nhả (load=False) quân giới ở ô 2 & ô 3."""
        s1, s2, s3 = getattr(snap, branch)
        wid = int(weapon_id)
        if load:
            if s1 > 0:
                new_triple = (s1, wid, wid)
            elif get_weapon_category_mask(wid) == _BRANCH_SLOT1_CATEGORY.get(branch):
                new_triple = (wid, wid, wid)
            else:
                return None
        else:
            if s2 == 0 and s3 == 0:
                return None
            new_triple = (s1, 0, 0)
        if new_triple == (s1, s2, s3):
            return None
        return replace(snap, **{branch: new_triple})

    def dispatch_general(self, general_id: int, from_city_id: int, to_city_id: int) -> tuple[bool, int]:
        """Điều phái Võ tướng giữa 2 Thành qua OPT.ashx?id=50."""
        resp = self.gateway.call(
            "OPT.ashx",
            50,
            {
                "lCityID": str(int(from_city_id)),
                "lGeneralID": str(int(general_id)),
                "lDestID": str(int(to_city_id)),
                "_": "",
            },
        ) or {}
        ret = _to_int(resp.get("ret"), -1)
        _check_captcha_ret(ret)
        return ret == RET_OK, ret

    def get_incoming_move_duration(self, target_city_id: int, general_ids: list[int]) -> int:
        """Lấy thời gian di chuyển còn lại (giây) từ Common.ashx?id=40 (`come`). Trả -1 nếu lỗi."""
        resp = call_read_api(
            self.gateway,
            "Common.ashx",
            40,
            {"tid": str(int(target_city_id)), "_": ""},
        )
        if resp is None:
            return -1

        wanted = {int(g) for g in general_ids if g}
        max_duration = 0
        for entry in resp.get("come") or []:
            if not isinstance(entry, (list, tuple)) or len(entry) < 13:
                continue
            if isinstance(entry[7], (list, tuple)):
                gen_list = entry[7]
                duration = _to_int(entry[12], 0)
            elif len(entry) > 8 and isinstance(entry[8], (list, tuple)):
                gen_list = entry[8]
                dur13 = _to_int(entry[13], -1) if len(entry) > 13 else -1
                duration = dur13 if 0 <= dur13 < 86400 else _to_int(entry[12], 0)
            elif isinstance(entry[12], (list, tuple)):
                gen_list = entry[12]
                duration = _to_int(entry[7], 0)
            else:
                continue
            matched = False
            for g_item in gen_list:
                if isinstance(g_item, (list, tuple)) and len(g_item) >= 2:
                    gid = _to_int(g_item[0], 0) or _to_int(g_item[1], 0)
                elif isinstance(g_item, (list, tuple)) and len(g_item) == 1:
                    gid = _to_int(g_item[0], 0)
                else:
                    gid = _to_int(g_item, 0)
                if gid in wanted:
                    matched = True
                    break
            if matched and duration > max_duration:
                max_duration = duration
        return max_duration

    def _wait_arrival(
        self,
        target_city_id: int,
        general_ids: list[int],
        stop_event: threading.Event,
        status_cb: Optional[Callable[[str], None]] = None,
        direction_label: str = "",
    ) -> bool:
        """Chờ các tướng hoàn tất di chuyển tới Thành đích; trả False nếu bị dừng."""
        if not general_ids:
            return True
        notified_wait = False
        while True:
            if stop_event.is_set():
                return False
            rem = self.get_incoming_move_duration(target_city_id, general_ids)
            if rem < 0:
                self.notify(
                    f"⚠️ [Quân đội] Không đọc được trạng thái hành quân tới Thành {target_city_id} (Common.ashx?id=40), dừng chờ."
                )
                return False
            if rem == 0:
                return True
            wait_sec = rem + 2 if not notified_wait else min(rem + 1, 15)
            msg = f"⏳ [Quân đội] Đang hành quân {direction_label}Thành {target_city_id} ({wait_sec}s)..."
            if status_cb:
                status_cb(msg)
            if not notified_wait or rem >= 10:
                self.notify(msg)
                notified_wait = True
            if stop_event.wait(wait_sec):
                return False

    def _set_armament_checked(
        self, general_id: int, gen_name: str, new_snap: ArmamentSnapshot
    ) -> tuple[bool, int]:
        ok, ret = set_general_armament(self.gateway, general_id, new_snap)
        _check_captcha_ret(ret)
        if not ok:
            err = TRANSFER_ERROR_MESSAGES.get(ret, f"Mã lỗi {ret}")
            self.notify(f"⚠️ [Quân đội] {gen_name}: cập nhật quân giới thất bại (ret={ret}): {err}")
        return ok, ret

    def run(
        self,
        from_city_id: int,
        to_city_id: int,
        weapon_id: int,
        general_ids: list[int],
        roster: Roster,
        *,
        loop: bool = True,
        stop_event: Optional[threading.Event] = None,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> str:
        """Chạy chuyển Quân giới bằng Quân đội (1 chuyến hoặc lặp vô tận)."""
        stop = stop_event or threading.Event()
        if from_city_id <= 0 or to_city_id <= 0:
            raise ValueError("Chuyển quân giới bằng Quân đội chỉ hỗ trợ giữa các Thành.")
        if from_city_id == to_city_id:
            raise ValueError("Thành chứa Quân giới và Thành nhận phải khác nhau.")
        if weapon_id <= 0 or get_weapon_category_mask(weapon_id) == 16:
            raise ValueError("Vui lòng chọn Quân giới hợp lệ (không hỗ trợ Xe ném đá).")
        clean_gids = [int(g) for g in general_ids if int(g) > 0]
        if not clean_gids:
            raise ValueError("Vui lòng chọn ít nhất 1 Võ tướng để vận chuyển.")

        wname = get_transfer_weapon_name(weapon_id)
        logistics_helper = LogisticsTask(self.gateway, notify=self.notify)
        round_no = 0
        total_transferred = 0
        origin_cities: dict[int, int] = {}
        carrier_names: dict[int, str] = {}

        def _return_carriers_to_origin(g_ids: Iterable[int]) -> None:
            for g in g_ids:
                orig_cid = origin_cities.get(g)
                if not orig_cid or orig_cid == to_city_id:
                    continue
                gname = carrier_names.get(g, f"Tướng #{g}")
                ok_home, ret_home = self.dispatch_general(g, to_city_id, orig_cid)
                if ok_home:
                    self.notify(f"🏠 [Quân đội] Chuyển xong — đã điều {gname} về Thành ban đầu {orig_cid}.")
                else:
                    self.notify(
                        f"⚠️ [Quân đội] Điều {gname} về Thành ban đầu {orig_cid} thất bại (ret={ret_home})."
                    )

        self.notify(
            f"🐎 [Quân đội] Bắt đầu chuyển {wname} (ID {weapon_id}) "
            f"từ Thành {from_city_id} → Thành {to_city_id} bằng {len(clean_gids)} Võ tướng "
            f"({'lặp vô tận' if loop else '1 chuyến'})."
        )

        while not stop.is_set():
            round_no += 1
            if status_cb:
                status_cb(f"Vòng #{round_no}: Kiểm tra kho & tướng...")

            try:
                stock = logistics_helper.get_garrison_troops(from_city_id)
            except RuntimeError as exc:
                self.notify(f"❌ [Quân đội] {exc}")
                return f"stopped_error:{total_transferred}"
            available = stock.get(int(weapon_id), 0)
            if available <= 0:
                self.notify(
                    f"⏹️ [Quân đội] Thành {from_city_id} đã hết {wname} (ID {weapon_id}) — dừng chuyển."
                )
                if total_transferred > 0:
                    _return_carriers_to_origin(clean_gids)
                return f"stopped_out_of_stock:{total_transferred}"

            # Thu thập trạng thái các tướng được chọn
            carriers: list[dict] = []
            for gid in clean_gids:
                if stop.is_set():
                    return f"stopped:{total_transferred}"
                loc = find_general_base(roster, gid)
                cur_base = loc[0] if loc else to_city_id
                g_name = loc[1].name if loc else f"Tướng #{gid}"
                if loc and loc[1].role != "vo":
                    self.notify(f"⚠️ [Quân đội] Bỏ qua {g_name}: không phải Võ tướng.")
                    continue
                snap, counts, owner_cid, ret12 = fetch_general_armament_state(self.gateway, gid, cur_base)
                _check_captcha_ret(ret12)
                if snap is None:
                    self.notify(f"⚠️ [Quân đội] Không đọc được quân giới của {g_name} (ret={ret12}).")
                    continue
                branch = self.select_carrier_branch(counts, weapon_id)
                if branch is None:
                    self.notify(f"⚠️ [Quân đội] Bỏ qua {g_name}: không có lính (Bộ/Kỵ/Cung = 0).")
                    continue
                cur_cid = int(owner_cid or cur_base)
                origin_cities.setdefault(gid, cur_cid)
                carrier_names[gid] = g_name
                carriers.append({
                    "gid": gid,
                    "name": g_name,
                    "snap": snap,
                    "branch": branch,
                    "troops": counts[branch],
                    "city_id": cur_cid,
                })

            if not carriers:
                self.notify("⏹️ [Quân đội] Không có Võ tướng hợp lệ (rảnh & có lính) để vận chuyển.")
                return f"stopped_no_carriers:{total_transferred}"

            # 1. Tướng đang ở Thành đích: dọn ô 2 & ô 3 trước khi đi, rồi điều sang Thành nguồn
            to_dispatch_src: list[dict] = []
            for c in carriers:
                if stop.is_set():
                    return f"stopped:{total_transferred}"
                if c["city_id"] == to_city_id:
                    unload_snap = self.build_carry_snapshot(c["snap"], c["branch"], weapon_id, load=False)
                    if unload_snap is not None:
                        ok, _ = self._set_armament_checked(c["gid"], c["name"], unload_snap)
                        if ok:
                            c["snap"] = unload_snap
                    ok_disp, ret_disp = self.dispatch_general(c["gid"], to_city_id, from_city_id)
                    if ok_disp:
                        to_dispatch_src.append(c)
                    else:
                        self.notify(
                            f"⚠️ [Quân đội] Điều {c['name']} sang Thành {from_city_id} thất bại (ret={ret_disp})."
                        )
                elif c["city_id"] == from_city_id:
                    to_dispatch_src.append(c)
                else:
                    self.notify(
                        f"⚠️ [Quân đội] {c['name']} đang ở Thành {c['city_id']} "
                        f"(khác Thành {from_city_id}/{to_city_id}), bỏ qua."
                    )

            if not to_dispatch_src:
                self.notify("⏹️ [Quân đội] Không điều phái được Võ tướng nào sang Thành nguồn.")
                return f"stopped_dispatch_failed:{total_transferred}"

            going_ids = [c["gid"] for c in to_dispatch_src if c["city_id"] == to_city_id]
            if going_ids:
                if not self._wait_arrival(from_city_id, going_ids, stop, status_cb, "sang "):
                    return f"stopped:{total_transferred}"
                for c in to_dispatch_src:
                    if c["city_id"] == to_city_id:
                        c["city_id"] = from_city_id

            # 2. Tại Thành nguồn: nạp quân giới vào ô 2 & ô 3 và điều về Thành đích
            loaded_carriers: list[dict] = []
            out_of_stock = False
            for c in to_dispatch_src:
                if stop.is_set():
                    return f"stopped:{total_transferred}"
                snap_now, counts_now, owner_now, ret12 = fetch_general_armament_state(
                    self.gateway, c["gid"], from_city_id
                )
                _check_captcha_ret(ret12)
                if snap_now is not None:
                    c["snap"] = snap_now
                    c["troops"] = counts_now.get(c["branch"], c["troops"])
                    if owner_now:
                        c["city_id"] = owner_now
                prev_snap = c["snap"]
                load_snap = self.build_carry_snapshot(c["snap"], c["branch"], weapon_id, load=True)
                did_load = False
                if load_snap is not None:
                    ok_load, ret_load = self._set_armament_checked(c["gid"], c["name"], load_snap)
                    if not ok_load:
                        if ret_load == 42:
                            out_of_stock = True
                        continue
                    c["snap"] = load_snap
                    did_load = True
                else:
                    _, cur_s2, cur_s3 = getattr(c["snap"], c["branch"])
                    if cur_s2 != int(weapon_id) and cur_s3 != int(weapon_id):
                        self.notify(
                            f"⚠️ [Quân đội] {c['name']} ({c['branch']} ô 1 trống) không mang được {wname}, bỏ qua."
                        )
                        continue
                # Điều phái về Thành đích
                ok_ret, ret_code = self.dispatch_general(c["gid"], from_city_id, to_city_id)
                if ok_ret:
                    loaded_carriers.append(c)
                else:
                    err_disp = TRANSFER_ERROR_MESSAGES.get(ret_code, f"Mã lỗi {ret_code}")
                    self.notify(
                        f"⚠️ [Quân đội] Điều {c['name']} sang Thành {to_city_id} thất bại (ret={ret_code}): {err_disp}."
                    )
                    if did_load:
                        ok_rb, _ = set_general_armament(self.gateway, c["gid"], prev_snap)
                        if not ok_rb:
                            un_rb = self.build_carry_snapshot(c["snap"], c["branch"], weapon_id, load=False)
                            if un_rb is not None:
                                ok_rb, _ = set_general_armament(self.gateway, c["gid"], un_rb)
                            if ok_rb and un_rb is not None:
                                c["snap"] = un_rb
                        else:
                            c["snap"] = prev_snap

            if not loaded_carriers:
                if out_of_stock:
                    self.notify(f"⏹️ [Quân đội] Kho Thành {from_city_id} không đủ {wname} — dừng.")
                    return f"stopped_out_of_stock:{total_transferred}"
                self.notify("⏹️ [Quân đội] Không có tướng nào nạp/quay về được Thành đích.")
                return f"stopped_no_carriers:{total_transferred}"

            returning_ids = [c["gid"] for c in loaded_carriers]
            if not self._wait_arrival(to_city_id, returning_ids, stop, status_cb, "về "):
                return f"stopped:{total_transferred}"

            # 3. Tại Thành đích: tháo ô 2 & ô 3 về 0 để nhả quân giới vào kho Thành đích
            round_amount = 0
            for c in loaded_carriers:
                if stop.is_set():
                    return f"stopped:{total_transferred}"
                snap_back, counts_back, _, ret12 = fetch_general_armament_state(
                    self.gateway, c["gid"], to_city_id
                )
                _check_captcha_ret(ret12)
                cur_snap = snap_back or c["snap"]
                cur_troops = counts_back.get(c["branch"], c["troops"]) if snap_back else c["troops"]
                s1, s2, s3 = getattr(cur_snap, c["branch"])
                carried_slots = (1 if s2 == int(weapon_id) else 0) + (1 if s3 == int(weapon_id) else 0)
                unload_snap = self.build_carry_snapshot(cur_snap, c["branch"], weapon_id, load=False)
                if unload_snap is not None:
                    ok_un, _ = self._set_armament_checked(c["gid"], c["name"], unload_snap)
                    if ok_un:
                        round_amount += carried_slots * cur_troops

            total_transferred += round_amount
            msg_done = (
                f"✅ [Quân đội] Vòng #{round_no} hoàn tất: đã nhập ~{round_amount:,} {wname} "
                f"(ID {weapon_id}) về Thành {to_city_id} (tổng {total_transferred:,})."
            )
            self.notify(msg_done)
            if status_cb:
                status_cb(f"Vòng #{round_no} xong (~{total_transferred:,})")

            if out_of_stock:
                _return_carriers_to_origin(c["gid"] for c in loaded_carriers)
                return f"stopped_out_of_stock:{total_transferred}"
            if not loop:
                _return_carriers_to_origin(c["gid"] for c in loaded_carriers)
                break

        return f"completed:{total_transferred}"
