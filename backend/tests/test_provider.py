import json
from typing import Any

import httpx
import pytest

from app.assistant import provider
from app.assistant.intent import CustomerIntent, SellerIntent
from app.db.models.enums import UserRole


@pytest.mark.parametrize("recovery", [True, False])
async def test_cloud_fallback_is_bounded_and_validates_the_role_schema(
    monkeypatch, recovery
):
    monkeypatch.setattr(provider.settings, "OLLAMA_URL", "")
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
