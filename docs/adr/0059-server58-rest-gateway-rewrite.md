# ADR 0059: Rewrite for Server 58+ REST Gateway Architecture and Drop S1–S57 Dual-Protocol

Status: accepted

Server 58 (`http://sg58.dipan.com/`) replaces the legacy ASP.NET WebForms `/GateWay/*.ashx` stack with a REST `/api/*` backend, `Optimization.ashx` batch endpoints, and `/api/notify/history` (removing `SGWebIM.swf` XMLSocket chat), returning `ret=1` or incompatible schemas on legacy endpoints (`Common.ashx?id=29/32/76/77/27`, `City.ashx?id=7/50`, `Map.ashx?id=6`, `OPT.ashx?id=65`, `Common.ashx?id=24`).

We decided to rewrite `GatewayClient` and all client-side automation modules exclusively for Server 58+ (dropping S1–S57 dual-protocol fallbacks), auto-resolve `userId` from session cookies, parse JSON error payloads on HTTP `400`, keep client-side automation rather than delegating to server-side `/api/assistant/*`, and store full API samples in [docs/api/server58-reference.md](../api/server58-reference.md).

- **Considered Options**:
  - *Dual-protocol runtime detection (S1–S57 + S58)*: Rejected because `City.ashx?id=7`, `Common.ashx?id=77`, `Map.ashx?id=6`, and `Common.ashx?id=20` diverge structurally (field swaps, `list[i][2] = map_id`, `city[3] = user_id`), making dual maintenance error-prone.
  - *Wrapping server-side `/api/assistant/*`*: Rejected so existing per-feature client automation, multi-base coordination, and battle tactics keep working with full observability.
- **Consequences**:
  - Version bumped to `2.0.0`; versions `>= 2.0.0` are intentionally incompatible with legacy S1–S57 servers.
  - `Scanner` capital detection now uses `infos` tile `cmid` and `size >= 4` (`THIEN_THANH_MIN_LEVEL = 4`).
  - `WorldChatClient` polls `/api/notify/history` instead of opening an XMLSocket connection.

## v2.1.0 `main` → `s58` Merge Boundary

When merging all business logic and features from `main` (v2.1.0, ADRs `0001..0058`) into `s58`:
- **ADR-0054 fail-safe read protection** is extended uniformly to S58 REST `/api/*` and `Optimization.ashx` reads via `call_read_fn` (`linhvuong/gateway.py`) (retries up to 3 times, respects `validator`, raises `CaptchaRequired` immediately on `ret` in `{110, 73}`, returns `None` on exhaustion).
- **Attack monitor (`linhvuong/attack_monitor.py`)**: calls `Common.ashx?id=41` first; if S58 returns `ret=1`, it latches `_summary_api_unsupported = True` and falls back to polling `Common.ashx?id=40` (`tid=<base_id>`) per base in `roster.bases`.
- **Army upgrade (`linhvuong/tasks/army_upgrade.py`)**: runs under `with gateway_city_context(self.gateway):`, calls `gateway.set_current_city(city_id)` (`POST /api/city/current`), and also synchronizes/restores `tid`/`cid` cookies.
- **Preserved S58 protocol details & features**: `training.py` uses `tid` (not `lCityID`), `generals.py` skips `ret=301` restricted items during stat-priority equipment loops, `market.py` treats `ret=73` on `OPT.ashx?id=9` as `RET_ORDER_BUSY` (not Captcha), `Xây Xong Ngay` (`_speedup_slot_instant` when `speedup_hours <= 0`), Desktop `ArmamentDialogMixin` & `RenameDialogMixin`, `Optimization.ashx` server-side bulk chest open & paginated equipment reads (`ret=8102` retry), and **Danh Tướng Viếng Thăm** (ADR 0060).
