"""Resolve persisted image references into provider-readable image inputs."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from config import settings
from services.cover_derivatives import local_media_path
from services.oss import oss, resolve_media_url


MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".gif": "image/gif",
    ".heic": "image/heic",
    ".heif": "image/heif",
}


def image_to_base64(image_path: str) -> str:
    """Convert one local image into a base64 data URI."""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")
    mime_type = MIME_TYPES.get(path.suffix.lower(), "image/jpeg")
    encoded = base64.b64encode(path.read_bytes()).decode()
    return f"data:{mime_type};base64,{encoded}"


def resolve_image_source(raw: str) -> str:
    """Keep provider-readable URLs and convert local media into a data URI."""
    resolved = resolve_media_url(raw) or raw
    if resolved.startswith(("http://", "https://", "data:")):
        return resolved
    if resolved.startswith("/media/"):
        path = local_media_path(Path(settings.MEDIA_PATH), resolved)
        if path is None:
            raise FileNotFoundError("Invalid local reference image path")
        resolved = str(path)
    return image_to_base64(resolved)


async def resolve_video_image_source(raw: str, *, team_id: int | None = None) -> str:
    """Resolve one image for a video provider.

    中转视频渠道只接受公网 HTTPS 图片地址：OSS 启用时，本地图片按内容哈希上传后返回公网地址；
    OSS 未启用，或输入本来就是 URL / data URI 时，行为与 ``resolve_image_source`` 一致。
    """
    resolved = resolve_media_url(raw) or raw
    if resolved.startswith(("http://", "https://", "data:")):
        return resolved
    if not oss.enabled:
        return resolve_image_source(raw)
    path = local_media_path(Path(settings.MEDIA_PATH), resolved) if resolved.startswith("/media/") else Path(resolved)
    if path is None or not path.is_file():
        raise FileNotFoundError(f"Image not found: {raw}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    key = f"uploads/{team_id or 0}/video-refs/{digest}{path.suffix.lower()}"
    await oss.put_file(key, path, MIME_TYPES.get(path.suffix.lower(), "image/jpeg"))
    return resolve_media_url(key) or key


def resolve_reference_images(values: list[str], *, cat_api: bool = False) -> list[str]:
    """Keep CAT upload sources intact and preserve reference order for each provider."""
    sources = dict.fromkeys(values)
    if cat_api:
        return [resolve_media_url(value) or value for value in sources]
    return [resolve_image_source(value) for value in sources]
