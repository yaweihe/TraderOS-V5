from __future__ import annotations


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def valid_image_content(content_type: str | None, content: bytes) -> bool:
    """Accept only PNG/JPEG payloads whose binary signature matches their MIME type."""
    if content_type == "image/png":
        return content.startswith(PNG_SIGNATURE)
    if content_type == "image/jpeg":
        return content.startswith(b"\xff\xd8\xff")
    return False
