"""Gọi Dân & Gọi Vong Linh: triệu hồi mục tiêu và xuất quân tiêu diệt.

Reverse engineered chính xác từ ZMan.exe:
- Gọi Vong Linh (ID=301):
  1. Chuyển thành thị: City.ashx?id=50 (tid: city_id).
  2. Kích hoạt bùa Vong Linh (ID 268): OPT.ashx?id=69 (type=33, param1=268, param2=0, paytype=1).
     ret=0: thành công, ret=209: Vong Linh đang bận / đã tồn tại, ret=110: captcha.
  3. Quét map định vị Vong Linh vừa xuất hiện và khóa mục tiêu.
  4. Xuất quân tấn công: OPT.ashx?id=53.
- Gọi Man Thường (Man Tộc Lệnh, type=63):
  1. Quét tìm một Man thật đang có trên bản đồ (param1=target_id) và ô đất trống sát thành (param2=empty_mid).
  2. Kích hoạt kéo Man về sát thành: OPT.ashx?id=69 (type=63, param1=target_id, param2=empty_mid, paytype=1).
  3. Xác nhận Man đã ở sát thành (<= NEAR_CITY_RADIUS), khóa mục tiêu và xuất quân tiêu diệt: OPT.ashx?id=53.
- Chu trình phục hồi sau trận (nếu bật auto_recover):
  1. Trị thương danh tướng: OPT.ashx?id=31 (lCityTentID, lGeneralID).
  2. Bổ sung quân số: OPT.ashx?id=6 (lGeneralID, lSoldierType, lAmount, tid).
"""

from contextlib import nullcontext
import math
import random
import threading
import time
from typing import Any, Callable, Optional

from ..battle import BattleEngine, BattleReport, BattleState, CombatConfig
from ..coords import coords_from_mid, mid_from_coords
from ..generals import auto_swap_low_stamina_tacticians
from ..helper_caller import HelperCallerLoginError
from ..locks import LockReason
from ..roster import Army, fetch_roster
from ..scan import Target
from ..troops import (
    ArmyProvisioner,
    MoraleBlockedGeneral,
    TargetArmy,
    apply_adjust_troops_result,
    check_morale_blocked_troop_prep,
    get_morale_blocked_general,
    has_population_shortage,
    has_troop_deficit,
)
from ..world_map_index import WorldMapIndex, get_world_map_index
from .base import (
    RET_CAPTCHA_REQUIRED,
    RET_OK,
    WORLD_ACTIVE_STATUSES,
    CaptchaRequired,
    TaskContext,
    attack,
    inspect_general_statuses,
)
from .morale import MoraleTrainer

VONG_LINH = 301
VONG_LINH_TALISMAN_ID = 268
NEAR_CITY_RADIUS = 6
VONG_LINH_NEAR_RADIUS = 10


class DestTileRotator:
    """Quản lý luân phiên ngẫu nhiên không lặp theo chu kỳ cho ô đích khi kéo Man Thường."""

    def __init__(self, rng: Optional[random.Random] = None):
        self._rng = rng if rng is not None else random.Random()
        self._lock = threading.Lock()
        self._used_by_key: dict[tuple[int, int, int], set[int]] = {}
        self._last_by_key: dict[tuple[int, int, int], int] = {}

    @staticmethod
    def _make_key(city_id: int, origin: tuple[int, int]) -> tuple[int, int, int]:
        return (int(city_id or 0), int(origin[0]), int(origin[1]))

    @staticmethod
    def _chebyshev_ring(mid: int, origin: tuple[int, int]) -> int:
        tx, ty = coords_from_mid(mid)
        return max(abs(tx - origin[0]), abs(ty - origin[1]))

    @classmethod
    def split_rings(
        cls, origin: tuple[int, int], empty_mids: list[int]
    ) -> tuple[list[int], list[int], list[int]]:
        """Tách danh sách ô trống thành vòng 1 (sát vách), vòng 2 và các vòng ngoài (khử trùng lặp)."""
        ring1: list[int] = []
        ring2: list[int] = []
        outer: list[int] = []
        seen: set[int] = set()
        for raw_mid in empty_mids:
            mid = int(raw_mid)
            if mid in seen:
                continue
            seen.add(mid)
            ring = cls._chebyshev_ring(mid, origin)
            if ring <= 0:
                continue
            if ring == 1:
                ring1.append(mid)
            elif ring == 2:
                ring2.append(mid)
            else:
                outer.append(mid)
        return ring1, ring2, outer

    @classmethod
    def primary_pool(
        cls, origin: tuple[int, int], empty_mids: list[int]
    ) -> tuple[list[int], list[int]]:
        """Chọn tập ưu tiên sát Thành (>= 2 ô vòng 1 thì giữ vòng 1; ít hơn thì gộp vòng 2)."""
        ring1, ring2, outer = cls.split_rings(origin, empty_mids)
        if len(ring1) >= 2:
            return ring1, ring2 + outer
        if len(ring1) + len(ring2) >= 2:
            return ring1 + ring2, outer
        return ring1 + ring2 + outer, []

    def _shuffle(self, items: list[int]) -> list[int]:
        out = list(items)
        self._rng.shuffle(out)
        return out

    def _order_group(
        self, group: list[int], used: set[int], last_mid: Optional[int]
    ) -> list[int]:
        if len(group) <= 1:
            return list(group)

        fresh = [m for m in group if m not in used]
        if fresh:
            ordered_fresh = self._shuffle(fresh)
            if last_mid is not None and len(ordered_fresh) > 1 and ordered_fresh[0] == last_mid:
                ordered_fresh.append(ordered_fresh.pop(0))
            already_used = [m for m in group if m in used]
            ordered_used = self._shuffle([m for m in already_used if m != last_mid])
            if last_mid is not None and last_mid in already_used:
                ordered_used.append(last_mid)
            return ordered_fresh + ordered_used

        non_last = self._shuffle([m for m in group if m != last_mid])
        if last_mid is not None and last_mid in group:
            return non_last + [last_mid]
        return non_last

    def order_candidates(
        self, city_id: int, origin: tuple[int, int], empty_mids: list[int]
    ) -> tuple[list[int], list[int]]:
        """Sắp xếp các ô ứng viên theo chu kỳ luân phiên mà không thay đổi trạng thái đã dùng."""
        primary, fallback = self.primary_pool(origin, empty_mids)
        key = self._make_key(city_id, origin)
        with self._lock:
            used = set(self._used_by_key.get(key, ()))
            last_mid = self._last_by_key.get(key)

        ordered_primary = self._order_group(primary, used, last_mid)
        ordered_fallback: list[int] = []
        if fallback:
            by_ring: dict[int, list[int]] = {}
            for mid in fallback:
                r = self._chebyshev_ring(mid, origin)
                by_ring.setdefault(r, []).append(mid)
            for r in sorted(by_ring):
                ordered_fallback.extend(self._order_group(by_ring[r], used, last_mid))
        return ordered_primary + ordered_fallback, primary

    def mark_used(
        self,
        city_id: int,
        origin: tuple[int, int],
        mid: int,
        cycle_pool: Optional[list[int]] = None,
    ) -> None:
        """Ghi nhận ô đã dùng sau khi kéo thành công; tự mở chu kỳ mới khi hết tập ứng viên."""
        key = self._make_key(city_id, origin)
        chosen = int(mid)
        with self._lock:
            used = self._used_by_key.setdefault(key, set())
            if chosen in used or (cycle_pool and set(cycle_pool).issubset(used)):
                used.clear()
            used.add(chosen)
            self._last_by_key[key] = chosen

    def note_recent(self, city_id: int, origin: tuple[int, int], mid: int) -> None:
        """Ghi nhận ô gần nhất (ví dụ khi đánh Man có sẵn sát Thành) để tránh kéo trùng lượt sau."""
        key = self._make_key(city_id, origin)
        chosen = int(mid)
        with self._lock:
            used = self._used_by_key.setdefault(key, set())
            used.add(chosen)
            self._last_by_key[key] = chosen


class GoiDan:
    def __init__(
        self,
        ctx: TaskContext,
        generals: list[int],
        origin: tuple[int, int],
        radius: int = 5,
        skip_capital_radius: int = 0,
        mode: Optional[str] = None,  # "vong_linh" hoặc "dan"
        city_id: Optional[int] = None,
        target_type: int = VONG_LINH,
        target_types: Optional[list[int]] = None,
        soldier_type: int = 1,
        refill_amount: int = 0,
        auto_recover: bool = False,
        sleep_fn: Callable[[float], None] = time.sleep,
        check_idle: bool = True,
        combat_config: Optional[CombatConfig] = None,
        stop_event: Optional[Any] = None,
        on_battle_found: Optional[Callable[[int], None]] = None,
        on_battle_state: Optional[Callable[[BattleState], None]] = None,
        target_army: Optional[TargetArmy] = None,
        auto_recruit: bool = True,
        auto_morale: bool = True,
        min_morale: int = 95,
        provisioner: Optional[ArmyProvisioner] = None,
        auto_swap_tactician: bool = False,
        min_tactician_stamina: float = 30.0,
        return_threshold: int = 0,
        caller_gateway: Optional[Any] = None,
        caller_provider: Optional[Any] = None,
        caller_username: str = "",
        on_caller_alert: Optional[Callable[[str, str], None]] = None,
        even_troops: bool = False,
        scan_full_map: bool = False,
        world_map_index: Optional[WorldMapIndex] = None,
        extra_origins: Optional[list[tuple[int, int]]] = None,
        on_map_index_progress: Optional[Callable[[dict], None]] = None,
        dest_rotator: Optional[DestTileRotator] = None,
    ):
        self.ctx = ctx
        self.generals = generals
        self.origin = origin
        self.radius = radius
        self.skip_capital_radius = skip_capital_radius
        self.city_id = city_id or 0
        if target_types:
            self.target_types = list(target_types)
        else:
            self.target_types = [target_type]
        self._current_type_idx = 0
        self.target_type = self.target_types[0]
        self.soldier_type = soldier_type
        self.refill_amount = refill_amount
        self.auto_recover = auto_recover
        self.sleep_fn = sleep_fn
        self.check_idle = check_idle
        self.combat_config = combat_config
        self.stop_event = stop_event
        self.on_battle_found = on_battle_found
        self.on_battle_state = on_battle_state
        self.target_army = target_army
        self.auto_recruit = auto_recruit
        self.auto_morale = auto_morale
        self.min_morale = min_morale
        self.provisioner = provisioner or ArmyProvisioner(ctx.gateway, sleep_fn=sleep_fn)
        self.auto_swap_tactician = bool(auto_swap_tactician)
        self.min_tactician_stamina = max(0.0, min(100.0, float(min_tactician_stamina)))
        self.return_threshold = max(0, int(return_threshold))
        self.caller_gateway = caller_gateway
        self.caller_provider = caller_provider
        self.caller_username = (caller_username or "").strip()
        self.on_caller_alert = on_caller_alert
        self.even_troops = bool(even_troops)
        self.scan_full_map = bool(scan_full_map)
        self.world_map_index = world_map_index
        self.extra_origins = list(extra_origins) if extra_origins else []
        self.on_map_index_progress = on_map_index_progress
        self.dest_rotator = dest_rotator if dest_rotator is not None else DestTileRotator()
        self._helper_origins: Optional[list[tuple[int, int]]] = None

        # Tự động suy ra mode từ target_type nếu mode chưa được chỉ định
        if mode:
            self.mode = mode
        elif self.target_type == VONG_LINH:
            self.mode = "vong_linh"
        else:
            self.mode = "dan"

        self.validate_caller_config()

    def has_helper_caller(self) -> bool:
        return self.caller_gateway is not None or self.caller_provider is not None

    def validate_caller_config(self) -> None:
        if self.has_helper_caller() and any(self._is_vong_linh(t) for t in self.target_types):
            raise ValueError(
                "Chế độ Tài Khoản Gọi Hộ chỉ hỗ trợ Man Thường (Cấp 1–10), không hỗ trợ Vong Linh (301)."
            )

    def close(self) -> None:
        if self.caller_provider is not None:
            close_fn = getattr(self.caller_provider, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    def _resolve_caller_gateway(self) -> tuple[Any, bool, str]:
        if self.caller_gateway is not None:
            label = self.caller_username or "Tài khoản gọi hộ"
            return self.caller_gateway, True, label
        if self.caller_provider is not None:
            gw = self.caller_provider.acquire_gateway()
            label = (
                self.caller_username
                or getattr(self.caller_provider, "username", "")
                or "Tài khoản gọi hộ"
            )
            return gw, True, label
        return self.ctx.gateway, False, ""

    def _emit_caller_alert(self, alert_type: str, msg: str) -> None:
        if self.on_caller_alert:
            try:
                self.on_caller_alert(alert_type, msg)
            except Exception:
                pass

    @property
    def origin_id(self) -> int:
        return int(self.city_id or 0)

    def _invalidate_map_cache(self) -> None:
        invalidate = getattr(self.ctx.gateway, "invalidate_map_cache", None)
        if callable(invalidate):
            invalidate()

    def _release_lock(self, target_id: int) -> None:
        release_fn = getattr(self.ctx.locks, "release", None)
        if callable(release_fn):
            release_fn(target_id, owner=self.origin_id)

    def _find_nearest_uncached(
        self,
        scan_radius: int,
        target_types: list[int],
        origin: Optional[tuple[int, int]] = None,
    ) -> Optional[Target]:
        ox, oy = origin if origin is not None else self.origin
        try:
            return self.ctx.scanner.find_nearest(
                ox,
                oy,
                scan_radius,
                target_types,
                skip_capital_radius=self.skip_capital_radius,
                owner_id=self.origin_id,
                use_cache=False,
            )
        except TypeError:
            return self.ctx.scanner.find_nearest(
                ox,
                oy,
                scan_radius,
                target_types,
                skip_capital_radius=self.skip_capital_radius,
                owner_id=self.origin_id,
            )

    def _is_vong_linh(self, t_type: int) -> bool:
        return t_type == VONG_LINH or (self.mode == "vong_linh" and len(self.target_types) == 1)

    @staticmethod
    def _get_vong_linh_payload() -> dict:
        return {
            "type": "33",
            "param1": str(VONG_LINH_TALISMAN_ID),
            "param2": "0",
            "paytype": "1",
            "_": "",
        }

    @staticmethod
    def _get_pull_man_payload(target_id: int, dest_mid: int) -> dict:
        return {
            "type": "63",
            "param1": str(target_id),
            "param2": str(dest_mid),
            "paytype": "1",
            "_": "",
        }

    def _find_empty_mids_near_origin(self, max_dist: int = 5) -> list[int]:
        """Tìm danh sách MID ô đất trống (tile_type=1, owner=0, chưa có Man/thành) sát thành nhất."""
        try:
            return self.ctx.scanner.find_empty_mids_near(
                *self.origin,
                max_dist=max_dist,
                skip_capital_radius=self.skip_capital_radius,
            )
        except TypeError:
            return self.ctx.scanner.find_empty_mids_near(*self.origin, max_dist=max_dist)

    def _get_helper_city_origins(self) -> list[tuple[int, int]]:
        """Lấy và cache tọa độ thành đầu tiên của Tài Khoản Gọi Hộ (City.ashx?id=7 -> Common.ashx?id=32)."""
        if self._helper_origins is not None:
            return self._helper_origins
        origins: list[tuple[int, int]] = []
        caller_gw, is_helper, _ = self._resolve_caller_gateway()
        call_fn = getattr(caller_gw, "call", None)
        if not is_helper or not callable(call_fn):
            self._helper_origins = origins
            return origins

        # 1. Thử City.ashx?id=7 (danh sách thành & doanh trại kèm tọa độ)
        try:
            resp_c7 = call_fn("City.ashx", 7, {"_": ""}) or {}
        except Exception:
            resp_c7 = {}
        infos = (resp_c7.get("infos") or resp_c7.get("citys", [])) if isinstance(resp_c7, dict) else []
        if isinstance(infos, list):
            for item in infos:
                if not isinstance(item, (list, tuple)) or len(item) <= 7:
                    continue
                try:
                    cid = int(item[1])
                    px = int(item[4])
                    py = int(item[5])
                    ctype_val = int(item[8]) if len(item) > 8 else 1
                except (TypeError, ValueError):
                    continue
                if cid > 0 and ctype_val in (1, 2, 3, 4) and (px, py) != (0, 0) and (px, py) != self.origin:
                    origins.append((px, py))
                    break

        # 2. Fallback Common.ashx?id=32 (type=2)
        if not origins:
            try:
                resp_c32 = call_fn("Common.ashx", 32, {"type": "2"}) or {}
            except Exception:
                resp_c32 = {}
            entries = resp_c32.get("list", []) if isinstance(resp_c32, dict) else []
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, (list, tuple)) or len(entry) < 4:
                        continue
                    try:
                        cid = int(entry[0])
                        px = int(entry[2])
                        py = int(entry[3])
                    except (TypeError, ValueError):
                        continue
                    if cid > 0 and (px, py) != (0, 0) and (px, py) != self.origin:
                        origins.append((px, py))
                        break

        self._helper_origins = origins
        return origins

    def _resolve_world_map_index(self) -> Optional[WorldMapIndex]:
        if self.world_map_index is not None:
            return self.world_map_index
        server_id = getattr(self.ctx.gateway, "server_id", 0) or 0
        if int(server_id) > 0:
            return get_world_map_index(int(server_id))
        return None

    def _find_pullable_man(self, curr_type: int) -> Optional[Target]:
        """Quét tìm Man Thường (toàn bản đồ qua Chỉ Mục hoặc quét cục bộ quanh Thành/Acc gọi hộ)."""
        if self.scan_full_map:
            index = self._resolve_world_map_index()
            if index is not None:
                seed_origins: list[tuple[int, int]] = []
                if self.origin:
                    seed_origins.append(self.origin)
                for eo in self.extra_origins:
                    if eo and eo != (0, 0):
                        seed_origins.append(eo)
                if self.has_helper_caller():
                    seed_origins.extend(self._get_helper_city_origins())
                workers = max(1, int(getattr(self.ctx.scanner, "workers", 3) or 3))
                return index.find_target(
                    self.ctx.gateway,
                    self.ctx.locks,
                    curr_type,
                    owner_id=self.origin_id,
                    seed_origins=seed_origins,
                    origin=self.origin,
                    workers=workers,
                    stop_event=self.stop_event,
                    sleep_fn=self.sleep_fn,
                    notify=self.ctx.notify,
                    on_progress=self.on_map_index_progress,
                )

        for scan_radius in sorted({25, 50, max(25, self.radius)}):
            target = self._find_nearest_uncached(scan_radius, [curr_type])
            if target is not None:
                return target
        if self.has_helper_caller():
            for h_origin in self._get_helper_city_origins():
                target = self._find_nearest_uncached(50, [curr_type], origin=h_origin)
                if target is not None:
                    return target
        return None

    def _scan_with_retry(self, curr_type: int, scan_radius: Optional[int] = None) -> Optional[Target]:
        """Quét tìm mục tiêu vừa gọi quanh thành, thử lại với trễ và mở rộng bán kính nếu là Vong Linh."""
        is_vl = self._is_vong_linh(curr_type)
        base_radius = scan_radius if scan_radius is not None else self.radius
        effective_radius = max(base_radius, VONG_LINH_NEAR_RADIUS) if is_vl else base_radius
        for attempt in range(3):
            if attempt > 0:
                self.sleep_fn(1.5)
            r = base_radius if (attempt == 0 and not is_vl) else effective_radius
            target = self._find_nearest_uncached(r, [curr_type])
            if target is not None:
                return target
        return None

    def _notify_call_error(
        self,
        ret_call: int,
        curr_type: int,
        target_id: Optional[int] = None,
        caller_label: str = "",
    ) -> str:
        is_vl = self._is_vong_linh(curr_type)
        tid_label = f" ID {target_id}" if target_id is not None else ""
        caller_prefix = f"[{caller_label}] " if caller_label else ""
        if ret_call == 236:
            msg = (
                "⚠️ Gọi Vong Linh thất bại: Máy chủ chưa mở sự kiện Vong Linh (mã lỗi 236: Hiện không có hoạt động liên quan)."
                if is_vl
                else f"⚠️ {caller_prefix}Gọi mục tiêu {curr_type} thất bại: Sự kiện chưa mở (mã lỗi 236)."
            )
        elif ret_call == 90:
            msg = (
                "❌ Hết Bùa Vong Linh (Vong Linh Lệnh) trong túi đồ (mã lỗi 90)!"
                if is_vl
                else (
                    f"❌ Tài Khoản Gọi Hộ '{caller_label}' đã hết đạo cụ gọi mục tiêu {curr_type} trong túi đồ (mã lỗi 90)!"
                    if caller_label
                    else f"❌ Hết đạo cụ gọi mục tiêu {curr_type} trong túi đồ (mã lỗi 90)!"
                )
            )
        else:
            templates = {
                208: f"⚠️ {caller_prefix}Đạo quân Thất Man{tid_label} (loại {curr_type}) không tồn tại hoặc đã bị tiêu diệt (mã lỗi: 208).",
                209: f"⚠️ {caller_prefix}Đạo quân Thất Man{tid_label} (loại {curr_type}) đang đóng băng di chuyển hoặc đang giao chiến, không thể kéo về thành (mã lỗi: 209).",
                39: f"⚠️ {caller_prefix}Vị trí quanh thành đang bị chiếm dụng (mã lỗi 39) khi gọi mục tiêu {curr_type}.",
            }
            msg = templates.get(ret_call, f"⚠️ {caller_prefix}Gọi mục tiêu {curr_type} thất bại (mã lỗi: {ret_call}).")
        if self.ctx.notify:
            self.ctx.notify(msg)
        return msg

    def _finish_call_and_locate(
        self,
        idx: int,
        curr_type: int,
        total_types: int,
        resp_call: dict,
        verify_radius: Optional[int] = None,
        source_target: Optional[Target] = None,
        caller_label: str = "",
    ) -> tuple[Optional[Target], Optional[str]]:
        """Xác nhận vị trí mục tiêu quanh thành, làm mới cache bản đồ khi cần và cập nhật vòng xoay."""
        if "new_target_id" in resp_call:
            x, y = coords_from_mid(int(resp_call["new_target_mid"]))
            new_tid = int(resp_call["new_target_id"])
            if verify_radius is not None and math.hypot(x - self.origin[0], y - self.origin[1]) > verify_radius:
                if source_target is not None:
                    self._release_lock(source_target.target_id)
                if self.ctx.notify:
                    self.ctx.notify(f"⚠️ Đã kéo mục tiêu {curr_type} nhưng tọa độ ({x}, {y}) chưa nằm sát thành.")
                return None, "target_not_found_after_call"
            if source_target is not None and new_tid != source_target.target_id:
                self._release_lock(source_target.target_id)
            target = Target(x, y, new_tid, int(resp_call.get("new_target_type", curr_type)))
        else:
            self._invalidate_map_cache()
            target = self._scan_with_retry(curr_type, scan_radius=verify_radius)
            if target is None or (verify_radius is not None and math.hypot(target.x - self.origin[0], target.y - self.origin[1]) > verify_radius):
                if target is not None:
                    self._release_lock(target.target_id)
                if source_target is not None:
                    self._release_lock(source_target.target_id)
                if self.ctx.notify:
                    self.ctx.notify(f"⚠️ Đã kích hoạt gọi mục tiêu {curr_type} nhưng chưa định vị được sát thành trên bản đồ.")
                return None, "target_not_found_after_call"
            if source_target is not None and target.target_id != source_target.target_id:
                self._release_lock(source_target.target_id)

        self._current_type_idx = (idx + 1) % total_types
        self.target_type = curr_type
        if source_target is not None and self.ctx.notify:
            prefix = f"[{caller_label}] " if caller_label else ""
            self.ctx.notify(
                f"📣 {prefix}Đã kéo mục tiêu {curr_type} (ID {target.target_id}) từ ({source_target.x}, {source_target.y}) về sát thành ({target.x}, {target.y})."
            )
        return target, None

    def _call_vong_linh(self, idx: int, curr_type: int, total_types: int) -> tuple[Optional[Target], Optional[str]]:
        """Gọi Vong Linh bằng Bùa Vong Linh (type=33)."""
        resp_call = self.ctx.gateway.call("OPT.ashx", 69, self._get_vong_linh_payload()) or {}
        ret_call = resp_call.get("ret", RET_OK)
        if ret_call == 110 or ret_call == RET_CAPTCHA_REQUIRED:
            raise CaptchaRequired()
        if ret_call == 209:
            if self.ctx.notify:
                self.ctx.notify(f"⚠️ Mục tiêu {curr_type} đang bận hoặc đã tồn tại, tiến hành quét tìm...")
            return self._finish_call_and_locate(idx, curr_type, total_types, {})
        if ret_call != RET_OK:
            self._notify_call_error(ret_call, curr_type)
            return None, f"call_failed:{ret_call}"
        return self._finish_call_and_locate(idx, curr_type, total_types, resp_call)

    def _pull_man_to_city(self, idx: int, curr_type: int, total_types: int) -> tuple[Optional[Target], Optional[str]]:
        """Dùng Man Tộc Lệnh (type=63) kéo đạo quân Thất Man đang có về ô trống sát thành và xác nhận vị trí."""
        if self.ctx.notify:
            self.ctx.notify(f"🔍 Đang tìm Man cấp {curr_type} trên bản đồ để kéo về gần thành...")

        empty_mids: Optional[list[int]] = None
        occupied_in_turn: set[int] = set()
        last_ret: Optional[int] = None
        max_attempts = 8 if self.scan_full_map else 3
        for _ in range(max_attempts):
            if self.stop_event is not None and self.stop_event.is_set():
                return None, "stopped"
            try:
                source_target = self._find_pullable_man(curr_type)
            except HelperCallerLoginError as exc:
                msg = f"❌ Tài Khoản Gọi Hộ đăng nhập thất bại: {exc}"
                if self.ctx.notify:
                    self.ctx.notify(msg)
                self._emit_caller_alert("login_failed", msg)
                return None, "caller_login_failed"

            if source_target is None:
                if self.stop_event is not None and self.stop_event.is_set():
                    return None, "stopped"
                if last_ret is not None:
                    return None, f"call_failed:{last_ret}"
                if self.ctx.notify:
                    self.ctx.notify(
                        f"⚠️ Không tìm thấy Man cấp {curr_type} nào còn trống để kéo về sát thành."
                    )
                return None, "no_target"

            self.ctx.locks.try_lock(source_target.target_id, LockReason.CLAIMED, owner=self.origin_id)
            try:
                if empty_mids is None:
                    empty_mids = self._find_empty_mids_near_origin()
                available_mids = [m for m in empty_mids if m not in occupied_in_turn]
                if not available_mids:
                    self._release_lock(source_target.target_id)
                    if self.ctx.notify:
                        self.ctx.notify(
                            f"⚠️ Không tìm thấy ô đất trống sát thành để kéo mục tiêu {curr_type} (ID {source_target.target_id})."
                        )
                    return None, "call_failed:39"

                try:
                    caller_gw, is_helper, caller_label = self._resolve_caller_gateway()
                except HelperCallerLoginError as exc:
                    self._release_lock(source_target.target_id)
                    msg = f"❌ Tài Khoản Gọi Hộ đăng nhập thất bại: {exc}"
                    if self.ctx.notify:
                        self.ctx.notify(msg)
                    self._emit_caller_alert("login_failed", msg)
                    return None, "caller_login_failed"

                ordered_mids, primary_pool = self.dest_rotator.order_candidates(
                    self.city_id, self.origin, available_mids
                )
                resp_call: dict = {}
                ret_call = RET_OK
                chosen_mid: Optional[int] = None
                for dest_mid in ordered_mids:
                    call_payload = self._get_pull_man_payload(source_target.target_id, dest_mid)
                    resp_call = caller_gw.call("OPT.ashx", 69, call_payload) or {}
                    ret_call = resp_call.get("ret", RET_OK)
                    if ret_call == 110 or ret_call == RET_CAPTCHA_REQUIRED:
                        if is_helper:
                            self._release_lock(source_target.target_id)
                            msg = f"⚠️ Tài Khoản Gọi Hộ '{caller_label}' gặp Captcha (mã {ret_call})! Dừng Gọi Man."
                            if self.ctx.notify:
                                self.ctx.notify(msg)
                            self._emit_caller_alert("captcha", msg)
                            return None, "caller_captcha"
                        raise CaptchaRequired()
                    if ret_call == 39:
                        occupied_in_turn.add(dest_mid)
                        continue
                    chosen_mid = dest_mid
                    break
            except BaseException:
                self._release_lock(source_target.target_id)
                raise

            if ret_call in (208, 209):
                # Đánh dấu tạm khóa Man đã mất hoặc đang đóng băng để lần quét kế tiếp không chọn lặp lại
                self.ctx.locks.mark(source_target.target_id, LockReason.TAKEN_BY_OTHER, owner=-1)
                if self.scan_full_map:
                    idx_obj = self._resolve_world_map_index()
                    if idx_obj is not None:
                        idx_obj.remove_pooled_target(source_target.target_id)
                self._notify_call_error(
                    ret_call,
                    curr_type,
                    target_id=source_target.target_id,
                    caller_label=caller_label if is_helper else "",
                )
                last_ret = ret_call
                continue

            if ret_call != RET_OK:
                self._release_lock(source_target.target_id)
                msg = self._notify_call_error(
                    ret_call,
                    curr_type,
                    target_id=source_target.target_id,
                    caller_label=caller_label if is_helper else "",
                )
                if is_helper and ret_call == 90:
                    self._emit_caller_alert("out_of_items", msg)
                return None, f"call_failed:{ret_call}"

            if self.scan_full_map:
                idx_obj = self._resolve_world_map_index()
                if idx_obj is not None:
                    idx_obj.remove_pooled_target(source_target.target_id)

            target, err = self._finish_call_and_locate(
                idx,
                curr_type,
                total_types,
                resp_call,
                verify_radius=NEAR_CITY_RADIUS,
                source_target=source_target,
                caller_label=caller_label if is_helper else "",
            )
            if target is not None:
                self.dest_rotator.mark_used(
                    self.city_id,
                    self.origin,
                    mid_from_coords(target.x, target.y),
                    cycle_pool=primary_pool,
                )
            elif chosen_mid is not None and "new_target_mid" not in resp_call:
                self.dest_rotator.mark_used(
                    self.city_id,
                    self.origin,
                    chosen_mid,
                    cycle_pool=primary_pool,
                )
            return target, err

        return None, f"call_failed:{last_ret}" if last_ret is not None else "no_target"

    def call_target(self) -> tuple[Optional[Target], Optional[str]]:
        """Kích hoạt API gọi Man theo đúng chế độ đã cấu hình, xoay vòng và fallback qua target_types."""
        self.validate_caller_config()
        # Chuyển focus thành nếu có city_id (chỉ trên gateway tài khoản chính, giữ nguyên City.ashx?id=50 cho S1-S57)
        if self.city_id:
            resp_move = self.ctx.gateway.call("City.ashx", 50, {"tid": str(self.city_id), "_": ""}) or {}
            ret_move = resp_move.get("ret", RET_OK)
            if ret_move == 110 or ret_move == RET_CAPTCHA_REQUIRED:
                raise CaptchaRequired()
        else:
            # Tương thích với test mock cũ
            resp_move = self.ctx.gateway.call("City.ashx", 50, {}) or {}
            ret_move = resp_move.get("ret", RET_OK)
            if ret_move == 110 or ret_move == RET_CAPTCHA_REQUIRED:
                raise CaptchaRequired()
            if "new_target_id" in resp_move:
                x, y = coords_from_mid(int(resp_move["new_target_mid"]))
                return Target(x, y, int(resp_move["new_target_id"]), int(resp_move.get("new_target_type", self.target_type))), None
            if ret_move != RET_OK:
                return None, f"call_failed:{ret_move}"

        total_types = len(self.target_types)
        start_idx = self._current_type_idx
        last_err: Optional[str] = None
        for attempt in range(total_types):
            idx = (start_idx + attempt) % total_types
            curr_type = self.target_types[idx]
            if self._is_vong_linh(curr_type):
                target, err = self._call_vong_linh(idx, curr_type, total_types)
            else:
                target, err = self._pull_man_to_city(idx, curr_type, total_types)

            if err is None and target is not None:
                return target, None
            if err in ("stopped", "call_failed:90", "call_failed:236", "caller_login_failed", "caller_captcha"):
                return None, err
            if err and (err != "no_target" or last_err is None):
                last_err = err

        return None, last_err or "no_target"

    def recover_generals(self) -> None:
        """Thực hiện chu trình hồi phục sau chiến đấu: trị thương, san đều quân và bổ sung tân binh."""
        roster = None
        if self.city_id and (
            self.even_troops
            or (self.target_army and self.target_army.total > 0 and self.auto_recruit)
        ):
            try:
                roster = fetch_roster(
                    self.ctx.gateway,
                    only_base_ids=[self.city_id],
                    include_civil=False,
                    include_cities=False,
                )
            except CaptchaRequired:
                raise
            except Exception:
                roster = None

            if roster is None or not getattr(roster, "has_reliable_armies", lambda _b: True)(self.city_id):
                if self.ctx.notify:
                    self.ctx.notify(
                        "⚠️ Không đọc được quân số từ máy chủ (Common.ashx?id=76), bỏ qua san đều/biên chế để tránh biên chế vượt định mức."
                    )
                return

        for gid in self.generals:
            self.provisioner.heal_general(self.city_id, gid)

        city_gens = (
            {g.id: g for g in roster.generals_of(self.city_id) if g.role == "vo"}
            if roster and self.city_id
            else {}
        )
        current_armies: dict[int, Optional[Army]] = (
            {gid: roster.army_of(gid) for gid in self.generals} if roster else {}
        )
        if self.even_troops and roster is not None and self.city_id:
            current_armies, _ = self.provisioner.balance_troops(
                base_id=self.city_id,
                general_ids=self.generals,
                current_armies=current_armies,
                base_gens=city_gens,
                on_log=self.ctx.notify,
            )

        comfort_attempted: set[int] = set()
        exhausted_cities: set[int] = set()
        for gid in self.generals:
            if get_morale_blocked_general(city_gens, gid) is not None:
                continue
            if self.target_army and self.target_army.total > 0 and self.auto_recruit and self.city_id:
                cur_army = current_armies.get(gid)
                self.provisioner.adjust_troops(
                    base_id=self.city_id,
                    general_id=gid,
                    current_army=cur_army,
                    target_army=self.target_army,
                    auto_recruit=True,
                    on_log=self.ctx.notify,
                    comfort_attempted=comfort_attempted,
                    exhausted_cities=exhausted_cities,
                )
            elif self.refill_amount > 0 and self.city_id:
                self.ctx.gateway.call(
                    "OPT.ashx",
                    6,
                    {
                        "lGeneralID": str(gid),
                        "lSoldierType": str(self.soldier_type),
                        "lAmount": str(self.refill_amount),
                        "tid": str(self.city_id),
                        "_": "",
                    },
                )

    def check_generals_idle(self) -> bool:
        """Kiểm tra toàn bộ võ tướng có đang rảnh rỗi (status == 0) hay không."""
        statuses = inspect_general_statuses(self.ctx.gateway, self.generals)
        if statuses is None:
            return False
        return all(statuses.get(int(gid), -1) == 0 for gid in self.generals)

    def _track_active_battle(self) -> Optional[BattleReport]:
        """Tự động dò chiến trường thế giới đang diễn ra (hoặc đang hành quân tới) và vào điều khiển."""
        engine = BattleEngine(self.ctx.gateway, config=self.combat_config)
        return engine.wait_and_track_world_battle(
            generals=self.generals,
            origin_id=int(self.city_id or 0),
            on_log=self.ctx.notify,
            on_boss_alert=self.ctx.notify,
            on_battle_found=self.on_battle_found,
            on_state=self.on_battle_state,
            stop_event=self.stop_event,
            sleep_fn=self.sleep_fn,
            config=self.combat_config,
        )

    def _check_safety_thresholds(
        self,
        roster: Any,
        added_troops: Optional[dict[int, int]] = None,
        army_overrides: Optional[dict[int, Army]] = None,
    ) -> Optional[str]:
        """Kiểm tra thể lực & quân số sau khi đã ưu tiên biên chế và luyện sĩ khí."""
        if self.return_threshold <= 0 or not self.city_id or roster is None:
            return None

        gens = {g.id: g for g in roster.generals_of(self.city_id)}
        added_map = added_troops or {}

        for gid in self.generals:
            g = gens.get(gid)
            if g and g.stamina_max > 0:
                stamina_pct = (g.stamina / g.stamina_max) * 100.0
                if stamina_pct < self.return_threshold:
                    if self.ctx.notify:
                        self.ctx.notify(
                            f"⏳ [Thể lực] Võ tướng {g.name} thể lực ({g.stamina}/{g.stamina_max} = {stamina_pct:.0f}%) "
                            f"dưới ngưỡng an toàn ({self.return_threshold}%), chờ hồi phục..."
                        )
                    return "waiting_stamina"

        if self.target_army and self.target_army.total > 0:
            if not getattr(roster, "has_reliable_armies", lambda _b: True)(self.city_id):
                if self.ctx.notify:
                    self.ctx.notify("⚠️ Không đọc được quân số từ máy chủ (Common.ashx?id=76), chờ chu kỳ sau...")
                return "waiting_troops"
            for gid in self.generals:
                g = gens.get(gid)
                if not g:
                    continue
                army = army_overrides[gid] if (army_overrides and gid in army_overrides) else roster.army_of(gid)
                if army is None:
                    return "waiting_troops"
                cur_total = army.total + added_map.get(gid, 0)
                army_pct = (cur_total / self.target_army.total) * 100.0
                if army_pct < self.return_threshold:
                    if self.ctx.notify:
                        self.ctx.notify(
                            f"⏳ [Quân lực] Võ tướng {g.name} quân số ({cur_total}/{self.target_army.total} = {army_pct:.0f}%) "
                            f"dưới ngưỡng an toàn ({self.return_threshold}%), chờ bổ sung..."
                        )
                    return "waiting_troops"

        return None

    def run_once(self) -> str:
        # 0. Kiểm tra tướng rảnh rỗi (Idle Check) nếu bật check_idle
        if self.check_idle and self.city_id:
            statuses = inspect_general_statuses(self.ctx.gateway, self.generals)
            if statuses is None:
                if self.ctx.notify:
                    self.ctx.notify("⚠️ Không đọc được trạng thái võ tướng (Common.ashx?id=32), chờ chu kỳ sau...")
                return "generals_busy"
            if any(st != 0 for st in statuses.values()):
                if any(st in WORLD_ACTIVE_STATUSES for st in statuses.values()):
                    report = self._track_active_battle()
                    if report is not None:
                        if self.auto_recover:
                            self.recover_generals()
                        return "battle_tracked"
                if self.ctx.notify:
                    self.ctx.notify("⏳ Võ tướng đang bận hoặc hành quân trên đường, chờ hồi thành...")
                return "generals_busy"

        # 1. Tự động đổi Mưu sĩ & San đều quân / Chuẩn bị quân lực / Luyện sĩ khí trước khi gọi/xuất quân
        needs_army_prep = bool(
            self.even_troops
            or (
                self.target_army is not None
                and ((self.target_army.total > 0 and self.auto_recruit) or self.auto_morale)
            )
        )
        needs_threshold_check = bool(self.return_threshold > 0 and self.city_id)
        roster = None
        added_troops: dict[int, int] = {}
        current_armies: dict[int, Optional[Army]] = {}
        troops_balanced = False
        prov_lock = getattr(getattr(self.ctx, "locks", None), "base_provision_lock", None)
        with (prov_lock(self.city_id) if (self.city_id and callable(prov_lock)) else nullcontext()):
            if self.city_id and (needs_army_prep or self.auto_swap_tactician or needs_threshold_check):
                try:
                    roster = fetch_roster(
                        self.ctx.gateway,
                        only_base_ids=[self.city_id],
                        include_civil=bool(self.auto_swap_tactician),
                        include_cities=False,
                    )
                except CaptchaRequired:
                    raise
                except Exception:
                    roster = None

                if self.auto_swap_tactician and roster is not None:
                    auto_swap_low_stamina_tacticians(
                        gateway=self.ctx.gateway,
                        roster=roster,
                        base_id=self.city_id,
                        general_ids=self.generals,
                        min_stamina_pct=self.min_tactician_stamina,
                        on_log=self.ctx.notify,
                        stop_event=self.stop_event or getattr(self.ctx, "stop_event", None),
                    )

                if needs_army_prep:
                    if roster is None or not getattr(roster, "has_reliable_armies", lambda _b: True)(self.city_id):
                        if self.ctx.notify:
                            self.ctx.notify(
                                "⚠️ Không đọc được quân số từ máy chủ (Common.ashx?id=76), bỏ qua san đều/biên chế chu kỳ này để tránh biên chế vượt định mức."
                            )
                        return "waiting_troops"
                    city_gens = (
                        {g.id: g for g in roster.generals_of(self.city_id) if g.role == "vo"}
                        if roster
                        else {}
                    )

                    # Trị thương, San đều quân & Bổ sung lính
                    for gid in self.generals:
                        self.provisioner.heal_general(self.city_id, gid)

                    current_armies = (
                        {gid: roster.army_of(gid) for gid in self.generals} if roster else {}
                    )
                    if self.even_troops and roster is not None:
                        current_armies, troops_balanced = self.provisioner.balance_troops(
                            base_id=self.city_id,
                            general_ids=self.generals,
                            current_armies=current_armies,
                            base_gens=city_gens,
                            on_log=self.ctx.notify,
                        )

                    post_armies: dict[int, Optional[Army]] = dict(current_armies)
                    troops_added = False
                    troops_shortage = False
                    recruit_blocked_by_morale: list[MoraleBlockedGeneral] = []
                    comfort_attempted: set[int] = set()
                    exhausted_cities: set[int] = set()
                    for gid in self.generals:
                        if self.auto_recruit and self.target_army and self.target_army.total > 0 and roster:
                            cur_army = current_armies.get(gid)
                            blocked_gen = get_morale_blocked_general(city_gens, gid)
                            if blocked_gen is not None:
                                if has_troop_deficit(cur_army, self.target_army):
                                    recruit_blocked_by_morale.append(blocked_gen)
                                continue
                            adj_res = self.provisioner.adjust_troops(
                                base_id=self.city_id,
                                general_id=gid,
                                current_army=cur_army,
                                target_army=self.target_army,
                                auto_recruit=True,
                                on_log=self.ctx.notify,
                                comfort_attempted=comfort_attempted,
                                exhausted_cities=exhausted_cities,
                            )
                            added_for_gid = sum(
                                diff for _, diff, succ, _ in (adj_res or []) if succ and diff > 0
                            )
                            if added_for_gid > 0:
                                added_troops[gid] = added_for_gid
                                troops_added = True
                                post_armies[gid] = apply_adjust_troops_result(cur_army, adj_res)
                            if has_population_shortage(adj_res):
                                troops_shortage = True

                    # Luyện sĩ khí đồng loạt về 100 và mở cổng xuất quân theo Sĩ Khí Tối Thiểu (ADR-0058)
                    if self.auto_morale and city_gens:
                        trainer = MoraleTrainer(self.ctx.gateway)
                        ready, wait_reasons = trainer.adjust_squad_morale(
                            base_id=self.city_id,
                            general_ids=self.generals,
                            target_morale=self.min_morale,
                            base_gens=city_gens,
                            on_notify=self.ctx.notify,
                            stop_event=self.stop_event or getattr(self.ctx, "stop_event", None),
                            refresh_from_server=troops_added or troops_balanced,
                        )
                        if not ready:
                            return "waiting_morale"

                        blocked_prep_status = check_morale_blocked_troop_prep(
                            self.generals,
                            post_armies,
                            city_gens,
                            recruit_blocked_by_morale,
                            self.even_troops,
                            action_label="gọi/xuất quân",
                            on_log=self.ctx.notify,
                        )
                        if blocked_prep_status is not None:
                            return blocked_prep_status

                    if self.auto_recruit and troops_shortage:
                        if self.ctx.notify:
                            self.ctx.notify(
                                "⏳ [Biên chế từng phần] Chưa đủ Định Mức Biên Chế do thiếu dân/tân binh, "
                                "chờ hồi Tăng Nhân Khẩu để bổ sung tiếp trước khi gọi/xuất quân..."
                            )
                        return "waiting_troops"

        # 1.5. Kiểm tra ngưỡng an toàn thể lực / quân lực SAU khi biên chế và luyện sĩ khí
        threshold_wait = self._check_safety_thresholds(
            roster,
            added_troops,
            army_overrides=current_armies if troops_balanced else None,
        )
        if threshold_wait is not None:
            return threshold_wait

        # 2. Chỉ đánh trực tiếp nếu đã có mục tiêu nằm sát thành; nếu ở xa phải gọi/kéo về trước
        target = self._find_existing_near_target()
        if target is not None:
            result = self._attack_and_recover(target)
            if result == "attacked" and not self._is_vong_linh(target.man_type):
                self.dest_rotator.note_recent(
                    self.city_id,
                    self.origin,
                    mid_from_coords(target.x, target.y),
                )
            return result

        # 3. Không có mục tiêu sẵn có -> Kích hoạt gọi/kéo mới
        target, err = self.call_target()
        if err is not None:
            return err
        if target is None:
            return "no_target"

        result = self._attack_and_recover(target)
        return "called_and_attacked" if result == "attacked" else result

    def _find_existing_near_target(self) -> Optional[Target]:
        """Chỉ nhận mục tiêu có sẵn nếu nó thực sự nằm sát thành (không hành quân xa)."""
        all_vong_linh = all(self._is_vong_linh(t) for t in self.target_types)
        scan_radius = VONG_LINH_NEAR_RADIUS if all_vong_linh else NEAR_CITY_RADIUS
        target = self.ctx.scanner.find_nearest(
            *self.origin,
            scan_radius,
            self.target_types,
            skip_capital_radius=self.skip_capital_radius,
            owner_id=self.origin_id,
        )
        if target is None:
            return None
        ox, oy = self.origin
        max_dist = VONG_LINH_NEAR_RADIUS if self._is_vong_linh(target.man_type) else NEAR_CITY_RADIUS
        if math.hypot(target.x - ox, target.y - oy) > max_dist:
            self._release_lock(target.target_id)
            return None
        return target

    def _attack_and_recover(self, target: Target) -> str:
        self.ctx.locks.try_lock(target.target_id, LockReason.CLAIMED, owner=self.origin_id)
        result = attack(
            self.ctx,
            target,
            self.generals,
            sleep_fn=self.sleep_fn,
            origin_id=self.origin_id,
        )
        if result == "taken":
            self._invalidate_map_cache()
        elif result.startswith("attack_failed:"):
            self._release_lock(target.target_id)
        if result == "attacked" and self.city_id:
            self._track_active_battle()
        if self.auto_recover:
            self.recover_generals()
        return result


# Định danh chuẩn theo mô hình miền GLOSSARY
GoiMan = GoiDan

