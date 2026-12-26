"""Local CPU receipt reader using the PP-OCRv6 Small models bundled with RapidOCR."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from receipt_review import paddle_worker
from receipt_review.extraction import ExtractionError, ExtractionResult
from receipt_review.images import PreparedImage
from receipt_review.ocr import (
    RULES_VERSION,
    DateOrder,
    _validate_date_order,
    parse_receipt_text,
)


@dataclass(frozen=True)
class Fragment:
    left: float
    center: float
    height: float
    text: str


def _page_slope(lines: list) -> float:
    """Estimate the baseline from both long edges of independent detector boxes."""
    slopes = []
    for (a, b, c, d), _, _ in lines:
        width = (b[0] - a[0] + c[0] - d[0]) / 2
        height = (d[1] - a[1] + c[1] - b[1]) / 2
        if width > max(1, 2 * height):
            slope = (b[1] - a[1] + c[1] - d[1]) / (2 * width)
            if abs(slope) <= 0.30:
                slopes.append(slope)
    angle = median(slopes) if len(slopes) >= 5 else 0
    return angle if abs(angle) >= 0.025 else 0


def receipt_rows(lines: list, inverted: bool) -> str:
    """Keep separated labels and prices on the same line when the boxes align."""
    if not isinstance(lines, list) or not isinstance(inverted, bool):
        raise ValueError("Invalid OCR output")
    if not lines:
        return ""
    slope = _page_slope(lines)
    bounds = []
    for box, word, _score in lines:
        if not isinstance(word, str):
            raise ValueError("Invalid OCR text")
        # Project the box corners onto the row normal. A small tilt can
        # displace a right-aligned amount by an entire row across the page.
        xs, ys = zip(*((x, y - slope * x) for x, y in box), strict=True)
        bounds.append((min(xs), max(xs), min(ys), max(ys), word.strip()))

    # RapidOCR turns vertical text crops counterclockwise before reading.
    # Map the positions back to reading order without rotating the saved image.
    sideways = (
        sum(y2 - y1 > 1.5 * (x2 - x1) for x1, x2, y1, y2, _ in bounds) > len(bounds) / 2
    )
    fragments = []
    for x1, x2, y1, y2, word in bounds:
        if not word:
            continue
        if sideways:
            x1, x2, y1, y2 = y1, y2, -x2, -x1
        if inverted:
            x1, x2, y1, y2 = -x2, -x1, -y2, -y1
        fragments.append(Fragment(x1, (y1 + y2) / 2, max(1, y2 - y1), word))

    rows: list[list[Fragment]] = []
    for part in sorted(fragments, key=lambda item: item.center):
        if rows:
            row = rows[-1]
            distance = part.center - median(item.center for item in row)
            tolerance = 0.55 * min(part.height, median(item.height for item in row))
            if distance <= max(2, tolerance):
                row.append(part)
                continue
        rows.append([part])
    return "\n".join(
        " ".join(item.text for item in sorted(row, key=lambda item: item.left))
        for row in rows
    )


class PaddleExtractor:
    mode = "ocr"
    model_id = "PP-OCRv6-small (RapidOCR 3.10.1)"

    def __init__(self, date_order: DateOrder = "unambiguous"):
        _validate_date_order(date_order)
        self.date_order = date_order

    @property
    def cache_key(self) -> str:
        return f"{self.model_id}:onnx-1.32.0:rows-v1:{RULES_VERSION}:{self.date_order}"

    def check_ready(self) -> None:
        try:
            paddle_worker.model_paths()
        except (OSError, ImportError, ValueError):
            raise ExtractionError(
                "PaddleOCR is unavailable. Reinstall the project dependencies or "
                "select OCR_ENGINE=tesseract and restart the app."
            ) from None

    def read_text(self, image: PreparedImage) -> str:
        """Return the selected transcript without applying any receipt field rules."""
        self.check_ready()
        # Release native model memory between uploads, enforce a wall-clock
        # limit and avoid passing database credentials to the worker.
        environment = {
            k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP") if k in os.environ
        }
        try:
            job = subprocess.run(
                [sys.executable, "-I", str(Path(paddle_worker.__file__).resolve())],
                input=image.content,
                capture_output=True,
                env=environment,
                timeout=30,
                check=True,
            )
            response = json.loads(job.stdout)
            return receipt_rows(response["lines"], response["inverted"])
        except subprocess.TimeoutExpired:
            raise ExtractionError(
                "PaddleOCR timed out. Try a closer crop of the receipt."
            ) from None
        except (
            OSError,
            subprocess.CalledProcessError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
        ):
            raise ExtractionError(
                "PaddleOCR could not read this image. Check the installation or retry the photo."
            ) from None

    def extract(self, image: PreparedImage) -> ExtractionResult:
        text = self.read_text(image)
        return ExtractionResult(
            receipt=parse_receipt_text(text, date_order=self.date_order),
            raw_response=text,
            model_id=self.model_id,
            prompt_version=RULES_VERSION,
        )
