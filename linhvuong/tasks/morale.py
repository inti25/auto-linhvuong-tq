"""Phân hệ Luyện Sĩ Khí (Morale Training) đồng thời cho tướng lĩnh đa thành."""

import logging
import threading
import time
from typing import Any, Callable, Optional

from ..gateway import GatewayClient, call_read_fn
from .base import CaptchaRequired

logger = logging.getLogger("linhvuong.tasks.morale")
MAX_MORALE = 100


def _dispatch_on_step(cb: Optional[Callable], cur: int, tgt: int, msg: str = "") -> None:
    """Gọi callback on_step linh hoạt hỗ trợ cả 2 tham số (cur, tgt) và 3 tham số (cur, tgt, msg)."""
    if not cb:
        return
    try:
        cb(cur, tgt, msg)
    except TypeError:
        try:
            cb(cur, tgt)
        except Exception:
            pass


class MoraleTrainer:
    """Điều phối và thực thi luyện sĩ khí cho tướng đơn lẻ và đồng loạt nhiều tướng theo Tick Scheduler."""

    def __init__(
        self,
        gateway: GatewayClient,
        poll_interval: float = 2.0,
        sleep_fn: Optional[Callable[[float], None]] = None,
    ):
        self.gateway = gateway
        self.poll_interval = max(0.001, poll_interval)
        self.sleep_fn = sleep_fn or getattr(gateway, "_sleep", time.sleep)

    def fetch_city_generals_morale_info(self, city_id: int) -> Optional[dict[int, tuple[int, int]]]:
        """Đọc sĩ khí và upgrading_time từ /api/city/pagemytroopslist; trả về None nếu máy chủ lỗi."""
        resp = call_read_fn(
            lambda: self.gateway.page_mytroops_list(city_id),
            validator=lambda r: isinstance(r.get("list"), list),
            sleep_fn=self.sleep_fn,
            gateway=self.gateway,
            log_label=f"GET /api/city/pagemytroopslist?cityTentId={city_id}",
        )
        if resp is None:
            return None
        result: dict[int, tuple[int, int]] = {}
        for entry in resp.get("list", []):
            if len(entry) > 2 and isinstance(entry[2], list):
                for g in entry[2]:
                    try:
                        gid = int(g[0])
                        cur_m = int(g[9]) if len(g) > 9 else 0
                        up_t = int(g[10]) if len(g) > 10 else 0
                        result[gid] = (cur_m, up_t)
                    except (ValueError, TypeError, IndexError):
                        continue
        return result

    def get_city_generals_morale_info(self, city_id: int) -> dict[int, tuple[int, int]]:
        """Lấy sĩ khí hiện tại và thời gian nâng dở (upgrading_time) cho tất cả tướng trong thành từ API 76.

        Trả về {general_id: (current_morale, upgrading_time)}.
        """
        info = self.fetch_city_generals_morale_info(city_id)
        return info if info is not None else {}

    def fetch_general_morale_info(self, city_id: int, general_id: int) -> tuple[Optional[int], int, bool]:
        """Trả về (current_morale, upgrading_time, is_reliable) từ /api/city/pagemytroopslist."""
        city_info = self.fetch_city_generals_morale_info(city_id)
        if city_info is None:
            return None, 0, False
        if general_id in city_info:
            cur_m, up_t = city_info[general_id]
            return cur_m, up_t, True
        return None, 0, True

    def get_general_morale_info(self, city_id: int, general_id: int) -> tuple[Optional[int], int]:
        """Lấy sĩ khí hiện tại và thời gian nâng sĩ khí còn lại (upgrading_time) từ API 76.

        Trả về (current_morale, upgrading_time). Nếu không tìm thấy hoặc API không trả về
        danh sách, trả về (None, 0).
        """
        cur_m, up_t, _ = self.fetch_general_morale_info(city_id, general_id)
        return cur_m, up_t

    def train_general_morale(
        self,
        city_id: int,
        general_id: int,
        current_morale: int,
        target_morale: int = 100,
        stop_event: Optional[threading.Event] = None,
        on_step: Optional[Callable[..., None]] = None,
        travel_time: float = 0.0,
    ) -> tuple[bool, int, str]:
        """Luyện sĩ khí cho một tướng đơn lẻ từ current_morale đến target_morale.

        - Tự động kiểm tra thời gian nâng dở dang (upgrading_time > 0) từ máy chủ.
        - Nếu tướng đang luyện dở, chờ cho đợt luyện hoàn tất rồi cập nhật sĩ khí thực tế.
        - Hỗ trợ travel_time > 0 cho cơ chế Xuất Quân Sớm Theo Sĩ Khí (Early March).
        - Gọi API OPT.ashx?id=47 từng nhịp tối đa 10 điểm cho đến khi chạm đích target_morale.
        - Trả về (success, final_morale, message).
        """
        if stop_event and stop_event.is_set():
            return False, current_morale, "Đã bị dừng bởi người dùng"

        target_morale = min(100, max(1, target_morale))
        curr = current_morale
        step_count = 0

        while True:
            if stop_event and stop_event.is_set():
                return False, curr, "Đã bị dừng bởi người dùng"

            # Kiểm tra trạng thái máy chủ cập nhật
            cur_m, up_t, reliable = self.fetch_general_morale_info(city_id, general_id)
            if not reliable:
                err_msg = "Không đọc được thông tin sĩ khí từ máy chủ (/api/city/pagemytroopslist)"
                _dispatch_on_step(on_step, curr, target_morale, f"❌ {err_msg}")
                return False, curr, err_msg
            if cur_m is None:
                err_msg = "Tướng chưa có quân đội trên máy chủ (/api/city/pagemytroopslist)"
                _dispatch_on_step(on_step, curr, target_morale, f"❌ {err_msg}")
                return False, curr, err_msg
            curr = cur_m

            is_ready_by_travel = (
                travel_time > 0
                and (curr + 10 >= target_morale or curr >= target_morale)
                and 0 < up_t <= travel_time
            )

            if curr >= target_morale or is_ready_by_travel:
                if curr >= target_morale:
                    msg = f"Sĩ khí đã đạt mục tiêu ({curr}/{target_morale})"
                else:
                    msg = f"Sĩ khí đang nâng ({curr} -> {min(100, curr + 10)}) còn {up_t}s <= hành quân {travel_time}s (Sẵn sàng xuất quân)"
                _dispatch_on_step(on_step, curr, target_morale, f"✅ {msg}")
                return True, curr, msg

            # 1. Trường hợp tướng đang luyện dở (upgrading_time > 0): chờ hoàn tất
            if up_t > 0:
                wait_msg = f"⏳ Chờ luyện dở (còn {up_t}s)..."
                _dispatch_on_step(on_step, curr, target_morale, wait_msg)
                wait_step = min(float(up_t), self.poll_interval)
                if self.poll_interval >= 1.0:
                    wait_step = min(float(up_t), max(self.poll_interval, min(up_t / 2.0, 30.0)))
                if stop_event:
                    if stop_event.wait(wait_step):
                        return False, curr, "Đã bị dừng bởi người dùng"
                else:
                    self.sleep_fn(wait_step)
                continue

            # 2. Khi upgrading_time == 0: gọi lệnh nâng sĩ khí tiếp theo (+10 điểm)
            add_point = min(10, target_morale - curr)

            payload = {
                "lAddPoint": str(add_point),
                "lGeneralID": str(general_id),
                "tid": str(city_id),
                "_": "",
            }
            resp = self.gateway.call("OPT.ashx", 47, payload) or {}
            ret = resp.get("ret", -1)
            if ret in (110, 73):
                raise CaptchaRequired()

            if ret == 0:
                step_count += 1
                cur_m, up_t, reliable = self.fetch_general_morale_info(city_id, general_id)
                if not reliable or cur_m is None:
                    err_msg = "Không đọc được thông tin sĩ khí từ máy chủ (/api/city/pagemytroopslist)"
                    _dispatch_on_step(on_step, curr, target_morale, f"❌ {err_msg}")
                    return False, curr, err_msg
                curr = cur_m
                is_ready_by_travel = (
                    travel_time > 0
                    and (curr + 10 >= target_morale or curr >= target_morale)
                    and 0 < up_t <= travel_time
                )
                if curr >= target_morale or is_ready_by_travel:
                    if curr >= target_morale:
                        msg = f"Đã luyện thành công sau {step_count} đợt ({curr}/{target_morale})"
                    else:
                        msg = f"Sĩ khí đang nâng ({curr} -> {min(100, curr + 10)}) còn {up_t}s <= hành quân {travel_time}s (Sẵn sàng xuất quân)"
                    _dispatch_on_step(on_step, curr, target_morale, f"✅ {msg}")
                    return True, curr, msg

                # Chờ 1 nhịp ngắn để máy chủ cập nhật timer
                wait_step = min(1.0, self.poll_interval)
                if stop_event:
                    if stop_event.wait(wait_step):
                        return False, curr, "Đã bị dừng bởi người dùng"
                else:
                    self.sleep_fn(wait_step)
            else:
                # Kiểm tra lại xem có phải do đang bận luyện dở chưa sync kịp hay không
                cur_m, up_t, reliable = self.fetch_general_morale_info(city_id, general_id)
                if reliable and up_t > 0:
                    continue

                err_msg = f"Máy chủ phản hồi mã lỗi {ret}"
                if ret == 15:
                    err_msg = "Máy chủ phản hồi mã lỗi 15: Thiếu tài nguyên (lúa/vàng)"
                logger.warning(
                    f"Luyện sĩ khí tướng {general_id} tại thành {city_id} thất bại: {err_msg}"
                )
                _dispatch_on_step(on_step, curr, target_morale, f"❌ {err_msg}")
                return False, curr, err_msg

    def train_multiple_generals(
        self,
        targets: list[dict],
        target_morale: int = 100,
        max_workers: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
        on_progress: Optional[Callable[[int, int, dict], None]] = None,
        on_step: Optional[Callable[[int, int, int, str], None]] = None,
        travel_time: float = 0.0,
    ) -> dict[int, dict]:
        """Luyện sĩ khí đồng loạt cho danh sách tướng đa thành theo cơ chế Tick Scheduler (Phương án 2).

        Không còn bị giới hạn bởi số worker threads. Toàn bộ tướng được chọn đều được kích hoạt
        nâng sĩ khí đồng thời trên máy chủ và cập nhật đếm ngược song song trong một vòng lặp chu kỳ.

        targets: list các dict: {"city_id": int, "general_id": int, "current_morale": int, "name": str}
        on_step: callback nhận (general_id, current_morale, target_morale, step_msg)
        on_progress: callback nhận (completed_count, total, result_dict)
        travel_time: thời gian hành quân dự kiến (s). Nếu > 0, hỗ trợ xuất quân sớm khi đợt nâng cuối cùng có up_t <= travel_time.
        Trả về kết quả theo từng tướng: {general_id: {"general_id": int, "city_id": int, "name": str, "success": bool, "final_morale": int, "message": str}}
        """
        if not targets:
            return {}

        target_morale = min(100, max(1, target_morale))
        total = len(targets)
        completed_count = 0

        # Khởi tạo bảng trạng thái cho từng tướng
        states: dict[int, dict] = {}
        for item in targets:
            gid = item["general_id"]
            cid = item["city_id"]
            name = item.get("name", str(gid))
            cur_m = item.get("current_morale", 0)
            states[gid] = {
                "general_id": gid,
                "city_id": cid,
                "name": name,
                "current_morale": cur_m,
                "morale_reliable": bool(item.get("morale_reliable", True)),
                "upgrading_time": 0,
                "step_count": 0,
                "completed": False,
                "success": False,
                "message": "",
            }

        def _finish_general(gid: int, success: bool, final_morale: int, msg: str):
            nonlocal completed_count
            st = states[gid]
            if st["completed"]:
                return
            st["completed"] = True
            st["success"] = success
            st["current_morale"] = final_morale
            st["message"] = msg
            completed_count += 1
            icon = "✅" if success else "❌"
            if "dừng" in msg.lower():
                icon = "⏹️"
            if on_step:
                _dispatch_on_step(
                    lambda cur, tgt, m: on_step(gid, cur, tgt, m),
                    final_morale,
                    target_morale,
                    f"{icon} {msg}",
                )
            if on_progress:
                on_progress(completed_count, total, {
                    "general_id": gid,
                    "city_id": st["city_id"],
                    "name": st["name"],
                    "success": success,
                    "final_morale": final_morale,
                    "message": msg,
                })

        # Nếu người dùng đã yêu cầu dừng từ đầu
        if stop_event and stop_event.is_set():
            for gid, st in states.items():
                _finish_general(gid, False, st["current_morale"], "Đã bị dừng bởi người dùng")
            return {
                gid: {
                    "general_id": gid,
                    "city_id": s["city_id"],
                    "name": s["name"],
                    "success": s["success"],
                    "final_morale": s["current_morale"],
                    "message": s["message"],
                }
                for gid, s in states.items()
            }

        # Kiểm tra trước những tướng đã đạt mục tiêu ngay từ đầu (chỉ khi sĩ khí ban đầu đáng tin cậy)
        for gid, st in list(states.items()):
            if not st["morale_reliable"]:
                continue
            cur_val = st["current_morale"]
            up_val = st["upgrading_time"]
            is_ready_by_travel = (
                travel_time > 0
                and (cur_val + 10 >= target_morale or cur_val >= target_morale)
                and 0 < up_val <= travel_time
            )
            if cur_val >= target_morale:
                _finish_general(gid, True, cur_val, f"Sĩ khí đã đạt mục tiêu ({cur_val}/{target_morale})")
            elif is_ready_by_travel:
                _finish_general(
                    gid,
                    True,
                    cur_val,
                    f"Sĩ khí đang nâng ({cur_val} -> {min(100, cur_val + 10)}) còn {up_val}s <= hành quân {travel_time}s (Sẵn sàng xuất quân)",
                )

        last_city_sync: dict[int, float] = {}

        # Vòng lặp điều phối Tick Scheduler
        while completed_count < total:
            if stop_event and stop_event.is_set():
                for gid, st in states.items():
                    if not st["completed"]:
                        _finish_general(gid, False, st["current_morale"], "Đã bị dừng bởi người dùng")
                break

            now = time.time()
            active_targets = [st for st in states.values() if not st["completed"]]
            if not active_targets:
                break

            # 1. Đồng bộ thông tin API 76 theo từng Thành có tướng đang hoạt động
            active_cids = {st["city_id"] for st in active_targets}
            for cid in active_cids:
                if stop_event and stop_event.is_set():
                    break
                c_targets = [st for st in active_targets if st["city_id"] == cid]
                needs_sync = (
                    cid not in last_city_sync
                    or (now - last_city_sync[cid] >= self.poll_interval)
                    or any(st.pop("_just_finished_countdown", False) for st in c_targets)
                )

                if needs_sync:
                    city_info = self.fetch_city_generals_morale_info(cid)
                    last_city_sync[cid] = now
                    if city_info is None:
                        for st in c_targets:
                            _finish_general(
                                st["general_id"],
                                False,
                                st["current_morale"],
                                "Không đọc được thông tin sĩ khí từ máy chủ (/api/city/pagemytroopslist)",
                            )
                        continue
                    for st in c_targets:
                        gid = st["general_id"]
                        if gid in city_info:
                            cur_m, up_t = city_info[gid]
                            st["current_morale"] = cur_m
                            st["upgrading_time"] = up_t
                            st["morale_reliable"] = True
                        else:
                            _finish_general(
                                gid,
                                False,
                                st["current_morale"],
                                "Tướng chưa có quân đội trên máy chủ (/api/city/pagemytroopslist)",
                            )

            # 2. Xử lý từng tướng trong danh sách active (gom kích hoạt OPT 47 rồi đồng bộ API 76 theo thành)
            triggered_in_city: dict[int, list[tuple[dict, int]]] = {}
            for st in active_targets:
                if stop_event and stop_event.is_set():
                    break
                if st["completed"]:
                    continue

                gid = st["general_id"]
                cid = st["city_id"]
                curr = st["current_morale"]
                up_t = st["upgrading_time"]

                is_ready_by_travel = (
                    travel_time > 0
                    and (curr + 10 >= target_morale or curr >= target_morale)
                    and 0 < up_t <= travel_time
                )

                # 2.1. Đã đạt mục tiêu hoặc đủ điều kiện xuất quân sớm
                if curr >= target_morale or is_ready_by_travel:
                    if curr >= target_morale:
                        _finish_general(gid, True, curr, f"Sĩ khí đã đạt mục tiêu ({curr}/{target_morale})")
                    else:
                        _finish_general(
                            gid,
                            True,
                            curr,
                            f"Sĩ khí đang nâng ({curr} -> {min(100, curr + 10)}) còn {up_t}s <= hành quân {travel_time}s (Sẵn sàng xuất quân)",
                        )
                    continue

                # 2.2. Đang trong thời gian đếm ngược (upgrading_time > 0)
                if up_t > 0:
                    wait_msg = f"⏳ Chờ luyện dở (còn {up_t}s)..."
                    if on_step:
                        _dispatch_on_step(
                            lambda c, t, m: on_step(gid, c, t, m),
                            curr,
                            target_morale,
                            wait_msg,
                        )
                    continue

                # 2.3. Sẵn sàng kích hoạt lệnh nâng sĩ khí (up_t == 0 và curr < target_morale)
                add_point = min(10, target_morale - curr)
                payload = {
                    "lAddPoint": str(add_point),
                    "lGeneralID": str(gid),
                    "tid": str(cid),
                    "_": "",
                }
                resp = self.gateway.call("OPT.ashx", 47, payload) or {}
                ret = resp.get("ret", -1)
                if ret in (110, 73):
                    raise CaptchaRequired()

                if ret == 0:
                    st["step_count"] += 1
                    triggered_in_city.setdefault(cid, []).append((st, add_point))
                    # Giãn cách vi mô ngẫu nhiên 100ms - 250ms giữa các request kích hoạt để bảo vệ socket và chống bot
                    if self.poll_interval >= 0.1:
                        import random
                        time.sleep(random.uniform(0.1, 0.25))
                else:
                    # Kiểm tra lại xem có phải do đang bận luyện dở chưa kịp cập nhật (tránh mã lỗi 40 lặp lại)
                    cur_m, new_up_t, reliable = self.fetch_general_morale_info(cid, gid)
                    if reliable and new_up_t > 0:
                        st["upgrading_time"] = new_up_t
                        if cur_m is not None:
                            st["current_morale"] = cur_m
                        continue

                    err_msg = f"Máy chủ phản hồi mã lỗi {ret}"
                    if ret == 15:
                        err_msg = "Máy chủ phản hồi mã lỗi 15: Thiếu tài nguyên (lúa/vàng)"
                    logger.warning(
                        f"Luyện sĩ khí tướng {gid} tại thành {cid} thất bại: {err_msg}"
                    )
                    _finish_general(gid, False, curr, err_msg)

            # Đồng bộ theo lô 1 request /api/city/pagemytroopslist cho mỗi thành vừa kích hoạt thành công
            for cid, trig_list in triggered_in_city.items():
                if stop_event and stop_event.is_set():
                    break
                city_info = self.fetch_city_generals_morale_info(cid)
                last_city_sync[cid] = time.time()
                for st, add_point in trig_list:
                    if st["completed"]:
                        continue
                    gid = st["general_id"]
                    curr = st["current_morale"]
                    if city_info is None:
                        _finish_general(
                            gid,
                            False,
                            curr,
                            "Không đọc được thông tin sĩ khí từ máy chủ (/api/city/pagemytroopslist)",
                        )
                        continue
                    if gid not in city_info:
                        _finish_general(
                            gid,
                            False,
                            curr,
                            "Tướng chưa có quân đội trên máy chủ (/api/city/pagemytroopslist)",
                        )
                        continue
                    cur_m, new_up_t = city_info[gid]
                    st["current_morale"] = cur_m
                    st["upgrading_time"] = new_up_t or 1
                    is_ready_by_travel = (
                        travel_time > 0
                        and (cur_m + 10 >= target_morale or cur_m >= target_morale)
                        and 0 < st["upgrading_time"] <= travel_time
                    )
                    if cur_m >= target_morale or is_ready_by_travel:
                        if cur_m >= target_morale:
                            msg = f"Đã luyện thành công sau {st['step_count']} đợt ({cur_m}/{target_morale})"
                        else:
                            msg = f"Sĩ khí đang nâng ({cur_m} -> {min(100, cur_m + 10)}) còn {st['upgrading_time']}s <= hành quân {travel_time}s (Sẵn sàng xuất quân)"
                        _finish_general(gid, True, cur_m, msg)
                    else:
                        if on_step:
                            _dispatch_on_step(
                                lambda c, t, m, _gid=gid: on_step(_gid, c, t, m),
                                cur_m,
                                target_morale,
                                f"Đã kích hoạt +{add_point} ({cur_m}/{target_morale})",
                            )

            # 3. Tính toán nhịp nghỉ giữa các tick và cập nhật đếm ngược cục bộ
            remaining = [st for st in states.values() if not st["completed"]]
            if not remaining:
                break

            tick_step = min(1.0, self.poll_interval)
            if stop_event:
                if stop_event.wait(tick_step):
                    for gid, st in states.items():
                        if not st["completed"]:
                            _finish_general(gid, False, st["current_morale"], "Đã bị dừng bởi người dùng")
                    break
            else:
                self.sleep_fn(tick_step)

            # Giảm thời gian đếm ngược cục bộ mỗi giây để UI hiển thị mượt mà
            for st in remaining:
                if st["upgrading_time"] > 0:
                    st["upgrading_time"] = max(0, st["upgrading_time"] - int(max(1, tick_step)))
                    if st["upgrading_time"] == 0:
                        st["_just_finished_countdown"] = True

        return {
            gid: {
                "general_id": gid,
                "city_id": s["city_id"],
                "name": s["name"],
                "success": s["success"],
                "final_morale": s["current_morale"],
                "message": s["message"],
            }
            for gid, s in states.items()
        }

    def adjust_squad_morale(
        self,
        base_id: int,
        general_ids: list[int],
        target_morale: int = 100,
        base_gens: Optional[dict[int, Any]] = None,
        on_notify: Optional[Callable[[str], None]] = None,
        stop_event: Optional[threading.Event] = None,
        refresh_from_server: bool = False,
    ) -> tuple[bool, list[str]]:
        """Kiểm tra và kích hoạt luyện sĩ khí đồng loạt cho toàn bộ đạo quân trong 1 bước chu kỳ (run_once).

        - `target_morale` đóng vai trò **Sĩ Khí Tối Thiểu** (ngưỡng mở cổng xuất quân);
          hệ thống luôn ưu tiên kích hoạt OPT.ashx?id=47 để luyện về MAX_MORALE (100) cho TẤT CẢ
          võ tướng có upgrading_time == 0 và current_morale < MAX_MORALE.
        - Giữa các lượt gọi lệnh kích hoạt có khoảng trễ vi mô ngẫu nhiên 100ms - 250ms chống bot.
        - Tuyệt đối không gửi lệnh nếu tướng đang có upgrading_time > 0 (chặn đứng mã lỗi 40).
        - Chỉ chặn xuất quân (wait_reasons) khi có tướng có sĩ khí hiện tại < target_morale (hoặc lỗi đọc API 76);
          nếu mọi tướng đã đạt target_morale (kể cả khi đang upgrading_time > 0), trả về ready=True.
        - Trả về (is_all_ready, wait_reasons).
        """
        if not general_ids:
            return True, []

        min_morale = min(MAX_MORALE, max(0, int(target_morale)))
        wait_reasons: list[str] = []

        # Chỉ đọc lại API 76 nếu caller yêu cầu làm mới hoặc base_gens chưa đủ/chưa tin cậy thông tin
        need_fetch = (
            refresh_from_server
            or not base_gens
            or any(
                gid not in base_gens or not getattr(base_gens[gid], "morale_reliable", True)
                for gid in general_ids
            )
        )
        gens_morale_info: Optional[dict[int, tuple[int, int]]] = {}
        if base_id and need_fetch:
            gens_morale_info = self.fetch_city_generals_morale_info(base_id)
            if gens_morale_info is None:
                err_msg = "Không đọc được thông tin sĩ khí từ máy chủ (/api/city/pagemytroopslist)"
                if on_notify:
                    on_notify(f"⚠️ [Sĩ khí] {err_msg}")
                return False, [err_msg]

        import random

        for gid in general_ids:
            if stop_event and stop_event.is_set():
                return False, ["Đã bị dừng bởi người dùng"]

            g = base_gens.get(gid) if base_gens else None
            gname = getattr(g, "name", str(gid)) if g else str(gid)

            # Ưu tiên thông tin từ API 76 vừa đọc; tuyệt đối không fallback 0 khi không có dữ liệu tin cậy
            if gens_morale_info is not None and gid in gens_morale_info:
                cur_m, up_t = gens_morale_info[gid]
            elif not need_fetch and g is not None and getattr(g, "morale_reliable", True):
                cur_m = getattr(g, "morale", 0)
                up_t = getattr(g, "upgrading_time", 0)
            else:
                # Nếu API 76 đọc thành công (need_fetch=True) nhưng tướng không có trong danh sách -> chưa có quân
                if need_fetch and gens_morale_info is not None:
                    continue
                msg = f"Không có dữ liệu sĩ khí tin cậy cho tướng {gname}"
                wait_reasons.append(msg)
                if on_notify:
                    on_notify(f"⚠️ [Sĩ khí] {msg}")
                continue

            if cur_m >= MAX_MORALE:
                continue

            if up_t > 0:
                if cur_m >= min_morale:
                    if on_notify:
                        on_notify(
                            f"⚔️ [Sĩ khí] Tướng {gname} đang đếm ngược luyện sĩ khí ({cur_m}/{MAX_MORALE}, còn {up_t}s) "
                            f"nhưng đã đạt tối thiểu ({min_morale}), sẵn sàng xuất quân."
                        )
                    continue
                msg = f"Tướng {gname} đang đếm ngược luyện sĩ khí ({up_t}s)"
                wait_reasons.append(msg)
                if on_notify:
                    on_notify(f"⏳ {msg}...")
                continue

            # up_t == 0 và cur_m < MAX_MORALE -> ưu tiên kích hoạt luyện sĩ khí về MAX_MORALE (+10 điểm/nhịp)
            add_point = min(10, MAX_MORALE - cur_m)
            payload = {
                "lAddPoint": str(add_point),
                "lGeneralID": str(gid),
                "tid": str(base_id),
                "_": "",
            }
            resp = self.gateway.call("OPT.ashx", 47, payload) or {}
            ret = resp.get("ret", -1)
            if ret in (110, 73):
                raise CaptchaRequired()

            if ret == 0:
                # Giãn cách vi mô ngẫu nhiên 100ms - 250ms giữa các request
                if self.poll_interval >= 0.1:
                    self.sleep_fn(random.uniform(0.1, 0.25))
                if cur_m >= min_morale:
                    if on_notify:
                        on_notify(
                            f"⚔️ [Sĩ khí] Tướng {gname} (sĩ khí {cur_m}/{MAX_MORALE}) bắt đầu luyện (+{add_point}), "
                            f"đã đạt tối thiểu ({min_morale}) để xuất quân."
                        )
                else:
                    msg = f"Tướng {gname} (sĩ khí {cur_m}/{MAX_MORALE}) bắt đầu luyện sĩ khí (+{add_point})"
                    wait_reasons.append(msg)
                    if on_notify:
                        on_notify(f"⏳ [Sĩ khí] {msg}...")
            else:
                err_msg = f"Máy chủ phản hồi mã lỗi {ret}"
                if ret == 15:
                    err_msg = "Mã lỗi 15: Thiếu tài nguyên (lúa/vàng)"
                if cur_m >= min_morale:
                    if on_notify:
                        on_notify(
                            f"⚠️ [Sĩ khí] Tướng {gname} luyện sĩ khí thất bại ({err_msg}), "
                            f"nhưng sĩ khí hiện tại ({cur_m} >= {min_morale}) vẫn đủ xuất quân."
                        )
                else:
                    msg = f"Tướng {gname} luyện sĩ khí thất bại ({err_msg})"
                    wait_reasons.append(msg)
                    if on_notify:
                        on_notify(f"❌ [Sĩ khí] {msg}")

        is_all_ready = (len(wait_reasons) == 0)
        return is_all_ready, wait_reasons
