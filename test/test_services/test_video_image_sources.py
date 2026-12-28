from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from config import settings
from services.image_inputs import resolve_video_image_source


@pytest.mark.asyncio
async def test_video_image_keeps_public_url_verbatim_without_upload(monkeypatch):
    fake_oss = SimpleNamespace(enabled=True, put_file=AsyncMock())
    monkeypatch.setattr("services.image_inputs.oss", fake_oss)
    url = "https://example.invalid/reference.png?signature=preserved"
    assert await resolve_video_image_source(url, team_id=3) == url
    fake_oss.put_file.assert_not_awaited()


@pytest.mark.asyncio
async def test_video_image_falls_back_to_base64_when_oss_is_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "MEDIA_PATH", str(tmp_path))
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "hero.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"7" * 16)
    fake_oss = SimpleNamespace(enabled=False, put_file=AsyncMock())
    monkeypatch.setattr("services.image_inputs.oss", fake_oss)
    resolved = await resolve_video_image_source("/media/assets/hero.png", team_id=3)
    assert resolved.startswith("data:image/png;base64,")
    fake_oss.put_file.assert_not_awaited()


@pytest.mark.asyncio
async def test_video_image_uploads_local_media_with_content_hash_key_when_oss_enabled(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "MEDIA_PATH", str(tmp_path))
    png = b"\x89PNG\r\n\x1a\n" + b"7" * 16
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "hero.png").write_bytes(png)
    fake_oss = SimpleNamespace(enabled=True, put_file=AsyncMock())
    monkeypatch.setattr("services.image_inputs.oss", fake_oss)
    monkeypatch.setattr("services.image_inputs.resolve_media_url",
                        lambda raw: f"https://cdn.example.com/{raw}" if raw.startswith("uploads/") else raw)

    resolved = await resolve_video_image_source("/media/assets/hero.png", team_id=3)

    fake_oss.put_file.assert_awaited_once()
    key, path, content_type = fake_oss.put_file.await_args.args
    assert key == resolved.removeprefix("https://cdn.example.com/")
    assert key.startswith("uploads/3/video-refs/") and key.endswith(".png")
    assert path == tmp_path / "assets" / "hero.png" and content_type == "image/png"


@pytest.mark.asyncio
async def test_video_image_reports_missing_local_file_when_oss_enabled(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "MEDIA_PATH", str(tmp_path))
    fake_oss = SimpleNamespace(enabled=True, put_file=AsyncMock())
    monkeypatch.setattr("services.image_inputs.oss", fake_oss)
    with pytest.raises(FileNotFoundError):
        await resolve_video_image_source("/media/assets/missing.png")
    fake_oss.put_file.assert_not_awaited()
