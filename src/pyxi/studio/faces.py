"""Where the faces are in a photo, from Windows' own face finder: on this PC, nothing sent, and
only where they are, never whose they are."""

from __future__ import annotations

import asyncio
import logging
import sys

from PIL import Image

log = logging.getLogger(__name__)
_SIDE = 900
Box = tuple[float, float, float, float]  # x, y, wide, tall, as shares of the photo


def find(photo: Image.Image) -> list[Box]:
    """Every face, the biggest first; none when Windows can't say (never raises)."""
    if sys.platform != "win32":
        return []
    try:
        from pyxi.screen.ocr import keep_com

        keep_com()  # the same Windows runtime, and the same crash on the way out without it
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.faceanalysis import FaceDetector
        from winrt.windows.storage.streams import DataWriter

        grey = photo.convert("L")
        grey.thumbnail((_SIDE, _SIDE))
        w, h = grey.size
        writer = DataWriter()
        writer.write_bytes(grey.tobytes())
        bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.GRAY8, w, h)

        async def look() -> list[Box]:
            finder = await FaceDetector.create_async()
            boxes = [f.face_box for f in await finder.detect_faces_async(bitmap)]
            return [(b.x / w, b.y / h, b.width / w, b.height / h) for b in boxes]

        return sorted(asyncio.run(look()), key=lambda b: -b[2] * b[3])
    except Exception as exc:
        log.info("faces: couldn't look (%s: %s)", type(exc).__name__, exc)
        return []
