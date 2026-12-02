"""ThrottledClient: throttle, retry, GET-only, UA, timeout. Offline; fake clock and sleep."""

from __future__ import annotations

import random

import httpx
import pytest

from fpl_intel.ingest.http import FetchError, ThrottledClient
from fpl_intel.paths import load_source_settings

BASE = "https://fantasy.premierleague.com/api"


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler, ft: FakeTime, wall_clock=None, **overrides) -> ThrottledClient:
    settings = {**load_source_settings("fpl"), **overrides}
    return ThrottledClient(
        settings,
        transport=httpx.MockTransport(handler),
        sleep=ft.sleep,
        clock=ft.clock,
        rng=random.Random(1),
        **({"wall_clock": wall_clock} if wall_clock else {}),
    )


def ok(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"{}")


def test_throttle_min_interval() -> None:
    ft = FakeTime()
    client = make_client(ok, ft)
    start = ft.now
    n = 7
    for i in range(n):
        client.get(f"{BASE}/x/{i}/")
    rate = load_source_settings("fpl")["max_requests_per_second"]
    elapsed = ft.now - start
    assert (n - 1) / rate - 1e-9 <= elapsed <= (n - 1) / rate + 1e-9  # no over-sleeping


def test_503_503_200_two_backoffs() -> None:
    ft = FakeTime()
    statuses = iter([503, 503, 200])
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(next(statuses), content=b"{}")

    response = make_client(handler, ft, max_requests_per_second=1000).get(f"{BASE}/x/")
    assert response.status_code == 200
    assert len(calls) == 3
    assert len(ft.sleeps) == 2
    assert 1.0 <= ft.sleeps[0] <= 1.25
    assert 2.0 <= ft.sleeps[1] <= 2.25


def test_429_honours_retry_after() -> None:
    ft = FakeTime()
    responses = iter([httpx.Response(429, headers={"Retry-After": "30"}), httpx.Response(200)])
    response = make_client(lambda r: next(responses), ft).get(f"{BASE}/x/")
    assert response.status_code == 200
    assert max(ft.sleeps) >= 30


HTTP_DATE = "Wed, 21 Oct 2015 07:28:00 GMT"  # epoch 1445412480


def test_retry_after_http_date_form() -> None:
    ft = FakeTime()
    responses = iter([httpx.Response(429, headers={"Retry-After": HTTP_DATE}), httpx.Response(200)])
    client = make_client(lambda r: next(responses), ft, wall_clock=lambda: 1445412480 - 45.0)
    assert client.get(f"{BASE}/x/").status_code == 200
    assert max(ft.sleeps) == pytest.approx(45.0)


def test_retry_after_http_date_in_past_falls_back_to_backoff() -> None:
    ft = FakeTime()
    responses = iter([httpx.Response(503, headers={"Retry-After": HTTP_DATE}), httpx.Response(200)])
    client = make_client(lambda r: next(responses), ft, wall_clock=lambda: 1445412480 + 999.0)
    client.get(f"{BASE}/x/")
    assert 1.0 <= max(ft.sleeps) <= 1.25


@pytest.mark.parametrize("bad", ["soon", "", "12abc", "Tue, 99 Foo 2015 99:99:99 GMT"])
def test_malformed_retry_after_is_ignored(bad) -> None:
    ft = FakeTime()
    responses = iter([httpx.Response(429, headers={"Retry-After": bad}), httpx.Response(200)])
    assert make_client(lambda r: next(responses), ft).get(f"{BASE}/x/").status_code == 200
    assert 1.0 <= max(ft.sleeps) <= 1.25


def test_five_failures_raise_after_exactly_five_requests() -> None:
    ft = FakeTime()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    with pytest.raises(FetchError) as info:
        make_client(handler, ft).get(f"{BASE}/x/")
    assert len(calls) == 5
    assert info.value.attempts == 5
    # 4 back-offs of 1, 2, 4, 8 (+ jitter); the rest of the sleeps are throttle waits
    assert len([s for s in ft.sleeps if s >= 1.0]) == 4


def test_timeouts_are_retried() -> None:
    ft = FakeTime()
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200)

    assert make_client(handler, ft).get(f"{BASE}/x/").status_code == 200
    assert len(calls) == 3


def test_connect_errors_exhaust_to_fetch_error() -> None:
    ft = FakeTime()

    def handler(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(FetchError, match="ConnectError"):
        make_client(handler, ft).get(f"{BASE}/x/")


def test_404_is_returned_not_retried() -> None:
    ft = FakeTime()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(404)

    assert make_client(handler, ft).get(f"{BASE}/x/").status_code == 404
    assert len(calls) == 1


def test_get_only_user_agent_and_timeout_from_config() -> None:
    ft = FakeTime()
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200)

    client = make_client(handler, ft)
    client.get(f"{BASE}/x/")
    cfg = load_source_settings("fpl")
    request = seen[0]
    assert request.method == "GET"
    assert request.headers["User-Agent"] == cfg["user_agent"]
    assert request.extensions["timeout"]["read"] == cfg["timeout_seconds"]
    assert request.extensions["timeout"]["connect"] == cfg["timeout_seconds"]
    assert "authorization" not in request.headers and "cookie" not in request.headers
    # no way to POST: the client exposes only GET
    assert not any(hasattr(client, m) for m in ("post", "put", "delete", "request"))


def test_user_agent_has_no_personal_details() -> None:
    ua = load_source_settings("fpl")["user_agent"]
    assert "@" not in ua and "cosmin" not in ua.lower()


def test_relative_path_uses_base_url() -> None:
    ft = FakeTime()
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200)

    make_client(handler, ft).get("bootstrap-static/")
    assert str(seen[0].url) == f"{BASE}/bootstrap-static/"
