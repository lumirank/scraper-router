"""Turns a provider's PNG screenshot into a JPEG."""

import base64
import binascii
import io
import logging

from PIL import Image

log = logging.getLogger(__name__)

# First base64 characters of every PNG.
PNG_BASE64_PREFIX = "iVBORw0KGgo"
# Longest side a JPEG can have, in pixels.
JPEG_MAX_SIDE = 65_535


def to_jpeg(screenshot: object, quality: int) -> str | None:
    """A base64 PNG as a base64 JPEG; the PNG itself when it cannot convert.

    None for anything but a PNG: Crawl4AI draws a capture error on a JPEG."""
    if not isinstance(screenshot, str) or not screenshot.startswith(PNG_BASE64_PREFIX):
        return None
    try:
        with Image.open(io.BytesIO(base64.b64decode(screenshot)), formats=["PNG"]) as image:
            if max(image.size) > JPEG_MAX_SIDE:
                log.warning("screenshot of %dx%d stays PNG: over the JPEG limit", *image.size)
                return screenshot
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=quality)
    except (OSError, ValueError, binascii.Error, Image.DecompressionBombError) as exc:
        log.warning("screenshot stays PNG: %s", exc)
        return screenshot
    return base64.b64encode(out.getvalue()).decode()
