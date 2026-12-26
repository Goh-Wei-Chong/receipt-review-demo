"""Validate uploaded photos and prepare small, metadata-free model inputs."""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from io import BytesIO
from math import ceil

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PIXELS = 80_000_000
MAX_DECODE_PIXELS = 25_000_000
MAX_SIDE = 2_000


class ImageValidationError(ValueError):
    """An upload is unsuitable for receipt extraction."""


@dataclass(frozen=True)
class PreparedImage:
    content: bytes
    mime_type: str
    width: int
    height: int


def _check_webp_canvas(raw: bytes) -> None:
    """Bound the WebP canvas before Image.open can allocate a decoder."""
    chunk = raw[12:16]
    if chunk == b"VP8X" and len(raw) >= 30:
        if raw[20] & 0x02:
            raise ImageValidationError("Upload a single still receipt image.")
        width = 1 + int.from_bytes(raw[24:27], "little")
        height = 1 + int.from_bytes(raw[27:30], "little")
    elif chunk == b"VP8L" and len(raw) >= 25 and raw[20] == 0x2F:
        dimensions = int.from_bytes(raw[21:25], "little")
        width = 1 + (dimensions & 0x3FFF)
        height = 1 + ((dimensions >> 14) & 0x3FFF)
    elif chunk == b"VP8 " and len(raw) >= 30 and raw[23:26] == b"\x9d\x01\x2a":
        width = int.from_bytes(raw[26:28], "little") & 0x3FFF
        height = int.from_bytes(raw[28:30], "little") & 0x3FFF
    else:
        raise ImageValidationError("The file is not a readable WebP image.")
    if width * height > MAX_DECODE_PIXELS:
        raise ImageValidationError("The WebP is too large. Use at most 25 megapixels.")


def prepare_image(raw: bytes, max_bytes: int = 10 * 1024 * 1024) -> PreparedImage:
    """Accept a still JPEG, PNG or WebP photo and encode an oriented, bounded JPEG.

    The actual file is inspected; caller-provided MIME types are not trusted.
    Only the prepared image is sent to a provider. Original EXIF metadata is
    deliberately absent from the encoded output. JPEG sources up to 80 MP can
    use decoder-level reduction. PNG and WebP retain a 25 MP limit because their
    full pixel buffer must be decoded. Neither limit disables Pillow's own
    decompression-bomb protection.
    """

    if not raw:
        raise ImageValidationError("Choose a JPEG, PNG or WebP receipt image.")
    if len(raw) > max_bytes:
        raise ImageValidationError(
            f"The image exceeds the {max_bytes // (1024 * 1024)} MB upload limit."
        )

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
                _check_webp_canvas(raw)
            with Image.open(BytesIO(raw)) as original:
                if original.format not in {"JPEG", "PNG", "WEBP"}:
                    raise ImageValidationError(
                        "Only JPEG, PNG and WebP images are supported."
                    )
                if getattr(original, "n_frames", 1) != 1:
                    raise ImageValidationError("Upload a single still receipt image.")
                if original.width * original.height > MAX_PIXELS:
                    raise ImageValidationError(
                        "The image is too large. Use a photo at most 80 megapixels."
                    )
                if original.format in {"PNG", "WEBP"} and (
                    original.width * original.height > MAX_DECODE_PIXELS
                ):
                    name = "WebP" if original.format == "WEBP" else "PNG"
                    raise ImageValidationError(
                        f"The {name} is too large to decode safely. Use an image at most "
                        "25 megapixels or export it as JPEG."
                    )
                original.verify()

            with Image.open(BytesIO(raw)) as original:
                if original.format == "JPEG":
                    scale = min(1, MAX_SIDE / max(original.size))
                    target = tuple(max(1, ceil(side * scale)) for side in original.size)
                    # Request subsampling before any load/copy/orientation. A
                    # thumbnail alone may first decode the full source image.
                    original.draft("RGB", target)
                    if original.width * original.height > MAX_DECODE_PIXELS:
                        raise ImageValidationError(
                            "The JPEG cannot be reduced enough to decode safely. "
                            "Resize it before uploading."
                        )
                # The longest edge is unchanged by EXIF rotation. Resize first
                # so exif_transpose never copies the full source pixel buffer.
                original.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                image = ImageOps.exif_transpose(original)
                if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    background = Image.new("RGBA", rgba.size, "white")
                    image = Image.alpha_composite(background, rgba).convert("RGB")
                else:
                    image = image.convert("RGB")
                result = BytesIO()
                image.save(result, format="JPEG", quality=92, optimize=True)
                return PreparedImage(
                    result.getvalue(), "image/jpeg", image.width, image.height
                )
    except ImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ImageValidationError(
            "The image is too large to process safely."
        ) from error
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
    ) as error:
        raise ImageValidationError(
            "The file is not a readable JPEG, PNG or WebP image."
        ) from error
