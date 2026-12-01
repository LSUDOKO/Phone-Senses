"""Screenshot text for the WhatsApp bot, with Tesseract (the Android app reads screenshots on the phone with
ML Kit instead). The image is piped through memory and never written to disk or stored."""
from __future__ import annotations

import subprocess

MAX_BYTES = 5 * 1024 * 1024
MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF")      # PNG, JPEG, WebP (RIFF....WEBP)


class OcrError(Exception):
    pass


def read_text(image: bytes, cmd: str = "tesseract", langs: str = "eng+hin", timeout: int = 30) -> str:
    if not image or len(image) > MAX_BYTES:
        raise OcrError("image is empty or larger than 5 MB")
    if not image.startswith(MAGIC) or (image.startswith(b"RIFF") and image[8:12] != b"WEBP"):
        raise OcrError("not a PNG, JPEG or WebP image")
    try:
        out = subprocess.run([cmd, "stdin", "stdout", "-l", langs], input=image, capture_output=True,
                             timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrError(f"tesseract did not run: {type(exc).__name__}") from None
    if out.returncode != 0:
        raise OcrError("tesseract could not read the image")
    return out.stdout.decode("utf-8", "replace")
