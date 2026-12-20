"""Nhiệm vụ Nâng Cấp Quân Giới tại Quân Giới Khố quận thành liên minh (ADR-0055).

Giao thức máy chủ (xác minh từ EventShire.js & server 53):
- Đọc trạng thái: `Common.ashx?id=149` -> `{"ret": 0, "p": [rate_per_1000, batch_per_10min],
  "q": [src_gid, src_amount, dst_amount, remain_sec]}`.
- Chuyển đổi theo công thức:
  * `SL nhận = floor(Amount * p[0] / 1000)`
  * `Thời gian = 600 * ceil(Amount / p[1])` giây (tối đa 48 khối = 8 giờ = 28.800s)
- Đọc tồn kho Thành: `Common.ashx?id=16` (`tid=city_id`).
- Gửi lệnh nâng cấp: đặt cookie `tid`/`cid` = `city_id` + gọi `POST /api/city/current` (`cityTentId=city_id`)
  dưới khóa `gateway_city_context`, rồi gọi `OPT.ashx?id=186` (`ArmyEquipGID`, `Amount`), sau đó khôi phục cookie.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field
import threading
import time
from typing import Any, Callable, Iterator, Optional

from ..gateway import GatewayClient, call_read_api, gateway_city_context
from ..notifications import format_duration_hms
from .base import CaptchaRequired
from .logistics import LogisticsTask, TRANSFER_WEAPONS_DATA

UPGRADE_BLOCK_SECONDS = 600
UPGRADE_MAX_BLOCKS = 48
UPGRADE_WAIT_BUFFER_SECONDS = 5

UPGRADE_BATCH_MODE_MAX_8H = "max_8h"
UPGRADE_BATCH_MODE_FIXED = "fixed"

ARMY_UPGRADE_ORDER: tuple[int, ...] = (150, 151, 152, 250, 251, 252, 256, 351, 450, 452)

_UPGRADE_TARGET_MAP: dict[int, int] = {
    150: 153,
    151: 154,
    152: 155,
    250: 253,
    251: 254,
    252: 255,
    256: 257,
    351: 352,
    450: 451,
    452: 453,
}

ARMY_UPGRADE_PAIRS: dict[int, dict[str, Any]] = {
    src_id: {
        "src_id": src_id,
        "src_name": TRANSFER_WEAPONS_DATA[src_id][0],
        "dst_id": dst_id,
        "dst_name": TRANSFER_WEAPONS_DATA[dst_id][0],
        "category": TRANSFER_WEAPONS_DATA[src_id][1],
    }
    for src_id in ARMY_UPGRADE_ORDER
    for dst_id in (_UPGRADE_TARGET_MAP[src_id],)
}

UPGRADE_ERROR_MESSAGES: dict[int, str] = {
    0: "Nâng cấp quân giới thành công",
    1: "Thao tác thất bại, vui lòng thử lại sau",
    4: "Mã Thành không hợp lệ",
    42: "Kho Thành không đủ quân giới để nâng cấp",
    48: "Quân Giới Khố đang thực hiện lượt nâng cấp khác",
    110: "Máy chủ yêu cầu mã xác thực Captcha",
    321: "Số lượng nâng cấp chưa đạt mức tối thiểu (tối thiểu đổi được 1 quân giới cường hóa)",
    323: "Cấp hiệu lực Quân Giới Khố quận thành chưa đủ (hoặc liên minh chưa chiếm quận thành)",
}

_LOCK_INIT_GUARD = threading.Lock()


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_upgrade_pair(weapon_id: int) -> Optional[dict[str, Any]]:
    """Trả về thông tin cặp nâng cấp của mã quân giới nguồn (None nếu không hỗ trợ)."""
    return ARMY_UPGRADE_PAIRS.get(_to_int(weapon_id, 0))


def get_upgrade_weapon_name(weapon_id: int) -> str:
    """Lấy tên hiển thị chuẩn của quân giới nguồn hoặc đích."""
    wid = _to_int(weapon_id, 0)
    info = TRANSFER_WEAPONS_DATA.get(wid)
    return info[0] if info else f"Quân giới #{wid}"


def get_upgrade_dst_name(weapon_id: int) -> str:
    """Lấy tên quân giới cường hóa đích từ mã quân giới nguồn."""
    pair = get_upgrade_pair(weapon_id)
    if pair:
        return str(pair["dst_name"])
    return f"Cường hóa #{weapon_id}"


def _get_gateway_cookie_lock(gateway: Any) -> threading.Lock:
    with _LOCK_INIT_GUARD:
        lock = getattr(gateway, "_city_cookie_lock", None)
        if lock is None:
            lock = threading.Lock()
            try:
                setattr(gateway, "_city_cookie_lock", lock)
            except Exception:
                pass
        return lock


@dataclass(frozen=True)
class ArmoryState:
    """Trạng thái hiện tại của Quân Giới Khố đọc từ Common.ashx?id=149."""

    rate_per_1000: int = 0
    batch_per_10min: int = 0
    active_src_gid: int = 0
    active_src_amount: int = 0
    active_dst_amount: int = 0
    remaining_seconds: int = 0
    checked_at: float = field(default_factory=time.monotonic)

    @property
    def is_unlocked(self) -> bool:
        return self.rate_per_1000 > 0 and self.batch_per_10min > 0

    @property
    def max_batch_amount(self) -> int:
        return UPGRADE_MAX_BLOCKS * max(0, int(self.batch_per_10min))

    @property
    def is_busy(self) -> bool:
        return self.live_remaining_seconds() > 0

    def live_remaining_seconds(self, now: Optional[float] = None) -> int:
        if self.remaining_seconds <= 0:
            return 0
        cur = time.monotonic() if now is None else float(now)
        elapsed = max(0, int(cur - self.checked_at))
        return max(0, int(self.remaining_seconds) - elapsed)

    def to_dict(self, now: Optional[float] = None) -> dict[str, Any]:
        live_rem = self.live_remaining_seconds(now=now)
        src_gid = int(self.active_src_gid)
        pair = get_upgrade_pair(src_gid)
        dst_gid = int(pair["dst_id"]) if pair else 0
        src_name = str(pair["src_name"]) if pair else (get_upgrade_weapon_name(src_gid) if src_gid > 0 else "")
        dst_name = str(pair["dst_name"]) if pair else ""
        return {
            "rate_per_1000": int(self.rate_per_1000),
            "rate_pct": round(float(self.rate_per_1000) / 10.0, 1),
            "batch_per_10min": int(self.batch_per_10min),
            "max_batch_amount": int(self.max_batch_amount),
            "is_unlocked": bool(self.is_unlocked),
            "is_busy": bool(live_rem > 0),
            "active_src_gid": src_gid,
            "active_src_name": src_name,
            "active_dst_gid": dst_gid,
            "active_dst_name": dst_name,
            "active_src_amount": int(self.active_src_amount),
            "active_dst_amount": int(self.active_dst_amount),
            "remaining_seconds": int(live_rem),
        }


@dataclass(frozen=True)
class UpgradeCalculation:
    """Kết quả tính toán sản lượng và thời lượng cho một lượt nâng cấp."""

    send_amount: int = 0
    expected_output: int = 0
    duration_seconds: int = 0
    blocks: int = 0
    available: int = 0


def calculate_upgrade_batch(
    stock: int,
    reserve: int,
    rate_per_1000: int,
    batch_per_10min: int,
    batch_mode: str = UPGRADE_BATCH_MODE_MAX_8H,
    fixed_amount: int = 1000,
) -> UpgradeCalculation:
    """Tính số lượng gửi thực tế, sản lượng nhận và thời lượng theo công thức EventShire.js."""
    avail = max(0, _to_int(stock, 0) - max(0, _to_int(reserve, 0)))
    rate = max(0, _to_int(rate_per_1000, 0))
    per_10m = max(0, _to_int(batch_per_10min, 0))
    if rate <= 0 or per_10m <= 0 or avail <= 0:
        return UpgradeCalculation(available=avail)

    max_8h = UPGRADE_MAX_BLOCKS * per_10m
    desired = max(0, _to_int(fixed_amount, 0)) if batch_mode == UPGRADE_BATCH_MODE_FIXED else max_8h
    send_amount = min(avail, max_8h, desired)
    if send_amount <= 0:
        return UpgradeCalculation(available=avail)

    expected_output = (send_amount * rate) // 1000
    if expected_output <= 0:
        return UpgradeCalculation(available=avail)

    blocks = (send_amount + per_10m - 1) // per_10m
    duration_seconds = UPGRADE_BLOCK_SECONDS * blocks
    return UpgradeCalculation(
        send_amount=send_amount,
        expected_output=expected_output,
        duration_seconds=duration_seconds,
        blocks=blocks,
        available=avail,
    )


def preview_upgrade_amount(
    batch_mode: str,
    fixed_amount: int,
    rate_per_1000: int,
    batch_per_10min: int,
) -> tuple[int, int, int]:
    """Tính nhanh (send_amount, expected_output, duration_seconds) cho phần xem trước trên UI."""
    rate = max(0, _to_int(rate_per_1000, 0))
    per_10m = max(0, _to_int(batch_per_10min, 0))
    if rate <= 0 or per_10m <= 0:
        return 0, 0, 0
    max_8h = UPGRADE_MAX_BLOCKS * per_10m
    send_amount = max_8h if batch_mode != UPGRADE_BATCH_MODE_FIXED else min(max_8h, max(0, _to_int(fixed_amount, 0)))
    if send_amount <= 0:
        return 0, 0, 0
    expected_output = (send_amount * rate) // 1000
    if expected_output <= 0:
        return send_amount, 0, 0
    blocks = (send_amount + per_10m - 1) // per_10m
    return send_amount, expected_output, UPGRADE_BLOCK_SECONDS * blocks


def _parse_armory_state(resp: Optional[dict]) -> Optional[ArmoryState]:
    if not isinstance(resp, dict) or _to_int(resp.get("ret"), -1) != 0:
        return None
    p = resp.get("p")
    q = resp.get("q")
    if not isinstance(p, (list, tuple)) or len(p) < 2:
        return None
    if not isinstance(q, (list, tuple)) or len(q) < 4:
        return None
    return ArmoryState(
        rate_per_1000=max(0, _to_int(p[0], 0)),
        batch_per_10min=max(0, _to_int(p[1], 0)),
        active_src_gid=max(0, _to_int(q[0], 0)),
        active_src_amount=max(0, _to_int(q[1], 0)),
        active_dst_amount=max(0, _to_int(q[2], 0)),
        remaining_seconds=max(0, _to_int(q[3], 0)),
        checked_at=time.monotonic(),
    )


def _host_matches(cookie_domain: str, host: str) -> bool:
    if not cookie_domain:
        return True
    dom = cookie_domain.lstrip(".").lower()
    return dom == host.lower() or host.lower().endswith("." + dom)


def _snapshot_city_cookies(jar: Any, host: str) -> tuple[bool, list[tuple[str, str, str, str]]]:
    """Lưu cookie 'tid'/'cid' hiện tại trên jar; hỗ trợ cả RequestsCookieJar và dict."""
    if isinstance(jar, dict):
        saved = [(k, str(jar[k]), "", "/") for k in ("tid", "cid") if k in jar]
        return True, saved
    saved_entries: list[tuple[str, str, str, str]] = []
    try:
        for c in list(jar):
            name = getattr(c, "name", None)
            if name in ("tid", "cid") and _host_matches(getattr(c, "domain", "") or "", host):
                saved_entries.append(
                    (name, str(getattr(c, "value", "")), getattr(c, "domain", "") or host, getattr(c, "path", "/") or "/")
                )
    except Exception:
        pass
    return False, saved_entries


def _set_city_cookies(jar: Any, is_dict: bool, host: str, city_id: int) -> None:
    val = str(int(city_id))
    if is_dict:
        jar["tid"] = val
        jar["cid"] = val
        return
    if hasattr(jar, "set"):
        for name in ("tid", "cid"):
            jar.set(name, val, domain=host, path="/")


def _restore_city_cookies(
    jar: Any,
    is_dict: bool,
    host: str,
    saved: list[tuple[str, str, str, str]],
) -> None:
    if is_dict:
        for name in ("tid", "cid"):
            jar.pop(name, None)
        for name, value, _dom, _path in saved:
            jar[name] = value
        return
    # Xóa cookie đã gán tạm rồi phục hồi đúng domain/path trước đó
    try:
        for c in list(jar):
            if getattr(c, "name", None) in ("tid", "cid") and _host_matches(getattr(c, "domain", "") or "", host):
                if hasattr(jar, "clear"):
                    try:
                        jar.clear(domain=getattr(c, "domain", ""), path=getattr(c, "path", "/"), name=c.name)
                    except Exception:
                        pass
    except Exception:
        pass
    if hasattr(jar, "set"):
        for name, value, domain, path in saved:
            jar.set(name, value, domain=domain or host, path=path or "/")


class ArmyEquipmentUpgrader:
    """Dịch vụ điều phối đọc trạng thái, tồn kho và gửi lệnh Nâng Cấp Quân Giới."""

    def __init__(self, gateway: GatewayClient):
        self.gateway = gateway

    def fetch_status(self) -> Optional[ArmoryState]:
        """Đọc trạng thái Quân Giới Khố qua Common.ashx?id=149 (None nếu lỗi sau 3 lần thử)."""
        resp = call_read_api(
            self.gateway,
            "Common.ashx",
            149,
            {"_": ""},
            validator=lambda r: (
                isinstance(r.get("p"), (list, tuple))
                and len(r["p"]) >= 2
                and isinstance(r.get("q"), (list, tuple))
                and len(r["q"]) >= 4
            ),
        )
        return _parse_armory_state(resp)

    def fetch_city_stocks(self, city_id: int) -> dict[int, int]:
        """Đọc tồn kho Quân Giới tại một Thành qua Common.ashx?id=16."""
        return LogisticsTask(self.gateway).get_garrison_troops(int(city_id))

    @contextmanager
    def _city_cookie_context(self, city_id: int) -> Iterator[None]:
        """Chuyển thành qua /api/city/current + đồng bộ cookie `tid`/`cid` dưới khóa luồng và khôi phục trong finally."""
        lock = _get_gateway_cookie_lock(self.gateway)
        session = getattr(self.gateway, "session", None)
        jar = getattr(session, "cookies", None) if session is not None else None
        server_id = _to_int(getattr(self.gateway, "server_id", 0), 0)
        host = f"sg{server_id}.dipan.com" if server_id > 0 else ""

        with gateway_city_context(self.gateway), lock:
            is_dict = False
            saved: list[tuple[str, str, str, str]] = []
            if jar is not None:
                is_dict, saved = _snapshot_city_cookies(jar, host)
                _set_city_cookies(jar, is_dict, host, city_id)
            try:
                sw_resp = self.gateway.set_current_city(int(city_id))
                if isinstance(sw_resp, dict):
                    sw_ret = _to_int(sw_resp.get("ret"), -1)
                    if sw_ret in (110, 73):
                        raise CaptchaRequired()
                    if sw_ret != 0:
                        raise RuntimeError(
                            f"Không thể chuyển ngữ cảnh Thành {city_id} trước khi nâng cấp (mã {sw_ret})."
                        )
                else:
                    raise RuntimeError(f"Không nhận được phản hồi khi chuyển ngữ cảnh Thành {city_id}.")
                yield
            finally:
                if jar is not None:
                    _restore_city_cookies(jar, is_dict, host, saved)

    def upgrade_once(
        self,
        city_id: int,
        weapon_id: int,
        batch_mode: str = UPGRADE_BATCH_MODE_MAX_8H,
        amount: int = 1000,
        reserve: int = 0,
        notify: Optional[Callable[[str], None]] = None,
        state: Optional[ArmoryState] = None,
        known_stock: Optional[int] = None,
    ) -> tuple[bool, int, str, Optional[ArmoryState]]:
        """Thực hiện 1 lượt Nâng Cấp Quân Giới qua OPT.ashx?id=186.

        Trả về `(thành_công, mã_lỗi_ret, thông_điệp, armory_state_mới)`.
        """
        cid = _to_int(city_id, 0)
        wid = _to_int(weapon_id, 0)
        if cid <= 0:
            return False, 4, UPGRADE_ERROR_MESSAGES[4], state
        pair = get_upgrade_pair(wid)
        if pair is None:
            return False, -2, f"Loại quân giới #{wid} không hỗ trợ nâng cấp tại Quân Giới Khố.", state

        cur_state = state if state is not None else self.fetch_status()
        if cur_state is None:
            msg = "❌ Không đọc được trạng thái Quân Giới Khố từ máy chủ (Common.ashx?id=149)."
            if notify:
                notify(msg)
            return False, -1, msg, None

        if not cur_state.is_unlocked:
            msg = f"❌ {UPGRADE_ERROR_MESSAGES[323]}"
            if notify:
                notify(msg)
            return False, 323, msg, cur_state

        if cur_state.is_busy:
            rem = cur_state.live_remaining_seconds()
            active_name = get_upgrade_weapon_name(cur_state.active_src_gid)
            msg = (
                f"⏳ Quân Giới Khố đang nâng cấp {active_name} ×{cur_state.active_src_amount:,} "
                f"(còn {format_duration_hms(rem)})."
            )
            if notify:
                notify(msg)
            return False, 48, msg, cur_state

        if known_stock is None:
            try:
                stocks = self.fetch_city_stocks(cid)
            except CaptchaRequired:
                raise
            except Exception as exc:
                msg = f"❌ {exc}"
                if notify:
                    notify(msg)
                return False, -1, msg, cur_state
            stock = max(0, _to_int(stocks.get(wid, 0), 0))
        else:
            stock = max(0, _to_int(known_stock, 0))

        calc = calculate_upgrade_batch(
            stock=stock,
            reserve=reserve,
            rate_per_1000=cur_state.rate_per_1000,
            batch_per_10min=cur_state.batch_per_10min,
            batch_mode=batch_mode,
            fixed_amount=amount,
        )
        if calc.expected_output <= 0:
            msg = (
                f"⚠️ Thành {cid}: {pair['src_name']} không đủ số lượng khả dụng "
                f"(tồn {stock:,}, giữ lại {max(0, _to_int(reserve, 0)):,})."
            )
            if notify:
                notify(msg)
            return False, 42, msg, cur_state

        try:
            with self._city_cookie_context(cid):
                resp = self.gateway.call(
                    "OPT.ashx",
                    186,
                    {"ArmyEquipGID": str(wid), "Amount": str(calc.send_amount)},
                    retry_on_error=False,
                )
        except CaptchaRequired:
            raise
        except Exception as exc:
            msg = f"❌ {exc}"
            if notify:
                notify(msg)
            return False, -1, msg, cur_state

        if not isinstance(resp, dict):
            msg = "❌ Không nhận được phản hồi từ máy chủ khi gửi lệnh nâng cấp quân giới (OPT.ashx?id=186)."
            if notify:
                notify(msg)
            return False, -1, msg, cur_state

        ret = _to_int(resp.get("ret"), -1)
        if ret in (110, 73):
            raise CaptchaRequired()

        if ret == 0:
            refreshed = self.fetch_status()
            if refreshed is None:
                refreshed = ArmoryState(
                    rate_per_1000=cur_state.rate_per_1000,
                    batch_per_10min=cur_state.batch_per_10min,
                    active_src_gid=wid,
                    active_src_amount=calc.send_amount,
                    active_dst_amount=calc.expected_output,
                    remaining_seconds=calc.duration_seconds,
                    checked_at=time.monotonic(),
                )
            msg = (
                f"✅ Đã bắt đầu nâng cấp {calc.send_amount:,} {pair['src_name']} → "
                f"{calc.expected_output:,} {pair['dst_name']} (Thành {cid}, {format_duration_hms(calc.duration_seconds)})"
            )
            if notify:
                notify(msg)
            return True, 0, msg, refreshed

        err_desc = UPGRADE_ERROR_MESSAGES.get(ret, f"Mã lỗi máy chủ {ret}")
        msg = f"❌ Nâng cấp {pair['src_name']} (Thành {cid}) thất bại: {err_desc} (ret={ret})"
        if notify:
            notify(msg)
        return False, ret, msg, cur_state
