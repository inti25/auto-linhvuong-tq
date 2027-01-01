"""Ứng dụng FastAPI + WebSocket cho Bảng Điều Khiển Web Linh Vương (ADR-0038 & ADR-0039)."""

import asyncio
from contextlib import asynccontextmanager
import hashlib
from pathlib import Path
import sys
from typing import Any, Optional
import urllib.parse

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..armament import ALL_SCOPES as ARM_ALL_SCOPES, SCOPE_NAMES as ARM_SCOPE_NAMES
from ..auth import LoginError
from ..battle import ATTACK_ACTION_COMBO_OPTIONS, ATTACK_ACTION_MODE_OPTIONS, FORMATION_NAMES, STRATAGEMS
from ..market import BOX_OPTION_IDS, BOX_OPTION_LABELS
from ..helper_caller import HelperCallerError
from ..generals import (
    ADD_POINT_MODE_LABELS,
    ADD_POINT_MODE_PAIR_1_3,
    ADD_POINT_MODES,
    ADD_POINTS_MAX_STEP,
    ADD_POINTS_MIN_STEP,
    EQUIP_VAN_PRIORITY_DEFAULT,
    EQUIP_VAN_PRIORITY_OPTIONS,
    EQUIP_VO_PRIORITY_DEFAULT,
    EQUIP_VO_PRIORITY_OPTIONS,
    RENAME_MAX_WIDTH,
    RENAME_STATUS_BLOCKED,
    is_max_add_mode,
)
from ..logger import list_log_files, read_log_tail
from ..paths import logs_dir
from ..proxy import DEFAULT_FREE_PROXY_URL
from ..runtime import AUTO_START_TASK_LABELS, LOG_CHANNELS, AccountSession, WorkspaceManager
from ..security import SESSION_COOKIE_NAME, VaultError, WebAdminAuth
from ..tasks.army_upgrade import ARMY_UPGRADE_ORDER, ARMY_UPGRADE_PAIRS
from ..tasks.base import CaptchaRequired
from ..tasks.binh_man import MAN_TARGET_OPTIONS
from ..tasks.building import BUILDING_NAMES, CHEST_MAPPING, chest_needs_city_switch
from ..tasks.crafting import WEAPONS_DATA
from ..tasks.logistics import TRANSFER_WEAPONS_DATA
from ..tasks.research import TECH_NAMES
from ..tasks.thao_phat import THAOPHAT_MISSIONS

def _resolve_static_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "linhvuong" / "web" / "static"
        if cand.is_dir():
            return cand
    return Path(__file__).resolve().parent / "static"


STATIC_DIR = _resolve_static_dir()
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _static_asset_version(filename: str) -> str:
    try:
        return hashlib.sha256((STATIC_DIR / filename).read_bytes()).hexdigest()[:12]
    except OSError:
        return "0"


class NoCacheStaticFiles(StaticFiles):
    """Đính kèm `Cache-Control: no-cache` để trình duyệt luôn kiểm tra ETag sau nâng cấp."""

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class AdminLoginRequest(BaseModel):
    username: str = "admin"
    password: str = ""


class AdminPasswordChangeRequest(BaseModel):
    current_password: str = ""
    new_password: str
    new_username: Optional[str] = None


class AccountConfigRequest(BaseModel):
    server_id: int
    username: str
    password: str = ""
    proxy_url: str = ""
    proxy: str = ""
    proxy_user: str = ""
    proxy_pass: str = ""
    save_to_vault: Optional[bool] = None
    auto_resume: bool = True
    auto_start_tasks: Optional[list[str]] = None
    old_key: Optional[str] = None


class GameLoginRequest(BaseModel):
    server_id: int
    username: str
    password: str = ""
    proxy_url: str = ""
    proxy: str = ""
    proxy_user: str = ""
    proxy_pass: str = ""
    save_to_vault: bool = False
    auto_resume: bool = True
    auto_start_tasks: Optional[list[str]] = None
    old_key: Optional[str] = None


class VaultUpdateRequest(BaseModel):
    save: bool = True
    password: str = ""


class AutoStartUpdateRequest(BaseModel):
    auto_resume: bool = True
    auto_start_tasks: list[str] = []
    save_to_vault: Optional[bool] = None
    password: str = ""


class ProxyTestRequest(BaseModel):
    proxy_url: str


class GoiManCallerRequest(BaseModel):
    username: str
    password: str = ""
    save_to_vault: Optional[bool] = None


class WebSocketHub:
    """Điều phối phát sự kiện thời gian thực từ luồng nền sang các WebSocket client."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    def publish_from_thread(self, account_key: str, event_type: str, payload: dict) -> None:
        loop = self._loop
        if not loop or loop.is_closed() or not self._clients:
            return
        message = {"account_key": account_key, "event": event_type, "payload": payload}
        try:
            loop.call_soon_threadsafe(lambda: asyncio.create_task(self._broadcast(message)))
        except RuntimeError:
            pass

    async def _broadcast(self, message: dict) -> None:
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


def create_app(
    *,
    workspace: Optional[WorkspaceManager] = None,
    auth: Optional[WebAdminAuth] = None,
    data_dir: Optional[str | Path] = None,
    host: str = "127.0.0.1",
    allow_no_auth: bool = False,
    auto_restore: bool = True,
) -> FastAPI:
    """Khởi tạo FastAPI app gắn WorkspaceManager và WebAdminAuth."""
    hub = WebSocketHub()
    owned_workspace = workspace is None
    ws_manager = workspace or WorkspaceManager(data_dir=data_dir, acquire_lock=True)
    admin_auth = auth or WebAdminAuth(data_dir=ws_manager.data_dir, host=host, allow_no_auth=allow_no_auth)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        hub.bind_loop(asyncio.get_running_loop())
        ws_manager.subscribe(hub.publish_from_thread)
        if auto_restore:
            try:
                ws_manager.auto_restore_on_startup()
            except Exception:
                pass
        try:
            yield
        finally:
            ws_manager.unsubscribe(hub.publish_from_thread)
            if owned_workspace:
                ws_manager.graceful_shutdown()

    app = FastAPI(title="Linh Vương Auto Web Dashboard", version="1.0.4", lifespan=lifespan)
    app.state.workspace = ws_manager
    app.state.auth = admin_auth
    app.state.hub = hub

    if STATIC_DIR.is_dir():
        app.mount("/static", NoCacheStaticFiles(directory=str(STATIC_DIR)), name="static")

    def require_admin(request: Request) -> None:
        if not admin_auth.auth_enabled:
            return
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not admin_auth.verify_session_token(token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Phiên quản trị chưa đăng nhập hoặc đã hết hạn.",
            )

    def _get_session(account_key: str) -> AccountSession:
        decoded_key = urllib.parse.unquote(account_key)
        try:
            return ws_manager.get_session(decoded_key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # -------------------------------------------------------------------------
    # HEALTH & STATIC ROOT
    # -------------------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "auth_enabled": admin_auth.auth_enabled}

    @app.get("/", response_class=HTMLResponse)
    def index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.is_file():
            return HTMLResponse("<h1>Linh Vương Web Dashboard</h1><p>Thiếu tệp giao diện tĩnh.</p>")
        html = index_file.read_text(encoding="utf-8")
        html = html.replace('src="/static/app.js"', f'src="/static/app.js?v={_static_asset_version("app.js")}"')
        html = html.replace('href="/static/styles.css"', f'href="/static/styles.css?v={_static_asset_version("styles.css")}"')
        return HTMLResponse(
            content=html,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @app.get("/assets/{asset_name}")
    def get_root_asset(asset_name: str):
        allowed = {"qrcode.png", "linhvuong.png", "linhvuong_menu.png"}
        if asset_name not in allowed:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài nguyên.")
        meipass = getattr(sys, "_MEIPASS", None)
        candidates = [PROJECT_ROOT / asset_name, Path(asset_name)]
        if meipass:
            candidates.insert(0, Path(meipass) / asset_name)
        for candidate in candidates:
            if candidate.is_file():
                return FileResponse(candidate)
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp tài nguyên.")

    # -------------------------------------------------------------------------
    # PHIÊN QUẢN TRỊ WEB (WEB ADMIN AUTH)
    # -------------------------------------------------------------------------
    @app.get("/api/auth/status")
    def auth_status(request: Request) -> dict:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        return {
            "auth_enabled": admin_auth.auth_enabled,
            "authenticated": admin_auth.verify_session_token(token),
            "username": admin_auth.username,
            "vault_unlocked": ws_manager.vault.is_unlocked(),
        }

    @app.post("/api/auth/login")
    def auth_login(payload: AdminLoginRequest, response: Response) -> dict:
        if not admin_auth.verify_credentials(payload.username, payload.password):
            raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu quản trị.")
        token = admin_auth.create_session_token()
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            max_age=7 * 24 * 3600,
        )
        return {"ok": True, "username": admin_auth.username}

    @app.post("/api/auth/logout")
    def auth_logout(response: Response) -> dict:
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"ok": True}

    @app.post("/api/auth/password", dependencies=[Depends(require_admin)])
    def auth_change_password(payload: AdminPasswordChangeRequest) -> dict:
        if admin_auth.auth_enabled and not admin_auth.verify_credentials(admin_auth.username, payload.current_password):
            raise HTTPException(status_code=400, detail="Mật khẩu hiện tại không đúng.")
        try:
            admin_auth.change_password(payload.new_password, payload.new_username)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "username": admin_auth.username}

    # -------------------------------------------------------------------------
    # METADATA DANH MỤC GAME
    # -------------------------------------------------------------------------
    @app.get("/api/meta", dependencies=[Depends(require_admin)])
    def get_metadata() -> dict:
        chests = [
            {"name": name, "needs_city": chest_needs_city_switch(name)}
            for name in CHEST_MAPPING.keys()
        ]
        weapons = [
            {"id": wid, "name": wname, "category": wcat}
            for wid, (wname, wcat) in sorted(WEAPONS_DATA.items())
        ]
        transfer_weapons = [
            {"id": wid, "name": wname, "category": wcat}
            for wid, (wname, wcat) in sorted(TRANSFER_WEAPONS_DATA.items())
        ]
        army_upgrade_weapons = [
            dict(ARMY_UPGRADE_PAIRS[wid])
            for wid in ARMY_UPGRADE_ORDER
        ]
        missions = [
            {"id": mid, "name": m["name"], "travel_time": m.get("travel_time", 300)}
            for mid, m in THAOPHAT_MISSIONS.items()
        ]
        return {
            "building_names": {str(k): v for k, v in BUILDING_NAMES.items()},
            "tech_names": [{"id": tid, "name": tname} for tid, tname in sorted(TECH_NAMES.items())],
            "missions": missions,
            "man_targets": [{"id": mid, "label": lbl} for mid, lbl in MAN_TARGET_OPTIONS],
            "chests": chests,
            "box_options": [{"id": bid, "label": BOX_OPTION_LABELS.get(bid, str(bid))} for bid in BOX_OPTION_IDS],
            "weapons": weapons,
            "transfer_weapons": transfer_weapons,
            "army_upgrade_weapons": army_upgrade_weapons,
            "attack_action_options": list(ATTACK_ACTION_COMBO_OPTIONS),
            "attack_action_modes": [{"id": code, "label": lbl} for code, lbl, _, _ in ATTACK_ACTION_MODE_OPTIONS],
            "formations": [{"id": k, "name": v} for k, v in sorted(FORMATION_NAMES.items())],
            "stratagems": [{"id": k, "name": v} for k, v in sorted(STRATAGEMS.items())],
            "first_round_stratagems": [
                {"id": sid, "label": f"{sid}. {STRATAGEMS[sid]}"} for sid in (0, 93, 95, 94)
            ],
            "default_free_proxy_url": DEFAULT_FREE_PROXY_URL,
            "log_channels": list(LOG_CHANNELS),
            "auto_start_task_options": [{"id": tid, "label": lbl} for tid, lbl in AUTO_START_TASK_LABELS],
            "vault_unlocked": ws_manager.vault.is_unlocked(),
            "armament_scopes": [{"id": s, "name": ARM_SCOPE_NAMES[s]} for s in ARM_ALL_SCOPES],
            "rename_max_width": RENAME_MAX_WIDTH,
            "rename_status_blocked": RENAME_STATUS_BLOCKED,
            "add_point_modes": [
                {"id": m, "label": ADD_POINT_MODE_LABELS[m], "is_max": is_max_add_mode(m)}
                for m in ADD_POINT_MODES
            ],
            "add_points_min_step": ADD_POINTS_MIN_STEP,
            "add_points_max_step": ADD_POINTS_MAX_STEP,
            "equip_priority_options": {
                "vo": [{"id": code, "label": lbl} for code, lbl in EQUIP_VO_PRIORITY_OPTIONS],
                "van": [{"id": code, "label": lbl} for code, lbl in EQUIP_VAN_PRIORITY_OPTIONS],
                "vo_default": EQUIP_VO_PRIORITY_DEFAULT,
                "van_default": EQUIP_VAN_PRIORITY_DEFAULT,
            },
        }

    # -------------------------------------------------------------------------
    # QUẢN LÝ ĐA TÀI KHOẢN & KHÔNG GIAN LÀM VIỆC
    # -------------------------------------------------------------------------
    @app.get("/api/accounts", dependencies=[Depends(require_admin)])
    def list_accounts() -> dict:
        return {"accounts": ws_manager.list_accounts(), "vault_unlocked": ws_manager.vault.is_unlocked()}

    @app.post("/api/accounts", dependencies=[Depends(require_admin)])
    def save_account_config(payload: AccountConfigRequest) -> dict:
        try:
            data = payload.model_dump()
            pwd = data.pop("password", "")
            save_vault = data.pop("save_to_vault", None)
            acc = ws_manager.add_or_update_account(**data)
            if save_vault is not None:
                acc = ws_manager.set_account_vault_password(
                    acc["account_key"],
                    save=bool(save_vault),
                    password=pwd,
                    auto_resume=payload.auto_resume,
                )
            return {"ok": True, "account": acc}
        except (ValueError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/vault", dependencies=[Depends(require_admin)])
    def update_account_vault(account_key: str, payload: VaultUpdateRequest) -> dict:
        key = urllib.parse.unquote(account_key)
        try:
            acc = ws_manager.set_account_vault_password(
                key,
                save=payload.save,
                password=payload.password,
            )
            return {"ok": True, "account": acc}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/accounts/{account_key}/autostart", dependencies=[Depends(require_admin)])
    def update_account_autostart(account_key: str, payload: AutoStartUpdateRequest) -> dict:
        key = urllib.parse.unquote(account_key)
        try:
            acc = ws_manager.update_account_autostart(
                key,
                auto_resume=payload.auto_resume,
                auto_start_tasks=payload.auto_start_tasks,
            )
            if payload.save_to_vault is not None:
                acc = ws_manager.set_account_vault_password(
                    key,
                    save=bool(payload.save_to_vault),
                    password=payload.password,
                    auto_resume=payload.auto_resume,
                )
            return {"ok": True, "account": acc}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/proxy-test", dependencies=[Depends(require_admin)])
    def test_proxy(payload: ProxyTestRequest) -> dict:
        try:
            return ws_manager.test_proxy_list(payload.proxy_url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/login", dependencies=[Depends(require_admin)])
    def login_game_account(payload: GameLoginRequest) -> dict:
        try:
            sess = ws_manager.login_account(**payload.model_dump())
            return {"ok": True, "snapshot": sess.get_full_snapshot()}
        except (LoginError, ValueError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/logout", dependencies=[Depends(require_admin)])
    def logout_game_account(account_key: str) -> dict:
        ws_manager.logout_account(urllib.parse.unquote(account_key))
        return {"ok": True}

    @app.delete("/api/accounts/{account_key}", dependencies=[Depends(require_admin)])
    def delete_game_account(account_key: str) -> dict:
        ws_manager.delete_account(urllib.parse.unquote(account_key))
        return {"ok": True}

    @app.post("/api/workspace/start-all", dependencies=[Depends(require_admin)])
    def start_all_accounts() -> dict:
        return {"ok": True, "started_accounts": ws_manager.start_all_accounts()}

    @app.post("/api/workspace/stop-all", dependencies=[Depends(require_admin)])
    def stop_all_accounts() -> dict:
        return {"ok": True, "stopped_accounts": ws_manager.stop_all_accounts()}

    # -------------------------------------------------------------------------
    # THAO TÁC TRONG TỪNG PHIÊN TÀI KHOẢN
    # -------------------------------------------------------------------------
    @app.get("/api/accounts/{account_key}/snapshot", dependencies=[Depends(require_admin)])
    def get_account_snapshot(account_key: str) -> dict:
        return _get_session(account_key).get_full_snapshot()

    @app.put("/api/accounts/{account_key}/profile", dependencies=[Depends(require_admin)])
    def update_account_profile(account_key: str, patch: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        return {"ok": True, "profile": sess.update_profile(patch)}

    @app.post("/api/accounts/{account_key}/profile/import", dependencies=[Depends(require_admin)])
    def import_account_profile(account_key: str, data: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        return {"ok": True, "profile": sess.import_profile(data)}

    @app.get("/api/accounts/{account_key}/profile/export", dependencies=[Depends(require_admin)])
    def export_account_profile(account_key: str):
        sess = _get_session(account_key)
        sess.save_profile()
        return FileResponse(
            sess.profile_path,
            filename=sess.profile_path.name,
            media_type="application/json",
        )

    @app.post("/api/accounts/{account_key}/roster/reload", dependencies=[Depends(require_admin)])
    def reload_account_roster(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            return {"ok": True, "roster": sess.reload_roster()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/buildings/fetch", dependencies=[Depends(require_admin)])
    def fetch_buildings(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        cid = int(body.get("city_id", 0))
        try:
            plans = sess.fetch_city_buildings(cid)
            return {"ok": True, "city_id": cid, "plans": plans, "profile": sess.profile.to_dict()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/techs/fetch", dependencies=[Depends(require_admin)])
    def fetch_techs(account_key: str, body: dict = Body(default={})) -> dict:
        sess = _get_session(account_key)
        cid = body.get("city_id")
        try:
            res = sess.fetch_city_techs(int(cid) if cid else None)
            return {"ok": True, **res, "profile": sess.profile.to_dict()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/{task_name}/start", dependencies=[Depends(require_admin)])
    def start_task(account_key: str, task_name: str) -> dict:
        sess = _get_session(account_key)
        dispatch = {
            "building": sess.start_building,
            "research": sess.start_research,
            "thaophat": sess.start_thaophat,
            "binhman": sess.start_binhman,
            "goiman": sess.start_goiman,
            "nienthu": sess.start_nienthu,
            "resource_monitor": sess.start_resource_monitor,
            "crafting": sess.start_crafting,
            "army_upgrade": sess.start_army_upgrade,
            "transfer_loop": sess.start_transfer_loop,
            "resource_transfer_loop": sess.start_resource_transfer_loop,
            "army_transfer": sess.start_army_transfer,
            "civil_leveling": sess.start_civil_leveling,
        }
        fn = dispatch.get(task_name)
        if not fn:
            raise HTTPException(status_code=404, detail=f"Tác vụ '{task_name}' không tồn tại.")
        try:
            fn()
            return {"ok": True, "summary": sess.get_status_snapshot()}
        except (ValueError, RuntimeError, LoginError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/{task_name}/stop", dependencies=[Depends(require_admin)])
    def stop_task(account_key: str, task_name: str) -> dict:
        sess = _get_session(account_key)
        dispatch = {
            "building": sess.stop_building,
            "research": sess.stop_research,
            "thaophat": sess.stop_thaophat,
            "binhman": sess.stop_binhman,
            "goiman": sess.stop_goiman,
            "nienthu": sess.stop_nienthu,
            "resource_monitor": sess.stop_resource_monitor,
            "crafting": sess.stop_crafting,
            "army_upgrade": sess.stop_army_upgrade,
            "transfer_loop": sess.stop_transfer_loop,
            "resource_transfer_loop": sess.stop_resource_transfer_loop,
            "army_transfer": sess.stop_army_transfer,
            "civil_leveling": sess.stop_civil_leveling,
        }
        fn = dispatch.get(task_name)
        if not fn:
            raise HTTPException(status_code=404, detail=f"Tác vụ '{task_name}' không tồn tại.")
        fn()
        return {"ok": True, "summary": sess.get_status_snapshot()}

    @app.post("/api/accounts/{account_key}/tasks/binhman/once", dependencies=[Depends(require_admin)])
    def binhman_once(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            sess.run_binhman_once()
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/binhman/provision", dependencies=[Depends(require_admin)])
    def binhman_provision(account_key: str, body: dict = Body(default={})) -> dict:
        sess = _get_session(account_key)
        bid = body.get("base_id")
        try:
            sess.adjust_binhman_troops(int(bid) if bid is not None else None)
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/thaophat/provision", dependencies=[Depends(require_admin)])
    def thaophat_provision(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            sess.adjust_thaophat_troops()
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/goiman/once", dependencies=[Depends(require_admin)])
    def goiman_once(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            sess.run_goiman_once()
            return {"ok": True}
        except (ValueError, RuntimeError, LoginError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/goiman/caller/credentials", dependencies=[Depends(require_admin)])
    def goiman_caller_credentials(account_key: str, payload: GoiManCallerRequest) -> dict:
        sess = _get_session(account_key)
        try:
            status_info = sess.set_goiman_caller_credentials(
                username=payload.username,
                password=payload.password,
                save_to_vault=payload.save_to_vault,
            )
            return {"ok": True, "caller": status_info}
        except (ValueError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/goiman/caller/test", dependencies=[Depends(require_admin)])
    def goiman_caller_test(account_key: str, payload: GoiManCallerRequest) -> dict:
        sess = _get_session(account_key)
        try:
            res = sess.test_goiman_caller_login(
                username=payload.username,
                password=payload.password,
                save_to_vault=payload.save_to_vault,
            )
            return {"ok": True, **res}
        except (ValueError, RuntimeError, HelperCallerError, LoginError, VaultError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/goiman/provision", dependencies=[Depends(require_admin)])
    def goiman_provision(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            sess.adjust_goiman_troops()
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/goiman/map-index/reset", dependencies=[Depends(require_admin)])
    def goiman_map_index_reset(account_key: str) -> dict:
        sess = _get_session(account_key)
        info = sess.reset_goiman_map_index()
        return {"ok": True, "map_index": info}

    @app.post("/api/accounts/{account_key}/tasks/crafting/now", dependencies=[Depends(require_admin)])
    def craft_now(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.craft_now(int(body["city_id"]))
            return {"ok": True}
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/tasks/army_upgrade/status", dependencies=[Depends(require_admin)])
    def army_upgrade_status(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            return {"ok": True, "state": sess.fetch_army_upgrade_status()}
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/tasks/army_upgrade/stocks", dependencies=[Depends(require_admin)])
    def army_upgrade_stocks(account_key: str, city_id: int) -> dict:
        sess = _get_session(account_key)
        try:
            return {"ok": True, **sess.fetch_army_upgrade_city_stocks(int(city_id))}
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/army_upgrade/now", dependencies=[Depends(require_admin)])
    def army_upgrade_now(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.run_army_upgrade_once(
                city_id=int(body["city_id"]),
                weapon_id=int(body["weapon_id"]),
                batch_mode=str(body.get("batch_mode", "max_8h")),
                amount=body.get("amount", 1000),
                reserve=body.get("reserve", 0),
            )
            return {"ok": True}
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tasks/civil_leveling/once", dependencies=[Depends(require_admin)])
    def civil_leveling_once(account_key: str) -> dict:
        sess = _get_session(account_key)
        try:
            sess.run_civil_leveling_once()
            return {"ok": True}
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/aux/explore", dependencies=[Depends(require_admin)])
    def run_explore(account_key: str, body: dict = Body(default={})) -> dict:
        sess = _get_session(account_key)
        sess.run_explore(
            use_whip=bool(body.get("use_whip", False)),
            use_coin=bool(body.get("use_coin", False)),
            turns=int(body.get("turns", 1)),
        )
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/aux/daily-reward", dependencies=[Depends(require_admin)])
    def claim_daily(account_key: str) -> dict:
        _get_session(account_key).claim_daily_reward()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/aux/comfort", dependencies=[Depends(require_admin)])
    def comfort_city(account_key: str, body: dict = Body(...)) -> dict:
        _get_session(account_key).comfort_city(int(body["city_id"]))
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/aux/tribute", dependencies=[Depends(require_admin)])
    def tribute_city(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).tribute_city(int(body["city_id"]), int(body.get("building_gid", 1)))
            return {"ok": True}
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/training/status", dependencies=[Depends(require_admin)])
    def training_status(account_key: str) -> dict:
        try:
            return {"ok": True, "training": _get_session(account_key).fetch_training_status()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/training/run", dependencies=[Depends(require_admin)])
    def training_run(account_key: str, body: dict = Body(default={})) -> dict:
        try:
            raw_type = body.get("train_type") if isinstance(body, dict) else None
            ttype = int(raw_type) if raw_type not in (None, "", 0, "0") else None
            _get_session(account_key).run_training_now(ttype)
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/aux/city-weapons", dependencies=[Depends(require_admin)])
    def aux_city_weapons(account_key: str, city_id: int) -> dict:
        try:
            items = _get_session(account_key).fetch_city_weapons(int(city_id))
            return {"ok": True, "city_id": int(city_id), "items": items}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/aux/transfer", dependencies=[Depends(require_admin)])
    def transfer_army(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).transfer_army(
                int(body["from_city_id"]),
                int(body["to_city_id"]),
                int(body["army_id"]),
                int(body["amount"]),
            )
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/aux/resolve-market-dest", dependencies=[Depends(require_admin)])
    def resolve_market_dest(account_key: str, body: dict = Body(...)) -> dict:
        try:
            resolved = _get_session(account_key).resolve_market_destination(
                int(body["from_city_id"]),
                int(body["dest_x"]),
                int(body["dest_y"]),
            )
            return {"ok": True, **resolved}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/aux/transfer-resources", dependencies=[Depends(require_admin)])
    def transfer_resources(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).transfer_resources_once(body)
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/aux/army-transfer/start", dependencies=[Depends(require_admin)])
    def army_transfer_start(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).start_army_transfer(
                from_city_id=int(body["from_city_id"]),
                to_city_id=int(body["to_city_id"]),
                weapon_id=int(body["weapon_id"]),
                general_ids=[int(g) for g in body.get("general_ids", [])],
                loop=bool(body.get("loop", True)),
            )
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/aux/army-transfer/stop", dependencies=[Depends(require_admin)])
    def army_transfer_stop(account_key: str) -> dict:
        _get_session(account_key).stop_army_transfer()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/chests/start", dependencies=[Depends(require_admin)])
    def chests_start(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.start_batch_open_chest(
                str(body["chest_name"]),
                int(body["times"]),
                int(body["city_id"]) if body.get("city_id") else None,
            )
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/chests/stop", dependencies=[Depends(require_admin)])
    def chests_stop(account_key: str) -> dict:
        _get_session(account_key).stop_batch_open_chest()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/ditrai/start", dependencies=[Depends(require_admin)])
    def ditrai_start(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.start_ditrai(int(body["camp_id"]), int(body["dest_x"]), int(body["dest_y"]))
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/ditrai/stop", dependencies=[Depends(require_admin)])
    def ditrai_stop(account_key: str) -> dict:
        _get_session(account_key).stop_ditrai()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/morale/start", dependencies=[Depends(require_admin)])
    def morale_start(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.start_morale_training(
                [int(x) for x in body.get("general_ids", [])],
                int(body.get("target_morale", 100)),
            )
            return {"ok": True}
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/morale/stop", dependencies=[Depends(require_admin)])
    def morale_stop(account_key: str) -> dict:
        _get_session(account_key).stop_morale_training()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/reward/preview", dependencies=[Depends(require_admin)])
    def reward_preview(account_key: str) -> dict:
        try:
            return {"ok": True, **_get_session(account_key).preview_reward_all()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/reward/run", dependencies=[Depends(require_admin)])
    def reward_run(account_key: str) -> dict:
        try:
            return {"ok": True, **_get_session(account_key).run_reward_all()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tactician/run", dependencies=[Depends(require_admin)])
    def tactician_run(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.run_tactician_action(
                str(body["mode"]),
                [int(x) for x in body.get("general_ids", [])],
                bool(body.get("reassign", False)),
            )
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/tactician/stop", dependencies=[Depends(require_admin)])
    def tactician_stop(account_key: str) -> dict:
        _get_session(account_key).stop_tactician_action()
        return {"ok": True}

    @app.get("/api/accounts/{account_key}/equip/inventory", dependencies=[Depends(require_admin)])
    def equip_inventory(account_key: str) -> dict:
        try:
            return {"ok": True, "inventory": _get_session(account_key).fetch_equip_inventory()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/equip/run", dependencies=[Depends(require_admin)])
    def equip_run(account_key: str, body: dict = Body(...)) -> dict:
        sess = _get_session(account_key)
        try:
            sess.run_equip_action(
                str(body["mode"]),
                [int(x) for x in body.get("general_ids", [])],
                bool(body.get("reassign", False)),
                vo_stat_priority=body.get("vo_stat_priority"),
                van_stat_priority=body.get("van_stat_priority"),
            )
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/equip/stop", dependencies=[Depends(require_admin)])
    def equip_stop(account_key: str) -> dict:
        _get_session(account_key).stop_equip_action()
        return {"ok": True}

    @app.get("/api/accounts/{account_key}/enhance/resources", dependencies=[Depends(require_admin)])
    def enhance_resources(account_key: str) -> dict:
        try:
            return {"ok": True, "resources": _get_session(account_key).fetch_enhance_resources()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/enhance/items", dependencies=[Depends(require_admin)])
    def enhance_items(account_key: str, equip_type: int = 1) -> dict:
        try:
            return {"ok": True, **_get_session(account_key).fetch_enhance_items(equip_type)}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/enhance/materials", dependencies=[Depends(require_admin)])
    def enhance_materials(account_key: str, item_id: int) -> dict:
        try:
            return {"ok": True, **_get_session(account_key).fetch_enhance_materials(item_id)}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/enhance/start", dependencies=[Depends(require_admin)])
    def enhance_start(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).start_enhance(body)
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/enhance/destroy", dependencies=[Depends(require_admin)])
    def enhance_destroy(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).start_destroy_equipment(body)
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/enhance/stop", dependencies=[Depends(require_admin)])
    def enhance_stop(account_key: str) -> dict:
        _get_session(account_key).stop_enhance()
        return {"ok": True}

    def _bad_req(fn):
        try:
            return fn()
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/accounts/{account_key}/armament/snapshots", dependencies=[Depends(require_admin)])
    def armament_snapshots(account_key: str) -> dict:
        try:
            return {"ok": True, "snapshots": _get_session(account_key).fetch_all_armaments()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/armament/template", dependencies=[Depends(require_admin)])
    def armament_template(account_key: str, body: dict = Body(...)) -> dict:
        return _bad_req(lambda: {"ok": True, "info": _get_session(account_key).armament_template_info(int(body["general_id"]))})

    @app.post("/api/accounts/{account_key}/armament/compare", dependencies=[Depends(require_admin)])
    def armament_compare(account_key: str, body: dict = Body(...)) -> dict:
        return _bad_req(lambda: {
            "ok": True,
            "result": _get_session(account_key).armament_compare(
                int(body["template_id"]),
                [int(x) for x in body.get("general_ids", [])],
                list(body.get("scopes", [])),
                bool(body.get("sync_formation", False)),
            ),
        })

    @app.post("/api/accounts/{account_key}/armament/run", dependencies=[Depends(require_admin)])
    def armament_run(account_key: str, body: dict = Body(...)) -> dict:
        def _do():
            _get_session(account_key).run_armament_sync(
                int(body["template_id"]),
                [int(x) for x in body.get("general_ids", [])],
                list(body.get("scopes", [])),
                bool(body.get("sync_formation", False)),
            )
            return {"ok": True}
        return _bad_req(_do)

    @app.post("/api/accounts/{account_key}/armament/stop", dependencies=[Depends(require_admin)])
    def armament_stop(account_key: str) -> dict:
        _get_session(account_key).stop_armament_sync()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/rename/preview", dependencies=[Depends(require_admin)])
    def rename_preview(account_key: str, body: dict = Body(...)) -> dict:
        return _bad_req(lambda: {
            "ok": True,
            **_get_session(account_key).preview_rename(
                [int(x) for x in body.get("general_ids", [])],
                str(body.get("prefix", "")),
                bool(body.get("numbered", True)),
                int(body.get("start_index", 1) or 1),
            ),
        })

    @app.post("/api/accounts/{account_key}/rename/run", dependencies=[Depends(require_admin)])
    def rename_run(account_key: str, body: dict = Body(...)) -> dict:
        def _do():
            _get_session(account_key).run_rename(list(body.get("items", [])))
            return {"ok": True}
        return _bad_req(_do)

    @app.post("/api/accounts/{account_key}/rename/stop", dependencies=[Depends(require_admin)])
    def rename_stop(account_key: str) -> dict:
        _get_session(account_key).stop_rename()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/add-points/run", dependencies=[Depends(require_admin)])
    def add_points_run(account_key: str, body: dict = Body(...)) -> dict:
        try:
            _get_session(account_key).run_add_points(
                [int(x) for x in body.get("general_ids", [])],
                mode=str(body.get("mode", ADD_POINT_MODE_PAIR_1_3)),
                points_per_add=int(body.get("points_per_add", 10) or 10),
                times=int(body.get("times", 1) or 1),
                add_all=bool(body.get("add_all", False)),
            )
            return {"ok": True}
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/add-points/stop", dependencies=[Depends(require_admin)])
    def add_points_stop(account_key: str) -> dict:
        _get_session(account_key).stop_add_points()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/battle/load", dependencies=[Depends(require_admin)])
    def battle_load(account_key: str, body: dict = Body(...)) -> dict:
        try:
            st = _get_session(account_key).load_battle(int(body["battle_id"]))
            return {"ok": True, "state": st}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/battle/start", dependencies=[Depends(require_admin)])
    def battle_start(account_key: str, body: dict = Body(...)) -> dict:
        _get_session(account_key).start_battle_tracker(int(body["battle_id"]))
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/battle/stop", dependencies=[Depends(require_admin)])
    def battle_stop(account_key: str) -> dict:
        _get_session(account_key).stop_battle_tracker()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/battle/formation", dependencies=[Depends(require_admin)])
    def battle_formation(account_key: str, body: dict = Body(...)) -> dict:
        ok = _get_session(account_key).battle_change_formation(
            int(body["battle_id"]), int(body["position"]), int(body["formation_id"])
        )
        return {"ok": ok}

    @app.post("/api/accounts/{account_key}/battle/stratagem", dependencies=[Depends(require_admin)])
    def battle_stratagem(account_key: str, body: dict = Body(...)) -> dict:
        ok = _get_session(account_key).battle_cast_stratagem(
            int(body["battle_id"]), int(body["position"]), int(body["stratagem_id"])
        )
        return {"ok": ok}

    @app.post("/api/accounts/{account_key}/battle/defend-all", dependencies=[Depends(require_admin)])
    def battle_defend(account_key: str, body: dict = Body(...)) -> dict:
        _get_session(account_key).battle_defend_all(int(body["battle_id"]))
        return {"ok": True}

    # -------------------------------------------------------------------------
    # THỦ QUẬN THÀNH & THỦ HUYỆN THÀNH LIÊN MINH (ADR-0062 — Member-only)
    # -------------------------------------------------------------------------
    @app.get("/api/accounts/{account_key}/alliance-defense/status", dependencies=[Depends(require_admin)])
    def alliance_defense_status(account_key: str) -> dict:
        return _get_session(account_key).get_alliance_defense_snapshot()

    @app.post("/api/accounts/{account_key}/alliance-defense/shire/refresh", dependencies=[Depends(require_admin)])
    def alliance_defense_shire_refresh(account_key: str) -> dict:
        try:
            return {"ok": True, "snapshot": _get_session(account_key).load_shire_status(force=True)}
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/shire/enroll", dependencies=[Depends(require_admin)])
    def alliance_defense_shire_enroll(account_key: str, body: dict = Body(...)) -> dict:
        try:
            res = _get_session(account_key).enroll_shire_now(
                int(body.get("npccity_id", 0)),
                hero_ids=body.get("hero_ids"),
            )
            return {"ok": True, **res}
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/shire/start", dependencies=[Depends(require_admin)])
    def alliance_defense_shire_start(account_key: str) -> dict:
        _get_session(account_key).start_shire_defense()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/alliance-defense/shire/stop", dependencies=[Depends(require_admin)])
    def alliance_defense_shire_stop(account_key: str) -> dict:
        _get_session(account_key).stop_shire_defense()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/alliance-defense/county/list", dependencies=[Depends(require_admin)])
    def alliance_defense_county_list(account_key: str, body: dict = Body(default={})) -> dict:
        try:
            items = _get_session(account_key).load_county_cities(force=bool(body.get("force", False)))
            return {"ok": True, "county_cities": items}
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/county/resolve", dependencies=[Depends(require_admin)])
    def alliance_defense_county_resolve(account_key: str, body: dict = Body(...)) -> dict:
        try:
            nid = _get_session(account_key).resolve_county_nid(int(body.get("mid", 0)))
            return {"ok": nid > 0, "nid": nid}
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/county/check", dependencies=[Depends(require_admin)])
    def alliance_defense_county_check(account_key: str) -> dict:
        try:
            return {"ok": True, "snapshot": _get_session(account_key).check_county_watchlist_now()}
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/county/preview", dependencies=[Depends(require_admin)])
    def alliance_defense_county_preview(account_key: str, body: dict = Body(...)) -> dict:
        try:
            return {
                "ok": True,
                **_get_session(account_key).preview_county_reinforce(
                    int(body.get("nid", 0)),
                    int(body.get("origin_base_id", 0)),
                    [int(x) for x in (body.get("general_ids") or [])],
                ),
            }
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/county/reinforce", dependencies=[Depends(require_admin)])
    def alliance_defense_county_reinforce(account_key: str, body: dict = Body(...)) -> dict:
        try:
            return _get_session(account_key).reinforce_county_now(
                int(body.get("nid", 0)),
                int(body.get("origin_base_id", 0)),
                [int(x) for x in (body.get("general_ids") or [])],
            )
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/county/recall", dependencies=[Depends(require_admin)])
    def alliance_defense_county_recall(account_key: str, body: dict = Body(...)) -> dict:
        try:
            return {
                "ok": True,
                **_get_session(account_key).recall_county_generals_now(
                    int(body.get("origin_base_id", 0)),
                    general_ids=body.get("general_ids"),
                ),
            }
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/alliance-defense/county/start", dependencies=[Depends(require_admin)])
    def alliance_defense_county_start(account_key: str) -> dict:
        _get_session(account_key).start_county_defense()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/alliance-defense/county/stop", dependencies=[Depends(require_admin)])
    def alliance_defense_county_stop(account_key: str) -> dict:
        _get_session(account_key).stop_county_defense()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/captcha/resume", dependencies=[Depends(require_admin)])
    def captcha_resume(account_key: str) -> dict:
        sess = _get_session(account_key)
        sess.resume_after_captcha()
        return {"ok": True, "summary": sess.get_status_snapshot()}

    @app.post("/api/accounts/{account_key}/proxy/rotate", dependencies=[Depends(require_admin)])
    def proxy_rotate(account_key: str) -> dict:
        try:
            return {"ok": True, "proxy": _get_session(account_key).rotate_proxy()}
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/relogin", dependencies=[Depends(require_admin)])
    def account_relogin(account_key: str) -> dict:
        try:
            ok = _get_session(account_key).relogin()
            return {"ok": ok}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/notifications/test", dependencies=[Depends(require_admin)])
    def notifications_test(account_key: str) -> dict:
        _get_session(account_key).test_notification()
        return {"ok": True}

    @app.post("/api/accounts/{account_key}/attacks/check", dependencies=[Depends(require_admin)])
    def attacks_check_now(account_key: str) -> dict:
        try:
            snap = _get_session(account_key).check_incoming_attacks_once(force=True)
            return {"ok": True, "incoming_attacks": snap}
        except CaptchaRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/accounts/{account_key}/logs/clear", dependencies=[Depends(require_admin)])
    def logs_clear(account_key: str, body: dict = Body(default={})) -> dict:
        _get_session(account_key).clear_logs(str(body.get("channel", "global")))
        return {"ok": True}

    # -------------------------------------------------------------------------
    # XEM & TẢI TỆP NHẬT KÝ HỆ THỐNG TRÊN UBUNTU SERVER
    # -------------------------------------------------------------------------
    @app.get("/api/logs/files", dependencies=[Depends(require_admin)])
    def logs_files() -> dict:
        return {"files": list_log_files(logs_dir(ws_manager.data_dir))}

    @app.get("/api/logs/files/{filename}", dependencies=[Depends(require_admin)])
    def logs_file_content(filename: str, lines: int = 500, download: bool = False):
        ldir = logs_dir(ws_manager.data_dir)
        try:
            if download:
                safe = Path(filename).name
                target = (ldir / safe).resolve()
                if safe != filename or target.parent != ldir.resolve() or not target.is_file():
                    raise FileNotFoundError()
                return FileResponse(target, filename=safe, media_type="text/plain; charset=utf-8")
            text = read_log_tail(filename, lines=lines, log_dir=ldir)
            return PlainTextResponse(text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp log.") from exc

    # -------------------------------------------------------------------------
    # WEBSOCKET REALTIME STREAM
    # -------------------------------------------------------------------------
    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        if admin_auth.auth_enabled:
            token = ws.cookies.get(SESSION_COOKIE_NAME)
            if not admin_auth.verify_session_token(token):
                await ws.close(code=4401)
                return
        await hub.connect(ws)
        try:
            await ws.send_json({"event": "connected", "accounts": ws_manager.list_accounts()})
            while True:
                msg = await ws.receive_text()
                if msg == "ping":
                    await ws.send_text("pong")
        except WebSocketDisconnect:
            pass
        finally:
            hub.disconnect(ws)

    return app
