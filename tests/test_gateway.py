import pytest
from linhvuong.gateway import GatewayClient


class MockRawResponse:
    def __init__(self, text, status_code=200, url="", history=None, headers=None):
        self.text = text
        self.status_code = status_code
        self.url = url
        self.history = list(history) if history is not None else []
        self.headers = dict(headers) if headers is not None else {}
        self.encoding = None

    def json(self):
        import json
        return json.loads(self.text)


class MockSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.get_calls = []

    def post(self, url, data=None, headers=None, timeout=None):
        self.calls.append((url, data))
        if self.responses:
            return self.responses.pop(0)
        return MockRawResponse('{"ret": 0}')

    def get(self, url, params=None, headers=None, timeout=None):
        self.get_calls.append((url, params))
        if self.responses:
            return self.responses.pop(0)
        return MockRawResponse('{"ret": 0}')


def test_gateway_parses_unquoted_ret_198599():
    # Phản hồi thực tế từ máy chủ Linh Vương khi hết hạn phiên: {ret:198599}
    session = MockSession([MockRawResponse("{ret:198599}")])
    client = GatewayClient(53, session, sleep=lambda s: None)
    res = client.call("OPT.ashx", 65, {"pid": "1"})
    # Phải parse được {"ret": 198599} thay vì bị lỗi Expecting property name enclosed in double quotes và trả về None
    assert res is not None
    assert res.get("ret") == 198599


def test_gateway_triggers_relogin_and_retries_on_198599():
    # Lần 1: {ret:198599} (hết hạn phiên)
    # Lần 2 (sau khi relogin): {"ret": 0, "msg": "success"}
    session = MockSession([
        MockRawResponse("{ret:198599}"),
        MockRawResponse('{"ret": 0, "msg": "success"}')
    ])
    relogin_called = []

    def relogin():
        relogin_called.append(True)
        return True

    client = GatewayClient(53, session, sleep=lambda s: None, relogin_callback=relogin)
    res = client.call("OPT.ashx", 65, {"pid": "1"})

    # 1. Đã gọi hàm relogin
    assert len(relogin_called) == 1
    # 2. Đã tự động gửi lại request và nhận kết quả thành công
    assert res is not None
    assert res.get("ret") == 0
    assert res.get("msg") == "success"
    # Tổng cộng gọi 2 lần post
    assert len(session.calls) == 2


def test_gateway_mounts_connection_pool():
    import requests
    from linhvuong.auth import USER_AGENT
    sess = requests.Session()
    client = GatewayClient(53, sess)
    adapter = sess.get_adapter("http://sg53.dipan.com")
    assert adapter._pool_maxsize == 32
    assert sess.headers.get("User-Agent") == USER_AGENT


def test_gateway_retries_on_502_without_proxy():
    session = MockSession([
        MockRawResponse("<html>502 Bad Gateway</html>", status_code=502),
        MockRawResponse('{"ret": 0, "ok": 1}', status_code=200),
    ])
    sleeps = []
    client = GatewayClient(57, session, sleep=sleeps.append)
    res = client.call("Common.ashx", 29, {"_": ""})
    assert res == {"ret": 0, "ok": 1}
    assert len(session.calls) == 2
    assert sleeps == [0.5]


def test_gateway_relogin_failed_returns_expired_result():
    session = MockSession([MockRawResponse("{ret:198599}")])
    client = GatewayClient(
        53, session, sleep=lambda s: None, relogin_callback=lambda: False
    )
    res = client.call("OPT.ashx", 65, {"pid": "1"})
    assert res is not None
    assert res.get("ret") == 198599
    assert len(session.calls) == 1


def test_gateway_relogin_only_once_per_call_prevents_infinite_loop():
    # Cả lần 1 và lần retry đều trả về 198599
    session = MockSession([
        MockRawResponse("{ret:198599}"),
        MockRawResponse("{ret:198599}"),
    ])
    relogin_count = 0

    def relogin():
        nonlocal relogin_count
        relogin_count += 1
        return True

    client = GatewayClient(
        53, session, sleep=lambda s: None, relogin_callback=relogin
    )
    res = client.call("OPT.ashx", 65, {"pid": "1"})
    # Chỉ gọi relogin đúng 1 lần trong 1 lệnh gọi API
    assert relogin_count == 1
    assert res is not None
    assert res.get("ret") == 198599
    assert len(session.calls) == 2


def test_gateway_relogin_recent_skips_duplicate_relogin():
    import time
    session = MockSession([
        MockRawResponse("{ret:198599}"),
        MockRawResponse('{"ret": 0, "msg": "ok"}'),
    ])
    relogin_called = []

    client = GatewayClient(
        53, session, sleep=lambda s: None, relogin_callback=lambda: relogin_called.append(True) or True
    )
    # Giả lập luồng khác vừa relogin xong 0.5s trước
    client._last_relogin_time = time.time() - 0.5

    res = client.call("OPT.ashx", 65, {"pid": "1"})
    # Không gọi lại relogin callback vì vừa mới làm mới
    assert len(relogin_called) == 0
    assert res is not None
    assert res.get("ret") == 0
    assert len(session.calls) == 2


def test_gateway_parses_relaxed_json_with_table_payload():
    raw = "{ret:0,Table:[{gem_id:341,counts:12},{gem_id:342,counts:5},{gem_id:354,counts:80}]}"
    session = MockSession([MockRawResponse(raw)])
    client = GatewayClient(53, session, sleep=lambda s: None)
    res = client.call("Common.ashx", 2, {"nid": "1", "_": ""})
    assert res == {
        "ret": 0,
        "Table": [
            {"gem_id": 341, "counts": 12},
            {"gem_id": 342, "counts": 5},
            {"gem_id": 354, "counts": 80},
        ],
    }


def test_gateway_does_not_retry_non_idempotent_opt6_opt41_opt39_on_network_or_502():
    class FlakyNetSession:
        def __init__(self, exc=None, resp=None):
            self.exc = exc
            self.resp = resp
            self.calls = []

        def post(self, url, data=None, headers=None, timeout=None):
            self.calls.append((url, data))
            if self.exc is not None:
                raise self.exc
            return self.resp

    for ep, api_id in (("OPT.ashx", 6), ("OPT.ashx", 41), ("OPT.ashx", 39)):
        s_net = FlakyNetSession(exc=TimeoutError("read timed out"))
        gw_net = GatewayClient(53, s_net, sleep=lambda s: None, max_retries=3)
        assert gw_net.call(ep, api_id, {"tid": "22040"}) is None
        assert len(s_net.calls) == 1

        s_502 = FlakyNetSession(resp=MockRawResponse("502 Bad Gateway", status_code=502))
        gw_502 = GatewayClient(53, s_502, sleep=lambda s: None, max_retries=3)
        assert gw_502.call(ep, api_id, {"tid": "22040"}) is None
        assert len(s_502.calls) == 1

    # Phiên hết hạn (ret=198599) vẫn relogin & gửi lại được bình thường
    s_exp = MockSession([MockRawResponse("{ret:198599}"), MockRawResponse('{"ret": 0}')])
    gw_exp = GatewayClient(53, s_exp, sleep=lambda s: None, relogin_callback=lambda: True)
    assert gw_exp.call("OPT.ashx", 6, {"tid": "22040"}) == {"ret": 0}
    assert len(s_exp.calls) == 2


def test_gateway_parses_http_400_json_and_resolves_uid_and_rest():
    class _RestSession:
        def __init__(self):
            self.cookies = {"uid": "95"}
            self.get_calls = []
            self.post_calls = []

        def get(self, url, params=None, headers=None, timeout=None):
            self.get_calls.append((url, dict(params or {})))
            return MockRawResponse('{"ret": 0, "data": {"items": [{"m_lid": 10129}]}}')

        def post(self, url, data=None, headers=None, timeout=None):
            self.post_calls.append((url, dict(data or {})))
            return MockRawResponse('{"ret": 8105, "errMsg": "请求参数不一致或无效"}', status_code=400)

    sess = _RestSession()
    gw = GatewayClient(58, sess, sleep=lambda s: None)
    assert gw.get_user_id() == 95

    cl = gw.city_list()
    assert cl["data"]["items"][0]["m_lid"] == 10129
    assert sess.get_calls[0][1]["userId"] == 95

    err = gw.optimization("bulk-start", {"boxId": "1"})
    assert err == {"ret": 8105, "errMsg": "请求参数不一致或无效"}
    assert "Optimization.ashx?action=bulk-start" in sess.post_calls[0][0]


def test_gateway_parses_relaxed_json_table_payload():
    """Phản hồi relaxed-JSON dạng {ret:0,Table:[...]} giữ nguyên Table thay vì bị fallback cắt cụt."""
    session = MockSession([
        MockRawResponse("{ret:0,Table:[{gem_id:341,counts:12},{gem_id:342,counts:3},{gem_id:354,counts:40}]}")
    ])
    client = GatewayClient(58, session, sleep=lambda s: None)
    res = client.call("Common.ashx", 2, {"nid": "1", "_": ""})
    assert isinstance(res, dict)
    assert res["ret"] == 0
    assert len(res["Table"]) == 3
    assert res["Table"][0] == {"gem_id": 341, "counts": 12}


def test_call_read_fn_retries_validator_captcha_and_exhaustion():
    from linhvuong.gateway import NON_IDEMPOTENT_APIS, call_read_fn, gateway_city_context
    from linhvuong.tasks.base import CaptchaRequired

    assert ("OPT.ashx", 6) in NON_IDEMPOTENT_APIS
    assert ("OPT.ashx", 39) in NON_IDEMPOTENT_APIS
    assert ("OPT.ashx", 41) in NON_IDEMPOTENT_APIS
    assert ("OPT.ashx", 186) in NON_IDEMPOTENT_APIS

    # 1. Thử lại tối đa 3 lần khi trả về None / ret!=0 / không đạt validator, rồi thành công ở lần 3
    responses = [None, {"ret": 0, "items": []}, {"ret": 0, "items": [1]}]
    sleeps = []
    res = call_read_fn(
        lambda: responses.pop(0),
        validator=lambda r: bool(r.get("items")),
        max_attempts=3,
        retry_delay=0.25,
        sleep_fn=sleeps.append,
    )
    assert res == {"ret": 0, "items": [1]}
    assert sleeps == [0.25, 0.25]

    # 2. Captcha (ret=110 hoặc 73) phải ném CaptchaRequired ngay, không retry
    for cap_ret in (110, 73):
        attempts = []

        def _cap():
            attempts.append(1)
            return {"ret": cap_ret}

        with pytest.raises(CaptchaRequired):
            call_read_fn(_cap, max_attempts=3, retry_delay=0.1, sleep_fn=lambda _s: None)
        assert len(attempts) == 1

    # 3. Hết số lần thử -> trả None
    fail_attempts = []
    assert (
        call_read_fn(
            lambda: fail_attempts.append(1) or {"ret": 500},
            max_attempts=3,
            retry_delay=0.1,
            sleep_fn=lambda _s: None,
        )
        is None
    )
    assert len(fail_attempts) == 3

    # 4. city_context / gateway_city_context hoạt động trên cả GatewayClient thật lẫn mock (RLock chặn luồng khác)
    import threading

    gw = GatewayClient(58, MockSession([]), sleep=lambda _s: None)
    other_acquired: list[bool] = []
    with gateway_city_context(gw):
        t = threading.Thread(target=lambda: other_acquired.append(gw._city_context_lock.acquire(blocking=False)))
        t.start()
        t.join(timeout=2.0)
    assert other_acquired == [False]
    assert gw._city_context_lock.acquire(blocking=False) is True
    gw._city_context_lock.release()
    with gateway_city_context(object()):
        pass


def test_gateway_rest_http_401_triggers_relogin_and_retries():
    session = MockSession([
        MockRawResponse('{"ret":198599,"msg":"未登录"}', status_code=401),
        MockRawResponse('{"ret": 0, "data": {"ok": 1}}', status_code=200),
    ])
    session.cookies = {"uid": "4954"}
    relogin_called = []
    client = GatewayClient(
        53,
        session,
        sleep=lambda _s: None,
        relogin_callback=lambda: relogin_called.append(True) or True,
    )
    res = client.page_building(21936)
    assert len(relogin_called) == 1
    assert res == {"ret": 0, "ok": 1}
    assert len(session.get_calls) == 2


def test_gateway_rest_http_401_without_relogin_returns_198599():
    for body in ('{"ret":198599,"msg":"未登录"}', "", "<html>Unauthorized</html>"):
        s_none = MockSession([MockRawResponse(body, status_code=401)])
        gw_none = GatewayClient(53, s_none, sleep=lambda _s: None, relogin_callback=None)
        res_none = gw_none.rest_get("/api/resource/info", {"userId": 4954, "cityTentId": 21936})
        assert isinstance(res_none, dict)
        assert res_none.get("ret") == 198599

        s_fail = MockSession([MockRawResponse(body, status_code=401)])
        gw_fail = GatewayClient(53, s_fail, sleep=lambda _s: None, relogin_callback=lambda: False)
        res_fail = gw_fail.rest_get("/api/resource/info", {"userId": 4954, "cityTentId": 21936})
        assert isinstance(res_fail, dict)
        assert res_fail.get("ret") == 198599
        assert len(s_fail.get_calls) == 1


def test_gateway_ashx_login_html_redirect_triggers_relogin_and_retries():
    login_html = (
        '<!DOCTYPE html><html lang="zh-CN"><head>'
        '<title>通行证登录 - 兵临城下</title></head></html>'
    )
    redirect_hop = MockRawResponse("", status_code=302, headers={"Location": "/login.html"})

    cases = [
        # Case 1: HTML marker alone
        MockRawResponse(login_html, status_code=200),
        # Case 2: final url points to /login.html
        MockRawResponse("<html></html>", status_code=200, url="http://sg53.dipan.com/login.html"),
        # Case 3: redirect history contains 302 -> /login.html
        MockRawResponse("<html></html>", status_code=200, history=[redirect_hop]),
    ]
    for bad_resp in cases:
        session = MockSession([
            bad_resp,
            MockRawResponse('{"ret": 0, "left": 100}', status_code=200),
        ])
        relogin_called = []
        client = GatewayClient(
            53,
            session,
            sleep=lambda _s: None,
            relogin_callback=lambda: relogin_called.append(True) or True,
        )
        res = client.call("Common.ashx", 140, {"lAction": "0", "lParam": "0", "_": ""})
        assert len(relogin_called) == 1
        assert res == {"ret": 0, "left": 100}
        assert len(session.calls) == 2

    # Non-idempotent OPT.ashx?id=6 must also relogin and retry once on login HTML redirect
    s_non_idem = MockSession([
        MockRawResponse(login_html, status_code=200, url="http://sg53.dipan.com/login.html"),
        MockRawResponse('{"ret": 0}', status_code=200),
    ])
    non_idem_relogins = []
    gw_non_idem = GatewayClient(
        53,
        s_non_idem,
        sleep=lambda _s: None,
        relogin_callback=lambda: non_idem_relogins.append(True) or True,
    )
    assert gw_non_idem.call("OPT.ashx", 6, {"tid": "22040"}) == {"ret": 0}
    assert len(non_idem_relogins) == 1
    assert len(s_non_idem.calls) == 2


def test_gateway_slow_concurrent_request_before_relogin_skips_duplicate_relogin(monkeypatch):
    import linhvuong.gateway as gw_mod

    clock = [1000.0]
    monkeypatch.setattr(gw_mod.time, "time", lambda: clock[0])

    relogin_called = []
    calls = []

    class SlowSession:
        def post(self, url, data=None, headers=None, timeout=None):
            calls.append(url)
            if len(calls) == 1:
                # Simulate another thread finishing relogin at t=1001 while this request was in flight,
                # and this slow response only arriving at t=1010 (> 3s later).
                client._last_relogin_time = 1001.0
                clock[0] = 1010.0
                return MockRawResponse("{ret:198599}", status_code=200)
            return MockRawResponse('{"ret": 0, "msg": "ok"}', status_code=200)

    client = GatewayClient(
        53,
        SlowSession(),
        sleep=lambda _s: None,
        relogin_callback=lambda: relogin_called.append(True) or True,
    )
    res = client.call("OPT.ashx", 65, {"pid": "1"})
    assert len(relogin_called) == 0
    assert res == {"ret": 0, "msg": "ok"}
    assert len(calls) == 2


def test_gateway_get_html_retries_after_login_redirect():
    login_html = (
        '<!DOCTYPE html><html lang="zh-CN"><head>'
        '<title>通行证登录 - 兵临城下</title></head></html>'
    )
    real_html = "<table><tr><td>1</td></tr></table>"
    session = MockSession([
        MockRawResponse(login_html, status_code=200, url="http://sg53.dipan.com/login.html"),
        MockRawResponse(real_html, status_code=200, url="http://sg53.dipan.com/Interfaces/Alliance_npc_cities.aspx"),
    ])
    relogin_called = []
    client = GatewayClient(
        53,
        session,
        sleep=lambda _s: None,
        relogin_callback=lambda: relogin_called.append(True) or True,
    )
    html = client.get_html("/Interfaces/Alliance_npc_cities.aspx")
    assert html == real_html
    assert len(relogin_called) == 1
    assert len(session.get_calls) == 2


def test_gateway_retries_http_429_ret_8398_with_backoff_and_retry_after(caplog):
    import logging

    rate_limit_body = '{"ret":8398,"errMsg":"操作过于频繁，本次请求未执行，请稍后再试。"}'

    # Case A: GET /api/map/query returns HTTP 429 ret=8398 twice, then succeeds with exponential backoff [1.0, 2.0]
    sess_a = MockSession([
        MockRawResponse(rate_limit_body, status_code=429),
        MockRawResponse(rate_limit_body, status_code=429),
        MockRawResponse('{"npc_tent": []}', status_code=200),
    ])
    sleeps_a = []
    gw_a = GatewayClient(58, sess_a, sleep=sleeps_a.append, max_retries=3, map_min_interval=0.0)
    gw_a._user_id = 95
    with caplog.at_level(logging.WARNING, logger="linhvuong.gateway"):
        caplog.clear()
        res_a = gw_a.map_view(738765)
    assert res_a == {"npc_tent": []}
    assert len(sess_a.get_calls) == 3
    assert sleeps_a == [1.0, 2.0]
    assert not any("HTTP 429" in r.message for r in caplog.records if r.levelno >= logging.WARNING)

    # Case B: HTTP 429 with Retry-After header respects server delay
    sess_b = MockSession([
        MockRawResponse(rate_limit_body, status_code=429, headers={"Retry-After": "3"}),
        MockRawResponse('{"npc_tent": []}', status_code=200),
    ])
    sleeps_b = []
    gw_b = GatewayClient(58, sess_b, sleep=sleeps_b.append, max_retries=3, map_min_interval=0.0)
    gw_b._user_id = 95
    res_b = gw_b.map_view(738766)
    assert res_b == {"npc_tent": []}
    assert len(sess_b.get_calls) == 2
    assert sleeps_b == [3.0]

    # Case C: Non-idempotent POST retries on ret=8398 (request not executed), NOT on generic 429
    sess_c1 = MockSession([
        MockRawResponse(rate_limit_body, status_code=429),
        MockRawResponse('{"ret": 0}', status_code=200),
    ])
    sleeps_c1 = []
    gw_c1 = GatewayClient(58, sess_c1, sleep=sleeps_c1.append, max_retries=3)
    res_c1 = gw_c1.call("OPT.ashx", 6, {"tid": "22040"})
    assert res_c1 == {"ret": 0}
    assert len(sess_c1.calls) == 2
    assert sleeps_c1 == [1.0]

    sess_c2 = MockSession([
        MockRawResponse('{"errMsg":"Too Many Requests"}', status_code=429),
        MockRawResponse('{"ret": 0}', status_code=200),
    ])
    sleeps_c2 = []
    gw_c2 = GatewayClient(58, sess_c2, sleep=sleeps_c2.append, max_retries=3)
    with caplog.at_level(logging.WARNING, logger="linhvuong.gateway"):
        caplog.clear()
        res_c2 = gw_c2.call("OPT.ashx", 6, {"tid": "22040"})
    assert res_c2 is None
    assert len(sess_c2.calls) == 1
    assert sleeps_c2 == []
    assert any("HTTP 429" in r.message for r in caplog.records if r.levelno >= logging.WARNING)

    # Case D: Exhausting retries on persistent HTTP 429 logs warning and returns None
    sess_d = MockSession([MockRawResponse(rate_limit_body, status_code=429) for _ in range(5)])
    sleeps_d = []
    gw_d = GatewayClient(58, sess_d, sleep=sleeps_d.append, max_retries=2, map_min_interval=0.0)
    gw_d._user_id = 95
    with caplog.at_level(logging.WARNING, logger="linhvuong.gateway"):
        caplog.clear()
        res_d = gw_d.map_view(738767)
    assert res_d is None
    assert len(sess_d.get_calls) == 3
    assert sleeps_d == [1.0, 2.0]
    assert any("HTTP 429" in r.message for r in caplog.records if r.levelno >= logging.WARNING)


def test_gateway_map_view_paces_concurrent_burst_and_deduplicates_inflight(monkeypatch):
    import threading
    import linhvuong.gateway as gw_mod

    clock = [100.0]
    sleeps = []

    def fake_monotonic():
        return clock[0]

    def fake_sleep(dt):
        sleeps.append(round(dt, 4))
        clock[0] += dt

    monkeypatch.setattr(gw_mod.time, "monotonic", fake_monotonic)

    rate_limit_body = '{"ret":8398,"errMsg":"操作过于频繁，本次请求未执行，请稍后再试。"}'
    sess = MockSession([
        MockRawResponse('{"npc_tent": [1]}', status_code=200),
        MockRawResponse('{"npc_tent": [2]}', status_code=200),
        MockRawResponse(rate_limit_body, status_code=429),
        MockRawResponse('{"npc_tent": [3]}', status_code=200),
        MockRawResponse('{"npc_tent": [4]}', status_code=200),
    ])
    gw = GatewayClient(58, sess, sleep=fake_sleep, max_retries=3, map_min_interval=0.25)
    gw._user_id = 95

    assert gw.map_view(1001) == {"npc_tent": [1]}
    assert gw.map_view(1002) == {"npc_tent": [2]}
    # Second request must wait at least 0.25s after first
    assert len(sleeps) >= 1 and sleeps[0] >= 0.25

    sleeps.clear()
    # Third mid hits HTTP 429 ret=8398, retries and succeeds; interval widens >= 0.5s
    assert gw.map_view(1003) == {"npc_tent": [3]}
    assert any(s >= 1.0 for s in sleeps)
    assert gw._map_current_interval >= 0.5

    # Sibling request right after 429 respects widened interval / cooldown
    sleeps.clear()
    assert gw.map_view(1004) == {"npc_tent": [4]}
    assert sum(sleeps) >= 0.5

    # Singleflight deduplication: two concurrent threads requesting the same mid with cache_ttl > 0
    started = threading.Event()
    release = threading.Event()
    sf_calls = []

    class SlowMapSession:
        def get(self, url, params=None, headers=None, timeout=None):
            sf_calls.append(params["mid"])
            started.set()
            release.wait(timeout=2.0)
            return MockRawResponse('{"npc_tent": [[99, 7, 1234]]}', status_code=200)

    gw_sf = GatewayClient(58, SlowMapSession(), sleep=lambda _s: None, map_min_interval=0.0)
    gw_sf._user_id = 95
    results = []

    def worker():
        results.append(gw_sf.map_view(5555, cache_ttl=4.0))

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    assert started.wait(timeout=2.0)
    t2.start()
    threading.Event().wait(0.05)
    release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    assert len(sf_calls) == 1
    assert results == [{"npc_tent": [[99, 7, 1234]]}, {"npc_tent": [[99, 7, 1234]]}]


