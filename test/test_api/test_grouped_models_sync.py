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


@pytest.mark.asyncio
async def test_cat_connect_handshake_statuses_headers_and_defaults_autobinding(monkeypatch, tmp_path):
    import json
    from fastapi import FastAPI
    from auth.deps import AuthContext, get_auth_context
    from api.config import router

    monkeypatch.setattr(settings, "DEPLOYMENT_ROLE", "studio")
    monkeypatch.setattr(settings, "STUDIO_PLATFORM_BASE_URL", "http://127.0.0.1:8080")
    monkeypatch.setattr(settings, "STUDIO_PLATFORM_API_KEY", "")
    monkeypatch.setattr(studio_platform, "_HANDSHAKE_STORE_PATH", tmp_path / ".handshakes.json")
    studio_platform._pending_platform_handshakes.clear()
    await StudioPlatformConnection.all().delete()
    await AiModelConfig.all().delete()

    app = FastAPI()
    app.include_router(router, prefix="/api/config")
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(is_super_admin=True)

    init_bodies: list[dict] = []
    seen_headers: dict[str, dict[str, str]] = {}
    session_counter = 0
    consume_Statuses: dict[str, list[dict]] = {}
    fail_first_catalog = {"active": True}

    cat_catalog = {
        "groups": [
            {"id": 3, "key": "grp-3", "name": "Claude 对话", "platform": "anthropic", "rate_multiplier": 0.1, "model_count": 1},
            {"id": 4, "key": "grp-4", "name": "ChatGPT 首选", "platform": "openai", "rate_multiplier": 0.05, "model_count": 1},
            {"id": 23, "key": "grp-23", "name": "GPT Image 2.6", "platform": "openai", "rate_multiplier": 1.0, "model_count": 1},
            {"id": 35, "key": "grp-35", "name": "H3 视频", "platform": "openai", "rate_multiplier": 1.0, "model_count": 1},
            {"id": 40, "key": "grp-40", "name": "语音识别", "platform": "openai", "rate_multiplier": 1.0, "model_count": 1},
        ],
        "defaults": {
            "text": {"id": "gpt-6.3", "composite_id": "4:gpt-6.3", "group_id": 4},
            "image": {"id": "gpt-image-2.6", "composite_id": "23:gpt-image-2.6", "group_id": 23},
            "video": {"id": "h3_video", "composite_id": "35:h3_video", "group_id": 35},
            "asr": {"id": "seed-asr-2", "composite_id": "40:seed-asr-2", "group_id": 40},
        },
        "data": [
            {
                "id": "claude-sonnet-5-5",
                "composite_id": "3:claude-sonnet-5-5",
                "name": "claude-sonnet-5-5",
                "kinds": ["text"],
                "task_types": [1, 3, 5, 6, 7, 10, 11],
                "group_id": 3,
                "group_key": "grp-3",
                "group_name": "Claude 对话",
                "recommended_default": True,
                "pricing": {"type": "text", "currency": "CNY", "input_price_per_1m": 0.3, "output_price_per_1m": 1.5},
            },
            {
                "id": "gpt-6.3",
                "composite_id": "4:gpt-6.3",
                "name": "gpt-6.3",
                "kinds": ["text"],
                "task_types": [1, 3, 5, 6, 7, 10, 11],
                "group_id": 4,
                "group_key": "grp-4",
                "group_name": "ChatGPT 首选",
                "recommended_default": False,
                "pricing": {"type": "text", "currency": "CNY", "input_price_per_1m": 0.1, "output_price_per_1m": 0.4},
            },
            {
                "id": "gpt-image-2.6",
                "composite_id": "23:gpt-image-2.6",
                "name": "GPT Image 2.6",
                "kinds": ["image"],
                "task_types": [2],
                "group_id": 23,
                "group_key": "grp-23",
                "group_name": "GPT Image 2.6",
                "image_model_type": "seedream_5_5",
                "pricing": {"type": "image", "currency": "CNY", "prices": {"1K": 0.02, "2K": 0.024, "4K": 0.03}},
            },
            {
                "id": "h3_video",
                "composite_id": "35:h3_video",
                "name": "MiniMax H3",
                "kinds": ["video"],
                "task_types": [4],
                "group_id": 35,
                "group_key": "grp-35",
                "group_name": "H3 视频",
                "video_model_type": "minimax_h3",
                "pricing": {"type": "video", "currency": "CNY", "billing_unit": "second", "prices": {"768p": 0.04, "1080p": 0.08}},
            },
            {
                "id": "seed-asr-2",
                "composite_id": "40:seed-asr-2",
                "name": "Seed ASR 2",
                "kinds": ["asr"],
                "group_id": 40,
                "group_key": "grp-40",
                "group_name": "语音识别",
                "pricing": {"type": "asr", "currency": "CNY", "price_per_minute": 0.02},
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen_headers[path] = dict(request.headers)
        if path == "/v1/cat/studio-handshake/init":
            nonlocal session_counter
            session_counter += 1
            body = json.loads(request.content.decode("utf-8"))
            init_bodies.append(body)
            sid = f"sess-cat-{session_counter:04d}"
            return httpx.Response(
                200,
                json={
                    "data": {
                        "session_id": sid,
                        "poll_secret": f"sec-{sid}",
                        "authorize_url": f"http://127.0.0.1:8080/v1/cat/studio-entry?action=authorize&session={sid}",
                        "expires_in": 600,
                    }
                },
            )
        if path == "/v1/cat/studio-handshake/consume":
            body = json.loads(request.content.decode("utf-8"))
            sid = body["session_id"]
            queue = consume_Statuses[sid]
            payload = queue.pop(0) if len(queue) > 1 else queue[0]
            return httpx.Response(200, json={"data": payload})
        if path == "/v1/models":
            if fail_first_catalog["active"]:
                fail_first_catalog["active"] = False
                return httpx.Response(502, json={"message": "temporary upstream hiccup"})
            return httpx.Response(200, json=cat_catalog)
        raise AssertionError(f"Unexpected path: {path}")

    orig_client = httpx.AsyncClient
    monkeypatch.setattr(
        studio_platform.httpx,
        "AsyncClient",
        lambda **kw: orig_client(**kw, transport=httpx.MockTransport(handler)),
    )

    async with orig_client(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Point 4: key_management_url carries client=maoying
        status_resp = await client.get("/api/config/studio-platform")
        assert status_resp.status_code == 200
        assert status_resp.json()["data"]["key_management_url"] == "http://127.0.0.1:8080/v1/cat/studio-entry?action=keys&client=maoying"

        # Point 1 & 4: init sends client=maoying, device_label, return_to (omitted when desktop mode), and appends client=maoying to studio-entry
        s1 = (
            await client.post(
                "/api/config/studio-platform/authorize/start",
                json={"return_to": "http://localhost:3000/#/models", "device_label": "捷元乐AIGC工作台 (localhost:3000)"},
            )
        ).json()["data"]
        assert init_bodies[-1] == {
            "client": "maoying",
            "device_label": "捷元乐AIGC工作台 (localhost:3000)",
            "return_to": "http://localhost:3000/#/models",
        }
        assert seen_headers["/v1/cat/studio-handshake/init"]["x-cat-client"] == "maoying"
        assert s1["authorize_url"].endswith(f"session={s1['session_id']}&client=maoying")

        # Point 2a: cancelled stops polling and clears local session
        consume_Statuses[s1["session_id"]] = [{"status": "pending"}, {"status": "cancelled"}]
        p_pending = (await client.post("/api/config/studio-platform/authorize/poll", json={"session_id": s1["session_id"]})).json()["data"]
        assert p_pending == {"status": "pending"}
        p_cancel = (await client.post("/api/config/studio-platform/authorize/poll", json={"session_id": s1["session_id"]})).json()["data"]
        assert p_cancel == {"status": "cancelled"}
        p_after_cancel = (await client.post("/api/config/studio-platform/authorize/poll", json={"session_id": s1["session_id"]})).json()["data"]
        assert p_after_cancel == {"status": "expired"}

        # Desktop mode (no return_to) omits return_to while still sending client & device_label
        s2 = (await client.post("/api/config/studio-platform/authorize/start")).json()["data"]
        assert init_bodies[-1]["client"] == "maoying"
        assert "return_to" not in init_bodies[-1]
        assert bool(init_bodies[-1].get("device_label"))

        # Point 2b: burn-after-reading safety — approved immediately saves api_key even if first /v1/models fails
        consume_Statuses[s2["session_id"]] = [{"status": "approved", "api_key": "sk-cat-burned-once", "key_name": "Maoying"}]
        failed_sync_poll = await client.post("/api/config/studio-platform/authorize/poll", json={"session_id": s2["session_id"]})
        assert failed_sync_poll.status_code == 502
        saved_conn = await StudioPlatformConnection.get(id=1)
        assert saved_conn.api_key == "sk-cat-burned-once"

        # Point 3: subsequent sync sends X-Cat-Client: maoying and auto-binds top-level defaults
        sync_resp = await client.post("/api/config/studio-platform/sync")
        assert sync_resp.status_code == 200
        assert seen_headers["/v1/models"]["x-cat-client"] == "maoying"
        assert sync_resp.json()["data"]["synced"] == 5

        gpt_row = await AiModelConfig.get(group_key="grp-4", model="gpt-6.3")
        claude_row = await AiModelConfig.get(group_key="grp-3", model="claude-sonnet-5-5")
        img_row = await AiModelConfig.get(group_key="grp-23", model="gpt-image-2.6")
        vid_row = await AiModelConfig.get(group_key="grp-35", model="h3_video")
        asr_row = await AiModelConfig.get(group_key="grp-40", model="seed-asr-2")
        assert gpt_row.is_default is True and claude_row.is_default is False
        assert img_row.is_default is True
        assert vid_row.is_default is True
        assert asr_row.is_default is True and asr_row.task_types == [9]

        # Re-sync after user pins claude_row preserves user's local default choice
        await client.post(f"/api/config/{claude_row.id}/set-default")
        await client.post("/api/config/studio-platform/sync")
        await gpt_row.refresh_from_db()
        await claude_row.refresh_from_db()
        assert claude_row.is_default is True and gpt_row.is_default is False
