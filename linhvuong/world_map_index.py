"""Chỉ Mục Bản Đồ Máy Chủ (`map_index_s{server_id}.json`) và Bộ Đệm Mục Tiêu Toàn Bản Đồ.

Giảm chi phí quét toàn bản đồ `[-656..656]` khi Gọi Man Thường (Cấp 1–10):
- Chia lưới theo tâm khung nhìn `13×13` (`WORLD_SCAN_STEP = 13`), phủ 100% bản đồ
  (`101 × 101 = 10.201` khung) mà không chồng lấn.
- Lập chỉ mục lũy tiến có lưu điểm dừng (`cursor`): chỉ giữ lại các khung có
  mỏ (`infos` có `tile_type != 1`), thành (`citys`) hoặc Man (`npc_tent`).
- Sau khi lập chỉ mục xong (`completed = True`), các lượt quét tiếp theo chỉ
  quét lại tập khung hoạt động theo con trỏ xoay vòng (round-robin).
- Chia sẻ Bộ Đệm Mục Tiêu (Target Pool) trong RAM theo `server_id` để mọi tài
  khoản cùng máy chủ tận dụng chung các Man Thường bắt gặp khi quét.
"""

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import math
from pathlib import Path
import threading
import time
from typing import Any, Callable, Optional, Sequence, Union

from .coords import MAP_MAX, MAP_MIN, coords_from_mid, mid_from_coords
from .paths import atomic_write_text, world_map_index_path
from .scan import Target
from .tasks.base import RET_CAPTCHA_REQUIRED, CaptchaRequired

WORLD_SCAN_STEP = 13
TARGET_POOL_TTL = 300.0
EMPTY_SWEEP_COOLDOWN = 60.0
INDEX_FLUSH_INTERVAL = 50
PROGRESS_LOG_INTERVAL = 5.0
WORLD_INDEX_VERSION = 1


@lru_cache(maxsize=8)
def build_world_grid(step: int = WORLD_SCAN_STEP) -> tuple[int, ...]:
    """Sinh danh sách `mid` tâm khung nhìn phủ 100% bản đồ, sắp xếp đồng tâm từ (0, 0)."""
    eff_step = max(1, int(step))
    half = eff_step // 2
    start = MAP_MIN + half
    axis = list(range(start, MAP_MAX + 1, eff_step))
    if not axis:
        axis = [0]
    elif axis[-1] + half < MAP_MAX:
        tail = min(MAP_MAX, max(MAP_MIN, MAP_MAX - half))
        if tail != axis[-1]:
            axis.append(tail)

    points: list[tuple[float, int, int]] = []
    for x in axis:
        for y in axis:
            points.append((math.hypot(x, y), x, y))
    points.sort(key=lambda item: (item[0], item[1], item[2]))
    return tuple(mid_from_coords(x, y) for _, x, y in points)


def snap_coords_to_chunk_mid(x: int, y: int, step: int = WORLD_SCAN_STEP) -> int:
    """Quy tọa độ `(x, y)` về `mid` tâm khung nhìn gần nhất trên lưới chuẩn."""
    eff_step = max(1, int(step))
    half = eff_step // 2
    start = MAP_MIN + half
    max_steps = max(0, (MAP_MAX - start) // eff_step)
    end = start + max_steps * eff_step

    idx_x = round((int(x) - start) / eff_step)
    idx_y = round((int(y) - start) / eff_step)
    cx = max(start, min(end, start + idx_x * eff_step))
    cy = max(start, min(end, start + idx_y * eff_step))
    return mid_from_coords(cx, cy)


def chunk_has_activity(data: Any) -> bool:
    """Trả về True nếu khung nhìn chứa ít nhất 1 thành, Man hoặc mỏ/ô đặc biệt (`tile_type != 1`)."""
    if not isinstance(data, dict):
        return False
    if data.get("citys") or data.get("npc_tent"):
        return True
    for row in data.get("infos") or ():
        if isinstance(row, (list, tuple)) and len(row) >= 2:
            try:
                if int(row[1]) != 1:
                    return True
            except (TypeError, ValueError):
                continue
    return False


def extract_wild_man_targets(data: Any) -> list[Target]:
    """Trích xuất toàn bộ Man Thường (Cấp 1–10) trong phản hồi `Map.ashx?id=6`."""
    if not isinstance(data, dict):
        return []
    targets: list[Target] = []
    for npc in data.get("npc_tent") or ():
        if not isinstance(npc, (list, tuple)) or len(npc) < 3:
            continue
        try:
            target_id = int(npc[0])
            man_type = int(npc[1])
            m_mid = int(npc[2])
        except (TypeError, ValueError):
            continue
        if 1 <= man_type <= 10:
            tx, ty = coords_from_mid(m_mid)
            targets.append(Target(tx, ty, target_id, man_type))
    return targets


def _check_map_captcha(data: Any) -> None:
    if isinstance(data, dict):
        ret = data.get("ret", 0)
        if ret in (110, RET_CAPTCHA_REQUIRED):
            raise CaptchaRequired()


def _wait_delay(delay: float, stop_event: Optional[Any], sleep_fn: Callable[[float], None]) -> bool:
    if delay <= 0:
        return bool(stop_event and stop_event.is_set())
    if stop_event is not None and sleep_fn is time.sleep and callable(getattr(stop_event, "wait", None)):
        return bool(stop_event.wait(delay))
    sleep_fn(delay)
    return bool(stop_event and stop_event.is_set())


def _call_map_view(gateway: Any, mid: int, cache_ttl: float = 4.0) -> Optional[dict]:
    if cache_ttl > 0:
        try:
            return gateway.map_view(mid, cache_ttl=cache_ttl)
        except TypeError:
            return gateway.map_view(mid)
    return gateway.map_view(mid)


class WorldMapIndex:
    """Quản lý Chỉ Mục Bản Đồ Máy Chủ bền vững và Bộ Đệm Mục Tiêu trong RAM."""

    def __init__(
        self,
        server_id: int,
        index_path: Path,
        step: int = WORLD_SCAN_STEP,
        pool_ttl: float = TARGET_POOL_TTL,
        empty_sweep_cooldown: float = EMPTY_SWEEP_COOLDOWN,
        clock: Callable[[], float] = time.monotonic,
        grid: Optional[Sequence[int]] = None,
    ):
        self.server_id = int(server_id)
        self.index_path = Path(index_path)
        self.step = max(1, int(step))
        self.pool_ttl = max(1.0, float(pool_ttl))
        self.empty_sweep_cooldown = max(0.0, float(empty_sweep_cooldown))
        self._clock = clock
        self._grid: tuple[int, ...] = tuple(int(m) for m in grid) if grid is not None else build_world_grid(self.step)

        self._lock = threading.RLock()
        self.cursor: int = 0
        self.completed: bool = False
        self.active_mids: list[int] = []
        self._active_mid_set: set[int] = set()
        self.updated_at: float = 0.0
        self.scan_cursor: int = 0
        self._dirty: bool = False

        self._pool: dict[int, dict[int, tuple[float, Target]]] = {}
        self._empty_until: dict[int, float] = {}
        self._last_cooldown_log: dict[int, float] = {}

        self.load()

    def load(self) -> None:
        """Nạp chỉ mục từ đĩa nếu tệp hợp lệ; giữ nguyên trạng thái trống nếu chưa tồn tại hoặc hỏng."""
        with self._lock:
            if not self.index_path.exists():
                return
            try:
                raw = self.index_path.read_text(encoding="utf-8")
                payload = json.loads(raw)
            except Exception:
                return
            if not isinstance(payload, dict):
                return
            if int(payload.get("version", 0) or 0) != WORLD_INDEX_VERSION:
                return
            if int(payload.get("server_id", 0) or 0) != self.server_id:
                return
            if int(payload.get("step", 0) or 0) != self.step:
                return

            raw_mids = payload.get("active_mids") or []
            seen: set[int] = set()
            mids: list[int] = []
            if isinstance(raw_mids, list):
                for item in raw_mids:
                    try:
                        m = int(item)
                    except (TypeError, ValueError):
                        continue
                    if m not in seen:
                        seen.add(m)
                        mids.append(m)

            total = len(self._grid)
            try:
                cur = int(payload.get("cursor", 0) or 0)
            except (TypeError, ValueError):
                cur = 0
            cur = max(0, min(cur, total))
            completed = bool(payload.get("completed", False)) or (total > 0 and cur >= total)

            self.active_mids = mids
            self._active_mid_set = seen
            self.cursor = cur
            self.completed = completed
            try:
                self.updated_at = float(payload.get("updated_at", 0.0) or 0.0)
            except (TypeError, ValueError):
                self.updated_at = 0.0
            self._dirty = False

    def save(self) -> None:
        """Ghi nguyên tử chỉ mục hiện tại xuống đĩa."""
        with self._lock:
            self.updated_at = time.time()
            payload = {
                "version": WORLD_INDEX_VERSION,
                "server_id": self.server_id,
                "step": self.step,
                "cursor": self.cursor,
                "completed": self.completed,
                "active_mids": list(self.active_mids),
                "updated_at": self.updated_at,
            }
            content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            atomic_write_text(self.index_path, content)
            self._dirty = False

    def reset(self) -> dict:
        """Xóa sạch chỉ mục trên RAM và đĩa để lập lại từ đầu."""
        with self._lock:
            self.cursor = 0
            self.completed = False
            self.active_mids = []
            self._active_mid_set = set()
            self.updated_at = 0.0
            self.scan_cursor = 0
            self._dirty = False
            self._pool.clear()
            self._empty_until.clear()
            self._last_cooldown_log.clear()
            if self.index_path.exists():
                try:
                    self.index_path.unlink()
                except OSError:
                    self.save()
            return self.status_dict()

    def status_dict(self) -> dict:
        """Ảnh chụp trạng thái hiện tại để hiển thị lên Desktop/Web UI."""
        with self._lock:
            now = self._clock()
            pooled_count = 0
            for bucket in self._pool.values():
                for ts, _ in bucket.values():
                    if (now - ts) < self.pool_ttl:
                        pooled_count += 1
            return {
                "server_id": self.server_id,
                "completed": self.completed,
                "cursor": self.cursor,
                "total_chunks": len(self._grid),
                "active_chunks": len(self.active_mids),
                "pooled_targets": pooled_count,
                "updated_at": self.updated_at,
            }

    def observe_chunk(self, chunk_mid: int, data: Any, *, snap: bool = False) -> list[Target]:
        """Ghi nhận Man Thường vào Bộ Đệm và đánh dấu khung có mỏ/thành vào chỉ mục."""
        _check_map_captcha(data)
        targets = extract_wild_man_targets(data)
        has_act = chunk_has_activity(data)
        now = self._clock()

        with self._lock:
            for t in targets:
                bucket = self._pool.setdefault(t.man_type, {})
                bucket[t.target_id] = (now, t)
                self._empty_until.pop(t.man_type, None)

            if has_act:
                if snap:
                    tx, ty = coords_from_mid(int(chunk_mid))
                    canon_mid = snap_coords_to_chunk_mid(tx, ty, step=self.step)
                else:
                    canon_mid = int(chunk_mid)
                if canon_mid not in self._active_mid_set:
                    self._active_mid_set.add(canon_mid)
                    self.active_mids.append(canon_mid)
                    self._dirty = True
        return targets

    def pop_pooled_target(
        self,
        man_type: int,
        locks: Any = None,
        *,
        exclude_near: Optional[tuple[int, int, float]] = None,
    ) -> Optional[Target]:
        """Lấy 1 Man Thường hợp lệ còn hạn trong Bộ Đệm RAM và xóa khỏi hàng chờ."""
        now = self._clock()
        mtype = int(man_type)
        with self._lock:
            bucket = self._pool.get(mtype)
            if not bucket:
                return None
            expired = [tid for tid, (ts, _) in bucket.items() if (now - ts) >= self.pool_ttl]
            for tid in expired:
                bucket.pop(tid, None)

            for tid in list(bucket.keys()):
                _, target = bucket[tid]
                if locks is not None and callable(getattr(locks, "is_locked", None)):
                    if locks.is_locked(tid):
                        continue
                if exclude_near is not None:
                    ox, oy, rad = exclude_near
                    if math.hypot(target.x - ox, target.y - oy) <= rad:
                        continue
                bucket.pop(tid, None)
                return target
        return None

    def remove_pooled_target(self, target_id: int) -> None:
        """Xóa một `target_id` khỏi Bộ Đệm Mục Tiêu trên mọi loại Man."""
        tid = int(target_id)
        with self._lock:
            for bucket in self._pool.values():
                bucket.pop(tid, None)

    def is_empty_sweep_cooling_down(self, man_type: int) -> float:
        """Trả về số giây nghỉ còn lại sau một vòng quét trọn bản đồ không có mục tiêu."""
        now = self._clock()
        with self._lock:
            deadline = self._empty_until.get(int(man_type), 0.0)
            rem = deadline - now
            if rem <= 0:
                self._empty_until.pop(int(man_type), None)
                return 0.0
            return rem

    def mark_empty_sweep(self, man_type: int) -> None:
        """Đặt mốc nghỉ chống spam sau khi đã quét trọn vòng mà không có Man phù hợp."""
        if self.empty_sweep_cooldown <= 0:
            return
        with self._lock:
            self._empty_until[int(man_type)] = self._clock() + self.empty_sweep_cooldown

    def _fetch_batch(
        self,
        gateway: Any,
        batch_mids: list[int],
        workers: int,
        stop_event: Optional[Any],
    ) -> list[tuple[int, Optional[dict]]]:
        def _fetch_one(mid: int) -> tuple[int, Optional[dict]]:
            if stop_event is not None and stop_event.is_set():
                return mid, None
            data = _call_map_view(gateway, mid, cache_ttl=0.0)
            return mid, data

        if workers <= 1 or len(batch_mids) <= 1:
            return [_fetch_one(m) for m in batch_mids]

        with ThreadPoolExecutor(max_workers=min(workers, len(batch_mids))) as executor:
            return list(executor.map(_fetch_one, batch_mids))

    def _emit_progress(
        self,
        notify: Optional[Callable[[str], None]],
        on_progress: Optional[Callable[[dict], None]],
        msg: Optional[str] = None,
    ) -> None:
        if msg and notify:
            try:
                notify(msg)
            except Exception:
                pass
        if on_progress:
            try:
                on_progress(self.status_dict())
            except Exception:
                pass

    def find_target(
        self,
        gateway: Any,
        locks: Any,
        man_type: int,
        *,
        owner_id: int = 0,
        seed_origins: Optional[list[tuple[int, int]]] = None,
        origin: Optional[tuple[int, int]] = None,
        exclude_near_radius: float = 0.0,
        workers: int = 3,
        delay: float = 0.05,
        stop_event: Optional[Any] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        notify: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[dict], None]] = None,
    ) -> Optional[Target]:
        """Tìm 1 Man Thường (`man_type`) trên toàn bản đồ: ưu tiên Bộ Đệm -> điểm gốc -> Chỉ Mục."""
        del owner_id  # giữ tham số đối xứng giao diện mở rộng
        mtype = int(man_type)
        exclude_near = (
            (int(origin[0]), int(origin[1]), float(exclude_near_radius))
            if origin is not None and exclude_near_radius > 0
            else None
        )

        # 1. Lấy ngay từ Bộ Đệm Mục Tiêu dùng chung nếu có
        pooled = self.pop_pooled_target(mtype, locks, exclude_near=exclude_near)
        if pooled is not None:
            return pooled

        # 2. Nếu vừa quét trọn vòng mà không có Man loại này -> chờ hết cooldown chống spam
        rem = self.is_empty_sweep_cooling_down(mtype)
        if rem > 0:
            now = self._clock()
            with self._lock:
                last_log = self._last_cooldown_log.get(mtype, -1e9)
                should_log = (now - last_log) >= min(15.0, max(5.0, self.empty_sweep_cooldown / 4.0))
                if should_log:
                    self._last_cooldown_log[mtype] = now
            if should_log and notify:
                notify(
                    f"⏳ Toàn bản đồ S{self.server_id} tạm hết Man cấp {mtype}, "
                    f"chờ {int(math.ceil(rem))}s trước vòng quét mới..."
                )
            return None

        visited_mids: set[int] = set()
        had_fetch_failure = False
        consec_failed_batches = 0

        # 3. Quét nhanh các điểm neo (thành chính, căn cứ phụ, thành acc gọi hộ)
        if seed_origins:
            seed_mids: list[int] = []
            seen_seed: set[int] = set()
            for sx, sy in seed_origins:
                smid = snap_coords_to_chunk_mid(int(sx), int(sy), step=self.step)
                if smid not in seen_seed:
                    seen_seed.add(smid)
                    seed_mids.append(smid)

            for smid in seed_mids:
                if stop_event is not None and stop_event.is_set():
                    with self._lock:
                        if self._dirty:
                            self.save()
                    return None
                data = _call_map_view(gateway, smid)
                if data is None:
                    had_fetch_failure = True
                    continue
                visited_mids.add(smid)
                self.observe_chunk(smid, data, snap=False)
                hit = self.pop_pooled_target(mtype, locks, exclude_near=exclude_near)
                if hit is not None:
                    with self._lock:
                        if self._dirty:
                            self.save()
                    if on_progress:
                        self._emit_progress(None, on_progress)
                    return hit

        # 4. Quét theo Chỉ Mục Bản Đồ Máy Chủ (lập lũy tiến hoặc xoay vòng trên active_mids)
        eff_workers = max(1, int(workers))
        last_progress_at = self._clock()
        chunks_since_flush = 0

        try:
            with self._lock:
                is_completed = self.completed
                total_grid = len(self._grid)
                start_cursor = self.cursor

            if not is_completed:
                self._emit_progress(
                    notify,
                    on_progress,
                    f"🗺️ Đang lập Chỉ Mục Bản Đồ S{self.server_id} "
                    f"({start_cursor}/{total_grid} ô, đã lưu {len(self.active_mids)} ô có mỏ/thành) "
                    f"tìm Man cấp {mtype}...",
                )
                idx = start_cursor
                while idx < total_grid:
                    if stop_event is not None and stop_event.is_set():
                        return None
                    raw_batch = list(self._grid[idx : idx + eff_workers])
                    fetch_list = [m for m in raw_batch if m not in visited_mids]
                    results = self._fetch_batch(gateway, fetch_list, eff_workers, stop_event)
                    result_map: dict[int, Optional[dict]] = {}
                    batch_failed = False
                    for mid, data in results:
                        result_map[mid] = data
                        if data is None:
                            batch_failed = True
                        else:
                            visited_mids.add(mid)
                            self.observe_chunk(mid, data, snap=False)

                    completed_prefix = 0
                    for m in raw_batch:
                        if m in visited_mids or result_map.get(m) is not None:
                            completed_prefix += 1
                        else:
                            break

                    with self._lock:
                        if completed_prefix > 0:
                            idx += completed_prefix
                            self.cursor = idx
                            if self.cursor >= total_grid:
                                self.completed = True
                            self._dirty = True
                            chunks_since_flush += completed_prefix

                    hit = self.pop_pooled_target(mtype, locks, exclude_near=exclude_near)
                    if hit is not None:
                        return hit

                    if chunks_since_flush >= INDEX_FLUSH_INTERVAL:
                        self.save()
                        chunks_since_flush = 0

                    if batch_failed:
                        had_fetch_failure = True
                        consec_failed_batches += 1
                        if stop_event is not None and stop_event.is_set():
                            return None
                        if consec_failed_batches >= 3:
                            self._emit_progress(
                                notify,
                                on_progress,
                                f"⚠️ Tạm dừng quét Chỉ Mục Bản Đồ S{self.server_id} do máy chủ liên tục lỗi/giới hạn tần suất.",
                            )
                            return None
                        if _wait_delay(max(delay, 1.0), stop_event, sleep_fn):
                            return None
                        continue
                    consec_failed_batches = 0

                    now = self._clock()
                    if (now - last_progress_at) >= PROGRESS_LOG_INTERVAL:
                        last_progress_at = now
                        self._emit_progress(
                            notify,
                            on_progress,
                            f"🗺️ Tiến độ lập chỉ mục S{self.server_id}: {self.cursor}/{total_grid} ô "
                            f"({len(self.active_mids)} ô mỏ/thành)...",
                        )

                    if idx < total_grid and _wait_delay(delay, stop_event, sleep_fn):
                        return None

                # Hoàn tất lưới từ start_cursor -> cuối: nếu trước đó đã lập được active_mids ở đầu, quét nốt phần chưa thăm
                with self._lock:
                    remaining_active = [m for m in self.active_mids if m not in visited_mids]
                for i in range(0, len(remaining_active), eff_workers):
                    if stop_event is not None and stop_event.is_set():
                        return None
                    batch = remaining_active[i : i + eff_workers]
                    results = self._fetch_batch(gateway, batch, eff_workers, stop_event)
                    batch_failed = False
                    for mid, data in results:
                        if data is None:
                            batch_failed = True
                        else:
                            visited_mids.add(mid)
                            self.observe_chunk(mid, data, snap=False)
                    hit = self.pop_pooled_target(mtype, locks, exclude_near=exclude_near)
                    if hit is not None:
                        return hit
                    if batch_failed:
                        had_fetch_failure = True
                        consec_failed_batches += 1
                        if consec_failed_batches >= 3:
                            self._emit_progress(
                                notify,
                                on_progress,
                                f"⚠️ Tạm dừng quét Chỉ Mục Bản Đồ S{self.server_id} do máy chủ liên tục lỗi/giới hạn tần suất.",
                            )
                            return None
                    else:
                        consec_failed_batches = 0
                    if (i + len(batch)) < len(remaining_active) and _wait_delay(delay, stop_event, sleep_fn):
                        return None

            else:
                with self._lock:
                    active_snapshot = list(self.active_mids)
                    active_len = len(active_snapshot)
                    start_pos = (self.scan_cursor % active_len) if active_len > 0 else 0

                if active_len > 0:
                    self._emit_progress(
                        notify,
                        on_progress,
                        f"🗺️ Đang quét {active_len} ô mỏ/thành trên S{self.server_id} tìm Man cấp {mtype}...",
                    )
                    ordered = active_snapshot[start_pos:] + active_snapshot[:start_pos]
                    scanned = 0
                    for i in range(0, len(ordered), eff_workers):
                        if stop_event is not None and stop_event.is_set():
                            return None
                        raw_batch = ordered[i : i + eff_workers]
                        fetch_list = [m for m in raw_batch if m not in visited_mids]
                        results = self._fetch_batch(gateway, fetch_list, eff_workers, stop_event)
                        batch_failed = False
                        for mid, data in results:
                            if data is None:
                                batch_failed = True
                            else:
                                visited_mids.add(mid)
                                self.observe_chunk(mid, data, snap=False)

                        scanned += len(raw_batch)
                        with self._lock:
                            self.scan_cursor = (start_pos + scanned) % active_len

                        hit = self.pop_pooled_target(mtype, locks, exclude_near=exclude_near)
                        if hit is not None:
                            return hit

                        if batch_failed:
                            had_fetch_failure = True
                            consec_failed_batches += 1
                            if consec_failed_batches >= 3:
                                self._emit_progress(
                                    notify,
                                    on_progress,
                                    f"⚠️ Tạm dừng quét Chỉ Mục Bản Đồ S{self.server_id} do máy chủ liên tục lỗi/giới hạn tần suất.",
                                )
                                return None
                        else:
                            consec_failed_batches = 0

                        now = self._clock()
                        if (now - last_progress_at) >= PROGRESS_LOG_INTERVAL:
                            last_progress_at = now
                            self._emit_progress(
                                notify,
                                on_progress,
                                f"🗺️ Đang quét chỉ mục S{self.server_id}: {scanned}/{active_len} ô mỏ/thành...",
                            )

                        if scanned < len(ordered) and _wait_delay(delay, stop_event, sleep_fn):
                            return None

            # Quét trọn vòng không bị stop và không lỗi mạng/429 mà không thấy Man phù hợp -> bật cooldown 60s
            if not had_fetch_failure and not (stop_event is not None and stop_event.is_set()):
                self.mark_empty_sweep(mtype)
                if notify:
                    notify(
                        f"⚠️ Đã quét trọn Chỉ Mục Bản Đồ S{self.server_id} nhưng chưa thấy Man cấp {mtype}, "
                        f"nghỉ {int(self.empty_sweep_cooldown)}s trước vòng quét tiếp theo."
                    )
            return None
        finally:
            with self._lock:
                should_save = self._dirty
            if should_save:
                self.save()
            if on_progress:
                self._emit_progress(None, on_progress)


_INDEX_REGISTRY_LOCK = threading.Lock()
_INDEX_REGISTRY: dict[tuple[int, str], WorldMapIndex] = {}


def get_world_map_index(
    server_id: int,
    data_dir: Optional[Union[str, Path]] = None,
) -> WorldMapIndex:
    """Lấy (hoặc khởi tạo) thể hiện `WorldMapIndex` dùng chung cho `server_id`."""
    idx_path = world_map_index_path(server_id, data_dir=data_dir)
    key = (int(server_id), str(idx_path.resolve()))
    with _INDEX_REGISTRY_LOCK:
        inst = _INDEX_REGISTRY.get(key)
        if inst is None:
            inst = WorldMapIndex(server_id=int(server_id), index_path=idx_path)
            _INDEX_REGISTRY[key] = inst
        return inst


def reset_world_map_index(
    server_id: int,
    data_dir: Optional[Union[str, Path]] = None,
) -> dict:
    """Đặt lại Chỉ Mục Bản Đồ Máy Chủ của `server_id` và trả về trạng thái mới."""
    inst = get_world_map_index(server_id, data_dir=data_dir)
    return inst.reset()


def clear_world_map_index_registry() -> None:
    """Xóa registry trong RAM (phục vụ cô lập kiểm thử tự động)."""
    with _INDEX_REGISTRY_LOCK:
        _INDEX_REGISTRY.clear()
