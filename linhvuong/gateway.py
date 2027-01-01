from contextlib import contextmanager, nullcontext
import json
import logging
import re
import threading
import time
from typing import Any, Callable, Optional

from .auth import USER_AGENT

logger = logging.getLogger("linhvuong.gateway")

RET_SESSION_EXPIRED = 198599
RET_RATE_LIMITED = 8398
MAP_QUERY_LOG_LABEL = "GET /api/map/query"
DEFAULT_MAP_MIN_INTERVAL = 0.25
DEFAULT_MAP_MAX_INTERVAL = 2.0

NON_IDEMPOTENT_APIS: frozenset[tuple[str, int]] = frozenset(
    {
        ("OPT.ashx", 6),    # Biên chế cộng thêm quân vào tướng
        ("OPT.ashx", 39),   # Chuyển quân trực tiếp giữa 2 tướng
        ("OPT.ashx", 41),   # Chiêu mộ cộng thêm tân binh
        ("OPT.ashx", 52),   # Vận chuyển tài nguyên/quân giới qua Chợ (tránh gửi trùng)
        ("OPT.ashx", 182),  # Báo danh Võ tướng Thủ Quận Thành (ADR-0062)
        ("OPT.ashx", 186),  # Nâng cấp quân giới tại Quân Giới Khố
    }
)


def _raise_if_captcha_response(resp: Any) -> None:
    if isinstance(resp, dict) and resp.get("ret") in (110, 73):
        from .tasks.base import CaptchaRequired

        raise CaptchaRequired()


def call_read_fn(
    fn: Callable[[], Optional[dict]],
    *,
    validator: Optional[Callable[[dict], bool]] = None,
    max_attempts: int = 3,
    retry_delay: float = 0.3,
    sleep_fn: Optional[Callable[[float], None]] = None,
    gateway: Optional[Any] = None,
    log_label: str = "",
) -> Optional[dict]:
    """Gọi hàm đọc API (REST `/api/*`, `Optimization.ashx` hoặc `*.ashx`) theo cơ chế fail-safe (ADR-0054).

    - Thử tối đa `max_attempts` lượt (1 lần đầu + thử lại) khi lỗi mạng, `ret != 0` hoặc thiếu cấu trúc.
    - Nếu máy chủ trả về Captcha (`ret` in `{110, 73}`), ném `CaptchaRequired` ngay lập tức.
    - Trả `None` khi thất bại sau toàn bộ các lượt thử thay vì coi lỗi là dữ liệu rỗng / `0`.
    """
    attempts = max(1, int(max_attempts))
    sleeper = sleep_fn or (getattr(gateway, "_sleep", None) if gateway is not None else None) or time.sleep
    for attempt in range(1, attempts + 1):
        try:
            resp = fn()
        except Exception as e:
            if e.__class__.__name__ == "CaptchaRequired":
                raise
            if log_label:
                logger.warning(f"Lỗi khi gọi đọc {log_label} (lần {attempt}/{attempts}): {e}")
            resp = None
        _raise_if_captcha_response(resp)
        if isinstance(resp, dict) and resp.get("ret") == 0:
            if validator is None or validator(resp):
                return resp
        if attempt < attempts and retry_delay > 0:
            sleeper(retry_delay)
    return None


def call_read_api(
    gateway: Any,
    endpoint: str,
    api_id: int,
    data: Any = None,
    *,
    validator: Optional[Callable[[dict], bool]] = None,
    max_attempts: int = 3,
    retry_delay: float = 0.3,
    sleep_fn: Optional[Callable[[float], None]] = None,
    referer: Optional[str] = None,
) -> Optional[dict]:
    """Gọi API đọc `*.ashx?id=<api_id>` với cơ chế fail-safe ADR-0054."""
    payload = {} if data is None else data

    def _invoke() -> Optional[dict]:
        if referer is not None:
            return gateway.call(endpoint, api_id, payload, referer=referer)
        return gateway.call(endpoint, api_id, payload)

    return call_read_fn(
        _invoke,
        validator=validator,
        max_attempts=max_attempts,
        retry_delay=retry_delay,
        sleep_fn=sleep_fn,
        gateway=gateway,
        log_label=f"{endpoint}?id={api_id}",
    )


class GatewayClient:
    def __init__(
        self,
        server_id: int,
        session: Any,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
        timeout: float = 30,
        relogin_callback: Optional[Callable[[], bool]] = None,
        proxy_pool: Optional[Any] = None,
        max_failovers: int = 3,
        map_min_interval: float = DEFAULT_MAP_MIN_INTERVAL,
        map_max_interval: float = DEFAULT_MAP_MAX_INTERVAL,
    ):
        self.server_id = server_id
        self.session = session
        self._sleep = sleep
        self.max_retries = max_retries
        self.timeout = timeout
        self.relogin_callback = relogin_callback
        self.proxy_pool = proxy_pool
        self.max_failovers = max(0, int(max_failovers))
        self._relogin_lock = threading.Lock()
        self._proxy_lock = threading.Lock()
        self._city_context_lock = threading.RLock()
        self._last_relogin_time = 0.0
        self._map_cache: dict[int, tuple[float, dict]] = {}
        self._map_cache_lock = threading.Lock()
        self._map_cache_gen: int = 0
        self._map_inflight: dict[int, list[Any]] = {}
        self._map_pace_lock = threading.Lock()
        self._next_map_request_at: float = 0.0
        self._map_min_interval = max(0.0, float(map_min_interval))
        self._map_max_interval = max(self._map_min_interval, float(map_max_interval))
        self._map_current_interval = self._map_min_interval
        self._map_ok_streak: int = 0
        self._rate_limit_until: dict[str, float] = {}
        self._user_id: Optional[int] = None
        self.on_equipment_shortage: Optional[Callable[[Any], None]] = None
        self.on_equipment_recovered: Optional[Callable[[int, int], None]] = None
        headers_attr = getattr(self.session, "headers", None)
        if headers_attr is not None and hasattr(headers_attr, "update"):
            try:
                headers_attr.update({"User-Agent": USER_AGENT})
            except Exception:
                pass
        self._mount_pool()

    @staticmethod
    def _make_adapter():
        from requests.adapters import HTTPAdapter

        return HTTPAdapter(pool_connections=4, pool_maxsize=32)

    def _mount_pool(self) -> None:
        """Tăng kích thước connection pool để nhiều runner song song không phải tạo lại socket."""
        mount = getattr(self.session, "mount", None)
        if not callable(mount):
            return
        try:
            adapter = self._make_adapter()
            mount("http://", adapter)
            mount("https://", adapter)
        except Exception as e:
            logger.debug(f"Không thể cấu hình connection pool: {e}")

    @contextmanager
    def city_context(self):
        """Khóa tuần tự các thao tác phụ thuộc thành đang chọn (/api/city/current)."""
        with self._city_context_lock:
            yield

    @property
    def base_url(self) -> str:
        return f"http://sg{self.server_id}.dipan.com"

    def _headers(self, referer: Optional[str] = None) -> dict[str, str]:
        return {
            "User-Agent": USER_AGENT,
            "Accept": "text/javascript, text/html, application/xml, text/xml, */*",
            "X-Prototype-Version": "1.5.0",
            "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": self.base_url,
            "Referer": referer or (self.base_url + "/"),
        }

    def get_user_id(self) -> int:
        """Lấy userId (uid) của tài khoản từ cookie phiên hoặc cache."""
        if self._user_id:
            return self._user_id
        cookies = getattr(self.session, "cookies", None)
        if cookies is not None:
            for name in ("uid", "sg_cur_uid_1"):
                try:
                    raw = cookies.get(name) if hasattr(cookies, "get") else None
                except Exception:
                    raw = None
                if raw is not None and str(raw).isdigit() and int(raw) > 0:
                    self._user_id = int(raw)
                    return self._user_id
        # Fallback khi cookie bị thiếu (ví dụ phiên khôi phục)
        overview = self.rest_get("/api/assistant/overview")
        if isinstance(overview, dict):
            owner_id = overview.get("ownerId")
            if owner_id is not None and str(owner_id).isdigit() and int(owner_id) > 0:
                self._user_id = int(owner_id)
                return self._user_id
        return 0

    @staticmethod
    def _parse_json_body(resp: Any, log_label: str) -> Optional[dict]:
        """Parse JSON từ response, hỗ trợ định dạng không ngoặc kép như {ret:198599}."""
        try:
            return resp.json()
        except ValueError as e:
            raw_sample = getattr(resp, "text", "") or ""
            try:
                fixed_json = re.sub(r'([{,])\s*([a-zA-Z_]\w*)\s*:', r'\1"\2":', raw_sample)
                return json.loads(fixed_json)
            except Exception:
                pass
            m = re.search(r"ret:\s*(-?\d+)", raw_sample)
            if m:
                return {"ret": int(m.group(1))}
            sample = raw_sample[:200]
            logger.warning(
                f"Không thể parse JSON từ phản hồi {log_label}: {sample} (lỗi: {e})"
            )
            return None

    @staticmethod
    def _unwrap_rest_data(resp: Optional[dict]) -> Optional[dict]:
        """Giải gói trường 'data' của API REST /api/* nếu có, giữ nguyên ret/errMsg."""
        if not isinstance(resp, dict):
            return resp
        if int(resp.get("ret", -1)) == 0 and isinstance(resp.get("data"), dict):
            inner = dict(resp["data"])
            inner.setdefault("ret", 0)
            return inner
        return resp

    @staticmethod
    def _is_login_url(raw_url: Any) -> bool:
        if not isinstance(raw_url, str) or not raw_url:
            return False
        u = raw_url.strip().lower()
        return (
            "/login.html" in u
            or u.endswith("/login")
            or "/login?" in u
            or "pass.dipan.com" in u
            or "loginapi.aspx" in u
        )

    @staticmethod
    def _is_login_redirect_response(resp: Any) -> bool:
        headers = getattr(resp, "headers", None)
        location = (
            (headers.get("Location") or headers.get("location"))
            if hasattr(headers, "get")
            else None
        )
        if getattr(resp, "status_code", None) in (301, 302, 303, 307, 308) and GatewayClient._is_login_url(location):
            return True
        if GatewayClient._is_login_url(getattr(resp, "url", "")):
            return True
        for hop in getattr(resp, "history", None) or ():
            hop_headers = getattr(hop, "headers", None)
            hop_loc = (
                (hop_headers.get("Location") or hop_headers.get("location"))
                if hasattr(hop_headers, "get")
                else None
            )
            if GatewayClient._is_login_url(hop_loc):
                return True
        raw_text = (getattr(resp, "text", "") or "")[:2048].lower()
        if ("<!doctype html" in raw_text or "<html" in raw_text) and (
            "通行证登录" in raw_text or "loginapi.aspx" in raw_text or "/login.html" in raw_text
        ):
            return True
        return False

    @staticmethod
    def _try_parse_json_silent(resp: Any) -> Optional[dict]:
        try:
            parsed = resp.json()
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            raw_sample = getattr(resp, "text", "") or ""
            m = re.search(r"ret:\s*(-?\d+)", raw_sample)
            if m:
                return {"ret": int(m.group(1))}
            return None

    def _attempt_relogin(self, log_label: str, request_started_at: float) -> bool:
        if not self.relogin_callback:
            return False
        relogin_ok = False
        with self._relogin_lock:
            now = time.time()
            if self._last_relogin_time >= request_started_at or (now - self._last_relogin_time <= 3.0):
                logger.info("Phiên vừa được làm mới bởi luồng khác. Đang gửi lại yêu cầu...")
                self._user_id = None
                return True
            logger.info("Đang thử đăng nhập lại tài khoản...")
            try:
                relogin_ok = bool(self.relogin_callback())
                if relogin_ok:
                    self._last_relogin_time = time.time()
                    self._user_id = None
                    logger.info("Đăng nhập lại thành công! Đang gửi lại yêu cầu...")
                else:
                    logger.error("Đăng nhập lại thất bại.")
            except Exception as ex:
                logger.error(f"Lỗi khi thực hiện đăng nhập lại: {ex}")
                relogin_ok = False
        return relogin_ok

    def _try_proxy_failover(self) -> bool:
        if not (self.proxy_pool and getattr(self.session, "proxies", None)):
            return False
        logger.warning("Phát hiện sự cố kết nối Proxy/Gateway. Đang kích hoạt Proxy Failover...")
        with self._proxy_lock:
            new_ep = self.proxy_pool.failover(self.session)
        if new_ep:
            logger.info(f"Đã chuyển sang proxy mới: {new_ep.display_name}. Đang thử lại yêu cầu...")
            return True
        return False

    @staticmethod
    def _parse_retry_after(resp: Any) -> Optional[float]:
        headers = getattr(resp, "headers", None)
        if not hasattr(headers, "get"):
            return None
        raw = headers.get("Retry-After") or headers.get("retry-after")
        if raw is None:
            return None
        try:
            val = float(str(raw).strip())
        except (TypeError, ValueError):
            return None
        if val <= 0:
            return None
        return max(0.5, min(30.0, val))

    def _acquire_map_pace_slot(self) -> float:
        with self._map_pace_lock:
            now = time.monotonic()
            rl_until = self._rate_limit_until.get(MAP_QUERY_LOG_LABEL, 0.0)
            slot_time = max(now, self._next_map_request_at, rl_until)
            wait = max(0.0, slot_time - now)
            self._next_map_request_at = slot_time + self._map_current_interval
            return wait

    def _wait_for_rate_limit(self, log_label: str) -> None:
        with self._map_pace_lock:
            until = self._rate_limit_until.get(log_label, 0.0)
            wait = max(0.0, until - time.monotonic())
        if wait > 0:
            self._sleep(wait)

    def _record_rate_limit(self, log_label: str, base_delay: float) -> float:
        with self._map_pace_lock:
            now = time.monotonic()
            if log_label == MAP_QUERY_LOG_LABEL:
                self._map_ok_streak = 0
                self._map_current_interval = min(
                    self._map_max_interval, max(self._map_current_interval * 1.5, 0.5)
                )
            min_until = now + max(0.0, float(base_delay))
            prev_until = self._rate_limit_until.get(log_label, 0.0)
            if log_label == MAP_QUERY_LOG_LABEL:
                retry_slot = max(min_until, self._next_map_request_at)
                self._rate_limit_until[log_label] = max(prev_until, min_until)
                self._next_map_request_at = retry_slot + self._map_current_interval
                return max(0.0, retry_slot - now)
            self._rate_limit_until[log_label] = max(prev_until, min_until)
            return max(0.0, min_until - now)

    def _record_map_success(self) -> None:
        with self._map_pace_lock:
            self._map_ok_streak += 1
            if self._map_ok_streak >= 20 and self._map_current_interval > self._map_min_interval:
                self._map_ok_streak = 0
                self._map_current_interval = max(self._map_min_interval, self._map_current_interval * 0.9)

    def _request(
        self,
        method: str,
        url: str,
        *,
        data: Any = None,
        params: Optional[dict] = None,
        referer: Optional[str] = None,
        log_label: str = "",
        accept_json: bool = False,
        retry_on_error: bool = True,
    ) -> Optional[dict]:
        """Thực thi HTTP request với retry 429/502/503/504, pacing bản đồ, proxy failover, HTTP 400 JSON và relogin 198599."""
        headers = self._headers(referer=referer)
        if accept_json:
            headers["Accept"] = "application/json, text/javascript, */*; q=0.01"
        if method.upper() == "GET":
            headers.pop("Content-Type", None)

        allow_retry = bool(retry_on_error)
        relogin_attempted = False
        failovers_used = 0
        rate_limit_retries = 0
        max_rl_retries = max(0, int(self.max_retries))
        just_slept_rate_limit = False
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            if just_slept_rate_limit:
                just_slept_rate_limit = False
            elif attempt == 1 and rate_limit_retries == 0:
                if log_label == MAP_QUERY_LOG_LABEL:
                    pace_wait = self._acquire_map_pace_slot()
                    if pace_wait > 0:
                        self._sleep(pace_wait)
                else:
                    self._wait_for_rate_limit(log_label)
            else:
                self._wait_for_rate_limit(log_label)
            request_started_at = time.time()
            try:
                if method.upper() == "GET":
                    resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
                else:
                    resp = self.session.post(url, data=data, headers=headers, timeout=self.timeout)
            except Exception as e:
                if not allow_retry:
                    logger.warning(
                        f"Lỗi mạng khi gọi {log_label} (không retry lệnh không idempotent): {e}"
                    )
                    return None
                logger.warning(f"Lỗi mạng khi gọi {log_label} (lần {attempt}/{self.max_retries}): {e}")
                err_str = str(e).lower()
                if (
                    failovers_used < self.max_failovers
                    and any(k in err_str for k in ("proxy", "connect", "timeout", "reset", "refused", "eof"))
                    and self._try_proxy_failover()
                ):
                    failovers_used += 1
                    attempt -= 1
                    self._sleep(0.5)
                    continue
                self._sleep(0.5)
                continue

            if resp.status_code in (502, 503, 504) and not allow_retry:
                logger.warning(
                    f"Máy chủ trả về HTTP {resp.status_code} cho {log_label} (không retry lệnh không idempotent)"
                )
                return None

            if resp.status_code in (502, 504) and failovers_used < self.max_failovers:
                if self._try_proxy_failover():
                    failovers_used += 1
                    attempt -= 1
                    self._sleep(0.5)
                    continue

            if resp.status_code in (502, 503, 504):
                logger.warning(
                    f"Máy chủ trả về HTTP {resp.status_code} cho {log_label} (lần {attempt}/{self.max_retries})"
                )
                if attempt < self.max_retries:
                    self._sleep(0.5 * attempt)
                continue

            if resp.status_code == 429:
                parsed_429 = self._try_parse_json_silent(resp)
                is_unexecuted_429 = isinstance(parsed_429, dict) and parsed_429.get("ret") == RET_RATE_LIMITED
                can_retry_429 = allow_retry or is_unexecuted_429
                retry_after = self._parse_retry_after(resp)
                if can_retry_429 and rate_limit_retries < max_rl_retries:
                    rate_limit_retries += 1
                    attempt -= 1
                    base_wait = retry_after if retry_after is not None else min(8.0, 1.0 * (2 ** (rate_limit_retries - 1)))
                    actual_wait = self._record_rate_limit(log_label, base_wait)
                    tag = ", ret=8398" if is_unexecuted_429 else ""
                    logger.info(
                        f"Máy chủ giới hạn tần suất (HTTP 429{tag}) cho {log_label}, "
                        f"chờ {actual_wait:.2f}s rồi thử lại ({rate_limit_retries}/{max_rl_retries})..."
                    )
                    self._sleep(actual_wait)
                    just_slept_rate_limit = True
                    continue
                self._record_rate_limit(log_label, retry_after or 1.0)
                raw_sample = getattr(resp, "text", "") or ""
                sample = raw_sample[:200]
                logger.warning(f"Máy chủ trả về HTTP 429 cho {log_label}: {sample}")
                return None

            session_expired = False
            if resp.status_code == 401:
                parsed_401 = self._try_parse_json_silent(resp)
                if isinstance(parsed_401, dict) and parsed_401.get("ret") == RET_SESSION_EXPIRED:
                    result = parsed_401
                else:
                    result = {"ret": RET_SESSION_EXPIRED, "msg": "HTTP 401"}
                session_expired = True
            elif self._is_login_redirect_response(resp):
                result = {"ret": RET_SESSION_EXPIRED, "msg": "login_redirect"}
                session_expired = True
            else:
                if resp.status_code not in (200, 400):
                    raw_sample = getattr(resp, "text", "")
                    sample = raw_sample[:200] if raw_sample else ""
                    logger.warning(f"Máy chủ trả về HTTP {resp.status_code} cho {log_label}: {sample}")
                    return None
                result = self._parse_json_body(resp, log_label)

            if session_expired or (isinstance(result, dict) and result.get("ret") == RET_SESSION_EXPIRED):
                logger.warning(f"Phiên đăng nhập đã hết hạn (mã ret={RET_SESSION_EXPIRED}) khi gọi {log_label}.")
                if self.relogin_callback and not relogin_attempted:
                    relogin_attempted = True
                    if self._attempt_relogin(log_label, request_started_at):
                        need_uid_refresh = (
                            (isinstance(params, dict) and params.get("userId") in (0, "0"))
                            or (isinstance(data, dict) and data.get("userId") in (0, "0"))
                        )
                        if need_uid_refresh:
                            new_uid = self.get_user_id()
                            if new_uid:
                                if isinstance(params, dict) and params.get("userId") in (0, "0"):
                                    params = dict(params)
                                    params["userId"] = str(new_uid) if isinstance(params["userId"], str) else new_uid
                                if isinstance(data, dict) and data.get("userId") in (0, "0"):
                                    data = dict(data)
                                    data["userId"] = str(new_uid) if isinstance(data["userId"], str) else new_uid
                        attempt -= 1
                        self._sleep(0.5)
                        continue
                return result

            if isinstance(result, dict) and result.get("ret") == RET_RATE_LIMITED:
                if rate_limit_retries < max_rl_retries:
                    rate_limit_retries += 1
                    attempt -= 1
                    base_wait = min(8.0, 1.0 * (2 ** (rate_limit_retries - 1)))
                    actual_wait = self._record_rate_limit(log_label, base_wait)
                    logger.info(
                        f"Máy chủ giới hạn tần suất (ret={RET_RATE_LIMITED}) cho {log_label}, "
                        f"chờ {actual_wait:.2f}s rồi thử lại ({rate_limit_retries}/{max_rl_retries})..."
                    )
                    self._sleep(actual_wait)
                    just_slept_rate_limit = True
                    continue

            if resp.status_code == 400:
                if not isinstance(result, dict):
                    return None
                # HTTP 400 JSON từ Server 58 (vd ret=8105, 8599, 8601) giữ nguyên để caller xử lý
                if logger.isEnabledFor(logging.DEBUG):
                    logger.debug(f"HTTP 400 JSON từ {log_label}: {result}")
                return result

            if isinstance(result, dict):
                ret = result.get("ret")
                if ret is not None and ret != 0:
                    if log_label.startswith("OPT.ashx?id=63") and ret == 86:
                        logger.info("Phần thưởng chuyên cần đã được nhận hôm nay (mã ret=86).")
                    else:
                        err_msg = result.get("errMsg")
                        extra = f" ({err_msg})" if err_msg else ""
                        logger.warning(
                            f"Máy chủ trả về mã lỗi ret={ret}{extra} cho {log_label} | Data: {data or params} | Response: {result}"
                        )
                elif logger.isEnabledFor(logging.DEBUG):
                    logger.debug(f"Response {log_label}: {result}")
            if log_label == MAP_QUERY_LOG_LABEL and resp.status_code == 200:
                self._record_map_success()
            return result

        logger.error(f"Thất bại hoàn toàn sau {self.max_retries} lần gọi {log_label}")
        return None

    def call(
        self,
        endpoint: str,
        api_id: int,
        data: Any,
        referer: Optional[str] = None,
        query_suffix: Optional[str] = None,
        retry_on_error: Optional[bool] = None,
    ) -> Optional[dict]:
        """POST tới /GateWay/<endpoint>?id=<api_id>. Không retry lệnh không idempotent."""
        url = f"{self.base_url}/GateWay/{endpoint}?id={api_id}"
        if query_suffix:
            url = f"{url}&{query_suffix}"
        log_label = f"{endpoint}?id={api_id}"
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"Request: POST {log_label} | Data: {data}")
        allow_retry = (
            (endpoint, int(api_id)) not in NON_IDEMPOTENT_APIS
            if retry_on_error is None
            else bool(retry_on_error)
        )
        return self._request(
            "POST",
            url,
            data=data,
            referer=referer,
            log_label=log_label,
            retry_on_error=allow_retry,
        )

    def call_read_checked(
        self,
        endpoint: str,
        api_id: int,
        data: Any = None,
        *,
        validator: Optional[Callable[[dict], bool]] = None,
        max_attempts: int = 3,
        retry_delay: float = 0.3,
        referer: Optional[str] = None,
    ) -> Optional[dict]:
        """Gọi API đọc `*.ashx?id=<api_id>` và thử lại tối đa `max_attempts` lượt khi lỗi."""
        return call_read_api(
            self,
            endpoint,
            api_id,
            data,
            validator=validator,
            max_attempts=max_attempts,
            retry_delay=retry_delay,
            sleep_fn=self._sleep,
            referer=referer,
        )

    def get_html(
        self,
        path: str,
        *,
        params: Optional[dict] = None,
        referer: Optional[str] = None,
    ) -> Optional[str]:
        """GET trang HTML nội bộ (vd /Interfaces/Alliance_npc_cities.aspx) với auto-relogin khi hết phiên."""
        url = f"{self.base_url}{path}"
        log_label = f"GET {path}"
        headers = self._headers(referer=referer)
        headers.pop("Content-Type", None)
        relogin_attempted = False
        failovers_used = 0
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            request_started_at = time.time()
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except Exception as e:
                logger.warning(f"Lỗi mạng khi gọi {log_label} (lần {attempt}/{self.max_retries}): {e}")
                err_str = str(e).lower()
                if (
                    failovers_used < self.max_failovers
                    and any(k in err_str for k in ("proxy", "connect", "timeout", "reset", "refused", "eof"))
                    and self._try_proxy_failover()
                ):
                    failovers_used += 1
                    attempt -= 1
                    self._sleep(0.5)
                    continue
                if attempt < self.max_retries:
                    self._sleep(0.5 * attempt)
                continue

            status = getattr(resp, "status_code", 200)
            if status in (502, 504) and failovers_used < self.max_failovers:
                if self._try_proxy_failover():
                    failovers_used += 1
                    attempt -= 1
                    self._sleep(0.5)
                    continue
            if status in (502, 503, 504):
                logger.warning(f"Máy chủ trả về HTTP {status} cho {log_label} (lần {attempt}/{self.max_retries})")
                if attempt < self.max_retries:
                    self._sleep(0.5 * attempt)
                continue

            if status == 401 or self._is_login_redirect_response(resp):
                logger.warning(f"Phiên đăng nhập đã hết hạn (mã ret={RET_SESSION_EXPIRED}) khi gọi {log_label}.")
                if self.relogin_callback and not relogin_attempted:
                    relogin_attempted = True
                    if self._attempt_relogin(log_label, request_started_at):
                        attempt -= 1
                        self._sleep(0.5)
                        continue
                return None

            if status != 200:
                logger.warning(f"Tải {path} thất bại (HTTP {status})")
                return None

            try:
                resp.encoding = "utf-8"
            except Exception:
                pass
            return getattr(resp, "text", "")

        logger.error(f"Thất bại hoàn toàn sau {self.max_retries} lần gọi {log_label}")
        return None

    def rest_get(
        self,
        path: str,
        params: Optional[dict] = None,
        referer: Optional[str] = None,
    ) -> Optional[dict]:
        """GET tới endpoint REST /api/* của Server 58."""
        url = f"{self.base_url}{path}"
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"Request: GET {path} | Params: {params}")
        return self._request(
            "GET", url, params=params, referer=referer, log_label=f"GET {path}", accept_json=True
        )

    def rest_post(
        self,
        path: str,
        data: Optional[dict] = None,
        referer: Optional[str] = None,
        retry_on_error: bool = True,
    ) -> Optional[dict]:
        """POST tới endpoint REST /api/* của Server 58."""
        url = f"{self.base_url}{path}"
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"Request: POST {path} | Data: {data}")
        return self._request(
            "POST",
            url,
            data=data,
            referer=referer,
            log_label=f"POST {path}",
            accept_json=True,
            retry_on_error=retry_on_error,
        )

    def optimization(
        self,
        action: str,
        data: Optional[dict] = None,
        referer: Optional[str] = None,
    ) -> Optional[dict]:
        """POST tới /GateWay/Optimization.ashx?action=<action> (mở rương lô, phân trang trang bị)."""
        url = f"{self.base_url}/GateWay/Optimization.ashx?action={action}"
        log_label = f"Optimization.ashx?action={action}"
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"Request: POST {log_label} | Data: {data}")
        return self._request(
            "POST", url, data=data or {}, referer=referer, log_label=log_label, accept_json=True
        )

    def city_list(self) -> Optional[dict]:
        """GET /api/city/list?userId=<uid>."""
        return self.rest_get("/api/city/list", {"userId": self.get_user_id()})

    def city_info(self, city_id: int) -> Optional[dict]:
        """GET /api/city/info?userId=<uid>&cityId=<city_id> -> giải gói data."""
        resp = self.rest_get("/api/city/info", {"userId": self.get_user_id(), "cityId": int(city_id)})
        return self._unwrap_rest_data(resp)

    def resource_info(self, city_id: int) -> Optional[dict]:
        """GET /api/resource/info?userId=<uid>&cityTentId=<city_id> -> giải gói data."""
        resp = self.rest_get("/api/resource/info", {"userId": self.get_user_id(), "cityTentId": int(city_id)})
        return self._unwrap_rest_data(resp)

    def building_list(self, city_id: int) -> Optional[dict]:
        """GET /api/building/list?userId=<uid>&cityTentId=<city_id> -> giải gói data."""
        resp = self.rest_get("/api/building/list", {"userId": self.get_user_id(), "cityTentId": int(city_id)})
        return self._unwrap_rest_data(resp)

    def set_current_city(self, city_id: int) -> Optional[dict]:
        """POST /api/city/current (thay thế City.ashx?id=50)."""
        return self.rest_post("/api/city/current", {"cityTentId": str(int(city_id))})

    def update_building(self, city_id: int, pid: int, gid: int, opt_type: int = 1) -> Optional[dict]:
        """POST /api/building/update (thay thế OPT.ashx?id=65)."""
        return self.rest_post(
            "/api/building/update",
            {
                "userId": str(self.get_user_id()),
                "cityTentId": str(int(city_id)),
                "posId": str(int(pid)),
                "gid": str(int(gid)),
                "type": str(int(opt_type)),
            },
        )

    def page_building(self, city_id: int) -> Optional[dict]:
        """GET /api/city/pagebuilding (thay thế Common.ashx?id=77)."""
        resp = self.rest_get("/api/city/pagebuilding", {"userId": self.get_user_id(), "cityTentId": int(city_id)})
        return self._unwrap_rest_data(resp)

    def page_official(self, hero_type: int = 2) -> Optional[dict]:
        """GET /api/city/pageofficial (thay thế Common.ashx?id=32)."""
        resp = self.rest_get("/api/city/pageofficial", {"userId": self.get_user_id(), "heroType": int(hero_type)})
        return self._unwrap_rest_data(resp)

    def page_mytroops_list(self, city_id: int) -> Optional[dict]:
        """GET /api/city/pagemytroopslist (thay thế Common.ashx?id=76)."""
        resp = self.rest_get("/api/city/pagemytroopslist", {"userId": self.get_user_id(), "cityTentId": int(city_id)})
        return self._unwrap_rest_data(resp)

    def page_armament(self) -> Optional[dict]:
        """GET /api/city/pagearmament (thay thế Common.ashx?id=27)."""
        resp = self.rest_get("/api/city/pagearmament", {"userId": self.get_user_id()})
        return self._unwrap_rest_data(resp)

    def notify_history(self) -> Optional[dict]:
        """GET /api/notify/history (kênh thông báo hệ thống Server 58)."""
        return self.rest_get("/api/notify/history")

    def invalidate_map_cache(self, mid: Optional[int] = None) -> None:
        """Xóa cache /api/map/query cho một mid hoặc toàn bộ bản đồ."""
        with self._map_cache_lock:
            self._map_cache_gen += 1
            if mid is None:
                self._map_cache.clear()
            else:
                self._map_cache.pop(int(mid), None)

    def map_view(self, mid: int, cache_ttl: float = 0.0) -> Optional[dict]:
        """GET /api/map/query: các thực thể quanh một Mid. Có hỗ trợ TTL cache chia sẻ và singleflight giữa các runner."""
        mid_int = int(mid)
        if cache_ttl <= 0:
            return self.rest_get("/api/map/query", {"userId": self.get_user_id(), "mid": mid_int})

        now = time.monotonic()
        holder: Optional[list[Any]] = None
        is_owner = False
        gen = 0
        with self._map_cache_lock:
            entry = self._map_cache.get(mid_int)
            if entry is not None and (now - entry[0]) < cache_ttl:
                return entry[1]
            existing = self._map_inflight.get(mid_int)
            if existing is not None:
                holder = existing
            else:
                holder = [threading.Event(), None]
                self._map_inflight[mid_int] = holder
                gen = self._map_cache_gen
                is_owner = True

        if not is_owner:
            holder[0].wait(timeout=self.timeout + 15.0)
            return holder[1]

        data: Optional[dict] = None
        try:
            data = self.rest_get("/api/map/query", {"userId": self.get_user_id(), "mid": mid_int})
            return data
        finally:
            now_done = time.monotonic()
            with self._map_cache_lock:
                holder[1] = data
                if data is not None and self._map_cache_gen == gen:
                    if len(self._map_cache) > 1000:
                        expired = [k for k, (ts, _) in self._map_cache.items() if (now_done - ts) >= cache_ttl]
                        for k in expired:
                            self._map_cache.pop(k, None)
                        if len(self._map_cache) > 1000:
                            self._map_cache.clear()
                    self._map_cache[mid_int] = (now_done, data)
                if self._map_inflight.get(mid_int) is holder:
                    self._map_inflight.pop(mid_int, None)
                holder[0].set()


def gateway_city_context(gateway: Any):
    """Trả về context manager khóa ngữ cảnh thành của gateway (tương thích mock/test)."""
    ctx_fn = getattr(gateway, "city_context", None)
    if callable(ctx_fn):
        cm = ctx_fn()
        if hasattr(cm, "__enter__") and hasattr(cm, "__exit__"):
            return cm
    return nullcontext()
