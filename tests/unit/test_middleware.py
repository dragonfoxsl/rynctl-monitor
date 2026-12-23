import asyncio
import types

from starlette.responses import Response

from backend.middleware import RateLimitMiddleware


def _fake_request(ip: str, cookies=None, path="/api/jobs"):
    return types.SimpleNamespace(
        url=types.SimpleNamespace(path=path),
        client=types.SimpleNamespace(host=ip),
        cookies=cookies or {},
    )


async def _ok(_request):
    return Response("ok")


def test_rate_limiter_evicts_idle_ip_entries():
    mw = RateLimitMiddleware(app=None, rpm=100)

    asyncio.run(mw.dispatch(_fake_request("1.2.3.4"), _ok))
    assert "1.2.3.4" in mw._hits

    # Age the recorded hit beyond the window, then a request from another IP
    # should prune the now-idle entry instead of leaking it forever.
    mw._hits["1.2.3.4"] = [0.0]
    asyncio.run(mw.dispatch(_fake_request("5.6.7.8"), _ok))

    assert "1.2.3.4" not in mw._hits
    assert "5.6.7.8" in mw._hits


def test_each_session_behind_one_proxy_has_its_own_limit(app_ctx):
    from backend.middleware import RateLimitMiddleware

    mw = RateLimitMiddleware(app=None, rpm=1)
    sign = app_ctx["security"].sign_token

    def status(token, path="/api/jobs"):
        return asyncio.run(mw.dispatch(_fake_request("10.0.0.1", {"session_token": token}, path), _ok)).status_code

    assert [status(sign("a")), status(sign("b"))] == [200, 200]
    assert status(sign("a")) == 429
    # Unsigned tokens fall back to the shared address, and so does every sign-in.
    assert [status("made-up.1"), status("made-up.2")] == [200, 429]
    assert status(sign("c"), "/api/auth/login") == 429
