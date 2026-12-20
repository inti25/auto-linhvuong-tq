"""Nhiệm vụ Nghiên Cứu 29 Kỹ Thuật Viện Đại Học.

Reverse engineered chính xác từ ZBuild.exe:
- Quản lý tiến trình nghiên cứu kỹ thuật:
  1. Kiểm tra trạng thái nghiên cứu: City.ashx?id=37 (ttid=0, KHÔNG cần đổi thành).
  2. Đọc danh sách cấp độ 29 công nghệ: Build.ashx?id=2 (pid=8, gid=1, tab=2, tid=research_city_id).
  3. Lọc theo thứ tự ưu tiên trong cấu hình: Tìm công nghệ có level < target_level.
  4. Chuyển focus về Thành Nghiên Cứu: City.ashx?id=50 (tid=research_city_id).
  5. Ra lệnh nghiên cứu: OPT.ashx?id=44 (techid, tid).
  6. Tự động dùng Binh Pháp tăng tốc hoàn thành tức thì nếu được bật: OPT.ashx?id=180.
"""

import time
from dataclasses import dataclass
from typing import Callable, Optional

from ..gateway import GatewayClient, gateway_city_context
from .base import RET_CAPTCHA_REQUIRED, RET_OK, CaptchaRequired
from .building import parse_remaining_seconds

TECH_NAMES = {
    1: "种植技巧 - Trồng Trọt",
    2: "冶炼技巧 - Rèn Sắt",
    3: "挖掘技巧 - Đào Đá",
    4: "伐木技巧 - Chặt Cây",
    5: "谋略技巧 - Mưu Lược",
    6: "侦察技巧 - Trinh Sát",
    7: "统帅技巧 - Thống Soái",
    8: "阵法技巧 - Trận Pháp",
    9: "拔营技巧 - Bạt Doanh",
    10: "储藏技巧 - Cất Trữ",
    11: "城建技巧 - Xây Thành",
    12: "战马驯服术 - Thuần Hóa Ngựa",
    13: "盔甲制造术 - Chế Khôi Giáp",
    14: "弓弩制造术 - Chế Cung Nỏ",
    15: "武器制造术 - Chế Vũ Khí",
    16: "弓手行军术 - Hành Quân Cung",
    17: "弓手协作力 - Phối Hợp Cung",
    18: "弓手防御术 - Phòng Ngự Cung",
    19: "弓手熟练度 - Thành Thục Cung",
    20: "骑兵行军术 - Hành Quân Kỵ",
    21: "骑兵协作力 - Phối Hợp Kỵ",
    22: "骑兵防御术 - Phòng Ngự Kỵ",
    23: "骑兵熟练度 - Thành Thục Kỵ",
    24: "步兵行军术 - Hành Quân Bộ",
    25: "步兵协作力 - Phối Hợp Bộ",
    26: "步兵防御术 - Phòng Ngự Bộ",
    27: "步兵熟练度 - Thành Thục Bộ",
    28: "抚民技巧 - Vỗ Về Dân",
    29: "城防技巧 - Thành Phòng",
}


@dataclass
class TechPlan:
    tech_id: int  # Mã kỹ thuật (1..29)
    target_level: int  # Cấp độ đích (1..30)
    name: str = ""
    enabled: bool = True

    def __post_init__(self):
        if not self.name:
            self.name = TECH_NAMES.get(self.tech_id, f"Kỹ thuật {self.tech_id}")


class ResearchTask:
    def __init__(
        self,
        gateway: GatewayClient,
        city_id: int,
        plans: list[TechPlan],
        auto_art_of_war: bool = False,
        even_research: bool = False,
        notify: Callable[[str], None] = print,
        on_sync_data: Optional[Callable[[int, dict[int, int], Optional[tuple]], None]] = None,
    ):
        self.gateway = gateway
        self.city_id = city_id
        self.plans = plans
        self.auto_art_of_war = auto_art_of_war
        self.even_research = even_research
        self.notify = notify
        self.on_sync_data = on_sync_data
        self._cached_levels: dict[int, int] = {}
        self._synced_once: bool = False
        self._cached_univ_info: Optional[tuple[int, int]] = None
        self._busy_until: float = 0.0
        self._last_tech_status: Optional[tuple[bool, Optional[int]]] = None
        self._last_research_time_left: int = 0
        self._resource_cooldown_until: float = 0.0
        self.resource_cooldown: float = 90.0

    def is_research_ongoing(self) -> tuple[bool, Optional[int]]:
        """Kiểm tra xem hiện tại có công nghệ nào đang được nghiên cứu không qua City.ashx?id=37."""
        resp = self.gateway.call("City.ashx", 37, {"ttid": "0", "_": ""}) or {}
        ret = resp.get("ret", RET_OK)
        if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
            raise CaptchaRequired()

        self._last_research_time_left = 0
        tech_info = resp.get("tech")
        # Hỗ trợ dạng mảng từ server thật: [tech_id, cur_level, time_left]
        if isinstance(tech_info, (list, tuple)) and len(tech_info) > 0:
            try:
                tid = int(tech_info[0])
                if tid > 0:
                    if len(tech_info) >= 3:
                        self._last_research_time_left = parse_remaining_seconds(tech_info[2])
                    return True, tid
            except (ValueError, TypeError):
                pass
        # Hỗ trợ dạng dict từ mock / unit test
        elif isinstance(tech_info, dict):
            tid = tech_info.get("techid") or tech_info.get("id") or 0
            if int(tid) > 0:
                raw_t = tech_info.get("time_left") if tech_info.get("time_left") is not None else tech_info.get("time")
                self._last_research_time_left = parse_remaining_seconds(raw_t)
                return True, int(tid)

        return False, None

    def get_university_info(self, use_cache: bool = True) -> tuple[Optional[int], int]:
        """Tìm vị trí ô đất (pid) và loại kiến trúc (gid: 6=Đại Học Điện, 59=Thái Học Điện) trong thành."""
        if use_cache and self._cached_univ_info is not None:
            return self._cached_univ_info

        resp = self.gateway.building_list(self.city_id) or {}
        ret = resp.get("ret", RET_OK)
        if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
            raise CaptchaRequired()

        buildings = resp.get("items") or resp.get("infos") or resp.get("buildings") or resp.get("build") or []
        for b in buildings:
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                try:
                    gid = int(b[1])
                    if gid in (6, 59):
                        info = (int(b[0]), gid)
                        self._cached_univ_info = info
                        return info
                except (ValueError, TypeError):
                    pass
            elif isinstance(b, dict):
                gid = int(b.get("m_lgid", b.get("gid", 0)) or 0)
                if gid in (6, 59):
                    info = (int(b.get("m_lpos", b.get("pid", 0)) or 0), gid)
                    self._cached_univ_info = info
                    return info
        return None, 6

    def get_university_pid(self) -> Optional[int]:
        """Tìm vị trí ô đất (pid) của Viện Đại Học (Đại Học Điện gid=6 hoặc Thái Học Điện gid=59) trong thành."""
        pid, _ = self.get_university_info()
        return pid

    def get_current_tech_levels(self) -> dict[int, int]:
        """Lấy cấp độ hiện tại của 29 kỹ thuật tại viện Đại Học / Thái Học Điện qua Build.ashx?id=2."""
        univ_pid, univ_gid = self.get_university_info()
        if univ_pid is None:
            univ_pid = 6  # Fallback cho mock/test
            univ_gid = 6

        payload = {
            "pid": str(univ_pid),
            "gid": str(univ_gid),
            "tab": "1",
            "tid": str(self.city_id),
            "_": "",
        }
        with gateway_city_context(self.gateway):
            self.gateway.set_current_city(self.city_id)
            resp = self.gateway.call("Build.ashx", 2, payload) or {}
        ret = resp.get("ret", RET_OK)
        if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
            raise CaptchaRequired()
        if ret != RET_OK:
            self._cached_univ_info = None
            self.notify(f"⚠️ Thành ID={self.city_id} không lấy được kỹ thuật (mã {ret}, kiểm tra lại Viện Đại Học).")
            return {}

        levels_map = {}
        for item in resp.get("list", []):
            if isinstance(item, dict):
                tid = int(item.get("id", 0))
                lvl = int(item.get("level", 0))
                levels_map[tid] = lvl
            elif isinstance(item, (list, tuple)) and len(item) >= 3:
                try:
                    tid = int(item[0])
                    lvl = int(item[2])
                    levels_map[tid] = lvl
                except (ValueError, TypeError):
                    pass
        return levels_map

    def use_art_of_war(self) -> bool:
        """Sử dụng Binh Pháp hoàn thành tức thì kỹ thuật qua OPT.ashx?id=180."""
        self.notify("📜 Sử dụng Binh Pháp tăng tốc kỹ thuật hoàn tất tức thì...")
        resp = self.gateway.call("OPT.ashx", 180, {"_": ""}) or {}
        ret = resp.get("ret", RET_OK)
        if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
            raise CaptchaRequired()
        if ret == RET_OK:
            self._busy_until = 0.0
        return ret == RET_OK

    def run_once(self) -> str:
        now_mono = time.monotonic()
        if not self.auto_art_of_war and getattr(self, "_synced_once", False) and now_mono < self._busy_until:
            if self.on_sync_data and self._cached_levels:
                try:
                    self.on_sync_data(self.city_id, self._cached_levels, self._last_tech_status)
                except Exception:
                    pass
            return "research_busy"

        # 1. Kiểm tra xem viện Đại Học có đang bận nghiên cứu không
        is_busy, current_tech_id = self.is_research_ongoing()
        tech_status = (is_busy, current_tech_id) if is_busy else None
        self._last_tech_status = tech_status

        if is_busy:
            self._resource_cooldown_until = 0.0
            if not self.auto_art_of_war and self._last_research_time_left > 0:
                self._busy_until = now_mono + min(float(self._last_research_time_left), 1800.0)
            # Nếu bận nhưng chưa đọc cấp độ lần nào, đọc 1 lần để UI có cấp độ khởi tạo
            if not getattr(self, "_synced_once", False):
                try:
                    lvls = self.get_current_tech_levels()
                    if lvls:
                        self._cached_levels = lvls
                        self._synced_once = True
                        if self.on_sync_data:
                            self.on_sync_data(self.city_id, lvls, tech_status)
                except Exception:
                    pass
            elif self.on_sync_data and getattr(self, "_cached_levels", None):
                try:
                    self.on_sync_data(self.city_id, self._cached_levels, tech_status)
                except Exception:
                    pass

            if self.auto_art_of_war:
                self.use_art_of_war()
                return "art_of_war_used"
            return "research_busy"

        self._busy_until = 0.0
        if getattr(self, "_synced_once", False) and now_mono < self._resource_cooldown_until:
            return "insufficient_resources"

        # 2. Lấy cấp độ các kỹ thuật hiện tại (đã chuyển focus /api/city/current bên trong)
        current_levels = self.get_current_tech_levels()
        if not current_levels:
            self.notify(f"⚠️ Không đọc được thông tin kỹ thuật từ thành ID={self.city_id} (kiểm tra lại Viện Đại Học).")
            return "tech_read_failed"

        self._cached_levels = current_levels
        self._synced_once = True
        if self.on_sync_data:
            try:
                self.on_sync_data(self.city_id, current_levels, tech_status)
            except Exception:
                pass

        # 3. Lọc theo thứ tự ưu tiên các kỹ thuật chưa đạt cấp mục tiêu
        eligible_plans = []
        for plan in self.plans:
            if not getattr(plan, "enabled", True):
                continue
            cur_lvl = current_levels.get(plan.tech_id, 0)
            if cur_lvl < plan.target_level:
                eligible_plans.append((plan, cur_lvl))

        if self.even_research:
            # Sắp xếp ổn định (stable sort): cấp độ hiện tại thấp lên cao
            eligible_plans.sort(key=lambda item: item[1])

        if not eligible_plans:
            return "all_techs_completed"

        # 4. Gửi lệnh nghiên cứu kỹ thuật qua OPT.ashx?id=44 dưới khóa ngữ cảnh thành
        last_ret = RET_OK
        for target_tech, current_level in eligible_plans:
            with gateway_city_context(self.gateway):
                self.gateway.set_current_city(self.city_id)
                resp_research = (
                    self.gateway.call(
                        "OPT.ashx",
                        44,
                        {
                            "techid": str(target_tech.tech_id),
                            "tid": str(self.city_id),
                            "_": "",
                        },
                    )
                    or {}
                )
            ret = resp_research.get("ret", RET_OK)
            last_ret = ret
            if ret == 110 or ret == RET_CAPTCHA_REQUIRED:
                raise CaptchaRequired()

            if ret == RET_OK:
                self._resource_cooldown_until = 0.0
                self.notify(f"🔬 Bắt đầu nghiên cứu: {target_tech.name} (từ cấp {current_level} lên {current_level + 1})")
                if self.auto_art_of_war:
                    self.use_art_of_war()
                return "researching"

            if ret == 90:
                self.notify("⚠️ Viện Đại Học hiện đang bận nghiên cứu kỹ thuật khác.")
                return "research_busy"

            if ret in (245, 261):
                reason = "chưa đủ điều kiện tiên quyết" if ret == 245 else "bị chặn"
                self.notify(f"⚠️ {target_tech.name} {reason} (mã {ret}). Bỏ qua, thử kỹ thuật tiếp theo...")
                continue

            if ret in (32, 37):
                self._resource_cooldown_until = time.monotonic() + self.resource_cooldown
                self.notify(f"⚠️ Không đủ tài nguyên để nghiên cứu {target_tech.name}")
                return "insufficient_resources"

            self.notify(f"❌ Nghiên cứu {target_tech.name} thất bại (mã {ret})")
            return f"research_failed:{ret}"

        if last_ret in (245, 261):
            return "prerequisites_not_met" if last_ret == 245 else f"blocked_error_{last_ret}"
        return f"research_failed:{last_ret}"
