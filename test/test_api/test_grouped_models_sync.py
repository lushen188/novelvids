import httpx
import pytest

from config import settings
from models.config import AiModelConfig, StudioPlatformConnection
from services import studio_platform


@pytest.mark.asyncio
async def test_grouped_catalog_syncs_openai_responses_and_non_openai_schema_in_prompt(monkeypatch):
    monkeypatch.setattr(settings, "DEPLOYMENT_ROLE", "studio")
    monkeypatch.setattr(settings, "STUDIO_PLATFORM_BASE_URL", "http://127.0.0.1:8080")
    await StudioPlatformConnection.all().delete()
    await AiModelConfig.all().delete()

    catalog_payload = {
        "groups": [
            {"id": 4, "key": "grp-4", "name": "ChatGPT 对话", "platform": "openai", "rate_multiplier": 1.0, "model_count": 1},
            {"id": 3, "key": "grp-3", "name": "Claude 对话", "platform": "anthropic", "rate_multiplier": 1.0, "model_count": 1},
        ],
        "data": [
            {
                "id": "gpt-6.3-astra",
                "name": "GPT 6.3 Astra",
                "group_id": 4,
                "group_key": "grp-4",
                "group_name": "ChatGPT 对话",
                "task_types": [1, 3, 5, 6, 7],
                "tool_calls": True,
                "json_output": True,
                "strict_output": True,
                "text_api": "responses",
                "schema_in_prompt": False,
                "pricing": {"type": "text", "currency": "CNY", "input_price_per_1m": 5.0, "output_price_per_1m": 15.0},
            },
            {
                "id": "claude-sonnet-5-5",
                "name": "Claude Sonnet 5.5",
                "group_id": 3,
                "group_key": "grp-3",
                "group_name": "Claude 对话",
                "task_types": [1, 3, 5, 6, 7],
                "tool_calls": True,
                "json_output": True,
                "strict_output": True,
                "text_api": "responses",
                "pricing": {"type": "text", "currency": "CNY", "input_price_per_1m": 3.0, "output_price_per_1m": 15.0},
            },
        ],
    }

    orig_client = httpx.AsyncClient
    monkeypatch.setattr(
        studio_platform.httpx,
        "AsyncClient",
        lambda **kw: orig_client(**kw, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=catalog_payload))),
    )

    await studio_platform.sync_platform_models("sk-catapi_test_responses")
    gpt_row = await AiModelConfig.get(model="gpt-6.3-astra")
    claude_row = await AiModelConfig.get(model="claude-sonnet-5-5")
    assert gpt_row.text_api == "responses"
    assert gpt_row.schema_in_prompt is False
    assert claude_row.text_api == "responses"
    assert claude_row.schema_in_prompt is True
