import json
from datetime import UTC
from typing import Any

import httpx
import pytest

from app.assistant import provider
from app.assistant.intent import CustomerIntent, SellerIntent
from app.db.models.enums import UserRole


@pytest.fixture(autouse=True)
def isolated_provider_health(monkeypatch):
    monkeypatch.setattr(provider, "_health", {})


@pytest.mark.parametrize("recovery", [True, False])
async def test_cloud_fallback_is_bounded_and_validates_the_role_schema(
    monkeypatch, recovery
):
    monkeypatch.setattr(provider.settings, "OLLAMA_URL", "")
    monkeypatch.setattr(provider.settings, "LLM_CLOUD_FALLBACK", True)
    monkeypatch.setattr(
        provider.settings,
        "LLM_PROVIDERS",
        json.dumps(
            [
                {
                    "base_url": f"https://{name}.invalid/v1",
                    "model": "example",
                    "api_key": "synthetic-test-key",
                }
                for name in ["primary", "fallback", "unused"]
            ]
        ),
    )
    observed = []

    def serve(request: httpx.Request) -> httpx.Response:
        observed.append(str(request.url))
        assert request.headers["authorization"] == "Bearer synthetic-test-key"
        assert request.url.path == "/v1/chat/completions"
        if len(observed) == 1:
            return httpx.Response(429)
        content = json.dumps({"action": "orders" if recovery else "add_stock"})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        result = await provider.request_intent(
            client, "Recent orders please", UserRole.customer
        )
    assert len(observed) == 2
    assert isinstance(result, CustomerIntent) if recovery else result is None
    if result:
        assert result.action == "orders"


@pytest.mark.parametrize("fallback", [False, True])
async def test_local_mode_uses_native_schema_and_requires_explicit_cloud_fallback(
    monkeypatch, fallback
):
    monkeypatch.setattr(provider.settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    monkeypatch.setattr(provider.settings, "LLM_CLOUD_FALLBACK", fallback)
    monkeypatch.setattr(
        provider.settings,
        "LLM_PROVIDERS",
        '[{"base_url":"https://cloud.invalid/v1","model":"x","api_key":"synthetic"}]',
    )
    seen = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        body: dict[str, Any] = json.loads(request.content)
        if request.url.path == "/api/chat":
            assert body["think"] is False
            schema = SellerIntent.model_json_schema()
            assert body["format"]["properties"] == schema["properties"]
            assert set(body["format"]["required"]) == set(schema["properties"])
            assert request.headers.get("Authorization") is None
            return httpx.Response(
                200,
                json={"message": {"content": '{"action":"orders","id":"untrusted"}'}},
            )
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"action":"orders"}'}}]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        result = await provider.request_intent(
            client, "Show recent orders", UserRole.seller
        )
    assert seen == (
        ["/api/chat", "/v1/chat/completions"] if fallback else ["/api/chat"]
    )
    assert (result is not None) == fallback


def test_price_grounding_preserves_total_and_exclusive_limits():
    from decimal import Decimal

    from app.assistant.intent import grounded_intent, price_cap

    intent = CustomerIntent(action="search", product="vegan tofu packs", quantity=2)
    result = grounded_intent(intent, "Show vegan tofu, two packs under ₹100 altogether")
    assert isinstance(result, CustomerIntent)
    assert result.dietary_tag == "vegan" and result.product == "tofu"
    assert result.budget_scope == "total"
    assert price_cap(result) == Decimal("49.99")
    result = grounded_intent(intent, "Show tofu, two packs at most ₹100 per package")
    assert isinstance(result, CustomerIntent)
    assert result.budget_scope == "per_package" and price_cap(result) == Decimal("100")


async def test_retry_after_circuit_privacy_and_half_open(monkeypatch):
    import time
    from datetime import datetime, timedelta
    from email.utils import format_datetime

    monkeypatch.setattr(provider.settings, "OLLAMA_URL", "")
    monkeypatch.setattr(provider.settings, "LLM_CLOUD_FALLBACK", True)
    config = {"base_url": "https://limited.invalid/v1", "model": "x", "api_key": "test"}
    monkeypatch.setattr(provider.settings, "LLM_PROVIDERS", json.dumps([config]))
    replies = iter(
        [
            httpx.Response(429, headers={"Retry-After": "120"}),
            httpx.Response(200, json={"choices": [{"message": {"content": ""}}]}),
            httpx.Response(
                200, json={"choices": [{"message": {"content": '{"action":"orders"}'}}]}
            ),
        ]
    )
    requests = []

    def handle(request):
        requests.append(request)
        return next(replies)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        assert (
            await provider.request_intent(
                client, "Deliver to 12 Test Street", UserRole.customer
            )
            is None
        )
        assert not requests
        assert provider.available()
        assert (
            await provider.request_intent(client, "Recent orders", UserRole.customer)
            is None
        )
        assert not provider.available()
        assert (
            await provider.request_intent(client, "Recent orders", UserRole.customer)
            is None
        )
        assert len(requests) == 1
        health = provider.provider_health(config)
        assert health.blocked_until >= time.monotonic() + 119
        for expected in (None, "orders"):
            health.blocked_until = time.monotonic() - 1
            intent = await provider.request_intent(
                client, "Recent orders", UserRole.customer
            )
            assert (intent.action if intent else None) == expected
        assert health.failures == 0 and provider.available()
    assert provider.retry_after("bogus") == 30
    assert (
        20
        <= provider.retry_after(
            format_datetime(datetime.now(UTC) + timedelta(seconds=30))
        )
        <= 30
    )


async def test_active_and_pending_provider_cancellation_release_admission(monkeypatch):
    import asyncio

    monkeypatch.setattr(provider.settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    monkeypatch.setattr(provider.settings, "LLM_CLOUD_FALLBACK", False)
    # Give the test its own loop-bound admission primitive.
    monkeypatch.setattr(provider, "_local_slot", asyncio.BoundedSemaphore(1))
    entered, disconnected = asyncio.Event(), asyncio.Event()
    calls = 0

    async def handle(_):
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            try:
                await asyncio.Future()
            finally:
                disconnected.set()
        return httpx.Response(200, json={"message": {"content": '{"action":"orders"}'}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:

        async def request():
            return await provider.request_intent(
                client, "Recent orders", UserRole.customer
            )

        active = asyncio.create_task(request())
        await asyncio.wait_for(entered.wait(), 1)
        pending = asyncio.create_task(request())
        await asyncio.sleep(0)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert calls == 1
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        assert disconnected.is_set()
        result = await asyncio.wait_for(request(), 1)
        assert result and result.action == "orders"
        assert provider._admitted["local"] == 0


async def test_cancelling_http_request_closes_upstream_socket(
    monkeypatch, record_property
):
    import asyncio
    from time import perf_counter

    entered, disconnected = asyncio.Event(), asyncio.Event()
    count = 0

    async def serve(reader, writer):
        nonlocal count
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            length = next(
                int(line.split(b":", 1)[1])
                for line in headers.split(b"\r\n")
                if line.lower().startswith(b"content-length:")
            )
            await reader.readexactly(length)
            count += 1
            if count == 1:
                entered.set()
                if not await reader.read(1):
                    disconnected.set()
            else:
                body = b'{"message":{"content":"{\\"action\\":\\"orders\\"}"}}'
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
                    + str(len(body)).encode()
                    + b"\r\n\r\n"
                    + body
                )
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    monkeypatch.setattr(
        provider.settings,
        "OLLAMA_URL",
        f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}",
    )
    monkeypatch.setattr(provider.settings, "LLM_CLOUD_FALLBACK", False)
    monkeypatch.setattr(provider, "_local_slot", asyncio.BoundedSemaphore(1))
    async with server, httpx.AsyncClient(trust_env=False) as client:

        async def request():
            return await provider.request_intent(
                client, "Recent orders", UserRole.customer
            )

        running = asyncio.create_task(request())
        try:
            await asyncio.wait_for(entered.wait(), 2)
            interrupted = perf_counter()
            running.cancel()
            with pytest.raises(asyncio.CancelledError):
                await running
            record_property("backend_cancel_ms", (perf_counter() - interrupted) * 1000)
            await asyncio.wait_for(disconnected.wait(), 2)
            record_property("upstream_eof_ms", (perf_counter() - interrupted) * 1000)
            next_call = await asyncio.wait_for(request(), 2)
            record_property(
                "next_request_complete_ms", (perf_counter() - interrupted) * 1000
            )
            assert next_call and next_call.action == "orders"
        finally:
            if not running.done():
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
