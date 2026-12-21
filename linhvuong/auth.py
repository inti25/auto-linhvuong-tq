"""Đăng nhập Linh Vương (dùng chung cho CLI và GUI)."""

import time
from typing import Any, Optional
from urllib.parse import quote, urlsplit

import requests

LOGIN_URL = "http://pass.dipan.com/aspx/LoginAPI.aspx"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class LoginError(Exception):
    pass


def parse_server_id(raw: str) -> int:
    """Server ID là số nguyên dương: http://sg<server_id>.dipan.com/"""
    raw = raw.strip()
    if not raw.isdigit() or int(raw) <= 0:
        raise ValueError("Server ID phải là số nguyên dương.")
    return int(raw)


def normalize_proxy_url(
    raw: Optional[str],
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> Optional[str]:
    """Chuẩn hóa chuỗi cấu hình proxy.

    - Hỗ trợ http, https, socks5 (tự động đổi sang socks5h để giải quyết DNS từ xa).
    - Hỗ trợ cú pháp:
        + host:port
        + protocol://host:port
        + host:port:user:pass (tự động nhận diện username, password)
        + protocol://host:port:user:pass
        + user:pass@host:port
        + protocol://user:pass@host:port
    - Hỗ trợ truyền riêng username và password (tự động mã hóa ký tự đặc biệt).
    - Trả về None nếu raw rỗng.
    """
    if not raw:
        return None
    raw = raw.strip()
    if not raw:
        return None

    if "://" in raw:
        scheme, rest = raw.split("://", 1)
    else:
        scheme, rest = "http", raw

    u = (username or "").strip() or None
    p = (password or "").strip() or None

    # Tự động nhận diện định dạng dán nhanh: host:port:user:pass
    if "@" not in rest and ":" in rest:
        parts = rest.split(":")
        if len(parts) == 4:
            host, port, inline_user, inline_pwd = parts
            rest = f"{host}:{port}"
            if not u:
                u = inline_user
            if not p:
                p = inline_pwd

    # Nếu có u và/hoặc p và trong rest chưa có credentials (@)
    if "@" not in rest and (u or p):
        quoted_u = quote(u, safe="") if u else ""
        quoted_p = quote(p, safe="") if p else ""
        if quoted_u and quoted_p:
            rest = f"{quoted_u}:{quoted_p}@{rest}"
        elif quoted_u:
            rest = f"{quoted_u}@{rest}"

    candidate = f"{scheme}://{rest}"
    try:
        parsed = urlsplit(candidate)
    except Exception as e:
        raise ValueError(f"Định dạng Proxy không hợp lệ: {e}") from e

    scheme_lower = parsed.scheme.lower()
    if scheme_lower not in {"http", "https", "socks5", "socks5h"}:
        raise ValueError(
            f"Giao thức '{parsed.scheme}' không được hỗ trợ. Chỉ hỗ trợ http, https, socks5."
        )

    if not parsed.hostname:
        raise ValueError("Địa chỉ Proxy thiếu thông tin host.")
    if not parsed.port:
        raise ValueError("Địa chỉ Proxy cần chỉ định cổng (port), ví dụ: 127.0.0.1:8080.")

    if scheme_lower == "socks5":
        return parsed._replace(scheme="socks5h").geturl()
    return parsed._replace(scheme=scheme_lower).geturl()


def apply_proxy_to_session(
    session: requests.Session,
    proxy_raw: Optional[str],
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> Optional[str]:
    """Gán proxy chuẩn hóa vào requests.Session. Trả về URL proxy đã chuẩn hóa (hoặc None)."""
    normalized = normalize_proxy_url(proxy_raw, username=username, password=password)
    if normalized:
        session.proxies = {"http": normalized, "https": normalized}
    else:
        session.proxies = {}
    return normalized


def _has_sg_session_cookie(cookies: Any, server_id: int) -> bool:
    if cookies is None:
        return False
    marker = f"sg{server_id}"
    try:
        for c in cookies:
            name = getattr(c, "name", "")
            value = getattr(c, "value", "")
            domain = getattr(c, "domain", "")
            if name in ("ASP.NET_SessionId", "uid", "blcx_session") and value and marker in domain:
                return True
    except Exception:
        pass
    return False


def _has_passport_cookie(cookies: Any) -> bool:
    if cookies is None:
        return False
    try:
        for c in cookies:
            name = getattr(c, "name", "")
            value = getattr(c, "value", "")
            domain = getattr(c, "domain", "")
            if name in ("dipan_3g", "sg_tag", "5show_user_id") and value and "dipan.com" in domain:
                return True
    except Exception:
        pass
    return False


def login(
    session: requests.Session,
    server_id: int,
    username: str,
    password: str,
    proxy: Optional[str] = None,
    proxy_user: Optional[str] = None,
    proxy_pass: Optional[str] = None,
) -> None:
    """Đăng nhập tài khoản vào cổng pass.dipan.com và kích hoạt phiên tại sg<server_id>.dipan.com."""
    if proxy is not None:
        apply_proxy_to_session(session, proxy, username=proxy_user, password=proxy_pass)

    headers_attr = getattr(session, "headers", None)
    if headers_attr is not None and hasattr(headers_attr, "update"):
        try:
            headers_attr.update({"User-Agent": USER_AGENT})
        except Exception:
            pass

    cookies = getattr(session, "cookies", None)
    if cookies is not None and hasattr(cookies, "clear"):
        try:
            cookies.clear()
        except Exception:
            pass

    try:
        resp = session.post(
            LOGIN_URL,
            data={
                "LoginType1": 0,
                "UserName1": username,
                "Password1": password,
                "callback": f"http://sg{server_id}.dipan.com",
            },
            headers={
                "User-Agent": USER_AGENT,
                "Referer": LOGIN_URL,
            },
            timeout=30,
        )
        if "登录成功" not in resp.text:
            text_lower = resp.text.lower()
            if resp.status_code == 403 or "forbidden" in text_lower or "invalid_ip" in text_lower:
                snippet = resp.text.strip().replace("\r", " ").replace("\n", " ")[:120]
                raise LoginError(f"Proxy từ chối kết nối (HTTP {resp.status_code}): {snippet}")
            if "验证码不正确" in resp.text:
                raise LoginError("Đăng nhập thất bại: Máy chủ yêu cầu mã xác nhận (Captcha) hoặc tài khoản bị tạm khóa kiểm tra.")
            if "用户名或密码不正确" in resp.text:
                raise LoginError("Đăng nhập thất bại: Sai tên tài khoản hoặc mật khẩu.")
            raise LoginError(f"Đăng nhập thất bại: Sai tài khoản hoặc mật khẩu (HTTP {resp.status_code}).")

        login_url_server = f"http://sg{server_id}.dipan.com/login"
        final_url = None
        redirected_off_server = False
        max_login_attempts = 5
        for attempt in range(max_login_attempts):
            get_resp = session.get(login_url_server, timeout=30)
            status = getattr(get_resp, "status_code", 200)
            if status == 403:
                raise LoginError(
                    f"Máy chủ game sg{server_id}.dipan.com từ chối kết nối (HTTP 403 Forbidden)."
                )
            final_url = getattr(get_resp, "url", None)
            has_sg_session = _has_sg_session_cookie(cookies, server_id)
            has_passport = _has_passport_cookie(cookies)
            redirected_off_server = (
                isinstance(final_url, str)
                and bool(final_url.strip())
                and (f"sg{server_id}.dipan.com" not in final_url.lower())
            )
            if (
                attempt < max_login_attempts - 1
                and not has_sg_session
                and (status in (502, 503, 504) or redirected_off_server or has_passport)
            ):
                time.sleep(min(2.0, 0.75 * (attempt + 1)))
                continue
            break

        if not _has_sg_session_cookie(cookies, server_id) and (
            redirected_off_server or _has_passport_cookie(cookies)
        ):
            raise LoginError(
                f"Máy chủ game sg{server_id}.dipan.com không cấp phiên đăng nhập sau khi xác thực "
                f"(URL cuối: {final_url}). Vui lòng thử lại."
            )
    except LoginError:
        raise
    except requests.exceptions.ProxyError as e:
        raise LoginError(
            f"Lỗi kết nối Proxy: Không thể kết nối tới máy chủ qua proxy ({e})."
        ) from e
    except requests.exceptions.ConnectTimeout as e:
        if session.proxies:
            raise LoginError(
                f"Lỗi kết nối Proxy: Hết thời gian chờ kết nối qua proxy ({e})."
            ) from e
        raise LoginError(f"Lỗi mạng: Hết thời gian chờ kết nối ({e}).") from e
    except requests.RequestException as e:
        err_msg = str(e)
        if session.proxies and any(k in err_msg.lower() for k in ("proxy", "socks")):
            raise LoginError(f"Lỗi kết nối Proxy: {e}") from e
        raise LoginError(f"Lỗi mạng: {e}") from e
